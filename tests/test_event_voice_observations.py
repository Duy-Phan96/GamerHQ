"""Offline tests for conservative gateway observations; no Gateway starts."""
from unittest.mock import MagicMock

import discord

from hosts.gamerhq.event_voice_observations import EventVoiceObservations


def fixture():
    guild = MagicMock(spec=discord.Guild)
    guild.id, guild.unavailable = 1, False
    channel = MagicMock(spec=discord.VoiceChannel)
    channel.id, channel.guild, channel.category_id = 300, guild, 10
    channel.voice_states, channel.members = {}, []
    guild.get_channel.return_value = channel
    return guild, channel


def test_empty_requires_two_observations_and_resets_after_rejoin():
    guild, channel = fixture()
    now = 100
    observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    assert not observer.eligible(guild, channel)
    now += 119
    assert not observer.eligible(guild, channel)
    now += 1
    assert observer.eligible(guild, channel)
    observer.invalidate(guild.id, channel.id)
    assert not observer.eligible(guild, channel)
    now += 120
    assert observer.eligible(guild, channel)


def test_unknown_uncached_occupied_and_disconnected_fail_closed():
    guild, channel = fixture()
    now, ready = 100, True
    observer = EventVoiceObservations(ready=lambda: ready, clock=lambda: now)
    assert not observer.eligible(guild, channel)
    now += 120
    channel.voice_states = {42: object()}
    assert not observer.eligible(guild, channel)
    channel.voice_states = {}
    assert not observer.eligible(guild, channel)
    now += 120
    ready = False
    assert not observer.eligible(guild, channel)
    ready = True
    assert not observer.eligible(guild, channel)
    now += 120
    guild.unavailable = True
    assert not observer.eligible(guild, channel)
    guild.unavailable = False
    guild.get_channel.return_value = None
    assert not observer.eligible(guild, channel)
    guild.get_channel.return_value = channel
    assert not observer.eligible(guild, channel)


def test_restart_tenant_invalidation_and_parent_mismatch_never_reuse_observations():
    guild, channel = fixture()
    other_guild, other_channel = fixture()
    other_guild.id = 2
    now = 100
    observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    assert not observer.eligible(guild, channel)
    assert not observer.eligible(other_guild, other_channel)
    now += 120
    assert observer.eligible(guild, channel)
    observer.invalidate(guild.id)
    assert not observer.eligible(guild, channel)
    assert observer.eligible(other_guild, other_channel)
    restarted = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    assert not restarted.eligible(other_guild, other_channel)
    wrong = MagicMock(spec=discord.VoiceChannel)
    wrong.id, wrong.guild, wrong.category_id = channel.id, guild, 11
    wrong.members = []
    assert not observer.eligible(guild, wrong)

def test_last_departure_short_guard_and_pending_join_invalidation():
    guild, channel = fixture()
    now = 100
    observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    observer.join_requested(guild, channel, actor_id=42, previous_grace=0, grace_until=220, now=now)
    channel.voice_states, channel.members = {42: object()}, [object()]
    assert not observer.transition(guild, 42, None, channel)
    observer.join_requested(guild, channel, actor_id=43, previous_grace=220, grace_until=221, now=now)
    channel.voice_states, channel.members = {}, []
    assert observer.transition(guild, 42, channel, None)
    now += 3
    assert not observer.departure_ready(guild, channel, grace_until=221, now=now)
    channel.voice_states, channel.members = {43: object()}, [object()]
    observer.transition(guild, 43, None, channel)
    channel.voice_states, channel.members = {}, []
    assert observer.transition(guild, 43, channel, None)
    assert not observer.departure_ready(guild, channel, grace_until=221, now=now)
    now += 3
    assert observer.departure_ready(guild, channel, grace_until=221, now=now)
    observer.join_requested(guild, channel, actor_id=44, previous_grace=221, grace_until=226, now=now)
    assert not observer.departure_ready(guild, channel, grace_until=226, now=now)
    observer.invalidate()
    assert not observer.departure_ready(guild, channel, grace_until=226, now=now)


def test_unknown_prior_join_grace_and_stale_departure_never_accelerate():
    guild, channel = fixture()
    now = 100
    observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    observer.join_requested(guild, channel, actor_id=42, previous_grace=200, grace_until=220, now=now)
    assert observer.transition(guild, 42, channel, None)
    now += 3
    assert not observer.departure_ready(guild, channel, grace_until=220, now=now)
    now += 120
    assert not observer.departure_ready(guild, channel, grace_until=220, now=now)
    assert observer.transition(guild, 42, channel, None)
    now += 3
    assert observer.departure_ready(guild, channel, grace_until=220, now=now)
    channel.voice_states = {42: object()}
    assert not observer.departure_ready(guild, channel, grace_until=220, now=now)
