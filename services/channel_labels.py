"""Refresh channel emojis that changed in the template (owner wish 2026-12-17).

Neighbouring channels shared one emoji (👋 newbies/introductions, 💬
general/gaming-chat) and 🪪 shows as an empty box on some Discord clients.
Apply Template renames a channel only while it still carries the exact old
default label, so names the owner chose by hand are never touched.
"""

import logging

from services.community_structure_service import core_channel

log = logging.getLogger(__name__)

# logical key -> (old default labels, new label)
RELABEL = {
    'newbies': (('👋・newbies',), '🌱・newbies'),
    'gaming-chat': (('💬・gaming-chat',), '🎮・gaming-chat'),
    'membercards': (('🪪・membercards',), '📇・membercards'),
}


def _targets(guild):
    for key, (old, new) in RELABEL.items():
        try:
            channel = core_channel(guild, key)
        except Exception:
            continue
        if channel is not None and channel.name in old:
            yield key, channel, new


def pending(guild):
    return [f'Channel emoji: rename #{channel.name} to #{new}' for _, channel, new in _targets(guild)]


async def ensure(guild, changed, failed):
    for key, channel, new in list(_targets(guild)):
        old = channel.name
        try:
            await channel.edit(name=new, reason='GamerHQ unique channel emojis')
            changed.append(f'[CHANNELS] Renamed #{old} to #{new}')
        except Exception:
            log.warning('Channel relabel failed guild=%s key=%s', guild.id, key, exc_info=True)
            failed.append(f'[CHANNELS] Could not rename #{old}; rename it to #{new} by hand if you like.')
