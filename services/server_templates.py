"""Customer templates over the existing Host structure and managed-message operations."""
from dataclasses import dataclass
from contextlib import contextmanager
import json
import logging
import time
from types import SimpleNamespace

from database import db, tenants
from services import managed_message_service as managed, server_operations as operations
from services import discord_permissions, server_template_pins
from services.operation_context import read_scope
from services.server_service import ServerMessageError


@dataclass(frozen=True)
class ServerTemplate:
    key: str
    name: str
    entry_points: tuple[str, ...]
    staff_access: bool = False
    recommended_onboarding_categories: tuple[str, ...] = ()
    recommended_onboarding_voice: tuple[str, ...] = ()
    system_message_channel: str | None = None


GAMERHQ = ServerTemplate('gamerhq-gaming-community', 'GamerHQ Gaming Community', (
    'welcome', 'rules', 'guide', 'choose-your-roles', 'choose-your-games', 'create-event',
    'suggestions', 'need-support', 'manage-voice', 'applications',
), staff_access=True, recommended_onboarding_categories=(
    'start-here', 'set-up-your-profile', 'community', 'partners-benefits', 'events', 'minigames', 'help-feedback',
), recommended_onboarding_voice=('chill-lounge', 'afk', 'create-voice'), system_message_channel='introductions')
TEMPLATES = (GAMERHQ,)
AFFILIATE_RESOURCES = frozenset({'affiliate-stats', 'ig-purchases', 'ig-buyer-ranking'})
OPTIONAL_CATEGORIES = frozenset({'partners-benefits', 'affiliate-stats'})
OPTIONAL_SECTIONS = {'Marketplace': 'partners-benefits', 'Affiliate Stats': 'affiliate-stats'}
log = logging.getLogger(__name__)


def scope_structure(structure, template):
    if template != GAMERHQ:
        return
    for row in structure['rows']:
        parent = (row.get('parent') or '').rsplit(':', 1)[-1]
        optional = (row['kind'] == 'bot-role' or row.get('existing_only')
                    or row['kind'] == 'category' and row['name'] in OPTIONAL_CATEGORIES
                    or row['kind'] == 'text' and row['name'] in {'support-gamerhq', 'tournaments', 'giveaways'}
                    or parent in OPTIONAL_CATEGORIES)
        if row.get('skill_protected'):
            mandatory_event = (row['kind'] == 'category' and row['name'] == 'events'
                               or row['kind'] == 'text' and row['name'] in
                               {'create-event', 'public-events', 'looking-for-group'})
            if mandatory_event:
                row.update(bulk_action='skip', template_boundary='Core event conflict',
                           reason='Required EVENTS resource conflicts with a Skill-owned binding. Review the shared category and Core board identities; nothing will be overwritten.')
            else:
                row.update(bulk_action='skip', template_boundary='Skill-owned', reason='Skill-owned resource or destination; preserved by Core setup.')
        elif optional:
            row.update(bulk_action='skip', template_boundary='Optional module',
                       reason='Optional module; preserved by Core setup. ' + (row.get('reason') or ''))


def optional_section_rows(structure, section):
    category = OPTIONAL_SECTIONS[section]
    return [row for row in structure['rows']
            if row['kind'] == 'category' and row['name'] == category
            or (row.get('parent') or '').endswith(':' + category)]


class TemplateApplyError(ServerMessageError):
    pass


@contextmanager
def apply_stage(guild, template, stage):
    try:
        yield
    except Exception as error:
        reason = operations.bulk_error_reason(error)
        log.error('Server template guild=%s template=%s stage=%s error=%s reason=%s',
                  guild.id, template.key, stage, type(error).__name__, reason)
        raise TemplateApplyError(f'Setup paused while {stage}. {reason}. Open a fresh preview to resume.') from None


def progress_key(guild, template):
    return f'server_template:{guild.id}:{template.key}'


def progress_record(guild, template):
    tenants.require_guild(guild.id)
    try:
        record = json.loads(db.get_setting(progress_key(guild, template)) or '{}')
        return record if isinstance(record, dict) else {}
    except ValueError:
        return {}


def progress(guild, template):
    return progress_record(guild, template).get('state')


def reviewed_destinations(structure, template, *, linked_only=False):
    return {row['name']: row['bulk_id'] for row in structure['rows']
            if row['kind'] == 'text' and row['name'] in template.entry_points
            and row['bulk_action'] == 'reuse' and not row.get('private')
            and (not linked_only or row['status'] == 'EXACT_MATCH')}


