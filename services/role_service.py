from services.operation_context import measured
import json
import re
import asyncio
from dataclasses import dataclass

import discord

from database import db
from services.discord_permissions import role_below_host

# Names given by _ensure_lfg_roles; Discord may drop the emoji's variation selector.
RETIRED_LFG_NAME = re.compile(r'🔔\ufe0f? .+ LFG')

_preference_locks = {}
_role_sync_locks = {}


def _harmless(role, guild):
    return bool(role and role_below_host(role, guild.me) and
                role.permissions.value == 0 and guild.me.guild_permissions.manage_roles)


def assignable(role, guild):
    from services.staff_access import key
    return _harmless(role, guild) and db.get_setting(key(guild)) != str(role.id)


def game_role(guild, game_id, expected_role_id, *, selectable_only=True):
    """Resolve only the reviewed, currently selectable game-access mapping."""
    games = db.get_selector_games() if selectable_only else db.get_all_games()
    game = next((g for g in games if g['id'] == game_id), None)
    role = guild.get_role(int(game['role_id'])) if game and game.get('role_id') else None
    if not assignable(role, guild) or role.id != expected_role_id:
        raise ValueError('This game role changed or is unavailable. Reopen the selector or contact staff.')
    if (any(int(r['role_id']) == role.id for r in db.get_managed_roles()) or
            any(g['id'] != game_id and g.get('role_id') == role.id
                for g in db.get_all_games(active_only=False))):
        raise ValueError('This game role mapping needs staff review.')
    return role


async def _change_roles(member, add, remove, reason):
    """Apply reviewed changes to a member that was fetched just now.

    One request per role is slow for a long selection, and every request also refreshes
    the member card. More than two changes therefore go out as one member update. It
    sends the full role list, so small changes keep the per-role requests, which cannot
    touch a role that something else changes at the same moment.
    """
    if len(add) + len(remove) > 2:
        gone = {role.id for role in remove}
        kept = [r for r in member.roles if r.id not in gone and r != member.guild.default_role]
        try:
            await member.edit(roles=[*kept, *add], reason=reason)
            return
        except discord.Forbidden:
            pass  # Discord refused before changing anything; try the roles one by one.
    if remove:
        await member.remove_roles(*remove, reason=reason)
    if add:
        await member.add_roles(*add, reason=reason)


@measured('role_service_set_game_selection')
async def set_game_selection(member, changes):
    """Serialize explicit choices with profile/preferences; never toggle stale state.

    Each change is (game ID, reviewed role ID, enabled, notification preference).
    Validate the entire batch after refreshing membership and before any write.
    """
    async with _preference_locks.setdefault((member.guild.id, member.id), asyncio.Lock()):
        member = await member.guild.fetch_member(member.id)
        selected = []
        for game_id, expected_id, enabled, notification in changes:
            role = (preference_role(member.guild, 'lfg', str(game_id)) if notification
                    else game_role(member.guild, game_id, expected_id))
            if role.id != expected_id:
                raise ValueError('A role mapping changed. Reopen the selector.')
            selected.append((role, enabled))
        add = [r for r, enabled in selected if enabled and r not in member.roles]
        remove = [r for r, enabled in selected if not enabled and r in member.roles]
        await _change_roles(member, add, remove, 'GamerHQ confirmed game selection')
        for game_id, expected_id, enabled, notification in changes:
            if enabled and not notification:
                from services.game_channel_service import check_threshold
                role = member.guild.get_role(expected_id)
                count = len(role.members) if role else 0
                if role and role in add and member.id not in {m.id for m in role.members}:
                    count += 1  # gateway cache may not yet contain this successful grant
                await check_threshold(member.guild, game_id, count=count)


