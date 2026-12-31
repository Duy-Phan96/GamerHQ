"""Private persisted support tickets; channels/history are never automatically deleted."""
from services.operation_context import measured
import asyncio
from contextlib import asynccontextmanager
import logging
import json
import re
import time
from types import SimpleNamespace

import discord
from services import channel_inventory
from database import db
from services.onboarding_service import alias, START_AREA, unique, is_staff, guide_overwrites, set_read_only
from services.server_service import ServerMessageError, upsert_fixed_message
from services.community_structure_service import resource_key
from cogs.suggestions import private_overwrites, STAFF_ALIASES
from services import staff_access
from services.discord_permissions import TICKET_WRITE, resource_issues, unsupported_overwrite_bits, role_below_host
from database import tenants

log = logging.getLogger(__name__)
ENTRY_NAME = '🆘・need-support'
CATEGORY_NAME = '🎫 SUPPORT TICKETS'
ENTRY_TEXT = ('# 🆘 Need Support?\n\nNeed help with GamerHQ?\n\n'
    'Create a private support ticket and a member of the team will help you.\n\n'
    'Use a ticket for things like:\n- bot problems\n- role or permission issues\n- LFG problems\n'
    '- voice-channel problems\n- account/server questions\n- reporting a technical issue\n\n'
    'Please do not include passwords, payment details or other sensitive information.')
TICKET_TYPES = {
    'GENERAL_SUPPORT': 'General Support',
    'EVENT_REQUEST': 'Event Request',
    'ELECTRICITY_REQUEST': 'Electricity Tariff Request',
    'HOUSEHOLD_CHECK_REQUEST': 'Haushaltscheck',
    'ENERGY_SUPPORT': 'Energy Support',
    'ENERGY_COURSE_REQUEST': 'Energy Course Request',
    'FINANCE_REQUEST': 'Finance Request',
}
TEAM_APPLICATIONS = {
    'MODERATOR_APPLICATION': ('Moderator', 'How would you help or resolve a conflict?'),
    'EVENT_MANAGER_APPLICATION': ('Event Manager', 'What kind of events would you organize?'),
    'COMMENTATOR_APPLICATION': ('Commentator', 'Which games would you like to cast?'),
    'STREAMER_APPLICATION': ('Streamer', 'Where do you stream (link) and what do you play with your community?'),
}
# Discord refuses form labels over 45 characters. The question itself separates the saved
# answers, so it stays as it is and a long one gets its own label and placeholder here.
APPLICATION_FORM = {
    'STREAMER_APPLICATION': ('Where do you stream and what do you play?',
                             'Link to your channel, and the games you play with your community'),
}
TICKET_TYPES.update({kind: label + ' Application' for kind, (label, _) in TEAM_APPLICATIONS.items()})
# First line of the one message that pings the owner about an application.
APPLICATION_PINGS = {
    'created': 'New application. Open the ticket to accept or decline it.',
    'creation incomplete': 'New application, but its private chat is not ready. Check it with `/tickets overview`.',
}
EVENT_REQUEST = 'EVENT_REQUEST'
# The existing support/offer flows use this set. Typed event requests and
# applications are independently admitted by the shared ticket writer.
ACTIVE_TICKET_TYPES = {'GENERAL_SUPPORT', 'ELECTRICITY_REQUEST'}
OPENABLE_TICKET_TYPES = ACTIVE_TICKET_TYPES | {EVENT_REQUEST} | set(TEAM_APPLICATIONS)
# Legacy types remain readable/closable, but cannot open new requests.
REQUEST_COPY = {
    'ELECTRICITY_REQUEST': ('⚡ Electricity Tariff Request',
        "Your private request has been created.\n\nTell us here:\n- your current provider and tariff (a photo of the contract or last bill is fine)\n- your yearly consumption in kWh\n- your address or meter number\n\nWe look for up to 5 better offers through our partner teleson and send them here. You decide if you want one. We earn a commission if you switch. If you prefer to talk, ask for an appointment."),
    'HOUSEHOLD_CHECK_REQUEST': ('🇩🇪 Haushaltscheck',
        'Deine private Anfrage wurde erstellt.\n\nBeschreibe hier kurz, welche Verträge oder Bereiche du prüfen lassen möchtest.'),
    'ENERGY_SUPPORT': ('⚡ Strom & Gas Support',
        'Deine private Support-Anfrage wurde erstellt.\n\nBeschreibe hier kurz, wobei du Unterstützung brauchst oder welche Fragen du hast.'),
    'ENERGY_COURSE_REQUEST': ('🎓 Kursanfrage – Strom & Gas Vertrieb',
        'Deine Anfrage wurde erstellt.\n\nHier erhältst du Zugang zum kostenlosen Kurs.'),
}
REQUEST_COPY['FINANCE_REQUEST'] = ('💶 Finanzcheck & Planung',
    'Deine private Anfrage wurde erstellt.\n\nBeschreibe hier kurz, welche Themen oder Ziele du besprechen möchtest.')
# The simple support entry has no required form. Details belong in the chat.
SUPPORT_CHAT_SUBJECT = 'General Support'
SUPPORT_CHAT_DESCRIPTION = (
    'Welcome! Tell us what you need help with in this private chat. '
    'A member of the GamerHQ team will reply here. '
    'You can add a screenshot if it helps. '
    'Please do not share passwords, payment details or other sensitive information.')
FEATURES = {'Bot','LFG','Voice','Roles','Game Areas','Other'}
_user_locks, _ticket_locks, _recovery_locks, _entry_locks = {}, {}, {}, {}
_event_access_locks = {}


def staff(member):
    return member.id == member.guild.owner_id or any(is_staff(role) for role in member.roles)


@asynccontextmanager
async def event_access_guard(guild, enabled=True):
    """Serialize event ACL writes with owner-confirmed role mapping changes."""
    if not enabled:
        yield
        return
    tenants.require_guild(guild.id)
    async with _event_access_locks.setdefault(guild.id, asyncio.Lock()):
        yield


def event_request_role(guild):
    """Only the existing owner-reviewed, permissionless Event Manager mapping."""
    from services import team_recruitment_roles as roles
    try:
        bound = roles.mapping(guild, roles.EVENT)
        if not isinstance(bound, dict) or type(bound.get('role_id')) is not int:
            return None
        role = guild.get_role(bound['role_id'])
        if (role is None or not role_below_host(role, guild.me)
                or role.permissions.value != 0 or bound.get('permissions') != 0):
            return None
        return role
    except (ValueError, KeyError, TypeError):
        return None


def entry_text(guild):
    if event_request_role(guild) is None:
        return ENTRY_TEXT
    return ENTRY_TEXT + '\n\nHave an idea for a regular game night or stream? Press Create an Event and plan it with the event team.'


def event_request_reviewer(guild, member, item):
    if (item.get('ticket_type') != EVENT_REQUEST or member is None
            or member.bot or member.guild.id != guild.id):
        return False
    role = event_request_role(guild)
    return bool(role and any(held.id == role.id for held in member.roles))


def can_review(guild, member, item):
    return staff(member) or event_request_reviewer(guild, member, item)


def event_request_overwrite(item):
    return discord.PermissionOverwrite(view_channel=True, read_message_history=True,
        send_messages=item['status'] != 'CLOSED', send_messages_in_threads=False,
        create_public_threads=False, create_private_threads=False)


def event_request_role_grant(channel, role, overwrite, *, reservation=None):
    """Recognize only the exact role grant on a typed, tenant-owned ticket.

    A reservation is supplied only by the existing reviewed creation recovery
    after checking marker uniqueness. Normal checks require a saved channel ID.
    """
    guild = channel.guild
    if not isinstance(channel, discord.TextChannel):
        return False
    current = event_request_role(guild)
    if current is None or current.id != role.id or role.permissions.value != 0:
        return False
    with db.connect() as conn:
        row = conn.execute('SELECT * FROM support_tickets WHERE guild_id=? AND channel_id=?',
                           (guild.id, channel.id)).fetchone()
    item = dict(row) if row else None
    if item is None and reservation is not None:
        saved = get(reservation['id'])
        if saved == reservation and not saved['channel_id']:
            item = saved
    return bool(item and item['ticket_type'] == EVENT_REQUEST and item['guild_id'] == guild.id
                and channel.topic == marker(guild.id, item['id'])
                and str(channel.category_id) == db.get_setting(f'managed_category:{guild.id}:support-tickets')
                and overwrite == event_request_overwrite(item))


