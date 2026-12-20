"""Reviewed role binding and narrowly scoped team-application grant evidence."""
import json

import discord

from database import db, tenants
from services import channel_inventory
from services import ticket_service as tickets
from services.discord_permissions import role_below_host
from services.server_service import ServerMessageError
from services import progression_team_role_guard as progression_guard

MOD = 'MODERATOR_APPLICATION'
EVENT = 'EVENT_MANAGER_APPLICATION'
COMMENTATOR = 'COMMENTATOR_APPLICATION'
STREAMER = 'STREAMER_APPLICATION'
PUBLIC_BITS = ('view_channel', 'read_message_history', 'send_messages', 'send_messages_in_threads',
               'add_reactions', 'attach_files', 'embed_links', 'use_application_commands',
               'connect', 'speak', 'stream')
MOD_BITS = ('manage_messages', 'manage_threads', 'moderate_members')


def key(guild, kind):
    tickets.recruitment_key(guild, kind)
    return f'team_recruitment_role:{guild.id}:{kind}'


def mapping(guild, kind):
    raw = db.get_setting(key(guild, kind))
    return json.loads(raw) if raw else None


def effect_key(guild_id, ticket_id):
    return f'team_application_role_effect:{guild_id}:{ticket_id}'


def effect(item):
    raw = db.get_setting(effect_key(item['guild_id'], item['id']))
    return json.loads(raw) if raw else None


def allowed_mask(kind, *, channel=False):
    bits = PUBLIC_BITS if channel else ()
    if kind == MOD:
        bits += MOD_BITS
    return discord.Permissions(**{name: True for name in bits}).value


async def inspect_role(guild, kind, role_id):
    tenants.require_guild(guild.id)
    tickets.recruitment_key(guild, kind)
    if not guild.me:
        raise ServerMessageError('Host identity unavailable.')
    roles = await guild.fetch_roles()
    host = await guild.fetch_member(guild.me.id)
    if host.id != guild.me.id or not host.guild_permissions.manage_roles:
        raise ServerMessageError('Host needs Manage Roles for the reviewed team role.')
    role = next((role for role in roles if role.id == role_id), None)
    if (role is None or not role_below_host(role, host)
            or role.permissions.value & ~allowed_mask(kind)):
        raise ServerMessageError('Select a dedicated role below the Host with only approved team permissions.')
    progression_guard.require_no_history(guild, role.id)
    if kind == MOD and not role.permissions.manage_messages:
        raise ServerMessageError('Moderator role needs Manage Messages; no Administrator or broad management rights.')
    if (any(str(row['role_id']) == str(role.id) for row in db.get_managed_roles())
            or any(str(row.get('role_id')) == str(role.id) for row in db.get_all_games(active_only=False))
            or db.get_setting(f'private_staff_role:{guild.id}') == str(role.id)):
        raise ServerMessageError('This role already belongs to another managed feature.')
    for other in tickets.TEAM_APPLICATIONS:
        if other != kind:
            bound = mapping(guild, other)
            if bound and bound['role_id'] == role.id:
                raise ServerMessageError('Team positions must have separate roles.')
    # Do not silently grant private access or powerful channel overwrites.
    # Existing moderator Staff/support access is explicitly disclosed and is
    # limited here to the already mapped private areas. Event Manager and Commentator are not Staff.
    from services.server_operations import private
    staff_ids = {db.get_setting(f'managed_category:{guild.id}:{name}')
                 for name in ('staff', 'support-tickets')}
    # Accept only the reviewed ACL-free opaque ServerHome shape; a managed
    # binding to that resource, or any unverified inventory, still fails closed.
    channels = await channel_inventory.fetch(guild, bound_ids=staff_ids)
    by_id = {channel.id: channel for channel in channels}
    if len(by_id) != len(channels) or any(channel.guild.id != guild.id for channel in channels):
        raise ServerMessageError('Channel inventory is unverified.')
    for channel in channels:
        overwrite = channel.overwrites_for(role)
        allow, _ = overwrite.pair()
        if kind == STREAMER:
            from services.streamer_area import is_guide_grant
            if is_guide_grant(channel, role, overwrite):
                continue  # Exact reviewed grant on #streamer-guide / #streamer-lounge (owner 2026-12-20).
        if allow.value & ~allowed_mask(kind, channel=True):
            raise ServerMessageError('The selected role has an unexpected channel permission grant.')
        if overwrite.view_channel is True:
            parent_id = getattr(channel, 'category_id', None)
            parent = by_id.get(parent_id)
            if parent_id is not None and not isinstance(parent, discord.CategoryChannel):
                raise ServerMessageError('Channel parent inventory is unverified.')
            # Keep the existing private check and also consult the fresh
            # parent: its current ACL may not yet be present in Gateway cache.
            if private(channel) or (parent is not None and private(parent)):
                if kind == EVENT and tickets.event_request_role_grant(channel, role, overwrite):
                    continue  # Exact typed ticket grant, never the category or ticket logs.
                if kind == STREAMER:
                    from services.streamer_area import is_guide_grant
                    if is_guide_grant(channel, role, overwrite):
                        continue  # Exact read-only grant on the stored #streamer-guide.
                if kind != MOD or (str(channel.id) not in staff_ids and str(parent_id) not in staff_ids):
                    raise ServerMessageError('The selected role grants access to an unrelated private area.')
    return role, dict(role_id=role.id, permissions=role.permissions.value)