def entry_message_keys(guild, destinations):
    from cogs.server import setting_key_for
    from services import game_service, role_panel_service

    by_mapping = {f'managed_channel:{guild.id}:{name}': name for name in destinations}
    if 'welcome' in destinations:
        by_mapping[f'onboarding:{guild.id}:welcome'] = 'welcome'
    keys = {key: by_mapping[mapping] for key, (_, mapping, _) in managed.specs(guild).items() if mapping in by_mapping}
    if 'gaming-deals' in destinations:
        from services.support_service import message_key
        keys[message_key(guild, 'instant_gaming')] = 'gaming-deals'
    if 'rules' in destinations:
        from services import managed_rules as rules
        keys[rules.key(guild)] = 'rules'
    if 'welcome' in destinations:
        keys[f"server_pinned_message_{destinations['welcome']}"] = 'welcome'
    if 'choose-your-games' in destinations:
        keys['choose_games_message_id'] = 'choose-your-games'
        for title, _ in game_service.build_choose_games_sections():
            keys[operations.messages.SECTION_PREFIX + game_service._choose_games_section_key(title)] = 'choose-your-games'
    if 'choose-your-roles' in destinations:
        board = SimpleNamespace(id=destinations['choose-your-roles'])
        keys.update(dict.fromkeys(role_panel_service.message_keys(guild, board).values(), 'choose-your-roles'))
    for name in ('create-event', 'looking-for-group'):
        if name in destinations:
            keys[setting_key_for(SimpleNamespace(id=destinations[name]))] = name
    return keys


async def preview_entry_points(guild, owner, bot, destinations, pending):
    with db.read_only():
        keys = entry_message_keys(guild, destinations)
    boards = await operations.preview(guild, owner, 'setup', bot, scope='messages', message_keys=set(keys))
    boards['rows'] = [row for row in boards['rows'] if row['key'] in keys
                      and row.get('channel') and row['channel'].id == destinations[keys[row['key']]]]
    with read_scope():
        for row in boards['rows']:
            if row['status'] == 'MISSING':
                if row['key'] in pending:
                    row.update(status='AMBIGUOUS', reason='Earlier publication was not confirmed. Verify the outcome in Advanced Settings.')
                elif issue := await operations.public_message_issue(row['guild'], row['channel'], publish=True):
                    row.update(status='AMBIGUOUS', reason=issue)
            if row['status'] == 'EXACT_MATCH' and (not row.get('resource') or row['resource'].id not in row['safe']
                                                   or not row['resource'].pinned):
                row.update(status='AMBIGUOUS', reason='Existing managed message needs review. Its content and controls are preserved.')
    return boards, {keys[row['key']] for row in boards['rows']}


