"""Main game: groups the Discord member list by what members play (owner 2026-12-23).

A member picks one game from the Game Library. Discord shows a member under
their highest separately displayed role, so the choice needs a role of its own:
members hold several game roles, and showing those separately would group them
under whichever happens to be highest. The ``🕹️ <game>`` group roles are

* created when the first member picks a game and deleted when nobody has it;
* limited to ``MAX_GROUPS``, because a Discord server holds at most 250 roles;
* permissionless, uncoloured (names keep their rank colour) and never pingable;
* placed below Staff/team roles and above the ranks. Members without a main
  game stay grouped by rank, Staff and Moderators stay on top.

The choice is stored per member (setting ``main_games:<guild>``), so it also
shows on the member card while a game waits for a free group. The roles are
registered in ``managed_roles`` with kind ``main-game`` and key ``<game id>``.
"""
import asyncio
import json
import logging

import discord

from database import db

log = logging.getLogger(__name__)

KIND = 'main-game'
GROUP = '🕹️ Main Game'
PREFIX = '🕹️'
REASON = 'GamerHQ member list by main game'
MAX_GROUPS = 25
ROLE_LIMIT = 250  # Discord's role limit per server
RESERVED_SLOTS = 5  # left free for new games and other features

_locks = {}


def _lock(guild):
    return _locks.setdefault(guild.id, asyncio.Lock())


# --------------------------------------------------------------------------- choices

def _key(guild):
    return f'main_games:{guild.id}'


def choices(guild):
    """{member id: game id}; every stored choice, also of games without a group."""
    try:
        data = json.loads(db.get_setting(_key(guild)) or '{}')
        return {int(member): int(game) for member, game in data.items()}
    except (AttributeError, TypeError, ValueError):
        # Never overwrite or act on something unreadable.
        raise ValueError('Stored main games could not be read; staff review required.') from None


def _store(guild, member_id, game_id):
    """Synchronous read-modify-write, so two members can never overwrite each other."""
    data = choices(guild)
    if data.get(member_id) == game_id:
        return False
    if game_id is None:
        data.pop(member_id, None)
    else:
        data[member_id] = game_id
    db.set_setting(_key(guild), json.dumps({str(m): g for m, g in sorted(data.items())}))
    return True


def _games():
    return {game['id']: game for game in db.get_selector_games()}


def main_game(member):
    """The member's current main game (library row) or None."""
    try:
        return _games().get(choices(member.guild).get(member.id))
    except ValueError:
        return None


# --------------------------------------------------------------------------- roles

def role_name(game):
    return f"{PREFIX} {game['name']}"[:100]


def _usable(role, guild):
    from services.role_service import assignable
    return assignable(role, guild) and not role.managed


def group_roles(guild, fresh=()):
    """{game id: role} for the registered group roles that exist in Discord."""
    known = {role.id: role for role in fresh}
    result = {}
    for row in db.get_managed_roles(KIND):
        role = guild.get_role(int(row['role_id'])) or known.get(int(row['role_id']))
        if role is not None and str(row['role_key']).isdigit():
            result[int(row['role_key'])] = role
    return result


async def _current_groups(guild):
    """The gateway cache can miss a role created a moment ago. Ask Discord before
    treating it as deleted, or the next choice would create it twice."""
    existing = group_roles(guild)
    if len(existing) < len(db.get_managed_roles(KIND)):
        existing = group_roles(guild, await guild.fetch_roles())
    return existing


def ordered_roles(guild, roles=None):
    """Group roles, lowest first (A on top), for the shared rank ordering."""
    roles = group_roles(guild).values() if roles is None else roles
    roles = [role for role in roles if _usable(role, guild)]
    return sorted(roles, key=lambda role: (role.name.casefold(), role.id), reverse=True)


def _wanted_games(stored, games, existing, *, replace):
    """Games that get a group: the most picked ones (owner 2026-12-23).

    A member's click never takes a group away from others (``replace=False``);
    the regular pass does. A waiting game needs more members than an existing
    group, so two equal games do not swap places back and forth.
    """
    counts = {}
    for game_id in stored.values():
        if game_id in games:
            counts[game_id] = counts.get(game_id, 0) + 1
    ranked = sorted(counts, key=lambda g: (
        not replace and g not in existing, -counts[g], g not in existing, games[g]['name'].casefold()))
    return ranked[:MAX_GROUPS]


async def _free_slots(guild):
    try:
        total = len(await guild.fetch_roles())
    except discord.HTTPException:
        total = len(guild.roles)
    return ROLE_LIMIT - RESERVED_SLOTS - total


async def _order(guild, roles, changed, failed):
    """One ordering for ranks, their divider and the groups; see progression_structure."""
    from services import progression_structure as ranks
    await ranks.order_roles(guild, ranks.member_list_roles(guild, roles), changed, failed)


async def _sync_members(guild, stored, roles, failed):
    group_ids = {role.id for role in roles.values()}
    for member in list(getattr(guild, 'members', ())):
        if getattr(member, 'bot', False):
            continue
        want = roles.get(stored.get(member.id))
        remove = [r for r in member.roles if r.id in group_ids and (want is None or r.id != want.id)]
        add = want is not None and all(r.id != want.id for r in member.roles)
        try:
            # Add first: the member never drops back to the rank group in between.
            if add:
                await member.add_roles(want, reason=REASON)
            if remove:
                await member.remove_roles(*remove, reason=REASON)
        except discord.HTTPException as exc:
            log.warning('Main game role not updated guild=%s member=%s code=%s',
                        guild.id, member.id, getattr(exc, 'code', None))
            failed.append(f'[MAIN GAME] The group of member {member.id} could not be updated.')


