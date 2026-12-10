"""Private team recruitment decisions and reviewed, durable role effects."""
import asyncio
import time
import logging
import json

import discord

from database import db, tenants
from services import ticket_service as tickets, team_recruitment_roles as roles
from services.managed_message_service import digest
from services.server_service import ServerMessageError

log = logging.getLogger(__name__)
ACTIONS = {
    'ACCEPTED': 'team-application-accepted',
    'DECLINED': 'team-application-declined',
    'WITHDRAWN': 'team-application-withdrawn',
}
LABELS = {
    'ACCEPTED': 'Accepted — team role assigned.',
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


def decline_key(guild_id, ticket_id):
    return f'team_decline:{guild_id}:{ticket_id}'


def decline_record(item):
    raw = db.get_setting(decline_key(item['guild_id'], item['id']))
    return json.loads(raw) if raw else None


def status(item):
    record = decision(item['guild_id'], item['id'])
    if not record and roles.effect(item):
        return 'Role assignment pending verification. Staff can review Accept again; no duplicate grant.'
    if record and record['outcome'] == 'DECLINED':
        declined = decline_record(item)
        if not declined:
            raise ServerMessageError('Decline record needs private review.')
        note = discord.utils.escape_markdown(discord.utils.escape_mentions(declined['note']))
        return LABELS['DECLINED'] + '\n**Message from the team:** ' + note + (
            '\nThis ticket closes 24 hours after delivery.' if item['status'] != 'CLOSED' else '')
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
        if current.id != guild.owner_id and not current.guild_permissions.administrator:
            raise ValueError('Only the server owner or an administrator can decide applications.')
        if current.id == item['creator_discord_id']:
            raise ValueError('Self-approval or self-review is not allowed.')
        if outcome == 'ACCEPTED':
            applicant = await guild.fetch_member(item['creator_discord_id'])
            if (applicant.id != item['creator_discord_id']
                    or applicant.guild.id != guild.id or applicant.bot):
                raise ValueError('Applicant is no longer an eligible server member.')
    return current


async def verified_message(guild, item):
    ticket_id = item['id']
    channel = await guild.fetch_channel(item['channel_id']) if item['channel_id'] else None
    if (channel is None or channel.guild.id != guild.id or
            channel.id != item['channel_id'] or channel.topic != tickets.marker(guild.id, ticket_id)
            or not item['opening_message_id']):
        raise ServerMessageError('Application chat identity is unverified.')
    tickets.check_private(channel, item['creator_discord_id'])
    message = await channel.fetch_message(item['opening_message_id'])
    if (message.id != item['opening_message_id'] or message.channel.id != channel.id
            or message.author.id != guild.me.id or not message.pinned
            or message.type != discord.MessageType.default or message.embeds or message.attachments
            or not message.content.startswith(tickets.ticket_title(item) + '\n')):
        raise ServerMessageError('Application message needs private history review.')
    return channel, message


async def review(guild, actor, ticket_id, outcome):
    item = _ticket(guild, ticket_id)
    await _actor(guild, actor, item, outcome)
    if item['status'] == 'CLOSED':
        raise ValueError('The application ticket is closed; no new decision is allowed.')
    if decision(guild.id, ticket_id):
        raise ValueError('This application already has a recorded decision.')
    if db.get_setting(tickets.deletion_checkpoint(guild.id, ticket_id)):
        raise ValueError('Application retention needs owner review.')
    _, message = await verified_message(guild, item)
    pending = roles.effect(item)
    if pending and outcome != 'ACCEPTED':
        raise ValueError('Role assignment is pending verification; no other decision is allowed.')
    expected_text = tickets.opening_text(item)
    prior_text = expected_text.replace('Role assignment pending verification. Staff can review Accept again; no duplicate grant.',
                                       LABELS['PENDING'], 1) if pending else expected_text
    if message.content not in (expected_text, prior_text):
        raise ServerMessageError('Application message needs private history review.')
    role_signature = None
    if outcome == 'ACCEPTED':
        role, role_signature = await roles.verified_role(guild, item)
        member = await roles.applicant(guild, item)
        if pending and (pending['role'] != role_signature or pending['snapshot'] != digest(item)
                        or not roles.holds(member, role.id)):
            raise ServerMessageError('Earlier role assignment is unresolved; owner review required. No second grant.')
    return dict(guild_id=guild.id, actor_id=actor.id, ticket_id=ticket_id,
                outcome=outcome, snapshot=digest(item), role=role_signature,
                pending=pending, created=time.time())


def modal_preview(guild, actor, item, message, *, outcome=None):
    """Fast local envelope gate; submit rechecks fresh Discord state before writing."""
    item = _ticket(guild, item['id'])
    current = guild.get_member(actor.id)
    if (not current or current.bot or actor.guild.id != guild.id
            or item['status'] == 'CLOSED' or decision(guild.id, item['id']) or roles.effect(item)):
        raise ValueError('Application is no longer available for this action.')
    if outcome is None:
        if current.id != item['creator_discord_id']:
            raise ValueError('Only the applicant may edit their application.')
    elif outcome == 'DECLINED':
        if (current.id == item['creator_discord_id'] or
                current.id != guild.owner_id and not current.guild_permissions.administrator):
            raise ValueError('Only the owner or an administrator can decline another member’s application.')
    else:
        raise ValueError('Invalid application action.')
    if (message.id != item['opening_message_id'] or message.channel.id != item['channel_id']
            or message.guild.id != guild.id or message.author.id != guild.me.id or not message.pinned
            or message.content != tickets.opening_text(item)):
        raise ServerMessageError('Use the current private application ticket.')
    tickets.check_private(message.channel, item['creator_discord_id'])
    result = dict(guild_id=guild.id, actor_id=actor.id, ticket_id=item['id'],
                  snapshot=digest(item), created=time.time())
    if outcome:
        result.update(outcome=outcome, role=None, pending=None)
    return result


async def review_edit(guild, actor, ticket_id):
    item = _ticket(guild, ticket_id)
    current = await guild.fetch_member(actor.id)
    if (actor.guild.id != guild.id or current.guild.id != guild.id or current.bot
            or current.id != actor.id or current.id != item['creator_discord_id']):
        raise ValueError('Only the applicant may edit their application.')
    if item['status'] == 'CLOSED' or decision(guild.id, ticket_id) or roles.effect(item):
        raise ValueError('This application can no longer be edited.')
    _, message = await verified_message(guild, item)
    if message.content != tickets.opening_text(item):
        raise ServerMessageError('Application message needs private history review.')
    return dict(guild_id=guild.id, actor_id=actor.id, ticket_id=ticket_id,
                snapshot=digest(item), created=time.time())


async def edit(guild, actor, draft, motivation, contribution):
    if (draft['guild_id'] != guild.id or draft['actor_id'] != actor.id
            or time.time() - draft['created'] > 240):
        raise ValueError('Open a fresh application edit.')
    tid = draft['ticket_id']
    async with tickets._ticket_locks.setdefault(tid, asyncio.Lock()):
        current = await review_edit(guild, actor, tid)
        if current['snapshot'] != draft['snapshot']:
            raise ValueError('Application changed; open a fresh edit.')
        item = _ticket(guild, tid)
        description = tickets.application_description(item['ticket_type'], motivation, contribution)
        if description == item['description']:
            return True
        with db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM support_tickets WHERE guild_id=? AND id=?',
                               (guild.id, tid)).fetchone()
            if row is None or digest(dict(row)) != draft['snapshot'] or _decision(conn, guild.id, tid):
                raise ValueError('Application changed; open a fresh edit.')
            conn.execute('UPDATE support_tickets SET description=?,updated_at=? WHERE guild_id=? AND id=?',
                         (description, int(time.time()), guild.id, tid))
            conn.execute('INSERT INTO ticket_audit(ticket_id,actor_id,action,created_at) VALUES(?,?,?,?)',
                         (tid, actor.id, 'team-application-edited', int(time.time())))
        try:
            await tickets.publish(guild, _ticket(guild, tid))
        except (discord.HTTPException, TimeoutError, ServerMessageError):
            return False
        return True


