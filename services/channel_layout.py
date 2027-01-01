"""One-time move of an existing server to the 2026-12-22 channel layout (owner decision).

Apply Template creates missing channels but never renames, moves or sorts existing
ones. This step does that once: channels keep their ID, history, pins and permission
overwrites; nothing is created or deleted here. The whole step is one entry with
**Undo** in the Owner Change Log. Afterwards the owner's own changes in Discord win
again, so this module never touches the layout a second time.

Names are only changed while they are still the old default; a name the owner chose
by hand stays. #newbies is no longer part of the layout and simply stays at the end
of COMMUNITY until the owner archives it.
"""
from __future__ import annotations

import logging

import discord

from database import db
from services import structure_adoption_service as structure
from services.onboarding_service import alias, slug

log = logging.getLogger(__name__)

# 2: #public-events became #events and leads EVENTS together with the calendar.
# 3: #streamer-calendar became #streamer-schedule; STREAMERS has a fixed order.
VERSION = '3'
ACTION = 'layout_update'
REASON = 'GamerHQ channel layout 2026-12-22'

# Logical category keys, top to bottom. 'games' stands for all game categories.
CATEGORY_ORDER = ('start-here', 'set-up-your-profile', 'community', 'events', 'minigames', 'voice-channels',
                  'streamers', 'games', 'partners-benefits', 'support-area', 'help-feedback')
# Logical channel keys in display order. Channels not listed follow in their old order.
CHANNEL_ORDER = {
    'start-here': ('welcome', 'rules', 'announcements', 'guide'),
    'set-up-your-profile': ('choose-your-games', 'choose-your-roles', 'xp-progression'),
    'community': ('general', 'gaming-chat', 'introductions', 'membercards', 'discussions', 'hobbies',
                  'pets', 'food', 'memes-and-clips', 'bot-commands'),
    # #community-events and #event-announcements were merged into #events; they follow
    # at the end until the owner archives them.
    'events': ('event-calendar', 'public-events', 'create-event', 'tournaments', 'giveaways',
               'community-events', 'event-announcements'),
    # #streamer-events was merged; last until the owner archives it.
    'streamers': ('stream-updates', 'streamer-calendar', 'streamer-cards', 'streamer-clips', 'streamer-guide',
                  'streamer-setup', 'streamer-lounge', 'streamer-events'),
    'minigames': ('counting', 'monster-hunt', 'coin-and-dice'),
    'support-area': ('server-boosters', 'server-promotion', 'donations'),
    'help-feedback': ('faq', 'need-support', 'suggestions', 'applications'),
}
# These two categories are new; their channels move over from START HERE.
MOVED_TO = ('set-up-your-profile', 'help-feedback')
LABELS = {'set-up-your-profile': 'SET UP YOUR PROFILE', 'help-feedback': 'HELP & FEEDBACK'}
# logical key -> (old default without emoji, new name)
CHANNEL_NAMES = {
    'public-events': ('public-events', '🎉・events'),
    'create-event': ('create-event', '✨・suggest-event'),
    'streamer-calendar': ('streamer-calendar', '📅・streamer-schedule'),
    'server-promotion': ('server-promotion', '🗳️・vote-for-gamerhq'),
}
CATEGORY_NAMES = {'partners-benefits': ('marketplace', '🛍️ DEALS & SHOPPING')}


def version_key(guild):
    return f'channel_layout_version:{guild.id}'


def done(guild):
    return db.get_setting(version_key(guild)) == VERSION


def _private(resource):
    return resource.overwrites_for(resource.guild.default_role).view_channel is False


def _find(resources, raw, name):
    """Stored identity first, else the one public resource of that name. Never guesses."""
    if raw and str(raw).isdigit():
        stored = next((r for r in resources if r.id == int(raw)), None)
        if stored is not None:
            return stored
    matches = [r for r in resources if alias(r.name) == name and not _private(r)]
    return matches[0] if len(matches) == 1 else None


def _categories(guild, inventory):
    found = {}
    resources = [c for c in inventory if isinstance(c, discord.CategoryChannel)]
    for name in CATEGORY_ORDER:
        if name == 'games':
            continue
        raw = db.get_setting(f'managed_category:{guild.id}:{name}')
        wanted = {'partners-benefits': 'marketplace', 'support-area': 'support-gamerhq'}.get(name, name)
        category = _find(resources, raw, wanted)
        if category is not None:
            found[name] = category
    return found