async def preview(guild, owner, template, bot=None):
    tenants.require_guild(guild.id)
    if template not in TEMPLATES:
        raise ServerMessageError('Unknown server template.')
    structure = await operations.preview(guild, owner, 'setup', bot, scope='bulk', template_staff=template.staff_access)
    scope_structure(structure, template)
    record = progress_record(guild, template)
    pending = set(record.get('pending_creates', ()))
    held = set()
    for row in structure['rows']:
        if row['bulk_action'] == 'create' and row['key'] in pending:
            row.update(bulk_action='skip', reason='Earlier creation was not confirmed. Verify the outcome in Advanced Settings.')
            held.add(row['key'])
        elif row['bulk_action'] == 'create' and row.get('parent') in held:
            row.update(bulk_action='skip', bulk_blocked=True, reason='Parent creation needs review')
    choices = {row['key']: row['bulk_id'] for row in structure['rows'] if row['bulk_action'] == 'choose'}
    boards, inspected = await preview_entry_points(guild, owner, bot, reviewed_destinations(structure, template), pending)
    new_boards = tuple(row['name'] for row in structure['rows'] if row['kind'] == 'text' and not row.get('private')
                       and row['name'] in template.entry_points and row['bulk_action'] == 'create')
    identity = next((row for row in structure['rows'] if row.get('bulk_member')), None)
    absent = discord_permissions.missing(identity['bulk_permissions'], discord_permissions.CORE_INSTALL) if identity else ()
    install_issue = (discord_permissions.install_remediation(absent) if absent else ''
                     if identity else 'Core bot identity or role inventory could not be verified.')
    from services import team_recruitment_board as recruitment
    required_entries = tuple(name for name in template.entry_points
                             if name != 'applications' or recruitment.requested(guild))
    draft = dict(template=template, structure=structure, choices=choices, boards=boards, progress=record,
                pin_grants=await server_template_pins.plan(boards['rows']),
                install_permissions=install_issue,
                new_boards=new_boards,
                deferred=[name for name in required_entries if name not in inspected and name not in new_boards
                          and not any(row['name'] == name and row.get('skill_protected') for row in structure['rows'])])
    # The binding is a reviewed Host-only setting, not a Discord permission grant.
    draft['event_binding'] = event_binding_review(guild, owner, structure)
    # XP follow-up (#622/#625) runs only on Apply; show it so Apply stays available.
    draft['follow_up'] = []
    if any(row['name'] == 'xp-progression' for row in structure['rows']):
        from services.progression_structure import follow_up, follow_up_config
        try:
            draft['follow_up'] = follow_up(guild)
            draft['follow_up'] += await follow_up_config(getattr(bot, 'skill_runtime', None), guild)
        except Exception:
            log.debug('XP follow-up preview unavailable guild=%s', guild.id, exc_info=True)
    if any(row['kind'] in {'bot-role', 'staff-role'} for row in structure['rows']):
        from services import bot_group_service
        try:
            note = bot_group_service.pending_moderator_merge(guild)
            if note:
                draft['follow_up'].append(note)
            note = bot_group_service.pending_server_bots(guild)
            if note:
                draft['follow_up'].append(note)
        except Exception:
            log.debug('Member list preview unavailable guild=%s', guild.id, exc_info=True)
    if any(row['name'] == 'gaming-chat' for row in structure['rows']):
        from services import gaming_chat_post
        try:
            draft['follow_up'] += await gaming_chat_post.pending(guild, bot)
        except Exception:
            log.debug('Gaming chat post preview unavailable guild=%s', guild.id, exc_info=True)
    from services import channel_layout
    try:
        if {'set-up-your-profile', 'help-feedback'} <= {row['name'] for row in structure['rows']}:
            draft['follow_up'] += channel_layout.pending(guild)
            from services import streamer_area
            if streamer_area.active(guild):
                draft['follow_up'] += streamer_area.pending(guild)
            if channel_layout.done(guild) and any(row['name'] == 'minigames' for row in structure['rows']):
                draft['follow_up'] += channel_layout.pending_new(guild, 'minigames', '🎲 MINIGAMES')
    except Exception:
        log.warning('Channel layout preview unavailable guild=%s', guild.id, exc_info=True)
    if any(row['name'] == 'partners-benefits' for row in structure['rows']):
        from services import deals_area
        try:
            draft['follow_up'] += deals_area.pending(guild)
        except Exception:
            log.debug('Deals preview unavailable guild=%s', guild.id, exc_info=True)
    from services import channel_labels
    try:
        draft['follow_up'] += channel_labels.pending(guild)
    except Exception:
        log.debug('Channel label preview unavailable guild=%s', guild.id, exc_info=True)
    from services.community_structure_service import pending_voice_board
    try:
        draft['follow_up'] += pending_voice_board(guild)
    except Exception:
        log.debug('Voice text preview unavailable guild=%s', guild.id, exc_info=True)
    from services import rules_gate_retirement
    try:
        draft['follow_up'] += rules_gate_retirement.pending(guild)
    except Exception:
        log.debug('Rules gate cleanup preview unavailable guild=%s', guild.id, exc_info=True)
    from services import streamer_follower_roles
    try:
        draft['follow_up'] += streamer_follower_roles.pending(guild)
    except Exception:
        log.debug('Follower role cleanup preview unavailable guild=%s', guild.id, exc_info=True)
    from services import hobby_channels
    if any(row['name'] in hobby_channels.CHANNELS for row in structure['rows']):
        try:
            draft['follow_up'] += hobby_channels.pending(guild)
        except Exception:
            log.debug('Hobby channel preview unavailable guild=%s', guild.id, exc_info=True)
    from services import community_forums
    try:
        if any(row['name'] in community_forums.TAGS for row in structure['rows']):
            draft['follow_up'] += community_forums.pending(guild)
    except Exception:
        log.debug('Forum welcome preview unavailable guild=%s', guild.id, exc_info=True)
    from services import coin_and_dice
    try:
        if any(row['name'] == coin_and_dice.CHANNEL for row in structure['rows']):
            draft['follow_up'] += coin_and_dice.pending(guild)
    except Exception:
        log.debug('Coin & Dice preview unavailable guild=%s', guild.id, exc_info=True)
    from services import role_dividers
    try:
        if any(row['name'] == 'choose-your-roles' for row in structure['rows']):
            draft['follow_up'] += role_dividers.pending(guild)
    except Exception:
        log.debug('Profile divider preview unavailable guild=%s', guild.id, exc_info=True)
    # Game roles can change the role inventory used to confirm Core structure.
    # Review them only after Core has converged, under the same template flow.
    if not core_remaining(draft):
        from services import game_visibility_service as games
        names = games.default_catalog_names()
        if any(games.untouched_default(guild, game, names) for game in db.get_all_games()):
            try:
                draft['game_roles'] = await games.preview_default_roles(guild, owner)
            except (ValueError, discord_permissions.DiscordPermissionPreflightError):
                draft['game_review_issue'] = 'Default game roles require owner and Manage Roles verification.'
    return draft


