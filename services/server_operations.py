"""Preview/apply orchestration over existing resource keys, policies and renderers.

Reconciliation only writes mappings. Setup only creates missing resources. Repair
only edits persisted resources. No operation here deletes a Discord resource.
"""
import json
import logging
import sqlite3
import time
from contextlib import AsyncExitStack
from copy import copy
from types import SimpleNamespace

import discord
from database import db, tenants
from services import managed_message_service as managed, message_reconciliation as messages
from services import discord_permissions as access, staff_access
from services.discord_permissions import snapshot_permissions
from services.server_service import ServerMessageError
from services.onboarding_service import alias, INTERACTIVE_BOARDS, STATIC_BOARDS
from services.server_setup_service import SERVER_BLUEPRINT
from services import community_forums
from services.operation_context import read_scope, read_once, gather_reads, measured, operation
from services import channel_inventory

log = logging.getLogger(__name__)
PUBLIC_FEEDS = frozenset({'gaming-news', 'gaming-deals'})
FEED_POSTING = ('send_messages', 'send_messages_in_threads', 'create_public_threads', 'create_private_threads')

SETUP_PHASES = {
    'bulk': frozenset({'category', 'text', 'voice', 'forum', 'role', 'bot-role', 'staff-role'}),
    'structure': frozenset({'category', 'text', 'voice', 'forum', 'role', 'bot-role'}),
    'foundations': frozenset({'category', 'role', 'bot-role'}),
    'channels': frozenset({'text', 'voice', 'forum'}),
    'placement': frozenset({'text', 'voice'}),
    'messages': frozenset({'message'}),
}
# The localized Discord defaults can be considered only by explicit selection.
REUSE_ALIASES = {'general': {'allgemein'}, 'chill-lounge': {'allgemein', 'general'}}
PHASE_TITLES = {
    'bulk': 'Setup All Missing',
    'structure': 'Review Existing Structure',
    'foundations': 'Preview Missing Categories & Roles',
    'channels': 'Preview Missing Channels',
    'placement': 'Preview Reused Channel Placement',
    'messages': 'Preview Missing Managed Messages',
}


def in_phase(row, scope):
    return (scope is None or row['kind'] in SETUP_PHASES[scope]
            and (scope != 'placement' or row['name'] in REUSE_ALIASES and not row.get('existing_only')))



class GuildSnapshot:
    """Fresh REST inventory without modifying discord.py's gateway cache."""
    def __init__(self, guild, channels, roles, *, opaque_ids=None):
        self.original, self.channels, self.roles = guild, channels, roles
        self.opaque_channel_ids = frozenset(getattr(channels, 'opaque_ids', ()) if opaque_ids is None else opaque_ids)
        self.categories = [c for c in channels if isinstance(c, discord.CategoryChannel)]
        self.text_channels = [c for c in channels if c in guild.text_channels or isinstance(c, discord.TextChannel)]
        self.voice_channels = [c for c in channels if isinstance(c, discord.VoiceChannel)]
        self.forum_channels = [c for c in channels if isinstance(c, discord.ForumChannel)]

    def __getattr__(self, name): return getattr(self.original, name)
    def get_channel(self, cid): return next((c for c in self.channels if c.id == cid), None)
    def get_role(self, rid): return next((r for r in self.roles if r.id == rid), None)


def definitions(guild):
    from services.channel_change_service import removed
    from services.role_service import ROLE_GROUPS, _role_terms
    result = []
    for category in SERVER_BLUEPRINT:
        name = alias(category.name)
        name = {'marketplace': 'partners-benefits', 'support-gamerhq': 'support-area'}.get(name, name)
        parent = f'managed_category:{guild.id}:{name}'
        names = {name, 'marketplace', 'partner-benefits'} if name == 'partners-benefits' else {name}
        if name == 'support-area':
            names.add('support-gamerhq')
        row = dict(key=parent, kind='category', name=name, label=category.name,
                   aliases=names, private=category.private, parent=None)
        if name == 'games':
            row['aliases'].add('gaming')
            row['legacy_key'] = f'managed_category:{guild.id}:gaming'
        result.append(row)
        for channel in category.channels:
            child = {'purchases': 'ig-purchases', 'buyer-ranking': 'ig-buyer-ranking'}.get(alias(channel.name), alias(channel.name))
            if removed(guild, child):
                continue
            names = {child, alias(channel.name)}
            if child == 'bot-commands': names.add('community-commands')
            if child == 'electricity': names.add('haushaltscheck')
            result.append(dict(key=f'managed_channel:{guild.id}:{child}', kind=channel.kind, name=child,
                               label=channel.name, aliases=names, private=category.private, parent=parent,
                               optional=channel.optional))
    from services import team_recruitment_board as recruitment
    if recruitment.requested(guild) and not removed(guild, 'applications'):
        result.append(dict(key=recruitment.mapping(guild), kind='text', name='applications',
                           label='📋・applications', aliases={'applications'}, private=False,
                           parent=f'managed_category:{guild.id}:help-feedback', optional=False))
    # START HERE was split (2026-12-22): a channel still in its old category is the
    # same channel. The layout step of Apply Template moves it afterwards.
    from services.onboarding_service import START_AREA
    for row in result:
        if (row.get('parent') or '').rsplit(':', 1)[-1] in START_AREA:
            row['former_parents'] = START_AREA | {'community'}
    for group, options in ROLE_GROUPS.items():
        for option in options:
            result.append(dict(key='base:' + option.key, kind='role', name=option.key,
                               label=f'{option.emoji} {option.label}', aliases=_role_terms(option), group=group, parent=None))
    from services.bot_group_service import GROUPS, key
    for group, (label, _) in GROUPS.items():
        result.append(dict(key=key(guild, group), kind='bot-role', name=group, label=label,
                           aliases={alias(label)}, parent=None))
    # Optional beta resources are repaired only when already recorded; no implicit rollout.
    import config
    from services.streamer_hub_service import NAMES
    for name, label in NAMES.items():
        stored_key = f'managed_channel:{guild.id}:{name}'
        if db.get_setting(stored_key):
            result.append(dict(key=stored_key, kind='text', name=name, label=label, aliases={name}, parent=None,
                               private=not (config.STREAMER_HUB_ENABLED and name == 'stream-updates'), existing_only=True))
    from services.game_channel_service import slug
    for game in sorted(db.get_all_games(), key=lambda g: g['name'].casefold()):
        if game.get('channel_id'):
            result.append(dict(key=f'game_channel:{game["id"]}', kind='text', name=slug(game['name']),
                label=slug(game['name']), aliases=set(), parent=f'managed_category:{guild.id}:games',
                private=True, existing_only=True, game_id=game['id']))
    return result


def mapped(row):
    if row.get('game_id'):
        game = db.get_game_by_id(row['game_id'])
        return str(game['channel_id']) if game and game.get('channel_id') else None
    if row['kind'] == 'role':
        stored = db.get_managed_role_by_key('base', row['name'])
        return str(stored['role_id']) if stored else None
    if row['kind'] == 'message':
        return messages.mapping(row['key'])
    raw = db.get_setting(row['key'])
    return raw or (db.get_setting(row['legacy_key']) if row.get('legacy_key') else None)


def private(resource):
    everyone = resource.guild.default_role
    return (resource.overwrites_for(everyone).view_channel is False or
            (getattr(resource, 'category', None) and resource.category.overwrites_for(everyone).view_channel is False))


async def public_message_channel(guild, channel):
    return await public_message_issue(guild, channel) is None


async def public_message_issue(guild, channel, *, publish=False):
    if channel not in guild.text_channels or channel.guild.id != guild.id:
        return 'Destination is not a verified text channel in this server.'
    everyone = guild.get_role(guild.id)
    parent_id = channel.category_id
    parent = guild.get_channel(parent_id) if parent_id is not None else None
    if everyone is None or guild.me is None or getattr(channel, 'nsfw', False):
        return 'The public destination or Host identity could not be verified.'
    if parent_id is not None:
        if not isinstance(parent, discord.CategoryChannel):
            return 'The parent category could not be verified.'
        inherited = parent.overwrites_for(everyone)
        if inherited.view_channel is False or inherited.read_message_history is False:
            return 'The parent category restricts public visibility or message history.'
    overwrite = channel.overwrites_for(everyone)
    for name in access.BOARD_READ:
        public = getattr(overwrite, name)
        if public is None:
            public = getattr(everyone.permissions, name)
        if not public:
            return 'The destination restricts public visibility or message history.'
    try:
        bot_member = await read_once(('message-permissions-member', guild.id), lambda: guild.fetch_member(guild.me.id))
    except (discord.HTTPException, TimeoutError):
        return 'Could not verify the Host member in Discord. Refresh the preview later.'
    if bot_member.id != guild.me.id:
        return 'The Host member identity did not match.'
    # Resolve effective permissions against the REST roles and channel overwrites
    # without changing the Discord gateway cache or reimplementing permission rules.
    bot_permissions = snapshot_permissions(guild, channel, bot_member)
    missing = access.missing(bot_permissions, access.BOARD_PUBLISH if publish else access.BOARD_READ)
    if missing:
        detail = access.channel_remediation(guild, channel, bot_member, missing) if publish else ''
        return ('Host lacks ' + ' and '.join(access.LABELS[flag] for flag in missing)
                + ' here. Review the Host bot role and its channel permissions.' + (' ' + detail if detail else ''))
    return None


def eligible(guild, row, resource):
    if row['kind'] == 'staff-role':
        return staff_access.valid(resource)
    if row['kind'] in ('role', 'bot-role'):
        from services.role_service import assignable
        return assignable(resource, guild) and (row['kind'] != 'bot-role' or all(m.bot for m in resource.members))
    # Explicit choice can reconnect a public channel outside its expected category,
    # but never turns an unknown private resource into a public one.
    parent = guild.get_channel(getattr(resource, 'category_id', None))
    hidden = (resource.overwrites_for(guild.default_role).view_channel is False or
              parent and parent.overwrites_for(guild.default_role).view_channel is False)
    return bool(hidden) == row['private']


def wire(resource):
    if hasattr(resource, 'content'):
        return (resource.id, messages.fingerprint(resource), resource.pinned)
    rights = sorted((str(target.id), value.pair()[0].value, value.pair()[1].value)
                    for target, value in getattr(resource, 'overwrites', {}).items())
    return (resource.id, resource.name, getattr(resource, 'category_id', None), rights,
            getattr(getattr(resource, 'permissions', None), 'value', None),
            getattr(resource, 'position', None), getattr(resource, 'hoist', None))


def target(guild, row):
    raw = db.get_setting(row['parent']) if row.get('parent') else None
    games_parent = row['parent'] == f'managed_category:{guild.id}:games'
    if games_parent:
        legacy = db.get_setting(f'managed_category:{guild.id}:gaming')
        if raw and legacy and raw != legacy:
            raise ServerMessageError('Games category mappings conflict. Review Server Structure.')
        raw = raw or legacy
    parent = guild.get_channel(int(raw)) if raw and raw.isdigit() else None
    if games_parent and raw and not isinstance(parent, discord.CategoryChannel):
        raise ServerMessageError('Saved Games category is unavailable. Review Server Structure.')
    from services import structure_adoption_service as runtime
    logical = f"game:{row['game_id']}" if row.get('game_id') else row['name']
    state = runtime.channel_state(guild, logical)
    if row['name'] == 'looking-for-group':
        from services.community_structure_service import lfg_target
        channel_id = db.get_setting(row['key'])
        channel = guild.get_channel(int(channel_id)) if channel_id and channel_id.isdigit() else None
        parent = lfg_target(guild, channel, parent)
    elif state and not state.get('deleted') and state.get('category_id') is not None:
        adopted = guild.get_channel(int(state['category_id']))
        if isinstance(adopted, discord.CategoryChannel):
            parent = adopted
    if row.get('game_id'):
        from services.game_channel_service import all_categories
        game = db.get_game_by_id(row['game_id'])
        room = guild.get_channel(game['channel_id']) if game and game.get('channel_id') else None
        try:
            known = all_categories(guild)
        except ValueError as exc:
            raise ServerMessageError('Game category mappings need review.') from exc
        existing_parent = next((p for p in known if room and room.category_id == p.id), None)
        if existing_parent:
            parent = existing_parent
    from services.channel_adoption_service import supported, placement
    if row['name'] in supported() and not state:
        _, parent = placement(guild, row['name'], row['label'], parent)
    if parent is not None and parent not in guild.categories:
        raise ServerMessageError('Recorded destination is not a category. Review /server reconcile.')
    if parent is not None and not row.get('private') and parent.overwrites_for(guild.default_role).view_channel is False:
        raise ServerMessageError('Recorded destination is private. Review the mapping; nothing is exposed.')
    return parent