def _channels(guild, inventory):
    from services.channel_change_service import removed
    from services.shared_event_category import is_skill_channel, owned_ids
    owned = owned_ids(guild)
    boards = [c for c in inventory if _board(c) and not is_skill_channel(c, owned)]
    found = {}
    for name in {name for names in CHANNEL_ORDER.values() for name in names}:
        if removed(guild, name):
            continue
        raw = (db.get_setting(f'managed_channel:{guild.id}:{name}')
               or (db.get_setting(f'onboarding:{guild.id}:welcome') if name == 'welcome' else None))
        channel = _find(boards, raw, name)
        if channel is not None:
            found[name] = channel
    return found


def _board(channel):
    """Text and forum channels share one order in Discord; voice channels have their own."""
    return isinstance(channel, (discord.TextChannel, discord.ForumChannel))


def _renames(resources, names):
    for key, (old, new) in names.items():
        resource = resources.get(key)
        if resource is not None and resource.name != new and slug(resource.name) == old:
            yield resource, new


def _moves(categories, channels):
    for target in MOVED_TO:
        for name in CHANNEL_ORDER[target]:
            channel = channels.get(name)
            if channel is None or _private(channel):
                continue
            category = categories.get(target)
            if category is None or channel.category_id != category.id:
                yield channel, target


def _slots(ordered):
    """Reuse the positions the channels already have, strictly increasing."""
    payload, last = [], -1
    for channel, position in zip(ordered, sorted(c.position for c in ordered)):
        last = max(last + 1, position)
        if channel.position != last:
            payload.append({'id': channel.id, 'position': last})
    return payload


def _channel_positions(categories, channels, inventory):
    payload = []
    for name, order in CHANNEL_ORDER.items():
        category = categories.get(name)
        if category is None:
            continue
        current = sorted((c for c in inventory if _board(c) and c.category_id == category.id),
                         key=lambda c: (c.position, c.id))
        listed = [channels[key] for key in order if key in channels]
        first = [c for wanted in listed for c in current if c.id == wanted.id]
        ordered = first + [c for c in current if c not in first]
        if ordered != current:
            payload += _slots(ordered)
    return payload


def _category_positions(guild, categories, inventory):
    """Known categories in target order; unknown ones keep their side of the server."""
    current = sorted((c for c in inventory if isinstance(c, discord.CategoryChannel)),
                     key=lambda c: (c.position, c.id))
    known = []
    for name in CATEGORY_ORDER:
        if name == 'games':
            from services.game_channel_service import all_categories
            try:
                ids = [c.id for c in all_categories(guild)]
            except (ValueError, AttributeError):
                ids = []  # No clear Games mapping: those categories stay behind the known ones.
        else:
            ids = [categories[name].id] if name in categories else []
        known += [c for ident in ids for c in current if c.id == ident and c not in known]
    if not known:
        return []
    start = min(current.index(c) for c in known)
    above = current[:start]
    ordered = above + known + [c for c in current if c not in above and c not in known]
    if ordered == current:
        return []
    return [{'id': c.id, 'position': i} for i, c in enumerate(ordered) if c.position != i]


def pending(guild):
    """Short preview lines for Apply Template; empty once the layout was applied."""
    if done(guild):
        return []
    inventory = guild.channels
    categories, channels = _categories(guild, inventory), _channels(guild, inventory)
    notes = [f'Channel layout: rename {c.name} to {new}' for c, new in _renames(categories, CATEGORY_NAMES)]
    notes += [f'Channel layout: rename #{c.name} to #{new}' for c, new in _renames(channels, CHANNEL_NAMES)]
    moves = {}
    for channel, target in _moves(categories, channels):
        moves.setdefault(target, []).append('#' + channel.name)
    notes += [f'Channel layout: move {", ".join(names)} to {LABELS[target]}' for target, names in moves.items()]
    if (moves or _category_positions(guild, categories, inventory)
            or _channel_positions(categories, channels, inventory)):
        notes.append('Channel layout: sort categories and channels')
    return notes


def placed_key(guild, name):
    return f'channel_layout_placed:{guild.id}:{name}'


def _new_category_positions(guild, name, inventory):
    """Only ``name`` moves: behind its nearest existing predecessor in CATEGORY_ORDER."""
    categories = _categories(guild, inventory)
    category = categories.get(name)
    earlier = [categories[key] for key in CATEGORY_ORDER[:CATEGORY_ORDER.index(name)] if key in categories]
    if category is None or not earlier:
        return []
    current = sorted((c for c in inventory if isinstance(c, discord.CategoryChannel)),
                     key=lambda c: (c.position, c.id))
    ordered = [c for c in current if c.id != category.id]
    ordered.insert(next(i for i, c in enumerate(ordered) if c.id == earlier[-1].id) + 1, category)
    if ordered == current:
        return []
    return [{'id': c.id, 'position': i} for i, c in enumerate(ordered) if c.position != i]


