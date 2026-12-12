"""Conservative process-local gateway observations, never a resource registry."""
import time

import discord

EMPTY_GRACE_SECONDS = 120
MAX_OBSERVATIONS = 4096


class EventVoiceObservations:
    def __init__(self, *, ready, clock=time.monotonic):
        self.ready = ready
        self.clock = clock
        self._empty = {}

    def invalidate(self, guild_id=None, channel_id=None):
        if guild_id is None:
            self._empty.clear()
        elif channel_id is not None:
            self._empty.pop((guild_id, channel_id), None)
        else:
            for key in list(self._empty):
                if key[0] == guild_id:
                    self._empty.pop(key, None)

    def eligible(self, guild, channel):
        key = (guild.id, channel.id)
        try:
            if self.ready() is not True:
                self.invalidate()
                return False
            cached = guild.get_channel(channel.id)
            # voice_states includes users not present in the Member cache.
            # A fresh REST channel object does not establish gateway occupancy.
            if (guild.unavailable is not False or not isinstance(cached, discord.VoiceChannel)
                    or cached.guild.id != guild.id or cached.category_id != channel.category_id
                    or not isinstance(cached.voice_states, dict) or cached.voice_states or cached.members
                    or channel.members):
                self.invalidate(*key)
                return False
        except (AttributeError, TypeError, ValueError):
            self.invalidate(*key)
            return False
        now = self.clock()
        if key not in self._empty:
            if len(self._empty) >= MAX_OBSERVATIONS:
                # Drop observations rather than allow unsafe early deletion.
                self.invalidate()
            self._empty[key] = now
            return False
        if now < self._empty[key]:
            self._empty[key] = now
            return False
        return now - self._empty[key] >= EMPTY_GRACE_SECONDS
