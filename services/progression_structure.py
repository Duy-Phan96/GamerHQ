"""XP & Progression server structure, created and kept by owner setup/repair.

The bot owns three things here, all idempotent:

* ``#xp-progression`` in SET UP YOUR PROFILE: read-only for members, the bot posts. One
  pinned explainer (how XP works, Say Thanks, ranks, achievements) rendered
  from the live Progression configuration, plus the existing public board.
* The rank roles Bronze … Legend: permissionless cosmetic roles, stored by ID,
  ordered below Staff/team roles and above ordinary member roles.
* The rank rewards in the Progression configuration (``rank-<key>``), written
  through the public ``progression.update-config.v1`` contract.

Nothing here changes XP or member roles. Unrelated rewards, roles, channels and
messages stay untouched; an ambiguous state is reported, never guessed.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from types import SimpleNamespace

import discord

from database import db
from services import progression_board, progression_legends, progression_ranks

log = logging.getLogger(__name__)

CHANNEL = 'xp-progression'
LABEL = '🏆・xp-progression'
INFO_KEY = 'xp_progression_info:{guild_id}'
INFO_HEADER = '# 🏆 XP & Progression'
UPDATE_CONFIG_API = 'progression.update-config.v1'
REASON = 'GamerHQ XP & Progression setup'
LIMIT = 2000


@dataclass(frozen=True)
class RankSpec:
    key: str
    name: str
    emoji: str
    level: int
    colour: int
    step: bool = False  # Bronze IV … Diamond I: profile only, no member-list group

    @property
    def label(self):
        return f'{self.emoji} {self.name}'

    @property
    def reward_id(self):
        return f'rank-{self.key}'

    def interim_label(self):
        """Staging 2026-12-22: for one night the rank role itself was called step IV."""
        return f'{self.label} IV'


STEPS = ('IV', 'III', 'II', 'I')


def _stepped(key, name, emoji, colour, levels):
    """The four steps (lowest first), then the rank role that heads them."""
    return (*(RankSpec(f'{key}-{step.lower()}', f'{name} {step}', emoji, level, colour, True)
              for step, level in zip(STEPS, levels)),
            RankSpec(key, name, emoji, levels[0], colour))


# Owner decision 2026-12-16 (#511): Bronze 1 … Legend 100. Owner 2026-12-22:
# Bronze to Diamond also have steps IV–I as real roles. The member list keeps
# showing only the rank (hoisted); the step appears in the profile.
# Lowest role first, as sorted in Discord.
RANKS = (
    *_stepped('bronze', 'Bronze', '🥉', 0xCD7F32, (1, 2, 3, 4)),
    *_stepped('silver', 'Silver', '🥈', 0xB0B7C0, (5, 6, 7, 8)),
    *_stepped('gold', 'Gold', '🥇', 0xF1C40F, (10, 12, 15, 17)),
    *_stepped('platinum', 'Platinum', '💠', 0x48C9B0, (20, 23, 27, 31)),
    *_stepped('diamond', 'Diamond', '💎', 0x5DADE2, (35, 38, 42, 46)),
    RankSpec('master', 'Master', '🔥', 50, 0xE67E22),
    RankSpec('grandmaster', 'Grandmaster', '⚔️', 75, 0xC0392B),
    RankSpec('legend', 'Legend', '👑', 100, 0x9B59B6),
)
# The eight ranks; also all a server gets while it has no free slots for the steps.
BASE_RANKS = tuple(rank for rank in RANKS if not rank.step)
ROLE_LIMIT = 250  # Discord's role limit per server


def channel_key(guild):
    return f'managed_channel:{guild.id}:{CHANNEL}'


def role_key(guild, rank):
    return f'progression_rank_role:{guild.id}:{rank.key}'


def _alias(name):
    from services.onboarding_service import alias
    return alias(name)


# --------------------------------------------------------------------------- channel

def find_channel(guild):
    """Stored identity first; a unique same-name text channel in the start area or COMMUNITY is adopted."""
    raw = db.get_setting(channel_key(guild))
    stored = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    if isinstance(stored, discord.TextChannel):
        return stored
    matches = [c for c in guild.text_channels if _alias(c.name) == CHANNEL]
    if len(matches) > 1:
        raise ValueError(f'MANUAL_REVIEW: several #{CHANNEL} channels exist. No duplicate was created.')
    if matches:
        channel = matches[0]
        category = getattr(channel, 'category', None)
        from services.onboarding_service import START_AREA
        if category is None or _alias(category.name) not in START_AREA | {'community'}:
            raise ValueError(f'MANUAL_REVIEW: #{CHANNEL} exists outside SET UP YOUR PROFILE. Move it there or remove it.')
        if channel.overwrites_for(guild.default_role).view_channel is False:
            raise ValueError(f'MANUAL_REVIEW: #{CHANNEL} is private. No public adoption performed.')
        return channel
    return None


async def ensure_channel(guild, changed, *, create=True):
    """Create or adopt the read-only channel and persist its ID."""
    from services.channel_change_service import removed
    from services.community_structure_service import core_category
    from services.onboarding_service import guide_overwrites, set_read_only
    if removed(guild, CHANNEL):
        return None
    channel = find_channel(guild)
    if channel is None and not create:
        return None
    if channel is None:
        # Owner 2026-12-22: SET UP YOUR PROFILE; START HERE while that category is missing.
        parent = _home(guild)
        if parent is None:
            raise ValueError('SET UP YOUR PROFILE or START HERE must exist before #xp-progression can be created.')
        blank = SimpleNamespace(guild=guild, name=CHANNEL, id=0, overwrites={},
                                overwrites_for=lambda _target: discord.PermissionOverwrite())
        channel = await parent.create_text_channel(
            LABEL, overwrites=guide_overwrites(blank),
            topic='How XP, ranks and achievements work. Read-only; GamerHQ keeps it up to date.',
            reason=REASON)
        changed.append(f'[XP] Created #xp-progression in {parent.name} (read-only)')
    else:
        await _move_home(guild, channel, changed)
    db.set_setting(channel_key(guild), channel.id)
    await set_read_only(channel)
    return channel


def _home(guild):
    from services.community_structure_service import core_category
    try:
        return core_category(guild, 'set-up-your-profile') or core_category(guild, 'start-here')
    except Exception:
        return None  # Conflicting identities: never guess a destination.


def _misplaced(guild, channel):
    """The target category if the channel still sits in COMMUNITY (its first home).

    Other places are the owner's choice; services/channel_layout.py moved it from
    START HERE to SET UP YOUR PROFILE once.
    """
    home, parent = _home(guild), getattr(channel, 'category', None)
    return home if home is not None and parent is not None and _alias(parent.name) == 'community' else None


async def _move_home(guild, channel, changed):
    """Permissions stay as they are (no category sync); only the parent changes."""
    home = _misplaced(guild, channel)
    if home is None:
        return
    guide = next((c for c in getattr(home, 'text_channels', ()) if _alias(c.name) == 'guide'), None)
    options = {'category': home, 'sync_permissions': False, 'reason': REASON}
    if guide is not None and isinstance(getattr(guide, 'position', None), int):
        options['position'] = guide.position + 1
    await channel.edit(**options)
    changed.append(f'[XP] Moved #xp-progression to {home.name}')


def follow_up(guild):
    """Read-only: XP structure work that Apply Template would still do.

    Lets Server Structure offer Apply Template when Core itself is complete but
    the XP follow-up (channel placement, rank roles, colours) is not.
    """
    notes = []
    try:
        channel = find_channel(guild)
    except ValueError:
        return notes  # Manual review case; Apply would not fix it either.
    if channel is None:
        return notes  # Template follow-up never creates the channel.
    home = _misplaced(guild, channel)
    if home is not None:
        notes.append(f'XP & Progression: move #xp-progression to {home.name}')
    missing, style = [], []
    steps, needed = missing_steps(guild)
    if needed:
        # Apply Template deletes the retired LFG roles first, which can be enough.
        notes.append(f'XP & Progression: create {len(steps)} rank roles (steps IV–I) once {needed} more role slots are free')
    for rank in BASE_RANKS if needed else RANKS:
        try:
            role = find_role(guild, rank)
        except ValueError:
            continue
        if role is None:
            if not needed:
                missing.append(rank.name)
        elif (getattr(role, 'hoist', not rank.step) is rank.step
              or getattr(getattr(role, 'colour', None), 'value', 1) == 0
              or (not rank.step and role.name == rank.interim_label())):
            style.append(rank.name)
    if missing:
        notes.append('XP & Progression: create rank roles ' + ', '.join(missing))
    if style:
        notes.append('XP & Progression: update name, colour or member-list group of rank roles ' + ', '.join(style))
    stored, board_home = progression_board.stored_channel_id(), leaderboard_channel(guild)
    if stored and _staff(guild) is not None and getattr(board_home, 'id', None) != stored:
        notes.append('XP & Progression: move the Progression board to #leaderboard in STAFF')
    return notes


# --------------------------------------------------------------------------- leaderboard channel
# Owner wish 2026-12-17: the board (opt-in leaderboard) gets its own channel,
# for now privately in STAFF; #xp-progression keeps only the XP guide.
LEADERBOARD_NAME = '🏅・leaderboard'


def leaderboard_key(guild):
    return f'progression_leaderboard_channel:{guild.id}'


def _staff(guild):
    from services.community_structure_service import core_category
    try:
        return core_category(guild, 'staff')
    except Exception:
        return None


def leaderboard_channel(guild):
    raw = db.get_setting(leaderboard_key(guild))
    channel = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    if isinstance(channel, discord.TextChannel):
        return channel
    staff = _staff(guild)
    matches = [c for c in getattr(staff, 'text_channels', ()) if _alias(c.name) == 'leaderboard']
    return matches[0] if len(matches) == 1 else None


async def ensure_leaderboard(guild, changed):
    channel = leaderboard_channel(guild)
    if channel is None:
        staff = _staff(guild)
        if staff is None:
            return None
        # Inherits the private STAFF permissions; nothing is widened.
        channel = await staff.create_text_channel(LEADERBOARD_NAME, reason=REASON)
        changed.append(f'[XP] Created #{channel.name} in STAFF for the Progression board')
    db.set_setting(leaderboard_key(guild), channel.id)
    return channel


# --------------------------------------------------------------------------- roles

def _anchor(guild):
    """Lowest role that ranks must stay below: bot top role, Staff and team roles."""
    from services import staff_access
    anchors = [guild.me.top_role] if guild.me else []
    staff = staff_access.mapped_role(guild)
    if staff:
        anchors.append(staff)
    try:
        from services import team_recruitment_roles as team
        for kind in team.tickets.TEAM_APPLICATIONS:
            mapping = team.mapping(guild, kind)
            role = guild.get_role(mapping['role_id']) if mapping else None
            if role:
                anchors.append(role)
    except Exception:
        log.debug('Team role anchors unavailable guild=%s', guild.id, exc_info=True)
    anchors = [role for role in anchors if isinstance(getattr(role, 'position', None), int)]
    return min(anchors, key=lambda role: role.position) if anchors else None


def find_role(guild, rank):
    raw = db.get_setting(role_key(guild, rank))
    stored = guild.get_role(int(raw)) if raw and str(raw).isdigit() else None
    if stored:
        return stored
    names = {rank.label.casefold(), rank.name.casefold()}
    taken = {str(db.get_setting(role_key(guild, other)) or '') for other in RANKS if other is not rank}
    matches = [r for r in guild.roles if r.name.casefold() in names and str(r.id) not in taken]
    if len(matches) > 1:
        raise ValueError(f'MANUAL_REVIEW: several roles are named {rank.name}. No duplicate was created.')
    return matches[0] if matches else None


def missing_steps(guild, total=None):
    """(rank steps without a role, role slots still needed for them)."""
    missing = []
    for rank in RANKS:
        try:
            if find_role(guild, rank) is None:
                missing.append(rank)
        except ValueError:
            continue  # Reported by ensure_roles; no new role is created for it.
    return missing, max(0, (len(guild.roles) if total is None else total) + len(missing) - ROLE_LIMIT)


def _slots_note(missing, needed):
    return (f'{len(missing)} rank roles (steps IV–I) need {needed} more free role slots (Discord allows '
            f'{ROLE_LIMIT}). Run Server & Structure → Roles & Permissions → Cleanup Roles first, '
            'then Apply Template again')


async def ensure_roles(guild, changed, failed):
    """Create missing rank roles; returns {rank.key: role} for verified cosmetic roles.

    The steps come all or not at all: without enough free role slots the server
    keeps only its eight ranks until old roles are cleaned up.
    """
    from services.progression_role_policy import require_cosmetic_role
    result = {}
    missing, needed = missing_steps(guild)
    if needed and hasattr(guild, 'fetch_roles'):
        # Roles deleted a moment ago in the same Apply (retired LFG roles) can still
        # be in the cache; count what Discord really has.
        try:
            missing, needed = missing_steps(guild, len(await guild.fetch_roles()))
        except discord.HTTPException:
            log.warning('XP ranks: fetch_roles failed guild=%s', guild.id)
    if needed:
        failed.append('[XP] ' + _slots_note(missing, needed) + '. The current ranks stay as they are.')
    for rank in BASE_RANKS if needed else RANKS:
        try:
            role = find_role(guild, rank)
        except ValueError as error:
            failed.append(f'[XP] {error}')
            continue
        if role is None and needed:
            continue
        if role is None:
            role = await guild.create_role(name=rank.label, permissions=discord.Permissions.none(),
                                           colour=discord.Colour(rank.colour), hoist=not rank.step,
                                           mentionable=False, reason=REASON)
            changed.append(f'[XP] Created rank role {rank.label}')
        try:
            require_cosmetic_role(guild, role.id)
        except (ValueError, TypeError, AttributeError) as error:
            failed.append(f'[XP] Rank role {rank.name} is not a cosmetic role ({error}). Not used as a rank.')
            continue
        db.set_setting(role_key(guild, rank), role.id)
        # Owner wish 2026-12-16: ranks are separate, coloured groups in the member list.
        # Owner 2026-12-22: only the ranks, never their steps IV–I.
        # An owner-chosen colour is kept; only the default (no colour) is filled in.
        updates = {}
        if getattr(role, 'hoist', not rank.step) is rank.step:
            updates['hoist'] = not rank.step
        colour = getattr(role, 'colour', None)
        if colour is not None and getattr(colour, 'value', 1) == 0:
            updates['colour'] = discord.Colour(rank.colour)
        if not rank.step and role.name == rank.interim_label():
            updates['name'] = rank.label
        if updates:
            try:
                await role.edit(**updates, reason=REASON)
                changed.append(f'[XP] {rank.name}: updated role ({", ".join(sorted(updates))})')
            except discord.HTTPException:
                failed.append(f'[XP] {rank.name} could not be updated; GamerHQ must stay above it.')
        result[rank.key] = role
    ordered = [result[r.key] for r in RANKS if r.key in result]
    # Owner 2026-12-21: the "🏅 Rank" profile divider heads the ranks (above Legend),
    # so both orderings agree and Apply Template never moves it back and forth.
    from services import role_dividers
    divider = role_dividers.rank_divider(guild)
    if divider is not None and ordered:
        ordered.append(divider)
    await order_roles(guild, ordered, changed, failed)
    return result


def desired_positions(guild, roles, fresh=None):
    """Ranks directly below the anchor, Legend highest; None when already in place.

    ``fresh`` is Discord's current role list: the cache misses roles created a
    moment ago. Roles of other bots/integrations are never sent, because Discord
    refuses the whole reorder otherwise (RC46); they keep their slot.
    """
    anchor = _anchor(guild)
    if anchor is None or not roles:
        return None
    known = {role.id: role for role in (guild.roles if fresh is None else fresh)}
    anchor = known.get(anchor.id, anchor)
    ranks = [known.get(role.id, role) for role in roles]
    ids = {role.id for role in ranks}
    others = [r for r in known.values() if r.id not in ids and not r.is_default()]
    if not all(isinstance(getattr(r, 'position', None), int) for r in (anchor, *ranks, *others)):
        return None  # Unverifiable hierarchy: never guess positions.
    below = [r for r in others if r.position < anchor.position]
    # Discord breaks equal positions by ID (lower ID higher).
    current = sorted(below + ranks, key=lambda r: (-r.position, r.id))
    fixed = {r.id for r in below if getattr(r, 'managed', False)}
    wanted = iter(ranks[::-1] + [r for r in current if r.id not in ids and r.id not in fixed])
    target = [r if r.id in fixed else next(wanted) for r in current]
    if [r.id for r in target] == [r.id for r in current] and all(r.position < anchor.position for r in ranks):
        return None
    return {role: position for role, position in zip(target, slot_positions(current, anchor.position))
            if role.id not in fixed}


def slot_positions(current, limit):
    """Position numbers for the slots of ``current`` (top to bottom), all below ``limit``.

    Several roles can share one position (new roles start at 1), so there can be more
    roles than numbers below the bot. Counting up from 1 then reached the bot's own
    position and Discord refused everything with 50013 (Staging 2026-12-22). Distinct
    positions are reused as they are; otherwise the top slots get distinct numbers and
    only the lowest roles share position 1.
    """
    existing = [role.position for role in current]
    if len(set(existing)) == len(existing) and all(0 < position < limit for position in existing):
        return existing
    return [max(1, limit - 1 - index) for index in range(len(current))]


async def order_roles(guild, roles, changed, failed):
    fresh = None
    if hasattr(guild, 'fetch_roles'):
        try:
            fresh = await guild.fetch_roles()
        except discord.HTTPException:
            log.warning('XP ranks: fetch_roles failed guild=%s', guild.id)
    wanted = desired_positions(guild, roles, fresh)
    if not wanted:
        return
    try:
        await guild.edit_role_positions(positions=wanted, reason=REASON)
        changed.append('[XP] Ordered rank roles below Staff and above member roles')
    except discord.HTTPException as error:
        anchor = _anchor(guild)
        log.warning('XP ranks: sort refused guild=%s status=%s code=%s highest=%s anchor=%s roles=%s', guild.id,
                    getattr(error, 'status', None), getattr(error, 'code', None), max(wanted.values()),
                    getattr(anchor, 'position', None), len(wanted))
        failed.append('[XP] Rank roles could not be ordered (Discord: '
                      f'{getattr(error, "status", "?")}/{getattr(error, "code", "?")}, highest position '
                      f'{max(wanted.values())}, limit {getattr(anchor, "position", "?")}). '
                      'Check that GamerHQ is above all rank roles and run Apply Template again.')


def rank_role_status(guild):
    """Read-only health: (state, detail). Never creates or edits roles."""
    from services.progression_role_policy import require_cosmetic_role
    stored = {rank.key: db.get_setting(role_key(guild, rank)) for rank in RANKS}
    if not any(stored.values()):
        return 'INFO', 'Not set up yet. Update Server → Apply Template creates the rank roles Bronze to Legend.'
    if not any(stored[rank.key] for rank in RANKS if rank.step):
        # Before the first Apply Template with steps: only the eight old ranks exist.
        ranks, hint = BASE_RANKS, ' The steps IV–I come with Update Server → Apply Template.'
    else:
        ranks, hint = RANKS, ''
    problems = []
    for rank in ranks:
        raw = stored[rank.key]
        try:
            require_cosmetic_role(guild, int(raw))
        except (ValueError, TypeError, AttributeError):
            problems.append(rank.name)
    if problems:
        return 'REPAIRABLE', 'Missing or unsafe: ' + ', '.join(problems) + '. GamerHQ must stay above these roles.'
    return 'PASS', f'{len(ranks)} permissionless rank roles below GamerHQ.{hint}'


# --------------------------------------------------------------------------- config

def planned_rewards(config, roles):
    """Return (rewards, notes). Only ``rank-*`` rewards are added or corrected."""
    rewards = [dict(item) for item in (config or {}).get('rewards') or ()]
    notes = []
    by_id = {item.get('id'): item for item in rewards}
    # Ranks first: the Skill grants at most ten roles per award, in this order.
    for rank in sorted(RANKS, key=lambda item: item.step):
        role = roles.get(rank.key)
        if role is None:
            continue
        foreign = [item for item in rewards if item.get('id') != rank.reward_id and item.get('enabled') is True
                   and (item.get('trigger') or {}).get('type') == 'level'
                   and any(g.get('type') == 'role' and int(g.get('roleId', 0)) == role.id
                           for g in item.get('grants') or ())]
        if foreign:
            notes.append(f'{rank.name} role is already used by reward {foreign[0].get("id")}; review it in Progression.')
            continue
        wanted = {'id': rank.reward_id, 'name': rank.name, 'enabled': True,
                  'trigger': {'type': 'level', 'level': rank.level},
                  'grants': [{'type': 'role', 'roleId': role.id}]}
        current = by_id.get(rank.reward_id)
        if current is None:
            rewards.append(wanted)
        elif current.get('enabled') is False:
            # The owner switched this rank off; keep that decision.
            continue
        elif {k: current.get(k) for k in wanted} != wanted:
            current.update(wanted)
    return rewards, notes


# XP balance 2026-12-22 (docs/skills/progression.md, "XP balance"): each entry
# lists the amounts GamerHQ shipped before and the balanced ones. Only an exact
# match of all listed fields is replaced, so values the owner tuned are kept.
SOURCE_BALANCE = {
    'chat': (({'xp': 3, 'cooldownMinutes': 5}, {'xp': 2, 'cooldownMinutes': 10}),
             {'xp': 3, 'cooldownMinutes': 10}),
    # Owner 2026-12-24: one value for every event (before: 40, official events 75).
    'lfgParticipation': (({'xp': 25}, {'xp': 40}), {'xp': 50}),
    'eventHost': (({'xp': 40},), {'xp': 50}),
}
# Daily limits GamerHQ or the Skill shipped. Owner 2026-12-24: no daily limits, so
# these are lifted. A limit equal to one award is what the Skill fills in when a
# configuration has none, and is lifted too. Any other limit is an owner choice.
# ``dailies`` is left out: each task counts once per day by itself.
SHIPPED_LIMITS = {
    'voice': (180, 120),
    'chat': (120, 40, 30),
    'lfgParticipation': (125, 80, progression_board.NO_DAILY_LIMIT),
    'eventHost': (120, 100),
    'tournamentParticipation': (75,),
    'tournamentWin': (100,),
}
SHIPPED_THANKS_LIMITS = (100, 25)
OLD_CURVE = {'base': 100, 'linear': 20, 'quadratic': 2, 'maxLevel': 100}
# Level 2 needs 100 XP, every further level 25 XP more. Never above the old
# curve at any level, so nobody loses a level.
NEW_CURVE = {'base': 75, 'linear': 25, 'quadratic': 0, 'maxLevel': 100}
# Owner 2026-12-23: levels go on after 100, Legend stays the top rank. Set once
# where the shipped cap is still in place; ``False`` means the owner chose a cap.
SHIPPED_MAX_LEVEL = 100
OLD_FIRST_MATE = 'Take part in your first completed LFG event.'
NEW_FIRST_MATE = 'Take part in your first completed event.'
# Owner wish 2026-12-21: boosting is rewarded much more (Skill default 250 XP).
OLD_BOOST_XP = 250
BOOST_XP = 2500


def planned_policy(config):
    """Owner decisions (Duy, 2026-12-16), applied only over untouched Skill defaults.

    Activity sources: the balanced values of ``SOURCE_BALANCE`` and no daily limit. Boosting: XP for every boost,
    2,500 XP instead of the Skill default 250 (owner wish 2026-12-21).
    Dailies (2026-12-17) and minigames (2026-12-24): the source is added once, then left alone.
    Returns (xpSources, achievements, notes); unchanged parts are returned as-is.
    """
    sources = {key: dict(value) for key, value in ((config or {}).get('xpSources') or {}).items()}
    achievements = [dict(item) for item in (config or {}).get('achievements') or ()]
    notes = []
    for key, limits in SHIPPED_LIMITS.items():
        source = sources.get(key)
        # Without a shipped limit the owner tuned this source: keep all of it.
        if not source or not _shipped_limit(source, limits):
            continue
        previous, balanced = SOURCE_BALANCE.get(key, ((), {}))
        if any(_matches(source, old) for old in previous):
            source.update(balanced)
            notes.append(f"[XP] Balanced {key}: {balanced['xp']} XP")
        if source.get('dailyCap') != progression_board.NO_DAILY_LIMIT:
            source['dailyCap'] = progression_board.NO_DAILY_LIMIT
            notes.append(f'[XP] No daily limit: {key}')
    from services import progression_dailies
    dailies = progression_dailies.planned_source(config)
    if dailies is not None:
        sources[progression_dailies.SOURCE] = dailies
        notes.append(f'[XP] Dailies on: {progression_dailies.TASK_XP} XP per daily task plus bonus')
    from services import monster_hunt
    minigames = monster_hunt.planned_source(config)
    if minigames is not None:
        sources[monster_hunt.SOURCE] = minigames
        notes.append('[XP] Minigames on: XP for beaten monsters')
    # Tried on Staging 2026-12-24 (#806) and dropped the same day: time in an event
    # voice is normal Voice XP. Only that stored entry is removed; XP already earned stays.
    if sources.pop('eventVoice', None) is not None:
        notes.append('[XP] Removed the extra XP for time in the event voice')
    for item in achievements:
        if item.get('id') == 'server-booster' and item.get('repeatable') is False:
            item['repeatable'] = True
            notes.append('[XP] Server Booster now gives XP for every boost')
        if item.get('id') == 'server-booster' and item.get('xp') == OLD_BOOST_XP:
            item['xp'] = BOOST_XP
            notes.append(f'[XP] Server Booster now gives {BOOST_XP:,} XP per boost')
        if item.get('id') == 'first-mate' and item.get('description') == OLD_FIRST_MATE:
            item['description'] = NEW_FIRST_MATE
            notes.append('[XP] First Mate text no longer mentions LFG')
    return sources, achievements, notes


def _matches(current, expected):
    return all(current.get(key) == value for key, value in expected.items())


def _shipped_limit(policy, limits):
    cap = policy.get('dailyCap')
    return cap is None or cap == policy.get('xp') or cap in limits


def planned_balance(config):
    """Level curve, level cap and Say Thanks limit, again only over untouched values.

    Returns (updates for the configuration, notes).
    """
    updates, notes = {}, []
    curve = dict((config or {}).get('levelCurve') or {})
    if _matches(curve, OLD_CURVE):
        updates['levelCurve'] = dict(curve, **NEW_CURVE)
        notes.append('[XP] Level curve: 100 XP for Level 2, then 25 XP more per level')
        curve = updates['levelCurve']
    if curve.get('maxLevel') == SHIPPED_MAX_LEVEL and 'unlimited' not in curve:
        updates['levelCurve'] = dict(curve, unlimited=True)
        notes.append('[XP] No maximum level: members keep levelling after Level 100')
    thanks = dict((config or {}).get('appreciationXp') or {})
    if thanks and _shipped_limit(thanks, SHIPPED_THANKS_LIMITS):
        updates['appreciationXp'] = dict(thanks, dailyCap=progression_board.NO_DAILY_LIMIT)
        notes.append('[XP] No daily limit: Say Thanks')
    return updates, notes


async def ensure_rewards(runtime, guild, roles, changed, failed):
    if runtime is None or not roles:
        return None
    status = await runtime.status(guild_id=guild.id, skill_id='progression')
    if not (getattr(status, 'installed', False) and getattr(status, 'enabled', False)):
        failed.append('[XP] Progression is not enabled; rank roles exist but are not linked yet. Run repair after enabling it.')
        return None
    response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
                                             contract_id=progression_ranks.GET_CONFIG_API, payload={})
    config = dict((response or {}).get('config') or {})
    rewards, notes = planned_rewards(config, roles)
    failed.extend('[XP] ' + note for note in notes)
    sources, achievements, policy = planned_policy(config)
    balance, balance_notes = planned_balance(config)
    linked = rewards != list(config.get('rewards') or ())
    if not linked and not policy and not balance:
        return config
    draft = dict(config, rewards=rewards)
    if policy:
        draft.update(xpSources=sources, achievements=achievements)
    draft.update(balance)
    response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
        contract_id=UPDATE_CONFIG_API, payload={'config': draft, 'expectedRevision': int(config.get('revision', 1))})
    if linked:
        changed.append('[XP] Linked rank roles Bronze … Legend to Progression levels')
    changed.extend(policy + balance_notes)
    return dict((response or {}).get('config') or draft)


async def ensure_catalog(runtime, guild, config, changed):
    """Add the extended achievement catalogue once (Progression 0.6.0+).

    Older Progression versions do not expose the contract; then nothing
    happens. Returns the configuration the guide should be rendered from.
    """
    from services import progression_fun
    registry = getattr(runtime, 'registry', None)
    if runtime is None or config is None or registry is None or not registry.contains('progression'):
        return config
    exposes = {api.id for api in registry.get('progression').manifest.management_apis.exposes}
    if progression_fun.CATALOG_SETUP_API not in exposes:
        return config
    response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
        contract_id=progression_fun.CATALOG_SETUP_API, payload={'catalog': progression_fun.CATALOG})
    added = tuple((response or {}).get('added') or ())
    if not added:
        return config
    changed.append(f'[XP] Added {len(added)} new achievements (incl. hidden and GamerHQ Legend)')
    response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
                                             contract_id=progression_ranks.GET_CONFIG_API, payload={})
    return dict((response or {}).get('config') or config)


async def ensure_minigame_achievements(runtime, guild, config, changed):
    """Add missing achievements of the minigames once, then let the games send their signals."""
    from services import minigame_achievements
    if runtime is None or config is None:
        return config
    achievements, added = minigame_achievements.planned(config, guild.id)
    if added:
        response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
            contract_id=UPDATE_CONFIG_API, payload={'config': dict(config, achievements=achievements),
                                                    'expectedRevision': int(config.get('revision', 1))})
        config = dict((response or {}).get('config') or dict(config, achievements=achievements))
        changed.append(f'[XP] Added {added} minigame achievements and hidden achievements')
    minigame_achievements.remember(guild.id, config)
    return config


async def add_missing_achievements(runtime, guild):
    """Same step outside **Apply Template**, after a switch brought a new achievement."""
    status = await runtime.status(guild_id=guild.id, skill_id='progression') if runtime else None
    if not getattr(status, 'enabled', False):
        return
    response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
                                             contract_id=progression_ranks.GET_CONFIG_API, payload={})
    await ensure_minigame_achievements(runtime, guild, dict((response or {}).get('config') or {}), [])


async def store_private_achievements(runtime, guild, data):
    """Add the hidden achievements of ``services/private_achievements.py`` and store their rules.

    Progression first: a signal nobody listens to yet could never count again. Returns how many were added.
    """
    from services import minigame_achievements, private_achievements
    status = await runtime.status(guild_id=guild.id, skill_id='progression') if runtime else None
    if not getattr(status, 'enabled', False):
        raise ValueError('Turn on XP & Progression first.')
    response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
                                             contract_id=progression_ranks.GET_CONFIG_API, payload={})
    config = dict((response or {}).get('config') or {})
    achievements, added = minigame_achievements.merged(config, private_achievements.validate(data))
    if added:
        response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
            contract_id=UPDATE_CONFIG_API, payload={'config': dict(config, achievements=achievements),
                                                    'expectedRevision': int(config.get('revision', 1))})
        config = dict((response or {}).get('config') or dict(config, achievements=achievements))
    private_achievements.save(guild.id, data)
    minigame_achievements.remember(guild.id, config)
    return added


async def rank_diagnosis(runtime, guild):
    """Read-only, short reason why no rank ladder is active (self-test detail)."""
    problems = []
    roles = {}
    for rank in RANKS:
        try:
            role = find_role(guild, rank)
        except ValueError:
            problems.append(f'{rank.name}: several roles with this name')
            continue
        if role is None:
            problems.append(f'{rank.name}: no role')
        else:
            roles[rank.key] = role
    if runtime is None:
        return '; '.join(problems + ['Progression runtime unavailable'])
    status = await runtime.status(guild_id=guild.id, skill_id='progression')
    if not getattr(status, 'enabled', False):
        return '; '.join(problems + ['Progression not enabled'])
    response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
                                             contract_id=progression_ranks.GET_CONFIG_API, payload={})
    rewards = {item.get('id'): item for item in (dict((response or {}).get('config') or {}).get('rewards') or ())}
    for rank in RANKS:
        item = rewards.get(rank.reward_id)
        if item is None:
            problems.append(f'{rank.name}: no reward {rank.reward_id}')
        elif item.get('enabled') is not True:
            problems.append(f'{rank.name}: reward disabled')
    _, notes = planned_rewards({'rewards': list(rewards.values())}, roles)
    problems.extend(notes)
    return '; '.join(problems) or 'Roles and rewards look linked; check ambiguous level rewards.'


async def follow_up_config(runtime, guild):
    """Read-only: Progression config work Apply Template would still do.

    Only while Progression is enabled and the rank roles exist, so servers
    without Progression never keep Apply Template active for nothing.
    """
    if runtime is None:
        return []
    roles = {}
    for rank in RANKS:
        try:
            role = find_role(guild, rank)
        except ValueError:
            return []
        if role is None:
            if not rank.step:
                return []  # follow_up() already lists the missing roles.
            continue
        roles[rank.key] = role
    status = await runtime.status(guild_id=guild.id, skill_id='progression')
    if not (getattr(status, 'installed', False) and getattr(status, 'enabled', False)):
        return []
    response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
                                             contract_id=progression_ranks.GET_CONFIG_API, payload={})
    config = dict((response or {}).get('config') or {})
    notes = []
    rewards, _ = planned_rewards(config, roles)
    if rewards != list(config.get('rewards') or ()):
        notes.append('XP & Progression: link rank roles Bronze … Legend to Progression levels')
    if planned_policy(config)[2] or planned_balance(config)[1]:
        notes.append('XP & Progression: apply the current XP values, limits and level curve')
    from services import minigame_achievements
    added = minigame_achievements.planned(config, guild.id)[1]
    if added:
        notes.append(f'XP & Progression: add {added} achievements')
    return notes


# --------------------------------------------------------------------------- content

def _safe(value, limit=100):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))[:limit]


HIDDEN_NOTE = '-# We are working on more and better achievements.'
LEGEND_NOTE = ('-# Found a hidden one? See **My Progression** → **My Achievements**. '
               'Collect them all for **GamerHQ Legend**.')


def hidden_note(config):
    legend = any(item.get('id') == 'gamerhq-legend' and item.get('enabled') is True
                 for item in (config or {}).get('achievements') or ())
    return LEGEND_NOTE if legend else HIDDEN_NOTE


ACHIEVEMENTS_KEY = 'xp_progression_achievements:{guild_id}'
MORE_ACHIEVEMENTS_KEY = 'xp_progression_achievements_more:{guild_id}'
ACHIEVEMENTS_HEADER = '# 🎖️ Achievements'
MORE_ACHIEVEMENTS_HEADER = '# 🎖️ More achievements'
# Owner wish 2026-12-21: the catalogue grew (Progression 0.6.0+), so all visible
# achievements get their own message, grouped like the Skill's collection.
ACHIEVEMENT_GROUPS = (
    ('general', '🌟 General'),
    ('events', '📅 Events'),
    ('voice', '🎧 Voice'),
    ('community', '💬 Community'),
    # Receiving thanks never gives XP in the Skill, so nobody collects thanks for XP.
    ('appreciation', '💌 Say Thanks'),
)


METRIC_GROUPS = {'voiceMinutes': 'voice', 'lfgParticipations': 'events', 'eventsHosted': 'events',
                 'chatMessages': 'community', 'thanksGiven': 'appreciation', 'thanksReceived': 'appreciation',
                 'thanksDistinctRecipients': 'appreciation', 'thanksDistinctGivers': 'appreciation'}


def achievement_group(item):
    """Catalogue category, else derived from the metric (older default achievements)."""
    category = item.get('collectionCategory')
    if category in {key for key, _ in ACHIEVEMENT_GROUPS}:
        return category
    return METRIC_GROUPS.get((item.get('condition') or {}).get('metric'), 'general')


def count_label(count):
    return f'{count} achievement' + ('' if count == 1 else 's')


def visible_achievements(config):
    return [item for item in (config or {}).get('achievements') or ()
            if item.get('enabled') is True and item.get('collectionKind') != 'hidden']


def achievement_line(item):
    xp = int(item.get('xp') or 0)
    reward = f' · +{xp:,} XP' if xp else ''
    return (f"{item.get('emoji') or '🏅'} **{_safe(item.get('name'), 60)}**: "
            f"{_safe(item.get('description'), 90)}{reward}")


def achievement_lines(config):
    return [achievement_line(item) for item in visible_achievements(config)]


def achievement_messages(config):
    """Every visible achievement, grouped: one message, or two once one is too short for Discord."""
    items = visible_achievements(config)
    if not items:
        return []
    # Owner 2026-12-25: say how many hidden ones exist, never which.
    hidden = sum(item.get('enabled') is True and item.get('collectionKind') == 'hidden'
                 for item in config['achievements'])
    more = f', plus **{hidden} hidden** to discover' if hidden else ''
    intro = [ACHIEVEMENTS_HEADER, f'**{count_label(len(items))}** to unlock{more}.']
    blocks = []
    for key, title in ACHIEVEMENT_GROUPS:
        group = [item for item in items if achievement_group(item) == key]
        if group:
            # Owner 2026-12-28: some lines name XP and some do not, so the group says why.
            honor = '' if any(int(item.get('xp') or 0) for item in group) else ' · for the honor, no XP'
            blocks.append(['', f'## {title}{honor}'] + [achievement_line(item) for item in group])
    footer = ['', hidden_note(config)]
    first, rest = sum(blocks, intro), []
    while len('\n'.join(first + ([] if rest else footer))) > LIMIT and len(blocks) > 1:
        rest.insert(0, blocks.pop())
        first = sum(blocks, intro)
    if not rest:
        return [_shortened(first, footer)]
    return [_shortened(first, []), _shortened(sum(rest, [MORE_ACHIEVEMENTS_HEADER]), footer)]


def _shortened(parts, footer):
    """Whole lines only, if even two messages are too short."""
    parts = list(parts)
    text = '\n'.join(parts + footer)
    while len(text) > LIMIT and len(parts) > 2:
        parts.pop()
        if parts[-1] == '' or parts[-1].startswith('## '):
            continue
        text = '\n'.join(parts + footer)
    return text[:LIMIT]


def signal_lines(config):
    """Monsters, boosting (every boost) and achievements in general really award XP."""
    from services import monster_hunt
    lines = []
    if monster_hunt.enabled_in(config):
        xp = [rank.xp for rank in monster_hunt.RANKS.values()]
        lines.append(f'• 🐲 **Beating monsters** in {{{monster_hunt.CHANNEL}}}: {min(xp)}–{max(xp)} XP, '
                     f'{monster_hunt.HIT_XP} XP per hit, more from adventures')
    for item in (config or {}).get('achievements') or ():
        condition = item.get('condition') or {}
        if (item.get('enabled') is True and condition.get('signal') == 'server_boosted'
                and int(item.get('xp') or 0) > 0):
            often = 'for every boost' if item.get('repeatable') else 'once'
            lines.append(f"• 💜 **Boosting the server**: +{int(item['xp']):,} XP {often} "
                         'and the **VIP** role while you boost')
    if any(item.get('enabled') is True and int(item.get('xp') or 0) > 0
           for item in (config or {}).get('achievements') or ()):
        lines.append('• 🎖️ **Unlocking achievements**: extra XP, see below')
    return lines


def thanks_xp(config):
    policy = (config or {}).get('appreciationXp') or {}
    if not policy.get('xp') or not policy.get('dailyCap'):
        return 'a little XP'
    cap = progression_board.daily_limit(policy)
    return f"{int(policy['xp'])} XP each" + (f' (max {cap} XP/day)' if cap else '')


def level_range(config):
    """How far levels go, for members: " (1–80)", or nothing without a cap.

    Owner 2026-12-24: "Legend · Level 100+" in the rank list says enough.
    """
    curve = (config or {}).get('levelCurve') or {}
    return '' if curve.get('unlimited') is True else f" (1–{curve.get('maxLevel', SHIPPED_MAX_LEVEL)})"


def info_text(config, *, say_thanks=True, leaderboards=False):
    """The pinned explainer. Only sources with a Host adapter are promised."""
    sources = progression_board.source_lines(config)
    ladder = progression_ranks.rank_ladder(config)
    parts = [INFO_HEADER,
             f'Being active earns **XP**. XP raises your **level**{level_range(config)}, your level unlocks **ranks**.', '',
             '## How you earn XP']
    parts += sources + signal_lines(config) or ['XP is currently paused.']
    parts += ['-# Voice counts with at least one other member, not AFK or deafened. '
              'Events need at least two people.']
    if say_thanks:
        parts += ['', '## 💌 Say Thanks',
                  'Press **Say Thanks** on a card in {membercards} or in `/profile` of another member, '
                  'once a day per member. After an event, thank people who made it fun on the event '
                  '(about an hour in the event voice, up to 2 hours after it ends). '
                  f'It gives **you** {thanks_xp(config)}; receiving thanks unlocks private achievements.']
    if ladder:
        parts += ['', '## 🏅 Ranks'] + [f'• **{_safe(name, 40)}** · {levels}'
                                       for name, levels in progression_ranks.ladder_rows(ladder)]
        parts += ['🎁 **Perks:** Silver host your own event · Gold 2 events, 2 monster hits per hour · '
                  'Platinum 3 events, call a boss · Diamond your own monster · Master own card colour and title.']
        parts += ['-# You climb from IV up to I. The member list shows your rank, your profile also the step.']
        if leaderboards:
            top = progression_ranks.ladder_rows(ladder)[-1]
            parts += [f'👑 **Top 100 Legends**: the most XP among everyone at {_safe(top[0], 40)}. '
                      'Use the button below to see the list.']
    from services import progression_dailies
    if progression_dailies.enabled_in(config):
        parts += ['', '## 📅 Dailies', 'Four small tasks, new at midnight (Berlin time):']
        parts += [f'• {task.emoji} {task.label}' for task in progression_dailies.TASKS]
        parts += [f'Each gives **{progression_dailies.TASK_XP} XP**, all four together give '
                  f'**{progression_dailies.TASK_XP * progression_dailies.BONUS_UNITS} XP** bonus. '
                  f'Messages within {progression_dailies.MESSAGE_GAP_SECONDS} seconds count as one.']
    achievements = visible_achievements(config)
    if achievements:
        parts += ['', '## 🎖️ Achievements',
                  f'**{count_label(len(achievements))}** to unlock: see the next message.']
    parts += ['', '## 📈 Your progress',
              'Use the buttons below or `/profile` → **My Progression**. Only you can see it.']
    return '\n'.join(parts)[:LIMIT]


async def publish_texts(guild, channel, config, changed):
    """The pinned explainer plus the achievement list, both from the live config."""
    from cogs.server import resolve_channel_placeholders
    from services.server_service import upsert_fixed_message
    leaderboards = progression_legends.is_open(guild.id)
    content = resolve_channel_placeholders(guild, info_text(config, say_thanks=True, leaderboards=leaderboards))
    from services.progression_member_ui import XpGuideEntry
    await upsert_fixed_message(channel, setting_key=INFO_KEY.format(guild_id=guild.id), content=content, pin=True,
        view=XpGuideEntry(leaderboards=leaderboards), recover_match=lambda m: (m.content or '').startswith(INFO_HEADER),
        allowed_mentions=discord.AllowedMentions.none())
    changed.append('[XP] Updated pinned XP guide in #xp-progression')
    listing = achievement_messages(config)
    for text, key, header in zip(listing, (ACHIEVEMENTS_KEY, MORE_ACHIEVEMENTS_KEY),
                                 (ACHIEVEMENTS_HEADER, MORE_ACHIEVEMENTS_HEADER)):
        await upsert_fixed_message(channel, setting_key=key.format(guild_id=guild.id),
            content=resolve_channel_placeholders(guild, text), pin=False,
            recover_match=lambda m, header=header: (m.content or '').startswith(header),
            allowed_mentions=discord.AllowedMentions.none())
    if listing:
        changed.append('[XP] Updated the achievement list in #xp-progression')
    if len(listing) == 1:
        await _remove_second_list(guild, channel)


async def _remove_second_list(guild, channel):
    """The list fits into one message again: delete only the bot's own second one."""
    key = MORE_ACHIEVEMENTS_KEY.format(guild_id=guild.id)
    stored = db.get_setting(key) or ''
    if not stored.isdecimal():
        return
    try:
        message = await channel.fetch_message(int(stored))
        if message.author.id == guild.me.id and (message.content or '').startswith(MORE_ACHIEVEMENTS_HEADER):
            await message.delete()
    except discord.NotFound:
        pass
    db.set_setting(key, '')