def pending_new(guild, name, label):
    if db.get_setting(placed_key(guild, name)):
        return []
    return [f'Channel layout: place {label} below its neighbours, all other categories keep their order']


async def place_new(guild, name, changed, failed, *, actor_id=None):
    """Put a category added after the 2026-12-22 layout in its place, once.

    Discord appends new categories at the very bottom, below STAFF. The relative
    order of all other categories stays; one Undo in the Owner Change Log.
    """
    if db.get_setting(placed_key(guild, name)):
        return
    from services.channel_change_service import bulk_positions
    from services.channel_inventory import fetch
    try:
        inventory = await fetch(guild)
        payload = _new_category_positions(guild, name, inventory)
        if payload:
            before = _state(inventory)
            await bulk_positions(guild, payload, reason='GamerHQ new category')
            await _record(guild, before, await fetch(guild), actor_id)
            changed.append(f'[LAYOUT] Placed the new category {name.upper()}')
        db.set_setting(placed_key(guild, name), '1')
    except Exception:
        log.exception('New category placement failed guild=%s category=%s', guild.id, name)
        failed.append(f'[LAYOUT] The category {name.upper()} could not be placed. Run Apply Template again.')


def placed(guild, marker):
    return bool(db.get_setting(placed_key(guild, marker)))


def _new_channel_positions(guild, names, inventory):
    """Only ``names`` move: behind the nearest existing predecessor in CHANNEL_ORDER."""
    parent, order = next((key, order) for key, order in CHANNEL_ORDER.items() if names[0] in order)
    category, channels = _categories(guild, inventory).get(parent), _channels(guild, inventory)
    if category is None:
        return []
    current = sorted((c for c in inventory if _board(c) and c.category_id == category.id),
                     key=lambda c: (c.position, c.id))
    new = [c for name in names if name in channels for c in current if c.id == channels[name].id]
    ordered = [c for c in current if c not in new]
    earlier = [channels[name].id for name in order[:order.index(names[0])] if name in channels]
    anchor = next((i for ident in reversed(earlier) for i, c in enumerate(ordered) if c.id == ident), None)
    if not new or anchor is None:
        return []
    ordered[anchor + 1:anchor + 1] = new
    return _slots(ordered) if ordered != current else []


async def place_channels(guild, marker, names, changed, failed, *, actor_id=None):
    """Put channels added after the 2026-12-22 layout in their place, once.

    Discord appends new channels at the end of the category. The relative order of
    all other channels stays; one Undo in the Owner Change Log.
    """
    if placed(guild, marker):
        return
    from services.channel_change_service import bulk_positions, removed
    from services.channel_inventory import fetch
    try:
        inventory = await fetch(guild)
        payload = _new_channel_positions(guild, names, inventory)
        if payload:
            before = _state(inventory)
            await bulk_positions(guild, payload, reason='GamerHQ new channels')
            await _record(guild, before, await fetch(guild), actor_id)
            changed.append('[LAYOUT] Placed ' + ', '.join('#' + name for name in names))
        found = _channels(guild, inventory)
        if all(name in found or removed(guild, name) for name in names):
            db.set_setting(placed_key(guild, marker), '1')
    except Exception:
        log.exception('New channel placement failed guild=%s marker=%s', guild.id, marker)
        failed.append('[LAYOUT] New channels could not be placed. Run Apply Template again.')


def _state(inventory):
    return {str(c.id): {'name': c.name, 'position': c.position, 'category_id': getattr(c, 'category_id', None)}
            for c in inventory if isinstance(c, discord.CategoryChannel) or _board(c)}


