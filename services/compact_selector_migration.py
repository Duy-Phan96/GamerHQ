"""Explicit owner-reviewed compact-selector migration for existing registered pins."""
import copy
import discord
from services import managed_message_service as managed
from services.server_service import ServerMessageError


def keys(guild):
    return {f'role_message:{guild.id}:gaming_content': 'Gaming Setup',
            f'role_message:{guild.id}:language': 'Interests & Notifications',
            'choose_games_message_id': 'Choose Your Games'}


def require_owner(guild, actor):
    managed.require_admin(guild, actor)
    if actor.id != guild.owner_id:
        raise ServerMessageError('Only the server owner may migrate selector controls.')


async def draft_for(guild, state, message):
    from cogs.roles import RoleToggleView, PreferenceEntryView
    from cogs.games import ChooseGamesButtons, GameQuickEntryView
    from services.game_service import build_choose_games_message
    from services.server_operations import component_payload_matches, public_message_issue
    from services.managed_content_pack import verify_host_destination
    from services.message_reconciliation import references, fingerprint
    key = state['key']
    if key not in keys(guild) or state.get('retired') or managed.has_compact_selector_defaults(state):
        raise ServerMessageError('Selector board is not eligible or already migrated.')
    if state['buttons'] != state['default_buttons']:
        raise ServerMessageError('Customized buttons need individual review.')
    if await public_message_issue(guild, message.channel, publish=True):
        raise ServerMessageError('Selector destination permissions need review.')
    verify_host_destination(guild, message.channel)
    references(message.id, key)
    if (message.type != discord.MessageType.default or message.embeds
            or getattr(message, 'attachments', []) or getattr(message, 'webhook_id', None)):
        raise ServerMessageError('Selector contains unsupported components.')
    content = state['content']
    if key == 'choose_games_message_id':
        legacy = ChooseGamesButtons()
        old = managed.serialize_view(legacy)
        browse, suggest = copy.deepcopy(old)
        browse['label'] = 'Browse Games'
        buttons = [browse, *managed.serialize_view(GameQuickEntryView()), suggest]
        if content == build_choose_games_message():
            content = build_choose_games_message(compact=True)
        else:
            content = content.replace('Select Games', 'Browse Games')
            if 'Quick Select' not in content:
                content += '\n\n**Quick Select**\nOpen Popular or a letter range directly.'
    else:
        platform = key.endswith(':gaming_content')
        legacy = RoleToggleView('🎮 Gaming Setup' if platform else '🔔 Interests & Notifications')
        old = managed.serialize_view(legacy)
        buttons = [managed.serialize_view(PreferenceEntryView())[0 if platform else 1]]
    if state['buttons'] != old or not component_payload_matches(
            [c.to_dict() for c in getattr(message, 'components', [])], legacy.to_components()):
        raise ServerMessageError('Live or stored controls differ from the verified legacy pattern.')
    managed.validate(guild, key, content, buttons)
    return dict(key=key, version=state['version'], snapshot=managed.digest(state),
                fingerprint=fingerprint(message), content=content, buttons=buttons)