def event_binding_review(guild, owner, structure):
    from hosts.gamerhq.skill_resources import review_template_event_binding
    row = next((r for r in structure['rows'] if r['kind'] == 'category' and r['name'] == 'events'), None)
    if not row or row.get('bulk_action') != 'reuse' or row.get('skill_protected'):
        return None
    try:
        return review_template_event_binding(row['bulk_guild'], owner.id, row['bulk_id'], row['bulk_member'])
    except (ValueError, PermissionError):
        return {'blocked': True}


def binding_summary(draft):
    binding = draft.get('event_binding')
    if not binding:
        return ''
    if binding.get('blocked'):
        return 'Event Manager category binding needs owner review; no policy will be overwritten.'
    return 'Apply Template will bind Event Manager to the reviewed EVENTS category. Public events remain disabled until separately confirmed.'


def counts(draft):
    decisions = [template_decision(row, draft['choices']) for row in draft['structure']['rows']]
    board_states = [row['status'] for row in draft['boards']['rows']]
    binding = draft.get('event_binding') or {}
    return {'Already configured': decisions.count('configured') + board_states.count('EXACT_MATCH'),
            'Will reuse': decisions.count('reuse') + board_states.count('SAFE_ADOPTION') + int(bool(binding and not binding.get('blocked'))),
            'Will create': decisions.count('create') + board_states.count('MISSING'),
            'Needs review': decisions.count('review') + board_states.count('AMBIGUOUS') + int(bool(binding.get('blocked'))),
            'Blocked': decisions.count('blocked') + len(draft['deferred']),
            'Optional/Skipped': decisions.count('skip'),
            'Optional modules': decisions.count('optional'),
            'Skill-owned': decisions.count('delegated')}


def core_remaining(draft):
    summary = counts(draft)
    return sum(summary[key] for key in ('Will reuse', 'Will create', 'Needs review', 'Blocked')) + int(bool(draft.get('install_permissions')))


def game_remaining(draft):
    games = draft.get('game_roles') or {}
    return len(games.get('plans', ())) + len(games.get('blocked', ())) + int(bool(draft.get('game_review_issue')))


async def add_onboarding_follow_up(guild, draft):
    """Owner preview only: the read-only acceptance collector may not read onboarding."""
    from services.member_onboarding_service import pending_default_channels
    try:
        if any(row['name'] == 'choose-your-roles' for row in draft['structure']['rows']):
            draft['follow_up'] += await pending_default_channels(guild)
    except Exception:
        log.debug('Onboarding preview unavailable guild=%s', guild.id, exc_info=True)


def can_apply(draft):
    if draft.get('install_permissions'):
        return False
    summary = counts(draft)
    return bool(summary['Will create'] or summary['Will reuse'] or draft.get('follow_up') or
                (not core_remaining(draft) and (draft.get('game_roles') or {}).get('plans')))


def game_summary(draft):
    if core_remaining(draft):
        return 'Default game roles: reviewed in the next setup phase after Core is complete.'
    games = draft.get('game_roles') or {}
    if draft.get('game_review_issue'):
        return 'Default game roles: ' + draft['game_review_issue']
    if not game_remaining(draft):
        return 'Default game roles: no untouched catalog entries remain.'
    creates = sum(row['role_action'] == 'create' for row in games.get('plans', ()))
    links = sum(row['role_action'] == 'link' for row in games.get('plans', ()))
    return f"Default game roles: create {creates} · link {links} · review {len(games.get('blocked', ()))} · text channels 0."


