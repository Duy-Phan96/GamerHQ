"""Grouped roles in the Discord profile (owner wish 2026-12-21).

Discord lists a member's roles by hierarchy position. Without help the
profile mixes games, platforms, pings and age. Other communities fix that with
permissionless "divider" roles such as ``━━ 👤 Profile ━━``. A divider only
shows in a profile when the member holds it, so GamerHQ gives each member
exactly the dividers of the groups they have roles in, and takes a divider
away again once its group is empty.

Apply Template (``ensure``) creates/adopts the dividers, removes the group
colours the first version set (they recoloured member names) and moves
the grouped block to the bottom of the hierarchy in a fixed order. Everything
else (Staff, ranks, VIP, other bots' roles) keeps its relative order above.
Member sync runs in the background; ``on_member_update`` keeps it current.

Membercards read an allowlist, so dividers never show there.
"""
import asyncio
import logging
from dataclasses import dataclass

import discord

from database import db

log = logging.getLogger(__name__)

REASON = 'GamerHQ grouped roles in member profiles'


@dataclass(frozen=True)
class Divider:
    key: str
    name: str
    colour: int  # group colour from the first RC46 run; only used to remove it again


# Owner 2026-12-21 (RC48): "━━ 🎮 Games ━━" was too short and flowed inline
# between the role pills. Longer lines on both sides make each divider fill a
# profile row, so it starts its own line and reads like a heading. Staging
# check first (owner); the old names are adopted and renamed.
LINE = '━'
RANK = 'rank'
TEAM = 'team'
# Heading dividers: their roles stay where they are (team roles carry
# permissions, ranks are hoisted under Staff); only the divider moves, directly
# above the highest role of its group.
HEADINGS = (TEAM, RANK)


def _label(text):
    return f'{LINE * 6} {text} {LINE * 24}'


# Top to bottom, as shown in the profile. "team" and "rank" head the team roles
# and the XP ranks (owner 2026-12-21 after RC49); colour 0 = never had a group colour.
DIVIDERS = (
    Divider('team', _label('🛡️ Team'), 0),
    Divider('rank', _label('🏅 Rank'), 0),
    Divider('profile', _label('👤 Profile'), 0x9B59B6),
    Divider('platform', _label('🖥️ Platform'), 0x3498DB),
    Divider('games', _label('🎮 Games'), 0x2ECC71),
    Divider('hobbies', _label('🎨 Hobbies'), 0xE91E8C),
    Divider('notifications', _label('🔔 Notifications'), 0xE67E22),
)
LEGACY_NAMES = {
    'profile': '━━ 👤 Profile ━━',
    'platform': '━━ 🖥️ Platform ━━',
    'games': '━━ 🎮 Games ━━',
    'hobbies': '━━ 🎨 Hobbies ━━',
    'notifications': '━━ 🔔 Notifications ━━',
}

# ROLE_GROUPS group -> divider key
BASE_GROUPS = {
    'Gender': 'profile',
    'Age group': 'profile',
    '🖥️ Platform': 'platform',
    '🎨 Hobbies': 'hobbies',
    '🔔 Notifications': 'notifications',
    '📰 Gaming Content': 'notifications',
}

_locks: dict = {}
_backfills: dict = {}


def setting_key(guild, divider):
    return f'role_divider:{guild.id}:{divider.key}'


def _role(guild, raw):
    try:
        return guild.get_role(int(raw)) if raw else None
    except (TypeError, ValueError):
        return None


def divider_role(guild, divider):
    role = _role(guild, db.get_setting(setting_key(guild, divider)))
    if role is not None:
        return role
    names = {divider.name, LEGACY_NAMES.get(divider.key)}
    matches = [r for r in guild.roles if r.name in names]
    return matches[0] if len(matches) == 1 else None


def divider_roles(guild):
    """{key: role} for dividers that exist; empty until Apply Template ran."""
    if not any(db.get_setting(setting_key(guild, d)) for d in DIVIDERS):
        return {}
    return {d.key: role for d in DIVIDERS if (role := divider_role(guild, d)) is not None}


