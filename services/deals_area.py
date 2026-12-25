"""DEALS & SHOPPING refresh (owner 2026-12-25), part of Apply Template.

#amazon becomes #pc-gear-deals, #ai-tools becomes #ai-news and #electricity becomes
#random-coupons. The channels keep their ID, history, pins and stored keys. Names the
owner chose by hand stay. Renaming and sorting happen once, with one Undo in the Owner
Change Log. Apply Template itself creates the new topic channels; here they get the
Amazon bot's posting rights and their pinned text.
"""
import json
import logging

from database import db
from services.onboarding_service import slug

log = logging.getLogger(__name__)

VERSION = '1'
# logical key -> old default name without emoji
OLD_NAMES = {'amazon': 'amazon', 'ai-tools': 'ai-tools', 'electricity': 'electricity'}


def version_key(guild):
    return f'deals_layout_version:{guild.id}'


def done(guild):
    return db.get_setting(version_key(guild)) == VERSION


def _renames(guild):
    from services.support_service import PARTNER_CHANNELS, resource
    for name, old in OLD_NAMES.items():
        channel = resource(guild, name)
        if channel is not None and slug(channel.name) == old:
            yield name, channel, PARTNER_CHANNELS[name]


def pending(guild):
    """Short preview lines for Apply Template; empty once applied."""
    if done(guild):
        return []
    from services.channel_adoption_service import order_plans
    notes = [f'Deals: rename #{channel.name} to #{new}' for _, channel, new in _renames(guild)]
    if any([c.id for c in current] != [c.id for c in ordered]
           for current, ordered in order_plans(guild, guild.channels)):
        notes.append('Deals: sort the DEALS & SHOPPING channels once')
    return notes


def _forget_old_name(guild, name):
    """An adopted old default name would otherwise be restored by the next repair."""
    from services.channel_adoption_service import key, stored
    state = stored(guild, name)
    if slug(state.get('name', '')) == OLD_NAMES[name]:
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
            await edit(channel, name=new, reason='GamerHQ deals channels 2026-12-25')
            _forget_old_name(guild, name)
            changed.append(f'[DEALS] Renamed #{old} to #{new}')
        await apply_order(guild)
    finally:
        await channel_layout._record(guild, before, await fetch(guild), actor_id)
    db.set_setting(version_key(guild), VERSION)


async def ensure(guild, changed, failed, *, actor_id=None):
    """Apply Template step. Reports problems instead of raising; safe to repeat."""
    from services import support_service as support
    from services.amazon_integration_service import repair
    try:
        if support.resource(guild, 'partners-benefits', True) is None:
            return
        if not done(guild):
            await _layout(guild, changed, actor_id)
        for name in support.AMAZON_BOARDS:
            channel = support.resource(guild, name)
            if channel is not None:
                await repair(channel, name)
        result = await support.sync_support_messages(guild)
        if result and result['pin_failures']:
            failed.append('[DEALS] Some posts could not be pinned. Run Apply Template again.')
    except Exception:
        log.exception('Deals step failed guild=%s', guild.id)
        failed.append('[DEALS] The DEALS & SHOPPING channels are not finished. Run Apply Template again.')
