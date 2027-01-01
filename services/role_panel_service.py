"""Independent fixed role boards, using the existing message persistence/pin path."""
import asyncio
import discord
from database import db
from services.operation_context import fetch_message
from services.server_service import upsert_fixed_message, ServerMessageError
from services.onboarding_service import unique, set_read_only

INTRO = ('# 👤 Profile Settings\n\nNeed to update something about your profile?\n\n'
         '**Update Profile** · answer a few questions about you. Your member card in #membercards updates automatically.\n'
         '**Preview member card** · see your card.\n'
         '**Personal Details** · change the optional details you selected when joining GamerHQ.\n'
         '**Join as a Streamer** · add your channel link and get the Streamer role right away.')
# Delivered by docs/development/GAMERHQ_CONTENT_PACK_V1.json on 2026-12-09 and stored as customized since.
PACK_INTRO = ('# 👤 Profile Settings\n\nUse **Update Profile** to review or change the personal details you selected '
              'when joining GamerHQ.\n\nYou can update your profile whenever your preferences change. The gaming setup '
              'and notification options below can also be adjusted independently.')
# Retain the surviving slots/IDs. Explicit Repair retires the former About You slot.
SECTIONS = (
    ('gaming_content', '🎮 Gaming Setup', '## Choose your platforms\n\nSelect the platforms you usually play on.'),
    ('language', '🔔 Interests & Notifications', 'Choose the events and gaming content you want to hear about, '
     'and show your hobbies. Talk about them in the hobbies forum.'),
    ('platform', '💡 Missing something?', "Can't find the role or option you're looking for?"),
)
PANEL_GROUPS = {
    '🎮 Gaming Setup': ('🖥️ Platform',),
    '🔔 Interests & Notifications': ('🔔 Notifications', '📰 Gaming Content', '🎨 Hobbies'),
}


def panel_groups(group):
    from services.role_service import ROLE_GROUPS, PLAYSTYLE_GROUP
    groups = PANEL_GROUPS.get(group, (group,))
    if group == '🎮 Gaming Setup' and ROLE_GROUPS.get(PLAYSTYLE_GROUP):
        groups += (PLAYSTYLE_GROUP,)
    return groups


def panel_text(group, text):
    from services.role_service import ROLE_GROUPS, PLAYSTYLE_GROUP
    if group == '🎮 Gaming Setup' and ROLE_GROUPS.get(PLAYSTYLE_GROUP):
        text += '\n\n## Choose your playstyle\n\nChoose how you usually like to play.'
    return f'# {group}\n\n{text}'


LEGACY_TITLES = {'intro': '# 👤 Optional Settings', 'notifications': '# 🔔 Notifications',
                 'gaming_content': '# 📰 Gaming Content', 'language': '# 🗣️ Language', 'platform': '# 🖥️ Platform'}
_locks = {}


def channel(guild):
    raw = db.get_setting(f'managed_channel:{guild.id}:choose-your-roles')
    if raw and raw.isdigit():
        found = guild.get_channel(int(raw))
        return found if found in guild.text_channels else None
    try:
        return unique(guild.text_channels, 'choose-your-roles')
    except ServerMessageError:
        return None  # Ambiguity never authorizes adoption or writes.


def message_keys(guild, board):
    return {'intro': f'server_pinned_message_{board.id}',
            **{key: f'role_message:{guild.id}:{key}' for key, _, _ in SECTIONS}}


