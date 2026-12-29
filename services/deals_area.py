"""DEALS & SHOPPING refresh (owner 2026-12-25), part of Apply Template.

#ai-tools becomes #ai-news and #electricity becomes #random-coupons. Since 2026-12-29 the
Amazon channels are gaming-specific: #headset-deals (was #amazon, then #pc-gear-deals),
#mouse-keyboard-deals (was #setup-deals), #pc-parts-deals (was #tech-deals) and the new
#controller-deals and #monitor-deals. The channels keep their ID, history, pins and stored keys. Names the
owner chose by hand stay. Renaming and sorting happen once, with one Undo in the Owner
Change Log. DEALS & SHOPPING is an optional module, so the template does not create
missing channels in it; this step creates the new topic channels and gives them the
Amazon bot's posting rights and their pinned text.
"""
import json
import logging

from database import db
from services.onboarding_service import slug

log = logging.getLogger(__name__)

# layout version -> logical key -> old default names without emoji
RENAMES = {
    '1': {'amazon': {'amazon'}, 'ai-tools': {'ai-tools'}, 'electricity': {'electricity'}},
    '2': {'amazon': {'pc-gear-deals'}, 'setup-deals': {'setup-deals'}, 'tech-deals': {'tech-deals'}},
}
VERSION = max(RENAMES)
NEW_BOARDS = ('anime-deals', 'tech-deals', 'setup-deals', 'controller-deals', 'monitor-deals')


def version_key(guild):
    return f'deals_layout_version:{guild.id}'


def done(guild):
    return db.get_setting(version_key(guild)) == VERSION


def _old_names(guild):
    """Old default names of every layout step this server has not had yet; one step never runs twice."""
    applied = db.get_setting(version_key(guild)) or ''
    old = {}
    for version, names in RENAMES.items():
        if version > applied:
            for name, slugs in names.items():
                old[name] = old.get(name, set()) | slugs
    return old


def _renames(guild):
    from services.support_service import PARTNER_CHANNELS, resource
    for name, old in _old_names(guild).items():
        channel = resource(guild, name)
        if channel is not None and slug(channel.name) in old:
            yield name, channel, PARTNER_CHANNELS[name]


def _missing(guild):
    """New topic channels to create; a channel the owner deleted on purpose stays deleted."""
    from services.channel_change_service import removed
    from services.support_service import resource
    if resource(guild, 'partners-benefits', True) is None:
        return []
    return [name for name in NEW_BOARDS if not removed(guild, name) and resource(guild, name) is None]


async def _create_missing(guild, changed):
    from types import SimpleNamespace
    import discord
    from services.onboarding_service import guide_overwrites
    from services.support_service import PARTNER_CHANNELS, channel_key, resource
    for name in _missing(guild):
        blank = SimpleNamespace(guild=guild, name=name, id=0, overwrites={},
                                overwrites_for=lambda _target: discord.PermissionOverwrite())
        created = await resource(guild, 'partners-benefits', True).create_text_channel(
            PARTNER_CHANNELS[name], overwrites=guide_overwrites(blank), reason='GamerHQ deals channels')
        db.set_setting(channel_key(guild, name), created.id)
        changed.append(f'[DEALS] Created #{PARTNER_CHANNELS[name]}')


def _unfinished(guild):
    """What a failed earlier run left open, so Apply Template stays available for it."""
    from services import amazon_integration_service as amazon
    from services import managed_message_service as managed
    from services import support_service as support
    notes = []
    for section, content, _ in support.support_sections():
        name = support.section_channel(section)
        channel = support.resource(guild, name) if name in support.PARTNER_CHANNELS else None
        if channel is None:
            continue
        key = support.message_key(guild, section)
        state = managed.load(key)
        if state is None and not db.get_setting(key):
            notes.append(f'Deals: post the text in #{channel.name}')
        elif state and not state.get('retired') and state['default_content'] != content:
            notes.append(f'Deals: update the text in #{channel.name}')
    if amazon.diagnostics(guild)[1] == 'REPAIRABLE':
        notes.append('Deals: set the Amazon bot access')
    if (awin := amazon.awin_diagnostics(guild)) and awin[1] == 'REPAIRABLE':
        notes.append('Deals: set the Awin bot access')
    return notes


def pending(guild):
    """Short preview lines for Apply Template; empty once applied."""
    from services import electricity_offer
    from services.support_service import PARTNER_CHANNELS
    notes = [f'Deals: create #{PARTNER_CHANNELS[name]}' for name in _missing(guild)]
    notes += electricity_offer.pending(guild)
    if done(guild):
        return notes + _unfinished(guild)
    from services.channel_adoption_service import order_plans
    notes += [f'Deals: rename #{channel.name} to #{new}' for _, channel, new in _renames(guild)]
    if any([c.id for c in current] != [c.id for c in ordered]
           for current, ordered in order_plans(guild, guild.channels)):
        notes.append('Deals: sort the DEALS & SHOPPING channels once')
    return notes


def _forget_old_name(guild, name):
    """An adopted old default name would otherwise be restored by the next repair."""
    from services.channel_adoption_service import key, stored
    state = stored(guild, name)
    if slug(state.get('name', '')) in _old_names(guild)[name]:
        state.pop('name')
        db.set_setting(key(guild, name), json.dumps(state))


async def _layout(guild, changed, actor_id):
    from services import channel_layout
    from services.channel_adoption_service import apply_order
    from services.channel_change_service import edit
    from services.channel_inventory import fetch
    before = channel_layout._state(await fetch(guild))
    try:
        for name, channel, new in list(_renames(guild)):
            old = channel.name
            await edit(channel, name=new, reason='GamerHQ deals channels')
            _forget_old_name(guild, name)
            changed.append(f'[DEALS] Renamed #{old} to #{new}')
        await apply_order(guild)
    finally:
        await channel_layout._record(guild, before, await fetch(guild), actor_id)
    db.set_setting(version_key(guild), VERSION)


def _reason(exc):
    return (str(exc) or type(exc).__name__)[:160]


async def ensure(guild, changed, failed, *, actor_id=None):
    """Apply Template step. Reports problems instead of raising; safe to repeat."""
    from services import electricity_offer, support_service as support
    from services.amazon_integration_service import publisher, repair
    from services.bot_group_service import member_id
    try:
        if support.resource(guild, 'partners-benefits', True) is None:
            return
        await _create_missing(guild, changed)
        if not done(guild):
            await _layout(guild, changed, actor_id)
        for name in support.PUBLISHER_BOARDS:
            channel = support.resource(guild, name)
            if channel is None or (name == 'electricity' and not member_id(guild, 'awin')):
                continue
            try:
                await repair(channel, name)
            except Exception as exc:  # The pinned texts below must not depend on the Amazon bot.
                log.warning('Publisher bot access not set guild=%s board=%s', guild.id, name, exc_info=True)
                failed.append(f'[DEALS] {publisher(name).title()} bot access in #{channel.name}: {_reason(exc)}')
        await electricity_offer.ensure(guild, changed, failed)
        result = await support.sync_support_messages(guild)
        if result and result['pin_failures']:
            failed.append('[DEALS] Some posts could not be pinned. Run Apply Template again.')
    except support.SupportSyncError as exc:
        failed.extend(f'[DEALS] Text in #{channel.name}: {reason[:160]}' for channel, reason in exc.failures)
    except Exception as exc:
        log.exception('Deals step failed guild=%s', guild.id)
        failed.append(f'[DEALS] The DEALS & SHOPPING channels are not finished ({_reason(exc)}). '
                      'Run Apply Template again.')