def _movable(role, guild):
    me = getattr(guild, 'me', None)
    top = getattr(me, 'top_role', None)
    return (not role.is_default() and not role.managed and role.permissions.value == 0
            and (top is None or role < top))


def _plain(name):
    """Name without leading emoji/symbols, casefolded."""
    text = str(name or '')
    while text and not text[0].isalnum():
        text = text[1:]
    return text.strip().casefold()


def _rank_roles(guild):
    """XP rank roles, highest (Legend) first; only the ones Apply Template stored."""
    from services import progression_structure as ranks
    found = [_role(guild, db.get_setting(ranks.role_key(guild, rank))) for rank in reversed(ranks.RANKS)]
    return [role for role in found if role is not None]


def _team_roles(guild):
    """Staff plus the reviewed team roles (Moderator, Event Manager, Commentator,
    Streamer), by stored mapping only; never guessed by name."""
    found = []
    try:
        from services import staff_access
        found.append(staff_access.mapped_role(guild))
    except Exception:
        log.debug('Staff role unavailable guild=%s', guild.id, exc_info=True)
    try:
        from services import team_recruitment_roles as team
        for kind in team.tickets.TEAM_APPLICATIONS:
            mapping = team.mapping(guild, kind)
            if isinstance(mapping, dict):
                found.append(_role(guild, mapping.get('role_id')))
    except Exception:
        log.debug('Team roles unavailable guild=%s', guild.id, exc_info=True)
    try:
        from services import streamer_area
        found.append(streamer_area.role(guild))
    except Exception:
        log.debug('Streamer role unavailable guild=%s', guild.id, exc_info=True)
    result, seen = [], set()
    for role in found:
        if role is not None and role.id not in seen and not role.is_default():
            seen.add(role.id)
            result.append(role)
    return result


def rank_divider(guild):
    """The rank divider role, if Apply Template created it (used by rank ordering)."""
    return divider_roles(guild).get('rank')


def grouped_roles(guild):
    """{divider key: [roles top to bottom]}; only permissionless roles below GamerHQ."""
    from services.role_service import ROLE_GROUPS
    groups = {d.key: [] for d in DIVIDERS}
    seen = set()

    def add(key, role):
        if role is not None and role.id not in seen and _movable(role, guild):
            seen.add(role.id)
            groups[key].append(role)

    base = {row['role_key']: row for row in db.get_managed_roles('base')}
    for group, options in ROLE_GROUPS.items():
        key = BASE_GROUPS.get(group)
        if key is None:
            continue
        for option in options:
            row = base.get(option.key)
            if row:
                add(key, _role(guild, row['role_id']))
    games = sorted((g for g in db.get_all_games() if g.get('role_id')),
                   key=lambda g: str(g.get('name') or '').casefold())
    for game in games:
        add('games', _role(guild, game['role_id']))
    # Owner 2026-12-21: the hand-made "🎮 Other Games" role belongs to Games (last).
    for role in guild.roles:
        if _plain(role.name) == 'other games':
            add('games', role)
    for role in _rank_roles(guild):
        add('rank', role)
    for role in _team_roles(guild):
        # Team roles may carry permissions: they are never moved, only headed.
        if role.id not in seen and not getattr(role, 'managed', False):
            seen.add(role.id)
            groups[TEAM].append(role)
    return groups


def wanted_dividers(member, groups, dividers):
    held = {r.id for r in getattr(member, 'roles', ())}
    return {dividers[key] for key, roles in groups.items()
            if key in dividers and any(r.id in held for r in roles)}


