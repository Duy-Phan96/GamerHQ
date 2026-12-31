"""Join as a Streamer: the channel link gives the Streamer role at once (owner 2026-12-31).

No review first. The team gets a message with the link and can take the role away again;
after that the member needs the team to come back. The same step is used by Update Profile,
#applications and the website. The on/off switch is the one of the Streamer position
(``/applications configure``), and so is the reviewed role.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

import discord

from database import db, tenants
from services import streamer_area as area, team_recruitment_roles as roles, ticket_service as tickets
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
JOINED, ALREADY = 'joined', 'already'
PAUSED = 'Joining as a streamer is paused right now. Please try again later.'
REMOVED = 'The team removed your Streamer role. Please open a ticket in need-support if you want to talk about it.'
_locks: dict[tuple[int, int], asyncio.Lock] = {}


class Paused(ValueError):
    """The owner closed the Streamer position."""


class Removed(ValueError):
    """The team took the role away; only the team opens the door again."""


def key(guild_id, member_id):
    return f'streamer_join:{guild_id}:{member_id}'


def notice_key(guild_id, message_id):
    return f'streamer_join_notice:{guild_id}:{message_id}'


def record(guild_id, member_id):
    return json.loads(db.get_setting(key(guild_id, member_id)) or '{}')


def _save(guild_id, member_id, **values):
    data = {**record(guild_id, member_id), **values}
    db.set_setting(key(guild_id, member_id), json.dumps(data, sort_keys=True))
    return data


def is_open(guild):
    return tickets.recruitment_enabled(guild, area.STREAMER)


def check(guild, member):
    """Why this member cannot join right now, before the form opens."""
    tenants.require_guild(guild.id)
    if member.bot or member.guild.id != guild.id:
        raise ValueError('Bots cannot join as a streamer.')
    if record(guild.id, member.id).get('removed'):
        raise Removed(REMOVED)
    if not is_open(guild):
        raise Paused(PAUSED)


async def _reviewed_role(guild):
    """The role the owner linked to the position, only while its rights are still the reviewed ones."""
    bound = roles.mapping(guild, area.STREAMER)
    if not bound:
        raise ServerMessageError('The Streamer role is not linked. Run /applications configure for Streamer.')
    role, signature = await roles.inspect_role(guild, area.STREAMER, bound['role_id'])
    if signature != bound:
        raise ServerMessageError('The Streamer role changed. Review it with /applications configure.')
    return role


async def join(guild, member, link):
    """Give the role and prefill the Streamer Card. Returns ``joined`` or ``already``."""
    link = area.validate_link(link)
    async with _locks.setdefault((guild.id, member.id), asyncio.Lock()):
        member = await guild.fetch_member(member.id)
        if area.is_streamer(member):
            return ALREADY
        check(guild, member)
        role = await _reviewed_role(guild)
        await member.add_roles(role, reason='GamerHQ Join as a Streamer')
        member = await guild.fetch_member(member.id)
        if not roles.holds(member, role.id):
            raise ServerMessageError('The Streamer role was not given. Check the bot role order.')
        _save(guild.id, member.id, link=link, at=int(time.time()))
        try:
            await _prefill(guild, member, link)
        except Exception as error:  # The role counts; the link can be typed again in the setup.
            log.warning('Streamer link not saved guild=%s (%s)', guild.id, type(error).__name__)
        try:
            await _tell_team(guild, member, link)
        except (discord.HTTPException, ServerMessageError) as error:
            log.warning('Team not told about a new streamer guild=%s member=%s (%s)', guild.id, member.id,
                        type(error).__name__)
    return JOINED


async def _prefill(guild, member, link):
    from services.streamer_profile import platform_of
    platform = platform_of(link)

    def change(data):
        data['links'].setdefault(platform, link)
    await area.change_card(guild, member, change)


def notice_text(member_id, data):
    text = f'# 🎥 New streamer\n<@{member_id}> joined as a streamer and has the Streamer role now.\n**Channel:** {data["link"]}'
    if data.get('removed'):
        text += f'\n\n❌ <@{data["removed"]}> removed the role. They cannot join again until you press **Allow Again**.'
    return text


async def _tell_team(guild, member, link):
    from cogs.streamer_join import NoticeView
    from cogs.suggestions import inbox
    message = await inbox(guild).send(content=notice_text(member.id, {'link': link}), view=NoticeView(removed=False),
                                      suppress_embeds=True, allowed_mentions=discord.AllowedMentions.none())
    db.set_setting(notice_key(guild.id, message.id), str(member.id))


async def decide(guild, actor, message_id, remove):
    """The team takes the role away, or lets the member join again. Returns the new notice text."""
    tenants.require_guild(guild.id)
    from cogs.suggestions import staff_member
    if not staff_member(actor):
        raise PermissionError('Staff only.')
    raw = db.get_setting(notice_key(guild.id, message_id))
    if not raw or not raw.isdecimal():
        raise ValueError('This message has no streamer any more.')
    member_id = int(raw)
    async with _locks.setdefault((guild.id, member_id), asyncio.Lock()):
        if remove:
            try:
                member = await guild.fetch_member(member_id)
            except discord.NotFound:
                member = None  # Already gone; the block still counts for a return.
            role = area.role(guild)
            if member is not None and role is not None and roles.holds(member, role.id):
                await member.remove_roles(role, reason=f'GamerHQ team decision by {actor.id}')
        data = _save(guild.id, member_id, removed=actor.id if remove else None)
        log.warning('Streamer role %s guild=%s member=%s actor=%s', 'removed' if remove else 'allowed again',
                    guild.id, member_id, actor.id)
        return notice_text(member_id, data)
