"""Own invite link per streamer (owner 2026-12-28): see which streamers bring members who stay.

Off until an administrator turns it on in ``/streamer-invites``. Discord does not tell a bot
which link a new member used, but it counts the uses of every invite. After a join the bot
compares the counters of the streamer links with the last known ones.

What is stored, per link: totals per calendar week and, for at most seven days, the member IDs
that still have to be checked. An ID is deleted when the member leaves, after seven days, or
when the feature is turned off. The overview is for staff and shows numbers only.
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
STAY_SECONDS = 7 * 24 * 3600
RETRY_SECONDS = 2
COUNTS = ('joined', 'stayed', 'left', 'unknown')
BERLIN = ZoneInfo('Europe/Berlin')
_locks: dict[int, asyncio.Lock] = {}


def lock(guild_id):
    return _locks.setdefault(guild_id, asyncio.Lock())


def enabled_key(guild):
    return f'streamer_invites_enabled:{guild.id}'


def data_key(guild):
    return f'streamer_invites:{guild.id}'


def is_enabled(guild):
    return db.get_setting(enabled_key(guild)) == '1'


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


async def set_enabled(guild, value, now):
    async with lock(guild.id):
        data = load(guild)
        if value and not is_enabled(guild):
            uses = await _uses(guild)
            for code, entry in data.items():
                entry['counted'] = uses.get(code, entry['counted'])  # Nothing is counted while it is off.
        if not value:
            for entry in data.values():
                for joined_at in entry['waiting'].values():
                    _count(entry, joined_at, 'unknown')
                entry['waiting'] = {}
        _save(guild, data)
        db.set_setting(enabled_key(guild), '1' if value else '0')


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


async def link_for(guild, member, now):
    """The member's own permanent link; a link deleted in Discord is replaced."""
    async with lock(guild.id):
        data = load(guild)
        uses = await _uses(guild)
        for code, entry in data.items():
            if entry['streamer'] == member.id and code in uses:
                return f'https://discord.gg/{code}'
        channel = destination(guild)
        if channel is None:
            raise ServerMessageError('GamerHQ cannot create an invite right now. Please tell the team.')
        invite = await channel.create_invite(max_age=0, max_uses=0, unique=True,
                                             reason='GamerHQ invite link of a streamer')
        data[invite.code] = {'streamer': member.id, 'created': int(now), 'counted': 0, 'weeks': {}, 'waiting': {}}
        _save(guild, data)
        return f'https://discord.gg/{invite.code}'


async def on_join(member, now):
    guild = member.guild
    if member.bot or not is_enabled(guild) or not load(guild):
        return False
    async with lock(guild.id):
        data = load(guild)
        for attempt in range(2):
            uses = await _uses(guild)
            code = next((c for c, entry in data.items() if _new_uses(entry, uses.get(c, 0))), None)
            if code or attempt:
                break
            await asyncio.sleep(RETRY_SECONDS)  # Discord may raise the counter shortly after the join.
        if code is None:
            return False
        entry = data[code]
        entry['counted'] += 1  # One per join: a second new member has their own event.
        returning = member.flags.did_rejoin
        if not returning:
            _count(entry, now, 'joined')
            entry['waiting'][str(member.id)] = int(now)
        _save(guild, data)
        return not returning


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
    if not is_enabled(guild) or not load(guild):
        return
    async with lock(guild.id):
        data = load(guild)
        changed = _missed(data, await _uses(guild), now)
        for entry in data.values():
            for member_id, joined_at in list(entry['waiting'].items()):
                here = await _is_member(guild, int(member_id))
                if here and now - joined_at < STAY_SECONDS:
                    continue
                del entry['waiting'][member_id]
                _count(entry, joined_at, 'stayed' if here else 'left')
                changed = True
        if changed:
            _save(guild, data)


def totals(guild, only_week=None):
    """{streamer id: counts}; the same numbers feed the weekly team report later."""
    result = {}
    for entry in load(guild).values():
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