def preference_role(guild, kind, key):
    if kind == 'base' and key not in _expected_base_keys():
        raise ValueError('This preference is no longer available.')
    if kind == 'lfg':
        game = next((g for g in db.get_selectable_games() if str(g['id']) == str(key)), None)
        if not game:
            raise ValueError('This game is no longer available.')
    elif kind != 'base':
        raise ValueError('Unknown preference.')
    row = db.get_managed_role_by_key(kind, str(key))
    role = guild.get_role(int(row['role_id'])) if row else None
    if not assignable(role, guild):
        raise ValueError('This role is unavailable or unsafe. Please ask staff to run role setup.')
    if kind == 'base' and (any(g.get('role_id') == role.id for g in db.get_all_games(active_only=False))
                           or any(int(r['role_id']) == role.id for r in db.get_managed_roles('lfg'))):
        raise ValueError('The profile mapping points to another managed role; staff must repair it.')
    if kind == 'lfg' and any(g.get('role_id') == role.id for g in db.get_all_games(active_only=False)):
        raise ValueError('The notification mapping points to a game-access role; staff must repair it.')
    return role


def preference_roles(guild):
    """Every profile option that can be chosen right now, by key.

    The same checks as ``preference_role(guild, 'base', key)``, but the stored roles and
    games are read once for all options; unusable options are left out.
    """
    from services.staff_access import key as staff_key
    managed = db.get_managed_roles()
    mapped = {r['role_key']: int(r['role_id']) for r in managed if r['role_kind'] == 'base'}
    taken = {int(r['role_id']) for r in managed if r['role_kind'] == 'lfg'}
    taken.update(g['role_id'] for g in db.get_all_games(active_only=False) if g['role_id'])
    staff = db.get_setting(staff_key(guild))
    found = {}
    for key in _expected_base_keys() & mapped.keys():
        role = guild.get_role(mapped[key])
        if _harmless(role, guild) and staff != str(role.id) and role.id not in taken:
            found[key] = role
    return found


@measured('role_service_toggle_preference')
async def toggle_preference(member, kind, key, *, exclusive=None, expected_role_id=None, desired_enabled=None):
    async with _preference_locks.setdefault((member.guild.id, member.id), asyncio.Lock()):
        # Refresh memberships, so repeated clicks cannot race the gateway cache.
        member = await member.guild.fetch_member(member.id)
        if kind == 'base' and key == 'gender-unspecified':
            mapping = profile_roles(member.guild)
            held = [r for k, r in mapping.items() if k.startswith('gender-') and r in member.roles]
            if held:
                await member.remove_roles(*held, reason='GamerHQ private gender preference')
            return False
        if kind == 'base':
            exclusive = next((group for group in ('Gender', 'Age group')
                              if any(o.key == key for o in ROLE_GROUPS[group])), exclusive)
        role = preference_role(member.guild, kind, key)
        if expected_role_id is not None and role.id != expected_role_id:
            raise ValueError('A role mapping changed. Reopen the selection.')
        held = role in member.roles
        enabled = not held if desired_enabled is None else desired_enabled
        if enabled == held:
            return enabled
        if enabled:
            if exclusive:
                others = [r for k, r in profile_roles(member.guild).items()
                          if k != key and (k.startswith('gender-') if exclusive == 'Gender' else k.startswith('age-'))]
                held = [r for r in others if r in member.roles]
                if held:
                    await member.remove_roles(*held, reason='GamerHQ optional profile choice')
            await member.add_roles(role, reason='GamerHQ explicit notification/profile opt-in')
        else:
            await member.remove_roles(role, reason='GamerHQ notification/profile opt-out')
        return enabled


async def set_preferences(member, add, remove):
    """Add and remove several profile options at once, by key.

    Everything is validated before the first write. A new gender or age group
    replaces the previous one.
    """
    add, remove = set(add), set(remove)
    if add & remove or not add | remove <= _expected_base_keys():
        raise ValueError('Unsupported profile option.')
    async with _preference_locks.setdefault((member.guild.id, member.id), asyncio.Lock()):
        member = await member.guild.fetch_member(member.id)
        gained = [preference_role(member.guild, 'base', key) for key in sorted(add)]
        lost = {preference_role(member.guild, 'base', key) for key in remove}
        for group, prefix in (('Gender', 'gender-'), ('Age group', 'age-')):
            chosen = add & {o.key for o in ROLE_GROUPS[group]}
            if len(chosen) > 1:
                raise ValueError('Choose at most one gender and age group.')
            if chosen:
                lost.update(role for key, role in profile_roles(member.guild).items()
                            if key.startswith(prefix) and key not in chosen)
        gained = [role for role in gained if role not in member.roles]
        lost = [role for role in member.roles if role in lost]
        await _change_roles(member, gained, lost, 'GamerHQ profile choice on the website')