def display_name(guild, row):
    from services import structure_adoption_service as runtime
    logical = f"game:{row['game_id']}" if row.get('game_id') else row['name']
    state = runtime.channel_state(guild, logical)
    if state and not state.get('deleted') and state.get('name'):
        return state['name']
    from services.channel_adoption_service import supported, placement
    if row['name'] in supported():
        return placement(guild, row['name'], row['label'], target(guild, row))[0]
    return row['label']


def rights(guild, row, resource):
    if row.get('game_id'):
        from services.game_channel_service import overwrites
        from services.role_service import game_role
        game = db.get_game_by_id(row['game_id'])
        try:
            if any(g['id'] != game['id'] and g.get('channel_id') == resource.id for g in db.get_all_games()):
                raise ValueError('Shared game channel mapping')
            role = game_role(guild, game['id'], game.get('role_id'), selectable_only=False)
        except ValueError as exc:
            raise ServerMessageError('Game role/channel ownership needs review; no permissions changed.') from exc
        return overwrites(guild, role, resource)
    from services.channel_change_service import safe_rights
    if row['name'] in {'server-log', 'games-log'}:
        from services.server_log_service import overwrites
        return overwrites(guild, resource)
    if row.get('existing_only'):
        import config
        from services.streamer_hub_service import overwrites, role
        enabled = config.STREAMER_HUB_ENABLED
        return overwrites(resource, public=enabled and row['name'] == 'stream-updates',
                          streamer=role(guild) if enabled and row['name'] != 'choose-streamers' else None)
    if row['kind'] == 'category' and row['name'] == 'partners-benefits':
        from services.support_service import partner_overwrites
        return partner_overwrites(resource)
    if row['kind'] == 'category' and row['name'] == 'affiliate-stats':
        from services.instant_gaming_service import overwrites
        return overwrites(guild, 'ig-purchases', resource.overwrites)
    if row['name'] in {'ig-purchases', 'ig-buyer-ranking', 'gaming-news', 'gaming-deals', 'free-games'}:
        return safe_rights(resource, row['name'])
    if row.get('private'):
        from cogs.suggestions import private_overwrites
        return private_overwrites(guild, resource)
    if row['name'] == 'introductions':
        return introductions_rights(guild, resource)
    if row['name'] in INTERACTIVE_BOARDS | STATIC_BOARDS:
        return safe_rights(resource, row['name'])
    return resource.overwrites


def introductions_rights(guild, resource):
    """#introductions is a normal member chat (member cards moved to #membercards).

    Undo only the everyone-role read-only bits an earlier Profile V2 build set;
    keep every other custom, staff or member overwrite.
    """
    result = {target: discord.PermissionOverwrite.from_pair(*value.pair())
              for target, value in resource.overwrites.items()}
    everyone = result.setdefault(guild.default_role, discord.PermissionOverwrite())
    everyone.send_messages = True
    for name in ('send_messages_in_threads', 'create_public_threads', 'add_reactions'):
        if getattr(everyone, name) is False:
            setattr(everyone, name, None)
    return result


def message_view(guild, key):
    state = managed.load(key)
    if state and state.get('customized'):
        return managed.render(state['buttons'])
    if key == f'central_guide:{guild.id}':
        from services.community_structure_service import guide_view
        return guide_view(guild)
    from cogs.server import managed_channel_view
    from services.support_service import support_sections, message_key, section_view
    for section, _, affiliate in support_sections():
        if key == message_key(guild, section):
            return section_view(section, affiliate)
    from services.role_panel_service import channel, message_keys, SECTIONS
    board = channel(guild)
    if board:
        keys = message_keys(guild, board)
        from cogs.roles import ChooseRolesHubView, RoleToggleView
        if key == keys['intro']: return ChooseRolesHubView()
        for section, group, _ in SECTIONS:
            if key == keys[section]: return managed.selector_default_view(key, RoleToggleView(group))
    if key.startswith('server_pinned_message_'):
        board = guild.get_channel(int(key.removeprefix('server_pinned_message_')))
        if board and alias(board.name) == 'welcome':
            from cogs.roles import OnboardingEntry
            return OnboardingEntry()
        return managed_channel_view(board) if board else None
    if key.startswith('choose_games_'):
        from cogs.games import ChooseGamesButtons, GameCategoryView
        from services.game_service import build_choose_games_sections, _choose_games_section_key
        if key == 'choose_games_message_id': return managed.selector_default_view(key, ChooseGamesButtons())
        for title, games in build_choose_games_sections():
            if key == messages.SECTION_PREFIX + _choose_games_section_key(title): return GameCategoryView(games)
    if key.startswith('suggestions_entry:'):
        from cogs.suggestions import SuggestionEntryView
        return SuggestionEntryView()
    if key.startswith('ticket_entry:'):
        from cogs.tickets import TicketEntry
        return TicketEntry()
    if key == f'applications_board:{guild.id}':
        from cogs.tickets import TeamRecruitmentBoard
        return TeamRecruitmentBoard()
    if key == f'temporary_voice_intro:{guild.id}':
        from cogs.voice_controls import VoiceManageEntry
        return VoiceManageEntry()
    if key.startswith('community_events:'):
        from cogs.lfg import build_lfg_hub_view
        return build_lfg_hub_view()
    if key == 'streamer_guide_message_id':
        import config
        from cogs.twitch_hub import HubView
        return HubView() if config.STREAMER_HUB_ENABLED else None
    return None


@measured('server_scan')
async def scan(guild, bot=None, *, fresh=False, message_keys=None, affected=None, verify_placement=False,
               bulk=False, template_staff=False):
    tenants.require_guild(guild.id)
    with read_scope():
        channels, roles = list(guild.channels), list(guild.roles)
        structure = affected is None or any(r['kind'] in ('text', 'voice', 'forum', 'category', 'order', 'message') for r in affected)
        role_check = affected is None or any(
            r['kind'] in ('role', 'bot-role', 'message') or 'create_overwrites' in r
            or r['name'] in REUSE_ALIASES for r in affected)
        if not channels or (fresh and structure):
            ids = {r.id for row in affected or [] if row['kind'] in ('text', 'voice', 'forum') for r in row['candidates']}
            ids.update(r.category_id for row in affected or [] if row['kind'] in ('text', 'voice', 'forum')
                       for r in row['candidates'] if r.category_id is not None)
            for row in affected or []:
                if row['kind'] == 'message':
                    ids.add(row['channel'].id)
                    if row['channel'].category_id is not None:
                        ids.add(row['channel'].category_id)
            for row in affected or []:
                try: parent = target(guild, row) if row.get('parent') else None
                except ServerMessageError: parent = None
                if parent: ids.add(parent.id)
            targeted = (not verify_placement and affected and ids and len(ids) <= 2 and hasattr(guild, 'fetch_channel')
                        and all((r['kind'] in ('text', 'voice', 'message')
                                and r['resource'] is not None and str(r['resource'].id) == r['raw']) for r in affected))
            if targeted:
                async def fetch(cid):
                    try: return await read_once(('channel', cid), lambda: guild.fetch_channel(cid))
                    except discord.NotFound: return None
                updates = await gather_reads([fetch(cid) for cid in ids])
                channels = [c for c in channels if c.id not in ids] + [c for c in updates if c is not None]
            else:
                # Discovery/adoption, category/order and creation need a fresh candidate inventory.
                channels = await read_once(('channels', guild.id), lambda: channel_inventory.fetch(guild))
                for opaque_id in getattr(channels, 'opaque_ids', ()):
                    if messages.runtime_reference_locations(opaque_id, '', localized_channel_guild=guild.id):
                        raise ServerMessageError('Opaque Discord resource has a saved reference; manual review required.')
        if (not roles or fresh and role_check) and hasattr(guild, 'fetch_roles'):
            roles = await read_once(('roles', guild.id), guild.fetch_roles)
        snapshot = GuildSnapshot(guild, channels, roles)
        with db.read_only():
            rows = await _scan(snapshot, bot, message_keys=message_keys, verify_placement=verify_placement,
                               bulk=bulk, template_staff=template_staff)
            if snapshot.opaque_channel_ids:
                for row in rows:
                    row['raw_channel_count'] = channel_inventory.total_count(snapshot)
            return rows


