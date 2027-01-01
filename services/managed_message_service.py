"""Canonical custom content layered onto server_service's existing message IDs.

Only explicitly supported public boards are editable. A single running bot uses
the same per-key lock for refresh and edits; versions reject stale UI sessions.
"""
import asyncio
import copy
import hashlib
import json
import re
import sqlite3
import time

import discord
from services.loop_watch import let_others_run
from services.operation_context import fetch_message
from database import db
from services.server_service import ServerMessageError
from services.authorization_service import authorized
from services.url_service import validate_url  # Retain the existing import path for callers.

_locks = {}
ACTIONS = {
    'STREAMER_ROLE': ('Streamer', 'gamerhq:roles:streamer'),
    'START_ONBOARDING': ('Get Started', 'gamerhq:onboarding:start'),
    'ELECTRICITY_REQUEST': ('⚡ Compare Electricity Tariffs', 'gamerhq:offers:electricity'),
    'HOUSEHOLD_CHECK_REQUEST': ('Legacy household request', 'gamerhq:offers:household-check'),
    'TRANSLATE_GUIDE': ('Translate', 'gamerhq:texts:translate:guide'),
    'CREATE_SUPPORT_TICKET': ('Create Support Ticket', 'gamerhq:tickets:create'),
    'EVENT_REQUEST': ('Create an Event', 'gamerhq:tickets:event-request'),
    'SUBMIT_SUGGESTION': ('Submit Suggestion', 'gamerhq:suggestions:submit'),
    'CREATE_EVENT': ('Create Event', 'gamerhq:lfg:create'),
    'BROWSE_PUBLIC_EVENTS': ('Browse Public Events', 'gamerhq:events:browse-public'),
    'MY_EVENTS': ('My Events', 'gamerhq:events:my-events'),
    'EVENT_INVITATIONS': ('Invitations', 'gamerhq:events:invitations'),
    'MANAGE_VOICE': ('Manage Voice', 'gamerhq:voice:manage'),
    'SELECT_GAMES': ('Select Games', 'gamerhq:select_games_categories'),
    'SUGGEST_GAME': ('Suggest Game', 'gamerhq:suggest_game'),
    'OPEN_PLATFORMS': ('Choose Your Platforms', 'gamerhq:roles:open-platforms'),
    'OPEN_INTERESTS': ('Choose Interests & Notifications', 'gamerhq:roles:open-interests'),
    'GAME_QUICK_POPULAR': ('Popular', 'gamerhq:games:quick:popular'),
    'GAME_QUICK_A_E': ('A–E', 'gamerhq:games:quick:a-e'),
    'GAME_QUICK_F_J': ('F–J', 'gamerhq:games:quick:f-j'),
    'GAME_QUICK_K_O': ('K–O', 'gamerhq:games:quick:k-o'),
    'GAME_QUICK_P_T': ('P–T', 'gamerhq:games:quick:p-t'),
    'GAME_QUICK_U_Z': ('U–Z', 'gamerhq:games:quick:u-z'),
    'GAME_QUICK_OTHER': ('0–9 / Other', 'gamerhq:games:quick:other'),
}
HUB_ACTIONS = frozenset({'ROLE_PROFILE', 'ROLE_MEMBERCARD', 'ROLE_PERSONAL', 'ROLE_SUGGEST', 'STREAMER_ROLE',
                         'STREAMER_JOIN'})
from services.team_recruitment_board import ACTIONS as RECRUITMENT_ACTIONS
ACTIONS.update(RECRUITMENT_ACTIONS)
from services.role_service import ROLE_GROUPS
ACTIONS.update({f'ROLE_{option.key}': (option.label, f'gamerhq:preference:base:{option.key}')
                for options in ROLE_GROUPS.values() for option in options})
ACTIONS.update({'ROLE_PROFILE': ('Update Profile', 'gamerhq:roles:select'),
                'ROLE_MEMBERCARD': ('Preview member card', 'gamerhq:roles:membercard'),
                'ROLE_PERSONAL': ('Personal Details', 'gamerhq:roles:personal'),
                'STREAMER_JOIN': ('Join as a Streamer', 'gamerhq:roles:join-streamer'),
                'ROLE_SUGGEST': ('Suggest Role', 'gamerhq:roles:suggest'),
                'ROLE_english': ('English', 'gamerhq:preference:base:english'),
                'ROLE_german': ('German', 'gamerhq:preference:base:german'),
                'ROLE_gender-unspecified': ('Prefer not to say', 'gamerhq:preference:base:gender-unspecified')})