async def sync(guild, changed=None, failed=None, *, prune=True):
    """Make roles and memberships match the stored choices. Idempotent.

    A member's click passes ``prune=False``: empty groups are invisible in the
    member list, so they are deleted later (or when their place is needed).
    Switching back and forth then never uses up Discord's role-creation limit.
    """
    changed = [] if changed is None else changed
    failed = [] if failed is None else failed
    async with _lock(guild):
        stored, games = choices(guild), _games()
        existing = await _current_groups(guild)
        wanted = _wanted_games(stored, games, existing, replace=prune)
        roles = {}
        for game_id, role in existing.items():
            if not _usable(role, guild):
                failed.append(f'[MAIN GAME] {role.name} has permissions or is above GamerHQ; not used.')
            else:
                roles[game_id] = role
        unused = [g for g in roles if g not in wanted]
        if not prune:
            total = len(existing) + sum(g not in existing for g in wanted)
            unused = unused[:max(0, total - MAX_GROUPS)]
        for game_id in unused:
            role = roles[game_id]
            try:
                await role.delete(reason=REASON)
            except discord.NotFound:
                pass
            except discord.HTTPException:
                failed.append(f'[MAIN GAME] {role.name} is no longer needed but could not be deleted.')
                continue
            db.delete_managed_role(role.id)
            del roles[game_id]
            changed.append(f'[MAIN GAME] Removed the group {role.name}')
        missing = [g for g in wanted if g not in existing]
        free = await _free_slots(guild) if missing else 0
        if len(missing) > max(0, free):
            failed.append(f'[MAIN GAME] {len(missing) - max(0, free)} game(s) wait for a free role slot '
                          f'(Discord allows {ROLE_LIMIT}). Free some with Server & Structure → '
                          'Roles & Permissions → Cleanup Roles.')
            missing = missing[:max(0, free)]
        for game_id in missing:
            name = role_name(games[game_id])
            try:
                role = await guild.create_role(name=name, permissions=discord.Permissions.none(),
                                               hoist=True, mentionable=False, reason=REASON)
            except discord.HTTPException as exc:
                failed.append(f'[MAIN GAME] {name} could not be created (Discord error '
                              f'{getattr(exc, "code", None) or getattr(exc, "status", "?")}).')
                break
            db.upsert_managed_role(role_id=role.id, role_kind=KIND, role_key=str(game_id), role_group=GROUP)
            roles[game_id] = role
            changed.append(f'[MAIN GAME] Created the member-list group {name}')
        for game_id, role in roles.items():
            name = role_name(games[game_id]) if game_id in games else role.name
            if role.name != name or not role.hoist or role.mentionable:
                try:
                    await role.edit(name=name, hoist=True, mentionable=False, reason=REASON)
                except discord.HTTPException:
                    failed.append(f'[MAIN GAME] {role.name} could not be updated.')
        if roles:
            await _order(guild, list(roles.values()), changed, failed)
        await _sync_members(guild, stored, roles, failed)
    return roles


# --------------------------------------------------------------------------- member actions

async def choose(member, game_id):
    """Set (or with None clear) the main game. Returns True if its group exists now.

    A new main game also joins the member's selected games, so its channel is
    visible to them.
    """
    guild = member.guild
    if game_id is not None:
        game = _games().get(game_id)
        if game is None:
            raise ValueError('This game is no longer available.')
        from services.role_service import set_game_selection
        await set_game_selection(member, [(game_id, int(game['role_id']), True, False)])
    _store(guild, member.id, game_id)
    failed = []
    roles = await sync(guild, failed=failed, prune=False)
    for note in failed:
        log.warning('%s guild=%s', note, guild.id)
    return game_id in roles


async def game_roles_changed(before, after):
    """Removing the main game from the own games also clears it as main game."""
    lost = {r.id for r in before.roles} - {r.id for r in after.roles}
    if not lost:
        return False
    game = main_game(after)
    # A deleted game role is not a member's decision; the choice stays.
    if game is None or int(game['role_id']) not in lost or after.guild.get_role(int(game['role_id'])) is None:
        return False
    _store(after.guild, after.id, None)
    await sync(after.guild, prune=False)
    return True


async def departed(guild, member_id):
    if _store(guild, member_id, None):
        await sync(guild, prune=False)


# --------------------------------------------------------------------------- Apply Template

def _board_outdated(guild):
    """True while the untouched Profile Settings post still lacks the button."""
    from services import managed_message_service as managed, role_panel_service as panels
    board = panels.channel(guild)
    if board is None:
        return False
    state = managed.load(panels.message_keys(guild, board)['intro'])
    return bool(state and not state.get('customized') and state.get('content') != panels.INTRO)


def pending(guild):
    """Read-only preview note for Apply Template."""
    return ['Main game: add **Pick Main Game** to #choose-your-roles'] if _board_outdated(guild) else []


async def ensure(guild, changed, failed):
    """Apply Template step: the button in #choose-your-roles, then groups and order."""
    try:
        if _board_outdated(guild):
            from services.role_panel_service import refresh
            await refresh(guild, section='intro')
            changed.append('[MAIN GAME] Added Pick Main Game to #choose-your-roles')
        await sync(guild, changed, failed)
    except Exception:
        log.exception('Main game setup failed guild=%s', getattr(guild, 'id', None))
        failed.append('[MAIN GAME] Main game groups could not be checked; run Apply Template again.')