def game_findings(draft):
    games = draft.get('game_roles') or {}
    yield from (f"Game: {row['role_name']} · {row['role_action']} role only" for row in games.get('plans', ()))
    yield from (f"Game: {row['name']} · {row['reason']}" for row in games.get('blocked', ()))
    if draft.get('game_review_issue'):
        yield draft['game_review_issue']


def template_decision(row, choices):
    if row.get('template_boundary') == 'Core event conflict':
        return 'blocked'
    if row.get('template_boundary') == 'Skill-owned':
        return 'delegated'
    if row.get('template_boundary') == 'Optional module':
        return 'optional'
    decision = operations.bulk_decision(row, choices)
    if row['name'] in AFFILIATE_RESOURCES and decision in ('review', 'blocked'):
        return 'optional'
    return decision


def report_summary(draft):
    from collections import Counter

    structure = draft['structure']['rows']
    lines = [draft['template'].name, 'Core structure and managed entry points, with optional and Skill totals shown separately.',
             *(f'{label}: {count}' for label, count in counts(draft).items()), '', game_summary(draft)]
    if binding_summary(draft):
        lines.append(binding_summary(draft))
    if draft.get('install_permissions'):
        lines.append('Core install baseline · ' + draft['install_permissions']
                     + ' Existing channels are also checked for effective access.')
    for row in structure:
        decision = operations.bulk_decision(row, draft['choices'])
        if row['kind'] == 'staff-role' or row.get('private') and row['kind'] == 'category' or row['name'] in operations.PUBLIC_FEEDS:
            if row['kind'] == 'staff-role' or decision not in ('configured', 'skip'):
                lines.append(f"{row['label']} — {operations.BULK_DECISIONS[decision]}. {row.get('reason', '')}".rstrip())
    blocked = Counter(row.get('reason') or 'Needs verification' for row in draft['boards']['rows']
                      if row['status'] == 'AMBIGUOUS')
    lines.extend(f'{count} managed entry points — {reason}' for reason, count in blocked.items())
    lines.extend(f'{note} — Apply Template does this.' for note in draft.get('follow_up') or ())
    grants = draft.get('pin_grants', {})
    if grants:
        automatic = sum(grant.automatic for grant in grants.values())
        lines.append(f'Pin repair destinations: {len(grants)} channels · {automatic} eligible · {len(grants) - automatic} owner-only in Discord.')
    staff = next((row for row in structure if row['kind'] == 'staff-role'), None)
    if draft.get('install_permissions'):
        next_action = 'Open Host Permission Check, review Discord authorization and reopen setup.'
    elif staff and staff['status'] != 'EXACT_MATCH':
        next_action = ('Confirm the reviewed Staff role, then reopen setup for the private areas.'
                       if staff['bulk_action'] in ('create', 'reuse') else 'Review the Staff role finding before creating private areas.')
    elif grants:
        next_action = ('Review Pin Permissions before granting access.' if automatic
                       else 'Review the Host-member overwrite instructions in Full Report, then reopen the preview.')
    elif can_apply(draft):
        next_action = 'Review the plan, then select Apply Template to perform the listed safe actions.'
    else:
        next_action = ('Review remaining setup findings in Full Report before reopening the preview.'
                       if core_remaining(draft) or game_remaining(draft) else 'Core setup and default games are complete. Review optional integrations separately.')
    return '\n'.join([*lines, '', 'Next: ' + next_action])


def report_details(draft):
    record = draft.get('progress', {})
    pending = set(record.get('pending_creates', ()))
    lines = [report_summary(draft), '', 'Setup journal',
             'State: ' + (record['state'] if record.get('state') in ('applying', 'remaining', 'complete') else 'No recorded apply'),
             f'Unresolved creation checkpoints: {len(pending)}',
             operations.bulk_preview_report(draft['structure'], draft['choices'], classify=template_decision,
                 labels={**operations.BULK_DECISIONS, 'optional': 'Optional module',
                         'delegated': 'Skill-owned'}), 'Managed entry points']
    for row in draft['structure']['rows'] + draft['boards']['rows']:
        if row['key'] in pending:
            lines.append(f"Unresolved checkpoint: {row['label']} — {row['status']}. Review current inventory before retrying.")
    lines.extend(f"{row['label']} · {row['status']} · {row.get('reason', '')}" for row in draft['boards']['rows'])
    lines.extend(f'{note} — Apply Template does this.' for note in draft.get('follow_up') or ())
    grants = draft.get('pin_grants', {})
    if grants:
        lines.extend(('', 'Permission review — proposed, no changes',
                      'Review a Pin Messages allow for the Host bot member only in these specific channels. '
                      'Keep public access and all other overwrites. If a channel is synced with its category, '
                      'a channel-specific edit will stop permission syncing for that channel.'))
        lines.extend(grant.description() for grant in grants.values())
    lines.extend(f'{name} · Review on a fresh preview once its destination is verified.' for name in draft['deferred'])
    lines.extend(f'{name} · Add missing default entry points after creation and verification.' for name in draft['new_boards'])
    if game_remaining(draft):
        lines.extend(('', 'Default game role decisions', *game_findings(draft)))
    return '\n'.join(lines)