def lock(key):
    return _locks.setdefault(key, asyncio.Lock())


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def information_boards(guild):
    """Existing optional public text pins; never create a missing board.

    Known legacy copy supports exact discovery. A mapped pin can retain its
    existing text, but only the owning reconciliation path may register it.
    """
    from services.onboarding_service import alias
    from services.server_operations import private
    from services.channel_change_service import removed
    from cogs.server import setting_key_for
    # Owner 2026-12-20: #looking-for-group is retired; people meet in #gaming-chat.
    chat_id = db.get_setting(f'managed_channel:{guild.id}:gaming-chat')
    chat = guild.get_channel(int(chat_id)) if chat_id and chat_id.isdigit() else None
    lfg_mention = chat.mention if chat in guild.text_channels and not private(chat) else '#gaming-chat'
    copies = (
        ('announcements', 'Announcements',
         "# 📢 GamerHQ Announcements\n\nThis is where you'll find **important GamerHQ news, updates and community information.**\n\n"
         "📌 Server updates  \n🎮 New games & features  \n🏆 Community events  \n✨ Important announcements\n\n"
         "Keep an eye on this channel so you don't miss what's happening around GamerHQ!"),
        ('general', 'General',
         "# 💬 General Chat\n\nThe main place to hang out and talk with the GamerHQ community.\n\n"
         "🎮 Talk about games  \n💬 Chat about whatever's on your mind  \n🤝 Meet other gamers  \n😂 Have a good time\n\n"
         f"Looking for people to play with? Head over to {lfg_mention}.\n\n**Jump in and join the conversation!**"),
    )
    result = {}
    for name, label, content in copies:
        mapping = f'managed_channel:{guild.id}:{name}'
        raw = db.get_setting(mapping)
        channel = guild.get_channel(int(raw)) if raw and raw.isdigit() else None
        if (channel not in guild.text_channels or channel.guild.id != guild.id
                or alias(channel.name) != name or private(channel) or removed(guild, name)):
            continue
        result[setting_key_for(channel)] = (channel, mapping, label, content)
    return result


PUBLIC_EVENTS_COPY = "# 🌐 Public Events\n\nDiscover upcoming public gaming sessions and community activities here. Check the event details, scheduled time and available places before joining.\n\nUse the controls on an event post to join or leave that session. Private events are not listed here.\n\nWant to organize your own session? Visit {create-event}."


def public_events_board(guild):
    """Only the existing, explicitly mapped Host listing channel; never a Skill resource."""
    from services.community_structure_service import core_channel
    from services.onboarding_service import alias
    from services.server_operations import private
    from services.channel_change_service import removed
    from services.shared_event_category import blocked_destination, owned_ids, shared_id
    from services.server_configuration_preview import skill_configuration
    mapping = f'managed_channel:{guild.id}:public-events'
    if removed(guild, 'public-events'):
        return None
    raw = db.get_setting(mapping)
    try:
        target = core_channel(guild, 'public-events') if raw and raw.isdigit() else None
        if (target not in guild.text_channels or target.guild.id != guild.id
                or str(target.id) != raw or alias(target.name) != 'public-events' or private(target)):
            return None
        owned = owned_ids(guild)
        protected, _ = skill_configuration(guild)
        if blocked_destination(guild, target, protected, shared=shared_id(guild, owned=owned), owned=owned):
            return None
        return target
    except (ServerMessageError, ValueError, TypeError, KeyError):
        return None


def public_events_copy(guild):
    from services.community_structure_service import core_channel
    from services.server_operations import private
    from services.onboarding_service import alias
    raw = db.get_setting(f'managed_channel:{guild.id}:create-event')
    try:
        target = core_channel(guild, 'create-event') if raw and raw.isdigit() else None
        if (target in guild.text_channels and target.guild.id == guild.id
                and str(target.id) == raw and alias(target.name) == 'create-event' and not private(target)):
            return PUBLIC_EVENTS_COPY.replace('{create-event}', target.mention)
    except (ServerMessageError, ValueError, TypeError, KeyError):
        pass
    return PUBLIC_EVENTS_COPY.replace('{create-event}', '#suggest-event')


TEMP_VOICE_COPY = "# 🔊 Temporary Voice\n\nJoin **➕ Create Voice** in the voice area to create your own temporary room. GamerHQ moves you into the room when it is ready.\n\nUse **Manage Voice** below or `/voice manage` to rename your room, set a user limit, lock or unlock access, invite players, or manage blocked players.\n\n**Make Private** hides your room: only you, people already inside, staff and players you invite can see it. **Make Public** opens it again.\n\nOnly the room owner or authorized staff can manage the room. Empty temporary rooms are removed automatically. Closing an occupied room requires confirmation."


def temporary_voice_board(guild):
    """Use only the verified mapped Host text channel, never the Guide."""
    from services.shared_event_category import safe_voice_board, owned_ids
    from services.server_configuration_preview import skill_configuration
    raw = db.get_setting(f'managed_channel:{guild.id}:manage-voice')
    if not raw or not raw.isdecimal():
        return None
    try:
        target = guild.get_channel(int(raw))
        protected, _ = skill_configuration(guild)
        return target if target is not None and safe_voice_board(
            guild, target, protected, owned=owned_ids(guild)) else None
    except (ServerMessageError, ValueError, TypeError, KeyError):
        return None