async def refresh(guild, *, section=None):
    from cogs.roles import ChooseRolesHubView, RoleToggleView
    board = channel(guild)
    if not board:
        return
    async with _locks.setdefault(guild.id, asyncio.Lock()):
        db.set_setting(f'managed_channel:{guild.id}:choose-your-roles', board.id)
        await set_read_only(board)
        keys = message_keys(guild, board)
        from services.managed_message_service import selector_default_view
        panels = [('intro', INTRO, ChooseRolesHubView())] + [
            (key, panel_text(group, text), selector_default_view(keys[key], RoleToggleView(group)))
            for key, group, text in SECTIONS]
        for key, content, view in panels:
            if section is not None and key != section:
                continue
            title = content.split('\n')[0]
            await upsert_fixed_message(board, setting_key=keys[key], content=content, pin=True, view=view,
                allowed_mentions=discord.AllowedMentions.none(),
                recover_match=lambda m, title=title, key=key: (m.content or '').startswith(title)
                or (m.content or '').startswith(LEGACY_TITLES[key])
                or (key == 'intro' and (m.content or '').startswith('# 👤 Choose Your Roles')))


async def refresh_intro(guild):
    """Startup: show the current text and buttons of Profile Settings (Join as a Streamer, owner 2026-12-31).

    Our own content pack text counts as standard text, otherwise it would hide every new button.
    A text the owner wrote stays; only its defaults follow, so Reset to Default offers the current ones.
    """
    from cogs.roles import ChooseRolesHubView
    from services import managed_message_service as managed
    board = channel(guild)
    if not board:
        return
    key = message_keys(guild, board)['intro']
    async with managed.lock(key):
        state = managed.load(key)
        if not state or state.get('pending') or state.get('retired'):
            return
        if (state.get('customized') and state['content'].strip() == PACK_INTRO
                and [button.get('target') for button in state['buttons']] == ['ROLE_PROFILE']):
            managed.store({**state, 'customized': False, 'version': state['version'] + 1})
    await upsert_fixed_message(board, setting_key=key, content=INTRO, pin=True, view=ChooseRolesHubView(),
                               allowed_mentions=discord.AllowedMentions.none(), create_missing=False)


async def sync(guild, *, repair=False):
    from services.role_service import ensure_base_roles
    await ensure_base_roles(guild)
    # Per-game LFG ping roles are retired (LFG removed in RC41; owner 2026-12-21):
    # never created again, Cleanup Roles offers the old ones.
    if repair:
        await retire_obsolete(guild)
    await refresh(guild)


async def retire_obsolete(guild):
    """Explicit Repair: retire only proven managed About You and language controls."""
    from services import managed_message_service as managed
    from services.role_service import retire_legacy_profile_mappings
    board = channel(guild)
    if not board:
        raise ServerMessageError('Profile channel unavailable; legacy cleanup needs review.')
    old_key = f'role_message:{guild.id}:notifications'
    async with managed.lock(old_key):
        raw, state = db.get_setting(old_key), managed.load(old_key)
        if raw:
            if not raw.isdigit() or raw in {db.get_setting(k) for k in message_keys(guild, board).values()}:
                raise ServerMessageError('Ambiguous legacy profile message mapping; nothing deleted.')
            try:
                message = await board.fetch_message(int(raw))
            except discord.NotFound:
                message = None
            if message:
                proven = managed.owns(state, board, message) if state else (
                    guild.me and message.author.id == guild.me.id and
                    (message.content or '').startswith(('# 👤 About You', '# 🔔 Notifications')))
                if not proven:
                    raise ServerMessageError('Legacy profile message ownership/content changed; manual review required.')
                try:
                    await message.delete()
                except discord.NotFound:
                    pass
            if state:
                state['retired'] = True
                managed.store(state)
            db.set_setting(old_key, '')
    # Preserve custom text and all unrelated buttons; remove only obsolete actions.
    for key in message_keys(guild, board).values():
        async with managed.lock(key):
            state = managed.load(key)
            if not state or not state.get('customized'):
                continue
            filtered = [b for b in state['buttons'] if b.get('target') not in {'ROLE_english', 'ROLE_german'}]
            if filtered == state['buttons']:
                continue
            message = await board.fetch_message(state['message_id'])
            if str(message.id) != db.get_setting(key) or not managed.owns(state, board, message):
                raise ServerMessageError('Legacy language controls need manual ownership review.')
            state.update(buttons=filtered, pending=True, version=state['version'] + 1)
            managed.store(state)
    retire_legacy_profile_mappings()


