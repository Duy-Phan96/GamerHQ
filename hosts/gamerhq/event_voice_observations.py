"""Conservative process-local gateway observations, never a resource registry."""
from dataclasses import dataclass
import math
import re
import time

import discord

EMPTY_GRACE_SECONDS = 120
MAX_OBSERVATIONS = 4096
MAX_PRESENCE_AUTHORITIES = 500
MAX_PRESENCE_MEMBERS = 4096
MAX_PRESENCE_SEGMENT_SECONDS = 60
MAX_PRESENCE_SAMPLE_GAP_SECONDS = 65


def _discord_id(value):
    return type(value) is int and 0 < value < 2**64


def _positive(value):
    return type(value) is int and 0 < value < 2**63


@dataclass(frozen=True)
class OccurrenceVoiceAuthority:
    """A trusted, current native occurrence projection, never a user payload.

    Construct only after resolving the authoritative Skill resource, current
    revisions, allowed roster and explicit activation epoch. The roster is an
    access bound, not proof of actual presence. No resolver is registered yet.
    """
    guild_id: int
    event_id: str
    start_at: int
    end_at: int
    channel_id: int
    event_revision: int
    occurrence_revision: int
    epoch: int
    allowed_members: frozenset[int]

    def validate(self, guild_id):
        if not _discord_id(self.guild_id) or self.guild_id != guild_id:
            raise PermissionError("Occurrence voice authority belongs to another guild.")
        if (not isinstance(self.event_id, str)
                or not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", self.event_id)
                or not _discord_id(self.channel_id)
                or not all(_positive(value) for value in (self.start_at, self.end_at,
                    self.event_revision, self.occurrence_revision, self.epoch))
                or not self.epoch <= self.start_at < self.end_at
                or self.end_at - self.start_at > 86400
                or not isinstance(self.allowed_members, frozenset)
                or len(self.allowed_members) > MAX_PRESENCE_AUTHORITIES
                or any(not _discord_id(member) for member in self.allowed_members)):
            raise ValueError("Invalid native occurrence voice authority.")


@dataclass(frozen=True)
class ConfirmedPresence:
    authority: OccurrenceVoiceAuthority
    member_id: int
    observed_from: int
    observed_until: int

    def ledger_fields(self):
        """Portable internal evidence shape; not an exposed management API."""
        a = self.authority
        return {"event_id": a.event_id, "start_at": a.start_at,
                "member": str(self.member_id), "channel_id": str(a.channel_id),
                "event_revision": a.event_revision, "occurrence_revision": a.occurrence_revision,
                "observed_from": self.observed_from, "observed_until": self.observed_until,
                "epoch": a.epoch}