def specs(guild):
    from services.support_service import message_key, section_channel
    result = {}
    result[f'instant_gaming_message:{guild.id}:gaming-news'] = ('Gaming News', f'managed_channel:{guild.id}:gaming-news', [])
    for section, label in [('intro', 'Support GamerHQ'), ('free_games', 'Free Games'),
                           ('amazon', 'Headset Deals'), ('anime_deals', 'Anime Deals'),
                           ('tech_deals', 'PC Parts Deals'), ('setup_deals', 'Mouse & Keyboard Deals'),
                           ('controller_deals', 'Controller Deals'), ('monitor_deals', 'Monitor Deals'),
                           ('household', 'Random Coupons'),
                           ('instant_gaming', 'Gaming Deals'), ('pixverse', 'AI News')]:
        action = 'ELECTRICITY_REQUEST' if section == 'household' else None
        result[message_key(guild, section)] = (label, f'managed_channel:{guild.id}:{section_channel(section)}', ([action, 'HOUSEHOLD_CHECK_REQUEST'] if section == 'household' else [action]) if action else [])
    for key, name, label, action in [('central_guide', 'guide', 'Guide', 'TRANSLATE_GUIDE'),
                                    ('suggestions_entry', 'suggestions', 'Suggestions', 'SUBMIT_SUGGESTION'),
                                    ('ticket_entry', 'need-support', 'Need Support', 'CREATE_SUPPORT_TICKET'),
                                    ('community_events', 'community-events', 'Community Events', 'CREATE_EVENT')]:
        actions = [action] if action else []
        if key == 'ticket_entry':
            actions.append('EVENT_REQUEST')
        result[f'{key}:{guild.id}'] = (label, f'managed_channel:{guild.id}:{name}', actions)
    from services import team_recruitment_board as recruitment
    if recruitment.requested(guild):
        result[recruitment.key(guild)] = ('Applications', recruitment.mapping(guild), list(recruitment.ACTIONS))
    from services.role_panel_service import channel as role_channel, message_keys, SECTIONS, panel_groups
    board = role_channel(guild)
    if board:
        keys = message_keys(guild, board)
        mapping = f'managed_channel:{guild.id}:choose-your-roles'
        result[keys['intro']] = ('Profile Settings', mapping, ['ROLE_PROFILE', 'ROLE_MEMBERCARD', 'ROLE_PERSONAL', 'ROLE_SUGGEST', 'STREAMER_ROLE',
                                                                   'STREAMER_JOIN'])
        for section, group, _ in SECTIONS:
            actions = [f'ROLE_{o.key}' for name in (() if section == 'platform' else panel_groups(group)) for o in ROLE_GROUPS[name]]
            if section == 'notifications':
                actions.append('ROLE_gender-unspecified')
            if section == 'platform':
                actions.append('ROLE_SUGGEST')
            if section == 'gaming_content':
                actions.append('OPEN_PLATFORMS')
            elif section == 'language':
                actions.append('OPEN_INTERESTS')
            # Keep old customized controls valid until the owner resets that pin.
            legacy = {'notifications': '🔔 Notifications', 'gaming_content': '📰 Gaming Content',
                      'language': '🗣️ Language', 'platform': '🖥️ Platform'}[section]
            result[keys[section]] = (group, mapping, list(dict.fromkeys(actions + ([f'ROLE_{o.key}' for o in ROLE_GROUPS.get(legacy, ())]) + (['ROLE_english', 'ROLE_german'] if section == 'language' else []))))
    welcome = db.get_setting(f'onboarding:{guild.id}:welcome')
    if welcome and welcome.isdigit():
        result[f'server_pinned_message_{welcome}'] = ('Welcome', f'onboarding:{guild.id}:welcome', ['START_ONBOARDING'])
    # Only existing mapped public core destinations may be enrolled.
    from services.community_structure_service import core_channel
    from services.server_operations import private
    from cogs.server import setting_key_for
    for name, label, actions in (
        ('looking-for-group', 'Looking for Group', ['BROWSE_PUBLIC_EVENTS']),
        ('create-event', 'Create Event', ['CREATE_EVENT', 'MY_EVENTS', 'EVENT_INVITATIONS']),
    ):
        mapping = f'managed_channel:{guild.id}:{name}'
        try:
            target = core_channel(guild, name)
        except ServerMessageError:
            continue
        if target and db.get_setting(mapping) == str(target.id) and not private(target):
            result[setting_key_for(target)] = (label, mapping, actions)
    from services.game_service import choose_games_channel_id
    mapping = f'managed_channel:{guild.id}:choose-your-games'
    raw = db.get_setting(mapping)
    games_board = guild.get_channel(int(raw)) if raw and raw.isdigit() else None
    if (games_board in guild.text_channels and games_board.id == choose_games_channel_id(guild.id)
            and not private(games_board)):
        result['choose_games_message_id'] = ('Choose Your Games', mapping, ['SELECT_GAMES', 'SUGGEST_GAME'] + [action for action in ACTIONS if action.startswith('GAME_QUICK_')])
    from services.command_guide_service import COMMUNITY_GUIDE_CHANNEL_KEY, COMMUNITY_GUIDE_MESSAGE_KEYS
    raw = db.get_setting(COMMUNITY_GUIDE_CHANNEL_KEY)
    commands = guild.get_channel(int(raw)) if raw and raw.isdigit() else None
    if commands in guild.text_channels and not private(commands):
        from services.onboarding_service import alias
        if alias(commands.name) in {'bot-commands', 'community-commands'}:
            result[COMMUNITY_GUIDE_MESSAGE_KEYS[0]] = ('Bot Commands', COMMUNITY_GUIDE_CHANNEL_KEY, [])
    if temporary_voice_board(guild):
        result[f'temporary_voice_intro:{guild.id}'] = ('Temporary Voice', f'managed_channel:{guild.id}:manage-voice', ['MANAGE_VOICE'])
    if public_events_board(guild):
        result[f'public_events_intro:{guild.id}'] = ('Public Events', f'managed_channel:{guild.id}:public-events', [])
    from services import managed_rules as rules
    if rules.destination(guild):
        result[rules.key(guild)] = ('Rules', rules.mapping(guild), [])
    for key, (_, mapping, label, _) in information_boards(guild).items():
        result[key] = (label, mapping, [])
    from services.channel_change_service import removed
    return {key: spec for key, spec in result.items() if not removed(guild, spec[1].split(':')[-1])}




def require_admin(guild, user):
    if not authorized(guild, user):
        raise ServerMessageError('Only the server owner or an administrator may edit managed messages.')


def load(key):
    with db.connect() as conn:
        row = conn.execute('SELECT state_json FROM managed_message_content WHERE setting_key=?', (key,)).fetchone()
    return json.loads(row['state_json']) if row else None