async def _scan(guild, bot, *, message_keys=None, protected=None, verify_placement=False, bulk=False,
                template_staff=False):
    from services.role_service import normalize_role_name
    from services.structure_adoption_service import channel_mapping
    if protected is None:
        from services.server_configuration_preview import skill_configuration
        protected, _ = skill_configuration(guild)
    from services.shared_event_category import (BOARDS, shared_id, owned_ids, safe_board,
        is_skill_channel, blocked_destination, voice_parent, safe_voice_board)
    owned = owned_ids(guild)
    shared = shared_id(guild, owned=owned)
    rows = definitions(guild)
    if bulk and template_staff:
        rows.append(dict(key=staff_access.key(guild), kind='staff-role', name='gamerhq-staff',
                         label=staff_access.ROLE_NAME, aliases=set(), parent=None))
    for row in rows:
        kind = row['kind']
        collection = (guild.roles if kind in ('role', 'bot-role', 'staff-role') else guild.categories if kind == 'category'
                      else getattr(guild, 'voice_channels', []) if kind == 'voice'
                      else getattr(guild, 'forum_channels', []) if kind == 'forum' else guild.text_channels)
        raw = mapped(row)
        existing = next((r for r in collection if str(r.id) == raw), None)
        candidates = [existing] if existing else [r for r in collection if (normalize_role_name(r.name) if kind == 'role' else alias(r.name)) in row['aliases']]
        if kind == 'staff-role' and not raw:
            candidates = [role for role in collection if role.name.strip().casefold() == staff_access.ROLE_NAME.casefold()]
        if kind == 'text' and not existing:
            import config
            fallback_keys = {'welcome': f'onboarding:{guild.id}:welcome', 'newbies': f'onboarding:{guild.id}:newbies',
                             'bot-commands': 'server_community_commands_channel_id', 'mod-commands': 'server_staff_commands_channel_id'}
            fallback = db.get_setting(fallback_keys[row['name']]) if row['name'] in fallback_keys else None
            if row['name'] == 'choose-your-games': fallback = str(config.CHOOSE_GAMES_CHANNEL_ID or '')
            found = next((r for r in collection if str(r.id) == fallback), None)
            if found and found not in candidates: candidates.append(found)
        if existing and existing not in candidates: candidates.append(existing)
        review_aliases = REUSE_ALIASES.get(row['name'], ()) if kind in ('text', 'voice') else ()
        review_candidates = [r for r in collection if alias(r.name) in review_aliases] if not existing else []
        candidates.extend(r for r in review_candidates if r not in candidates)
        safe = [r.id for r in candidates if eligible(guild, row, r)]
        try:
            expected_parent = target(guild, row) if row.get('parent') else None
            placement_error = False
        except (ServerMessageError, ValueError, KeyError):
            expected_parent, placement_error = None, True
        status = 'EXACT_MATCH' if existing else 'STALE' if raw else 'MISSING'
        if not existing and candidates:
            expected_names = next((r['aliases'] for r in rows if r['key'] == row.get('parent')), set())
            expected_names = expected_names | row.get('former_parents', frozenset())
            placed = (not row.get('parent') or (len(candidates) == 1 and candidates[0].category and
                      (candidates[0].category == expected_parent or alias(candidates[0].category.name) in expected_names)))
            status = 'SAFE_ADOPTION' if len(candidates) == 1 and len(safe) == 1 and placed else 'AMBIGUOUS'
        if kind == 'forum':
            # A different channel type or a second same-name resource must not
            # be silently converted, adopted, or duplicated.
            conflicts = [c for c in guild.channels
                         if not isinstance(c, discord.CategoryChannel)
                         and alias(c.name) in row['aliases']
                         and (existing is None and c not in candidates or
                              existing is not None and c.id != existing.id)]
            if conflicts or (raw and existing is None) or (existing and not safe):
                placement_error = True
                row['reason'] = 'Forum identity, type or visibility needs review; no duplicate will be created.'
            elif not existing and not candidates and community_forums.creation_issue(guild):
                placement_error = True
                row['reason'] = community_forums.creation_issue(guild)
        if row.get('legacy_key'):
            canonical = db.get_setting(row['key'])
            legacy = db.get_setting(row['legacy_key'])
            # A recorded category is preserved even when temporarily unavailable.
            # Conflicting records or a tombstone must be resolved before setup.
            removed = any(db.get_setting(f'managed_category_removed:{guild.id}:{name}') == '1'
                          for name in ('games', 'gaming'))
            placement_error |= bool((canonical and legacy and canonical != legacy)
                                    or (raw and existing is None) or (removed and existing is None))
        shared_parent = (kind == 'category' and row['name'] == 'events' and existing is not None
                         and existing.id == shared and len(candidates) == 1)
        shared_board = kind == 'text' and row['name'] in BOARDS
        voice_board = kind == 'text' and row['name'] == 'manage-voice'
        verified_voice_parent = voice_parent(guild, protected, owned=owned) if voice_board else None
        voice_destination = bool(verified_voice_parent and expected_parent
                                 and verified_voice_parent.id == expected_parent.id)
        if voice_board and (candidates or raw) and not (
                voice_destination and existing and len(candidates) == 1
                and safe_voice_board(guild, existing, protected, owned=owned)):
            placement_error = True
            row['reason'] = 'Manage Voice identity or parent needs manual review'
        def protected_candidate(resource):
            if shared_parent and resource.id == shared:
                return False
            if is_skill_channel(resource, owned) or resource.id in protected:
                return True
            return (getattr(resource, 'category_id', None) in protected
                    and not (shared_board and shared is not None
                             and safe_board(guild, row['name'], resource, shared, owned))
                    and not (voice_board and voice_destination
                             and safe_voice_board(guild, resource, protected, owned=owned)))
        if (expected_parent and expected_parent.id in protected
                and not (shared_board and expected_parent.id == shared)
                and not (voice_board and voice_destination)
                or any(protected_candidate(r) for r in candidates)):
            placement_error = True
            row['skill_protected'] = True
            row['reason'] = 'Skill-owned resource or destination'
        if shared_parent:
            row['shared_event_parent'] = True
        if existing and review_aliases and alias(existing.name) != row['name'] and any(
                r.id != existing.id and alias(r.name) == row['name'] for r in collection):
            placement_error = True
            row['reason'] = 'A different channel already uses the intended name'
        if review_aliases and candidates and (not existing or verify_placement):
            access_issue = None
            for candidate in candidates:
                if candidate.id not in safe:
                    continue
                everyone = guild.get_role(guild.id)
                permission = 'read_message_history' if kind == 'text' else 'connect'
                parent_id = candidate.category_id
                if everyone is None or parent_id is not None and guild.get_channel(parent_id) is None:
                    access_issue = 'Existing channel parent or @everyone role could not be verified'
                    safe.remove(candidate.id)
                    continue
                access = snapshot_permissions(guild, candidate, everyone)
                if not (access.view_channel and getattr(access, permission)):
                    access_issue = ('Existing channel needs verified @everyone View Channel and '
                                    + ('Read Message History' if kind == 'text' else 'Connect'))
                    safe.remove(candidate.id)
                    continue
                if existing:
                    if channel_mapping(guild, candidate.id) != row['name']:
                        safe.remove(candidate.id)
                else:
                    references = messages.runtime_reference_locations(
                        candidate.id, row['key'], limit=8 if bulk else 1, localized_channel_guild=guild.id)
                    if references:
                        access_issue = 'Existing channel has saved references that need ownership review'
                        if bulk:
                            row.setdefault('candidate_references', {})[candidate.id] = references
                        safe.remove(candidate.id)
            if (review_candidates or not safe) and not placement_error:
                status = 'AMBIGUOUS'
                row['reason'] = ('Select the intended existing channel' if safe
                                 else (access_issue if bulk and len(candidates) == 1 and access_issue
                                       else 'Existing channel ownership or access needs review'))
        if placement_error: safe, status = [], 'AMBIGUOUS'
        row.update(raw=raw, candidates=candidates, safe=safe, status=status,
                   signature=[wire(r) for r in candidates], resource=existing)
        if kind in ('text', 'voice', 'forum'):
            row['destination'] = expected_parent
            row['signature'].extend(('parent', wire(parent)) for r in candidates
                                    if (parent := guild.get_channel(getattr(r, 'category_id', None))))
            row['signature'].append(('destination', wire(expected_parent) if expected_parent else None))
            row['signature'].append(('desired', db.get_setting(f"managed_channel_state:{guild.id}:{row['name']}")))
            if voice_board:
                row['signature'].append(('voice-parent-proof', voice_destination,
                    db.get_setting(f'managed_channel:{guild.id}:create-voice')))
            if kind == 'forum':
                row['signature'].append(('forum-community', 'COMMUNITY' in getattr(guild, 'features', ())))
                if existing:
                    row['signature'].append(('forum-config', tuple((tag.id, tag.name, tag.moderated) for tag in existing.available_tags),
                                             existing.flags.require_tag, existing.default_layout.value,
                                             existing.default_auto_archive_duration, existing.topic))
            if verify_placement and review_aliases and status == 'EXACT_MATCH' and existing.id in safe:
                row['placement_name'] = display_name(guild, row)
                row['signature'].append(('placement_name', row['placement_name']))
        if (not bulk and status == 'MISSING' and not row.get('existing_only')
                and (row.get('private') or initial_public_feed(row) or voice_board or kind == 'forum')):
            blank = SimpleNamespace(guild=guild, name=row['label'], id=0, category=expected_parent,
                                    overwrites={}, overwrites_for=lambda _: discord.PermissionOverwrite())
            policy = (setup_policy(guild, row, expected_parent) if voice_board or kind == 'forum' else
                      initial_feed_policy(guild, row) if initial_public_feed(row) else rights(guild, row, blank))
            row['create_overwrites'] = policy
            row['signature'].append(('policy', sorted(
                (principal.id, allow.value, deny.value)
                for principal, overwrite in policy.items() for allow, deny in [overwrite.pair()])))
    if bulk:
        member = (await read_once(('bulk-setup-member', guild.id), lambda: guild.fetch_member(guild.me.id))
                  if guild.me else None)
        return bulk_plan(guild, rows, member, template_staff=template_staff)
    warnings = []
    from services.channel_adoption_service import order_plans
    from services.community_structure_service import event_order
    known_channels = {r['resource'].id for r in rows if r['kind'] == 'text' and r['resource']
                      and not r.get('skill_protected')}
    known_categories = {r['resource'].id: r['resource'] for r in rows if r['kind'] == 'category' and r['resource']}
    try:
        from services.game_channel_service import order_plan
        plans = order_plans(guild, guild.channels) + [event_order(guild, guild.channels)] + order_plan(guild)
        for current, ordered in plans:
            if not current or current[0].category_id not in known_categories: continue
            category = known_categories[current[0].category_id]
            if category.id in protected and category.id != shared:
                continue
            # Preserve unknown siblings' relative order; submit positions for managed IDs only.
            if [c.id for c in current if c.id not in known_channels] != [c.id for c in ordered if c.id not in known_channels]: continue
            positions = [{'id': c.id, 'position': i} for i, c in enumerate(ordered) if c.id in known_channels]
            if not positions: continue
            rows.append(dict(key=f'order:{category.id}', kind='order', name='order', label=category.name + ' channel order',
                             status='EXACT_MATCH', resource=category, raw=str(category.id), candidates=[], safe=[],
                             signature=[wire(c) for c in current] + [positions], positions=positions,
                             changed=[c.id for c in current] != [c.id for c in ordered]))
    except ServerMessageError:
        warnings.append('Channel order: link ambiguous categories/channels before repair.')
    if message_keys is None or message_keys:
        defaults = managed.canonical_boards(guild, bot, warnings=warnings, defaults=True)
        boards = managed.canonical_boards(guild, bot, warnings=warnings)
        jobs = [inspect_message(guild, key, channel, content, defaults.get(key, (None, content))[1], boards=boards)
                for key, (channel, content) in boards.items()
                if (message_keys is None or key in message_keys) and channel in guild.text_channels
                and not blocked_destination(guild, channel, protected, shared=shared, owned=owned)]
        rows.extend(await gather_reads(jobs))
    for warning in dict.fromkeys(warnings):
        rows.append(dict(key=warning, kind='warning', name=warning, label=warning, status='AMBIGUOUS',
                         candidates=[], safe=[], raw=None, resource=None, signature=[]))
    return rows


class BulkPolicyError(ServerMessageError):
    """An owner-safe, locally generated permission diagnostic."""


def bulk_policy_issue(policy, permissions, *, destination=None):
    # Discord requires every explicit allow AND deny in a create request to
    # be within the bot's guild permissions. Never strip bits and create anyway.
    if permissions.administrator:
        return None
    requested = 0
    for overwrite in policy.values():
        allow, deny = overwrite.pair()
        requested |= allow.value | deny.value
    manage_roles = discord.Permissions(manage_roles=True).value
    if requested & manage_roles:
        return 'Only a Discord administrator can set a Manage Roles overwrite'
    missing = requested & ~permissions.value
    if missing:
        names = [name.replace('_', ' ').title() for name, enabled in discord.Permissions(missing) if enabled]
        return 'Host lacks guild permissions required by the overwrite: ' + ', '.join(names or ['unknown permission'])
    if destination is not None and (missing := requested & ~destination.value):
        names = [name.replace('_', ' ').title() for name, enabled in discord.Permissions(missing) if enabled]
        return ('Destination does not grant Host the requested overwrite flags: '
                + ', '.join(names or ['unknown permission'])
                + '. Review category access or use a parent that already provides the required read-only policy.')
    return None


def verify_bulk_private_policy(guild, row, policy, *, existing=False):
    if not row.get('private'):
        return
    from services.onboarding_service import is_staff
    allowed = {principal.id for principal, overwrite in policy.items() if overwrite.view_channel is True}
    roles = staff_access.creation_roles(guild)
    if existing:
        roles += [role for role in guild.roles if is_staff(role)]
    staff = {role.id for role in roles}
    if not allowed & staff:
        raise BulkPolicyError('No verified Staff role has access under the current policy')
    permitted = staff | {guild.me.id}
    if row['name'] in {'affiliate-stats', 'ig-purchases', 'ig-buyer-ranking'}:
        from services.instant_gaming_service import configured_bot
        publisher = configured_bot(guild)
        if publisher is None:
            raise BulkPolicyError('Verify the installed Instant Gaming bot in /server manage → Community Features → Integrations')
        permitted.add(publisher.id)
    if allowed - permitted:
        raise BulkPolicyError('Private policy grants access to an unverified principal')


def bulk_error_reason(error):
    if isinstance(error, BulkPolicyError):
        return str(error)
    if isinstance(error, discord.RateLimited):
        return 'Discord rate limit reached; open a fresh preview later'
    if isinstance(error, discord.HTTPException):
        status, code = error.status, error.code
        if status == 429:
            detail = 'Discord rate limit reached; open a fresh preview later'
        elif status == 403:
            detail = 'Discord refused access; review the Host permissions and role hierarchy'
        elif status == 400:
            detail = 'Discord rejected the request; review the resource policy and API code'
        elif status >= 500:
            detail = 'Discord service error; check the inventory before retrying'
        else:
            detail = 'Discord rejected the request; check the inventory before retrying'
        return f'{detail} (HTTP {status}, code {code})'
    if isinstance(error, TimeoutError):
        return 'Request timed out; check the inventory before retrying'
    if isinstance(error, sqlite3.Error):
        return 'Database mapping could not be saved; check the inventory before retrying'
    if isinstance(error, ServerMessageError):
        return 'Resource ownership or setup policy needs review'
    return 'Unexpected setup error; review the sanitized Host log before retrying'


def initial_feed_policy(guild, row):
    if guild.me is None:
        raise ServerMessageError('Host bot identity needs review.')
    public = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                                         **dict.fromkeys(FEED_POSTING, False))
    if row['name'] == 'gaming-deals':
        public.use_application_commands = True
    return {guild.default_role: public,
            guild.me: discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=True)}


def initial_public_feed(row):
    return (row['kind'] == 'text' and row['name'] in PUBLIC_FEEDS or
            row['kind'] == 'category' and row['name'] == 'partners-benefits')