class EventVoiceObservations:
    def __init__(self, *, ready, clock=time.monotonic):
        self.ready = ready
        self.clock = clock
        self._empty = {}
        self._presence = {}

    def invalidate(self, guild_id=None, channel_id=None):
        if guild_id is None:
            self._empty.clear()
            self._presence.clear()
        elif channel_id is not None:
            self._empty.pop((guild_id, channel_id), None)
        else:
            for store in (self._empty, self._presence):
                for key in list(store):
                    if key[0] == guild_id:
                        store.pop(key, None)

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


    def voice_transition(self, member, before, after):
        """Existing gateway listener invalidates only actual channel moves.

        Cleanup's channel invalidation is deliberately separate: mute/deaf
        changes and an occupied cleanup probe must not erase Thanks presence.
        """
        guild_id, member_id = member.guild.id, member.id
        if getattr(before.channel, "id", None) == getattr(after.channel, "id", None):
            return
        for key, (authority, stamp, monotonic_stamp, members) in tuple(self._presence.items()):
            if key[0] == guild_id and member_id in members:
                self._presence[key] = (authority, stamp, monotonic_stamp, members - {member_id})

    @staticmethod
    def _confirmed_humans(guild, authority):
        channel = guild.get_channel(authority.channel_id)
        if (not isinstance(channel, discord.VoiceChannel) or channel.id != authority.channel_id
                or channel.guild.id != guild.id):
            return frozenset()
        states = channel.voice_states
        if not isinstance(states, dict):
            return frozenset()
        # voice_states includes users not present in the Member cache. Do not
        # infer human identity from a roster or unknown raw state.
        humans = set()
        for member_id in authority.allowed_members:
            state = states.get(member_id)
            if getattr(getattr(state, "channel", None), "id", None) != channel.id:
                continue
            member = guild.get_member(member_id)
            if (member is not None and getattr(member, "id", None) == member_id
                    and getattr(getattr(member, "guild", None), "id", None) == guild.id
                    and getattr(member, "bot", None) is False
                    and getattr(getattr(getattr(member, "voice", None), "channel", None), "id", None)
                    == channel.id):
                humans.add(member_id)
        return frozenset(humans)

    def sample_presence(self, guild, authorities, *, observed_at):
        """Uncalled candidate hook for the existing minute cadence.

        Only exact current authority plus both gateway observations and no
        observed intervening movement can contribute. A short sampler jitter
        may produce at most 60 verified seconds; longer/missed intervals and
        clock jumps are discarded. No new scheduler or durable state.
        Caller must bind admitted tenant, provide fresh complete authorities
        and only call while a continuous gateway session is verified.
        """
        guild_id = guild.id
        try:
            gateway_ready = self.ready() is True
        except Exception:
            gateway_ready = False
        if not gateway_ready:
            self.invalidate()
            return ()
        if not _discord_id(guild_id) or guild.unavailable is not False:
            self.invalidate(guild_id)
            return ()
        previous = {key: value for key, value in self._presence.items() if key[0] == guild_id}
        # Replace the entire tenant snapshot. Missing/invalid authority cannot
        # bridge two observations across a failed/partial query.
        for key in previous:
            self._presence.pop(key, None)
        if (not _positive(observed_at) or not isinstance(authorities, tuple)
                or len(authorities) > MAX_PRESENCE_AUTHORITIES):
            raise ValueError("Invalid occurrence presence snapshot.")
        now_mono = self.clock()
        if not isinstance(now_mono, (int, float)) or not math.isfinite(now_mono):
            return ()
        seen_channels, seen_occurrences = set(), set()
        current = {}
        for authority in authorities:
            if not isinstance(authority, OccurrenceVoiceAuthority):
                raise ValueError("Invalid occurrence presence authority.")
            authority.validate(guild_id)
            occurrence = (authority.event_id, authority.start_at)
            if authority.channel_id in seen_channels or occurrence in seen_occurrences:
                raise ValueError("Ambiguous occurrence voice authority.")
            seen_channels.add(authority.channel_id)
            seen_occurrences.add(occurrence)
            if not authority.start_at <= observed_at <= authority.end_at:
                continue
            humans = self._confirmed_humans(guild, authority)
            if humans:
                current[(guild_id, authority.channel_id)] = (authority, observed_at, now_mono, humans)
        if (len(self._presence) + len(current) > MAX_OBSERVATIONS
                or sum(len(value[3]) for value in self._presence.values())
                + sum(len(value[3]) for value in current.values()) > MAX_PRESENCE_MEMBERS):
            self._presence.clear()
            return ()
        segments = []
        for key, (authority, stamp, monotonic_stamp, members) in sorted(current.items()):
            old = previous.get(key)
            if old is None or old[0] != authority:
                continue
            elapsed = stamp - old[1]
            monotonic_elapsed = monotonic_stamp - old[2]
            if (not 0 < elapsed <= MAX_PRESENCE_SAMPLE_GAP_SECONDS
                    or not 0 < monotonic_elapsed <= MAX_PRESENCE_SAMPLE_GAP_SECONDS
                    or abs(elapsed - monotonic_elapsed) > 2):
                continue
            seconds = min(elapsed, math.floor(monotonic_elapsed), MAX_PRESENCE_SEGMENT_SECONDS)
            if seconds <= 0:
                continue
            for member_id in sorted(members & old[3]):
                segments.append(ConfirmedPresence(authority, member_id, stamp - seconds, stamp))
        self._presence.update(current)
        return tuple(segments)