async def ensure_lfg_roles(guild):
    async with _role_sync_locks.setdefault(guild.id, asyncio.Lock()):
        return await _ensure_lfg_roles(guild)


async def _ensure_lfg_roles(guild):
    for game in db.get_selectable_games():
        key = str(game['id'])
        display = f"🔔 {game['name']} LFG"[:100]
        row = db.get_managed_role_by_key('lfg', key)
        role = guild.get_role(int(row['role_id'])) if row else None
        if role is None:
            matches = [r for r in guild.roles if r.name == display]
            if len(matches) > 1 or any(not assignable(r, guild) for r in matches):
                raise ValueError(f'MANUAL_REVIEW: ambiguous/unsafe LFG role for {game["name"]}.')
            role = matches[0] if matches else await guild.create_role(name=display, reason='GamerHQ per-game LFG opt-in')
            if any(g.get('role_id') == role.id for g in db.get_all_games(active_only=False)) or any(
                    int(r['role_id']) == role.id and (r['role_kind'], r['role_key']) != ('lfg', key)
                    for r in db.get_managed_roles()):
                raise ValueError('MANUAL_REVIEW: role already belongs to another resource.')
            db.upsert_managed_role(role_id=role.id, role_kind='lfg', role_key=key, role_group='Game LFG')
        if not assignable(role, guild):
            raise ValueError(f"Unsafe LFG role for {game['name']}; owner review required.")
        if role.name != display:
            await role.edit(name=display, reason='GamerHQ game-library notification role name')


def lfg_notification(guild, game_id, *, private=False, already_posted=False):
    """Only the first public post may notify explicitly opted-in game followers."""
    if not private and not already_posted:
        try:
            role = preference_role(guild, 'lfg', str(game_id))
            return f'<@&{role.id}>\n', discord.AllowedMentions(users=True, roles=[role], everyone=False)
        except ValueError:
            pass
    return '', discord.AllowedMentions(users=True, roles=False, everyone=False)


@dataclass(frozen=True)
class RoleOption:
    key: str
    label: str
    emoji: str
    aliases: tuple[str, ...] = ()


HOBBY_GROUP = "🎨 Hobbies"


ROLE_GROUPS: dict[str, tuple[RoleOption, ...]] = {
    "🖥️ Platform": (
        RoleOption("pc", "PC", "🖥️", ("computer",)),
        RoleOption("playstation", "PlayStation", "🎮", ("ps", "ps5", "ps4")),
        RoleOption("xbox", "Xbox", "🟩"),
        RoleOption("nintendo", "Nintendo", "🔴", ("switch", "nintendo switch")),
        RoleOption("mobile", "Mobile", "📱", ("phone",)),
    ),
    "📰 Gaming Content": (
        RoleOption("gaming-news", "Gaming News", "📰"),
        RoleOption("gaming-deals", "Gaming Deals", "🔥"),
    ),
    "Gender": (
        RoleOption("gender-male", "Male", "♂️"),
        RoleOption("gender-female", "Female", "♀️"),
        RoleOption("gender-diverse", "Non-binary / Diverse", "🏳️‍🌈"),
    ),
    "Age group": (
        RoleOption("age-under18", "Under 18", "🔹"),
        RoleOption("age-18-20", "18–20", "🔹"),
        RoleOption("age-21-22", "21–22", "🔹"),
        RoleOption("age-23-24", "23–24", "🔹"),
        RoleOption("age-25plus", "25+", "🔹"),
    ),
    "🔔 Notifications": (
        RoleOption("community-events", "Community Events", "🏆", ("events", "event notifications")),
        RoleOption("public-events", "Public Events", "🌐", ("public event notifications",)),
        RoleOption("giveaways", "Giveaways", "🎁", ("giveaway notifications",)),
    ),
    # Opt-in hobby roles, matching the topic tags of the #hobbies forum.
    # Cosmetic only: no channel access, no pings.
    HOBBY_GROUP: (
        RoleOption("hobby-movies", "Movies & TV", "🎬"),
        RoleOption("hobby-anime", "Anime & Manga", "🍥"),
        RoleOption("hobby-music", "Music", "🎵"),
        RoleOption("hobby-tech", "Tech & Coding", "💻"),
        RoleOption("hobby-sports", "Sports & Fitness", "🏋️"),
        RoleOption("hobby-food", "Food & Cooking", "🍳"),
        RoleOption("hobby-travel", "Travel", "✈️"),
        RoleOption("hobby-books", "Books", "📚"),
        RoleOption("hobby-art", "Art & Creativity", "🎨"),
        RoleOption("hobby-photography", "Photography", "📷"),
        # Owner 2026-12-29/30. Memes and clips share one role to save role slots (Discord: 250).
        RoleOption("hobby-board-games", "Board Games", "🎲"),
        RoleOption("hobby-pets", "Pets", "🐾"),
        RoleOption("hobby-memes", "Memes & Clips", "😂"),
    ),
}