def desired_positions(guild, groups, dividers, roles=None):
    """Grouped block at the bottom, in DIVIDERS order; None when already in place.

    ``roles`` is a fresh list from Discord (``fetch_roles``). The gateway cache
    misses just-created dividers and the shifted positions, so the first Apply
    Template after creating dividers sorted without them (owner 2026-12-21:
    "works only on the second Apply")."""
    me = getattr(guild, 'me', None)
    top = getattr(me, 'top_role', None)
    if top is None:
        return None
    roles = list(guild.roles) if roles is None else list(roles)
    by_id = {r.id: r for r in roles}
    top = by_id.get(top.id, top)
    dividers = {k: by_id.get(r.id, r) for k, r in dividers.items()}
    block = []
    for d in DIVIDERS:
        if d.key in HEADINGS:
            continue  # these roles stay in place; their divider is placed below
        if d.key in dividers:  # empty groups too, so no divider floats elsewhere
            block.append(dividers[d.key])
            block.extend(groups.get(d.key, ()))
    if not block:
        return None
    # Roles Discord no longer lists (e.g. just deleted) are left out.
    block = [by_id[r.id] for r in block if r.id in by_id]
    headings = [(dividers[k], {r.id for r in groups.get(k, ())}) for k in HEADINGS if k in dividers]
    ids = {r.id for r in block} | {div.id for div, _ in headings}
    below = [r for r in roles if not r.is_default() and r < top]
    if not all(isinstance(getattr(r, 'position', None), int) for r in below):
        return None  # Unverifiable hierarchy: never guess positions.
    # Discord breaks equal positions by ID (lower ID higher).
    current = sorted(below, key=lambda r: (-r.position, r.id))
    # Roles of other bots/integrations and the Booster role are never sent
    # (RC46 Production: Discord refused the full reorder). They keep their slot;
    # every other role fills the remaining slots in the wanted order.
    fixed = {r.id for r in below if getattr(r, 'managed', False) and r.id not in ids}
    others = [r for r in current if r.id not in ids and r.id not in fixed]
    placed = set()
    from services import main_game
    main_games = {r.id for r in main_game.ordered_roles(guild)}
    # Rank first, then Team; each directly above the highest role of its group
    # below GamerHQ. A Team divider without such roles sits right above Rank.
    for div, members in reversed(headings):
        first = next((r for r in others if r.id in members or r.id in placed), None)
        others.insert(others.index(first) if first is not None else len(others), div)
        placed.add(div.id)
        # Main-game groups sit above the ranks; a Team divider without team roles
        # goes above them, never in between.
        placed |= main_games
    wanted = iter(others + block)
    top_to_bottom = [r if r.id in fixed else next(wanted) for r in current]
    if [r.id for r in current] == [r.id for r in top_to_bottom]:
        return None  # already in this order; never rewrite equal hierarchies
    # Right after roles were created Discord can report equal positions, so
    # there are more roles than free slots below GamerHQ. Positions at or above
    # the bot role are refused as 50013 Missing Permissions (Staging
    # 2026-12-22), so the highest position sent is always below GamerHQ.
    highest = len(top_to_bottom)
    if isinstance(getattr(top, 'position', None), int):
        highest = min(highest, top.position - 1)
    if highest < 1:
        return None
    return {role: max(1, highest - index) for index, role in enumerate(top_to_bottom)
            if role.id not in fixed}


ROLE_LIMIT = 250  # Discord's role limit per server
ROLE_LIMIT_CODE = 30005  # "Maximum number of guild roles reached"


def _limit_note(missing):
    return (f'[ROLES] Discord role limit ({ROLE_LIMIT}) reached: {missing} profile divider role(s) need free '
            'slots. Free them with Server & Structure → Roles & Permissions → Cleanup Roles, '
            'then run Apply Template again.')