def setup_policy(guild, row, parent=None):
    if row['kind'] == 'forum':
        # Preserve the reviewed parent policy; never add broad member grants.
        return {principal: copy(overwrite) for principal, overwrite in parent.overwrites.items()} if parent else {}
    if initial_public_feed(row) and not row.get('private'):
        return initial_feed_policy(guild, row)
    blank = SimpleNamespace(guild=guild, name=row['label'], id=0, category=parent,
                            overwrites={}, overwrites_for=lambda _: discord.PermissionOverwrite())
    policy = rights(guild, row, blank)
    if row.get('private') and db.get_setting(staff_access.key(guild)) is not None:
        from services.onboarding_service import is_staff
        for principal in tuple(policy):
            if principal in guild.roles and is_staff(principal):
                policy.pop(principal)
        role = staff_access.mapped_role(guild)
        if role:
            policy[role] = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                send_messages=row['name'] not in {'affiliate-stats', 'ig-purchases', 'ig-buyer-ranking', 'server-log', 'games-log'})
    # Bulk setup creates structure only. Leave message moderation to its
    # existing permission flows and preserve all other policy bits.
    for overwrite in policy.values():
        if overwrite.manage_messages is True:
            overwrite.manage_messages = None
    if row.get('private') and (
            policy.get(guild.default_role, discord.PermissionOverwrite()).view_channel is not False
            or guild.me is None
            or policy.get(guild.me, discord.PermissionOverwrite()).view_channel is not True):
        raise ServerMessageError('Private permissions need review')
    return policy


def policy_signature(policy, *, exclude=()):
    return sorted((principal.id, *[value.value for value in overwrite.pair()])
                  for principal, overwrite in policy.items() if principal.id not in exclude)


def inherits_read_only_policy(guild, inherited, desired):
    """Accept extra restrictions and redundant public grants without widening access."""
    everyone, host = guild.default_role, guild.me
    if host is None or set(desired) != {everyone, host}:
        return False
    public_allow, public_deny = (p.value for p in desired[everyone].pair())
    parent_allow, parent_deny = (
        p.value for p in inherited.get(everyone, discord.PermissionOverwrite()).pair())
    if (parent_allow & ~public_allow or public_deny & ~parent_deny or public_allow & parent_deny
            or public_allow & ~(parent_allow | everyone.permissions.value)
            or inherited.get(host) != desired[host]):
        return False
    # A role allow wins over other role denies. Limit added role grants to bits
    # the parent already explicitly grants everyone, and reject member exceptions.
    for target, overwrite in inherited.items():
        if target == everyone or target == host:
            continue
        allow, deny = (p.value for p in overwrite.pair())
        if target not in guild.roles or allow & ~parent_allow or deny & public_allow:
            return False
    return True


def feed_inherits_parent(row, parent, policy):
    return bool(row['name'] in PUBLIC_FEEDS and not row.get('private') and parent is not None
                and inherits_read_only_policy(row['bulk_guild'], parent.overwrites, policy))


def verified_feed_policy(guild, row, channel, parent):
    desired = setup_policy(guild, row, parent)
    return (policy_signature(channel.overwrites) == policy_signature(desired)
            or (policy_signature(channel.overwrites) == policy_signature(parent.overwrites)
                and inherits_read_only_policy(guild, channel.overwrites, desired)))


def bulk_destination_permissions(guild, parent, member):
    if parent is not None and member is not None and hasattr(parent, 'permissions_for'):
        return snapshot_permissions(guild, parent, member)
    return None


def bulk_destination_issue(permissions):
    if permissions is not None:
        absent = access.missing(permissions, ('view_channel', 'manage_channels'))
        if absent:
            return 'Host needs effective ' + access.permission_names(absent) + ' on the destination category'
    return None


def feed_creation_evidence(parent, member, policy, effective):
    """Describe the request using permission masks and Discord IDs only."""
    destination = (f'ID {parent.id}' if parent is not None else 'pending')
    access = ('unavailable' if effective is None else
              f'View Channel={effective.view_channel}, Manage Channels={effective.manage_channels}')
    def role_position(role):
        return f'role {role.id} at position {role.position}' if isinstance(getattr(role, 'position', None), int) else 'role position unavailable'

    targets = []
    for principal, overwrite in sorted(policy.items(), key=lambda item: item[0].id):
        if isinstance(principal, discord.Role):
            target = role_position(principal)
        else:
            target_member = member if member and principal.id == member.id else principal
            target = f'member {principal.id} ({role_position(getattr(target_member, "top_role", None))})'
        allow, deny = overwrite.pair()
        requested = allow | deny
        names = ', '.join(name for name, enabled in requested if enabled)
        targets.append(f'{target} allow={allow.value} deny={deny.value} ({names or "no flags"})')
    inherited = ('unavailable' if parent is None else
                 ', '.join(f'{rid} allow={allow} deny={deny}' for rid, allow, deny in policy_signature(parent.overwrites)) or 'none')
    return (f'Destination {destination} ({access}). Host {role_position(getattr(member, "top_role", None))}. '
            f'requested overwrites: {", ".join(targets) or "none"}. Parent overwrites: {inherited}. '
            'Discord 50013 does not identify a rejected overwrite. Role positions are inventory evidence.')


def bulk_plan(guild, rows, member, *, template_staff=False):
    """Classify the same reconciliation inventory before the owner confirms."""
    order = {'role': 0, 'bot-role': 0, 'staff-role': 0, 'category': 1, 'text': 2, 'voice': 2, 'forum': 2}
    rows = sorted(rows, key=lambda row: (order[row['kind']], row['key']))
    reviewed = {}
    permissions = discord.Permissions.none()
    if member:
        member = copy(member)
        member.guild = SimpleNamespace(id=guild.id, owner_id=guild.owner_id,
                                       default_role=guild.get_role(guild.id), get_role=guild.get_role)
        permissions = member.guild_permissions
    for row in rows:
        row.update(bulk_action='skip', bulk_guild=guild, bulk_permissions=permissions, bulk_member=member)
        reviewed[row['key']] = row
        if row.get('optional') or row.get('existing_only'):
            row['reason'] = 'Outside bulk setup'
            continue
        kind, status = row['kind'], row['status']
        role = kind in ('role', 'bot-role', 'staff-role')
        candidates = row['candidates']
        match = candidates[0] if len(candidates) == 1 else None
        if match and match.id in row['safe']:
            if role and (not permissions.manage_roles or not access.role_below_host(match, member)):
                row['reason'] = ('Host lacks Manage Roles' if not permissions.manage_roles else
                                 'The mapped role must be editable and below the Host bot role in Server Settings → Roles')
                continue
            if any(other['key'] != row['key'] and
                   (str(match.id) == other['raw'] or any(item.id == match.id for item in other['candidates']))
                   for other in rows):
                row['reason'] = 'Resource is shared by competing mappings'
                continue
            try:
                if row['name'] in PUBLIC_FEEDS and status != 'EXACT_MATCH':
                    parent = reviewed.get(row['parent'])
                    destination = guild.get_channel(parent['bulk_id']) if parent and parent.get('bulk_id') else None
                    if destination is None or match.category_id != destination.id or (
                            not verified_feed_policy(guild, row, match, destination)):
                        raise BulkPolicyError('Existing feed needs a verified feed policy before linking.')
                if kind == 'staff-role' and status != 'EXACT_MATCH' and match.name != staff_access.ROLE_NAME:
                    raise BulkPolicyError('A similarly named role exists. Review it before linking or creating a Staff role.')
                if kind == 'staff-role' and status != 'EXACT_MATCH':
                    if messages.runtime_reference_locations(match.id, row['key'], localized_channel_guild=guild.id):
                        raise BulkPolicyError('This role has another saved use. Review its ownership first.')
                elif status != 'EXACT_MATCH' and row['name'] not in REUSE_ALIASES:
                    messages.assert_unreferenced(match.id, row['key'])
                if kind == 'bot-role' and match.permissions.value:
                    raise ServerMessageError('Bot grouping role has existing grants')
                if row.get('private'):
                    parent = reviewed.get(row['parent'])
                    if row['parent'] and (not parent or parent['bulk_action'] != 'reuse'
                                          or match.category_id != parent.get('bulk_id')):
                        raise BulkPolicyError('Existing private parent mapping or placement needs review')
                    if match.overwrites_for(guild.default_role).view_channel is not False:
                        raise BulkPolicyError('Existing private resource needs an explicit @everyone view deny')
                    if db.get_setting(staff_access.key(guild)) is None:
                        policy = setup_policy(guild, row, row.get('destination'))
                        verify_bulk_private_policy(guild, row, policy)
                        allowed = {principal.id for principal, overwrite in policy.items() if overwrite.view_channel is True}
                        if any(overwrite.view_channel is True and principal.id not in allowed
                               for principal, overwrite in match.overwrites.items()):
                            raise BulkPolicyError('Existing private resource grants access outside the reviewed policy')
                    else:
                        verify_bulk_private_policy(guild, row, match.overwrites, existing=True)
            except BulkPolicyError as exc:
                row['reason'] = str(exc)
                continue
            except (ServerMessageError, ValueError):
                row['reason'] = 'Existing ownership or permissions need review'
                continue
            if status in ('EXACT_MATCH', 'SAFE_ADOPTION'):
                row.update(bulk_action='reuse', bulk_id=match.id)
                continue
            if row['name'] in REUSE_ALIASES and alias(match.name) in REUSE_ALIASES[row['name']]:
                row.update(bulk_action='choose', bulk_id=match.id)
                continue
        if status != 'MISSING' or candidates:
            if not row.get('reason'):
                if kind == 'staff-role':
                    row['reason'] = 'Staff role ID, ownership or zero guild permissions could not be verified.'
                elif status == 'STALE' or row['raw'] and row['resource'] is None:
                    row['reason'] = 'Saved resource ID could not be verified in the current inventory'
                elif len(candidates) > 1:
                    row['reason'] = 'Multiple existing candidates need an explicit ownership review'
                elif candidates and not row['safe']:
                    row['reason'] = ('Existing role is outside the Host hierarchy or has an unsafe assignment'
                                     if role else 'Existing resource visibility conflicts with its intended policy')
                elif candidates:
                    row['reason'] = 'Existing resource placement or ownership could not be verified'
                else:
                    row['reason'] = 'Saved resource or destination needs review'
            continue
        if role:
            if permissions.manage_roles:
                row['bulk_action'] = 'create'
            else:
                row['reason'] = 'GamerHQ needs Manage Roles'
            continue
        if not permissions.manage_channels:
            row['reason'] = 'Host lacks Manage Channels'
            continue
        if row.get('private') and not permissions.manage_roles:
            row['reason'] = 'Host lacks Manage Roles for this private resource'
            continue
        parent = reviewed.get(row['parent'])
        if row['parent'] and (not parent or parent['bulk_action'] not in ('reuse', 'create')
                              or (row['destination'] and row['destination'].id != parent.get('bulk_id'))):
            row['bulk_blocked'] = True
            row['reason'] = 'Parent category needs review' + (f": {parent['label']}" if parent else '')
            continue
        if row.get('private') and template_staff and not staff_access.mapped_role(guild):
            row['reason'] = 'Confirm the GamerHQ Staff role first, then open a fresh preview for private areas.'
            continue
        destination = guild.get_channel(parent['bulk_id']) if parent and parent.get('bulk_id') else None
        effective = bulk_destination_permissions(guild, destination, member)
        destination_issue = bulk_destination_issue(effective)
        try:
            policy = setup_policy(guild, row, destination)
            if row['name'] in {'gaming-deals', 'gaming-news'}:
                row['feed_creation_evidence'] = feed_creation_evidence(destination, member, policy, effective)
            if destination_issue:
                raise BulkPolicyError(destination_issue)
            verify_bulk_private_policy(guild, row, policy)
            inherits = feed_inherits_parent(row, destination, policy)
            issue = bulk_policy_issue({} if inherits else policy, permissions,
                                      destination=effective if row['name'] in PUBLIC_FEEDS else None)
            if issue:
                raise BulkPolicyError(issue)
            row['create_overwrites'] = policy
            if row['name'] in PUBLIC_FEEDS:
                row['inherit_parent'] = inherits
                row['reason'] = ('Inherit the verified parent category policy; no channel overwrites will be submitted.'
                                 if inherits else 'Create with read-only member access and Host posting only. Publisher access is configured separately.')
        except BulkPolicyError as exc:
            row['reason'] = str(exc)
            continue
        except (ServerMessageError, ValueError):
            row['reason'] = 'Creation permissions need review'
            continue
        row['signature'].append(('bulk-policy', policy_signature(row['create_overwrites'])))
        if row['name'] in PUBLIC_FEEDS:
            row['signature'].append(('inherit-parent', row['inherit_parent'],
                                     policy_signature(destination.overwrites) if destination else None))
        row['bulk_action'] = 'create'
    return rows


BULK_DECISIONS = {
    'create': 'Create',
    'reuse': 'Link existing',
    'choose': 'Choose reuse',
    'configured': 'Already configured',
    'skip': 'Skip by policy',
    'blocked': 'Blocked by parent',
    'review': 'Needs review',
}