async def refresh_texts(guild, bot):
    """Start-up step (owner rule 2026-12-21): #xp-progression follows every release.

    Only edits the two bot messages in an existing, stored #xp-progression; never
    creates channels or roles and never writes the Progression configuration.
    Skips the Discord calls when the rendered text did not change.
    """
    import hashlib
    from services.channel_change_service import removed
    runtime = getattr(bot, 'skill_runtime', None)
    raw = db.get_setting(channel_key(guild)) or ''
    channel = guild.get_channel(int(raw)) if raw.isdecimal() else None
    if runtime is None or removed(guild, CHANNEL) or not isinstance(channel, discord.TextChannel):
        return False
    status = await runtime.status(guild_id=guild.id, skill_id='progression')
    if not (getattr(status, 'installed', False) and getattr(status, 'enabled', False)):
        return False
    response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
                                             contract_id=progression_ranks.GET_CONFIG_API, payload={})
    config = dict((response or {}).get('config') or {})
    leaderboards = progression_legends.is_open(guild.id)
    # The switch is part of the hash: it also changes the buttons.
    digest = hashlib.sha256((f'leaderboards={leaderboards}\n' + info_text(config, leaderboards=leaderboards)
                             + ''.join(achievement_messages(config))).encode()).hexdigest()
    hash_key = f'xp_progression_text_hash:{guild.id}'
    if db.get_setting(hash_key) == digest and db.get_setting(INFO_KEY.format(guild_id=guild.id)):
        return False
    await publish_texts(guild, channel, config, [])
    db.set_setting(hash_key, digest)
    return True