async def _ensure_dividers(guild, changed, failed):
    result = {}
    missing = [d for d in DIVIDERS if divider_role(guild, d) is None]
    roles = getattr(guild, 'roles', None)
    if missing and isinstance(roles, list) and len(roles) + len(missing) > ROLE_LIMIT:
        # Owner 2026-12-21 (RC46): every create failed as "check Manage Roles" because
        # the server was full. Say the real cause and create nothing half-way.
        failed.append(_limit_note(len(missing)))
        missing = set(d.key for d in missing)
    else:
        missing = set()
    for d in DIVIDERS:
        if d.key in missing:
            continue
        role = divider_role(guild, d)
        try:
            if role is None:
                role = await guild.create_role(name=d.name, permissions=discord.Permissions.none(),
                                               hoist=False, mentionable=False, reason=REASON)
                changed.append(f'[ROLES] Created profile divider {d.name}')
            if not _movable(role, guild):
                failed.append(f'[ROLES] {d.name} has permissions or is above GamerHQ; not used.')
                continue
            if role.hoist or role.mentionable or role.name != d.name:
                await role.edit(name=d.name, hoist=False, mentionable=False, reason=REASON)
        except discord.HTTPException as exc:
            log.warning('Profile divider %s failed guild=%s code=%s status=%s', d.key, guild.id,
                        getattr(exc, 'code', None), getattr(exc, 'status', None))
            if getattr(exc, 'code', None) == ROLE_LIMIT_CODE:
                failed.append(_limit_note(sum(1 for x in DIVIDERS[DIVIDERS.index(d):]
                                                if divider_role(guild, x) is None)))
                break
            failed.append(f'[ROLES] {d.name} could not be created (Discord error '
                          f'{getattr(exc, "code", None) or getattr(exc, "status", "?")}); check Manage Roles.')
            continue
        db.set_setting(setting_key(guild, d), str(role.id))
        result[d.key] = role
    return result


async def _uncolour_groups(guild, groups, changed, failed):
    """Owner 2026-12-21 (RC46): group colours turned member names green/purple,
    because Discord colours a name by its highest coloured role. Remove exactly
    the group colours GamerHQ set; owner-chosen colours stay."""
    count = 0
    for d in DIVIDERS:
        if not d.colour:
            continue
        for role in groups.get(d.key, ()):
            colour = getattr(role, 'colour', None)
            if colour is None or getattr(colour, 'value', 0) != d.colour:
                continue
            try:
                await role.edit(colour=discord.Colour.default(), reason=REASON)
                count += 1
            except discord.HTTPException:
                failed.append(f'[ROLES] Colour of {role.name} could not be removed.')
    if count:
        changed.append(f'[ROLES] Removed the group colour from {count} role(s); member names keep their rank colour')


async def sync_member(member, groups=None, dividers=None):
    """Add/remove dividers so they match the member's grouped roles. Returns True if changed."""
    if getattr(member, 'bot', False):
        return False
    guild = member.guild
    dividers = divider_roles(guild) if dividers is None else dividers
    if not dividers:
        return False
    groups = grouped_roles(guild) if groups is None else groups
    async with _locks.setdefault((guild.id, member.id), asyncio.Lock()):
        wanted = wanted_dividers(member, groups, dividers)
        held = {r for r in member.roles if r in set(dividers.values())}
        add = [r for r in wanted if r not in held]
        remove = [r for r in held if r not in wanted]
        if add:
            await member.add_roles(*add, reason=REASON)
        if remove:
            await member.remove_roles(*remove, reason=REASON)
        return bool(add or remove)


async def sync_all(guild, groups=None, dividers=None):
    dividers = divider_roles(guild) if dividers is None else dividers
    groups = grouped_roles(guild) if groups is None else groups
    done = 0
    for member in list(getattr(guild, 'members', ())):
        try:
            if await sync_member(member, groups, dividers):
                done += 1
        except Exception:  # background task: one member never stops the rest
            log.warning('Profile divider sync failed guild=%s member=%s', guild.id, getattr(member, 'id', None))
    return done


def start_backfill(guild, groups=None, dividers=None):
    task = _backfills.get(guild.id)
    if task is not None and not task.done():
        return False
    # Resolve now, inside the caller's tenant scope.
    dividers = divider_roles(guild) if dividers is None else dividers
    groups = grouped_roles(guild) if groups is None else groups
    _backfills[guild.id] = asyncio.create_task(sync_all(guild, groups, dividers))
    return True