def bulk_decision(row, choices):
    action = row['bulk_action']
    if action == 'choose' and choices.get(row['key']) == row['bulk_id']:
        return 'reuse'
    if action == 'reuse' and row['status'] == 'EXACT_MATCH':
        return 'configured'
    if action == 'skip' and not (row.get('optional') or row.get('existing_only')):
        return 'blocked' if row.get('bulk_blocked') else 'review'
    return action


def bulk_preview_report(draft, choices, *, classify=bulk_decision, labels=None):
    """Serialize the existing owner-only preview without making another Discord request."""
    if draft.get('scope') != 'bulk' or draft['mode'] != 'setup':
        raise ValueError('Bulk setup preview required')

    def single_line(value):
        return ' '.join(str(value).split())

    rows = draft['rows']
    by_key = {row['key']: row for row in rows}
    decisions = [classify(row, choices) for row in rows]
    labels = labels or BULK_DECISIONS
    lines = [
        ('GamerHQ Setup All Missing — read-only preview' if classify is bulk_decision
         else 'Structure decisions only — managed entry points are listed separately'),
        f"Guild ID {draft['guild_id']} · {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(draft['created']))}",
        f'{len(rows)} resource decisions. Confirmation requires a fresh preview and revalidation.',
        ' · '.join(f'{label}: {decisions.count(key)}' for key, label in labels.items() if key in decisions),
    ]
    if rows and any(row.get('private') for row in rows):
        from services.staff_access import creation_roles
        guild = rows[0]['bulk_guild']
        roles = [role for role in guild.roles if not role.is_default() and not role.managed]
        staff = creation_roles(guild)
        lines.append('Staff roles verified by the current policy: ' + (', '.join(
            f'{single_line(role.name)} (ID {role.id})' for role in sorted(staff, key=lambda role: role.id)) or 'none'))
        for role in sorted(roles, key=lambda role: role.id):
            if role not in staff and set(alias(role.name).split('-')) & {'staff', 'moderator', 'mod', 'admin', 'administrator'}:
                lines.append(f'Staff-named role without verified authority: {single_line(role.name)} (ID {role.id})')
    for number, (row, decision) in enumerate(zip(rows, decisions), 1):
        lines.extend(('', f"{number}. [{labels[decision]}] {single_line(row['label'])} ({row['kind']})",
                      f"   Inventory status: {row['status']}"))
        if row.get('reason') and (decision not in ('create', 'configured', 'reuse') or row['name'] in PUBLIC_FEEDS):
            lines.append(f"   Reason: {single_line(row['reason'])}")
        if decision == 'choose' and choices.get(row['key']) == 0:
            lines.append('   Existing channel left unselected for this preview.')
        if row.get('raw'):
            mapped_id = str(row['raw'])
            lines.append(f"   Saved ID: {mapped_id if mapped_id.isdecimal() else 'invalid saved value'}")
        if row.get('bulk_id') and decision in ('reuse', 'configured'):
            lines.append(f"   Verified resource ID: {row['bulk_id']}")
        if row['kind'] == 'staff-role' and row.get('bulk_id') and decision in ('reuse', 'configured'):
            role = guild.get_role(row['bulk_id']) if (guild := row.get('bulk_guild')) else None
            if role is not None:
                lines.append(f'   Guild-wide permissions: {role.permissions.value}')
                lines.append('   Role holders: ' + (str(len(role.members)) if getattr(guild, 'chunked', False)
                                                    else 'not verified by the cached member inventory'))
        if row.get('parent'):
            parent = by_key.get(row['parent'])
            if parent:
                parent_decision = classify(parent, choices)
                lines.append(f"   Parent: {single_line(parent['label'])} [{labels[parent_decision]}]")
                if parent.get('bulk_id'):
                    lines.append(f"   Verified parent ID: {parent['bulk_id']}")
                if decision == 'blocked' and parent.get('reason'):
                    lines.append(f"   Parent reason: {single_line(parent['reason'])}")
            else:
                lines.append('   Parent: missing from this plan; review the saved destination.')
        for candidate in sorted(row['candidates'], key=lambda item: item.id):
            verified = 'verified for reuse' if candidate.id == row.get('bulk_id') else 'unverified for reuse'
            label = single_line(getattr(candidate, 'name', row['label']))
            location = getattr(candidate, 'category_id', None)
            lines.append(f'   Candidate: {label} · ID {candidate.id} · {verified}'
                         + (f' · current category ID {location}' if location else ''))
            for reference in row.get('candidate_references', {}).get(candidate.id, ()):
                lines.append(f'     Saved reference: {reference}')
        if row.get('feed_creation_evidence'):
            lines.append(f"   {row['feed_creation_evidence']}")
        if decision == 'create' and row.get('private'):
            grants = sum(overwrite.view_channel is True for overwrite in row['create_overwrites'].values())
            lines.append(f'   Private policy: @everyone view denied; {grants} verified access grants.')
    return '\n'.join(lines) + '\n'


def confirmed_setup_policy(row, added_roles, parent=None):
    guild = row['bulk_guild']
    effective = bulk_destination_permissions(guild, parent, row['bulk_member'])
    issue = bulk_destination_issue(effective)
    if issue:
        raise BulkPolicyError(issue)
    policy = setup_policy(guild, row, parent)
    verify_bulk_private_policy(guild, row, policy)
    issue = bulk_policy_issue({} if row.get('inherit_parent') else policy, row['bulk_permissions'],
                              destination=effective if row['name'] in PUBLIC_FEEDS else None)
    if issue:
        raise BulkPolicyError(issue)
    if policy_signature(policy, exclude=added_roles) != policy_signature(row['create_overwrites'], exclude=added_roles):
        raise BulkPolicyError('Creation permissions changed during setup; review a fresh preview')
    return policy


def component_payload_matches(actual, expected):
    # Discord assigns numeric IDs to components that the owning renderer leaves
    # unspecified. Custom IDs, link targets, options and ordering still must match.
    if len(actual) != len(expected):
        return False
    for received, configured in zip(actual, expected):
        received = dict(received)
        configured = dict(configured)
        if 'id' not in configured:
            received.pop('id', None)
        if not component_payload_matches(received.pop('components', []), configured.pop('components', [])):
            return False
        if received != configured:
            return False
    return True


async def inspect_message(guild, key, channel, content, default_content, *, boards):
    from services import managed_rules as rules
    if key == rules.key(guild):
        return await rules.inspect_row(guild, channel)
    row = dict(key=key, name=key, label=key, kind='message', channel=channel, guild=guild,
               content=default_content, parent=None, resource=None, safe=[], candidates=[],
               raw=None, status='AMBIGUOUS', signature=[])
    if issue := await public_message_issue(guild, channel):
        return dict(row, reason=f'Destination or public history access could not be verified. {issue}')
    if content is None or default_content is None:
        return dict(row, reason='Default content unavailable; review the destination configuration')
    try:
        from services import team_recruitment_board as recruitment
        if key == recruitment.key(guild):
            if problem := await recruitment.history_problem(guild, channel):
                return dict(row, reason=problem)
        state = managed.load(key)
        raw = messages.mapping(key)
        row['raw'] = raw
        spec = managed.specs(guild).get(key)
        existing_info = key in managed.information_boards(guild)
        row['label'] = spec[0] if spec else key if state else content.split('\n', 1)[0].lstrip('# ')
        linked_channel = db.get_setting(spec[1]) if spec else None
        if linked_channel and linked_channel != str(channel.id):
            return dict(row, reason='Saved destination conflicts with the discovered channel')
        if managed.partner_migration_pending(guild, key):
            return dict(row, reason='Existing partner migration needs review')
        aliases = tuple(db.get_setting(alias_key) for alias_key in messages.equivalent_keys(key))
        if state and (state.get('pending') or state.get('retired') or state.get('channel_id') != channel.id
                      or state.get('guild_id') != guild.id or state.get('key') != key
                      or managed.digest(state.get('content')) != state.get('content_hash')):
            return dict(row, reason='Saved message state needs review')
        view = message_view(guild, key)
        expected = view.to_components() if view else []
        snapshot = await messages.history_snapshot(channel) if not raw else None
        data = await messages.inspect_board(guild, key, channel, content, snapshot=snapshot, mapped_first=True)
        candidates = data['matches']
        existing = next((m for m in candidates if str(m.id) == raw), None)
        known = {value for value in (*aliases, str(state['message_id']) if state else None) if value}
        safe = []
        for message in candidates:
            if existing_info and not state and (
                    not message.pinned or (raw and str(message.id) != raw)
                    or message.content.split('\n', 1)[0] != default_content.split('\n', 1)[0]):
                continue
            if (message.channel.id != channel.id or (known and known != {str(message.id)})
                    or (state and not managed.owns(state, channel, message))
                    or not component_payload_matches([p.to_dict() for p in getattr(message, 'components', [])], expected)
                    or message.embeds or getattr(message, 'attachments', [])):
                continue
            if message is not existing:
                try:
                    messages.references(message.id, key)
                except ServerMessageError:
                    continue
            safe.append(message.id)
        if existing:
            status, reason = 'EXACT_MATCH', 'Existing saved message'
        elif len(candidates) == len(safe) == 1:
            heading = content.split('\n', 1)[0]
            found, _ = snapshot if snapshot is not None else await messages.history_snapshot(channel)
            other_board = any(m.id != safe[0] and m.type == discord.MessageType.default
                              and m.content.split('\n', 1)[0] == heading for m in found.values())
            status, reason = ('AMBIGUOUS', 'A second message has the board heading; owner review required') if other_board else (
                'SAFE_ADOPTION', 'Verified existing bot message; link its ID')
        elif candidates or known or (raw and not raw.isdigit()):
            status, reason = 'AMBIGUOUS', 'Saved identity, competing matches or message controls need review'
        else:
            if snapshot is None:
                # A numeric saved ID can reach here only after the exact lookup
                # returned NotFound and the bounded candidate scan completed.
                snapshot = await messages.history_snapshot(channel)
            sibling_ids = {messages.mapping(other) for other, (destination, _) in boards.items()
                           if other != key and destination is not None and destination.id == channel.id}
            heading = content.split('\n', 1)[0]
            unidentified = any(m.type == discord.MessageType.default and str(m.id) not in sibling_ids
                               and (m.author.id == guild.me.id or getattr(m.author, 'bot', False)
                                    or getattr(m, 'webhook_id', None) or m.content.split('\n', 1)[0] == heading)
                               for m in snapshot[0].values())
            status, reason = ('AMBIGUOUS', 'Unlinked messages could include an existing board') if unidentified else (
                'MISSING', 'No managed message found in complete public history')
        if existing_info:
            # This optional information board is existing-only. Enrollment
            # stores the verified live body rather than replacing it with a
            # legacy default. Missing/stale/uncertain pins remain untouched.
            if status == 'MISSING' or (raw and status == 'SAFE_ADOPTION'):
                status, reason = 'AMBIGUOUS', 'Existing information pin needs review; no replacement will be created'
                safe = []
            if not state and len(safe) == 1 and status in {'EXACT_MATCH', 'SAFE_ADOPTION'}:
                selected = next(message for message in candidates if message.id == safe[0])
                row['content'] = selected.content
        row.update(candidates=candidates, safe=safe, resource=existing, status=status, reason=reason)
        # Keep legacy renderers for inspecting existing resources. Only the
        # reviewed creation path for an actually absent board uses new defaults.
        if (status == 'MISSING' and not state and not raw and not candidates
                and spec and linked_channel == str(channel.id)):
            buttons = managed.new_compact_selector_buttons(guild, key)
            if buttons is not None:
                if key == 'choose_games_message_id':
                    from services.game_service import build_choose_games_message
                    row['content'] = build_choose_games_message(compact=True)
                managed.validate(guild, key, row['content'], buttons)
                row['new_compact_buttons'] = buttons
        row['signature'] = [(channel.id, status, tuple(safe), aliases, state, default_content, expected),
                            *(wire(message) for message in candidates)]
        if 'new_compact_buttons' in row:
            row['signature'].append(('new-compact-selector', row['content'], row['new_compact_buttons']))
    except (ServerMessageError, discord.HTTPException, ValueError, TimeoutError, KeyError, TypeError):
        row['reason'] = 'Message identity or complete public history could not be verified'
    return row