async def confirm(guild, actor, draft, *, confirmed=False, note=None):
    tenants.require_guild(guild.id)
    if (not confirmed or draft['guild_id'] != guild.id or draft['actor_id'] != actor.id
            or time.time() - draft['created'] > 120):
        raise ValueError('Open a fresh private preview and explicitly confirm.')
    ticket_id, outcome = draft['ticket_id'], draft['outcome']
    async with tickets._ticket_locks.setdefault(ticket_id, asyncio.Lock()):
        current = await review(guild, actor, ticket_id, outcome)
        if any(current[k] != draft[k] for k in ('guild_id', 'actor_id', 'ticket_id', 'outcome', 'snapshot', 'role', 'pending')):
            raise ValueError('Application changed since preview. Review it again.')
        # No await between the final cached permission check and durable compare/write.
        live_actor = guild.get_member(actor.id)
        if not live_actor or live_actor.bot or (outcome != 'WITHDRAWN' and
                live_actor.id != guild.owner_id and not live_actor.guild_permissions.administrator):
            raise ValueError('Current application authorization is required.')
        if outcome == 'ACCEPTED':
            return await accept(guild, actor, _ticket(guild, ticket_id), draft)
        if outcome == 'DECLINED':
            note = (note or '').strip()
            if not 1 <= len(note.encode('utf-16-le')) // 2 <= 180:
                raise ValueError('Write a private decline message (1–180 Discord characters).')
        with db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM support_tickets WHERE guild_id=? AND id=?',
                               (guild.id, ticket_id)).fetchone()
            if row is None or digest(dict(row)) != draft['snapshot'] or _decision(conn, guild.id, ticket_id):
                raise ValueError('Application decision state changed. Review it again.')
            conn.execute('INSERT INTO ticket_audit(ticket_id,actor_id,action,created_at) VALUES(?,?,?,?)',
                         (ticket_id, actor.id, ACTIONS[outcome], int(time.time())))
            if outcome == 'DECLINED':
                conn.execute('INSERT INTO settings(key,value) VALUES(?,?)',
                             (decline_key(guild.id, ticket_id), json.dumps({'note': note, 'due': None})))
        # The existing private ticket recovery path renders the durable decision.
        # An uncertain delivery must not cause another decision or a new chat.
        synced = True
        try:
            await tickets.publish(guild, tickets.get(ticket_id))
            if outcome == 'DECLINED':
                await mark_delivered(guild, tickets.get(ticket_id))
        except (discord.HTTPException, TimeoutError, ServerMessageError):
            synced = False
            log.warning('Private application decision delivery pending guild=%s ticket=%s',
                        guild.id, ticket_id)
        return dict(outcome=outcome, synced=synced)


