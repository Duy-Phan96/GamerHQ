"""XP & Progression server structure, created and kept by owner setup/repair.

The bot owns three things here, all idempotent:

* ``#xp-progression`` in START HERE: read-only for members, the bot posts. One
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
from services import progression_board, progression_ranks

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

    @property
    def label(self):
        return f'{self.emoji} {self.name}'

    @property
    def reward_id(self):
        return f'rank-{self.key}'


# Owner decision 2026-12-16 (#511): Bronze 1 … Legend 100.
RANKS = (
    RankSpec('bronze', 'Bronze', '🥉', 1, 0xCD7F32),
    RankSpec('silver', 'Silver', '🥈', 5, 0xB0B7C0),
    RankSpec('gold', 'Gold', '🥇', 10, 0xF1C40F),
    RankSpec('platinum', 'Platinum', '💠', 20, 0x48C9B0),
    RankSpec('diamond', 'Diamond', '💎', 35, 0x5DADE2),
    RankSpec('master', 'Master', '🔥', 50, 0xE67E22),
    RankSpec('grandmaster', 'Grandmaster', '⚔️', 75, 0xC0392B),
    RankSpec('legend', 'Legend', '👑', 100, 0x9B59B6),
)


def channel_key(guild):
    return f'managed_channel:{guild.id}:{CHANNEL}'


def role_key(guild, rank):
    return f'progression_rank_role:{guild.id}:{rank.key}'


def _alias(name):
    from services.onboarding_service import alias
    return alias(name)


# --------------------------------------------------------------------------- channel

def find_channel(guild):
    """Stored identity first; a unique same-name START HERE/COMMUNITY text channel is adopted."""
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
        if category is None or _alias(category.name) not in ('start-here', 'community'):
            raise ValueError(f'MANUAL_REVIEW: #{CHANNEL} exists outside START HERE. Move it there or remove it.')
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
        # Owner wish 2026-12-16: the XP explainer belongs to START HERE, next to #guide.
        community = core_category(guild, 'start-here')
        if community is None:
            raise ValueError('START HERE must exist before #xp-progression can be created.')
        blank = SimpleNamespace(guild=guild, name=CHANNEL, id=0, overwrites={},
                                overwrites_for=lambda _target: discord.PermissionOverwrite())
        channel = await community.create_text_channel(
            LABEL, overwrites=guide_overwrites(blank),
            topic='How XP, ranks and achievements work. Read-only; GamerHQ keeps it up to date.',
            reason=REASON)
        changed.append('[XP] Created START HERE/#xp-progression (read-only)')
    else:
        await _move_to_start_here(guild, channel, changed)
    db.set_setting(channel_key(guild), channel.id)
    await set_read_only(channel)
    return channel


def _start_here(guild):
    from services.community_structure_service import core_category
    try:
        return core_category(guild, 'start-here')
    except Exception:
        return None  # Conflicting identities: never guess a destination.


async def _move_to_start_here(guild, channel, changed):
    """Owner wish 2026-12-16: an older COMMUNITY copy moves next to #guide.

    Permissions stay as they are (no category sync); only the parent changes.
    """
    start = _start_here(guild)
    if start is None or getattr(channel, 'category_id', None) == start.id:
        return
    guide = next((c for c in getattr(start, 'text_channels', ()) if _alias(c.name) == 'guide'), None)
    options = {'category': start, 'sync_permissions': False, 'reason': REASON}
    if guide is not None and isinstance(getattr(guide, 'position', None), int):
        options['position'] = guide.position + 1
    await channel.edit(**options)
    changed.append('[XP] Moved #xp-progression to START HERE (after #guide)')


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
    start = _start_here(guild)
    if start is not None and getattr(channel, 'category_id', None) != start.id:
        notes.append('XP & Progression: move #xp-progression to START HERE (after #guide)')
    missing, style = [], []
    for rank in RANKS:
        try:
            role = find_role(guild, rank)
        except ValueError:
            continue
        if role is None:
            missing.append(rank.name)
        elif getattr(role, 'hoist', True) is False or getattr(getattr(role, 'colour', None), 'value', 1) == 0:
            style.append(rank.name)
    if missing:
        notes.append('XP & Progression: create rank roles ' + ', '.join(missing))
    if style:
        notes.append('XP & Progression: colour and group rank roles ' + ', '.join(style))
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
    matches = [r for r in guild.roles if r.name.casefold() in names]
    if len(matches) > 1:
        raise ValueError(f'MANUAL_REVIEW: several roles are named {rank.name}. No duplicate was created.')
    return matches[0] if matches else None


async def ensure_roles(guild, changed, failed):
    """Create missing rank roles; returns {rank.key: role} for verified cosmetic roles."""
    from services.progression_role_policy import require_cosmetic_role
    result = {}
    for rank in RANKS:
        try:
            role = find_role(guild, rank)
        except ValueError as error:
            failed.append(f'[XP] {error}')
            continue
        if role is None:
            role = await guild.create_role(name=rank.label, permissions=discord.Permissions.none(),
                                           colour=discord.Colour(rank.colour), hoist=True,
                                           mentionable=False, reason=REASON)
            changed.append(f'[XP] Created rank role {rank.label}')
        try:
            require_cosmetic_role(guild, role.id)
        except (ValueError, TypeError, AttributeError) as error:
            failed.append(f'[XP] Rank role {rank.name} is not a cosmetic role ({error}). Not used as a rank.')
            continue
        db.set_setting(role_key(guild, rank), role.id)
        # Owner wish 2026-12-16: ranks are separate, coloured groups in the member list.
        # An owner-chosen colour is kept; only the default (no colour) is filled in.
        updates = {}
        if getattr(role, 'hoist', True) is False:
            updates['hoist'] = True
        colour = getattr(role, 'colour', None)
        if colour is not None and getattr(colour, 'value', 1) == 0:
            updates['colour'] = discord.Colour(rank.colour)
        if updates:
            try:
                await role.edit(**updates, reason=REASON)
                changed.append(f'[XP] {rank.name} shown as its own coloured member-list group')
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


def desired_positions(guild, roles):
    """Ranks directly below the anchor, Legend highest; None when already in place."""
    anchor = _anchor(guild)
    if anchor is None or not roles or not all(
            isinstance(getattr(r, 'position', None), int) for r in (anchor, *roles)):
        return None
    ids = {role.id for role in roles}
    others = [r for r in guild.roles if r.id not in ids and not r.is_default()]
    if not all(isinstance(getattr(r, 'position', None), int) for r in others):
        return None  # Unverifiable hierarchy: never guess positions.
    below = sorted((r for r in others if r.position < anchor.position), key=lambda r: r.position)
    # Ranks go above every other role under the anchor: Bronze first, Legend last.
    # Send the full slice below the anchor so other roles keep their relative order.
    target = len(below) + 1
    ranks = {role: target + index for index, role in enumerate(roles)}
    if all(role.position == position for role, position in ranks.items()):
        return None
    return {**{role: index + 1 for index, role in enumerate(below)}, **ranks}


async def order_roles(guild, roles, changed, failed):
    wanted = desired_positions(guild, roles)
    if not wanted:
        return
    try:
        await guild.edit_role_positions(positions=wanted, reason=REASON)
        changed.append('[XP] Ordered rank roles below Staff and above member roles')
    except discord.HTTPException:
        failed.append('[XP] Rank roles could not be ordered. Move GamerHQ above them and run repair again.')


def rank_role_status(guild):
    """Read-only health: (state, detail). Never creates or edits roles."""
    from services.progression_role_policy import require_cosmetic_role
    stored = {rank.key: db.get_setting(role_key(guild, rank)) for rank in RANKS}
    if not any(stored.values()):
        return 'INFO', 'Not set up yet. Update/Repair creates the rank roles Bronze to Legend.'
    problems = []
    for rank in RANKS:
        raw = stored[rank.key]
        try:
            require_cosmetic_role(guild, int(raw))
        except (ValueError, TypeError, AttributeError):
            problems.append(rank.name)
    if problems:
        return 'REPAIRABLE', 'Missing or unsafe: ' + ', '.join(problems) + '. GamerHQ must stay above these roles.'
    return 'PASS', f'{len(RANKS)} permissionless rank roles below GamerHQ.'


# --------------------------------------------------------------------------- config

def planned_rewards(config, roles):
    """Return (rewards, notes). Only ``rank-*`` rewards are added or corrected."""
    rewards = [dict(item) for item in (config or {}).get('rewards') or ()]
    notes = []
    by_id = {item.get('id'): item for item in rewards}
    for rank in RANKS:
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


OLD_CHAT = {'xp': 3, 'cooldownMinutes': 5, 'dailyCap': 120}
NEW_CHAT = {'xp': 2, 'cooldownMinutes': 10, 'dailyCap': 40}
# Owner wish 2026-12-21: boosting is rewarded much more (Skill default 250 XP).
OLD_BOOST_XP = 250
BOOST_XP = 2500


def planned_policy(config):
    """Owner decisions (Duy, 2026-12-16), applied only over untouched Skill defaults.

    Chat: a little XP at most every 10 minutes. Boosting: XP for every boost,
    2,500 XP instead of the Skill default 250 (owner wish 2026-12-21).
    Dailies (2026-12-17): the ``dailies`` source is added once, then left alone.
    Returns (xpSources, achievements, notes); unchanged parts are returned as-is.
    """
    sources = {key: dict(value) for key, value in ((config or {}).get('xpSources') or {}).items()}
    achievements = [dict(item) for item in (config or {}).get('achievements') or ()]
    notes = []
    chat = sources.get('chat')
    if chat and all(chat.get(key) == value for key, value in OLD_CHAT.items()):
        chat.update(NEW_CHAT)
        notes.append('[XP] Chat XP set to 2 XP at most every 10 minutes (max 40/day)')
    from services import progression_dailies
    dailies = progression_dailies.planned_source(config)
    if dailies is not None:
        sources[progression_dailies.SOURCE] = dailies
        notes.append(f'[XP] Dailies on: {progression_dailies.TASK_XP} XP per daily task plus bonus')
    for item in achievements:
        if item.get('id') == 'server-booster' and item.get('repeatable') is False:
            item['repeatable'] = True
            notes.append('[XP] Server Booster now gives XP for every boost')
        if item.get('id') == 'server-booster' and item.get('xp') == OLD_BOOST_XP:
            item['xp'] = BOOST_XP
            notes.append(f'[XP] Server Booster now gives {BOOST_XP:,} XP per boost')
    return sources, achievements, notes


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
    linked = rewards != list(config.get('rewards') or ())
    if not linked and not policy:
        return config
    draft = dict(config, rewards=rewards)
    if policy:
        draft.update(xpSources=sources, achievements=achievements)
    response = await runtime.call_management(guild_id=guild.id, skill_id='progression',
        contract_id=UPDATE_CONFIG_API, payload={'config': draft, 'expectedRevision': int(config.get('revision', 1))})
    if linked:
        changed.append('[XP] Linked rank roles Bronze … Legend to Progression levels')
    changed.extend(policy)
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
            return []  # follow_up() already lists the missing roles.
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
    if planned_policy(config)[2]:
        notes.append('XP & Progression: apply the chat and boost XP settings')
    return notes


# --------------------------------------------------------------------------- content

def _safe(value, limit=100):
    return discord.utils.escape_markdown(discord.utils.escape_mentions(str(value)))[:limit]


HIDDEN_NOTE = ('-# There are also hidden achievements to discover. '
               'We are working on more and better achievements.')
LEGEND_NOTE = ('-# There are also hidden achievements to discover. Found one? It is celebrated here, '
               'but never how. Collect every achievement for **GamerHQ Legend**.')


def hidden_note(config):
    legend = any(item.get('id') == 'gamerhq-legend' and item.get('enabled') is True
                 for item in (config or {}).get('achievements') or ())
    return LEGEND_NOTE if legend else HIDDEN_NOTE


ACHIEVEMENTS_KEY = 'xp_progression_achievements:{guild_id}'
ACHIEVEMENTS_HEADER = '# 🎖️ Achievements'
# Owner wish 2026-12-21: the catalogue grew (Progression 0.6.0+), so all visible
# achievements get their own message, grouped like the Skill's collection.
ACHIEVEMENT_GROUPS = (
    ('general', '🌟 General'),
    ('events', '📅 Events'),
    ('voice', '🎧 Voice'),
    ('community', '💬 Community'),
)


METRIC_GROUPS = {'voiceMinutes': 'voice', 'lfgParticipations': 'events', 'eventsHosted': 'events',
                 'chatMessages': 'community'}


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


def achievements_text(config):
    """Second message in #xp-progression: every visible achievement, grouped."""
    items = visible_achievements(config)
    if not items:
        return None
    parts = [ACHIEVEMENTS_HEADER, f'**{count_label(len(items))}** to unlock. Each one gives extra XP.']
    for key, title in ACHIEVEMENT_GROUPS:
        group = [item for item in items if achievement_group(item) == key]
        if group:
            parts += ['', f'## {title}'] + [achievement_line(item) for item in group]
    footer = ['', hidden_note(config)]
    text = '\n'.join(parts + footer)
    while len(text) > LIMIT and len(parts) > 2:
        parts.pop()
        if parts[-1] == '' or parts[-1].startswith('## '):
            continue
        text = '\n'.join(parts + footer)
    return text[:LIMIT]


