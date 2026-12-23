"""Read a guild's channel list over REST without failing on new Discord channel types.

discord.py 2.7.1 ``Guild.fetch_channels()`` raises ``InvalidData`` for the
whole list as soon as Discord returns one channel type the library does not
know. Discord created such a hidden channel (type 20, "server-hub") on the
Production server, which broke every REST channel inventory: Review System
Messages, My Events synchronization and event card actions.

The gateway cache already skips unknown types (``Guild._from_data``); this
helper does the same for the REST list. GamerHQ never manages a channel type
it cannot model, so skipping it is safe.
"""
import logging

import discord
from discord.channel import _guild_channel_factory

log = logging.getLogger(__name__)
_reported = set()


async def fetch_channels(guild):
    try:
        return await guild.fetch_channels()
    except discord.InvalidData:
        pass
    data = await guild._state.http.get_all_guild_channels(guild.id)
    channels = []
    for item in data:
        factory, _ = _guild_channel_factory(item.get("type"))
        if factory is None:
            marker = (guild.id, item.get("id"), item.get("type"))
            if marker not in _reported:
                _reported.add(marker)
                log.info("Skipped unknown Discord channel type=%s channel=%s guild=%s",
                         item.get("type"), item.get("id"), guild.id)
            continue
        channels.append(factory(guild=guild, state=guild._state, data=item))
    return channels