async def diagnose_unregistered_games(guild):
    """Bounded, read-only evidence. Never adopt or change an unknown pin."""
    from database import db
    from cogs.games import ChooseGamesButtons
    from services.game_service import choose_games_channel_id
    from services.server_operations import component_payload_matches, public_message_issue
    from services.managed_content_pack import verify_host_destination
    from services.message_reconciliation import SCAN_LIMIT, history_snapshot, references
    key = 'choose_games_message_id'
    raw_channel = db.get_setting(f'managed_channel:{guild.id}:choose-your-games')
    configured = choose_games_channel_id(guild.id)
    raw_message = db.get_setting(key)
    report = dict(managed_channel_id=raw_channel, configured_channel_id=str(configured or ''),
                  mapped_message_id=raw_message, registration_eligible=False)
    if not raw_channel or not raw_channel.isdigit() or int(raw_channel) != configured:
        report['reason'] = 'Managed and configured Games channel mappings are missing or disagree.'
        return report
    channel = guild.get_channel(configured)
    if issue := await public_message_issue(guild, channel):
        report['reason'] = issue
        return report
    verify_host_destination(guild, channel)
    found, count = await history_snapshot(channel)
    report['history_complete'] = count <= SCAN_LIMIT
    expected = ChooseGamesButtons().to_components()
    candidates = []
    for message in sorted(found.values(), key=lambda message: message.id):
        if (message.type != discord.MessageType.default
                or not message.content.startswith('# 🎮 Choose Your Games')):
            continue
        own = bool(guild.me and message.author.id == guild.me.id)
        exact = component_payload_matches(
            [c.to_dict() for c in getattr(message, 'components', [])], expected)
        candidates.append(dict(message_id=str(message.id), bot_owned=own,
                               pinned=message.pinned, legacy_controls_match=exact,
                               supported_payload=not bool(message.embeds or message.attachments
                                   or getattr(message, 'webhook_id', None))))
    report['candidate_count'] = len(candidates)
    report['candidates'] = candidates[:10]
    if not report['history_complete']:
        report['reason'] = 'History scan incomplete; no automatic registration.'
    elif len(candidates) != 1:
        report['reason'] = 'Expected exactly one Games overview; no automatic registration.'
    elif not raw_message or candidates[0]['message_id'] != raw_message:
        report['reason'] = 'Saved Games pin identity missing or different.'
    elif not all(candidates[0][field] for field in ('bot_owned', 'pinned',
                                                  'legacy_controls_match', 'supported_payload')):
        report['reason'] = 'Existing pin ownership, pin status or legacy controls differ.'
    else:
        references(int(raw_message), key)
        report['registration_eligible'] = True
        report['reason'] = 'Exact mapped legacy candidate; use Review Existing Pins to register.'
    return report


async def preview(guild, actor):
    require_owner(guild, actor)
    drafts, report = [], []
    for key, label in keys(guild).items():
        item = dict(key=key, label=label, status='REVIEW_REQUIRED')
        try:
            state = managed.load(key)
            if not state:
                if key == 'choose_games_message_id':
                    item['diagnostic'] = await diagnose_unregistered_games(guild)
                raise ServerMessageError('Existing pin is not registered; verify its exact identity first.')
            message = await managed.inspect(guild, state)
            if managed.has_compact_selector_defaults(state):
                from services.server_operations import component_payload_matches
                managed.validate(guild, key, state['content'], state['buttons'])
                if not component_payload_matches([c.to_dict() for c in message.components],
                                                  managed.render(state['buttons']).to_components()):
                    raise ServerMessageError('Compact controls differ from saved state.')
                item['status'] = 'UNCHANGED'
            else:
                draft = await draft_for(guild, state, message)
                drafts.append(draft)
                item.update(status='READY', message_id=str(message.id),
                            before=state['content'], after=draft['content'],
                            before_buttons=state['buttons'], after_buttons=draft['buttons'])
        except ServerMessageError as exc:
            item['reason'] = str(exc)
        except (discord.HTTPException, KeyError, TypeError, ValueError, TimeoutError):
            item['reason'] = 'Selector identity or permissions could not be verified.'
        report.append(item)
    require_owner(guild, actor)
    return drafts, report


async def apply(guild, actor, drafts, *, confirmed=False):
    require_owner(guild, actor)
    if not confirmed:
        raise ServerMessageError('Review and explicitly confirm selector changes first.')
    results = []
    for draft in copy.deepcopy(drafts):
        try:
            await managed.save(guild, actor, draft, confirmed=True, compact_selector_repair=True)
            status = 'SAVED'
        except (ServerMessageError, discord.HTTPException, KeyError, TypeError, ValueError, TimeoutError):
            state = managed.load(draft['key'])
            status = 'PENDING' if state and state.get('pending') else 'SKIPPED'
        results.append(dict(key=draft['key'], status=status))
        if status == 'PENDING':
            break
    return results