async def revoke_event_request_role(guild, role_id):
    """Called under event_access_guard, before committing an owner-reviewed remap.

    Only revoke the previous role's grant on uniquely bound request channels.
    An uncertain create blocks the remap while the old role still exists.
    Deleted role IDs cannot grant access, even if a stale overwrite remains.
    """
    tenants.require_guild(guild.id)
    from services import team_recruitment_roles as roles
    bound = roles.mapping(guild, roles.EVENT)
    if not bound or bound['role_id'] != role_id:
        raise ValueError('Event Manager mapping changed. Review it again.')
    fresh_roles = await guild.fetch_roles()
    old = next((role for role in fresh_roles if role.id == role_id), None)
    if old is None:
        return
    async def verified_channels():
        rows = [item for item in list_tickets(guild.id) if item['ticket_type'] == EVENT_REQUEST]
        if not rows:
            return []
        category_id = db.get_setting(f'managed_category:{guild.id}:support-tickets')
        if not category_id or not category_id.isdecimal():
            raise ServerMessageError('Event request category needs owner review.')
        if any(not item['channel_id'] and item['status'] != 'CLOSED' for item in rows):
            raise ServerMessageError('Recover unresolved event request reservations before remapping.')
        inventory = await channel_inventory.fetch(guild, bound_ids=(category_id, *(r['channel_id'] for r in rows)))
        by_id = {channel.id: channel for channel in inventory}
        if (inventory.total_count > 600 or len(by_id) != len(inventory)
                or any(channel.guild.id != guild.id for channel in inventory)):
            raise ServerMessageError('Event request channel inventory is unverified.')
        category = by_id.get(int(category_id))
        if not isinstance(category, discord.CategoryChannel) or category.overwrites_for(old).view_channel is True:
            raise ServerMessageError('Event request category access needs owner review.')
        result = []
        for item in rows:
            expected = marker(guild.id, item['id'])
            matches = [channel for channel in inventory if getattr(channel, 'topic', None) == expected]
            channel = by_id.get(item['channel_id'])
            if channel is None and not matches:
                continue  # Complete fresh inventory confirms no remaining channel.
            if (len(matches) != 1 or channel is None or matches[0].id != channel.id
                    or not isinstance(channel, discord.TextChannel)
                    or str(channel.category_id) != category_id):
                raise ServerMessageError('Event request channel ownership needs review before remapping.')
            result.append((item, channel))
        return result

    # Remove rights only from the old role; do not rewrite other overwrites.
    # A failed or interrupted edit leaves the old mapping intact.
    for item, channel in await verified_channels():
        overwrite = channel.overwrites_for(old)
        if overwrite.view_channel is not True:
            continue
        if (old.permissions.value != 0 or not role_below_host(old, guild.me)
                or overwrite not in (event_request_overwrite(item),
                    event_request_overwrite({'status': 'OPEN'}), event_request_overwrite({'status': 'CLOSED'}))):
            raise ServerMessageError('Previous Event Manager grant needs owner review before remapping.')
        denied = discord.PermissionOverwrite(view_channel=False, read_message_history=False, send_messages=False)
        await channel.set_permissions(old, overwrite=denied, reason='GamerHQ reviewed Event Manager role remap')
    for _, channel in await verified_channels():
        if channel.overwrites_for(old).view_channel is True:
            raise ServerMessageError('Previous Event Manager access could not be revoked; mapping unchanged.')


REPEAT_CHOICES = ('Weekly', 'Every two weeks', 'Monthly', 'One-time')
_WEEKDAYS = (r'mon(?:day)?s?|montags?', r'tue(?:s|sday|sdays)?|dienstags?', r'wed(?:nesday|nesdays)?|mittwochs?',
             r'thu(?:r|rs|rsday|rsdays)?|donnerstags?', r'fri(?:day|days)?|freitags?',
             r'sat(?:urday|urdays)?|samstags?', r'sun(?:day|days)?|sonntags?')


def requested_weekdays(schedule):
    """Weekdays named in a request (English or German), 0 = Monday. Only a suggestion for the builder."""
    return [day for day, names in enumerate(_WEEKDAYS) if re.search(rf'\b(?:{names})\b', schedule, re.I)]


# What kind of event a member wants (owner 2026-12-31); chosen before the form opens.
EVENT_KINDS = {'Game Night': '🎮', 'Tournament': '🏆', 'Challenge': '🎯', 'Beginner Session': '🌱',
               'Party & Social': '🎉', 'Watch Party': '🍿', 'Something Else': '✨'}


def event_request_payload(game, schedule, rhythm, description, level, streamer=False, kind=None, host=False):
    """Compact bounded request, stored in the existing description column.

    ``streamer`` is only stored when true, so requests saved before the
    Streamer Hub slot flow keep their exact encoding. The same goes for ``kind``
    and ``host`` (a member from Silver, who hosts the event after the review).
    """
    values = {}
    for key, raw, maximum in (('game', game, 70), ('schedule', schedule, 100),
                               ('rhythm', rhythm, 50), ('description', description, 300)):
        value = raw.strip()
        if not 1 <= len(value.encode('utf-16-le')) // 2 <= maximum:
            raise ValueError(f'Provide {key} (1–{maximum} characters).')
        if key != 'description' and any(char in value for char in '\r\n'):
            raise ValueError(f'Provide {key} on one line.')
        values[key] = value
    values['level'] = level if type(level) is int and level >= 0 else None
    if streamer is True:
        values['streamer'] = True
    if kind is not None:
        if kind not in EVENT_KINDS:
            raise ValueError('Choose what kind of event it is.')
        values['kind'] = kind
    if host is True:
        values['host'] = True
    encoded = json.dumps(values, ensure_ascii=False, separators=(',', ':'))
    if len(encoded) > 900:
        raise ValueError('Please shorten your event request.')
    return encoded


FEATURE_CHOICES = ('twitch', 'clips')


def feature_request_payload(choices, link, note):
    """A streamer's written OK to be featured, stored like an event request (owner 2026-12-24)."""
    chosen = [choice for choice in FEATURE_CHOICES if choice in choices]
    link, note = link.strip(), note.strip()
    if not chosen or len(chosen) != len(set(choices)):
        raise ValueError('Choose what GamerHQ may do.')
    if not 1 <= len(link) <= 200 or any(char in link for char in '\r\n'):
        raise ValueError('Set up your Streamer Card first.')
    if len(note) > 300:
        raise ValueError('Please shorten your note (max. 300 characters).')
    encoded = json.dumps({'feature': chosen, 'link': link, 'note': note}, ensure_ascii=False, separators=(',', ':'))
    if len(encoded) > 900:
        raise ValueError('Please shorten your note.')
    return encoded


def feature_request_data(item):
    """The saved Get Featured request, or None for every other ticket."""
    if item['ticket_type'] != EVENT_REQUEST:
        return None
    try:
        data = json.loads(item['description'])
        return data if feature_request_payload(data['feature'], data['link'], data['note']) == item['description'] else None
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def event_request_data(description):
    """Decode a saved request; only the exact canonical encoding is accepted."""
    data = json.loads(description)
    if set(data) - {'game', 'schedule', 'rhythm', 'description', 'level', 'streamer', 'kind', 'host'}:
        raise ValueError('Invalid event request.')
    if event_request_payload(data['game'], data['schedule'], data['rhythm'], data['description'],
                             data['level'], data.get('streamer', False), data.get('kind'),
                             data.get('host', False)) != description:
        raise ValueError('Invalid event request.')
    return data


def streamer_member(guild, member):
    """Holder of the Streamer role (by stored ID, never by name)."""
    from services.streamer_area import role_id
    rid = role_id(guild)
    return bool(rid and member is not None and any(role.id == rid for role in getattr(member, 'roles', ())))


def event_request_member(guild, actor):
    if guild is None or actor is None or getattr(getattr(actor, 'guild', None), 'id', None) != guild.id:
        raise ValueError('Event requests are available to current server members.')
    tenants.require_guild(guild.id)
    member = guild.get_member(actor.id)
    if member is None or member.bot or member.guild.id != guild.id:
        raise ValueError('Event requests are available to current server members.')
    return member


async def open_event_request(guild, actor, title, game, schedule, rhythm, description, *, level=None,
                             kind=None, hosted=0):
    """``hosted`` is the number of events the member already hosts (services/rank_perks.py)."""
    from services import rank_perks
    member = event_request_member(guild, actor)
    title = title.strip()
    if not 1 <= len(title.encode('utf-16-le')) // 2 <= 80 or any(char in title for char in '\r\n'):
        raise ValueError('Provide an event title (1–80 characters, one line).')
    streamer = streamer_member(guild, member)
    limit = 0 if streamer else rank_perks.event_limit(member)
    payload = event_request_payload(game, schedule, rhythm, description, level, streamer, kind, limit > 0)
    return await open_ticket(guild, member, title, payload, 'LFG', ticket_type=EVENT_REQUEST,
                             hosting=(limit, hosted) if limit else None)


def request_event_key(guild_id, ticket_id):
    """The event the team created from this request."""
    return f'event_request_event:{guild_id}:{ticket_id}'


def _check_hosting(guild, rows, hosting):
    """A rank decides how many events a member may host or wait for at the same time."""
    from services import rank_perks
    limit, hosted = hosting
    waiting = sum(not db.get_setting(request_event_key(guild.id, row['id'])) for row in rows)
    if hosted + waiting >= limit:
        raise ValueError(f"With your rank you can host {limit} event{'' if limit == 1 else 's'} at the same time. "
                         f'Running: {hosted}, waiting for the event team: {waiting}. '
                         'Finish one first' + (', or climb to the next rank for more.' if limit < max(rank_perks.EVENTS.values()) else '.'))