# Personal onboarding/correction only; gaming preferences are independent quick controls.
PROFILE_STEPS = (('Gender', ('Gender',)), ('Age', ('Age group',)))
PERSONAL_GROUPS = ('Gender', 'Age group')
LEGACY_LANGUAGES = ('english', 'german')
LEGACY_AGE_KEYS = ('age-18-24', 'age-25-34', 'age-35plus')
# No active playstyles are configured; retired Casual/Competitive stay retired.
PLAYSTYLE_GROUP = '🎯 Playstyle'


def personal_keys():
    return {o.key for group in PERSONAL_GROUPS for o in ROLE_GROUPS[group]}


def retire_legacy_profile_mappings():
    """Explicit Repair only; never guess replacement profile choices.

    Retain Discord roles, role IDs and member assignments. Only remove obsolete
    mappings from the active GamerHQ profile registry so new profile sessions
    cannot silently interpret a broad legacy age band as a narrower age.
    """
    with db.connect() as conn:
        for key in LEGACY_LANGUAGES:
            conn.execute(
                "UPDATE managed_roles SET role_kind='legacy-profile', role_group='Legacy language' "
                "WHERE role_kind='base' AND role_key=?",
                (key,),
            )
        for key in LEGACY_AGE_KEYS:
            conn.execute(
                "UPDATE managed_roles SET role_kind='legacy-profile', role_group='Legacy age group' "
                "WHERE role_kind='base' AND role_key=?",
                (key,),
            )


def retire_language_mappings():
    """Backward-compatible alias for older repair callers."""
    retire_legacy_profile_mappings()


def profile_roles(guild):
    """Registry-only allowlist; reject unsafe, aliased or game-access mappings."""
    result = {o.key: preference_role(guild, 'base', o.key)
              for group in PERSONAL_GROUPS for o in ROLE_GROUPS[group]}
    legacy = db.get_managed_role_by_key('base', 'gender-unspecified')
    if legacy:
        role = guild.get_role(int(legacy['role_id']))
        if role:
            if not assignable(role, guild):
                raise ValueError('Legacy gender mapping needs staff review.')
            result['gender-unspecified'] = role
    protected = {g['role_id'] for g in db.get_all_games(active_only=False) if g.get('role_id')}
    protected.update(int(r['role_id']) for r in db.get_managed_roles('lfg'))
    ids = [r.id for r in result.values()]
    if len(set(ids)) != len(ids) or protected.intersection(ids):
        raise ValueError('Profile role mappings overlap another managed role; staff review required.')
    return result


