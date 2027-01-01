"""Own invite link per streamer (owner 2026-12-28): see which streamers bring members who stay.

Off until an administrator turns it on in ``/streamer-invites``. Discord does not tell a bot
which link a new member used, but it counts the uses of every invite. After a join the bot
compares the counters of the streamer links with the last known ones.

What is stored, per link: totals per calendar week and, for at most seven days, the member IDs
that still have to be checked. An ID is deleted when the member leaves, after seven days, or
when the feature is turned off. The overview is for staff and shows numbers only.

Every member can have such a link for friends, with its own switch: ``services/friend_invites.py``.
Both kinds share this store, because one join has to be matched against all links at once. An
entry names the owner of the link in ``streamer``, and a friend link also has ``"kind": "friend"``.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import discord

from database import db
from services import streamer_area as area
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
MIN_ACCOUNT_SECONDS = 30 * 24 * 3600  # Friend links only: younger Discord accounts do not count.
STAY_SECONDS = 7 * 24 * 3600
RETRY_SECONDS = 2
COUNTS = ('joined', 'stayed', 'left', 'unknown')
TOO_MANY_INVITES = 30016  # Discord's answer once a server has 1,000 invites.
FULL = 'There is no room for another invite link right now. Please tell the team.'
BERLIN = ZoneInfo('Europe/Berlin')
STREAMER, FRIEND = 'streamer', 'friend'
_locks: dict[int, asyncio.Lock] = {}


class LinksFull(ServerMessageError):
    """The server cannot hold another invite link."""


def lock(guild_id):
    return _locks.setdefault(guild_id, asyncio.Lock())


def enabled_key(guild, kind=STREAMER):
    return f'{kind}_invites_enabled:{guild.id}'


def data_key(guild):
    return f'streamer_invites:{guild.id}'


def is_enabled(guild, kind=STREAMER):
    return db.get_setting(enabled_key(guild, kind)) == '1'


def kind_of(entry):
    return entry.get('kind', STREAMER)


def _counting(guild, data):
    """The links whose switch is on."""
    on = [kind for kind in (STREAMER, FRIEND) if is_enabled(guild, kind)]
    return {code: entry for code, entry in data.items() if kind_of(entry) in on}


def load(guild):
    raw = db.get_setting(data_key(guild))
    return json.loads(raw) if raw else {}


def _save(guild, data):
    db.set_setting(data_key(guild), json.dumps(data))


def week(timestamp):
    year, number, _ = datetime.fromtimestamp(timestamp, BERLIN).isocalendar()
    return f'{year}-W{number:02d}'


def _count(entry, joined_at, name, amount=1):
    """Every result belongs to the week in which the member joined."""
    row = entry['weeks'].setdefault(week(joined_at), {})
    row[name] = row.get(name, 0) + amount


def _new_uses(entry, uses):
    return max(0, uses - entry['counted'])


async def _uses(guild):
    return {invite.code: invite.uses or 0 for invite in await guild.invites()}


def _missed(data, uses, now):
    """Uses nobody was matched to, for example while the bot was offline: count them, without a result."""
    changed = False
    for code, entry in data.items():
        if new := _new_uses(entry, uses.get(code, 0)):
            entry['counted'] += new
            _count(entry, now, 'joined', new)
            _count(entry, now, 'unknown', new)
            changed = True
    return changed


async def set_enabled(guild, value, now, kind=STREAMER):
    async with lock(guild.id):
        data = load(guild)
        own = {code: entry for code, entry in data.items() if kind_of(entry) == kind}
        if value and not is_enabled(guild, kind):
            uses = await _uses(guild)
            for code, entry in own.items():
                entry['counted'] = uses.get(code, entry['counted'])  # Nothing is counted while it is off.
        if not value:
            for entry in own.values():
                for joined_at in entry['waiting'].values():
                    _count(entry, joined_at, 'unknown')
                entry['waiting'] = {}
        _save(guild, data)
        db.set_setting(enabled_key(guild, kind), '1' if value else '0')


def destination(guild):
    """The public channel a new member lands in: rules first, then the guide."""
    from services.community_structure_service import core_channel
    from services.welcome_post import everyone_can_view
    found = [guild.rules_channel]
    for name in ('rules', 'guide', 'welcome'):
        try:
            found.append(core_channel(guild, name))
        except (ServerMessageError, ValueError):
            continue
    for channel in found:
        if (channel is not None and everyone_can_view(guild, channel)
                and channel.permissions_for(guild.me).create_instant_invite):
            return channel
    return None


async def link_for(guild, member, now, kind=STREAMER, *, limit=None):
    """The member's own permanent link; a link deleted in Discord is replaced.

    ``limit``: no new link once the server has this many invites, whoever made them.
    """
    async with lock(guild.id):
        data = load(guild)
        uses = await _uses(guild)
        for code, entry in data.items():
            if entry['streamer'] == member.id and kind_of(entry) == kind and code in uses:
                return f'https://discord.gg/{code}'
        if limit is not None and len(uses) >= limit:
            raise LinksFull(FULL)
        channel = destination(guild)
        if channel is None:
            raise ServerMessageError('GamerHQ cannot create an invite right now. Please tell the team.')
        try:
            invite = await channel.create_invite(max_age=0, max_uses=0, unique=True,
                                                 reason=f'GamerHQ invite link of a {kind if kind == STREAMER else "member"}')
        except discord.HTTPException as error:
            if error.code == TOO_MANY_INVITES:
                raise LinksFull(FULL) from error
            raise
        data[invite.code] = {'streamer': member.id, 'created': int(now), 'counted': 0, 'weeks': {}, 'waiting': {},
                             **({} if kind == STREAMER else {'kind': kind})}
        _save(guild, data)
        return f'https://discord.gg/{invite.code}'


async def on_join(member, now):
    guild = member.guild
    if member.bot or not _counting(guild, load(guild)):
        return False
    async with lock(guild.id):
        data = load(guild)
        links = _counting(guild, data)
        for attempt in range(2):
            uses = await _uses(guild)
            code = next((c for c, entry in links.items() if _new_uses(entry, uses.get(c, 0))), None)
            if code or attempt:
                break
            await asyncio.sleep(RETRY_SECONDS)  # Discord may raise the counter shortly after the join.
        if code is None:
            return False
        entry = data[code]
        entry['counted'] += 1  # One per join: a second new member has their own event.
        counts = not member.flags.did_rejoin
        if kind_of(entry) == FRIEND and now - member.created_at.timestamp() < MIN_ACCOUNT_SECONDS:
            counts = False  # Against second accounts made for the achievement.
        if counts:
            _count(entry, now, 'joined')
            entry['waiting'][str(member.id)] = int(now)
        _save(guild, data)
        return counts


async def on_leave(guild, member_id):
    async with lock(guild.id):
        data = load(guild)
        found = [entry for entry in data.values() if str(member_id) in entry['waiting']]
        for entry in found:
            _count(entry, entry['waiting'].pop(str(member_id)), 'left')
        if found:
            _save(guild, data)
        return bool(found)


async def _is_member(guild, member_id):
    if guild.get_member(member_id) is not None:
        return True
    try:
        await guild.fetch_member(member_id)
        return True
    except discord.NotFound:
        return False


async def settle(guild, now):
    """Hourly: finish everybody whose seven days are over, and those who left while the bot was offline."""
    if not _counting(guild, load(guild)):
        return
    async with lock(guild.id):
        data = load(guild)
        links, uses = _counting(guild, data), await _uses(guild)
        changed = _missed(links, uses, now)
        for code, entry in links.items():
            if kind_of(entry) == FRIEND and code not in uses and not entry.get('gone'):
                entry['gone'] = changed = True  # Deleted in Discord: the member can get a new one.
            for member_id, joined_at in list(entry['waiting'].items()):
                here = await _is_member(guild, int(member_id))
                if here and now - joined_at < STAY_SECONDS:
                    continue
                del entry['waiting'][member_id]
                _count(entry, joined_at, 'stayed' if here else 'left')
                changed = True
        if changed:
            _save(guild, data)


def totals(guild, only_week=None, kind=STREAMER):
    """{owner id: counts}; the streamer numbers also feed the weekly team report."""
    result = {}
    for entry in load(guild).values():
        if kind_of(entry) != kind:
            continue
        row = result.setdefault(entry['streamer'], dict.fromkeys((*COUNTS, 'waiting'), 0))
        for name, counts in entry['weeks'].items():
            if only_week in (None, name):
                for key in COUNTS:
                    row[key] += counts.get(key, 0)
        row['waiting'] += sum(only_week in (None, week(at)) for at in entry['waiting'].values())
    return result


def overview(guild):
    lines = ['# 🔗 Streamer invite links',
             'How many new members came through each link, and how many of them are still here after 7 days.', '']
    rows = sorted(totals(guild).items(), key=lambda item: -item[1]['joined'])
    for streamer_id, row in rows:
        line = f"<@{streamer_id}>: **{row['joined']}** joined · {row['stayed']} still here after 7 days · {row['left']} left"
        if row['waiting']:
            line += f" · {row['waiting']} in their first 7 days"
        if row['unknown']:
            line += f" · {row['unknown']} not followed up"
        if len('\n'.join(lines)) + len(line) > 1700:
            lines.append('… more streamers are not shown.')
            break
        lines.append(line)
    if not rows:
        lines.append('No streamer has a link yet. Streamers get theirs with **My Invite Link** in '
                     + area._at(guild, area.GUIDE) + '.' if is_enabled(guild) else 'No links yet.')
    if not is_enabled(guild):
        lines.append('\n**Off.** Turning it on adds the button **My Invite Link** to the streamer guide. GamerHQ then '
                     'keeps the ID of a member who joined through such a link for up to 7 days, to see who stays.')
    return '\n'.join(lines)


async def open_link(interaction, now):
    guild = interaction.guild
    if guild is None or not area.is_streamer(interaction.user):
        text = 'Invite links are for members with the Streamer role.'
    elif not is_enabled(guild):
        text = 'Invite links are not open yet.'
    else:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            link = await link_for(guild, interaction.user, now)
            text = (f'🔗 **Your GamerHQ invite link**\n{link}\n\nUse it in your stream, bio or panels. It never '
                    'expires. The team sees how many members joined through it, never who.')
        except ServerMessageError as error:
            text = str(error)
        except discord.HTTPException:
            log.warning('Streamer invite link failed guild=%s', guild.id)
            text = 'Discord did not create the link. Please try again in a moment.'
        return await interaction.followup.send(text, ephemeral=True)
    await interaction.response.send_message(text, ephemeral=True)