async def open_feature_request(guild, actor, choices, link, note):
    """Private chat with the event team; the same access rules as an event request."""
    member = event_request_member(guild, actor)
    if not streamer_member(guild, member):
        raise ValueError('Get Featured is for members with the Streamer role.')
    return await open_ticket(guild, member, 'Get Featured', feature_request_payload(choices, link, note),
                             'LFG', ticket_type=EVENT_REQUEST)


def recruitment_key(guild, kind):
    tenants.require_guild(guild.id)
    if kind not in TEAM_APPLICATIONS:
        raise ValueError('Unknown team position.')
    return f'team_recruitment:{guild.id}:{kind}'


def recruitment_enabled(guild, kind):
    return db.get_setting(recruitment_key(guild, kind)) == '1'


def recruitment_owner(guild, actor):
    if (guild is None or actor is None or actor.guild.id != guild.id
            or actor.id != guild.owner_id or actor.bot
            or guild.get_member(actor.id) is None):
        raise ValueError('Only the current server owner can configure recruitment.')
    tenants.require_guild(guild.id)


def set_recruitment(guild, actor, kind, enabled, *, expected, confirmed=False):
    recruitment_owner(guild, actor)
    if not confirmed or type(enabled) is not bool or type(expected) is not bool:
        raise ValueError('Review and explicitly confirm recruitment settings.')
    key = recruitment_key(guild, kind)
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        current = bool(row and row['value'] == '1')
        if current != expected:
            raise ValueError('Recruitment settings changed. Open a fresh preview.')
        conn.execute('INSERT INTO settings(key,value) VALUES(?,?) '
                     'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                     (key, '1' if enabled else '0'))


def recruitment_applicant(guild, member, kind):
    if guild is None or member is None or member.guild.id != guild.id or member.bot:
        raise ValueError('Team applications are available to current server members.')
    tenants.require_guild(guild.id)
    current = guild.get_member(member.id)
    if current is None or current.guild.id != guild.id or current.bot:
        raise ValueError('Team applications are available to current server members.')
    if not recruitment_enabled(guild, kind):
        raise ValueError('Recruitment for this position is currently paused.')
    return current


def application_description(kind, motivation, contribution):
    motivation, contribution = motivation.strip(), contribution.strip()
    question = TEAM_APPLICATIONS[kind][1]
    separator = f'\n\n{question}\n'
    if (not 1 <= len(motivation.encode('utf-16-le')) // 2 <= 250
            or not 1 <= len(contribution.encode('utf-16-le')) // 2 <= 250
            or separator in motivation or separator in contribution):
        raise ValueError('Please answer both questions (1–250 Discord characters each).')
    return f'Why would you like to join the team?\n{motivation}{separator}{contribution}'


def application_answers(item):
    question = TEAM_APPLICATIONS[item['ticket_type']][1]
    prefix = 'Why would you like to join the team?\n'
    description = item['description']
    if not description.startswith(prefix):
        raise ValueError('Saved application answers need review.')
    parts = description[len(prefix):].split(f'\n\n{question}\n')
    if len(parts) != 2:
        raise ValueError('Saved application answers need review.')
    return parts


async def open_team_application(guild, member, kind, motivation, contribution):
    member = recruitment_applicant(guild, member, kind)
    description = application_description(kind, motivation, contribution)
    return await open_ticket(guild, member, TEAM_APPLICATIONS[kind][0] + ' Application',
                             description, ticket_type=kind)


def get(ticket_id):
    with db.connect() as conn:
        row = conn.execute('SELECT * FROM support_tickets WHERE id=?',(ticket_id,)).fetchone()
        return dict(row) if row else None


def list_tickets(guild_id):
    with db.connect() as conn:
        return [dict(r) for r in conn.execute('SELECT * FROM support_tickets WHERE guild_id=? ORDER BY id',(guild_id,))]


def _overview(guild, *, closed):
    """Read-only staff dashboard projection; never repairs channels or assignments."""
    rows = []
    for item in list_tickets(guild.id):
        if (item['status'] == 'CLOSED') != closed:
            continue
        channel = guild.get_channel(item['channel_id']) if item.get('channel_id') else None
        assigned = guild.get_member(item['assigned_staff_id']) if item.get('assigned_staff_id') else None
        creator = guild.get_member(item['creator_discord_id'])
        ready = bool(isinstance(channel, discord.TextChannel) and
                     channel.guild.id == guild.id and item.get('opening_message_id') and
                     channel.topic == marker(guild.id, item['id']))
        if ready:
            try:
                check_private(channel, item['creator_discord_id'])
            except ServerMessageError:
                ready = False
        rows.append({
            'id': item['id'],
            'status': item['status'],
            'ticket_type': item.get('ticket_type', 'GENERAL_SUPPORT'),
            'channel_id': channel.id if ready else None,
            'channel_ready': ready,
            'assigned_staff_id': assigned.id if assigned and can_review(guild, assigned, item) else None,
            'assigned_name': assigned.display_name if assigned and can_review(guild, assigned, item) else None,
            'creator_id': item['creator_discord_id'],
            'creator_name': creator.display_name if creator else None,
            'updated_at': item['updated_at'],
            'created_at': item['created_at'],
            'closed_at': item['closed_at'],
        })
    return rows


def active_overview(guild):
    return _overview(guild, closed=False)


def closed_overview(guild):
    return sorted(_overview(guild, closed=True),
                  key=lambda row: (row['closed_at'] or 0, row['id']), reverse=True)


def limit(guild):
    raw = db.get_setting(f'ticket_open_limit:{guild.id}')
    return max(1,min(5,int(raw))) if raw and str(raw).isdigit() else 1


def mapped(guild, name, category=False):
    key = f'managed_category:{guild.id}:{name}' if category else resource_key(guild,name)
    raw = db.get_setting(key)
    collection = guild.categories if category else guild.text_channels
    stored = guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    named = unique(collection,name)
    if stored in collection:
        if named and named.id != stored.id:
            raise ServerMessageError('Conflicting support mappings. Ask an admin to review setup.')
        return stored
    return named


def creator_has_manage_roles(guild, creator):
    # Owners/administrators already bypass channel overwrites. For a normal
    # creator, guild role grants are the upper bound for a newly made ticket.
    if creator.id == guild.owner_id:
        return False
    grants = [role.permissions for role in getattr(creator, 'roles', ())]
    if any(rights.administrator for rights in grants):
        return False
    return any(rights.manage_roles for rights in grants)


def private(guild, channel=None, creator=None, closed=False, *, parent=None, event_request=False):
    result = private_overwrites(guild,channel)
    role = staff_access.mapped_role(guild)
    if parent is not None and role and parent.overwrites_for(role).view_channel is True:
        result = {target: overwrite for target, overwrite in result.items() if not (
            target in guild.roles and is_staff(target))}
        result[role] = discord.PermissionOverwrite(view_channel=True, read_message_history=True, send_messages=True)
    if guild.me:
        result[guild.me].manage_channels = True
    if creator:
        # Discord's Create Guild Channel endpoint restricts MANAGE_ROLES
        # overwrites to administrators, even when the intent is a deny.
        # Preserve any existing explicit deny; do not grant the permission.
        prior_deny = channel is not None and channel.overwrites_for(creator).manage_roles is False
        can_deny = guild.me is not None and guild.me.guild_permissions.administrator
        restricted = creator_has_manage_roles(guild, creator) and not (prior_deny or can_deny)
        if restricted and channel is None:
            raise ServerMessageError('Ticket creator has Manage Roles. Staff must review access before creating a private ticket.')
        # If a previously ordinary creator gains Manage Roles, revoke their
        # explicit channel access rather than grant an unprotected ticket.
        result[creator] = discord.PermissionOverwrite(view_channel=not restricted,
            read_message_history=not restricted, send_messages=not closed and not restricted,
            attach_files=not closed and not restricted, embed_links=not closed and not restricted,
            send_messages_in_threads=False,create_public_threads=False,create_private_threads=False,
            manage_channels=False,manage_roles=False if prior_deny or can_deny else None,manage_messages=False)
    if event_request:
        event_role = event_request_role(guild)
        if event_role is not None:
            result[event_role] = event_request_overwrite({'status': 'CLOSED' if closed else 'OPEN'})
    return result


def creator_target(guild, item, channel):
    return guild.get_member(item['creator_discord_id']) or next((target for target in channel.overwrites if target.id==item['creator_discord_id'] and target not in guild.roles),None)


def check_private(channel, creator_id=None, *, reservation=None):
    guild = channel.guild
    if channel.overwrites_for(guild.default_role).view_channel is not False:
        raise ServerMessageError('Ticket privacy needs repair. Please contact staff.')
    for target, overwrite in channel.overwrites.items():
        if overwrite.view_channel is True and target != guild.me and target.id != creator_id and not (
                target in guild.roles and (is_staff(target) or staff_access.is_mapped(guild, target)
                    or event_request_role_grant(channel, target, overwrite, reservation=reservation))):
            raise ServerMessageError('Ticket privacy needs staff review.')


def marker(guild_id,ticket_id): return f'gamerhq:ticket:{guild_id}:{ticket_id}'


def ticket_title(item):
    kind = item.get('ticket_type', 'GENERAL_SUPPORT')
    if kind == EVENT_REQUEST:
        name = 'Get Featured' if feature_request_data(item) else 'Event Request'
        return f'# {name} · #{item["id"]:04d}'
    if kind in TEAM_APPLICATIONS:
        return f'# {TEAM_APPLICATIONS[kind][0]} Application · #{item["id"]:04d}'
    return '# ' + REQUEST_COPY[kind][0] if kind in REQUEST_COPY else f'# 🎫 Support Ticket #{item["id"]:04d}'


def opening_text(item):
    assigned = f'<@{item["assigned_staff_id"]}>' if item['assigned_staff_id'] else 'Not assigned'
    unavailable = ' (left/unavailable)' if item['creator_left'] else ''
    kind = item.get('ticket_type', 'GENERAL_SUPPORT')
    if kind == EVENT_REQUEST and (feature := feature_request_data(item)):
        escape = lambda value: discord.utils.escape_markdown(discord.utils.escape_mentions(value))
        labels = {'twitch': 'show my stream on the GamerHQ Twitch channel',
                  'clips': 'post clips of my stream on GamerHQ TikTok and YouTube'}
        return (f'{ticket_title(item)}\n\n'
                f'Opened by: <@{item["creator_discord_id"]}>{unavailable}\n'
                f'Assigned to: {assigned}\nStatus: {item["status"]}\n\n'
                '**The streamer agrees that GamerHQ may:**\n'
                + ''.join(f'- {labels[choice]}\n' for choice in feature['feature'])
                + f'\n**Channel:** {feature["link"]}\n'
                + (f'**Note:** {escape(feature["note"])}\n' if feature['note'] else '')
                + '\nAn Event Manager plans the details with you here. Nothing is shown or posted before that. '
                'Changed your mind? Write it here at any time.')
    if kind == EVENT_REQUEST:
        try:
            data = event_request_data(item['description'])
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ServerMessageError('Saved event request needs staff review.') from exc
        escape = lambda value: discord.utils.escape_markdown(discord.utils.escape_mentions(value))
        level = data['level']
        streamer = data.get('streamer') is True
        member_line = ('Member level: unavailable' if level is None else f'Member level: {level}')
        next_steps = ('An Event Manager reviews your slot here and sets it up as your recurring stream event. '
                      'You will host it and can manage it under My Events → Official Events.'
                      if streamer else
                      'An Event Manager confirms your event here. Then you host it and manage it under '
                      'My Events → Official Events.'
                      if data.get('host') is True else
                      'An Event Manager reviews your idea here and sets up the event with you.')
        return (f'{ticket_title(item)}\n\n'
                f'Opened by: <@{item["creator_discord_id"]}>{unavailable}\n'
                f'Assigned to: {assigned}\nStatus: {item["status"]}\n\n'
                + ('**Type:** 🎥 Streamer slot\n' if streamer else
                   f"**Type:** {EVENT_KINDS[data['kind']]} {data['kind']}\n" if data.get('kind') else '')
                + f'**Title:** {escape(item["subject"])}\n**Game:** {escape(data["game"])}\n'
                f'**Preferred time / timezone:** {escape(data["schedule"])}\n'
                f'**Repeat:** {escape(data["rhythm"])}\n'
                f'**Description:** {escape(data["description"])}\n\n'
                f'{member_line}\n{next_steps} '
                'This request is not an event yet. Please do not share private information.')
    if kind in TEAM_APPLICATIONS:
        from services import team_recruitment_decisions as decisions
        answers = discord.utils.escape_markdown(discord.utils.escape_mentions(item['description']))
        intro = ('This application ticket is closed. Its private history is retained.'
                 if item['status'] == 'CLOSED' else
                 'Thank you for applying! Existing authorized support staff can review this private application. '
                 'Ticket closure is not an acceptance decision. No role is granted by this ticket.')
        return (f'{ticket_title(item)}\n\n{intro}\n\n'
                f'Applicant: <@{item["creator_discord_id"]}>{unavailable}\n'
                f'Assigned to: {assigned}\nStatus: {item["status"]}\n'
                f'Decision: {decisions.status(item)}\n\n{answers}')
    if kind == 'ELECTRICITY_REQUEST':
        intro = REQUEST_COPY[kind][1] if item['status'] != 'CLOSED' else 'This request is closed. Its history remains available to you and the GamerHQ team.'
        return (f'{ticket_title(item)}\n\n{intro}\n\n'
                f'Opened by: <@{item["creator_discord_id"]}>{unavailable}\n'
                f'Assigned to: {assigned}\nStatus: {item["status"]}')
    if kind in REQUEST_COPY:
        intro = REQUEST_COPY[kind][1] if item['status'] != 'CLOSED' else 'Diese Anfrage ist geschlossen. Der Verlauf bleibt für dich und das GamerHQ-Team lesbar.'
        return (f'{ticket_title(item)}\n\n{intro}\n\nTicket: #{item["id"]:04d}\n'
                f'Type: {TICKET_TYPES[kind]}\nErstellt von: <@{item["creator_discord_id"]}>{unavailable}\n'
                f'Zugewiesen an: {assigned}\n\nStatus: {item["status"]}')
    if (kind == 'GENERAL_SUPPORT' and item['subject'] == SUPPORT_CHAT_SUBJECT
            and item['description'] == SUPPORT_CHAT_DESCRIPTION):
        intro = ('This ticket is closed. Its history remains available to you and the team.'
                 if item['status'] == 'CLOSED' else SUPPORT_CHAT_DESCRIPTION)
        return (f'{ticket_title(item)}\n\n{intro}\n\n'
                f'Opened by: <@{item["creator_discord_id"]}>{unavailable}\n'
                f'Assigned to: {assigned}\nStatus: {item["status"]}')
    return (f'# 🎫 Support Ticket #{item["id"]:04d}\n\nOpened by: <@{item["creator_discord_id"]}>{unavailable}\n'
            f'Assigned to: {assigned}\nType: General Support\n\n**Subject:** {discord.utils.escape_mentions(item["subject"])}\n'
            f'**Feature:** {item["category"]}\n\n**Description:**\n{discord.utils.escape_mentions(item["description"])}\n\n'
            f'**Status:** {item["status"]}\n\n'
            + ('This ticket is closed. Its history remains available to you and the team.' if item['status']=='CLOSED' else 'A member of the GamerHQ team will help you here.'))


async def publish(guild,item, *, channel=None):
    from cogs.tickets import TicketActions, TeamApplicationActions
    if item['guild_id'] != guild.id:
        raise ServerMessageError('Ticket ownership changed; publication blocked.')
    if channel is None:
        channel = guild.get_channel(item['channel_id']) if item['channel_id'] else None
        if channel is None and item['channel_id']:
            try:
                channel = await guild.fetch_channel(item['channel_id'])
            except discord.NotFound:
                channel = None
    if not channel:
        raise ServerMessageError('Ticket channel is unavailable. Staff can review the saved ticket.')
    if (channel.guild.id != guild.id or channel.id != item['channel_id']
            or getattr(channel, 'topic', None) != marker(guild.id, item['id'])):
        raise ServerMessageError('Ticket ownership changed; publication blocked.')
    # Privacy is repaired before posting submitted content or closed-ticket state.
    creator = creator_target(guild,item,channel)
    event_request = item['ticket_type'] == EVENT_REQUEST
    if event_request and str(channel.category_id) != db.get_setting(f'managed_category:{guild.id}:support-tickets'):
        raise ServerMessageError('Event request channel is outside its saved private category.')
    async with event_access_guard(guild, event_request):
        desired = private(guild,channel,creator,item['status']=='CLOSED',event_request=event_request)
        if channel.overwrites != desired:
            edited = await channel.edit(overwrites=desired,reason='GamerHQ ticket access')
            if edited is not None:
                channel = edited
        check_private(channel, item['creator_discord_id'])
    title = ticket_title(item)
    if item['ticket_type'] in TEAM_APPLICATIONS:
        from services import team_recruitment_decisions as decisions
        view = TeamApplicationActions(status=item['status'],
            decided=bool(decisions.decision(guild.id, item['id'])))
        if item['opening_message_id']:
            # Existing application edits never recreate or silently adopt a missing pin.
            _, original = await decisions.verified_message(guild, item)
            if db.get_setting(f'ticket_opening:{guild.id}:{item["id"]}') != str(original.id):
                raise ServerMessageError('Application pin mapping needs review.')
    else:
        view = TicketActions(status=item['status'], event_request=event_request,
                             feature=bool(feature_request_data(item)))
    message = await upsert_fixed_message(channel,setting_key=f'ticket_opening:{guild.id}:{item["id"]}',
        content=opening_text(item),allowed_mentions=discord.AllowedMentions.none(),view=view,pin=True,
        create_missing=not (item['ticket_type'] in TEAM_APPLICATIONS and item['opening_message_id']),
        recover_match=lambda msg:(msg.content or '').startswith(title+'\n'))
    with db.connect() as conn:
        conn.execute('UPDATE support_tickets SET opening_message_id=? WHERE id=?',(message.id,item['id']))
    return channel


async def audit(guild,item,actor_id,action):
    now = int(time.time())
    with db.connect() as conn:
        conn.execute('INSERT INTO ticket_audit(ticket_id,actor_id,action,created_at) VALUES(?,?,?,?)',(item['id'],actor_id,action,now))
    log.warning('ticket timestamp=%s actor=%s ticket=%s action=%s status=%s type=%s',now,actor_id,item['id'],action,item['status'],item['ticket_type'])
    # Only the owner and administrators decide applications. Nobody saw new ones
    # before (owner 2026-12-28), so the owner gets exactly one ping, without the answers.
    notify = guild.owner_id if item['ticket_type'] in TEAM_APPLICATIONS and action in APPLICATION_PINGS else None
    try:
        channel = mapped(guild,'ticket-logs')
        if channel:
            check_private(channel)
            await channel.send(content=(f'📋 <@{notify}> {APPLICATION_PINGS[action]}\n' if notify else '')
                +f'🎫 Ticket #{item["id"]:04d} · {TICKET_TYPES[item["ticket_type"]]} · {action} · actor {actor_id} · {item["status"]}\nCreator {item["creator_discord_id"]} · assigned {item["assigned_staff_id"] or "—"}\nOpened <t:{item["created_at"]}:f>'+(f' · closed <t:{item["closed_at"]}:f>' if item['closed_at'] else '')+(f' · <#{item["channel_id"]}>' if item['channel_id'] else ' · no chat'),
                allowed_mentions=discord.AllowedMentions(everyone=False,roles=False,users=[discord.Object(notify)] if notify else False))
    except (discord.HTTPException,TimeoutError,ServerMessageError):
        log.exception('Ticket log delivery failed ticket=%s; DB audit retained.',item['id'])


def creation_problem(guild, category):
    """Shared read-only check for the existing private ticket destination."""
    if not category:
        return 'Tickets are not set up yet. Please contact an admin.'
    saved = db.get_setting(f'managed_category:{guild.id}:support-tickets')
    if not saved or str(saved) != str(category.id):
        return 'Ticket category binding needs owner review. No ticket was created.'
    try:
        check_private(category)
    except ServerMessageError as exc:
        return str(exc)
    issue = resource_issues(guild, category, TICKET_WRITE)
    if issue:
        return 'Ticket creation unavailable. ' + issue
    if len(category.channels) >= 50:
        return 'The ticket area is full. Please contact staff to review retained tickets.'
    return None


async def open_support_chat(guild, member):
    """Reuse the same durable private-ticket writer and per-type open limit."""
    return await open_ticket(guild, member, SUPPORT_CHAT_SUBJECT, SUPPORT_CHAT_DESCRIPTION,
                             'Other', ticket_type='GENERAL_SUPPORT')


@measured('ticket_service_open_ticket')
async def open_ticket(guild,member,subject,description,feature='Other', *, ticket_type='GENERAL_SUPPORT',
                      hosting=None):
    if ticket_type not in OPENABLE_TICKET_TYPES:
        raise ValueError('Unknown ticket type.')
    subject,description,feature=subject.strip(),description.strip(),feature.strip() or 'Other'
    feature = next((value for value in FEATURES if value.casefold()==feature.casefold()),feature)
    if not 1<=len(subject)<=100 or not 1<=len(description)<=900 or feature not in FEATURES:
        raise ValueError('Enter a subject (1–100 characters), description (1–900) and feature: Bot, LFG, Voice, Roles, Game Areas or Other.')
    if member.guild.id!=guild.id or member.bot:
        raise ValueError('Tickets are available to server members.')
    # Get Featured and event requests share the type and its access, but not the limits.
    featured = bool(feature_request_data(dict(ticket_type=ticket_type, description=description)))
    async with _user_locks.setdefault((guild.id,member.id),asyncio.Lock()):
        if ticket_type == EVENT_REQUEST:
            member = event_request_member(guild, member)
            try:
                if not featured:
                    event_request_data(description)
                valid = ( 1 <= len(subject.encode('utf-16-le')) // 2 <= 80
                         and not any(char in subject for char in '\r\n'))
            except (ValueError, KeyError, TypeError, AttributeError):
                valid = False
            if not valid:
                raise ValueError('Use the event request form.')
        if ticket_type in TEAM_APPLICATIONS:
            member = recruitment_applicant(guild, member, ticket_type)
        category=mapped(guild,'support-tickets',True)
        if not category:
            raise ServerMessageError('Tickets are not set up yet. Please contact an admin.')
        saved = db.get_setting(f'managed_category:{guild.id}:support-tickets')
        if not saved or str(saved) != str(category.id):
            raise ServerMessageError('Ticket category binding needs owner review. No ticket was created.')
        check_private(category)
        now=int(time.time())
        with db.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            rows=conn.execute("SELECT * FROM support_tickets WHERE guild_id=? AND creator_discord_id=? AND ticket_type=? AND status!='CLOSED' ORDER BY id",(guild.id,member.id,ticket_type)).fetchall()
            rows = [row for row in rows if bool(feature_request_data(dict(row))) == featured]
            if hosting is None and len(rows) >= (1 if ticket_type in TEAM_APPLICATIONS or ticket_type == EVENT_REQUEST else limit(guild)):
                return dict(rows[0]),False
            same=next((r for r in rows if r['subject']==subject and r['description']==description and r['created_at']>=now-30),None)
            if same:return dict(same),False
            if hosting:
                _check_hosting(guild, rows, hosting)
            if ticket_type == EVENT_REQUEST:
                recent = conn.execute(
                    "SELECT created_at,ticket_type,description FROM support_tickets WHERE guild_id=? AND creator_discord_id=? "
                    "AND ticket_type=? AND created_at>=? ORDER BY created_at DESC",
                    (guild.id, member.id, EVENT_REQUEST, now - 7 * 86400)).fetchall()
                recent = [row for row in recent if bool(feature_request_data(dict(row))) == featured]
                per_day = hosting[0] if hosting else 1
                if (len(recent) >= 3 * per_day
                        or sum(row['created_at'] > now - 86400 for row in recent) >= per_day):
                    raise ValueError('Please wait before opening another request ('
                                     + (f'{per_day} per day, {3 * per_day} per week).' if per_day > 1
                                        else 'one per day, three per week).'))
            problem = creation_problem(guild, category)
            if problem:
                raise ServerMessageError(problem)
            if ticket_type == EVENT_REQUEST and event_request_role(guild) is None:
                raise ServerMessageError('Event requests are unavailable until the owner configures the Event Manager role.')
            desired = private(guild, creator=member, parent=category, event_request=ticket_type == EVENT_REQUEST)
            if unsupported_overwrite_bits(guild.me.guild_permissions, desired).value:
                raise ServerMessageError('Ticket overwrite permissions require owner review. No ticket was created.')
            cursor=conn.execute('INSERT INTO support_tickets(guild_id,creator_discord_id,subject,description,category,created_at,updated_at,ticket_type) VALUES(?,?,?,?,?,?,?,?)',(guild.id,member.id,subject,description,feature,now,now,ticket_type))
            ticket_id=cursor.lastrowid
        # Reservation remains on uncertain API failure; retry/recovery must not
        # create a second channel after a send/create response was lost.
        item=get(ticket_id)
        async with _ticket_locks.setdefault(ticket_id,asyncio.Lock()):
            try:
                async with event_access_guard(guild, ticket_type == EVENT_REQUEST):
                    if ticket_type == EVENT_REQUEST:
                        if event_request_role(guild) is None:
                            raise ServerMessageError('Event Manager role mapping needs owner review.')
                        desired = private(guild, creator=member, parent=category, event_request=True)
                        if unsupported_overwrite_bits(guild.me.guild_permissions, desired).value:
                            raise ServerMessageError('Ticket overwrite permissions require owner review.')
                    channel=await category.create_text_channel(f'ticket-{ticket_id:04d}',topic=marker(guild.id,ticket_id),overwrites=desired,reason=f'GamerHQ ticket #{ticket_id:04d}')
                    with db.connect() as conn:
                        conn.execute('UPDATE support_tickets SET channel_id=? WHERE id=?',(channel.id,ticket_id))
                item=get(ticket_id)
                # Use the confirmed REST creation result; Gateway cache may lag.
                await publish(guild,item,channel=channel)
                await audit(guild,get(ticket_id),member.id,'created')
            except Exception:
                log.exception('Ticket creation incomplete guild=%s ticket=%s; reservation retained.',guild.id,ticket_id)
                if ticket_type in TEAM_APPLICATIONS:
                    await audit(guild,get(ticket_id),member.id,'creation incomplete')
                raise
        return get(ticket_id),True


def authorize(guild,actor,item,staff_only=False, *, event_request_actions=False):
    if not item or item['guild_id']!=guild.id or actor.guild.id!=guild.id:
        raise ValueError('This ticket is unavailable.')
    actor = guild.get_member(actor.id)
    if not actor:
        raise ValueError('Current server membership is required.')
    if not (staff(actor) or (event_request_actions and event_request_reviewer(guild, actor, item))) and (staff_only or item['creator_discord_id']!=actor.id):
        if event_request_actions and item['ticket_type'] == EVENT_REQUEST:
            raise ValueError('Only authorized Event Managers or Staff can review this request.')
        raise ValueError('Only the ticket creator or authorized staff can use this action.' if not staff_only else 'Staff only.')


def recovery_checkpoint(guild_id, ticket_id):
    return f'ticket_recovery_pending:{guild_id}:{ticket_id}'


def _overwrite_signature(overwrites):
    return tuple(sorted((target.id, *[part.value for part in overwrite.pair()])
                        for target, overwrite in overwrites.items()))


async def _review_recovery(guild, actor, ticket_id):
    tenants.require_guild(guild.id)
    item = get(ticket_id)
    authorize(guild, actor, item, staff_only=True)
    if actor.id != guild.owner_id:
        raise ValueError('Only the server owner can authorize ticket channel recovery.')
    if item['status'] == 'CLOSED':
        raise ValueError('Closed ticket history requires separate manual review.')
    # Recheck membership and inventory using REST, not only the Gateway cache.
    owner = await guild.fetch_member(actor.id)
    creator = await guild.fetch_member(item['creator_discord_id'])
    if (owner.id != guild.owner_id or owner.guild.id != guild.id or
            creator.guild.id != guild.id or creator.id != item['creator_discord_id'] or creator.bot):
        raise ValueError('Ticket membership could not be verified.')
    bound = db.get_setting(f'managed_category:{guild.id}:support-tickets')
    if not bound or not bound.isdecimal():
        raise ValueError('Support category binding requires setup review.')
    inventory = await channel_inventory.fetch(guild, bound_ids=(item['channel_id'],
        db.get_setting(f'managed_category:{guild.id}:support-tickets')))
    if inventory.total_count > 600 or any(c.guild.id != guild.id for c in inventory):
        raise ValueError('Discord channel inventory could not be verified.')
    categories = [c for c in inventory if c.id == int(bound) and isinstance(c, discord.CategoryChannel)]
    if len(categories) != 1:
        raise ValueError('Support category binding requires setup review.')
    category = categories[0]
    check_private(category)
    issue = resource_issues(guild, category, TICKET_WRITE)
    if issue:
        raise ServerMessageError(issue)
    expected_marker = marker(guild.id, ticket_id)
    matches = [c for c in inventory if getattr(c, 'topic', None) == expected_marker]
    if len(matches) > 1:
        raise ValueError('Multiple ticket ownership markers found. No channel will be created.')
    channel = matches[0] if matches else None
    if channel is not None:
        if not isinstance(channel, discord.TextChannel) or channel.category_id != category.id:
            raise ValueError('Ticket channel ownership or category is inconsistent.')
        if item['channel_id'] and item['channel_id'] != channel.id:
            raise ValueError('Stored ticket channel conflicts with its ownership marker.')
        check_private(channel, creator.id, reservation=item)
        issue = resource_issues(guild, channel, TICKET_WRITE)
        if issue:
            raise ServerMessageError(issue)
        desired = private(guild, channel, creator, event_request=item['ticket_type'] == EVENT_REQUEST)
        mode = 'reuse'
    else:
        # Never replace a previously bound/deleted channel or claim its history.
        if item['channel_id'] or item['opening_message_id']:
            raise ValueError('Previously bound ticket channel is missing; history needs manual review.')
        if db.get_setting(recovery_checkpoint(guild.id, ticket_id)):
            raise ValueError('A previous recovery create is uncertain. Inspect its outcome; no second channel will be created.')
        if any(c.name == f'ticket-{ticket_id:04d}' for c in inventory):
            raise ValueError('A channel with the ticket name already exists without a verified marker.')
        if sum(getattr(c, 'category_id', None) == category.id for c in inventory) >= 50:
            raise ValueError('The support category is full. No channel will be created.')
        if item['ticket_type'] == EVENT_REQUEST and event_request_role(guild) is None:
            raise ServerMessageError('Event Manager role mapping needs owner review.')
        desired = private(guild, creator=creator, parent=category, event_request=item['ticket_type'] == EVENT_REQUEST)
        mode = 'create'
    if unsupported_overwrite_bits(guild.me.guild_permissions, desired).value:
        raise ServerMessageError('Ticket overwrite permissions require owner review.')
    signature = (guild.id, actor.id, ticket_id, item['status'], item['creator_discord_id'],
                 item['channel_id'], item['opening_message_id'], category.id,
                 channel.id if channel is not None else None, mode,
                 _overwrite_signature(category.overwrites), _overwrite_signature(desired))
    return {'ticket_id': ticket_id, 'mode': mode, 'signature': signature}, category, channel, creator, desired


async def review_recovery(guild, actor, ticket_id):
    reviewed, _, _, _, _ = await _review_recovery(guild, actor, ticket_id)
    return reviewed


async def confirm_recovery(guild, actor, reviewed):
    ticket_id = reviewed['ticket_id']
    async with _ticket_locks.setdefault(ticket_id, asyncio.Lock()):
        item = get(ticket_id)
        async with event_access_guard(guild, bool(item and item['ticket_type'] == EVENT_REQUEST)):
            current, category, channel, creator, desired = await _review_recovery(guild, actor, ticket_id)
            if current != reviewed:
                raise ValueError('Ticket recovery state changed. Review it again.')
            if current['mode'] == 'create':
                # Persist before POST. A lost response must never cause a second
                # create on another click or after restart. A unique marker can
                # still be adopted on a later reviewed attempt.
                db.set_setting(recovery_checkpoint(guild.id, ticket_id), 'pending')
                try:
                    channel = await category.create_text_channel(
                        f'ticket-{ticket_id:04d}', topic=marker(guild.id,ticket_id),
                        overwrites=desired, reason=f'GamerHQ reviewed ticket recovery #{ticket_id:04d}')
                except discord.Forbidden as error:
                    # A definitive permission rejection of THIS POST is not a
                    # lost response. Preserve the reservation; a new owner review
                    # is still required. Never clear a historical uncertain POST.
                    if error.code == 50013:
                        db.set_setting(recovery_checkpoint(guild.id, ticket_id), '')
                    log.warning('Ticket recovery create rejected guild=%s ticket=%s status=%s code=%s',
                                guild.id, ticket_id, error.status, error.code)
                    raise
            if (channel.guild.id != guild.id or channel.category_id != category.id or
                    channel.topic != marker(guild.id, ticket_id)):
                raise ServerMessageError('Recovered channel identity could not be verified.')
            check_private(channel, creator.id, reservation=get(ticket_id))
            with db.connect() as conn:
                result = conn.execute(
                    "UPDATE support_tickets SET channel_id=? WHERE id=? AND guild_id=? AND status!='CLOSED' AND (channel_id IS NULL OR channel_id=?)",
                    (channel.id, ticket_id, guild.id, channel.id))
                if result.rowcount != 1:
                    raise ServerMessageError('Ticket binding changed. Recovery needs review.')
            db.set_setting(recovery_checkpoint(guild.id, ticket_id), '')
        await publish(guild, get(ticket_id), channel=channel)
        await audit(guild, get(ticket_id), actor.id, 'recovered')
        return get(ticket_id)


async def _review_staff_close(guild, actor, ticket_id):
    """Review closure, including a reservation with no actual Discord chat."""
    tenants.require_guild(guild.id)
    item = get(ticket_id)
    authorize(guild, actor, item, staff_only=True)
    current_actor = await guild.fetch_member(actor.id)
    if current_actor.id != actor.id or current_actor.guild.id != guild.id or not staff(current_actor):
        raise ValueError('Current staff access is required.')
    if item['ticket_type'] in TEAM_APPLICATIONS:
        from services import team_recruitment_decisions as decisions
        result = decisions.decision(guild.id, ticket_id)
        from services import team_recruitment_roles as roles
        if not result and roles.effect(item):
            raise ValueError('Role assignment is pending verification; close is blocked.')
        if result and result['outcome'] == 'DECLINED' and item['status'] != 'CLOSED':
            raise ValueError('Declined applications close automatically after the private message has been delivered for 24 hours.')
    if item['status'] == 'CLOSED':
        raise ValueError('This ticket is already closed.')
    inventory = await channel_inventory.fetch(guild, bound_ids=(item['channel_id'],
        db.get_setting(f'managed_category:{guild.id}:support-tickets')))
    if inventory.total_count > 600 or any(ch.guild.id != guild.id for ch in inventory):
        raise ValueError('Discord channel inventory could not be verified.')
    expected = marker(guild.id, ticket_id)
    matches = [ch for ch in inventory if getattr(ch, 'topic', None) == expected]
    bound = [ch for ch in inventory if ch.id == item['channel_id']]
    if len(matches) > 1 or len(bound) > 1:
        raise ValueError('Ambiguous ticket channel; review ownership before closing.')
    channel = matches[0] if matches else None
    if channel is not None:
        category = db.get_setting(f'managed_category:{guild.id}:support-tickets')
        if (not isinstance(channel, discord.TextChannel) or not item['channel_id']
                or channel.id != item['channel_id'] or str(channel.category_id) != category
                or len(bound) != 1):
            raise ValueError('Ticket channel binding requires recovery review before closing.')
        check_private(channel, item['creator_discord_id'])
        issue = resource_issues(guild, channel, TICKET_WRITE)
        if issue:
            raise ServerMessageError(issue)
        mode = 'close-chat'
    else:
        if bound or any(ch.name == f'ticket-{ticket_id:04d}' for ch in inventory):
            raise ValueError('Possible ticket channel without verified ownership; review before closing.')
        mode = 'close-record'
    # Preserve the uncertainty checkpoint even when closing an obsolete
    # reservation. No subsequent recovery may create a channel for a closed ID.
    signature = (guild.id, actor.id, ticket_id, item['status'], item['updated_at'],
                 item['assigned_staff_id'], item['creator_discord_id'], item['channel_id'],
                 item['opening_message_id'], db.get_setting(recovery_checkpoint(guild.id, ticket_id)),
                 channel.id if channel else None, mode)
    return {'ticket_id': ticket_id, 'mode': mode, 'signature': signature}, channel


async def review_staff_close(guild, actor, ticket_id):
    reviewed, _ = await _review_staff_close(guild, actor, ticket_id)
    return reviewed


async def confirm_staff_close(guild, actor, reviewed):
    ticket_id = reviewed['ticket_id']
    async with _ticket_locks.setdefault(ticket_id, asyncio.Lock()):
        current, channel = await _review_staff_close(guild, actor, ticket_id)
        if current != reviewed:
            raise ValueError('Ticket closure state changed. Review it again.')
        now = int(time.time())
        with db.connect() as conn:
            result = conn.execute(
                "UPDATE support_tickets SET status='CLOSED',updated_at=?,closed_at=? "
                "WHERE guild_id=? AND id=? AND status!='CLOSED'",
                (now, now, guild.id, ticket_id))
            if result.rowcount != 1:
                raise ValueError('Ticket closure state changed. Review it again.')
        item = get(ticket_id)
        await audit(guild, item, actor.id, 'close')
        if channel is not None:
            try:
                await publish(guild, item, channel=channel)
            except (discord.HTTPException, TimeoutError, ServerMessageError):
                log.exception('Closed ticket chat synchronization pending ticket=%s', ticket_id)
                return item, False
        return item, True


def deletion_checkpoint(guild_id, ticket_id):
    return f'ticket_delete_pending:{guild_id}:{ticket_id}'


async def _review_delete(guild, actor, ticket_id):
    """Verify live staff authority and the exact persisted channel binding."""
    tenants.require_guild(guild.id)
    item = get(ticket_id)
    authorize(guild, actor, item, staff_only=True)
    if item['ticket_type'] in TEAM_APPLICATIONS:
        raise ValueError('Application retention requires separate owner review; generic deletion is unavailable.')
    current_actor = await guild.fetch_member(actor.id)
    if (current_actor.id != actor.id or current_actor.guild.id != guild.id
            or not staff(current_actor)):
        raise ValueError('Current staff access is required.')
    if item['status'] != 'CLOSED':
        raise ValueError('Close the ticket before permanently deleting it.')
    if not item['channel_id'] or not item['opening_message_id']:
        raise ValueError('Ticket channel was not verified. Manual review required.')
    inventory = await channel_inventory.fetch(guild, bound_ids=(item['channel_id'],
        db.get_setting(f'managed_category:{guild.id}:support-tickets')))
    if inventory.total_count > 600 or any(ch.guild.id != guild.id for ch in inventory):
        raise ValueError('Discord channel inventory could not be verified.')
    expected = marker(guild.id, ticket_id)
    matches = [ch for ch in inventory if getattr(ch, 'topic', None) == expected]
    bound = [ch for ch in inventory if ch.id == item['channel_id']]
    checkpoint = db.get_setting(deletion_checkpoint(guild.id, ticket_id))
    if checkpoint and checkpoint != str(item['channel_id']):
        raise ValueError('Pending deletion binding conflicts. Manual review required.')
    if len(matches) == len(bound) == 1 and matches[0].id == bound[0].id:
        channel = bound[0]
        category = db.get_setting(f'managed_category:{guild.id}:support-tickets')
        if (not isinstance(channel, discord.TextChannel) or not category
                or str(channel.category_id) != category):
            raise ValueError('Ticket channel ownership or category is inconsistent.')
        check_private(channel, item['creator_discord_id'])
        if not channel.permissions_for(guild.me).manage_channels:
            raise ServerMessageError('Bot needs Manage Channels to delete this ticket.')
        mode = 'delete-chat'
    elif not matches and not bound and checkpoint == str(item['channel_id']):
        if any(ch.name == f'ticket-{ticket_id:04d}' for ch in inventory):
            raise ValueError('Possible conflicting ticket channel. Manual review required.')
        channel = None
        mode = 'finish-record'
    else:
        raise ValueError('Ticket channel is missing or ambiguous. Manual review required.')
    signature = (guild.id, actor.id, ticket_id, item['status'], item['updated_at'],
                 item['closed_at'], item['channel_id'], item['opening_message_id'],
                 checkpoint, mode)
    return {'ticket_id': ticket_id, 'mode': mode, 'signature': signature}, channel


async def review_delete(guild, actor, ticket_id):
    reviewed, _ = await _review_delete(guild, actor, ticket_id)
    return reviewed


async def confirm_delete(guild, actor, reviewed):
    """Delete only reviewed closed chat; retain a retry checkpoint on uncertainty."""
    ticket_id = reviewed['ticket_id']
    async with _ticket_locks.setdefault(ticket_id, asyncio.Lock()):
        current, channel = await _review_delete(guild, actor, ticket_id)
        if current != reviewed:
            raise ValueError('Ticket deletion state changed. Review it again.')
        item = get(ticket_id)
        key = deletion_checkpoint(guild.id, ticket_id)
        if channel is not None:
            # Persist before Discord DELETE. Never recreate the channel on restart.
            db.set_setting(key, item['channel_id'])
            await channel.delete(reason=f'GamerHQ reviewed ticket deletion #{ticket_id:04d}')
        # A fresh inventory and staff check also covers interrupted deletions.
        verified, _ = await _review_delete(guild, actor, ticket_id)
        if verified['mode'] != 'finish-record':
            raise ValueError('Channel deletion not verified. Review the ticket again.')
        now = int(time.time())
        with db.connect() as conn:
            result = conn.execute(
                "DELETE FROM support_tickets WHERE guild_id=? AND id=? AND status='CLOSED' AND channel_id=?",
                (guild.id, ticket_id, item['channel_id']))
            if result.rowcount != 1:
                raise ValueError('Ticket binding changed. Manual review required.')
            # Keep operational audit metadata, never a copy of the conversation.
            conn.execute('INSERT INTO ticket_audit(ticket_id,actor_id,action,created_at) VALUES(?,?,?,?)',
                         (ticket_id, actor.id, 'permanently deleted', now))
            conn.execute('DELETE FROM settings WHERE key IN (?,?,?,?)',
                         (key, request_event_key(guild.id, ticket_id), recovery_checkpoint(guild.id, ticket_id),
                          f'ticket_opening:{guild.id}:{ticket_id}'))
        log.warning('ticket timestamp=%s actor=%s ticket=%s action=permanently deleted',
                    now, actor.id, ticket_id)
        return ticket_id


async def change(guild,actor,ticket_id,action):
    async with _ticket_locks.setdefault(ticket_id,asyncio.Lock()):
        item=get(ticket_id)
        tenants.require_guild(guild.id)
        authorize(guild,actor,item,staff_only=action!='close',event_request_actions=True)
        if item['ticket_type'] == EVENT_REQUEST:
            live = await guild.fetch_member(actor.id)
            if (live.id != actor.id or live.guild.id != guild.id or live.bot
                    or not (can_review(guild, live, item) or (action == 'close' and live.id == item['creator_discord_id']))):
                raise ValueError('Current event request access is required.')
        if db.get_setting(deletion_checkpoint(guild.id, ticket_id)):
            raise ValueError('Ticket deletion is pending staff review.')
        if item['status']=='CLOSED':
            if action=='close':
                await publish(guild,item)
                return item
            raise ValueError('This ticket is closed.')
        if item['ticket_type'] in TEAM_APPLICATIONS:
            from services import team_recruitment_decisions as decisions
            result = decisions.decision(guild.id, ticket_id)
            from services import team_recruitment_roles as roles
            if not result and roles.effect(item):
                raise ValueError('Role assignment is pending verification; ticket changes are blocked.')
            if action == 'close' and result and result['outcome'] == 'DECLINED':
                raise ValueError('Declined applications close automatically after 24 hours.')
        assigned=item['assigned_staff_id']
        if action=='take':
            previous=guild.get_member(assigned) if assigned else None
            if previous and can_review(guild, previous, item) and assigned!=actor.id:
                raise ValueError('Another staff member already took this ticket. Staff may still help in the chat.')
            status='IN_PROGRESS';assigned=actor.id
        elif action=='wait' and item['status']=='IN_PROGRESS':status='WAITING_FOR_USER'
        elif action=='close':status='CLOSED'
        else:raise ValueError('That ticket status change is not available.')
        if item['status']==status and assigned==item['assigned_staff_id']:
            return item
        now=int(time.time())
        with db.connect() as conn:
            conn.execute('UPDATE support_tickets SET status=?,assigned_staff_id=?,updated_at=?,closed_at=? WHERE id=?',(status,assigned,now,now if status=='CLOSED' else None,ticket_id))
        item=get(ticket_id)
        await audit(guild,item,actor.id,action)
        await publish(guild,item)
        return item


@measured('ticket_service_recover')
async def recover(guild, member_id=None, *, requests_only=False):
    async with _recovery_locks.setdefault(guild.id,asyncio.Lock()):
        await _recover(guild,member_id,requests_only=requests_only)


async def _recover(guild, member_id=None, *, requests_only=False):
    raw=db.get_setting(f'managed_category:{guild.id}:support-tickets')
    category=guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    if category not in guild.categories:return
    if not requests_only:
        # Staff role changes must revoke access to old history in category/logs too.
        desired = private(guild, category)
        if category.overwrites != desired:
            issue = resource_issues(guild, category, TICKET_WRITE)
            if issue:
                log.warning('Ticket staff access repair blocked: %s', issue)
                return
            await category.edit(overwrites=desired,reason='GamerHQ ticket staff access')
        raw=db.get_setting(resource_key(guild,'ticket-logs'))
        logs=guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
        if logs:
            desired = private(guild, logs)
            if logs.overwrites != desired:
                issue = resource_issues(guild, logs, TICKET_WRITE)
                if issue:
                    log.warning('Ticket log access repair blocked: %s', issue)
                    return
                await logs.edit(overwrites=desired,reason='GamerHQ ticket log staff access')
    for item in list_tickets(guild.id):
        if requests_only and item['ticket_type'] != EVENT_REQUEST:
            continue
        if member_id is not None and member_id not in (item['creator_discord_id'],item['assigned_staff_id']):continue
        async with _ticket_locks.setdefault(item['id'],asyncio.Lock()):
            item=get(item['id'])
            if not item:
                continue
            try:
                pending_channel = None
                pending = db.get_setting(deletion_checkpoint(guild.id, item['id']))
                if pending:
                    # An interrupted DELETE may leave a real private chat behind.
                    # Keep its access reconciliation, without adopting/recreating anything.
                    if (item['status'] != 'CLOSED' or not item['channel_id']
                            or pending != str(item['channel_id'])):
                        continue
                    try:
                        pending_channel = await guild.fetch_channel(item['channel_id'])
                    except discord.NotFound:
                        continue
                    if (not isinstance(pending_channel, discord.TextChannel)
                            or pending_channel.guild.id != guild.id
                            or pending_channel.id != item['channel_id']
                            or pending_channel.category_id != category.id
                            or pending_channel.topic != marker(guild.id, item['id'])):
                        continue
                if not item['channel_id']:
                    matches=[c for c in category.text_channels if getattr(c,'topic',None)==marker(guild.id,item['id'])]
                    if len(matches)!=1:
                        log.warning('Ticket %s requires creation-recovery review; no channels created.',item['id']);continue
                    check_private(matches[0],item['creator_discord_id'],reservation=item)
                    with db.connect() as conn:conn.execute('UPDATE support_tickets SET channel_id=? WHERE id=?',(matches[0].id,item['id']))
                assigned=guild.get_member(item['assigned_staff_id']) if item['assigned_staff_id'] else None
                with db.connect() as conn:
                    conn.execute('UPDATE support_tickets SET creator_left=?,assigned_staff_id=? WHERE id=?',(int(guild.get_member(item['creator_discord_id']) is None),item['assigned_staff_id'] if assigned and can_review(guild, assigned, item) else None,item['id']))
                updated=get(item['id'])
                if updated['creator_left']!=item['creator_left'] or updated['assigned_staff_id']!=item['assigned_staff_id']:
                    await audit(guild,updated,None,'membership/access updated')
                await publish(guild,updated,channel=pending_channel)
            except (discord.HTTPException,TimeoutError,ServerMessageError):
                log.exception('Ticket recovery failed ticket=%s; history retained.',item['id'])


async def refresh_event_request_access(guild):
    """Mapping is already committed and old grants revoked; retry safely on failure."""
    try:
        await recover(guild, requests_only=True)
    except Exception:
        log.exception('Event request role reconciliation needs review guild=%s', guild.id)
    try:
        await refresh_entry(guild)
    except Exception:
        log.exception('Event request entry refresh needs review guild=%s', guild.id)


async def refresh_entry(guild,channel=None):
    async with _entry_locks.setdefault(guild.id,asyncio.Lock()):
        await _refresh_entry(guild,channel)


async def _refresh_entry(guild,channel=None):
    from cogs.tickets import TicketEntry
    allow_create = channel is not None  # Only the explicit setup/repair caller supplies it.
    if channel is None:
        raw=db.get_setting(resource_key(guild,'need-support'))
        channel=guild.get_channel(int(raw)) if raw and str(raw).isdigit() else None
    if channel:
        await upsert_fixed_message(channel,setting_key=f'ticket_entry:{guild.id}',content=entry_text(guild),pin=True,
            view=TicketEntry(guild),recover_match=lambda msg:(msg.content or '').startswith('# 🆘 Need Support?'),
            create_missing=allow_create)


async def repair(guild,changed,failed):
    start=unique(guild.categories,'start-here')
    if not start:raise ServerMessageError('START HERE must exist before support setup.')
    start=unique(guild.categories,'help-feedback') or start  # START HERE was split on 2026-12-22.
    entry=mapped(guild,'need-support');category=mapped(guild,'support-tickets',True);logs=mapped(guild,'ticket-logs')
    staff_categories=[c for c in guild.categories if alias(c.name) in STAFF_ALIASES]
    if len(staff_categories)>1:raise ServerMessageError('Multiple STAFF categories; review ticket log placement manually.')
    if entry and entry.category and alias(entry.category.name) not in START_AREA|{'community'}:
        raise ServerMessageError('Need Support entry exists outside the public core. Review it before moving.')
    if category is None:category=await guild.create_category(CATEGORY_NAME,overwrites=private(guild),reason='GamerHQ private support tickets')
    else:category=await category.edit(name=CATEGORY_NAME,overwrites=private(guild,category),reason='GamerHQ ticket category privacy')
    db.set_setting(f'managed_category:{guild.id}:support-tickets',category.id)
    if entry is None:
        empty=SimpleNamespace(guild=guild,overwrites={},overwrites_for=lambda target:discord.PermissionOverwrite())
        entry=await start.create_text_channel(ENTRY_NAME,overwrites=guide_overwrites(empty),reason='GamerHQ technical support entry')
    else:entry=await entry.edit(name=ENTRY_NAME,category=start,sync_permissions=False,reason='GamerHQ support entry placement')
    db.set_setting(resource_key(guild,'need-support'),entry.id)
    await set_read_only(entry)
    await refresh_entry(guild,entry)
    if staff_categories:
        staff_category=staff_categories[0]
        if logs is None:logs=await staff_category.create_text_channel('🎫・ticket-logs',overwrites=private(guild),reason='GamerHQ private ticket audit')
        else:logs=await logs.edit(category=staff_category,sync_permissions=False,overwrites=private(guild,logs),reason='GamerHQ ticket audit privacy')
        db.set_setting(resource_key(guild,'ticket-logs'),logs.id)
    else:failed.append('No existing STAFF category for ticket-logs. Ticket metadata/audit remains in storage; review STAFF setup.')
    await recover(guild)
    changed.append('Updated Need Support entry, private SUPPORT TICKETS and Staff ticket logs; ticket history retained')


def guide_reference(guild):
    channel=mapped(guild,'need-support')
    link=channel.mention if channel else '#need-support'
    return f'## 🆘 Need Support?\nOpen a private ticket in {link}. Only you and the team see it.'