@measured('role_service_save_profile')
async def save_profile(member, mapping_ids, original_ids, selected_keys):
    """Apply only reviewed profile differences; stale/replaced mappings fail closed."""
    async with _preference_locks.setdefault((member.guild.id, member.id), asyncio.Lock()):
        member = await member.guild.fetch_member(member.id)
        mapping = profile_roles(member.guild)
        if mapping_ids != {key: role.id for key, role in mapping.items()}:
            raise ValueError('Profile mappings changed. Reopen Update Profile.')
        if not selected_keys <= personal_keys():
            raise ValueError('Unsupported profile option.')
        for group in ('Gender', 'Age group'):
            if len(selected_keys & {o.key for o in ROLE_GROUPS[group]}) > 1:
                raise ValueError('Choose at most one gender and age group.')
        current = {r.id for r in member.roles} & set(mapping_ids.values())
        if current != original_ids:
            raise ValueError('Your profile changed during this session. Reopen Update Profile.')
        desired = {mapping_ids[key] for key in selected_keys}
        add = [r for r in mapping.values() if r.id in desired - current]
        remove = [r for r in mapping.values() if r.id in current - desired]
        if add:
            await member.add_roles(*add, reason='GamerHQ reviewed profile save')
        if remove:
            await member.remove_roles(*remove, reason='GamerHQ reviewed profile save')
        return len(add), len(remove)


def normalize_role_name(value: str) -> str:
    value = value.casefold().replace("&", "and")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


def _role_terms(option: RoleOption) -> set[str]:
    return {
        normalize_role_name(option.key),
        normalize_role_name(option.label),
        *(normalize_role_name(alias) for alias in option.aliases),
    }


def _expected_base_keys() -> set[str]:
    return {option.key for options in ROLE_GROUPS.values() for option in options}


def _safe_role(role: discord.Role, guild: discord.Guild) -> bool:
    if role.is_default() or role.managed or role.permissions.administrator:
        return False
    me = guild.me
    if me is not None and role >= me.top_role:
        return False
    return True


def _registered_role_for_key(guild: discord.Guild, key: str) -> discord.Role | None:
    row = db.get_managed_role_by_key("base", key)
    if not row:
        return None
    role = guild.get_role(int(row["role_id"]))
    return role


def find_discord_role(guild: discord.Guild, option: RoleOption) -> discord.Role | None:
    # Prefer the role already adopted by GamerHQ so aliases/duplicates never make
    # the bot create a second replacement role.
    registered = _registered_role_for_key(guild, option.key)
    if registered is not None:
        return registered

    terms = _role_terms(option)
    exact = [role for role in guild.roles if normalize_role_name(role.name) in terms]
    if not exact:
        return None

    if len(exact) == 1:
        return exact[0]
    raise ValueError(f"Ambiguous role aliases for {option.label}; owner review required.")


def configured_group(guild: discord.Guild, group: str):
    configured = []
    missing = []
    for option in ROLE_GROUPS.get(group, ()):
        role = find_discord_role(guild, option)
        if role is None:
            missing.append(option)
        else:
            configured.append((option, role))
    return configured, missing


def all_configured_roles(guild: discord.Guild):
    result = {}
    for group in ROLE_GROUPS:
        configured, _ = configured_group(guild, group)
        result[group] = configured
    return result


async def ensure_base_roles(guild: discord.Guild) -> tuple[list[discord.Role], list[discord.Role]]:
    async with _role_sync_locks.setdefault(guild.id, asyncio.Lock()):
        return await _ensure_base_roles(guild)


async def _ensure_base_roles(guild: discord.Guild) -> tuple[list[discord.Role], list[discord.Role]]:
    """Ensure every fixed GamerHQ profile/notification role exists and is adopted.

    Existing canonical roles are reused and registered as bot-managed. Missing
    roles are created. Suggestions never create roles automatically.
    """
    resolved: list[discord.Role] = []
    created: list[discord.Role] = []
    for group, options in ROLE_GROUPS.items():
        for option in options:
            role = find_discord_role(guild, option)
            if role is None:
                role = await guild.create_role(
                    name=f"{option.emoji} {option.label}",
                    reason="GamerHQ managed base role sync",
                )
                created.append(role)
            if not assignable(role, guild):
                raise ValueError(f"Unsafe managed role: {option.key}; review permissions/hierarchy.")
            if any(g.get('role_id') == role.id for g in db.get_all_games(active_only=False)) or any(
                    int(r['role_id']) == role.id and (r['role_kind'], r['role_key']) != ('base', option.key)
                    for r in db.get_managed_roles()):
                raise ValueError('MANUAL_REVIEW: profile role already belongs to another managed resource.')
            db.upsert_managed_role(
                role_id=role.id,
                role_kind="base",
                role_key=option.key,
                role_group=group,
            )
            resolved.append(role)
    # Retain old Discord roles/memberships; remove only obsolete active registry entries.
    for row in db.get_managed_roles("base"):
        if row["role_key"] in {"competitive", "casual", "lfg-pings"}:
            db.delete_managed_role(row["role_id"])
    return resolved, created