def store(state, audit=None):
    with db.connect() as conn:
        conn.execute('INSERT INTO managed_message_content VALUES (?,?,?) ON CONFLICT(setting_key) DO UPDATE SET state_json=excluded.state_json',
                     (state['key'], state['guild_id'], json.dumps(state, ensure_ascii=False)))
        if audit:
            conn.execute('INSERT INTO managed_message_audit (guild_id,actor_id,channel_id,setting_key,content_changed,buttons_changed,before_hash,after_hash,action,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)', audit)


def records(guild):
    with db.connect() as conn:
        rows = conn.execute('SELECT state_json FROM managed_message_content WHERE guild_id=?', (guild.id,)).fetchall()
    return [state for row in rows if not (state := json.loads(row['state_json'])).get('retired')]




def validate(guild, key, content, buttons, *, known=None):
    """known: specs(guild), when one check covers many boards; reading them is slow."""
    spec = (specs(guild) if known is None else known).get(key)
    if not spec:
        raise ServerMessageError('This message is not an editable GamerHQ board.')
    if not isinstance(content, str) or not content.strip() or len(content.encode('utf-16-le')) // 2 > 2000:
        raise ServerMessageError('Content must contain 1–2000 Discord characters. Nothing was saved.')
    if not isinstance(buttons, list) or len(buttons) > 25:
        raise ServerMessageError('A message supports at most 25 buttons.')
    from services import managed_rules as rules
    if key == rules.key(guild) and buttons:
        raise ServerMessageError('Rules is a text-only board; buttons are not supported.')
    seen = set()
    for b in buttons:
        if not isinstance(b, dict) or set(b) != {'label', 'emoji', 'type', 'target', 'enabled'}:
            raise ServerMessageError('Malformed button configuration.')
        if not isinstance(b['label'], str) or not b['label'].strip() or len(b['label'].encode('utf-16-le')) // 2 > 80:
            raise ServerMessageError('Button labels must contain 1–80 characters.')
        if type(b['enabled']) is not bool or not isinstance(b['emoji'], str) or len(b['emoji']) > 100:
            raise ServerMessageError('Invalid button enabled/emoji setting.')
        if b['emoji']:
            custom = re.fullmatch(r'<a?:\w{2,32}:(\d{15,22})>', b['emoji'])
            unicode_emoji = (len(b['emoji']) <= 16 and
                             re.fullmatch(r'[\U0001F000-\U0001FAFF\u2190-\u23FF\u2600-\u27BF\u2B00-\u2BFF\u00A9\u00AE\u203C\u2049\u2122\u2139\u3030\u303D\u3297\u3299\uFE0F\u200D\u20E3\d#*]+', b['emoji'])
                             and any(ord(c) > 127 for c in b['emoji']))
            if custom:
                emoji = guild.get_emoji(int(custom.group(1)))
                if not emoji or not emoji.is_usable():
                    raise ServerMessageError('Select a custom emoji from this server that the bot can use.')
            elif not unicode_emoji:
                raise ServerMessageError('Use a Unicode emoji or an available custom emoji from this server.')
        if not isinstance(b['target'], str):
            raise ServerMessageError('Invalid button target.')
        if b['type'] == 'LINK':
            validate_url(b['target'])
        elif b['type'] == 'ACTION' and b['target'] in spec[2] and b['target'] not in seen:
            seen.add(b['target'])
        else:
            raise ServerMessageError('Choose a unique allowlisted action for this message; arbitrary callbacks are not allowed.')


def serialize_view(view):
    result = []
    for item in view.children if view else []:
        action = next((key for key, (_, cid) in ACTIONS.items() if cid == item.custom_id), None)
        if not isinstance(item, discord.ui.Button) or (not item.url and not action):
            raise ServerMessageError('Unsupported managed component; review the board configuration.')
        result.append(dict(label=item.label, emoji=str(item.emoji) if item.emoji else '',
                           type='LINK' if item.url else 'ACTION', target=item.url or action, enabled=not item.disabled))
    return result