def needs_repair(guild, row, *, placement=False):
    resource = row['resource']
    if row['status'] != 'EXACT_MATCH' or resource is None: return False
    if row.get('optional') or row.get('shared_event_parent') or row.get('skill_protected'): return False
    if placement:
        parent, name = row.get('destination'), row.get('placement_name')
        return bool(parent and name and (resource.category_id != parent.id or resource.name != name))
    if row['kind'] == 'order': return row['changed']
    if row['kind'] == 'message':
        from services import managed_rules as rules
        if row['key'] == rules.key(guild):
            return False  # Rules recovery is separately previewed; never rewrite a live Rules pin.
        if len(row['candidates']) != 1 or resource.id not in row['safe']: return False
        state = managed.load(row['key'])
        return (not resource.pinned or (not state and row['key'] in managed.specs(guild))
                or (not state or not state.get('customized')) and resource.content != row['content'])
    if row['kind'] in ('text', 'voice', 'forum'):
        parent = target(guild, row)
        return ((row['kind'] == 'forum' and not resource.flags.require_tag
                 and any(not tag.moderated for tag in resource.available_tags))
                or (parent and resource.category_id != parent.id) or rights(guild, row, resource) != resource.overwrites
                or ((not row.get('existing_only') or row.get('game_id')) and resource.name != display_name(guild, row)))
    if row['kind'] == 'category':
        return rights(guild, row, resource) != resource.overwrites
    if row['kind'] == 'bot-role':
        from services.bot_group_service import GROUPS, member, assigned
        return not resource.hoist or any(not assigned(guild, bot, resource) for name in GROUPS[row['name']][1]
                                         if (bot := member(guild, name)))
    return False


async def preview(guild, actor, mode, bot=None, *, scope=None, message_keys=None, template_staff=False):
    tenants.require_guild(guild.id)
    managed.require_admin(guild, actor)
    if (mode == 'setup' or scope in ('placement', 'bulk')) and actor.id != guild.owner_id:
        raise ServerMessageError('Only the owner can review these changes.')
    with operation(f'server_{mode}_preview'):
        rows = await scan(guild, bot, fresh=True, message_keys=message_keys if scope in (None, 'messages') else (),
                          verify_placement=scope == 'placement', bulk=scope == 'bulk', template_staff=template_staff)
    rows = [r for r in rows if in_phase(r, scope) or r['kind'] == 'warning']
    if mode == 'reconcile' and actor.id != guild.owner_id:
        for row in rows:
            if ((row['kind'] == 'message' or row['name'] in REUSE_ALIASES)
                    and row['status'] == 'AMBIGUOUS' and row['safe']):
                row.update(safe=[], reason='The owner must review these candidates')
    return dict(guild_id=guild.id, actor_id=actor.id, mode=mode, scope=scope, created=time.time(), rows=rows,
                template_staff=template_staff)


async def preview_voice_channel(guild, actor, bot=None):
    """Owner-only creation preview for the exact text child."""
    draft = await preview(guild, actor, 'setup', bot, scope='channels')
    key = f'managed_channel:{guild.id}:manage-voice'
    row = next((r for r in draft['rows'] if r['key'] == key), None)
    empty = {**draft, 'rows': [], 'voice_channel_only': True}
    if not row or row.get('skill_protected') or not row.get('destination'):
        return empty, 'REVIEW_REQUIRED'
    proof = next((item for item in row['signature'] if item[0] == 'voice-parent-proof'), None)
    if not proof or not proof[1]:
        return empty, 'REVIEW_REQUIRED'
    if row['status'] == 'EXACT_MATCH' and row['safe'] == [row['resource'].id]:
        return empty, 'EXISTS'
    if row['status'] != 'MISSING' or row['raw'] or row['candidates']:
        return empty, 'REVIEW_REQUIRED'
    # Review the exact creation ACL against the current Host and category.
    # This never adds permissions to the existing category.
    snapshot = row['destination'].guild
    member = await guild.fetch_member(guild.me.id) if guild.me else None
    if member is None or member.id != guild.me.id:
        return empty, 'REVIEW_REQUIRED'
    permissions = access.guild_permissions(snapshot, member)
    effective = bulk_destination_permissions(snapshot, row['destination'], member)
    if (effective is None or bulk_destination_issue(effective)
            or bulk_policy_issue(row['create_overwrites'], permissions, destination=effective)):
        return empty, 'REVIEW_REQUIRED'
    return {**empty, 'rows': [row]}, 'READY'


async def apply_voice_channel(guild, actor, draft, bot=None, *, confirmed=False):
    if (not draft.get('voice_channel_only') or draft.get('mode') != 'setup'
            or draft.get('scope') != 'channels' or len(draft['rows']) != 1
            or draft['rows'][0]['key'] != f'managed_channel:{guild.id}:manage-voice'
            or draft['rows'][0]['kind'] != 'text'):
        raise ServerMessageError('Invalid Manage Voice channel preview.')
    return await apply(guild, actor, draft, bot, confirmed=confirmed)


def introduction_keys(guild):
    return {f'public_events_intro:{guild.id}': 'Public Events',
            f'temporary_voice_intro:{guild.id}': 'Temporary Voice'}


async def preview_introduction_setup(guild, actor, bot=None):
    """Owner-only creation preview for the two new Host information pins."""
    keys = introduction_keys(guild)
    draft = await preview(guild, actor, 'setup', bot, scope='messages', message_keys=set(keys))
    rows = {r['key']: r for r in draft['rows'] if r['kind'] == 'message' and r['key'] in keys}
    report, ready = [], []
    for key, label in keys.items():
        row = rows.get(key)
        item = dict(key=key, label=label, status='REVIEW_REQUIRED')
        if not row:
            item['reason'] = 'No verified Host destination or required feature mapping.'
        elif (row['status'] == 'EXACT_MATCH' and row['resource'] and
                row['safe'] == [row['resource'].id] and row['resource'].pinned):
            item['status'] = 'EXISTS'
            item['reason'] = 'Existing pin retained; use Review Existing Pins for editor registration.'
        elif (row['status'] == 'MISSING' and not row['raw'] and not row['candidates']
              and not managed.load(key)):
            issue = await public_message_issue(row['guild'], row['channel'], publish=True)
            if issue:
                item['reason'] = issue
            else:
                item.update(status='READY', channel_id=str(row['channel'].id), content=row['content'])
                ready.append(row)
        else:
            item['reason'] = row.get('reason') or 'Existing or ambiguous message; no replacement.'
        report.append(item)
    draft.update(rows=ready, introduction_only=True)
    return draft, report


async def apply_introduction_setup(guild, actor, draft, bot=None, *, confirmed=False):
    if (not draft.get('introduction_only') or draft.get('mode') != 'setup'
            or draft.get('scope') != 'messages' or any(
                row['kind'] != 'message' or row['key'] not in introduction_keys(guild)
                for row in draft['rows'])):
        raise ServerMessageError('Invalid information pin setup preview.')
    return await apply(guild, actor, draft, bot, confirmed=confirmed)


def pin_registration_candidate(guild, row):
    """Build a database-only registration from an exact, existing mapped pin."""
    key = row['key']
    snapshot = row['guild']
    spec = managed.specs(snapshot).get(key)
    message = row['resource']
    if (snapshot.id != guild.id or not spec or managed.load(key) is not None
            or row['status'] != 'EXACT_MATCH' or message is None
            or len(row['candidates']) != 1 or row['safe'] != [message.id]
            or row['raw'] != str(message.id) or messages.mapping(key) != str(message.id)
            or db.get_setting(spec[1]) != str(message.channel.id)
            or message.channel.id != row['channel'].id
            or message.channel.guild.id != guild.id
            or not guild.me or message.author.id != guild.me.id
            or message.type != discord.MessageType.default or not message.pinned
            or message.embeds or getattr(message, 'attachments', [])
            or getattr(message, 'webhook_id', None)):
        raise ServerMessageError('Existing pinned message identity or controls need review.')
    messages.references(message.id, key)
    if any((state['channel_id'], state['message_id']) == (message.channel.id, message.id)
           for state in managed.records(guild)):
        raise ServerMessageError('Message is already registered under another key.')
    view = message_view(snapshot, key)
    if not component_payload_matches(
            [component.to_dict() for component in getattr(message, 'components', [])],
            view.to_components() if view else []):
        raise ServerMessageError('Existing controls differ from the owning renderer.')
    buttons = managed.serialize_view(view)
    managed.validate(snapshot, key, message.content, buttons)
    managed.validate(snapshot, key, row['content'], buttons)
    state = dict(key=key, guild_id=guild.id, channel_id=message.channel.id,
                 message_id=message.id, label=spec[0], content=message.content, buttons=buttons,
                 default_content=row['content'], default_buttons=buttons,
                 customized=message.content != row['content'], version=1,
                 content_hash=managed.digest(message.content), pending=False)
    return dict(state=state, fingerprint=managed.digest(wire(message)))


async def preview_pin_registration(guild, actor, bot=None, *, keys=None):
    """Only existing saved identities qualify; no adoption, publication or repair."""
    tenants.require_guild(guild.id)
    managed.require_admin(guild, actor)
    specs = managed.specs(guild)
    selected = set(specs) if keys is None else set(keys) & set(specs)
    unregistered = {key for key in selected if managed.load(key) is None}
    rows = {row['key']: row for row in await scan(guild, bot, fresh=True, message_keys=unregistered)
            if row['kind'] == 'message'} if unregistered else {}
    ready, report = {}, []
    for key in sorted(selected):
        item = dict(key=key, label=specs[key][0])
        if key not in unregistered:
            state = managed.load(key)
            try:
                managed.validate(guild, key, state['content'], state['buttons'])
                await managed.inspect(guild, state)
                item['status'] = 'REGISTERED'
            except (ServerMessageError, discord.HTTPException, KeyError, TypeError, ValueError, TimeoutError):
                item.update(status='REVIEW_REQUIRED', reason='Registered pin has invalid state, controls or ownership; no automatic registration.')
                if key == managed.legacy_notification_key(guild) and any(
                        b.get('target') == 'ROLE_stream-updates' for b in state.get('buttons', [])):
                    item['reason'] = 'Retired Stream Updates action; use Review Notification Controls.'
        else:
            row = rows.get(key)
            try:
                if row is None:
                    raise ServerMessageError('No verified public Host message destination.')
                candidate = pin_registration_candidate(guild, row)
                ready[key] = candidate
                item.update(status='READY', message_id=str(candidate['state']['message_id']),
                            channel_id=str(candidate['state']['channel_id']))
            except (ServerMessageError, KeyError, TypeError, ValueError):
                item.update(status='REVIEW_REQUIRED',
                            reason='No unique, mapped, pinned message with verified controls. Nothing will be changed.')
        report.append(item)
    if keys is None:
        labels = {spec[0] for spec in specs.values()}
        for label in ('Announcements', 'General', 'Public Events', 'Temporary Voice',
                      'Choose Your Games', 'Create Event', 'Looking for Group'):
            if label not in labels:
                report.append(dict(label=label, status='REVIEW_REQUIRED',
                    reason='No eligible mapped Host destination. Review channel mapping or Skill ownership separately.'))
    managed.require_admin(guild, actor)
    return dict(guild_id=guild.id, actor_id=actor.id, created=time.time(), ready=ready, report=report)


async def apply_pin_registration(guild, actor, draft, bot=None, *, confirmed=False):
    tenants.require_guild(guild.id)
    managed.require_admin(guild, actor)
    if (not confirmed or draft['guild_id'] != guild.id or draft['actor_id'] != actor.id
            or time.time() - draft['created'] > 240):
        raise ServerMessageError('Open a fresh registration preview and explicitly confirm.')
    ready = draft['ready']
    if not ready:
        return []
    results = []
    async with managed.lock(f'operations:{guild.id}'), AsyncExitStack() as locks:
        # Match the existing selector refresh lock order before the editor lock.
        for channel_id in sorted({item['state']['channel_id'] for key, item in ready.items()
                                  if key == 'choose_games_message_id'}):
            await locks.enter_async_context(managed.lock(f'choose_games_refresh:{channel_id}'))
        for key in sorted(ready):
            await locks.enter_async_context(managed.lock(key))
        fresh = await preview_pin_registration(guild, actor, bot, keys=set(ready))
        for key, candidate in ready.items():
            status = 'SKIPPED'
            if fresh['ready'].get(key) == candidate:
                state = candidate['state']
                managed.require_admin(guild, actor)
                if managed.load(key) is None and managed.mapped(guild, state):
                    try:
                        messages.references(state['message_id'], key)
                        # No Discord mutations: this is only an editor registry insert.
                        audit = (guild.id, actor.id, state['channel_id'], key, False, False,
                                 state['content_hash'], state['content_hash'], 'register-existing', int(time.time()))
                        managed.store(state, audit)
                        status = 'REGISTERED'
                    except ServerMessageError:
                        pass
            results.append(dict(key=key, status=status))
    return results