async def publish(guild, channel, runtime, config, actor_id, changed):
    await publish_texts(guild, channel, config, changed)
    target = await ensure_leaderboard(guild, changed)
    if target is None:
        return  # No verified STAFF category: leave the board where it is.
    stored = progression_board.stored_channel_id()
    if stored and stored != target.id:
        await retire_board(guild, stored, changed)
    board = await progression_board.build(runtime, guild, actor_id)
    await progression_board.publish(guild, target, board)
    changed.append(f'[XP] Updated the Progression board in #{target.name}')


async def retire_board(guild, channel_id, changed):
    """Move the board: delete only the bot's own old board message, then forget it."""
    old = guild.get_channel(channel_id)
    raw = db.get_setting(progression_board.MESSAGE_KEY)
    if old is not None and raw and str(raw).isdigit():
        try:
            message = await old.fetch_message(int(raw))
            if progression_board.is_board(message):
                await message.delete()
                changed.append(f'[XP] Removed the old Progression board from #{old.name}')
        except discord.HTTPException:
            pass
    progression_board.clear_mapping()


# --------------------------------------------------------------------------- entry point

async def sync(guild, bot, changed, failed, *, actor_id=None, create_channel=True):
    """Owner setup/repair step. Never raises; reports into changed/failed."""
    runtime = getattr(bot, 'skill_runtime', None)
    try:
        channel = await ensure_channel(guild, changed, create=create_channel)
        if channel is None and not create_channel:
            return
        roles = await ensure_roles(guild, changed, failed)
        config = await ensure_rewards(runtime, guild, roles, changed, failed)
        config = await ensure_catalog(runtime, guild, config, changed)
        config = await ensure_minigame_achievements(runtime, guild, config, changed)
        if channel is not None and config is not None:
            await publish(guild, channel, runtime, config, actor_id or guild.owner_id, changed)
    except ValueError as error:
        failed.append(f'[XP] {error}')
    except discord.HTTPException:
        failed.append('[XP] Discord refused an XP & Progression change. Check GamerHQ permissions and run repair again.')
    except Exception:
        log.warning('XP & Progression structure sync failed guild=%s', guild.id, exc_info=True)
        failed.append('[XP] XP & Progression setup failed; nothing else was changed. Run repair again.')