def render(buttons, *, preview=False, guild=None):
    view = discord.ui.View(timeout=180 if preview else None)
    # Only the complete canonical compact game layout has special grouping.
    compact_targets = ['SELECT_GAMES', 'GAME_QUICK_POPULAR', 'GAME_QUICK_A_E',
                       'GAME_QUICK_F_J', 'GAME_QUICK_K_O', 'GAME_QUICK_P_T',
                       'GAME_QUICK_U_Z', 'GAME_QUICK_OTHER', 'SUGGEST_GAME']
    compact_rows = [0, 1, 2, 2, 2, 2, 2, 3, 4]
    compact = [b.get('target') for b in buttons] == compact_targets
    for index, config in enumerate(buttons):
        if config['type'] == 'ACTION' and not preview:
            from cogs.tickets import SupportOffers, TicketEntry
            from cogs.suggestions import SuggestionEntryView
            from cogs.lfg import LFGHubView
            action = config['target']
            if action == 'EVENT_REQUEST':
                from services import ticket_service as tickets
                if guild is None or tickets.event_request_role(guild) is None:
                    continue
            if action == 'HOUSEHOLD_CHECK_REQUEST':
                item = discord.ui.Button(label=config['label'], emoji=config['emoji'] or None, disabled=True, custom_id=ACTIONS[action][1])
                view.add_item(item)
                continue
            if action in {'ROLE_english', 'ROLE_german'}:
                continue  # Legacy controls are inert; explicit Repair removes their stored configuration.
            from cogs.roles import OnboardingEntry, ChooseRolesHubView, RoleToggleView, RoleSuggestionView
            from cogs.event_manager import EventBrowseEntry, EventCreateEntry
            source = (OnboardingEntry() if action == 'START_ONBOARDING' else
                      TicketEntry() if action in {'CREATE_SUPPORT_TICKET', 'EVENT_REQUEST'} else
                      SuggestionEntryView() if action == 'SUBMIT_SUGGESTION' else
                      LFGHubView() if action == 'CREATE_EVENT' else
                      SupportOffers())
            if action in RECRUITMENT_ACTIONS:
                from cogs.tickets import TeamRecruitmentBoard
                source = TeamRecruitmentBoard()
            if action == 'TRANSLATE_GUIDE':
                from cogs.text_translations import TranslateView
                source = TranslateView('guide')
            if action == 'MANAGE_VOICE':
                from cogs.voice_controls import VoiceManageEntry
                source = VoiceManageEntry()
            if action in {'SELECT_GAMES', 'SUGGEST_GAME'}:
                from cogs.games import ChooseGamesButtons
                source = ChooseGamesButtons()
            if action in {'OPEN_PLATFORMS', 'OPEN_INTERESTS'}:
                from cogs.roles import PreferenceEntryView
                source = PreferenceEntryView()
            if action.startswith('GAME_QUICK_'):
                from cogs.games import GameQuickEntryView
                source = GameQuickEntryView()
            if action == 'BROWSE_PUBLIC_EVENTS':
                source = EventBrowseEntry()
            elif action in {'MY_EVENTS', 'EVENT_INVITATIONS'}:
                source = EventCreateEntry()
            if action == 'STREAMER_ROLE':
                import config as runtime_config
                if not runtime_config.STREAMER_ROLE_SELECTION_ENABLED:
                    continue
            if action in HUB_ACTIONS:
                source = ChooseRolesHubView()
            if action == 'ROLE_SUGGEST':
                source = RoleSuggestionView()
            elif action == 'ROLE_gender-unspecified':
                source = RoleToggleView('Gender')
            elif action.startswith('ROLE_') and action not in HUB_ACTIONS:
                group = next(g for g, options in ROLE_GROUPS.items() if any('ROLE_' + o.key == action for o in options))
                source = RoleToggleView(group)
            original = next(b for b in source.children if b.custom_id == ACTIONS[action][1])
            item = discord.ui.Button(style=original.style, custom_id=original.custom_id)
            item.callback = original.callback
        elif config['type'] == 'LINK' and not preview:
            item = discord.ui.Button(style=discord.ButtonStyle.link, url=config['target'])
        else:
            # Preview controls cannot open links or trigger real ticket actions.
            item = discord.ui.Button(style=discord.ButtonStyle.secondary, custom_id=f'preview:{index}')
        item.label, item.emoji = config['label'], config['emoji'] or None
        item.disabled, item.row = preview or not config['enabled'], compact_rows[index] if compact else index // 5
        view.add_item(item)
    return view


def owns(state, channel, message):
    return bool(isinstance(state, dict) and state.get('guild_id') == channel.guild.id and state.get('channel_id') == channel.id
                and state.get('message_id') == message.id and channel.guild.me
                and message.author.id == channel.guild.me.id
                and digest(message.content) == state.get('content_hash'))


def mapped(guild, state, *, known=None):
    spec = (specs(guild) if known is None else known).get(state['key'])
    return bool(spec and str(state['channel_id']) == db.get_setting(spec[1])
                and str(state['message_id']) == db.get_setting(state['key']))


def partner_migration_pending(guild, key):
    return key.startswith('partner_message:') and any(
        db.get_setting(f'{name}:{guild.id}') for name in ('partner_reorder', 'partner_split', 'household_migration'))


async def inspect(guild, state):
    if partner_migration_pending(guild, state['key']):
        raise ServerMessageError('Partner migration is pending. Review its owning migration before editing; generic repair preserves it.')
    if not mapped(guild, state):
        raise ServerMessageError('Managed mapping changed or is missing. Run /server health and /server reconcile.')
    if any(other['key'] != state['key'] and (other['channel_id'], other['message_id']) == (state['channel_id'], state['message_id'])
           for other in records(guild)):
        raise ServerMessageError('Multiple managed keys refer to this message. Manual review required.')
    channel = guild.get_channel(state['channel_id'])
    if channel not in guild.text_channels:
        raise ServerMessageError('Managed channel is missing.')
    from services import team_recruitment_board as recruitment
    if state['key'] == recruitment.key(guild):
        from services.server_operations import public_message_issue
        if channel != recruitment.destination(guild) or await public_message_issue(guild, channel, publish=True):
            raise ServerMessageError('Applications destination or permissions need owner review.')
        if problem := await recruitment.history_problem(guild, channel):
            raise ServerMessageError(problem)
    message = await fetch_message(channel, state['message_id'])
    from services import managed_rules as rules
    if state['key'] == rules.key(guild):
        from database import tenants
        from services.server_operations import public_message_issue
        tenants.require_guild(guild.id)
        if channel != rules.destination(guild) or not rules.plain(message) or await public_message_issue(guild, channel):
            raise ServerMessageError('Rules destination or text-only message identity needs review.')
    if (not owns(state, channel, message) or not message.pinned or state.get('pending')
            or digest(state['content']) != state['content_hash']):
        raise ServerMessageError('Message ownership, fingerprint, pin or pending delivery needs repair. Reopen after health/setup.')
    return message


