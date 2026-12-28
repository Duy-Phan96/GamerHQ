"""Confirmed admin visibility -> shared Games channel lifecycle.

Uses the existing games/settings tables, channel service, resource locks and
role safety rules. No startup worker, second channel registry or destructive
hide operation. Member game selection does not call this service.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import json
import time
from types import SimpleNamespace
from contextlib import AsyncExitStack

import discord
import config
from database import db
from services import game_channel_service as channels
from services import channel_inventory
from services import managed_message_service as managed
from services import structure_adoption_service as runtime
from services.authorization_service import authorized
from services.game_area_safety import area_lock
from services.onboarding_service import alias, is_staff
from services.role_service import assignable
from services.server_operations import GuildSnapshot, persist, rights

CATEGORY_NAME = '🎮 Games'
CATEGORY_LIMIT = 50
SERVER_CHANNEL_LIMIT = 500
ROLE_LIMIT = 250
ROLE_LIMIT_REASON = 'The server role limit would be exceeded.'


def operation_key(guild, game_id):
    return f'game_visibility_operation:{guild.id}:{game_id}'


def _signature(resource):
    """Only fields this operation can overwrite; absolute order is not identity."""
    if resource is None:
        return None
    return (resource.id, resource.name, getattr(resource, 'category_id', None),
            sorted((t.id, *[p.value for p in o.pair()]) for t, o in resource.overwrites.items()))


def _role(guild, game, visible):
    role = guild.get_role(int(game['role_id'])) if game.get('role_id') else None
    if not visible and role is None:
        return None, 'keep'
    if visible and role is None and game.get('role_id'):
        raise ValueError('The saved game role is missing. Review its mapping before showing this game.')
    mode = 'keep'
    if visible and role is None:
        name = f"{game.get('emoji') or '🎮'} {game['name']}"
        matches = [r for r in guild.roles if r.name.casefold() == name.casefold()]
        if len(matches) > 1:
            raise ValueError('Several matching game roles exist. Review their identities first.')
        role = matches[0] if matches else None
        mode = 'link' if role else 'create'
    if role:
        if not assignable(role, guild):
            raise ValueError('The game role is unsafe or above the bot. Review role permissions and hierarchy.')
        if any(g['id'] != game['id'] and g.get('role_id') == role.id for g in db.get_all_games()):
            raise ValueError('The game role is linked to another game.')
        if any(r['role_id'] == role.id for r in db.get_managed_roles()):
            raise ValueError('This role is already used by another managed feature.')
    elif visible and len(guild.roles) >= ROLE_LIMIT:
        raise ValueError('The server role limit is reached. No role or channel was created.')
    return role, mode


def _category_plan(guild):
    keys = [f'managed_category:{guild.id}:{name}' for name in ('games', 'gaming')]
    saved = [db.get_setting(k) for k in keys]
    ids = {int(value) for value in saved if value and str(value).isdigit()}
    if any(value and not str(value).isdigit() for value in saved) or len(ids) > 1:
        raise ValueError('The Games category mappings conflict. Review Games/Gaming in Server Structure.')
    if ids:
        parent = guild.get_channel(next(iter(ids)))
        if not isinstance(parent, discord.CategoryChannel):
            raise ValueError('The saved Games category is unavailable. Review its mapping; no duplicate was created.')
        return parent, 'keep', tuple(saved)
    if any(db.get_setting(f'managed_category_removed:{guild.id}:{name}') == '1'
           for name in ('games', 'gaming')):
        raise ValueError('The Games category was deliberately removed. Review a replacement in Server Structure first.')
    candidates = [c for c in guild.categories if alias(c.name) in {'games', 'gaming'}]
    if len(candidates) > 1:
        raise ValueError('Several Games/Gaming categories exist. Link the intended category in Server Structure.')
    parent = candidates[0] if candidates else None
    if parent:
        # Name discovery is only a candidate. The explicit confirmation links
        # this exact ID after its signature and existing ownership are rechecked.
        with db.connect() as conn:
            if conn.execute('SELECT 1 FROM settings WHERE key LIKE ? AND value=?',
                            (f'managed_category:{guild.id}:%', str(parent.id))).fetchone():
                raise ValueError('The matching category belongs to another managed area.')
        if any(g.get('category_id') == parent.id for g in db.get_all_games()):
            raise ValueError('The matching category belongs to a legacy game area. Review it before linking.')
    elif channel_inventory.total_count(guild) >= SERVER_CHANNEL_LIMIT:
        raise ValueError('The server channel limit is reached. The Games category cannot be created.')
    return parent, 'link' if parent else 'create', tuple(saved)


def _channel(guild, game):
    hints = channels.legacy_hints(game)
    cid = game.get('channel_id') or hints.get('chat_channel_id')
    channel = guild.get_channel(int(cid)) if cid else None
    if cid and not isinstance(channel, discord.TextChannel):
        raise ValueError('The saved game chat is unavailable or is not a text channel. Review its mapping first.')
    if channel:
        channels.dependencies(game['id'], channel.id)
        with db.connect() as conn:
            for row in conn.execute('SELECT game_id,resources_json FROM game_legacy_hints WHERE game_id!=?', (game['id'],)):
                data = json.loads(row['resources_json'])
                if channel.id in [v for k, v in data.items() if k.endswith('_channel_id')]:
                    raise ValueError('The saved chat is also referenced by another game. Review its ownership.')
    return channel, hints


def _validate_access(guild, role, channel):
    if channel is None:
        return
    allowed = {guild.default_role.id, guild.me.id}
    if role:
        allowed.add(role.id)
    allowed.update(r.id for r in guild.roles if is_staff(r))
    if any(o.view_channel is True and t.id not in allowed for t, o in channel.overwrites.items()):
        raise ValueError('This chat has additional access grants. Review them before changing game visibility.')


def _destination(guild, channel, game_name=None):
    primary, action, mappings = _category_plan(guild)
    extra = channels.overflow_categories(guild)
    if primary and any(p.id == primary.id for _, p in extra):
        raise ValueError('Games category mappings conflict.')
    # Existing overflow chats remain repairable until reviewed consolidation.
    # No new chat enters overflow and no additional category is created.
    for number, parent in extra:
        if channel and channel.category_id == parent.id:
            return number, parent, 'keep', (db.get_setting(channels.overflow_key(guild, number)),)
    splits = channels.split_categories(guild)
    if primary and any(p.id == primary.id for _, p in splits):
        raise ValueError('Games category mappings conflict.')
    for slot, parent in splits:
        if channel and channel.category_id == parent.id:
            return slot, parent, 'keep', _slot_mappings(guild, slot)
    # Alphabetical split: a chat that does not exist yet, or that comes back
    # from the staff-only Game Archive, goes to its letter range.
    archive = channels.archive_category(guild) if channel is not None else None
    returning = channel is None or (archive is not None and channel.category_id == archive.id)
    slot = channels.split_slot(game_name) if channels.split_active(guild) and returning and game_name else None
    if slot:
        parent = dict(splits).get(slot)
        if parent is None:
            raise ValueError(f'The {channels.range_label(slot)} category is missing. Run Split Games by Letter again.')
        return slot, parent, 'keep', _slot_mappings(guild, slot)
    return 1, primary, action, mappings


def _selected(game):
    return bool(game['active'] and game['selectable'])


def _selection_count():
    return sum(_selected(row) for row in db.get_all_games())


def _plan(guild, actor, game_id, visible, *, missing_chat_only=False):
    if not authorized(guild, actor):
        raise ValueError('Administrator access is required.')
    game = db.get_game_by_id(game_id)
    if not game:
        raise ValueError('This game is no longer in the library.')
    if not guild.me or not guild.me.guild_permissions.manage_channels or not guild.me.guild_permissions.manage_roles:
        raise ValueError('The bot needs Manage Channels and Manage Roles for game-channel visibility.')
    if visible and any(game['name'] in db.franchise_variants(secondary) and db.franchise_source_id(source)
                       for source, _, secondary, _ in db.GAME_FRANCHISES):
        raise ValueError('This variant belongs to the grouped franchise. Use the shared game instead.')
    if visible and not _selected(game) and _selection_count() >= config.GAME_SELECTABLE_LIMIT:
        raise ValueError('The selectable game limit is reached. Hide another game before showing this one.')
    role, role_action = _role(guild, game, visible)
    channel, hints = _channel(guild, game)
    if visible and channel is None and _selection_count() > config.GAME_SELECTABLE_LIMIT:
        raise ValueError('Reduce the selectable catalog to the configured limit before creating more game chats.')
    if missing_chat_only:
        if (actor.id != guild.owner_id or not game['active'] or not game['selectable']
                or channel is not None or hints or role_action != 'keep' or role is None
                or db.get_setting(channels.hidden_key(guild, game_id)) == '1'):
            raise ValueError('Game or owner policy changed. Review missing chats again.')
        if any(isinstance(c, discord.TextChannel) and c.name == channels.slug(game['name'])
               for c in guild.channels):
            raise ValueError('A matching chat name exists. Review its ownership individually.')
    _validate_access(guild, role, channel)
    slot, parent, category_action, mappings = _destination(guild, channel, game['name']) if visible else (1, None, 'keep', ())
    if visible and channel is None and db.get_setting(f'game_channel_removed:{guild.id}:{game_id}') == '1':
        raise ValueError('This game chat was deliberately removed. Review explicit recreation before showing it.')
    if visible and channel is None:
        if db.get_setting(f'game_channel_creation:{guild.id}:{game_id}'):
            raise ValueError('A previous channel creation needs review. No duplicate will be created.')
    if visible and any(c.name == channels.slug(game['name']) and (channel is None or c.id != channel.id)
                       for p in ([parent] if parent else []) + [p for _, p in channels.overflow_categories(guild)]
                       for c in p.channels):
        raise ValueError('A same-named channel is already present. Review its ownership before linking it.')
    entering = visible and (channel is None or parent is None or channel.category_id != parent.id)
    if entering and parent and channels.child_count(guild, parent) >= CATEGORY_LIMIT:
        raise ValueError('Games already contains 50 channels, including hidden ones. Free space or use Split Games by Letter.')
    if visible and channel is None and channel_inventory.total_count(guild) + int(category_action == 'create') >= SERVER_CHANNEL_LIMIT:
        raise ValueError('The server channel limit leaves no space for this game chat.')
    role_signature = (role.id, role.name, role.permissions.value, role.position) if role else None
    return dict(guild_id=guild.id, actor_id=actor.id, game=game, visible=bool(visible),
                channel_id=channel.id if channel else None, channel_signature=_signature(channel),
                hints=hints, parent_id=parent.id if parent else None, parent_signature=_signature(parent),
                category_action=category_action, category_slot=slot, missing_chat_only=missing_chat_only,
                parent_name=parent.name if parent else _label(guild, slot),
                mappings=mappings, role_action=role_action,
                role_signature=role_signature, created=time.time(),
                override=bool(visible and channel is None and
                    sum(bool(g.get('channel_id')) for g in db.get_all_games()) >= config.GAME_CHANNEL_SOFT_LIMIT))


async def _snapshot(guild):
    # Configuration inventory only. No chat history or member-list scans.
    inventory = await channel_inventory.fetch(guild)
    if inventory.opaque_ids:
        from services.message_reconciliation import runtime_reference_locations
        if any(runtime_reference_locations(ident, '', localized_channel_guild=guild.id)
               for ident in inventory.opaque_ids):
            raise ValueError('Opaque Discord resource has a saved reference; manual review required.')
    return GuildSnapshot(guild, inventory, await guild.fetch_roles())


async def preview(guild, actor, game_id, visible):
    if not authorized(guild, actor):
        raise ValueError('Administrator access is required.')
    return _plan(await _snapshot(guild), actor, game_id, visible)


def description(plan):
    name = discord.utils.escape_mentions(discord.utils.escape_markdown(plan['game']['name']))[:100]
    if not plan['visible']:
        return (f'# Hide {name}\nRemove this game from the selection.\n'
                + ('Hide its existing text channel from game members. Staff can still access it.\n'
                   if plan['channel_id'] else 'No game chat is currently linked; no channel will be created.\n')
                + 'Messages, channel identity and member roles are preserved. Nothing is deleted.')
    parent_name = discord.utils.escape_mentions(discord.utils.escape_markdown(plan['parent_name']))[:100]
    destination = {'create': f'Create the shared **{parent_name}** category.',
                   'link': f'Link the existing category **{parent_name}** and name it 🎮 Games.',
                   'keep': f'Reuse the saved **{parent_name}** category.'}[plan['category_action']]
    room = 'Move/reuse the saved text chat; keep its messages and identity.' if plan['channel_id'] else 'Create one role-gated game text channel.'
    return (f'# Show {name}\n{destination}\n{room}\n'
            f"Game role: { {'keep': 'use existing role', 'link': 'link matching safe role', 'create': 'create a new role'}[plan['role_action']] }. Only this game role and staff will see the chat.\n"
            'No legacy category, LFG or voice channel will be deleted.\n'
            + ('The channel soft limit is reached. Confirm with Create Anyway.' if plan['override'] else 'Confirm to update the game and its channel together.'))


async def _reserved_create(guild, reservation, create):
    with db.connect() as conn:
        if not conn.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)', (reservation, 'reserved')).rowcount:
            raise ValueError('An earlier creation has an unverified result. Review it before retrying.')
    try:
        resource = await create()
    except discord.HTTPException as exc:
        if exc.status in (400, 403):
            with db.connect() as conn:
                conn.execute('DELETE FROM settings WHERE key=?', (reservation,))
        raise
    db.set_setting(reservation, json.dumps({'state': 'CREATED', 'id': resource.id}))
    return resource


def _replace(guild, resource, *, role=False):
    rooms = guild.channels if role else [c for c in guild.channels if c.id != resource.id] + [resource]
    roles = [r for r in guild.roles if r.id != resource.id] + [resource] if role else guild.roles
    return GuildSnapshot(guild.original, rooms, roles, opaque_ids=guild.opaque_channel_ids)


def _label(guild, slot):
    if slot in channels.SPLIT_SLOTS:
        return channels.range_label(slot)
    if slot == 1:
        return channels.PRIMARY_SPLIT_LABEL if channels.split_active(guild) else CATEGORY_NAME
    return f'{CATEGORY_NAME} {slot}'


def _slot_mappings(guild, slot):
    if slot == 1:
        return tuple(db.get_setting(f'managed_category:{guild.id}:{k}') for k in ('games', 'gaming'))
    if slot in channels.SPLIT_SLOTS:
        return (db.get_setting(channels.split_key(guild, slot)),)
    return (db.get_setting(channels.overflow_key(guild, slot)),)


async def _ensure_parent(guild, plan):
    parent = guild.get_channel(plan['parent_id']) if plan['parent_id'] else None
    slot = plan.get('category_slot', 1)
    logical = 'games' if slot == 1 else f'games-{slot}'
    label = _label(guild, slot)
    row = dict(key=f'managed_category:{guild.id}:{logical}', kind='category', name=logical,
               label=label, private=False, parent=None)
    if parent is None:
        if slot != 1:
            raise ValueError('Additional Games categories are no longer created. Review the compact catalog.')
        blank = SimpleNamespace(guild=guild, overwrites={})
        policy = rights(guild, row, blank)
        reservation = f'games_category_creation:{guild.id}' + (f':{slot}' if slot != 1 else '')
        parent = await _reserved_create(guild, reservation,
            lambda: guild.create_category(label, overwrites=policy,
                                          reason='GamerHQ confirmed shared Games setup'))
    persist(guild, row, parent)
    # Do not change existing category permissions or its other child channels.
    if parent.name != label and slot == 1:
        from services.channel_change_service import edit
        result = await edit(parent, name=label, reason='GamerHQ confirmed Games category name')
        if result is not None:
            parent = result
    runtime.save_runtime_state(guild, 'category', logical, runtime.snapshot_category(parent))
    return parent


async def apply(guild, actor, plan, *, override=False, _batch_parent=None):
    if (not authorized(guild, actor) or guild.id != plan['guild_id'] or actor.id != plan['actor_id']
            or time.time() - plan['created'] > 240):
        raise ValueError('This review expired or access changed. Open a fresh preview.')
    game_id, visible = plan['game']['id'], plan['visible']
    async with managed.lock(f'operations:{guild.id}'), channels._guild_locks.setdefault(guild.id, asyncio.Lock()), area_lock(game_id):
        fresh = await _snapshot(guild)
        current = _plan(fresh, actor, game_id, visible, missing_chat_only=plan.get('missing_chat_only', False))
        for field in ('game', 'channel_id', 'channel_signature', 'hints', 'parent_id', 'parent_signature',
                      'category_action', 'category_slot', 'mappings', 'role_action', 'role_signature'):
            if current[field] != plan[field]:
                raise ValueError('The game, role or channel changed. Reopen the preview; nothing was overwritten.')
        if current['override'] and not override:
            raise ValueError('The channel soft limit is reached. Review and choose Create Anyway.')
        role = fresh.get_role(plan['role_signature'][0]) if plan['role_signature'] else None
        channel = fresh.get_channel(plan['channel_id']) if plan['channel_id'] else None
        parent = None
        if visible:
            parent = await _ensure_parent(fresh, plan)
            if _batch_parent is not None:
                # Only our own completed category step can advance later reviews.
                # Save the returned object, not a potentially stale Gateway cache.
                _batch_parent.update(parent_id=parent.id, parent_signature=_signature(parent),
                    parent_name=parent.name, category_action='keep',
                    mappings=_slot_mappings(guild, plan['category_slot']))
            fresh = _replace(fresh, parent)
            if role is None:
                game = plan['game']
                role = await _reserved_create(fresh, f'game_visibility_role_creation:{guild.id}:{game_id}',
                    lambda: fresh.create_role(name=f"{game.get('emoji') or '🎮'} {game['name']}",
                        permissions=discord.Permissions.none(), reason='GamerHQ confirmed visible game role'))
                fresh = _replace(fresh, role, role=True)
            if not assignable(role, fresh):
                raise ValueError('The game role is no longer assignable. Some setup steps may have completed; review again.')
            db.set_game_role(game_id, role.id)
        if not authorized(guild, actor) or (plan.get('missing_chat_only') and actor.id != guild.owner_id):
            raise ValueError('Administrator or owner access changed. No game visibility change was applied.')
        # Save the requested policy before the remote change. A failure is
        # explicit/pending, and repair must not reopen a deliberately hidden room.
        db.set_game_selectable(game_id, visible)
        db.set_setting(channels.hidden_key(guild, game_id), '0' if visible else '1')
        db.set_setting(operation_key(guild, game_id), json.dumps({'state': 'PENDING', 'visible': visible}))
        if visible and channel is None:
            channel = await channels.create_reserved_channel(fresh, db.get_game_by_id(game_id), parent, role,
                reason='GamerHQ confirmed visible game channel')
            fresh = _replace(fresh, channel)
        if channel:
            policy = channels.overwrites(fresh, role, channel, visible=visible)
            kwargs = {}
            if policy != channel.overwrites:
                kwargs['overwrites'] = policy
            if visible:
                if channel.category_id != parent.id:
                    kwargs.update(category=parent, sync_permissions=False)
                if channel.name != channels.slug(plan['game']['name']):
                    kwargs['name'] = channels.slug(plan['game']['name'])
            if kwargs:
                from services.channel_change_service import edit
                updated = await edit(channel, **kwargs, reason='GamerHQ confirmed game visibility')
                if updated is not None:
                    channel = updated
            # Targeted REST verification, not a claim based on the gateway cache.
            verified = await guild.fetch_channel(channel.id)
            if (not isinstance(verified, discord.TextChannel) or verified.overwrites != policy
                    or (visible and (verified.category_id != parent.id or verified.name != channels.slug(plan['game']['name'])))):
                raise ValueError('Discord did not verify the complete change. The request is saved as pending; review again.')
            channel = verified
            with db.connect() as conn:
                conn.execute('UPDATE games SET channel_id=? WHERE id=?', (channel.id, game_id))
                if not plan['game'].get('channel_id') and plan['hints'].get('chat_channel_id'):
                    conn.execute('INSERT OR REPLACE INTO game_legacy_hints VALUES(?,?)', (game_id, json.dumps(plan['hints'])))
                    conn.execute('UPDATE games SET area_enabled=0, category_id=NULL, chat_channel_id=NULL, lfg_channel_id=NULL, clips_channel_id=NULL, memes_channel_id=NULL, create_voice_channel_id=NULL WHERE id=?', (game_id,))
            if visible:
                runtime.save_runtime_state(guild, 'channel', f'game:{game_id}', runtime.snapshot_channel(channel))
                fresh = await _snapshot(guild)
                await channels.sort_channels(fresh)
        db.set_setting(operation_key(guild, game_id), json.dumps({'state': 'DONE', 'visible': visible,
                                                                'channel_id': channel.id if channel else None}))
        await channels.audit(guild, 'Game Shown' if visible else 'Game Hidden', plan['game']['name'])
        return channel


async def sync_preview(guild, actor, *, limit=3):
    """Small owner-selected rollout: first three not-ready visible games by name."""
    if not authorized(guild, actor):
        raise ValueError('Administrator access is required.')
    fresh = await _snapshot(guild)
    plans, blocked, ready = [], [], 0
    for game in db.get_all_games():
        if not game['active'] or not game['selectable']:
            continue
        try:
            plan = _plan(fresh, actor, game['id'], True)
            channel = fresh.get_channel(plan['channel_id']) if plan['channel_id'] else None
            role = fresh.get_role(game['role_id'])
            correct = (role is not None and plan['role_action'] == 'keep' and channel is not None and plan['parent_id'] is not None
                       and channel.category_id == plan['parent_id'] and channel.name == channels.slug(game['name'])
                       and channel.overwrites == channels.overwrites(fresh, role, channel, visible=True)
                       and db.get_setting(channels.hidden_key(guild, game['id'])) != '1'
                       and plan['category_action'] == 'keep')
            pending = json.loads(db.get_setting(operation_key(guild, game['id'])) or '{}').get('state') == 'PENDING'
            if correct and not pending:
                ready += 1
            elif len(plans) < limit:
                plans.append(plan)
        except ValueError as exc:
            blocked.append(f"{game['name']}: {exc}")
    return dict(plans=plans, blocked=blocked, ready=ready)


MAX_BATCH = 50


async def preview_batch(guild, actor, requested, *, expected_games=None):
    """Review explicit game IDs only, never replace the whole visible catalog.

    One fresh inventory for the review; the single-item writer still revalidates
    each item. Project capacity/soft limits across the batch before confirmation.
    """
    if not authorized(guild, actor):
        raise ValueError('Administrator access is required.')
    if not requested or len(requested) > MAX_BATCH:
        raise ValueError(f'Choose between 1 and {MAX_BATCH} games per review.')
    if any(type(gid) is not int or type(value) is not bool for gid, value in requested.items()):
        raise ValueError('Invalid game selection. Reopen the selector.')
    fresh = await _snapshot(guild)
    plans, blocked = [], []
    count = sum(bool(g.get('channel_id')) for g in db.get_all_games())
    new_channels = new_roles = 0
    projected_selected = _selection_count()
    entering = {}
    new_categories = set()
    names = set()
    for gid, visible in requested.items():
        game = db.get_game_by_id(gid)
        name = game['name'] if game else 'Game no longer available'
        try:
            if not game or (not game['active'] and not visible):
                raise ValueError('This game is inactive or unavailable. Review explicit setup.')
            if expected_games is not None and game != expected_games.get(gid):
                raise ValueError('This game changed since you opened the selector. Refresh before changing it.')
            plan = _plan(fresh, actor, gid, visible)
            delta = int(visible) - int(_selected(game))
            if delta > 0 and projected_selected + delta > config.GAME_SELECTABLE_LIMIT:
                raise ValueError('This batch would exceed the selectable game limit. Hide other games first.')
            parent = fresh.get_channel(plan['parent_id']) if plan['parent_id'] else None
            channel = fresh.get_channel(plan['channel_id']) if plan['channel_id'] else None
            adds = int(visible and channel is None)
            enters = int(visible and (channel is None or parent is None or channel.category_id != parent.id))
            role_adds = int(visible and plan['role_action'] == 'create')
            slot = plan['category_slot']
            if visible and (channels.child_count(fresh, parent) if parent else 0) + entering.get(slot, 0) + enters > CATEGORY_LIMIT:
                raise ValueError('This batch would exceed the 50-channel Games category limit, including hidden chats. Use Split Games by Letter.')
            creates_category = visible and plan['category_action'] == 'create'
            if visible and channel_inventory.total_count(fresh) + new_channels + adds + len(new_categories | ({slot} if creates_category else set())) > SERVER_CHANNEL_LIMIT:
                raise ValueError('This batch would exceed the server channel limit.')
            if len(fresh.roles) + new_roles + role_adds > ROLE_LIMIT:
                raise ValueError('This batch would exceed the server role limit.')
            slug = channels.slug(name)
            if visible and slug in names:
                raise ValueError('Another selected game has the same channel name. Review names first.')
            if visible:
                names.add(slug)
            plan['override'] = bool(plan['override'] or (adds and count + new_channels >= config.GAME_CHANNEL_SOFT_LIMIT))
            projected_selected += delta
            new_channels += adds
            new_roles += role_adds
            entering[slot] = entering.get(slot, 0) + enters
            if creates_category:
                new_categories.add(slot)
            plans.append(plan)
        except ValueError as exc:
            blocked.append(dict(game_id=gid, name=name, visible=visible, reason=str(exc)))
    return dict(guild_id=guild.id, actor_id=actor.id, created=time.time(), used=False,
                plans=plans, blocked=blocked, override=any(p['override'] for p in plans))


async def apply_batch(guild, actor, draft, *, override=False, progress=None):
    """Run only the reviewed ready items through the existing safe writer.

    Non-atomic by design: per-game persisted operations retain partial outcomes.
    Never retry an uncertain creation automatically or silently accept a newer
    game/channel/role configuration. Other games are never hidden by omission.
    """
    if (not authorized(guild, actor) or guild.id != draft['guild_id']
            or actor.id != draft['actor_id'] or draft['used']
            or (draft.get('owner_only') and actor.id != guild.owner_id)
            or time.time() - draft['created'] > 240):
        raise ValueError('This batch review expired, was used, or access changed. Open a fresh review.')
    if draft['override'] and not override:
        raise ValueError('This batch exceeds the channel soft limit. Confirm the explicit override first.')
    draft['used'] = True  # Claim before the first await; repeated clicks cannot run twice.
    parent_context, results = {}, []
    for index, original in enumerate(draft['plans']):
        plan = copy.deepcopy(original)
        # Confirmed in time above. A long batch must not expire halfway; apply()
        # still compares every game, role and channel with the review.
        plan['created'] = time.time()
        context = parent_context.setdefault(plan['category_slot'], {})
        if plan['visible'] and context:
            plan.update(copy.deepcopy(context))
        result = dict(game_id=plan['game']['id'], name=plan['game']['name'], visible=plan['visible'])
        try:
            channel = await apply(guild, actor, plan, override=override, _batch_parent=context)
            result.update(ok=True, channel_id=channel.id if channel else None,
                          reason='Shown / channel ready' if plan['visible'] else 'Hidden; messages preserved')
        except (ValueError, discord.HTTPException) as exc:
            result.update(ok=False, reason=str(exc) if isinstance(exc, ValueError) else
                          'Discord could not verify this change. Review the game; some steps may have completed.')
        except Exception as exc:
            logging.getLogger(__name__).warning('Game visibility batch stopped guild=%s error=%s', guild.id, type(exc).__name__)
            result.update(ok=False, reason='Unexpected error. Review this game before retrying; some steps may have completed.')
            results.append(result)
            for remaining in draft['plans'][index + 1:]:
                results.append(dict(game_id=remaining['game']['id'], name=remaining['game']['name'],
                    visible=remaining['visible'], ok=False, reason='Not attempted after an unexpected error.'))
            break
        results.append(result)
        if progress:
            try:
                await progress(index + 1, len(draft['plans']))
            except discord.HTTPException:
                pass  # A progress edit failure does not change the operation result.
    return results

# Initial catalog setup is role-only. A chat remains a separate reviewed
# resource operation, including for popular games.
def default_role_only_key(guild, game_id):
    return f'game_default_role_only:{guild.id}:{game_id}'


# Curated default selection: 142 PatchBot games (Warhammer 40,000 grouped 2026-12-21) (owner 2026-12-20: about
# 145-150 game chats, series merged). The full seed remains in the library.
DEFAULT_COMPACT_NAMES = frozenset((
    "7 Days to Die",
    "Age of Empires II",
    "Albion Online",
    "American Truck Simulator",
    "Among Us",
    "Apex Legends",
    "ARC Raiders",
    "ARK: Survival Ascended",
    "Arma Reforger",
    "ARMORED CORE VI: Fires of Rubicon",
    "Astroneer",
    "Baldur's Gate 3",
    "Battlefield",
    "BeamNG.drive",
    "Black Desert Online",
    "Borderlands 4",
    "Brawlhalla",
    "Call of Duty: Warzone",
    "Civilization VII",
    "Conan Exiles",
    "Counter-Strike 2",
    "Crimson Desert",
    "Cyberpunk 2077",
    "DayZ",
    "Deadlock",
    "Deep Rock Galactic",
    "Delta Force",
    "Destiny 2",
    "Diablo IV",
    "Don't Starve Together",
    "Dota 2",
    "Dune: Awakening",
    "EA Sports FC",
    "Elden Ring",
    "Enshrouded",
    "Euro Truck Simulator 2",
    "EVE Online",
    "Factorio",
    "Fall Guys",
    "Fallout 76",
    "Farming Simulator 25",
    "Final Fantasy XIV",
    "Formula 1",
    "Fortnite",
    "Forza Horizon",
    "Garry's Mod",
    "Genshin Impact",
    "Grounded 2",
    "GTA Online",
    "Guild Wars 2",
    "Hades II",
    "Hearthstone",
    "Hearts of Iron IV",
    "Hell Let Loose",
    "Helldivers 2",
    "Heroes of the Storm",
    "Honkai: Star Rail",
    "Hunt: Showdown 1896",
    "Hytale",
    "ICARUS",
    "iRacing",
    "Kingdom Come: Deliverance II",
    "League of Legends",
    "Lethal Company",
    "Lost Ark",
    "Manor Lords",
    "MapleStory",
    "Marathon",
    "Marvel Rivals",
    "Microsoft Flight Simulator",
    "Minecraft",
    "Monster Hunter Wilds",
    "Mortal Kombat 1",
    "Mount & Blade II: Bannerlord",
    "NARAKA: BLADEPOINT",
    "New World",
    "No Man's Sky",
    "osu!",
    "Overwatch 2",
    "Palworld",
    "Path of Exile 2",
    "PAYDAY 3",
    "PEAK",
    "Phasmophobia",
    "Project Zomboid",
    "PUBG: Battlegrounds",
    "R.E.P.O.",
    "Raft",
    "Rainbow Six Siege",
    "Ready or Not",
    "Red Dead Redemption 2",
    "REMATCH",
    "RimWorld",
    "Risk of Rain 2",
    "Roblox",
    "Rocket League",
    "RuneScape",
    "Rust",
    "S.T.A.L.K.E.R. 2: Heart of Chornobyl",
    "Satisfactory",
    "SCUM",
    "Sea of Thieves",
    "skate.",
    "Slay the Spire 2",
    "SMITE 2",
    "Sons of the Forest",
    "Space Engineers",
    "Squad",
    "Star Citizen",
    "Star Wars: The Old Republic",
    "StarCraft II",
    "Stardew Valley",
    "Starfield",
    "Stellaris",
    "Subnautica",
    "Supermarket Simulator",
    "Team Fortress 2",
    "Teamfight Tactics",
    "Tekken 8",
    "Terraria",
    "The Division 2",
    "The Elder Scrolls Online",
    "THE FINALS",
    "The First Descendant",
    "The Outlast Trials",
    "The Sims 4",
    "THRONE AND LIBERTY",
    "Total War: Warhammer III",
    "V Rising",
    "Valheim",
    "Valorant",
    "Vermintide 2",
    "VRChat",
    "War Thunder",
    "Warframe",
    "Warhammer 40,000: Dawn of War IV",
    "Where Winds Meet",
    "World of Tanks",
    "World of Warcraft",
    "World of Warships",
    "Wuthering Waves",
    "Zenless Zone Zero",
))


# Games without PatchBot news plus the Age of Empires IV variant (owner
# decision 2026-12-20: hide, keep history). Only named reserve titles may be
# proposed for hiding; custom games are never
# hidden merely because they are absent from the preset.
COMPACT_RESERVE_NAMES = frozenset((
    "Age of Empires IV",
    "Brawl Stars",
    "Call of Duty: Mobile",
    "Clash of Clans",
    "Clash Royale",
    "Dead by Daylight",
    "Escape from Tarkov",
    "League of Legends: Wild Rift",
    "Mobile Legends: Bang Bang",
    "Party Animals",
    "Pokémon GO",
    "Street Fighter 6",
    "Warcraft III",
    "Warhammer 40,000: Darktide",
    "Warhammer 40,000: Space Marine 2",
))


def compact_selection_requests(guild, games):
    """Hide games without PatchBot news, show archived games that have them.

    Hides come first, they free selection slots for the shows. Untouched catalog
    rows are left to Initialize Default Games.
    """
    names = default_catalog_names()
    requests = {g['id']: False for g in games if _selected(g) and g['name'] in COMPACT_RESERVE_NAMES}
    for game in games:
        if len(requests) >= MAX_BATCH:
            break
        if game['name'] in names and not _selected(game) and not untouched_default(guild, game, names):
            requests[game['id']] = True
    return requests


def default_catalog_names():
    with db.SEED_PATH.open(encoding='utf-8') as source:
        return DEFAULT_COMPACT_NAMES & {row['name'] for row in json.load(source)['games']}


def untouched_default(guild, game, names):
    gid = game['id']
    return (game['name'] in names and not game['active'] and not game['selectable']
            and not any(game.get(field) for field in ('role_id', 'channel_id', 'area_enabled',
                'category_id', 'chat_channel_id', 'memes_channel_id', 'clips_channel_id',
                'lfg_channel_id', 'create_voice_channel_id'))
            and not channels.legacy_hints(game)
            and db.get_setting(channels.hidden_key(guild, gid)) not in ('1',)
            and not db.get_setting(operation_key(guild, gid))
            and not db.get_setting(f'game_channel_removed:{guild.id}:{gid}')
            and not db.get_setting(f'game_channel_creation:{guild.id}:{gid}')
            and not db.get_setting(default_role_only_key(guild, gid)))


def _default_role_plan(guild, actor):
    if not authorized(guild, actor) or actor.id != guild.owner_id:
        raise ValueError('Only the server owner can initialize default game roles.')
    if not guild.me or not guild.me.guild_permissions.manage_roles:
        raise ValueError('The bot needs Manage Roles to initialize default game roles.')
    names = default_catalog_names()
    plans, blocked, seen = [], [], set()
    creates = 0
    available = max(0, config.GAME_SELECTABLE_LIMIT - _selection_count())
    for game in db.get_all_games():
        if len(plans) >= available:
            break
        if not untouched_default(guild, game, names):
            continue
        gid = game['id']
        try:
            if db.get_setting(f'game_visibility_role_creation:{guild.id}:{gid}'):
                raise ValueError('Previous role creation requires review.')
            role, action = _role(guild, game, True)
            name = f"{game.get('emoji') or '🎮'} {game['name']}"
            if name.casefold() in seen:
                raise ValueError('Another game has the same role name.')
            if len(guild.roles) + creates + int(action == 'create') > ROLE_LIMIT:
                raise ValueError(ROLE_LIMIT_REASON)
            signature = (role.id, role.name, role.permissions.value, role.position) if role else None
            seen.add(name.casefold())
            creates += int(action == 'create')
            plans.append(dict(game=game, role_name=name, role_action=action, role_signature=signature))
        except ValueError as exc:
            blocked.append(dict(name=game['name'], reason=str(exc)))
    return dict(guild_id=guild.id, actor_id=actor.id, plans=plans, blocked=blocked,
                roles_now=len(guild.roles), roles_after=len(guild.roles) + creates)


async def preview_default_roles(guild, actor):
    if not authorized(guild, actor) or actor.id != guild.owner_id:
        raise ValueError('Only the server owner can initialize default game roles.')
    draft = _default_role_plan(await _snapshot(guild), actor)
    return {**draft, 'created': time.time(), 'used': False}


def default_roles_description(draft):
    from collections import Counter
    counts = Counter(p['role_action'] for p in draft['plans'])
    lines = ['# Initialize default games',
        f"Make {len(draft['plans'])} untouched catalog games selectable.",
        f"Create roles: {counts['create']} · Link safe existing roles: {counts['link']}",
        'Text channels: 0. Existing member roles, chats and hidden games stay unchanged.',
        f'Curated default selection: maximum {config.GAME_SELECTABLE_LIMIT} selectable games.',
        'Only reviewed, untouched catalog entries are included.']
    # Owner wish 2026-12-20: check Discord's role limit before creating anything.
    if 'roles_now' in draft:
        lines.append(f"Server roles: {draft['roles_now']} now → {draft['roles_after']} after (Discord limit {ROLE_LIMIT}).")
    over = sum(row['reason'] == ROLE_LIMIT_REASON for row in draft['blocked'])
    if over:
        lines.append(f'⚠️ Role limit reached: {over} games get no role. Hide games or remove unused roles first.')
    for plan in [p for p in draft['plans'] if p['role_action'] == 'link'][:8]:
        lines.append('Link: ' + discord.utils.escape_markdown(plan['role_name'])[:100])
    if counts['link'] > 8:
        lines.append(f"… {counts['link'] - 8} more safe matching roles.")
    for row in draft['blocked'][:5]:
        lines.append('Review: ' + discord.utils.escape_markdown(row['name'])[:80] + ' — ' + row['reason'])
    if len(draft['blocked']) > 5:
        lines.append(f"… {len(draft['blocked']) - 5} more blocked games.")
    lines.append('Nothing changes until you confirm.')
    return '\n'.join(lines)[:1950]


async def apply_default_roles(guild, actor, draft):
    if (not authorized(guild, actor) or actor.id != guild.owner_id
            or guild.id != draft['guild_id'] or actor.id != draft['actor_id']
            or draft['used'] or time.time() - draft['created'] > 240):
        raise ValueError('This review expired, was used, or access changed.')
    draft['used'] = True
    results = []
    async with managed.lock(f'operations:{guild.id}'), channels._guild_locks.setdefault(guild.id, asyncio.Lock()):
        fresh = await _snapshot(guild)
        current = _default_role_plan(fresh, actor)
        if any(current[key] != draft[key] for key in ('plans', 'blocked')):
            raise ValueError('The catalog or role inventory changed. Open a fresh review.')
        names = default_catalog_names()
        for plan in draft['plans']:
            game = plan['game']
            gid = game['id']
            async with area_lock(gid):
                try:
                    if not authorized(guild, actor) or actor.id != guild.owner_id:
                        raise ValueError('Owner access changed.')
                    now = db.get_game_by_id(gid)
                    if _selection_count() >= config.GAME_SELECTABLE_LIMIT:
                        raise ValueError('The selectable game limit is reached.')
                    if now != game or not untouched_default(guild, now, names):
                        raise ValueError('Game policy changed.')
                    role, action = _role(fresh, now, True)
                    signature = (role.id, role.name, role.permissions.value, role.position) if role else None
                    if action != plan['role_action'] or signature != plan['role_signature']:
                        raise ValueError('Game role review changed.')
                    if role is None:
                        role = await _reserved_create(fresh, f'game_visibility_role_creation:{guild.id}:{gid}',
                            lambda: fresh.create_role(name=plan['role_name'], permissions=discord.Permissions.none(),
                                reason='GamerHQ confirmed default game selection setup'))
                        fresh = _replace(fresh, role, role=True)
                    if not assignable(role, fresh) or not authorized(guild, actor):
                        raise ValueError('Game role or owner access changed.')
                    with db.connect() as conn:
                        conn.execute('BEGIN IMMEDIATE')
                        updated = conn.execute(
                            'UPDATE games SET role_id=?,active=1,selectable=1 WHERE id=? AND active=0 AND selectable=0 AND role_id IS NULL',
                            (role.id, gid))
                        if updated.rowcount != 1:
                            raise ValueError('Game state changed; role mapping needs review.')
                        conn.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                            (default_role_only_key(guild, gid), '1'))
                    results.append(dict(name=game['name'], ok=True))
                except (ValueError, discord.HTTPException, TimeoutError):
                    results.append(dict(name=game['name'], ok=False))
                    break  # Keep partial state and never automatically repeat an uncertain create.
    if results:
        await channels.audit(guild, 'Default Game Roles',
            f"{sum(row['ok'] for row in results)} of {len(draft['plans'])} reviewed games initialized; no channels created.")
    return results


async def preview_missing_chats(guild, actor, *, limit=20):
    """One explicitly reviewed capacity-bounded wave of existing selectable games."""
    if not authorized(guild, actor) or actor.id != guild.owner_id:
        raise ValueError('Only the server owner can initialize all game chats.')
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError('Review between 1 and 20 missing chats per batch.')
    if _selection_count() > config.GAME_SELECTABLE_LIMIT:
        raise ValueError('Reduce the selectable catalog to the configured limit before initializing missing chats.')
    fresh = await _snapshot(guild)
    plans, blocked = [], []
    ready = 0
    count = sum(bool(g.get('channel_id')) for g in db.get_all_games())
    slot = None
    slugs = set()
    for game in sorted(db.get_all_games(), key=lambda row: row['name'].casefold()):
        if not game['active'] or not game['selectable']:
            continue
        if game.get('channel_id'):
            ready += 1
            continue
        if db.get_setting(channels.hidden_key(guild, game['id'])) == '1':
            continue
        try:
            plan = _plan(fresh, actor, game['id'], True, missing_chat_only=True)
            if plan['role_action'] != 'keep' or plan['channel_id'] or plan['hints']:
                raise ValueError('Review the existing role or legacy chat individually.')
            parent = fresh.get_channel(plan['parent_id']) if plan['parent_id'] else None
            capacity = CATEGORY_LIMIT - (channels.child_count(fresh, parent) if parent else 0)
            capacity = min(capacity, SERVER_CHANNEL_LIMIT - channel_inventory.total_count(fresh)
                           - int(plan['category_action'] == 'create'), limit)
            if len(plans) >= capacity or (slot is not None and slot != plan['category_slot']):
                continue
            slug = channels.slug(game['name'])
            if slug in slugs or any(c.name == slug and isinstance(c, discord.TextChannel)
                                     for c in fresh.channels):
                raise ValueError('A matching chat name exists. Review its ownership individually.')
            slugs.add(slug)
            slot = plan['category_slot']
            plan['override'] = count + len(plans) >= config.GAME_CHANNEL_SOFT_LIMIT
            plans.append(plan)
        except ValueError as exc:
            blocked.append(dict(game_id=game['id'], name=game['name'], reason=str(exc)))
    return dict(guild_id=guild.id, actor_id=actor.id, created=time.time(), used=False,
                plans=plans, blocked=blocked, ready=ready,
                override=any(p['override'] for p in plans))


async def apply_missing_chats(guild, actor, draft, *, progress=None):
    if actor.id != guild.owner_id or not authorized(guild, actor):
        raise ValueError('Only the server owner can initialize all game chats.')
    return await apply_batch(guild, actor, draft, override=draft['override'], progress=progress)


# Reuse an existing verified overflow category instead of deleting chat history
# or creating an additional category. Selection changes remain in the existing
# visibility batch flow; this action only rearranges already-reviewed chats.
ARCHIVE_NAME = '📁 Game Archive'


def _compact_layout(guild, actor):
    if not authorized(guild, actor) or actor.id != guild.owner_id:
        raise ValueError('Only the server owner can review the compact Games layout.')
    if not guild.me or not guild.me.guild_permissions.manage_channels or not guild.me.guild_permissions.manage_roles:
        raise ValueError('Host channel and role permissions need review.')
    if _selection_count() > config.GAME_SELECTABLE_LIMIT:
        raise ValueError('Hide the games you no longer want first; reduce the selectable catalog to the configured limit.')
    if channels.split_active(guild):
        raise ValueError('Games are split by letter. The compact layout is for one Games category only.')
    primary, action, mappings = _category_plan(guild)
    if not primary or action != 'keep':
        raise ValueError('Link the existing primary Games category before compacting it.')
    extra = channels.overflow_categories(guild)
    archive = channels.archive_category(guild)
    if len(extra) > 1 or (extra and archive):
        raise ValueError('Multiple overflow/archive destinations need individual owner review.')
    if extra:
        slot, archive = extra[0]
    else:
        slot = None
    if not archive or archive.id == primary.id:
        raise ValueError('No verified separate Games overflow or archive destination is available.')
    if any(p.id != archive.id and alias(p.name) == alias(ARCHIVE_NAME) for p in guild.categories):
        raise ValueError('Another Game Archive category exists; review its ownership.')
    logical = f'games-{slot}' if slot is not None else 'game-archive'
    if runtime.category_mapping(guild, archive.id) != logical:
        raise ValueError('The archive destination has conflicting category ownership.')
    games = db.get_all_games()
    by_channel = {}
    for game in games:
        cid = game.get('channel_id')
        if cid:
            if cid in by_channel:
                raise ValueError('A game chat has duplicate ownership.')
            by_channel[cid] = game
    rooms = [c for c in guild.channels if getattr(c, 'category_id', None) in (primary.id, archive.id)]
    if any(c.id not in by_channel for c in rooms if c.category_id == archive.id):
        raise ValueError('Overflow contains an unrelated channel; review it individually before compacting.')
    moves, verified = [], []
    for room in sorted(rooms, key=lambda c: c.id):
        game = by_channel.get(room.id)
        if not game:
            continue  # preserve unrelated primary utility channels
        if not isinstance(room, discord.TextChannel):
            raise ValueError('A mapped game chat is not a text channel.')
        role, mode = _role(guild, game, _selected(game))
        if not role or mode != 'keep':
            raise ValueError(f"{game['name']}: review the game role before compacting.")
        _validate_access(guild, role, room)
        selected = _selected(game)
        hidden = db.get_setting(channels.hidden_key(guild, game['id']))
        if hidden not in ('0', '1') or (hidden == '1') == selected:
            raise ValueError(f"{game['name']}: confirm its visibility before moving the chat.")
        if room.overwrites != channels.overwrites(guild, role, room, visible=selected):
            raise ValueError(f"{game['name']}: verify its access policy before moving the chat.")
        target = primary if selected else archive
        row = dict(game=game, channel_id=room.id, signature=_signature(room),
                   role_signature=(role.id, role.name, role.permissions.value, role.position),
                   target=target.id)
        verified.append(row)
        if room.category_id != target.id:
            channels.dependencies(game['id'], room.id)
            moves.append(row)
    for game in games:
        if _selected(game) and game.get('channel_id') and game['channel_id'] not in {r['channel_id'] for r in verified}:
            raise ValueError(f"{game['name']}: mapped chat outside the reviewed categories.")
    # Archive hidden rooms first, freeing physical capacity in the primary.
    moves.sort(key=lambda row: (row['target'] != archive.id, row['game']['name'].casefold()))
    into_archive = sum(row['target'] == archive.id for row in moves)
    into_primary = len(moves) - into_archive
    if (channels.child_count(guild, archive) + into_archive > CATEGORY_LIMIT
            or channels.child_count(guild, primary) - into_archive + into_primary > CATEGORY_LIMIT):
        raise ValueError('Physical category capacity is insufficient for a safe move. Review the catalog and unrelated channels.')
    # Refuse unknown category-level view grants. No new member access is needed.
    known = {guild.default_role.id, guild.me.id, *(r.id for r in guild.roles if is_staff(r))}
    if any(o.view_channel is True and t.id not in known for t, o in archive.overwrites.items()):
        raise ValueError('Overflow has additional category access grants; review them first.')
    policy = channels.overwrites(guild, None, archive, visible=False)
    return dict(guild_id=guild.id, actor_id=actor.id, primary_id=primary.id,
                archive_id=archive.id, overflow_slot=slot, primary_signature=_signature(primary),
                archive_signature=_signature(archive), mappings=mappings,
                archive_policy=sorted((t.id, *[p.value for p in o.pair()]) for t, o in policy.items()),
                children=sorted((c.id, c.category_id) for c in rooms),
                selected_count=_selection_count(), verified=verified, moves=moves,
                rename=archive.name != ARCHIVE_NAME or archive.overwrites != policy or slot is not None)


async def preview_compact_layout(guild, actor):
    draft = _compact_layout(await _snapshot(guild), actor)
    return {**draft, 'created': time.time(), 'used': False}


def compact_layout_description(draft):
    lines = ['# Compact Games layout',
             f"Selectable games: {draft['selected_count']}/{config.GAME_SELECTABLE_LIMIT}",
             'Keep one member-facing Games category. Reuse the reviewed overflow as a private Game Archive.',
             'Existing roles, game IDs, messages and channel IDs stay intact. No channel or category is deleted.']
    for row in draft['moves']:
        target = 'Game Archive (staff only)' if row['target'] == draft['archive_id'] else 'Games'
        lines.append('• ' + discord.utils.escape_markdown(row['game']['name']) + ' → ' + target)
    if draft['rename']:
        lines.append('Rename/restrict the reviewed overflow category after all active chats have left.')
    return '\n'.join(lines)


async def apply_compact_layout(guild, actor, draft):
    if (guild.id != draft['guild_id'] or actor.id != draft['actor_id'] or draft['used']
            or actor.id != guild.owner_id or not authorized(guild, actor)
            or time.time() - draft['created'] > 240):
        raise ValueError('This layout review expired, was used, or owner access changed.')
    draft['used'] = True
    async with managed.lock(f'operations:{guild.id}'), channels._guild_locks.setdefault(guild.id, asyncio.Lock()), AsyncExitStack() as locks:
        for gid in sorted(row['game']['id'] for row in draft['verified']):
            await locks.enter_async_context(area_lock(gid))
        fresh = await _snapshot(guild)
        current = _compact_layout(fresh, actor)
        if any(current[key] != draft[key] for key in current):
            raise ValueError('The reviewed Games layout changed. Open a fresh preview.')
        for row in current['moves']:
            fresh = await _snapshot(guild)
            if not authorized(guild, actor) or actor.id != guild.owner_id:
                raise ValueError('Owner access changed. Open a fresh preview.')
            game = db.get_game_by_id(row['game']['id'])
            room = fresh.get_channel(row['channel_id'])
            parent = fresh.get_channel(row['target'])
            if (game != row['game'] or not room or _signature(room) != row['signature']
                    or not isinstance(parent, discord.CategoryChannel)
                    or channels.child_count(fresh, parent) >= CATEGORY_LIMIT):
                raise ValueError('A reviewed channel or destination changed. Some moves may be complete; reopen the preview.')
            role, mode = _role(fresh, game, _selected(game))
            if mode != 'keep' or not role or (role.id, role.name, role.permissions.value, role.position) != row['role_signature']:
                raise ValueError('The game role changed. Reopen the preview.')
            channels.dependencies(game['id'], room.id)
            policy = channels.overwrites(fresh, role, room, visible=_selected(game))
            if room.overwrites != policy:
                raise ValueError('Game access changed. Reopen the preview.')
            from services.channel_change_service import edit
            await edit(room, category=parent, sync_permissions=False, overwrites=policy,
                       reason='GamerHQ confirmed compact Games layout')
            observed = await guild.fetch_channel(room.id)
            if (observed.id != room.id or observed.category_id != parent.id
                    or observed.name != room.name or observed.overwrites != policy):
                raise ValueError('Discord did not verify the move. Reopen the preview; no channel was deleted.')
            runtime.save_runtime_state(guild, 'channel', f"game:{game['id']}", runtime.snapshot_channel(observed))
        fresh = await _snapshot(guild)
        final = _compact_layout(fresh, actor)
        if (final['moves'] or final['archive_id'] != current['archive_id']
                or final['primary_id'] != current['primary_id']
                or final['archive_signature'] != current['archive_signature']
                or final['archive_policy'] != current['archive_policy']
                or final['overflow_slot'] != current['overflow_slot']
                or final['mappings'] != current['mappings']
                or final['selected_count'] != current['selected_count']
                or [(r['game'], r['channel_id'], r['target']) for r in final['verified']]
                    != [(r['game'], r['channel_id'], r['target']) for r in current['verified']]):
            raise ValueError('Layout verification changed; review remaining work before retiring overflow.')
        archive = fresh.get_channel(final['archive_id'])
        policy = channels.overwrites(fresh, None, archive, visible=False)
        if final['rename']:
            from services.channel_change_service import edit
            await edit(archive, name=ARCHIVE_NAME, overwrites=policy,
                       reason='GamerHQ confirmed private game archive')
            verified = await guild.fetch_channel(archive.id)
            if verified.name != ARCHIVE_NAME or verified.overwrites != policy:
                raise ValueError('Private archive could not be verified. Reopen the preview.')
            # Verify all child permissions after potential category sync changes.
            post = await _snapshot(guild)
            after = _compact_layout(post, actor)
            if after['moves'] or after['archive_id'] != archive.id or after['children'] != final['children']:
                raise ValueError('Archive children changed. Review before retiring the overflow mapping.')
            if final['overflow_slot'] is not None:
                key = channels.overflow_key(guild, final['overflow_slot'])
                with db.connect() as conn:
                    conn.execute('BEGIN IMMEDIATE')
                    old = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
                    if not old or old['value'] != str(archive.id) or conn.execute(
                            'SELECT 1 FROM settings WHERE key=? AND value!=?', (channels.archive_key(guild), str(archive.id))).fetchone():
                        raise ValueError('Archive mapping changed. Reopen the preview.')
                    conn.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                                 (channels.archive_key(guild), str(archive.id)))
                    conn.execute('DELETE FROM settings WHERE key=?', (key,))
                    conn.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                                 (f"managed_category_removed:{guild.id}:games-{final['overflow_slot']}", '1'))
            runtime.save_runtime_state(guild, 'category', 'game-archive', runtime.snapshot_category(verified))
        fresh = await _snapshot(guild)
        verified = _compact_layout(fresh, actor)
        if verified['moves'] or verified['rename'] or verified['overflow_slot'] is not None:
            raise ValueError('Compact layout is not fully verified. Reopen the review.')
        for row in verified['verified']:
            room = fresh.get_channel(row['channel_id'])
            runtime.save_runtime_state(guild, 'channel', f"game:{row['game']['id']}", runtime.snapshot_channel(room))
        await channels.sort_channels(fresh)
        await channels.audit(guild, 'Compact Games Layout', f"{len(current['moves'])} reviewed chat moves; history preserved.")
        return len(current['moves'])


def _franchise_plan(guild, actor, source):
    """Review only fixed franchise pairs; no member role transfer or row deletion."""
    if not authorized(guild, actor) or actor.id != guild.owner_id:
        raise ValueError('Only the server owner can review franchise grouping.')
    mapping = next((row for row in db.GAME_FRANCHISES if row[0] == source), None)
    if mapping is None:
        raise ValueError('Unknown franchise.')
    source, name, secondary, aliases = mapping
    saved_id = db.franchise_source_id(source)
    game = db.get_game_by_id(saved_id) if saved_id else db.get_game_by_name(source)
    if not game or game['name'] != (name if saved_id else source) or not _selected(game):
        raise ValueError('The canonical game is missing, hidden or its grouping mapping changed.')
    collision = db.get_game_by_name(name)
    if collision and collision['id'] != game['id']:
        raise ValueError('A separate franchise library entry already exists; review it individually.')
    if saved_id and db.get_game_by_name(source):
        raise ValueError('The original game name was recreated. Review the duplicate.')
    variants = [v for v in map(db.get_game_by_name, db.franchise_variants(secondary)) if v]
    for variant in variants:
        if variant['selectable']:
            raise ValueError('Hide the secondary variant using Review Compact Catalog first.')
        if variant.get('channel_id'):
            secondary_chat, _ = _channel(guild, variant)
            secondary_role, _ = _role(guild, variant, False)
            _validate_access(guild, secondary_role, secondary_chat)
            if (db.get_setting(channels.hidden_key(guild, variant['id'])) != '1'
                    or secondary_chat.overwrites != channels.overwrites(guild, secondary_role, secondary_chat, visible=False)):
                raise ValueError('Verify the secondary variant is hidden before grouping.')
    variant = variants[0] if variants else None
    if not guild.me or not guild.me.guild_permissions.manage_roles or not guild.me.guild_permissions.manage_channels:
        raise ValueError('Host channel and role permissions need review.')
    role, mode = _role(guild, game, True)
    room, hints = _channel(guild, game)
    if (not role or mode != 'keep' or not room or not game.get('channel_id')
            or room.id != game['channel_id'] or hints):
        raise ValueError('Set up the canonical game role and chat before grouping.')
    if room.category_id not in {p.id for p in channels.all_categories(guild)}:
        raise ValueError('Canonical chat is outside the verified Games categories.')
    _validate_access(guild, role, room)
    if room.overwrites != channels.overwrites(guild, role, room, visible=True):
        raise ValueError('Verify canonical game access before grouping.')
    expected_role = f"{game.get('emoji') or '🎮'} {name}"
    old_role = f"{game.get('emoji') or '🎮'} {source}"
    expected_channel = channels.slug(name)
    if role.name not in (old_role, expected_role) or room.name not in (channels.slug(source), expected_channel):
        raise ValueError('Existing role or chat name differs from the reviewed franchise names.')
    if any(r.id != role.id and r.name.casefold() == expected_role.casefold() for r in guild.roles):
        raise ValueError('Another Discord role already uses the franchise name.')
    if any(c.id != room.id and c.name == expected_channel for c in guild.channels):
        raise ValueError('Another Discord channel already uses the franchise name.')
    return dict(guild_id=guild.id, actor_id=actor.id, source=source, name=name,
                secondary=secondary, aliases=aliases, game=game, variant=variant, variants=variants,
                saved_id=saved_id, role_signature=(role.id, role.name, role.permissions.value, role.position),
                channel_signature=_signature(room), role_name=expected_role, channel_name=expected_channel,
                complete=bool(saved_id and role.name == expected_role and room.name == expected_channel))


async def preview_franchise(guild, actor, source):
    return {**_franchise_plan(await _snapshot(guild), actor, source), 'created': time.time(), 'used': False}


async def apply_franchise(guild, actor, draft):
    if (not authorized(guild, actor) or actor.id != guild.owner_id or actor.id != draft['actor_id']
            or guild.id != draft['guild_id'] or draft['used'] or time.time()-draft['created'] > 240):
        raise ValueError('This franchise review expired, was used, or owner access changed.')
    draft['used'] = True
    async with managed.lock(f'operations:{guild.id}'), channels._guild_locks.setdefault(guild.id, asyncio.Lock()), AsyncExitStack() as locks:
        gids = {draft['game']['id'], *(v['id'] for v in draft.get('variants', []))}
        for gid in sorted(gids):
            await locks.enter_async_context(area_lock(gid))
        fresh = await _snapshot(guild)
        current = _franchise_plan(fresh, actor, draft['source'])
        if any(current[k] != draft[k] for k in current):
            raise ValueError('The franchise review changed. Open a fresh preview.')
        if current['complete']:
            return current['game']['id']
        # Commit the authoritative tenant-local identity first. A failed
        # Discord rename can be resumed from the persisted source ID; no role,
        # channel, membership, event or shared seed file is deleted or replaced.
        if not current['saved_id']:
            db.rename_franchise(current['game'], current['source'], current['name'],
                                current['secondary'], current['aliases'])
        role = fresh.get_role(current['role_signature'][0])
        room = fresh.get_channel(current['game']['channel_id'])
        if not authorized(guild, actor) or actor.id != guild.owner_id:
            raise ValueError('Owner access changed. Reopen franchise review.')
        if role.name != current['role_name']:
            await role.edit(name=current['role_name'], reason='GamerHQ confirmed franchise grouping')
        fresh = await _snapshot(guild)
        checked = _franchise_plan(fresh, actor, current['source'])
        if (checked['role_signature'][1] != current['role_name']
                or checked['role_signature'][0] != current['role_signature'][0]
                or checked['role_signature'][2:] != current['role_signature'][2:]
                or checked['channel_signature'] != current['channel_signature']):
            raise ValueError('Discord did not verify the role or the chat changed. Reopen franchise review.')
        room = fresh.get_channel(current['game']['channel_id'])
        if room.name != current['channel_name']:
            from services.channel_change_service import edit
            await edit(room, name=current['channel_name'], reason='GamerHQ confirmed franchise grouping')
        observed = await guild.fetch_channel(room.id)
        if (observed.id != room.id or observed.name != current['channel_name']
                or observed.category_id != current['channel_signature'][2]
                or _signature(observed)[3] != current['channel_signature'][3]):
            raise ValueError('Discord did not verify the chat rename. Reopen franchise review.')
        runtime.save_runtime_state(guild, 'channel', f"game:{current['game']['id']}", runtime.snapshot_channel(observed))
        final = _franchise_plan(await _snapshot(guild), actor, current['source'])
        if not final['complete'] or final['game']['id'] != current['game']['id']:
            raise ValueError('Franchise grouping is incomplete. Reopen the review.')
        await channels.audit(guild, 'Game Franchise Grouped', current['name'])
        return final['game']['id']


# Alphabetical split (owner wish 2026-12-20). The primary Games category
# becomes "Games A–D"; "Games E–L", "Games M–R" and "Games S–Z" are created
# once, placed right below it and explicitly mapped. Existing chats move with
# history, role access and channel IDs intact. Nothing is deleted. Later chats
# are routed by _destination.
def _split_layout(guild, actor):
    if not authorized(guild, actor) or actor.id != guild.owner_id:
        raise ValueError('Only the server owner can split the Games categories.')
    if not guild.me or not guild.me.guild_permissions.manage_channels:
        raise ValueError('The bot needs Manage Channels to split the Games categories.')
    primary, action, mappings = _category_plan(guild)
    if not primary or action != 'keep':
        raise ValueError('Link the existing primary Games category before splitting it.')
    if channels.overflow_categories(guild):
        raise ValueError('An older Games overflow category is still mapped. Review it with Compact Games Layout first.')
    splits = dict(channels.split_categories(guild))
    if any(p.id == primary.id for p in splits.values()) or len({p.id for p in splits.values()}) != len(splits):
        raise ValueError('Games category mappings conflict.')
    missing = [slot for slot in channels.SPLIT_SLOTS if slot not in splits]
    mapped_ids = {p.id for p in splits.values()}
    for slot in missing:
        if any(c.id not in mapped_ids and alias(c.name) == alias(channels.range_label(slot)) for c in guild.categories):
            raise ValueError(f'A {channels.range_label(slot)} category exists without a GamerHQ mapping. Review it first.')
    if channel_inventory.total_count(guild) + len(missing) > SERVER_CHANNEL_LIMIT:
        raise ValueError('The server channel limit leaves no space for the new Games categories.')
    by_id = {primary.id: None, **{p.id: slot for slot, p in splits.items()}}
    # Hidden game chats go to the staff-only Game Archive (owner 2026-12-20);
    # shown games whose chat is still archived come back to their range.
    archive = channels.archive_category(guild)
    if archive is not None:
        if archive.id in by_id:
            raise ValueError('Games category mappings conflict.')
        by_id[archive.id] = ARCHIVE
    elif any(alias(c.name) == alias(ARCHIVE_NAME) for c in guild.categories):
        raise ValueError('A Game Archive category exists without a GamerHQ mapping. Review it first.')
    owners = {}
    for game in db.get_all_games():
        cid = game.get('channel_id')
        if cid:
            if cid in owners:
                raise ValueError('A game chat has duplicate ownership.')
            owners[cid] = game
    counts = {None: channels.child_count(guild, primary),
              **{slot: channels.child_count(guild, p) for slot, p in splits.items()},
              **({ARCHIVE: channels.child_count(guild, archive)} if archive else {})}
    moves = []
    for room in sorted((c for c in guild.channels if getattr(c, 'category_id', None) in by_id),
                       key=lambda c: c.id):
        game = owners.get(room.id)
        if not game:
            continue  # unrelated utility channels keep their place
        if not isinstance(room, discord.TextChannel):
            raise ValueError(f"{game['name']}: the mapped game chat is not a text channel.")
        current = by_id[room.category_id]
        hidden = not _selected(game) and db.get_setting(channels.hidden_key(guild, game['id'])) == '1'
        if current == ARCHIVE and not hidden and not _selected(game):
            continue  # neither shown nor confirmed hidden: leave it for review
        target = ARCHIVE if hidden else channels.split_slot(game['name'])
        if current != target:
            channels.dependencies(game['id'], room.id)
            counts[current] -= 1
            counts[target] = counts.get(target, 0) + 1
            moves.append(dict(game=game, channel_id=room.id, signature=_signature(room), target=target))
    for slot, count in counts.items():
        if count > CATEGORY_LIMIT:
            raise ValueError(f'{_target_label(slot)} would exceed 50 channels. Hide games first.')
    moves.sort(key=lambda row: row['game']['name'].casefold())
    return dict(guild_id=guild.id, actor_id=actor.id, primary_id=primary.id,
                primary_signature=_signature(primary), mappings=mappings,
                splits={slot: (p.id, _signature(p)) for slot, p in splits.items()},
                missing=missing, moves=moves, active=channels.split_active(guild),
                archive_id=archive.id if archive else None,
                create_archive=archive is None and any(r['target'] == ARCHIVE for r in moves),
                misplaced=not missing and bool(_split_positions(guild, primary, splits.values())),
                rename=primary.name != channels.PRIMARY_SPLIT_LABEL)


def _split_positions(guild, primary, splits):
    """Position payload that puts the letter ranges directly below the first Games category.

    Discord gives a new category the position number of an existing one, so
    creation alone leaves the ranges scattered between unrelated categories.
    All other categories keep their relative order.
    """
    splits = list(splits)
    ids = {p.id for p in splits}
    current = sorted((c for c in guild.channels if isinstance(c, discord.CategoryChannel)),
                     key=lambda c: (getattr(c, 'position', 0), c.id))
    ordered = [c for c in current if c.id not in ids]
    at = next((i for i, c in enumerate(ordered) if c.id == primary.id), None)
    if at is None:
        return []
    ordered[at + 1:at + 1] = splits
    if [c.id for c in ordered] == [c.id for c in current]:
        return []
    return [{'id': c.id, 'position': i} for i, c in enumerate(ordered) if getattr(c, 'position', None) != i]


async def preview_split_layout(guild, actor):
    draft = _split_layout(await _snapshot(guild), actor)
    return {**draft, 'created': time.time(), 'used': False}


def _target_label(slot):
    if slot == ARCHIVE:
        return ARCHIVE_NAME + ' (staff only)'
    return channels.range_label(slot) if slot else channels.PRIMARY_SPLIT_LABEL


def split_layout_description(draft):
    lines = ['# Split Games by Letter',
             'Discord allows 50 channels per category. The Games category becomes '
             + channels.PRIMARY_SPLIT_LABEL + '; ' + ', '.join(map(channels.range_label, channels.SPLIT_SLOTS))
             + ' follow right below it. New game chats are sorted in automatically.',
             'Roles, access, messages and channel IDs stay intact. Nothing is deleted.']
    for slot in draft['missing']:
        lines.append('• Create category ' + channels.range_label(slot))
    if draft.get('create_archive'):
        lines.append('• Create the staff-only category ' + ARCHIVE_NAME + ' for hidden games')
    if draft.get('misplaced'):
        lines.append('• Move the letter categories directly below ' + channels.PRIMARY_SPLIT_LABEL)
    if draft['rename']:
        lines.append('• Rename the Games category to ' + channels.PRIMARY_SPLIT_LABEL)
    for row in draft['moves']:
        lines.append('• ' + discord.utils.escape_markdown(row['game']['name']) + ' → ' + _target_label(row['target']))
    if not split_layout_pending(draft):
        lines.append('Everything is already split. Nothing to do.')
    return '\n'.join(lines)


def split_layout_pending(draft):
    return bool(draft['moves'] or draft['rename'] or draft['missing'] or draft.get('misplaced')
                or not draft['active'])


ARCHIVE = 'archive'



async def apply_split_layout(guild, actor, draft):
    if (guild.id != draft['guild_id'] or actor.id != draft['actor_id'] or draft['used']
            or actor.id != guild.owner_id or not authorized(guild, actor)
            or time.time() - draft['created'] > 240):
        raise ValueError('This split review expired, was used, or owner access changed.')
    draft['used'] = True
    from services.channel_change_service import edit
    async with managed.lock(f'operations:{guild.id}'), channels._guild_locks.setdefault(guild.id, asyncio.Lock()), AsyncExitStack() as locks:
        for gid in sorted(row['game']['id'] for row in draft['moves']):
            await locks.enter_async_context(area_lock(gid))
        fresh = await _snapshot(guild)
        current = _split_layout(fresh, actor)
        for key in ('primary_id', 'primary_signature', 'mappings', 'splits', 'missing', 'moves',
                    'archive_id', 'create_archive', 'misplaced'):
            if current[key] != draft[key]:
                raise ValueError('The Games layout changed. Open a fresh preview.')
        primary = fresh.get_channel(current['primary_id'])
        parents = {None: primary, **{slot: fresh.get_channel(cid) for slot, (cid, _) in current['splits'].items()}}
        position = getattr(primary, 'position', 0)
        for slot in channels.SPLIT_SLOTS:
            position += 1
            if slot in parents:
                continue
            created = await _reserved_create(fresh, f'games_category_creation:{guild.id}:{slot}',
                lambda slot=slot, position=position: guild.create_category(
                    channels.range_label(slot), overwrites=primary.overwrites, position=position,
                    reason='GamerHQ confirmed Games split by letter'))
            db.set_setting(channels.split_key(guild, slot), str(created.id))
            runtime.save_runtime_state(guild, 'category', f'games-{slot}', runtime.snapshot_category(created))
            parents[slot] = created
            fresh = _replace(fresh, created)
        if current['archive_id']:
            parents[ARCHIVE] = fresh.get_channel(current['archive_id'])
        elif current['create_archive']:
            policy = channels.overwrites(fresh, None, None, visible=False)
            created = await _reserved_create(fresh, f'games_category_creation:{guild.id}:archive',
                lambda: guild.create_category(ARCHIVE_NAME, overwrites=policy, position=position + 1,
                                              reason='GamerHQ confirmed private game archive'))
            db.set_setting(channels.archive_key(guild), str(created.id))
            runtime.save_runtime_state(guild, 'category', 'game-archive', runtime.snapshot_category(created))
            parents[ARCHIVE] = created
            fresh = _replace(fresh, created)
        db.set_setting(channels.split_active_key(guild), '1')
        for row in current['moves']:
            parent = parents[row['target']]
            room = fresh.get_channel(row['channel_id'])
            if room is None or _signature(room) != row['signature'] or channels.child_count(fresh, parent) >= CATEGORY_LIMIT:
                raise ValueError('A reviewed chat or category changed. Some moves may be complete; reopen the preview.')
            policy = dict(room.overwrites)
            await edit(room, category=parent, sync_permissions=False, overwrites=policy,
                       reason='GamerHQ confirmed Games split by letter')
            observed = await guild.fetch_channel(room.id)
            if observed.category_id != parent.id or observed.overwrites != policy:
                raise ValueError('Discord did not verify the move. Reopen the preview; no channel was deleted.')
            runtime.save_runtime_state(guild, 'channel', f"game:{row['game']['id']}", runtime.snapshot_channel(observed))
            fresh = _replace(fresh, observed)
        if primary.name != channels.PRIMARY_SPLIT_LABEL:
            result = await edit(primary, name=channels.PRIMARY_SPLIT_LABEL, reason='GamerHQ confirmed Games split by letter')
            primary = result or primary
            runtime.save_runtime_state(guild, 'category', 'games', runtime.snapshot_category(primary))
        fresh = await _snapshot(guild)
        if current['missing'] or current['misplaced']:
            payload = _split_positions(fresh, primary, [parents[slot] for slot in channels.SPLIT_SLOTS])
            if payload:
                from services.channel_change_service import bulk_positions
                await bulk_positions(guild, payload, reason='GamerHQ confirmed Games split by letter')
                fresh = await _snapshot(guild)
        await channels.sort_channels(fresh)
        await channels.audit(guild, 'Split Games by Letter', f"{len(current['moves'])} chats moved; history preserved.")
        return len(current['moves'])
