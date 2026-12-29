"""Explicit bot identities and cosmetic groups; no blanket private-channel grants."""
import asyncio
import time
import discord
from database import db
from services.onboarding_service import alias, is_staff
from services.server_service import ServerMessageError
from services.music_bot_service import role_key as music_key, DENIED_RIGHTS

GROUPS = {'music': ('🎵 Music Bots', ('jockie', 'pancake')),
          'gaming': ('🤖 Gaming Bots', ('instant-gaming', 'dealgecko'))}
CONFIG = {'jockie': 'JOCKIE_MUSIC_BOT_ID', 'pancake': 'PANCAKE_BOT_ID',
          'instant-gaming': 'INSTANT_GAMING_BOT_ID', 'dealgecko': 'DEALGECKO_BOT_ID',
          'amazon': 'AMAZON_BOT_ID', 'awin': 'AWIN_BOT_ID'}
# Member-list colours (owner wish 2026-12-16); only set where no colour was chosen.
COLOURS = {'music': 0x1ABC9C, 'gaming': 0x607D8B, 'staff': 0xE91E63, 'moderator': 0x2ECC71,
           'server': 0x95A5A6}
# Owner wish 2026-12-17: every other bot (listing, feed and helper bots, GamerHQ
# itself) gets its own member-list group instead of the plain "Online" list.
SERVER_BOTS = '🛠️ Server Bots'
_locks = {}
LABELS = {'jockie': 'Jockie Music', 'pancake': 'Pancake', 'instant-gaming': 'Instant Gaming',
          'dealgecko': 'DealGecko', 'amazon': 'Amazon Affiliate', 'awin': 'Awin Coupons'}
_members = {}
_assigned = {}


def key(guild, group):
    return music_key(guild) if group == 'music' else f'gaming_bots_role:{guild.id}'


def member_id(guild, name):
    import config
    configured = getattr(config, CONFIG[name])
    legacy = db.get_setting(f'instant_gaming_bot:{guild.id}') if name == 'instant-gaming' else None
    # The old IG key also records the previously granted bot for revocation; it
    # must not override a later environment rotation when no UI assignment exists.
    raw = str(db.get_setting(f'bot_member:{guild.id}:{name}') or configured or legacy or '')
    return int(raw) if raw.isdigit() and int(raw) else None


def member(guild, name):
    uid = member_id(guild, name)
    result = guild.get_member(uid) if uid else None
    cached = _members.get((guild.id, uid))
    if result is None and cached and cached[0] is guild and cached[1] > time.monotonic():
        result = cached[2]
    return result if result and result.bot and result != guild.me else None


def remember_member(guild, result):
    """Retain a verified exact-member lookup until the gateway cache catches up."""
    if len(_members) >= 256:
        _members.clear()
    _members[(guild.id, result.id)] = (guild, time.monotonic() + 60, result)


async def fetch_member(guild, name):
    """Repair-only fallback; cache positive/negative results briefly, never fetch in health."""
    result = member(guild, name)
    uid = member_id(guild, name)
    if result or not uid:
        return result
    cached = _members.get((guild.id, uid))
    if cached and cached[0] is guild and cached[1] > time.monotonic():
        return None
    fetch = getattr(guild, 'fetch_member', None)
    if not callable(fetch):
        return None
    try:
        result = await fetch(uid)
    except discord.NotFound:
        result = None
    except discord.HTTPException:
        raise ServerMessageError(f'{LABELS[name]} member lookup failed; check bot access and retry Repair.') from None
    if result is not None and (result.id != uid or not result.bot or result == guild.me):
        result = None
    if len(_members) >= 256:
        _members.clear()
    _members[(guild.id, uid)] = (guild, time.monotonic() + 60, result)
    return result


def assigned(guild, bot, role):
    return role in bot.roles or _assigned.get((id(guild), bot.id, role.id), 0) > time.monotonic()


def resolve(guild, group):
    raw = db.get_setting(key(guild, group))
    if raw:
        result = guild.get_role(int(raw)) if raw.isdigit() else None
        if result:
            return result
    matches = [r for r in guild.roles if alias(r.name) == group + '-bots']
    if len(matches) > 1:
        raise ServerMessageError(f'Ambiguous {group} bot roles; review before repair.')
    return matches[0] if matches else None


def safe(role):
    return not role.is_default() and not role.managed and not any(getattr(role.permissions, p) for p in DENIED_RIGHTS)