async def available(guild):
    result = []
    from services import team_recruitment_board as recruitment
    try:
        recruitment.upgrade_defaults(guild)
    except (sqlite3.Error, KeyError, TypeError, ValueError):
        pass
    from services import managed_rules as rules
    try:
        rules.upgrade_defaults(guild)
    except (sqlite3.Error, KeyError, TypeError, ValueError, ServerMessageError):
        pass
    for state in records(guild):
        await let_others_run()
        try:
            validate(guild, state['key'], state['content'], state['buttons'])
            await inspect(guild, state)
        except (ServerMessageError, discord.HTTPException, KeyError, TypeError, ValueError, TimeoutError):
            continue
        result.append(state)
    return result


async def health(guild, *, messages=True):
    """Read-only checks; never bootstrap missing registrations during a scan."""
    issues = []
    seen = set()
    try:
        states = records(guild)
        registered = {state['key'] for state in states}
        known = specs(guild)
        for key in known:
            if db.get_setting(key) and key not in registered:
                issues.append('A mapped board is not registered yet; register it through confirmed /server repair.')
        for state in states:
            await let_others_run()
            try:
                validate(guild, state['key'], state['content'], state['buttons'], known=known)
                validate(guild, state['key'], state['default_content'], state['default_buttons'], known=known)
                identity = (state['channel_id'], state['message_id'])
                if identity in seen or not mapped(guild, state, known=known) or not guild.get_channel(state['channel_id']) or state.get('pending'):
                    raise ServerMessageError('Registry mapping or delivery needs review.')
                seen.add(identity)
                if messages:
                    await inspect(guild, state)
            except (ServerMessageError, discord.HTTPException, KeyError, TypeError, ValueError, TimeoutError):
                issues.append('A managed board has invalid configuration, ownership, mapping, pin or pending delivery.')
    except (KeyError, TypeError, ValueError):
        issues.append('Managed content storage is malformed; manual review required.')
    return issues


def legacy_notification_key(guild):
    return f'role_message:{guild.id}:language'


async def notification_control_draft(guild, state, message):
    """Recognize only the retired Stream Updates slot of the existing role pin."""
    from cogs.roles import RoleToggleView
    from services.server_operations import component_payload_matches, public_message_issue
    from services.managed_content_pack import verify_host_destination
    from services.message_reconciliation import references, fingerprint
    key = legacy_notification_key(guild)
    if state['key'] != key or state['buttons'] != state['default_buttons']:
        raise ServerMessageError('Notification controls are customized or unavailable; manual review required.')
    channel = message.channel
    if await public_message_issue(guild, channel, publish=True):
        raise ServerMessageError('Notification pin destination or permissions need review.')
    verify_host_destination(guild, channel)
    references(message.id, key)
    if message.embeds or getattr(message, 'attachments', []) or getattr(message, 'webhook_id', None):
        raise ServerMessageError('Notification pin contains unsupported components.')
    current_view = RoleToggleView('🔔 Interests & Notifications')
    buttons = serialize_view(current_view)
    old = state['buttons']
    if (len(old) != len(buttons) or
            [b.get('target') for b in old] != [
                'ROLE_stream-updates' if b['target'] == 'ROLE_public-events' else b['target'] for b in buttons]):
        raise ServerMessageError('No exact legacy notification control pattern; manual review required.')
    expected = discord.ui.View(timeout=None)
    for previous, canonical in zip(old, buttons):
        if canonical['target'] == 'ROLE_public-events':
            if (previous.get('type') != 'ACTION' or previous.get('label') != 'Stream Updates'
                    or previous.get('enabled') is not True):
                raise ServerMessageError('Legacy notification control differs; manual review required.')
            custom_id = 'gamerhq:preference:base:stream-updates'
        else:
            if previous != canonical:
                raise ServerMessageError('Other notification controls differ; manual review required.')
            custom_id = ACTIONS[canonical['target']][1]
        expected.add_item(discord.ui.Button(label=previous['label'], emoji=previous['emoji'] or None,
                                            custom_id=custom_id, disabled=not previous['enabled']))
    if not component_payload_matches(
            [component.to_dict() for component in getattr(message, 'components', [])],
            expected.to_components()):
        raise ServerMessageError('Live notification controls differ from the saved controls.')
    from services.role_service import preference_role
    try:
        preference_role(guild, 'base', 'public-events')
    except ValueError:
        raise ServerMessageError('Public Events role binding needs review; no button was changed.') from None
    validate(guild, key, state['content'], buttons)
    return dict(key=key, version=state['version'], snapshot=digest(state),
                fingerprint=fingerprint(message), content=state['content'], buttons=buttons)


async def preview_notification_controls(guild, user):
    require_admin(guild, user)
    state = load(legacy_notification_key(guild))
    if not state:
        raise ServerMessageError('No registered notification pin.')
    message = await inspect(guild, state)
    draft = await notification_control_draft(guild, state, message)
    require_admin(guild, user)
    return draft


def has_compact_selector_defaults(state):
    return bool(state and any(
        b.get('target') in {'OPEN_PLATFORMS', 'OPEN_INTERESTS'}
        or str(b.get('target', '')).startswith('GAME_QUICK_')
        for b in state.get('default_buttons', ())))


def compact_selector_defaults(key):
    return has_compact_selector_defaults(load(key))