async def accept(guild, actor, item, draft):
    """Persist the exact role intent before Discord; never replay an unknown grant."""
    tid = item['id']
    role, signature = await roles.verified_role(guild, item)
    member = await roles.applicant(guild, item)
    await _actor(guild, actor, item, 'ACCEPTED')
    if (signature != draft['role'] or roles.effect(item) != draft['pending']
            or roles.mapping(guild, item['ticket_type']) != signature):
        raise ValueError('Role or earlier assignment changed. Open a fresh preview.')
    pending = draft['pending']
    held = roles.holds(member, role.id)
    if pending and not held:
        raise ServerMessageError('Earlier role assignment is unresolved. No second grant.')
    if not pending:
        pending = dict(role=signature, snapshot=draft['snapshot'], actor_id=actor.id,
                       applicant_id=member.id, initially_held=held, state='PENDING')
        with db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM support_tickets WHERE guild_id=? AND id=?',
                               (guild.id, tid)).fetchone()
            if row is None or digest(dict(row)) != draft['snapshot'] or _decision(conn, guild.id, tid):
                raise ValueError('Application changed. Open a fresh preview.')
            configured = conn.execute('SELECT value FROM settings WHERE key=?',
                                      (roles.key(guild, item['ticket_type']),)).fetchone()
            if configured is None or json.loads(configured['value']) != signature:
                raise ValueError('Role configuration changed. Open a fresh preview.')
            conn.execute('INSERT INTO settings(key,value) VALUES(?,?)',
                         (roles.effect_key(guild.id, tid), json.dumps(pending)))
        if not held:
            try:
                await member.add_roles(role, reason=f'GamerHQ reviewed application #{tid}')
            except (discord.HTTPException, TimeoutError):
                # Observe below; an unknown outcome is not permission to retry.
                pass
    member = await roles.applicant(guild, item)
    if not roles.holds(member, role.id):
        raise ServerMessageError('Role assignment not verified; owner review required. No repeat grant.')
    _, checked = await roles.verified_role(guild, item)
    await _actor(guild, actor, item, 'ACCEPTED')
    if checked != signature:
        raise ServerMessageError('Role permissions changed after assignment; owner review required.')
    live_actor = guild.get_member(actor.id)
    if not live_actor or (live_actor.id != guild.owner_id and not live_actor.guild_permissions.administrator):
        raise ValueError('Current administrator authorization required.')
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM support_tickets WHERE guild_id=? AND id=?', (guild.id, tid)).fetchone()
        stored = conn.execute('SELECT value FROM settings WHERE key=?', (roles.effect_key(guild.id, tid),)).fetchone()
        if (row is None or digest(dict(row)) != draft['snapshot'] or _decision(conn, guild.id, tid)
                or stored is None or json.loads(stored['value']) != pending):
            raise ValueError('Application or role receipt changed. Owner review required.')
        conn.execute('UPDATE settings SET value=? WHERE key=?',
                     (json.dumps({**pending, 'state': 'VERIFIED', 'verified_by': actor.id}),
                      roles.effect_key(guild.id, tid)))
        conn.execute('INSERT INTO ticket_audit(ticket_id,actor_id,action,created_at) VALUES(?,?,?,?)',
                     (tid, actor.id, ACTIONS['ACCEPTED'], int(time.time())))
    try:
        await tickets.publish(guild, _ticket(guild, tid))
    except (discord.HTTPException, TimeoutError, ServerMessageError):
        return dict(outcome='ACCEPTED', synced=False)
    return dict(outcome='ACCEPTED', synced=True)