def remaining_structure(draft):
    if binding_summary(draft):
        yield binding_summary(draft)
    if draft.get('install_permissions'):
        yield 'Host permissions · ' + draft['install_permissions']
    defaults = {'reuse': 'Verified resource can be linked on a fresh preview.',
                'create': 'Eligible for creation on a fresh preview.'}
    for row in draft['structure']['rows']:
        decision = template_decision(row, draft['choices'])
        if decision not in ('configured', 'skip', 'optional', 'delegated'):
            reason = row.get('reason') or defaults.get(decision, 'Review the current resource evidence.')
            yield f"{row['label']} · {reason}"


async def apply(guild, owner, draft, bot=None):
    tenants.require_guild(guild.id)
    template = draft['template']
    structure = draft['structure']
    managed.require_admin(guild, owner)
    if (template not in TEMPLATES or owner.id != guild.owner_id or structure['actor_id'] != owner.id
            or structure['guild_id'] != guild.id):
        raise ServerMessageError('Only the server owner can apply this template preview.')
    key = progress_key(guild, template)
    async with managed.lock(key):
        if time.time() - structure['created'] > 240:
            raise ServerMessageError('Open a fresh template preview before applying.')
        if draft.get('install_permissions'):
            raise ServerMessageError('Core bot permissions need review. Reopen setup after granting the required permissions.')
        if db.tenant_scope_required:
            issue = await discord_permissions.installation_issues(guild, discord_permissions.CORE_INSTALL)
            if issue:
                raise ServerMessageError(issue)
        pending = set(progress_record(guild, template).get('pending_creates', ()))

        def save(state, remaining=None):
            db.set_setting(key, json.dumps({'state': state, 'remaining': remaining, 'pending_creates': sorted(pending)}))

        def checkpoint(resource_key, started):
            if started and resource_key in pending:
                raise ServerMessageError('An earlier creation is unresolved. Open a fresh template preview.')
            if started:
                pending.add(resource_key)
            else:
                pending.discard(resource_key)
            save('applying')

        with apply_stage(guild, template, 'saving setup progress'):
            save('applying')
        if not core_remaining(draft) and (draft.get('game_roles') or {}).get('plans'):
            from services import game_visibility_service as games
            with apply_stage(guild, template, 'revalidating Core before game initialization'):
                current = await preview(guild, owner, template, bot)
                if core_remaining(current):
                    raise ServerMessageError('Core setup changed. Open a fresh preview.')
            result = dict(created=[], reused=[], already_configured=[], skipped=[], blocked=[], failed=[],
                          needs_review=[], remaining=[])
            with apply_stage(guild, template, 'initializing reviewed default games'):
                planned = draft['game_roles']
                outcomes = await games.apply_default_roles(guild, owner, planned)
                for plan, outcome in zip(planned['plans'], outcomes):
                    label = 'Game role: ' + outcome['name']
                    if outcome['ok']:
                        result['created' if plan['role_action'] == 'create' else 'reused'].append(label)
                    else:
                        result['failed'].append(label + ' · creation or mapping could not be verified')
            # New game roles join the 🎮 Games profile group right away.
            if any(row['name'] == 'choose-your-roles' for row in structure['rows']):
                from services import role_dividers
                await role_dividers.ensure(guild, result['created'], result['failed'])
            with apply_stage(guild, template, 'verifying game initialization'):
                refreshed = await preview(guild, owner, template, bot)
                final = counts(refreshed)
                remaining = core_remaining(refreshed) + game_remaining(refreshed)
                result['remaining'] = [*remaining_structure(refreshed), *game_findings(refreshed)]
                result['needs_review'].extend(f"Game: {row['name']} · {row['reason']}"
                    for row in (refreshed.get('game_roles') or {}).get('blocked', ()))
                save('remaining' if remaining else 'complete', remaining)
            return result, final, remaining
        created = {}

        def record_created(row, resource):
            if row['kind'] == 'text' and row['name'] in draft['new_boards']:
                created[row['name']] = resource.id

        with apply_stage(guild, template, 'applying the server structure'):
            core_rows = [row for row in structure['rows']
                         if template_decision(row, draft['choices']) not in ('optional', 'delegated')]
            result = await operations.apply(guild, owner, {**structure, 'rows': core_rows}, bot,
                                            confirmed=True, choices=draft['choices'],
                                            create_checkpoint=checkpoint, on_created=record_created)

        with apply_stage(guild, template, 'verifying the server structure'):
            current = await operations.preview(guild, owner, 'setup', bot, scope='bulk', template_staff=template.staff_access)
            scope_structure(current, template)
        linked = reviewed_destinations(current, template, linked_only=True)
        approved_ids = {channel_id for name, channel_id in reviewed_destinations(structure, template).items()
                        if linked.get(name) == channel_id}
        reviewed_boards = {**draft['boards'], 'rows': [row for row in draft['boards']['rows']
                           if row['channel'].id in approved_ids]}

        async def apply_boards(boards, status, mode, bucket):
            rows = [row for row in boards['rows'] if row['status'] == status]
            if rows:
                done, skipped = await operations.apply(guild, owner, {**boards, 'mode': mode, 'rows': rows},
                                                       bot, confirmed=True, create_checkpoint=checkpoint)
                result[bucket].extend(done)
                result['needs_review'].extend(skipped)
        with apply_stage(guild, template, 'setting up managed entry points'):
            await apply_boards(reviewed_boards, 'SAFE_ADOPTION', 'reconcile', 'reused')
            await apply_boards(reviewed_boards, 'MISSING', 'setup', 'created')
            created = {name: channel_id for name, channel_id in created.items() if linked.get(name) == channel_id}
            if created:
                boards, _ = await preview_entry_points(guild, owner, bot, created, pending)
                await apply_boards({**boards, 'created': structure['created']}, 'MISSING', 'setup', 'created')
        binding = draft.get('event_binding')
        if binding and not binding.get('blocked'):
            # Core mapping must already have been persisted and independently read back.
            # Do this after board adoption so shared-parent protections cannot disrupt
            # the previously reviewed Core entry point phase.
            with apply_stage(guild, template, 'binding Event Manager to reviewed EVENTS'):
                from hosts.gamerhq.skill_resources import apply_template_event_binding
                latest = await operations.preview(guild, owner, 'setup', bot, scope='bulk',
                                                  template_staff=template.staff_access)
                scope_structure(latest, template)
                current_binding = event_binding_review(guild, owner, latest)
                if current_binding != binding:
                    raise ServerMessageError('Event category evidence changed. Open a fresh preview.')
                row = next(r for r in latest['rows'] if r['kind'] == 'category' and r['name'] == 'events')
                if row['status'] != 'EXACT_MATCH':
                    raise ServerMessageError('Confirm the Core EVENTS mapping first.')
                if apply_template_event_binding(row['bulk_guild'], owner.id, binding, row['bulk_member']):
                    result['reused'].append('Event Manager · EVENTS category binding (public disabled)')
        # Same follow-up content as server_setup_service.repair_server: XP explainer, rank roles and
        # forum starter posts. Each step is idempotent and reports, never raises.
        # Only for resources this template actually set up; never outside its scope.
        changed, failed = [], []
        names = {row['name'] for row in structure['rows']}
        kinds = {row['kind'] for row in structure['rows']}
        if kinds & {'bot-role', 'staff-role'}:
            # Member list: Staff/Moderator shown separately; bots into their hoisted
            # groups only when the owner kept those group roles (never create skipped ones).
            from services import bot_group_service
            try:
                notes = await bot_group_service.merge_moderators(guild)
                notes += await bot_group_service.hoist_team_roles(guild)
                if all(bot_group_service.resolve(guild, group) for group in bot_group_service.GROUPS):
                    notes += await bot_group_service.sync(guild)
                notes += await bot_group_service.sync_server_bots(guild)
                changed.extend('[MEMBER LIST] ' + n for n in notes if n.startswith('✅'))
                # A bot that is not on the server yet is information, not a failure.
                failed.extend('[MEMBER LIST] ' + n for n in notes
                              if not n.startswith('✅') and 'not found in guild or unconfigured' not in n)
            except Exception:
                failed.append('[MEMBER LIST] Member-list grouping could not be checked; open Roles & Permissions.')
        # Owner 2026-12-21: retired LFG ping roles go first, so new rank/divider
        # roles find free slots below Discord's 250-role limit.
        from services import role_dividers as dividers_first
        await dividers_first.remove_retired_lfg(guild, changed, failed)
        from services import streamer_follower_roles
        await streamer_follower_roles.ensure(guild, changed, failed)
        # Owner 2026-12-23: the rules gate and tutorial are dropped; remove their leftovers.
        from services import rules_gate_retirement
        await rules_gate_retirement.ensure(guild, changed, failed)
        # Owner 2026-12-22: names, categories and order, once and with one Undo.
        # First, so every later step already sees the final places.
        if {'set-up-your-profile', 'help-feedback'} <= names:
            from services import channel_layout
            await channel_layout.ensure(guild, changed, failed, actor_id=owner.id)
            # Only an area the owner already set up; #streamer-guide is part of it.
            from services import streamer_area
            if streamer_area.active(guild):
                await streamer_area.ensure(guild, changed, failed)
        if 'xp-progression' in names:
            from services.progression_structure import sync as sync_progression
            await sync_progression(guild, bot, changed, failed, actor_id=owner.id, create_channel=False)
        if 'gaming-chat' in names:
            from services import gaming_chat_post
            await gaming_chat_post.ensure(guild, bot, owner.id, changed, failed)
        from services import faq_channel
        await faq_channel.ensure(guild, changed, failed)
        from services import support_area
        await support_area.ensure(guild, changed, failed)
        # Owner 2026-12-25: topic deal channels, #ai-news and #random-coupons.
        if 'partners-benefits' in names:
            from services import deals_area
            await deals_area.ensure(guild, changed, failed, actor_id=owner.id)
        if 'counting' in names:
            from services import counting
            await counting.ensure(guild, bot, changed, failed, actor_id=owner.id)
        if 'monster-hunt' in names:
            from services import monster_hunt
            await monster_hunt.ensure(guild, changed, failed)
        if 'coin-and-dice' in names:
            from services import coin_and_dice
            await coin_and_dice.ensure(guild, changed, failed)
        from services import hobby_channels
        if names & set(hobby_channels.CHANNELS):
            await hobby_channels.ensure(guild, changed, failed, actor_id=owner.id)
        from services import channel_labels
        await channel_labels.ensure(guild, changed, failed)
        # Owner wish 2026-12-21: roles grouped under divider roles in the Discord profile.
        if 'choose-your-roles' in names:
            from services import role_dividers
            await role_dividers.ensure(guild, changed, failed)
        # Owner wish 2026-12-20: new public channels become Discord default
        # channels, so members who join later see them without Browse Channels.
        from services.member_onboarding_service import add_new_default_channels
        await add_new_default_channels(guild, changed, failed)
        # Owner 2026-12-21: the guide was refreshed on start, before Apply Template
        # created SUPPORT GAMERHQ, so its links stayed plain text. Edit it now (never posts).
        from services.community_structure_service import refresh_guide, refresh_voice_board
        await refresh_guide(guild)
        await refresh_voice_board(guild, changed, failed)
        from services.community_forums import TAGS, ensure_starters
        if names & set(TAGS):
            try:
                await ensure_starters(guild, changed, failed)
            except Exception:
                failed.append('[FORUM] Forum welcome posts could not be checked; run Apply Template again.')
        result['created'].extend(changed)
        result['needs_review'].extend(failed)
        with apply_stage(guild, template, 'verifying the result'):
            refreshed = await preview(guild, owner, template, bot)
            final = counts(refreshed)
            remaining = core_remaining(refreshed) + game_remaining(refreshed)
            result['remaining'] = [*remaining_structure(refreshed), *game_findings(refreshed)]
            result['remaining'].extend(f"{row['label']} · {row['reason']}" for row in refreshed['boards']['rows']
                                       if row['status'] != 'EXACT_MATCH')
            result['remaining'].extend(f'{name} · Verify the destination for the managed entry point.'
                                       for name in refreshed['deferred'])
        with apply_stage(guild, template, 'saving the verified result'):
            save('remaining' if remaining else 'complete', remaining)
        return result, final, remaining