def signal_lines(config):
    """Boosting (every boost) and achievements in general really award XP."""
    lines = []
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


def info_text(config, *, say_thanks=True):
    """The pinned explainer. Only sources with a Host adapter are promised."""
    sources = progression_board.source_lines(config)
    ladder = progression_ranks.rank_ladder(config)
    parts = [INFO_HEADER,
             'Be active in GamerHQ and you earn **XP**. XP raises your **level** (1–100), '
             'your level unlocks **ranks**, and special moments unlock **achievements**.', '',
             '## How you earn XP']
    parts += sources + signal_lines(config) or ['XP is currently paused.']
    parts += ['-# Voice counts only with at least one other member, not AFK or deafened. '
              'Daily limits keep it fair.']
    if say_thanks:
        parts += ['', '## 💌 Say Thanks',
                  'After an event, thank the people who made it fun: use **Say Thanks** on the event. '
                  'You need to have been in the event voice for about an hour; you can thank up to '
                  '2 hours after it ends. Saying thanks gives **you** a little XP, receiving thanks '
                  'unlocks private achievements.']
    if ladder:
        parts += ['', '## 🏅 Ranks'] + [f'• **{_safe(rank.name, 40)}** · Level {rank.level}' for rank in ladder]
        parts += ['-# You always keep only your highest rank role.']
    from services import progression_dailies
    if progression_dailies.enabled_in(config):
        parts += ['', '## 📅 Dailies', 'Four small tasks, new every day at midnight (Berlin time):']
        parts += [f'• {task.emoji} {task.label}' for task in progression_dailies.TASKS]
        parts += [f'Each gives **{progression_dailies.TASK_XP} XP**, all four together give '
                  f'**{progression_dailies.TASK_XP * progression_dailies.BONUS_UNITS} XP** bonus.']
    achievements = visible_achievements(config)
    if achievements:
        parts += ['', '## 🎖️ Achievements',
                  f'**{count_label(len(achievements))}** give extra XP. The full list is in the next message.']
    parts += ['', '## 📈 Your progress',
              'Use the buttons below or `/profile` → **My Progression**: level, XP, rank, next rank '
              'and achievements; **My Dailies** shows today\'s tasks. Only you can see it. '
              'There you can also join the leaderboard (opt-in).']
    return '\n'.join(parts)[:LIMIT]