def _retired_lfg(guild):
    """Old per-game 🔔 LFG ping roles (LFG removed in RC41), permissionless only."""
    from services.role_service import retired_lfg_roles
    return [r for r in retired_lfg_roles(guild) if r.permissions.value == 0]


async def remove_retired_lfg(guild, changed, failed):
    """Owner 2026-12-21: delete the old LFG ping roles without manual Cleanup Roles
    passes (frees role slots before dividers are created)."""
    roles = _retired_lfg(guild)
    count = 0
    for role in roles:
        try:
            await role.delete(reason='GamerHQ removed retired LFG ping role')
            db.delete_managed_role(role.id)
            count += 1
        except discord.HTTPException:
            failed.append(f'[ROLES] Retired LFG role {role.name} could not be deleted.')
    if count:
        changed.append(f'[ROLES] Deleted {count} retired LFG ping role(s)')


async def _fresh_roles(guild):
    """Current roles and positions straight from Discord; None falls back to the cache."""
    fetch = getattr(guild, 'fetch_roles', None)
    if fetch is None:
        return None
    try:
        return await fetch()
    except discord.HTTPException:
        log.warning('Profile dividers: fetch_roles failed guild=%s', guild.id)
        return None


async def ensure(guild, changed, failed):
    """Apply Template step: dividers, remove old group colours, order, then member backfill."""
    try:
        await remove_retired_lfg(guild, changed, failed)
        dividers = await _ensure_dividers(guild, changed, failed)
        if not dividers:
            return
        groups = grouped_roles(guild)
        await _uncolour_groups(guild, groups, changed, failed)
        fresh = await _fresh_roles(guild)
        wanted = desired_positions(guild, groups, dividers, fresh)
        if wanted:
            try:
                await guild.edit_role_positions(positions=wanted, reason=REASON)
                changed.append('[ROLES] Sorted roles into profile groups')
            except discord.HTTPException as exc:
                log.warning('Profile divider sort failed guild=%s status=%s code=%s text=%s', guild.id,
                            getattr(exc, 'status', None), getattr(exc, 'code', None), getattr(exc, 'text', None))
                failed.append('[ROLES] Roles could not be sorted (Discord: '
                              f'{getattr(exc, "status", "?")}/{getattr(exc, "code", "?")} '
                              f'{str(getattr(exc, "text", "") or "")[:120]}). '
                              'Check that GamerHQ is above all member roles and run Apply Template again.')
        start_backfill(guild, groups, dividers)  # quiet: runs on every apply
    except Exception:
        log.exception('Profile dividers failed guild=%s', getattr(guild, 'id', None))
        failed.append('[ROLES] Profile role groups could not be checked; run Apply Template again.')


def pending(guild):
    """Read-only preview note for Apply Template."""
    lfg = len(_retired_lfg(guild))
    lfg_note = [f'Roles: delete {lfg} retired LFG ping role(s)'] if lfg else []
    return lfg_note + _divider_notes(guild)


def _divider_notes(guild):
    missing = [d.name for d in DIVIDERS if divider_role(guild, d) is None]
    if missing:
        return [f'Profile: group roles under {len(missing)} divider role(s) ({", ".join(missing)})']
    # Owner 2026-12-21 (RC47): with all dividers present the preview found nothing
    # to do, so Apply Template stayed grey although colours and order were wrong.
    notes = []
    dividers = divider_roles(guild)
    renamed = sum(1 for d in DIVIDERS if d.key in dividers and dividers[d.key].name != d.name)
    if renamed:
        notes.append(f'Profile: give {renamed} divider role(s) the longer heading style')
    groups = grouped_roles(guild)
    coloured = sum(1 for d in DIVIDERS if d.colour for role in groups.get(d.key, ())
                   if getattr(getattr(role, 'colour', None), 'value', 0) == d.colour)
    if coloured:
        notes.append(f'Profile: remove the group colour from {coloured} role(s) (member names keep their rank colour)')
    if dividers and desired_positions(guild, groups, dividers):
        notes.append('Profile: sort grouped roles under their divider roles')
    return notes