async def ensure(guild, changed, failed, *, actor_id=None):
    """Apply Template step. Reports problems instead of raising; safe to repeat."""
    if done(guild):
        return
    from services.channel_change_service import bulk_positions, edit
    from services.channel_inventory import fetch
    problems, lines, before = [], [], None
    try:
        inventory = await fetch(guild)
        before = _state(inventory)
        categories, channels = _categories(guild, inventory), _channels(guild, inventory)
        for resource, new in [*_renames(categories, CATEGORY_NAMES), *_renames(channels, CHANNEL_NAMES)]:
            old = resource.name
            try:
                await edit(resource, name=new, reason=REASON)
                lines.append(f'[LAYOUT] Renamed {old} to {new}')
            except discord.HTTPException:
                problems.append(f'[LAYOUT] Could not rename {old}')
        for channel, target in list(_moves(categories, channels)):
            category = categories.get(target)
            if category is None or _private(category):
                problems.append(f'[LAYOUT] #{channel.name} stays where it is: {LABELS[target]} is missing or private')
                continue
            try:
                # Own overwrites stay; the new parent never syncs its permissions.
                await edit(channel, category=category, sync_permissions=False, reason=REASON)
                lines.append(f'[LAYOUT] Moved #{channel.name} to {category.name}')
            except discord.HTTPException:
                problems.append(f'[LAYOUT] Could not move #{channel.name} to {category.name}')
        inventory = await fetch(guild)
        categories, channels = _categories(guild, inventory), _channels(guild, inventory)
        for payload in (_channel_positions(categories, channels, inventory),
                        _category_positions(guild, categories, inventory)):
            if payload:
                await bulk_positions(guild, payload, reason=REASON)
                lines.append(f'[LAYOUT] Sorted {len(payload)} positions')
    except Exception:
        log.exception('Channel layout step failed guild=%s', guild.id)
        problems.append('[LAYOUT] The channel layout is not finished')
    if lines:
        try:
            await _record(guild, before, await fetch(guild), actor_id)
        except Exception:
            log.exception('Channel layout record failed guild=%s', guild.id)
            problems.append('[LAYOUT] The new layout could not be saved for Undo')
    if problems:
        failed.extend(problem + '. Run Apply Template again.' for problem in problems)
    else:
        db.set_setting(version_key(guild), VERSION)
    changed.extend(lines)


def _remember(guild, inventory, idents):
    """Adopt the result as the stored layout, so no repair moves anything back."""
    for resource in inventory:
        if str(resource.id) not in idents:
            continue
        if isinstance(resource, discord.CategoryChannel):
            logical = structure.category_mapping(guild, resource.id)
            if logical:
                structure.save_runtime_state(guild, 'category', logical, structure.snapshot_category(resource))
        else:
            logical = structure.channel_mapping(guild, resource.id)
            if logical:
                structure.save_runtime_state(guild, 'channel', logical, structure.snapshot_channel(resource))


async def _record(guild, before, inventory, actor_id):
    after = _state(inventory)
    idents = {ident for ident in before if ident in after and before[ident] != after[ident]}
    if not idents:
        return
    _remember(guild, inventory, idents)
    change = structure.record_change(
        guild, 'layout', 'channel-layout', None, actor_id, ACTION,
        {'name': 'Channel layout', 'resources': {i: before[i] for i in idents}},
        {'name': 'Channel layout', 'resources': {i: after[i] for i in idents}}, reversible=True)
    await structure._announce(guild, change, 'Channel Layout Updated',
                              'Apply Template renamed, moved and sorted channels. One Undo restores the old layout.')


async def undo(guild, change):
    """Put back every name, category and position this step changed.

    Fields the owner changed again afterwards stay as they are. The new, then empty
    categories are kept: nothing is ever deleted here.
    """
    from services.channel_change_service import bulk_positions, edit
    from services.channel_inventory import fetch
    before, after = change['before']['resources'], change['after']['resources']
    inventory = {str(c.id): c for c in await fetch(guild)}
    problems = 0
    for ident, old in before.items():
        resource, new = inventory.get(ident), after[ident]
        if resource is None:
            continue
        fields = {}
        if old['name'] != new['name'] and resource.name == new['name']:
            fields['name'] = old['name']
        if old['category_id'] != new['category_id'] and resource.category_id == new['category_id']:
            parent = inventory.get(str(old['category_id'])) if old['category_id'] else None
            if old['category_id'] and parent is None:
                problems += 1
            else:
                fields.update(category=parent, sync_permissions=False)
        if fields:
            try:
                await edit(resource, **fields, reason='GamerHQ owner undo: channel layout')
            except discord.HTTPException:
                problems += 1
    payload = [{'id': int(ident), 'position': old['position']} for ident, old in before.items()
               if ident in inventory and old['position'] != after[ident]['position']]
    if payload:
        await bulk_positions(guild, payload, reason='GamerHQ owner undo: channel layout')
    _remember(guild, await fetch(guild), set(before))
    if problems:
        raise ValueError(f'{problems} channels could not be put back. Press Undo again or move them by hand.')