async def sync(guild):
    async with _locks.setdefault(guild.id, asyncio.Lock()):
        notes, resolved = [], {}
        for group, (display, names) in GROUPS.items():
            try:
                role = resolve(guild, group)
                if role is None:
                    role = await guild.create_role(name=display, permissions=discord.Permissions.none(), hoist=True,
                                                   colour=discord.Colour(COLOURS[group]),
                                                   reason='GamerHQ bot grouping; no administrative grants')
                    db.set_setting(key(guild, group), role.id)
                if not safe(role) or (group == 'gaming' and role.permissions.value):
                    raise ServerMessageError(f'{display} has unsafe/shared permissions; owner review required.')
                if any(not m.bot for m in getattr(role, 'members', [])):
                    raise ServerMessageError(f'{display} contains non-bot members; preserve and review manually.')
                if guild.me is None or not role < guild.me.top_role:
                    raise ServerMessageError(f'{display} is not below GamerHQ; owner must repair hierarchy.')
                db.set_setting(key(guild, group), role.id)
                resolved[group] = role
                uncoloured = getattr(getattr(role, 'colour', None), 'value', None) == 0
                if role.name != display or not role.hoist or uncoloured:
                    extra = {'colour': discord.Colour(COLOURS[group])} if uncoloured else {}
                    await role.edit(name=display, hoist=True, reason='GamerHQ bot member-list grouping', **extra)
                for name in names:
                    try:
                        bot = await fetch_member(guild, name)
                        if bot is None:
                            notes.append(f'⚠️ {LABELS[name]} not found in guild or unconfigured — role assignment skipped.')
                            continue
                        if not assigned(guild, bot, role):
                            await bot.add_roles(role, reason='GamerHQ verified bot grouping')
                            if len(_assigned) >= 256:
                                _assigned.clear()
                            _assigned[(id(guild), bot.id, role.id)] = time.monotonic() + 60
                        notes.append(f'✅ {LABELS[name]} → {display}')
                    except ServerMessageError as exc:
                        notes.append(f'⚠️ {exc}')
                    except discord.HTTPException:
                        notes.append(f'⚠️ {LABELS[name]} assignment failed; check Manage Roles and role hierarchy.')
            except ServerMessageError as exc:
                notes.append(str(exc))
            except discord.HTTPException:
                notes.append(f'⚠️ {display} could not be repaired; check Manage Roles and hierarchy.')
        # Only move our two group roles, preserving relative Staff/Admin ordering.
        staff = [r for r in guild.roles if is_staff(r) and r not in resolved.values()]
        boundaries = [r.position for r in staff] + ([guild.me.top_role.position] if guild.me else [])
        if len(resolved) == 2 and boundaries and all(isinstance(p, int) for p in boundaries):
            ceiling = min(boundaries)
            if ceiling >= 3:
                positions = {resolved['music']: ceiling - 2, resolved['gaming']: ceiling - 1}
                if any(r.position != pos for r, pos in positions.items()):
                    try:
                        await guild.edit_role_positions(positions=positions, reason='GamerHQ groups below Staff and bot hierarchy')
                    except discord.HTTPException:
                        notes.append('Bot-group ordering requires owner review.')
            else:
                notes.append('Insufficient hierarchy space below Staff; owner must position bot groups.')
        for group, role in resolved.items():
            for name in GROUPS[group][1]:
                bot = member(guild, name)
                if bot and any(r.hoist and r.position > role.position for r in bot.roles):
                    notes.append(f'⚠️ {LABELS[name]} has a higher hoisted role; review member-list grouping manually. Integration roles were preserved.')
        return notes


def server_key(guild):
    return f'server_bots_role:{guild.id}'


def server_role(guild):
    raw = db.get_setting(server_key(guild))
    role = guild.get_role(int(raw)) if raw and raw.isdigit() else None
    if role is not None:
        return role
    matches = [r for r in guild.roles if alias(r.name) == 'server-bots']
    return matches[0] if len(matches) == 1 else None


def _grouped(bot, roles):
    """Bots that already show under a hoisted role (a bot group or anything else) stay there."""
    return any(r.hoist for r in getattr(bot, 'roles', ()) if r not in roles)


def ungrouped_bots(guild):
    role = server_role(guild)
    return [m for m in getattr(guild, 'members', ()) if getattr(m, 'bot', False)
            and not _grouped(m, {role} if role else set()) and not (role and role in m.roles)]


def pending_server_bots(guild):
    """Read-only template note, or None."""
    bots = ungrouped_bots(guild)
    if not bots:
        return None
    return f'Member list: show {len(bots)} other bot(s) as "{SERVER_BOTS}"'


