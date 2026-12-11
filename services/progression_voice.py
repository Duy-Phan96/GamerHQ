"""Transient, tenant-scoped observation windows for the existing voice sampler."""
from __future__ import annotations

MAX_RETRY_MINUTES = 10


class VoiceWindowTracker:
    """Count only elapsed intervals bounded by consecutive observed minutes.

    Partial windows are deliberately discarded on restart or policy change.
    One pending payload per member is retried verbatim, not recalculated.
    The Skill owns the durable overlap marker and atomic award receipt.
    """

    def __init__(self):
        self.windows = {}
        self.pending = {}
        self.policies = {}
        self.samples = {}

    def clear_guild(self, guild_id):
        for store in (self.windows, self.pending):
            for key in tuple(store):
                if key[0] == guild_id:
                    del store[key]
        self.policies.pop(guild_id, None)
        self.samples.pop(guild_id, None)

    def invalidate(self, guild_id, member_ids):
        """Discard unfinished intervals after a gateway eligibility interruption.

        A completed pending receipt remains retryable. Remove interrupted
        members from the last sample too, so an in-flight acknowledgement
        cannot resurrect an invalidated interval.
        """
        affected = set(member_ids)
        for member_id in affected:
            self.windows.pop((guild_id, member_id), None)
        if guild_id in self.samples:
            minute, eligible = self.samples[guild_id]
            self.samples[guild_id] = (minute, eligible - affected)

    def sample(self, guild_id, eligible, minute, window, *, policy):
        if self.policies.get(guild_id) != policy:
            self.clear_guild(guild_id)
            self.policies[guild_id] = policy
        eligible = set(eligible)
        previous_sample = self.samples.get(guild_id)
        if previous_sample is not None and minute < previous_sample[0]:
            self.clear_guild(guild_id)
            self.policies[guild_id] = policy
        self.samples[guild_id] = (minute, eligible)
        for key in tuple(self.windows):
            if key[0] == guild_id and key[1] not in eligible:
                self.windows.pop(key)
        for key, (created, _) in tuple(self.pending.items()):
            if key[0] == guild_id and minute - created > MAX_RETRY_MINUTES:
                self.pending.pop(key)
        for member_id in sorted(eligible):
            key = guild_id, member_id
            if key in self.pending:
                continue
            start, last = self.windows.get(key, (minute, minute))
            if minute == last:
                self.windows[key] = (start, last)
                continue
            if minute != last + 1:
                self.windows[key] = (minute, minute)
                continue
            if minute - start < window:
                self.windows[key] = (start, minute)
                continue
            start_at, end_at = start * 60, minute * 60
            payload = {"memberId": member_id, "source": "voice", "units": 1,
                "windowStartAt": start_at, "windowEndAt": end_at, "occurredAt": end_at,
                "dedupeKey": f"voice:{guild_id}:{member_id}:{start_at}:{end_at}"}
            self.pending[key] = (minute, payload)
            self.windows.pop(key, None)
        return tuple(dict(payload) for key, (_, payload) in sorted(self.pending.items()) if key[0] == guild_id)

    def ack(self, guild_id, member_id, dedupe_key):
        key = guild_id, member_id
        pending = self.pending.get(key)
        if pending is None or pending[1]["dedupeKey"] != dedupe_key:
            return False
        del self.pending[key]
        minute, eligible = self.samples[guild_id]
        if member_id in eligible:
            self.windows[key] = (minute, minute)
        return True