def base_role_status(guild: discord.Guild) -> tuple[list[tuple[str, RoleOption, discord.Role]], list[tuple[str, RoleOption]]]:
    present = []
    missing = []
    for group, options in ROLE_GROUPS.items():
        for option in options:
            role = find_discord_role(guild, option)
            if role is None:
                missing.append((group, option))
            else:
                present.append((group, option, role))
    return present, missing


def _game_alias_terms(game: dict) -> set[str]:
    values = [game.get("name", "")]
    try:
        values.extend(json.loads(game.get("aliases_json") or "[]"))
    except (TypeError, json.JSONDecodeError):
        pass
    return {normalize_role_name(value) for value in values if value}


def cleanup_candidates(guild: discord.Guild) -> list[tuple[discord.Role, str]]:
    """Return safe cleanup candidates, never deleting anything automatically.

    Candidates are limited to GamerHQ-owned base-role leftovers and legacy game
    alias duplicates where the active game already has a different role_id.
    """
    candidates: dict[int, tuple[discord.Role, str]] = {}

    # Base-role leftovers / duplicates.
    expected = _expected_base_keys()
    registered = db.get_managed_roles("base")
    for row in registered:
        role = guild.get_role(int(row["role_id"]))
        if role is None:
            db.delete_managed_role(int(row["role_id"]))
            continue
        if row["role_key"] not in expected and _safe_role(role, guild):
            candidates[role.id] = (role, "obsolete GamerHQ base role")

    for group, options in ROLE_GROUPS.items():
        for option in options:
            primary = find_discord_role(guild, option)
            if primary is None:
                continue
            terms = _role_terms(option)
            for role in guild.roles:
                if role.id == primary.id or not _safe_role(role, guild):
                    continue
                if normalize_role_name(role.name) in terms:
                    candidates[role.id] = (role, f"duplicate/legacy alias of {option.label}")

    # Game role alias leftovers such as "Overwatch" when the managed game is
    # "Overwatch 2" and its actual role_id points at another role.
    for game in db.get_all_games(active_only=False):
        role_id = game.get("role_id")
        if not role_id:
            continue
        terms = _game_alias_terms(game)
        for role in guild.roles:
            if role.id == int(role_id) or not _safe_role(role, guild):
                continue
            if normalize_role_name(role.name) in terms:
                candidates[role.id] = (role, f"legacy alias/duplicate of game {game['name']}")

    # Roles of hidden games (owner wish 2026-12-20): the chat stays hidden with
    # its history; only the member role goes and the game forgets its role_id.
    for game, role in hidden_game_roles(guild):
        candidates.setdefault(role.id, (role, f"role of hidden game {game['name']} (chat and history stay)"))

    # Owner 2026-12-21 (RC46, server at 249/250 roles): leftovers the bot no
    # longer knows. Archived games keep no role_id, so their old roles stayed.
    for game, role in orphan_game_roles(guild):
        candidates.setdefault(role.id, (role, f"leftover role of archived game {game['name']}"))
    # The LFG system is gone (RC41); its per-game ping roles are no longer created.
    for role in retired_lfg_roles(guild):
        candidates.setdefault(role.id, (role, "retired LFG ping role (the LFG system was removed)"))

    # A second moderator role is merged, not just deleted: members and channel
    # access move to the mapped Moderator role first.
    for role in _moderator_duplicates(guild)[1]:
        if _safe_role(role, guild):
            candidates[role.id] = (role, f"duplicate of {_moderator_duplicates(guild)[0].name}: "
                                         "members and channel access move over first")

    return sorted(candidates.values(), key=lambda item: item[0].position, reverse=True)


def _moderator_duplicates(guild):
    from services import bot_group_service
    try:
        mapped, duplicates = bot_group_service.moderator_duplicates(guild)
    except Exception:
        return None, []
    return mapped, duplicates