async def diagnostics(guild, *, messages=False):
    from services.role_service import ROLE_GROUPS, preference_role, normalize_role_name
    issues = []
    from services.role_service import profile_roles
    try:
        profile_roles(guild)
    except ValueError as exc:
        issues.append(str(exc))
    old_key = f'role_message:{guild.id}:notifications'
    if db.get_setting(old_key):
        issues.append('Legacy About You panel awaits explicit Repair.')
    from services.role_service import LEGACY_AGE_KEYS, LEGACY_LANGUAGES
    if any(db.get_managed_role_by_key('base', key) for key in LEGACY_LANGUAGES):
        issues.append('Legacy language role mappings await explicit Repair.')
    if any(db.get_managed_role_by_key('base', key) for key in LEGACY_AGE_KEYS):
        issues.append('Legacy age-group mappings await explicit Repair; member roles are preserved.')
    seen = set()
    for options in ROLE_GROUPS.values():
        for option in options:
            try:
                role = preference_role(guild, 'base', option.key)
                if role.id in seen:
                    issues.append('Multiple preferences reference the same role.')
                seen.add(role.id)
                if sum(normalize_role_name(r.name) == normalize_role_name(role.name) for r in guild.roles) > 1:
                    issues.append(f'Duplicate role: {option.label}')
            except ValueError:
                from services.role_service import find_discord_role, assignable
                try:
                    candidate = find_discord_role(guild, option)
                    detail = 'Adoption available' if assignable(candidate, guild) else 'Missing/unsafe role mapping'
                except ValueError:
                    detail = 'Duplicate role detected; MANUAL_REVIEW'
                issues.append(f'{detail}: {option.label}')
    board = channel(guild)
    if not board:
        return issues + ['Profile settings channel missing or ambiguous.']
    games_id = db.get_setting(f'managed_channel:{guild.id}:choose-your-games')
    if str(board.id) == str(games_id):
        issues.append('Profile and game selector share a channel mapping; owner review required.')
    ids = set()
    for key, value in message_keys(guild, board).items():
        from services.managed_message_service import load
        state = load(value)
        expected_title = INTRO.split('\n')[0] if key == 'intro' else '# ' + next(group for name, group, _ in SECTIONS if name == key)
        if state and not state.get('customized') and not state['content'].startswith(expected_title):
            issues.append(f'Profile section needs refresh: {key}')
        if state and state.get('customized') and state.get('buttons') != state.get('default_buttons'):
            issues.append(f'Customized profile controls: {key}; review/reset this pin for the grouped layout.')
        raw = db.get_setting(value)
        if not raw or not raw.isdigit():
            issues.append(f'Missing role message mapping: {key}')
            continue
        if raw in ids:
            issues.append(f'Duplicate role message mapping: {key}')
        ids.add(raw)
        if messages:
            try:
                msg = await fetch_message(board, int(raw))
                if msg.author.id != guild.me.id or not msg.pinned:
                    issues.append(f'Invalid/unpinned role message: {key}')
            except (discord.HTTPException, TimeoutError):
                issues.append(f'Role message unavailable: {key}')
    if messages:
        titles = [INTRO.split('\n')[0]] + [f'# {group}' for _, group, _ in SECTIONS]
        counts = dict.fromkeys(titles, 0)
        try:
            from services.message_reconciliation import history_snapshot, SCAN_LIMIT
            found, count = await history_snapshot(board)
            if count > SCAN_LIMIT: issues.append('Role history inspection is bounded; older unpinned content was not inspected.')
            for msg in found.values():
                if msg.author.id == guild.me.id:
                    title = (msg.content or '').split('\n')[0]
                    if title in counts:
                        counts[title] += 1
        except (discord.HTTPException, TimeoutError):
            issues.append('Role message history unavailable; duplicate inspection incomplete.')
        issues.extend(f'Duplicate role messages: {title}' for title, count in counts.items() if count > 1)
    return issues