def persist(guild, row, resource):
    if row.get('game_id'):
        # Only an already persisted ID can be repaired; name discovery cannot adopt.
        if mapped(row) != str(resource.id):
            raise ServerMessageError('Game channel ownership changed; review Games.')
        return
    key = row['key']
    from services import managed_rules as rules
    if key == rules.key(guild):
        if row.get('rules_action') != 'ADOPT':
            raise ServerMessageError('Rules registration requires verified adoption evidence.')
        rules.register(guild, row, resource)
        return
    if row['kind'] == 'role':
        db.upsert_managed_role(role_id=resource.id, role_kind='base', role_key=row['name'], role_group=row['group'])
        return
    if key.startswith(messages.SECTION_PREFIX):
        values = json.loads(db.get_setting('choose_games_section_message_ids') or '{}')
        values[key[len(messages.SECTION_PREFIX):]] = resource.id
        db.set_setting('choose_games_section_message_ids', json.dumps(values))
    else:
        db.set_setting(key, resource.id)
    if row['kind'] == 'text' and row['name'] == 'looking-for-group':
        from services.community_structure_service import core_category, mark_lfg_layout
        mark_lfg_layout(guild, resource, core_category(guild, 'start-here'))
    aliases = {'welcome': f'onboarding:{guild.id}:welcome', 'bot-commands': 'server_community_commands_channel_id',
               'mod-commands': 'server_staff_commands_channel_id'}
    if row['kind'] == 'text' and row['name'] in aliases:
        db.set_setting(aliases[row['name']], resource.id)
    if row['kind'] == 'message':
        state = managed.load(key)
        if state:
            state.update(message_id=resource.id, version=state['version'] + 1)
            managed.store(state)
        elif key in managed.specs(guild):
            buttons = (row['new_compact_buttons'] if row.get('status') == 'MISSING'
                       and 'new_compact_buttons' in row
                       else managed.serialize_view(message_view(guild, key)))
            managed.store(dict(key=key, guild_id=guild.id, channel_id=resource.channel.id,
                               message_id=resource.id, label=row['label'], content=resource.content, buttons=buttons,
                               default_content=row['content'], default_buttons=buttons, customized=False, version=1,
                               content_hash=managed.digest(resource.content), pending=False))