def hidden_game_roles(guild: discord.Guild) -> list[tuple[dict, discord.Role]]:
    """Mapped roles of games that are no longer selectable and whose chat is hidden or gone.

    Only the stored role_id counts (names are no proof of ownership). Legacy game
    areas, roles shared with another game or another managed feature are skipped.
    """
    from services.game_channel_service import hidden_key
    games = db.get_all_games()
    managed = {int(r['role_id']) for r in db.get_managed_roles()}
    found = []
    for game in games:
        role_id = str(game.get('role_id') or '')
        if not role_id.isdigit() or game.get('selectable') or game.get('area_enabled'):
            continue
        role = guild.get_role(int(role_id))
        if role is None or not _safe_role(role, guild) or role.id in managed:
            continue
        if any(g['id'] != game['id'] and str(g.get('role_id') or '') == role_id for g in games):
            continue
        channel = guild.get_channel(int(game['channel_id'])) if game.get('channel_id') else None
        if channel is not None and db.get_setting(hidden_key(guild, game['id'])) != '1':
            continue
        found.append((game, role))
    return found


def orphan_game_roles(guild: discord.Guild) -> list[tuple[dict, discord.Role]]:
    """Unlinked roles named like an archived game (not selectable, no role_id, no legacy area).

    A name that also matches a selectable game, or a role any game or managed
    feature still uses, is never offered.
    """
    games = db.get_all_games()
    linked = {int(g['role_id']) for g in games if str(g.get('role_id') or '').isdigit()}
    linked |= {int(r['role_id']) for r in db.get_managed_roles()}
    live_terms = set().union(*(_game_alias_terms(g) for g in games if g.get('selectable'))) if games else set()
    archived = {}
    for game in games:
        if game.get('selectable') or game.get('area_enabled') or game.get('role_id'):
            continue
        for term in _game_alias_terms(game) - live_terms:
            archived.setdefault(term, game)
    found = []
    for role in guild.roles:
        game = archived.get(normalize_role_name(role.name))
        if game and role.id not in linked and _safe_role(role, guild):
            found.append((game, role))
    return found


def retired_lfg_roles(guild: discord.Guild) -> list[discord.Role]:
    """Per-game LFG ping roles; the LFG system was removed in RC41.

    Production kept 48 of them without a registration (owner 2026-12-24). An
    unregistered role counts only with the bot's exact name pattern, no
    permissions, no members and no other use by GamerHQ.
    """
    found = []
    games = {int(g['role_id']) for g in db.get_all_games() if str(g.get('role_id') or '').isdigit()}
    for row in db.get_managed_roles('lfg'):
        role = guild.get_role(int(row['role_id']))
        if role is not None and role.id not in games and _safe_role(role, guild):
            found.append(role)
    used = games | {int(row['role_id']) for row in db.get_managed_roles()}
    found += [role for role in guild.roles
              if role.id not in used and RETIRED_LFG_NAME.fullmatch(role.name) and _safe_role(role, guild)
              and role.permissions.value == 0 and not role.members]
    return found


async def delete_cleanup_candidates(guild: discord.Guild, role_ids: set[int]) -> tuple[list[str], list[str]]:
    deleted: list[str] = []
    failed: list[str] = []
    current = {role.id: (role, reason) for role, reason in cleanup_candidates(guild)}
    games = {role.id: game for game, role in hidden_game_roles(guild)}
    moderators = {role.id for role in _moderator_duplicates(guild)[1]}
    for role_id in role_ids:
        entry = current.get(role_id)
        if not entry:
            continue
        role, _ = entry
        name = role.name
        if role_id in moderators:
            from services import bot_group_service
            notes = await bot_group_service.merge_moderators(guild, only={role_id})
            (deleted if notes and all(n.startswith('✅') for n in notes) else failed).append(name)
            continue
        try:
            await role.delete(reason="GamerHQ confirmed managed role cleanup")
            db.delete_managed_role(role_id)
            if role_id in games:
                db.set_game_role(games[role_id]['id'], None)
            deleted.append(name)
        except (discord.Forbidden, discord.HTTPException):
            failed.append(role.name)
    return deleted, failed
