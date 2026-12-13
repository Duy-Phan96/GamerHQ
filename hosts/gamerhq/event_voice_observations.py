"""Conservative process-local gateway observations, never a resource registry."""
import time

import discord

EMPTY_GRACE_SECONDS = 120
DEPARTURE_GRACE_SECONDS = 3
DEPARTURE_MAX_AGE_SECONDS = 30
MAX_OBSERVATIONS = 4096


class EventVoiceObservations:
    def __init__(self, *, ready, clock=time.monotonic):
        self.ready = ready
        self.clock = clock
        self._empty = {}
        self._departures = {}
        self._join_graces = {}

    def invalidate(self, guild_id=None, channel_id=None):
        for observations in (self._empty, self._departures):
            if guild_id is None:
                observations.clear()
            elif channel_id is not None:
                observations.pop((guild_id, channel_id), None)
            else:
                for key in list(observations):
                    if key[0] == guild_id:
                        observations.pop(key, None)
        if channel_id is None:
            for key in list(self._join_graces):
                if guild_id is None or key[0] == guild_id:
                    self._join_graces.pop(key, None)

    def forget(self, guild_id, channel_id):
        self.invalidate(guild_id, channel_id)
        self._join_graces.pop((guild_id, channel_id), None)

    def _cached(self, guild, channel):
        if self.ready() is not True:
            self.invalidate()
            return None
        try:
            cached = guild.get_channel(channel.id)
            if (guild.unavailable is not False or not isinstance(channel, discord.VoiceChannel)
                    or not isinstance(cached, discord.VoiceChannel)
                    or channel.guild.id != guild.id or cached.guild.id != guild.id
                    or cached.category_id != channel.category_id
                    or not isinstance(cached.voice_states, dict)):
                return None
            return cached
        except (AttributeError, TypeError, ValueError):
            return None

    def _verified_empty(self, guild, channel):
        cached = self._cached(guild, channel)
        return cached is not None and not cached.voice_states and not cached.members and not channel.members

    def join_requested(self, guild, channel, *, actor_id, previous_grace, grace_until, now):
        """Track requests only within the current trusted gateway generation."""
        key = (guild.id, channel.id)
        self.invalidate(*key)
        cached = self._cached(guild, channel)
        # A freshly REST-created channel may not be cached yet. The explicit
        # Host request is known, but its actor remains pending until a trusted
        # gateway join/leave is observed. No absence is inferred from REST.
        if (self.ready() is not True or guild.unavailable is not False
                or not isinstance(channel, discord.VoiceChannel) or channel.guild.id != guild.id
                or type(actor_id) is not int or actor_id <= 0):
            self._join_graces.pop(key, None)
            return
        previous = self._join_graces.get(key)
        if previous_grace > now:
            if previous is None or previous[0] != previous_grace:
                # A request from a previous process or lost observation may
                # still be navigating to this room. Keep full grace.
                self._join_graces.pop(key, None)
                return
            pending = set(previous[1])
        else:
            pending = set()
        connected = cached.voice_states if cached is not None else {}
        pending.difference_update(connected)
        if actor_id not in connected:
            pending.add(actor_id)
        if len(pending) > 500 or (key not in self._join_graces and len(self._join_graces) >= MAX_OBSERVATIONS):
            self._join_graces.pop(key, None)
            return
        self._join_graces[key] = (grace_until, pending)

    def transition(self, guild, member_id, before, after):
        """Called only by actual gateway channel-change events; never a timer."""
        if getattr(before, "id", None) == getattr(after, "id", None):
            return False
        for channel in (before, after):
            if channel is None:
                continue
            key = (guild.id, channel.id)
            self.invalidate(*key)
            if self._cached(guild, channel) is not None and key in self._join_graces:
                self._join_graces[key][1].discard(member_id)
        if before is None or not self._verified_empty(guild, before):
            return False
        if len(self._departures) >= MAX_OBSERVATIONS:
            self._departures.clear()
        self._departures[(guild.id, before.id)] = self.clock()
        return True

    def departure_ready(self, guild, channel, *, grace_until, now):
        key = (guild.id, channel.id)
        if not self._verified_empty(guild, channel):
            self.invalidate(*key)
            return False
        stamp = self._departures.get(key)
        if stamp is None or not DEPARTURE_GRACE_SECONDS <= self.clock() - stamp <= DEPARTURE_MAX_AGE_SECONDS:
            return False
        if now < grace_until:
            tracked = self._join_graces.get(key)
            if tracked is None or tracked[0] != grace_until or tracked[1]:
                return False
        return True

    def eligible(self, guild, channel):
        key = (guild.id, channel.id)
        if not self._verified_empty(guild, channel):
            self.invalidate(*key)
            return False
        now = self.clock()
        if key not in self._empty:
            if len(self._empty) >= MAX_OBSERVATIONS:
                self.invalidate()
            self._empty[key] = now
            return False
        if now < self._empty[key]:
            self._empty[key] = now
            return False
        return now - self._empty[key] >= EMPTY_GRACE_SECONDS