@measured('server_apply')
async def apply(guild, actor, draft, bot=None, *, confirmed=False, choices=None, create_checkpoint=None, on_created=None):
    tenants.require_guild(guild.id)
    managed.require_admin(guild, actor)
    if (not confirmed or draft['actor_id'] != actor.id or draft['guild_id'] != guild.id
            or time.time() - draft['created'] > 240):
        raise ServerMessageError('Open a fresh preview and explicitly confirm your changes.')
    mode = draft['mode']
    scope = draft.get('scope')
    if (mode == 'setup' or scope == 'placement') and actor.id != guild.owner_id:
        raise ServerMessageError('Owner required.')
    if mode == 'setup' and db.tenant_scope_required:
        issue = await access.installation_issues(guild, access.CORE_INSTALL)
        if issue:
            raise ServerMessageError(issue)
    choices = choices or {}
    bulk = scope == 'bulk'
    if bulk and mode != 'setup':
        raise ServerMessageError('Bulk setup requires the owner setup operation.')
    result = dict(created=[], reused=[], already_configured=[], skipped=[], blocked=[], failed=[],
                  needs_review=[], remaining=[]) if bulk else None
    done, skipped = [], []
    available, added_roles = {}, set()
    labels = {row['key']: row['label'] for row in draft['rows']} if bulk else {}

    async def create_checked(key, call, *args, **kwargs):
        if create_checkpoint:
            create_checkpoint(key, True)
        try:
            return await call(*args, **kwargs)
        except discord.HTTPException as exc:
            if create_checkpoint and exc.status in (400, 401, 403, 404, 429):
                create_checkpoint(key, False)
            raise

    def unresolved(bucket, row, reason):
        result[bucket].append(f"{row['label']} · {reason}")
        if bucket != 'skipped':
            result['remaining'].append(row['label'])

    def bulk_action(row):
        action = row.get('bulk_action')
        if action == 'choose':
            return 'reuse' if choices.get(row['key']) == row.get('bulk_id') else 'skip'
        return action

    def actionable(row):
        if bulk:
            return bulk_action(row) in ('create', 'reuse')
        if not in_phase(row, scope) or row.get('optional'):
            return False
        if scope in ('channels', 'placement') and not row.get('destination'):
            return False
        if mode == 'repair':
            try: return needs_repair(guild, row, placement=scope == 'placement')
            except ServerMessageError: return True  # Revalidation reports drift without applying it.
        if mode == 'setup':
            statuses = ('MISSING',) if scope or row['kind'] == 'message' else ('MISSING', 'STALE')
            return row['status'] in statuses and not row['candidates'] and not row.get('existing_only')
        selected = choices.get(row['key'])
        if selected is not None:
            return selected in row['safe'] and str(selected) != row['raw']
        return scope != 'structure' and row['status'] == 'SAFE_ADOPTION'
    planned = [row for row in draft['rows'] if actionable(row)]
    if bulk:
        for row in draft['rows']:
            if not actionable(row):
                reason = row.get('reason') or 'Existing resource needs review'
                if row.get('optional') or row.get('existing_only'):
                    unresolved('skipped', row, reason)
                elif row.get('bulk_blocked'):
                    unresolved('blocked', row, reason)
                else:
                    if row.get('bulk_action') == 'choose':
                        reason = 'Select the verified existing channel in a fresh preview to link it'
                    unresolved('needs_review', row, reason)
    elif not planned:
        return done, skipped
    async with managed.lock(f'operations:{guild.id}'), AsyncExitStack() as locks:
        if bulk and time.time() - draft['created'] > 240:
            raise ServerMessageError('Open a fresh setup preview before confirming.')
        keys = {(f"choose_games_refresh:{r['channel'].id}" if r['key'].startswith('choose_games_') else r['key'])
                for r in planned if r['kind'] == 'message'}
        for key in sorted(keys):
            await locks.enter_async_context(managed.lock(key))
        shared = [r for r in planned if mode != 'repair' or r['kind'] != 'message']
        fresh = {r['key']: r for r in await scan(guild, bot, fresh=True, affected=None if bulk else shared,
                 message_keys={r['key'] for r in shared if r['kind'] == 'message'},
                 verify_placement=scope == 'placement', bulk=bulk,
                 template_staff=draft.get('template_staff', False))} if shared else {}
        # Include the opaque top-level resource in fresh global capacity.
        if mode == 'setup' and fresh:
            counts = {row['raw_channel_count'] for row in fresh.values() if 'raw_channel_count' in row}
            if counts:
                creates = sum(row['kind'] in ('category', 'text', 'voice') and
                              (bulk_action(row) == 'create' if bulk else actionable(row))
                              for row in fresh.values() if row['key'] in {old['key'] for old in planned})
                if len(counts) != 1 or max(counts) + creates > 500:
                    raise ServerMessageError('Server channel capacity needs review; no resources created.')
        created_resources = {}
        for old in planned:
            row = fresh.get(old['key'])
            if mode == 'repair' and old['kind'] == 'message':
                # Re-read only this board immediately before repairing it.
                rows = await scan(guild, bot, fresh=True, affected=[old], message_keys={old['key']})
                row = next((r for r in rows if r['key'] == old['key']), None)
            if (not row or row.get('skill_protected')
                    or bool(row.get('shared_event_parent')) != bool(old.get('shared_event_parent'))
                    or (row['raw'], row['signature']) != (old['raw'], old['signature'])
                    or bulk and (bulk_action(row), row.get('bulk_id')) != (bulk_action(old), old.get('bulk_id'))):
                if bulk:
                    if row and row['status'] == 'EXACT_MATCH' and row['bulk_action'] == 'reuse':
                        result['already_configured'].append(row['label'])
                    else:
                        reason = row.get('reason') if row and row['bulk_action'] == 'skip' else None
                        unresolved('needs_review', old, reason or 'Changed since preview; open a fresh preview')
                else:
                    skipped.append(old['label'] + ': changed; scan again')
                continue
            managed.require_admin(guild, actor)
            if bulk and actor.id != guild.owner_id:
                raise ServerMessageError('Owner required.')
            key, kind = row['key'], row['kind']
            if key in (f'applications_board:{guild.id}', f'managed_channel:{guild.id}:applications'):
                if actor.id != guild.owner_id:
                    skipped.append(row['label'] + ': owner review required')
                    continue
                if mode == 'setup' and create_checkpoint is None:
                    skipped.append(row['label'] + ': use confirmed server template setup for checkpointed creation')
                    continue
            from services import managed_rules as rules
            if key == rules.key(guild) and actor.id != guild.owner_id:
                skipped.append(row['label'] + ': owner review required')
                continue
            if bulk and bulk_action(row) == 'reuse' and row['status'] == 'EXACT_MATCH':
                available[key] = row['resource']
                result['already_configured'].append(row['label'])
                continue
            phase = 'link mapping' if bulk and bulk_action(row) == 'reuse' else 'create Discord resource'
            try:
                if mode == 'reconcile' or bulk and bulk_action(row) == 'reuse':
                    if ((kind == 'message' or row['name'] in REUSE_ALIASES)
                            and row['status'] == 'AMBIGUOUS' and actor.id != guild.owner_id):
                        skipped.append(row['label'] + ': owner review required')
                        continue
                    selected = row['bulk_id'] if bulk else choices.get(key)
                    if selected is None and row['status'] == 'SAFE_ADOPTION': selected = row['safe'][0]
                    if selected is None or selected not in row['safe'] or str(selected) == row['raw']: continue
                    resource = next(r for r in row['candidates'] if r.id == selected)
                    if kind == 'message':
                        latest = await row['channel'].fetch_message(selected)
                        if (latest.channel.id != row['channel'].id or latest.author.id != guild.me.id
                                or latest.type != discord.MessageType.default or wire(latest) != wire(resource)):
                            raise ServerMessageError('Message changed; reopen reconciliation.')
                        messages.references(selected, key)
                        managed.require_admin(guild, actor)
                        if key == rules.key(guild):
                            if actor.id != guild.owner_id or rules.evidence(latest) != rules.evidence(resource):
                                raise ServerMessageError('Rules changed or owner review required; reopen the preview.')
                            resource = latest
                    elif kind in ('role', 'bot-role', 'staff-role'):
                        if any(g.get('role_id') == selected for g in db.get_all_games(active_only=False)):
                            if bulk:
                                unresolved('needs_review', row, 'belongs to a game')
                            else:
                                skipped.append(row['label'] + ': belongs to a game')
                            continue
                        if any(str(r['role_id']) == str(selected) and ('base:' + r['role_key']) != key for r in db.get_managed_roles()):
                            if bulk:
                                unresolved('needs_review', row, 'already linked elsewhere')
                            else:
                                skipped.append(row['label'] + ': already linked elsewhere')
                            continue
                    if any(r['key'] != key and r['raw'] == str(selected) for r in fresh.values()):
                        if bulk:
                            unresolved('needs_review', row, 'already linked elsewhere')
                        else:
                            skipped.append(row['label'] + ': already linked elsewhere')
                        continue
                    if kind in ('text', 'voice') and row['name'] in REUSE_ALIASES:
                        if messages.runtime_reference_locations(selected, key, localized_channel_guild=guild.id):
                            if bulk:
                                unresolved('needs_review', row, 'Existing channel references changed; open a fresh preview')
                            else:
                                skipped.append(row['label'] + ': existing channel references changed; scan again')
                            continue
                    elif kind == 'staff-role':
                        if messages.runtime_reference_locations(selected, key, localized_channel_guild=guild.id):
                            raise BulkPolicyError('Staff role references changed. Open a fresh preview.')
                    elif bulk:
                        messages.assert_unreferenced(selected, key)
                    persist(guild, row, resource)
                    if create_checkpoint:
                        create_checkpoint(key, False)
                    row['raw'] = str(selected)
                elif mode == 'setup':
                    if not actionable(row): continue
                    if kind in ('role', 'bot-role', 'staff-role'):
                        resource = await create_checked(key, guild.create_role, name=row['label'], permissions=discord.Permissions.none(),
                                                           reason='Confirmed GamerHQ setup',
                                                           **({'hoist': True} if bulk and kind in ('bot-role', 'staff-role') else {}))
                    elif kind == 'category':
                        blank = SimpleNamespace(guild=guild, overwrites={}, overwrites_for=lambda _: discord.PermissionOverwrite())
                        policy = confirmed_setup_policy(row, added_roles) if bulk else (
                            row['create_overwrites'] if (scope or initial_public_feed(row)) and 'create_overwrites' in row
                            else rights(guild, row, blank))
                        resource = await create_checked(key, guild.create_category, row['label'], overwrites=policy, reason='Confirmed GamerHQ setup')
                    elif kind in ('text', 'voice', 'forum'):
                        parent = available.get(row['parent']) if bulk else (
                            row['destination'] if scope == 'channels' else target(guild, row))
                        if parent is None and not bulk:
                            raw_parent = db.get_setting(row['parent'])
                            parent = created_resources.get(int(raw_parent)) if raw_parent and raw_parent.isdigit() else None
                        if not parent:
                            if bulk:
                                parent_label = labels.get(row['parent'], 'required category')
                                unresolved('blocked', row, f'Parent unavailable after setup: {parent_label}')
                            else:
                                skipped.append(row['label'] + ': link/create parent first')
                            continue
                        blank = SimpleNamespace(guild=guild, name=row['label'], id=0, category=parent, overwrites={}, overwrites_for=lambda _: discord.PermissionOverwrite())
                        policy = confirmed_setup_policy(row, added_roles, parent) if bulk else (
                            row['create_overwrites'] if (scope or initial_public_feed(row)) and 'create_overwrites' in row
                            else setup_policy(guild, row, parent) if kind == 'forum' else rights(guild, row, blank))
                        if kind == 'forum' and (community_forums.creation_issue(guild) or private(parent)):
                            raise BulkPolicyError('Forum creation requires a verified public Community category.')
                        if bulk and row['name'] in {'gaming-deals', 'gaming-news'}:
                            member = row['bulk_member']
                            effective = bulk_destination_permissions(row['bulk_guild'], parent, member)
                            row['feed_creation_evidence'] = feed_creation_evidence(
                                parent, member, {} if row.get('inherit_parent') else policy, effective)
                        if row['name'] == 'manage-voice':
                            # The generator may have been created earlier in a fresh
                            # template transaction. Re-read all channel identities and
                            # ownership immediately before creating only this child.
                            from services.shared_event_category import voice_parent
                            from services.server_configuration_preview import skill_configuration
                            current = GuildSnapshot(guild, await channel_inventory.fetch(guild),
                                                    await guild.fetch_roles())
                            protected, _ = skill_configuration(current)
                            verified = voice_parent(current, protected)
                            if (verified is None or verified.id != parent.id
                                    or db.get_setting(key)
                                    or any(alias(c.name) == 'manage-voice' for c in current.text_channels)
                                    or channel_inventory.total_count(current) >= 500
                                    or len([c for c in current.channels if getattr(c, 'category_id', None) == verified.id]) >= 50):
                                raise ServerMessageError('Manage Voice identity, capacity or parent changed; reopen preview.')
                            host = await guild.fetch_member(guild.me.id)
                            effective = bulk_destination_permissions(current, verified, host)
                            if (host.id != guild.me.id or effective is None or bulk_destination_issue(effective)
                                    or bulk_policy_issue(policy, access.guild_permissions(current, host), destination=effective)):
                                raise ServerMessageError('Manage Voice creation permissions need review.')
                            if policy_signature(verified.overwrites) != policy_signature(parent.overwrites):
                                raise ServerMessageError('Voice parent permissions changed; reopen preview.')
                            parent = verified
                        create = (guild.create_forum if kind == 'forum' else
                                  parent.create_voice_channel if kind == 'voice' else parent.create_text_channel)
                        if bulk and row.get('inherit_parent'):
                            latest = await guild.fetch_channel(parent.id)
                            if (not isinstance(latest, discord.CategoryChannel)
                                    or policy_signature(latest.overwrites) != policy_signature(parent.overwrites)
                                    or not feed_inherits_parent(row, latest, policy)):
                                raise BulkPolicyError('Parent permissions changed. Open a fresh preview before creating the feed.')
                            issue = bulk_destination_issue(bulk_destination_permissions(row['bulk_guild'], latest, member))
                            if issue:
                                raise BulkPolicyError(issue)
                            resource = await create_checked(key, latest.create_text_channel, row['label'], reason='Confirmed GamerHQ setup')
                            if resource.category_id != latest.id or policy_signature(resource.overwrites) != policy_signature(latest.overwrites):
                                raise BulkPolicyError('Discord returned different feed permissions. Review the created channel before linking or retrying.')
                        else:
                            extra = dict(category=parent, **community_forums.creation_options(row['name'])) if kind == 'forum' else {}
                            resource = await create_checked(key, create, row['label'], overwrites=policy,
                                                            reason='Confirmed GamerHQ setup', **extra)
                    elif kind == 'message':
                        with read_scope(), db.read_only():
                            boards = managed.canonical_boards(row['guild'], bot)
                            destination, content = boards.get(key, (None, None))
                            defaults = managed.canonical_boards(row['guild'], bot, defaults=True)
                            default_content = defaults.get(key, (None, content))[1]
                            current = await inspect_message(row['guild'], key, destination, content, default_content, boards=boards)
                            issue = (await public_message_issue(row['guild'], destination, publish=True)
                                     if create_checkpoint or draft.get('introduction_only') else None)
                            if issue:
                                skipped.append(f"{row['label']}: {issue}")
                                continue
                        if current['signature'] != row['signature']:
                            skipped.append(row['label'] + ': message evidence changed; scan again')
                            continue
                        managed.require_admin(guild, actor)
                        if actor.id != guild.owner_id:
                            raise ServerMessageError('Owner required.')
                        if key == rules.key(guild):
                            resource = await create_checked(key, rules.apply_reviewed, guild, actor, current, confirmed=True)
                        else:
                            # Use the revalidated creation payload rather than
                            # a caller-supplied compact layout or stale legacy view.
                            if 'new_compact_buttons' in current:
                                if (row.get('new_compact_buttons') != current['new_compact_buttons']
                                        or row['content'] != current['content']):
                                    skipped.append(row['label'] + ': creation layout changed; scan again')
                                    continue
                                view = managed.render(current['new_compact_buttons'])
                            else:
                                if 'new_compact_buttons' in row:
                                    skipped.append(row['label'] + ': creation layout changed; scan again')
                                    continue
                                view = message_view(row['guild'], key)
                            nonce = managed.digest([guild.id, destination.id, key])[:25]
                            resource = await create_checked(key, destination.send, content=row['content'], view=view, nonce=nonce,
                                                              allowed_mentions=discord.AllowedMentions.none())
                            persist(guild, row, resource)
                            await resource.pin(reason='Confirmed GamerHQ setup')
                    else: continue
                    if kind != 'message':
                        phase = 'save mapping after Discord creation'
                        if row['name'] == 'manage-voice' and (
                                resource.guild.id != guild.id or resource.category_id != parent.id
                                or alias(resource.name) != 'manage-voice'
                                or policy_signature(resource.overwrites) != policy_signature(policy)):
                            raise ServerMessageError('Created channel differs from the reviewed Manage Voice identity or ACL; inspect manually.')
                        persist(guild, row, resource)
                    if create_checkpoint:
                        create_checkpoint(key, False)
                    if on_created:
                        on_created(row, resource)
                    created_resources[resource.id] = resource
                    if kind == 'forum':
                        # Mapping is durable before the second Discord write. A
                        # failed flag edit is repairable, never a reason to recreate.
                        phase = 'configure forum tag requirement'
                        await community_forums.require_tag(resource)
                elif mode == 'repair':
                    if not needs_repair(guild, row, placement=scope == 'placement'): continue
                    resource = row['resource']
                    if kind == 'order':
                        from services.channel_change_service import bulk_positions
                        await bulk_positions(guild, row['positions'], reason='Confirmed GamerHQ managed channel order')
                    elif kind == 'message':
                        if resource.id not in row['safe']: skipped.append(row['label'] + ': unknown controls'); continue
                        # Repair never calls an upsert that could send a replacement.
                        latest = resource  # Exact-ID fetch was the immediately preceding revalidation.
                        messages.references(latest.id, key)
                        if latest.content != row['content']:
                            updated = await latest.edit(content=row['content'], view=message_view(guild, key), allowed_mentions=discord.AllowedMentions.none())
                            if updated is not None: latest = updated
                            state = managed.load(key)
                            if state:
                                state.update(content=row['content'], content_hash=managed.digest(row['content']), version=state['version'] + 1)
                                managed.store(state)
                        if not latest.pinned: await latest.pin(reason='Confirmed GamerHQ pin repair')
                        if not managed.load(key) and key in managed.specs(guild): persist(guild, row, latest)
                    elif kind in ('text', 'voice', 'forum'):
                        parent = row['destination'] if scope == 'placement' else target(guild, row)
                        if not row['private'] and private(resource):
                            skipped.append(row['label'] + ': private resource retained'); continue
                        changes = {} if scope == 'placement' else dict(overwrites=rights(guild, row, resource))
                        if scope == 'placement':
                            changes['name'] = row['placement_name']
                        elif not row.get('existing_only') or row.get('game_id'):
                            changes['name'] = display_name(guild, row)
                        if parent and resource.category_id != parent.id: changes.update(category=parent, sync_permissions=False)
                        from services.channel_change_service import edit
                        if kind == 'forum' and not resource.flags.require_tag and any(not tag.moderated for tag in resource.available_tags):
                            changes['require_tag'] = True
                        updated = await edit(resource, **changes, reason='Confirmed GamerHQ repair')
                        if row['name'] == 'looking-for-group':
                            from services.community_structure_service import core_category, mark_lfg_layout
                            mark_lfg_layout(guild, updated, core_category(guild, 'start-here'))
                    elif kind == 'category':
                        if not row['private'] and private(resource):
                            skipped.append(row['label'] + ': private category retained'); continue
                        known = {r['resource'].id for r in fresh.values() if r['resource'] and r['kind'] in ('text', 'voice', 'forum')}
                        if any(getattr(c, 'category_id', None) == resource.id and c.id not in known
                               and c.overwrites == resource.overwrites for c in await channel_inventory.fetch(guild, bound_ids=(resource.id,))):
                            skipped.append(row['label'] + ': unknown permission-synced children retained'); continue
                        from services.channel_change_service import edit
                        await edit(resource, overwrites=rights(guild, row, resource), reason='Confirmed GamerHQ category repair')
                    elif kind == 'bot-role':
                        from services.bot_group_service import GROUPS, member, assigned, safe
                        if not safe(resource) or resource.permissions.value or any(not m.bot for m in resource.members):
                            skipped.append(row['label'] + ': unsafe/shared bot role; review manually'); continue
                        if not resource.hoist: await resource.edit(hoist=True, reason='Confirmed GamerHQ bot grouping')
                        for name in GROUPS[row['name']][1]:
                            bot_member = member(guild, name)
                            if bot_member and not assigned(guild, bot_member, resource):
                                await bot_member.add_roles(resource, reason='Confirmed GamerHQ bot grouping')
                    else: continue
                else: raise ServerMessageError('Unknown operation.')
            except Exception as exc:
                if not bulk:
                    if create_checkpoint and kind == 'message':
                        skipped.append(f"{row['label']}: {bulk_error_reason(exc)}")
                        continue
                    raise
                reason = bulk_error_reason(exc)
                evidence = row.get('feed_creation_evidence')
                report_reason = reason
                if phase == 'create Discord resource' and isinstance(exc, discord.Forbidden) and evidence:
                    report_reason = f'{reason}. {evidence}'
                unresolved('needs_review' if isinstance(exc, BulkPolicyError) else 'failed',
                           row, f'{phase}: {report_reason}')
                # Avoid raw Discord payloads, exception messages and tracebacks.
                log.warning('Bulk setup guild=%s key=%s phase=%s error=%s reason=%s',
                            guild.id, key, phase, type(exc).__name__, reason)
                continue
            if bulk:
                available[key] = resource
                result['created' if bulk_action(row) == 'create' else 'reused'].append(row['label'])
                if kind in ('role', 'bot-role') and bulk_action(row) == 'create':
                    row['bulk_guild'].roles.append(resource)
                    added_roles.add(resource.id)
            done.append(row['label'])
            log.info('Managed operation mode=%s guild=%s actor=%s key=%s resource=%s', mode, guild.id, actor.id, key, resource.id)
    return result if bulk else (done, skipped)