async def preview_mapping(guild, actor, kind, role_id, *, runtime=None):
    tickets.recruitment_owner(guild, actor)
    role, signature = await inspect_role(guild, kind, role_id)
    expected = mapping(guild, kind)
    await progression_guard.require_not_configured_reward(guild, role.id, runtime)
    if not expected or expected["role_id"] != role.id:
        await progression_guard.require_unheld(guild, role.id)
    tickets.recruitment_owner(guild, actor)
    return dict(guild_id=guild.id, actor_id=actor.id, kind=kind,
                expected=expected, role=signature, label=role.name)


async def confirm_mapping(guild, actor, draft, *, enabled=None, expected=None, runtime=None):
    tickets.recruitment_owner(guild, actor)
    async with progression_guard.guild_lock(guild.id):
        async with tickets.event_access_guard(guild, draft['kind'] == EVENT):
            result = await _confirm_mapping(guild, actor, draft, enabled=enabled, expected=expected, runtime=runtime)
    if draft['kind'] == EVENT:
        await tickets.refresh_event_request_access(guild)
    return result


async def _confirm_mapping(guild, actor, draft, *, enabled, expected, runtime):
    if (draft['guild_id'] != guild.id or draft['actor_id'] != actor.id
            or await preview_mapping(guild, actor, draft['kind'], draft['role']['role_id'], runtime=runtime) != draft):
        raise ValueError('Role configuration changed. Open a fresh preview.')
    tickets.recruitment_owner(guild, actor)
    kind = draft['kind']
    if kind == EVENT and draft['expected'] and draft['expected']['role_id'] != draft['role']['role_id']:
        await tickets.revoke_event_request_role(guild, draft['expected']['role_id'])
        # Fresh owner, role, inventory and reward checks after asynchronous revocation.
        if await preview_mapping(guild, actor, kind, draft['role']['role_id'], runtime=runtime) != draft:
            raise ValueError('Role configuration changed. Open a fresh preview.')
        tickets.recruitment_owner(guild, actor)
    with db.connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        def read(k):
            row = conn.execute('SELECT value FROM settings WHERE key=?', (k,)).fetchone()
            return row['value'] if row else None
        progression_guard.require_no_history(guild, draft["role"]["role_id"], conn=conn)
        raw = read(key(guild, kind))
        if (json.loads(raw) if raw else None) != draft['expected']:
            raise ValueError('Role configuration changed. Open a fresh preview.')
        for other in tickets.TEAM_APPLICATIONS:
            if other == kind:
                continue
            other_raw = read(key(guild, other))
            if other_raw and json.loads(other_raw)['role_id'] == draft['role']['role_id']:
                raise ValueError('Team roles must be separate.')
        recruitment_key = tickets.recruitment_key(guild, kind)
        if enabled is not None and (read(recruitment_key) == '1') != expected:
            raise ValueError('Recruitment settings changed. Open a fresh preview.')
        conn.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                     (key(guild, kind), json.dumps(draft['role'])))
        if enabled is not None:
            conn.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                         (recruitment_key, '1' if enabled else '0'))


async def verified_role(guild, item):
    bound = mapping(guild, item['ticket_type'])
    if not bound:
        raise ServerMessageError('The owner must first configure the reviewed role for this position.')
    role, signature = await inspect_role(guild, item['ticket_type'], bound['role_id'])
    if bound != signature or mapping(guild, item['ticket_type']) != signature:
        raise ServerMessageError('Team role permissions or mapping changed; owner review required.')
    return role, signature


async def applicant(guild, item):
    member = await guild.fetch_member(item['creator_discord_id'])
    if (member.id != item['creator_discord_id'] or member.guild.id != guild.id or member.bot):
        raise ValueError('Applicant is no longer an eligible server member.')
    return member


def holds(member, role_id):
    return any(role.id == role_id for role in member.roles)