async def sync_server_bots(guild):
    """Cosmetic hoisted group without permissions; never touches other roles."""
    notes = []
    bots = ungrouped_bots(guild)
    role = server_role(guild)
    if not bots and role is None:
        return notes
    try:
        if role is None:
            role = await guild.create_role(name=SERVER_BOTS, permissions=discord.Permissions.none(), hoist=True,
                                           colour=discord.Colour(COLOURS['server']),
                                           reason='GamerHQ bot grouping; no permissions')
            notes.append(f'✅ Created {SERVER_BOTS}')
        db.set_setting(server_key(guild), role.id)
        if role.permissions.value or role.managed or role.is_default():
            return notes + [f'⚠️ {SERVER_BOTS} has permissions; owner review required.']
        if any(not m.bot for m in getattr(role, 'members', [])):
            return notes + [f'⚠️ {SERVER_BOTS} contains non-bot members; review manually.']
        if guild.me is None or not role < guild.me.top_role:
            return notes + [f'⚠️ {SERVER_BOTS} is not below GamerHQ; move it down in Roles.']
        if not role.hoist:
            await role.edit(hoist=True, reason='GamerHQ bot member-list grouping')
        for bot in bots:
            try:
                await bot.add_roles(role, reason='GamerHQ bot grouping')
                notes.append(f'✅ {bot.display_name} → {SERVER_BOTS}')
            except discord.HTTPException:
                notes.append(f'⚠️ {bot.display_name} could not join {SERVER_BOTS}; check role hierarchy.')
    except discord.HTTPException:
        notes.append(f'⚠️ {SERVER_BOTS} could not be set up; check Manage Roles and hierarchy.')
    return notes


def diagnostics(guild):
    rows = []
    for group, (display, names) in GROUPS.items():
        try:
            role = resolve(guild, group)
            valid = role and safe(role) and role.hoist and (group != 'gaming' or role.permissions.value == 0)
            rows.append((display, 'PASS' if valid else 'WARN', 'Grouping role checked.' if valid else 'Run owner Repair or review role permissions/hoist.'))
            for name in names:
                bot = member(guild, name)
                correct = bool(bot and role and assigned(guild, bot, role))
                rows.append((f'{LABELS[name]} → {display}', 'PASS' if correct else 'WARN',
                             'Exact user-ID membership checked.' if correct else 'Optional bot absent, uncached or missing role; run owner Repair.'))
            if role:
                staff = [r for r in guild.roles if is_staff(r) and r != role]
                if any(role.position >= r.position for r in staff):
                    rows.append((display + ' order', 'WARN', 'Group must be below every Staff/Admin role.'))
                for name in names:
                    bot = member(guild, name)
                    if not bot:
                        rows.append((name, 'WARN', f'Optional integration absent; configure {CONFIG[name]}.'))
                        continue
                    higher = [r for r in bot.roles if r.hoist and r.position > role.position]
                    if not assigned(guild, bot, role) or higher:
                        rows.append((name + ' grouping', 'WARN', 'Check group assignment/higher hoisted roles; unrelated roles were not edited.'))
                    if any(getattr(bot.guild_permissions, bit) for bit in DENIED_RIGHTS):
                        rows.append((name + ' permissions', 'WARN', 'External bot has broad permissions from other roles; owner should remove unnecessary grants.'))
                if group == 'gaming':
                    for channel in guild.channels:
                        if channel.overwrites_for(guild.default_role).view_channel is False and channel.overwrites_for(role).view_channel is True:
                            rows.append(('Gaming Bots privacy', 'WARN', 'Existing private-channel group grant requires manual review.'))
                            break
        except ServerMessageError as exc:
            rows.append((display, 'WARN', str(exc)))
    amazon = member(guild, 'amazon')
    rows.append(('Amazon Affiliate → Marketplace', 'PASS' if amazon else 'WARN',
                 'Exact user-ID assignment checked; posting rights are scoped to #amazon.'
                 if amazon else 'Optional bot absent or unconfigured; select it in /server manage → Community Features → Integrations.'))
    if member(guild, 'awin'):
        rows.append(('Awin Coupons → Marketplace', 'PASS',
                     'Exact user-ID assignment checked; posting rights are scoped to #random-coupons.'))
    # A display-name match is only a recommendation, never identity/permission authority.
    if any(getattr(m, 'bot', False) and alias(m.name) in {'carl-bot', 'carlbot'} for m in getattr(guild, 'members', [])):
        rows.append(('Carl-bot', 'WARN', 'Carl-bot still installed; no code dependency found. Review live use, then remove manually.'))
    return rows