async def publish_texts(guild, channel, config, changed):
    """The pinned explainer plus the achievement list, both from the live config."""
    from cogs.server import resolve_channel_placeholders
    from services.server_service import upsert_fixed_message
    content = resolve_channel_placeholders(guild, info_text(config, say_thanks=True))
    from services.progression_member_ui import XpGuideEntry
    await upsert_fixed_message(channel, setting_key=INFO_KEY.format(guild_id=guild.id), content=content, pin=True,
        view=XpGuideEntry(), recover_match=lambda m: (m.content or '').startswith(INFO_HEADER),
        allowed_mentions=discord.AllowedMentions.none())
    changed.append('[XP] Updated pinned XP guide in #xp-progression')
    listing = achievements_text(config)
    if listing:
        await upsert_fixed_message(channel, setting_key=ACHIEVEMENTS_KEY.format(guild_id=guild.id),
            content=resolve_channel_placeholders(guild, listing), pin=False,
            recover_match=lambda m: (m.content or '').startswith(ACHIEVEMENTS_HEADER),
            allowed_mentions=discord.AllowedMentions.none())
        changed.append('[XP] Updated the achievement list in #xp-progression')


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
    digest = hashlib.sha256((info_text(config) + (achievements_text(config) or '')).encode()).hexdigest()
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
        if channel is not None and config is not None:
            await publish(guild, channel, runtime, config, actor_id or guild.owner_id, changed)
    except ValueError as error:
        failed.append(f'[XP] {error}')
    except discord.HTTPException:
        failed.append('[XP] Discord refused an XP & Progression change. Check GamerHQ permissions and run repair again.')
    except Exception:
        log.warning('XP & Progression structure sync failed guild=%s', guild.id, exc_info=True)
        failed.append('[XP] XP & Progression setup failed; nothing else was changed. Run repair again.')