async def mark_delivered(guild, item, *, now=None):
    """Start the clock only after exact private content is observed."""
    record = decline_record(item)
    if not record or record['due'] is not None:
        return
    _, message = await verified_message(guild, item)
    if message.content != tickets.opening_text(item):
        raise ServerMessageError('Decline message delivery is not verified.')
    applicant = guild.get_member(item['creator_discord_id'])
    if applicant:
        permissions = message.channel.permissions_for(applicant)
        if not permissions.view_channel or not permissions.read_message_history:
            raise ServerMessageError('Applicant cannot read the private decline message.')
    record['due'] = int(time.time() if now is None else now) + 86400
    db.set_setting(decline_key(guild.id, item['id']), json.dumps(record))


async def close_due(guild, *, now=None):
    """Tenant-scoped ticket maintenance; no channel deletion or role effects."""
    tenants.require_guild(guild.id)
    now = int(time.time() if now is None else now)
    for item in tickets.list_tickets(guild.id):
        if item['ticket_type'] not in tickets.TEAM_APPLICATIONS:
            continue
        initial = decline_record(item)
        if not initial or (item['status'] == 'CLOSED' and initial.get('closed_synced')):
            continue
        tid = item['id']
        async with tickets._ticket_locks.setdefault(tid, asyncio.Lock()):
            item = _ticket(guild, tid)
            try:
                result = decision(guild.id, tid)
                if not result or result['outcome'] != 'DECLINED':
                    continue
                record = decline_record(item)
                if not record:
                    continue
                channel, message = await verified_message(guild, item)
                if item['status'] == 'CLOSED':
                    if not record.get('closed_synced'):
                        await tickets.publish(guild, item, channel=channel)
                        record['closed_synced'] = True
                        db.set_setting(decline_key(guild.id, tid), json.dumps(record))
                    continue
                if message.content != tickets.opening_text(item):
                    # Repaired delivery gets a new full reading period.
                    record['due'] = None
                    db.set_setting(decline_key(guild.id, tid), json.dumps(record))
                    await tickets.publish(guild, item, channel=channel)
                if record['due'] is None:
                    await mark_delivered(guild, item, now=now)
                    continue
                if now < record['due']:
                    continue
                _, message = await verified_message(guild, item)
                if message.content != tickets.opening_text(item):
                    continue
                with db.connect() as conn:
                    conn.execute('BEGIN IMMEDIATE')
                    changed = conn.execute("UPDATE support_tickets SET status='CLOSED',updated_at=?,closed_at=? "
                                           "WHERE guild_id=? AND id=? AND status!='CLOSED'",
                                           (now, now, guild.id, tid))
                    if changed.rowcount != 1:
                        continue
                    conn.execute('INSERT INTO ticket_audit(ticket_id,actor_id,action,created_at) VALUES(?,?,?,?)',
                                 (tid, None, 'team-decline-auto-closed', now))
                await tickets.publish(guild, _ticket(guild, tid), channel=channel)
                record['closed_synced'] = True
                db.set_setting(decline_key(guild.id, tid), json.dumps(record))
            except (discord.HTTPException, TimeoutError, ServerMessageError, ValueError):
                log.warning('Declined application closure needs review guild=%s ticket=%s', guild.id, tid)