async def hoist_team_roles(guild):
    """Show the mapped Staff and Moderator roles as their own member-list groups.

    Only the hoist flag changes; names, permissions and positions stay as they are.
    """
    from services import staff_access
    notes, roles = [], []
    staff = staff_access.mapped_role(guild)
    if staff:
        roles.append((staff, COLOURS['staff']))
    try:
        from services import team_recruitment_roles as team
        mapping = team.mapping(guild, team.MOD)
        moderator = guild.get_role(mapping['role_id']) if mapping else None
        if moderator:
            roles.append((moderator, COLOURS['moderator']))
    except Exception:
        pass
    for role, colour in roles:
        if guild.me is None or not role < guild.me.top_role:
            continue
        updates = {} if role.hoist else {'hoist': True}
        if getattr(getattr(role, 'colour', None), 'value', None) == 0:
            updates['colour'] = discord.Colour(colour)
        if not updates:
            continue
        try:
            await role.edit(**updates, reason='GamerHQ member-list grouping')
            notes.append(f'✅ {role.name} shown as its own coloured member-list group')
        except discord.HTTPException:
            notes.append(f'⚠️ {role.name} could not be shown separately; check Manage Roles and hierarchy.')
    return notes


MODERATOR_NAMES = frozenset({'moderator', 'moderators', 'mod', 'mods', 'community-moderator',
                             'community-moderators', 'community-mod', 'community-mods'})


def _moderator_role(guild):
    try:
        from services import team_recruitment_roles as team
        mapping = team.mapping(guild, team.MOD)
    except Exception:
        return None
    return guild.get_role(int(mapping['role_id'])) if mapping and str(mapping.get('role_id', '')).isdigit() else None


def moderator_duplicates(guild):
    """Other plain moderator roles next to the bot's mapped Moderator role."""
    mapped = _moderator_role(guild)
    if mapped is None:
        return None, []
    return mapped, [r for r in guild.roles if r != mapped and not r.managed and not r.is_default()
                    and alias(r.name) in MODERATOR_NAMES]


def pending_moderator_merge(guild):
    mapped, duplicates = moderator_duplicates(guild)
    if not duplicates:
        return None
    names = ', '.join(r.name for r in duplicates)
    return (f'Moderator: merge {names} into {mapped.name} (members and channel access move over, '
            f'the duplicate role is deleted, the role is named {duplicates[0].name})')


async def merge_moderators(guild, *, only=None):
    """Owner wish 2026-12-17: one Moderator role. Never widens permissions.

    ``only`` limits the merge to the role IDs the owner selected in Cleanup Roles.
    """
    mapped, duplicates = moderator_duplicates(guild)
    if only is not None:
        duplicates = [r for r in duplicates if r.id in only]
    notes = []
    if not duplicates:
        return notes
    if guild.me is None:
        return ['⚠️ Moderator merge needs the bot identity; nothing changed.']
    new_name = duplicates[0].name
    for duplicate in duplicates:
        if not (duplicate < guild.me.top_role and mapped < guild.me.top_role):
            notes.append(f'⚠️ {duplicate.name} is above GamerHQ; merge it manually.')
            continue
        from services import team_recruitment_roles as team
        extra = duplicate.permissions.value & ~mapped.permissions.value
        if extra & ~team.allowed_mask(team.MOD):
            notes.append(f'⚠️ {duplicate.name} has permissions beyond moderation; merge it manually.')
            continue
        try:
            if extra:  # only reviewed moderator bits (Manage Messages/Threads, Timeout)
                await mapped.edit(permissions=discord.Permissions(mapped.permissions.value | extra),
                                  reason='GamerHQ moderator role merge')
            for member in list(getattr(duplicate, 'members', ())):
                if mapped not in member.roles:
                    await member.add_roles(mapped, reason='GamerHQ moderator role merge')
            for channel in list(getattr(guild, 'channels', ())):
                overwrite = channel.overwrites.get(duplicate) if hasattr(channel, 'overwrites') else None
                if overwrite is not None and mapped not in channel.overwrites:
                    await channel.set_permissions(mapped, overwrite=overwrite,
                                                  reason='GamerHQ moderator role merge')
            await duplicate.delete(reason='GamerHQ moderator role merge (owner wish)')
            notes.append(f'✅ Merged {duplicate.name} into {mapped.name}')
        except discord.HTTPException:
            notes.append(f'⚠️ {duplicate.name} could not be merged completely; check Manage Roles and review it.')
            return notes
    if mapped.name != new_name and all(n.startswith('✅') for n in notes):
        try:
            await mapped.edit(name=new_name, reason='GamerHQ moderator role merge')
            notes.append(f'✅ Moderator role renamed to {new_name}')
        except discord.HTTPException:
            notes.append('⚠️ Moderator role could not be renamed; rename it in Roles.')
    return notes