def new_compact_selector_buttons(guild, key):
    """Defaults for a genuinely new, verified Host board, never adoption."""
    from cogs.roles import PreferenceEntryView
    from cogs.games import ChooseGamesButtons, GameQuickEntryView
    if key == f'role_message:{guild.id}:gaming_content':
        return [serialize_view(PreferenceEntryView())[0]]
    if key == f'role_message:{guild.id}:language':
        return [serialize_view(PreferenceEntryView())[1]]
    if key == 'choose_games_message_id':
        browse, suggest = serialize_view(ChooseGamesButtons())
        browse['label'] = 'Browse Games'
        return [browse, *serialize_view(GameQuickEntryView()), suggest]
    return None


def selector_default_view(key, legacy_view):
    # Retain owner-approved compact defaults across refresh/reconciliation.
    state = load(key)
    return render(state['default_buttons']) if has_compact_selector_defaults(state) else legacy_view


async def save(guild, user, draft, *, reset=False, confirmed=False, content_only=False,
               notification_repair=False, compact_selector_repair=False):
    require_admin(guild, user)
    if not confirmed:
        raise ServerMessageError('Preview and explicitly confirm before saving or resetting.')
    key = draft['key']
    async with lock(key):
        state = load(key)
        if not state or state['version'] != draft['version']:
            raise ServerMessageError('This edit is stale. Reopen the editor to load the latest version.')
        if content_only and (reset or state.get('guild_id') != guild.id or
                draft.get('snapshot') != digest(state)):
            raise ServerMessageError('This content preview is stale. Export and review again.')
        message = await inspect(guild, state)
        from services import managed_rules as rules
        if key == rules.key(guild):
            from services.server_operations import public_message_issue
            if issue := await public_message_issue(guild, message.channel, publish=True):
                raise ServerMessageError(issue)
        require_admin(guild, user)
        if notification_repair:
            if reset or content_only or draft != await notification_control_draft(guild, state, message):
                raise ServerMessageError('Notification control preview changed; review again.')
            require_admin(guild, user)
        if compact_selector_repair:
            from services import compact_selector_migration as migration
            migration.require_owner(guild, user)
            if (reset or content_only or notification_repair
                    or draft != await migration.draft_for(guild, state, message)):
                raise ServerMessageError('Selector preview changed; review again.')
            migration.require_owner(guild, user)
        updated = copy.deepcopy(state)
        updated['content'] = state['default_content'] if reset else draft['content']
        updated['buttons'] = copy.deepcopy(state['buttons'] if content_only else
                                           state['default_buttons'] if reset else draft['buttons'])
        validate(guild, key, updated['content'], updated['buttons'])
        view = (None if content_only else rules.view() if key == rules.key(guild)
                else render(updated['buttons'], guild=guild))
        if notification_repair or compact_selector_repair:
            updated['default_buttons'] = copy.deepcopy(updated['buttons'])
        if compact_selector_repair and key == 'choose_games_message_id':
            from services.game_service import build_choose_games_message
            updated['default_content'] = build_choose_games_message(compact=True)
        updated.update(customized=state['customized'] if notification_repair or compact_selector_repair else not reset,
                       version=state['version'] + 1, pending=True)
        # Durable intent before Discord: failed/uncertain HTTP is recovered by
        # normal refresh, never by recreating a pin from an editor interaction.
        audit = (guild.id, user.id, state['channel_id'], key,
                 state['content'] != updated['content'], state['buttons'] != updated['buttons'],
                 digest([state['content'], state['buttons']]), digest([updated['content'], updated['buttons']]),
                 'compact-selector-repair' if compact_selector_repair else 'notification-control-repair' if notification_repair else 'content-update' if content_only else 'reset' if reset else 'edit', int(time.time()))
        store(updated, audit)
        try:
            if notification_repair:
                await message.edit(view=view, allowed_mentions=discord.AllowedMentions.none())
            elif compact_selector_repair:
                await message.edit(content=updated['content'], view=view, allowed_mentions=discord.AllowedMentions.none())
            elif content_only:
                await message.edit(content=updated['content'], allowed_mentions=discord.AllowedMentions.none())
            else:
                await message.edit(content=updated['content'], embed=None, view=view, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as exc:
            if exc.status == 400:
                # A definite validation rejection did not update Discord. Restore
                # the prior canonical state so the editor remains usable.
                state['version'] = updated['version']
                rejection = (guild.id, user.id, state['channel_id'], key, False, False,
                             audit[7], audit[6], 'delivery-rejected', int(time.time()))
                store(state, rejection)
                raise ServerMessageError('Discord rejected the content or components. Previous content was restored; reopen the editor and correct the draft.') from None
            raise ServerMessageError('Changes are stored, but Discord delivery is unconfirmed. Inspect pending delivery with /server health; do not repeat this save.') from None
        updated.update(pending=False, content_hash=digest(updated['content']))
        store(updated)
        return updated


def canonical_boards(guild, bot=None, *, warnings=None, defaults=False):
    """Existing owning renderers supply defaults; no second copy of canonical text."""
    from services.community_structure_service import core_channel, guide_text, EVENTS_INTRO
    from services.support_service import support_sections, section_channel, resource, message_key, support_text, PARTNER_CHANNELS
    from services.instant_gaming_service import CHANNELS, resolve, message_key as ig_key
    from cogs.server import future_community_copies
    def guarded(function):
        def read(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except (ServerMessageError, ValueError, KeyError, TypeError):
                if warnings is not None:
                    label = args[1] if len(args) > 1 and isinstance(args[1], str) else function.__name__.replace('_', ' ').title()
                    warnings.append(f'{label}: existing resource needs review in /server reconcile.')
                return None
        return read
    core_channel, guide_text = guarded(core_channel), guarded(guide_text)
    resource, support_text, resolve = guarded(resource), guarded(support_text), guarded(resolve)
    result = {}
    for name, content in future_community_copies().items():
        result[f'server_future_{name}_message_id'] = (core_channel(guild, name), content)
    result[f'central_guide:{guild.id}'] = (core_channel(guild, 'guide'), guide_text(guild))
    # Merged into #events (2026-12-22): only an existing #community-events keeps its intro.
    community_events = core_channel(guild, 'community-events')
    if community_events:
        result[f'community_events:{guild.id}'] = (community_events, EVENTS_INTRO)
    for section, content, _ in support_sections():
        if section == 'intro':
            content = support_text({name: target for name in ['support-gamerhq', *PARTNER_CHANNELS]
                                    if (target := resource(guild, name))})
        result[message_key(guild, section)] = (resource(guild, section_channel(section)), content)
    for name, (_, content) in CHANNELS.items():
        if name != 'gaming-deals':
            result[ig_key(guild, name)] = (resolve(guild, name), content)
    from services import role_panel_service as panels
    board = guarded(panels.channel)(guild)
    if board:
        keys = panels.message_keys(guild, board)
        result[keys['intro']] = (board, panels.INTRO)
        for section, group, text in panels.SECTIONS:
            result[keys[section]] = (board, guarded(panels.panel_text)(group, text))
    from services.onboarding_service import unique, welcome_text
    raw = db.get_setting(f'onboarding:{guild.id}:welcome')
    welcome = guild.get_channel(int(raw)) if raw and raw.isdigit() else guarded(unique)(guild.text_channels, 'welcome')
    if welcome and welcome.category and welcome.category.name:
        result[f'server_pinned_message_{welcome.id}'] = (welcome, guarded(welcome_text)(guild))
    from cogs.suggestions import ENTRY_TEXT
    result[f'suggestions_entry:{guild.id}'] = (core_channel(guild, 'suggestions'), ENTRY_TEXT)
    from services.ticket_service import entry_text as ticket_text
    result[f'ticket_entry:{guild.id}'] = (core_channel(guild, 'need-support'), ticket_text(guild))
    from services import team_recruitment_board as recruitment
    if recruitment.requested(guild):
        result[recruitment.key(guild)] = (recruitment.destination(guild), recruitment.COPY)
    # Owning renderers provide canonical defaults for both editable and audit-only boards.
    from cogs.server import setting_key_for, default_copy_for, resolve_channel_placeholders
    for name in ('create-event', 'looking-for-group'):
        board = core_channel(guild, name)
        if board:
            result[setting_key_for(board)] = (board, guarded(resolve_channel_placeholders)(guild, default_copy_for(board)))
    from services import game_service as games
    board = guild.get_channel(games.choose_games_channel_id(guild.id))
    from services.server_operations import private
    if board in guild.text_channels and (games.CHOOSE_GAMES_CHANNEL_ID or not private(board)):
        result['choose_games_message_id'] = (board, games.build_choose_games_message(compact=compact_selector_defaults('choose_games_message_id')))
        for title, _ in games.build_choose_games_sections():
            result['choose_games_section_message_ids:' + games._choose_games_section_key(title)] = (board, title)
    from services import command_guide_service as guides
    def mapped_channel(key):
        raw = db.get_setting(key)
        return guild.get_channel(int(raw)) if raw and raw.isdigit() else None
    result[guides.COMMUNITY_GUIDE_MESSAGE_KEYS[0]] = (
        mapped_channel(guides.COMMUNITY_GUIDE_CHANNEL_KEY) or core_channel(guild, 'bot-commands'),
        (guarded(guides.build_community_command_guide_pages)(bot, guild) or [None])[0])
    if bot is not None:
        for key, page in guarded(guides.staff_command_pages)(bot, guild) or []:
            result[key] = (mapped_channel(guides.STAFF_GUIDE_CHANNEL_KEY), page)
        result[guides.STREAMER_GUIDE_MESSAGE_KEY] = (
            mapped_channel(guides.STREAMER_GUIDE_CHANNEL_KEY), guarded(guides.build_streamer_command_guide)(bot, guild))
    from services import streamer_hub_service as hub
    result['streamer_guide_message_id'] = (hub.channel(guild, 'streamer-guide'), guarded(hub.guide_text)(guild))
    from services import managed_rules as rules
    if (rules_channel := rules.destination(guild)):
        result[rules.key(guild)] = (rules_channel, rules.default_copy(guild))
    for key, (channel, _, _, legacy_copy) in information_boards(guild).items():
        state = load(key)
        result[key] = (channel, state['default_content'] if state else legacy_copy)
    if (voice := temporary_voice_board(guild)):
        result[f'temporary_voice_intro:{guild.id}'] = (voice, TEMP_VOICE_COPY)
    if (public := public_events_board(guild)):
        result[f'public_events_intro:{guild.id}'] = (public, public_events_copy(guild))
    # Apply persisted customization last, including the newly editable event and command boards.
    editor_specs = guarded(specs)(guild) or {}
    for state in records(guild):
        if state['key'] in editor_specs:
            raw = db.get_setting(editor_specs[state['key']][1])
            target = guild.get_channel(int(raw)) if raw and raw.isdigit() else result.get(state['key'], (None,))[0]
            content = result.get(state['key'], (None, state['content']))[1] if defaults and not state.get('customized') else state['content']
            result[state['key']] = (target, content)
    return result
