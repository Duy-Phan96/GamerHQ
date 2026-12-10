"""Owner-confirmed team recruitment decisions in the existing ticket audit.

A decision is not a role grant, and ticket closure is not a decision.
No public output or new storage schema.
"""
import asyncio
import time
import logging

import discord

from database import db, tenants
from services import ticket_service as tickets
from services.managed_message_service import digest
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
ACTIONS = {
    'ACCEPTED': 'team-application-accepted',
    'DECLINED': 'team-application-declined',
    'WITHDRAWN': 'team-application-withdrawn',
}
LABELS = {
    'ACCEPTED': 'Accepted — role review and assignment still required.',
    'DECLINED': 'Declined.',
    'WITHDRAWN': 'Withdrawn by applicant.',
    'PENDING': 'Awaiting a decision.',
}


def _decision(conn, guild_id, ticket_id):
    rows = conn.execute(
        'SELECT a.actor_id,a.action,a.created_at FROM ticket_audit a '
        'JOIN support_tickets t ON t.id=a.ticket_id WHERE t.guild_id=? AND t.id=? '
        'AND a.action IN (?,?,?)',
        (guild_id, ticket_id, *ACTIONS.values())).fetchall()
    if len(rows) > 1:
        raise ServerMessageError('Application decision history needs owner review.')
    if not rows:
        return None
    row = dict(rows[0])
    outcome = next(k for k, action in ACTIONS.items() if action == row['action'])
    return dict(outcome=outcome, actor_id=row['actor_id'], created_at=row['created_at'])


def decision(guild_id, ticket_id):
    tenants.require_guild(guild_id)
    with db.connect() as conn:
        return _decision(conn, guild_id, ticket_id)


def status(item):
    record = decision(item['guild_id'], item['id'])
    return LABELS[record['outcome'] if record else 'PENDING']


def _ticket(guild, ticket_id):
    tenants.require_guild(guild.id)
    item = tickets.get(ticket_id)
    if (not item or item['guild_id'] != guild.id
            or item['ticket_type'] not in tickets.TEAM_APPLICATIONS):
        raise ValueError('This team application is unavailable.')
    return item


async def _actor(guild, actor, item, outcome):
    if (outcome not in ACTIONS or actor is None or actor.guild.id != guild.id
            or actor.bot):
        raise ValueError('This team application action is unavailable.')
    current = await guild.fetch_member(actor.id)
    if current.id != actor.id or current.guild.id != guild.id or current.bot:
        raise ValueError('Current server membership is required.')
    if outcome == 'WITHDRAWN':
        if current.id != item['creator_discord_id']:
            raise ValueError('Only the applicant may withdraw their application.')
    else:
        tickets.recruitment_owner(guild, current)
        if current.id == item['creator_discord_id']:
            raise ValueError('Self-approval or self-review is not allowed.')
        if outcome == 'ACCEPTED':
            applicant = await guild.fetch_member(item['creator_discord_id'])
            if (applicant.id != item['creator_discord_id']
                    or applicant.guild.id != guild.id or applicant.bot):
                raise ValueError('Applicant is no longer an eligible server member.')
    return current


async def review(guild, actor, ticket_id, outcome):
    item = _ticket(guild, ticket_id)
    await _actor(guild, actor, item, outcome)
    if item['status'] == 'CLOSED':
        raise ValueError('The application ticket is closed; no new decision is allowed.')
    if decision(guild.id, ticket_id):
        raise ValueError('This application already has a recorded decision.')
    if db.get_setting(tickets.deletion_checkpoint(guild.id, ticket_id)):
        raise ValueError('Application retention needs owner review.')
    channel = await guild.fetch_channel(item['channel_id']) if item['channel_id'] else None
    if (channel is None or channel.guild.id != guild.id or
            channel.id != item['channel_id'] or channel.topic != tickets.marker(guild.id, ticket_id)
            or not item['opening_message_id']):
        raise ServerMessageError('Application chat identity is unverified.')
    tickets.check_private(channel, item['creator_discord_id'])
    message = await channel.fetch_message(item['opening_message_id'])
    if (message.id != item['opening_message_id'] or message.channel.id != channel.id
            or message.author.id != guild.me.id or not message.pinned
            or message.content != tickets.opening_text(item)):
        raise ServerMessageError('Application message needs private history review.')
    # The receipt binds exact saved answers without copying them into the UI.
    return dict(guild_id=guild.id, actor_id=actor.id, ticket_id=ticket_id,
                outcome=outcome, snapshot=digest(item), created=time.time())


async def confirm(guild, actor, draft, *, confirmed=False):
    tenants.require_guild(guild.id)
    if (not confirmed or draft['guild_id'] != guild.id or draft['actor_id'] != actor.id
            or time.time() - draft['created'] > 120):
        raise ValueError('Open a fresh private preview and explicitly confirm.')
    ticket_id, outcome = draft['ticket_id'], draft['outcome']
    async with tickets._ticket_locks.setdefault(ticket_id, asyncio.Lock()):
        current = await review(guild, actor, ticket_id, outcome)
        if any(current[k] != draft[k] for k in ('guild_id', 'actor_id', 'ticket_id', 'outcome', 'snapshot')):
            raise ValueError('Application changed since preview. Review it again.')
        # No await between the final owner check and durable compare/write.
        if outcome != 'WITHDRAWN':
            tickets.recruitment_owner(guild, actor)
        with db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM support_tickets WHERE guild_id=? AND id=?',
                               (guild.id, ticket_id)).fetchone()
            if row is None or digest(dict(row)) != draft['snapshot'] or _decision(conn, guild.id, ticket_id):
                raise ValueError('Application decision state changed. Review it again.')
            conn.execute('INSERT INTO ticket_audit(ticket_id,actor_id,action,created_at) VALUES(?,?,?,?)',
                         (ticket_id, actor.id, ACTIONS[outcome], int(time.time())))
        # The existing private ticket recovery path renders the durable decision.
        # An uncertain delivery must not cause another decision or a new chat.
        synced = True
        try:
            await tickets.publish(guild, tickets.get(ticket_id))
        except (discord.HTTPException, TimeoutError, ServerMessageError):
            synced = False
            log.warning('Private application decision delivery pending guild=%s ticket=%s',
                        guild.id, ticket_id)
        return dict(outcome=outcome, synced=synced)
