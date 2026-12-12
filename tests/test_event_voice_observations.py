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


def presence_fixture(guild_id=1):
    from types import SimpleNamespace
    from hosts.gamerhq.event_voice_observations import OccurrenceVoiceAuthority
    guild, channel = fixture()
    guild.id = guild_id
    channel.guild = guild
    members = {ident: SimpleNamespace(id=ident, guild=guild, bot=(ident == 99),
                voice=SimpleNamespace(channel=channel, self_mute=True, self_deaf=True))
               for ident in (7, 8, 99)}
    guild.get_member.side_effect = members.get
    channel.voice_states = {ident: member.voice for ident, member in members.items()}
    channel.voice_states[42] = SimpleNamespace(channel=channel)  # unknown Member
    channel.members = list(members.values())
    authority = OccurrenceVoiceAuthority(guild_id=guild_id, event_id="native-fixture",
        start_at=1000, end_at=8200, channel_id=channel.id, event_revision=1,
        occurrence_revision=1, epoch=900, allowed_members=frozenset((7, 8, 42, 99, 123)))
    return guild, channel, members, authority


def test_presence_counts_humans_only_even_deaf_muted_solo_and_afk():
    from types import SimpleNamespace
    guild, channel, members, authority = presence_fixture()
    guild.afk_channel = channel
    del channel.voice_states[8]  # roster membership is not actual attendance
    channel.members.remove(members[8])
    now = 100
    observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    assert observer.sample_presence(guild, (authority,), observed_at=1000) == ()
    now += 60
    # An occupied cleanup probe cannot erase valid human presence.
    assert not observer.eligible(guild, channel)
    observer.voice_transition(members[7], SimpleNamespace(channel=channel, self_deaf=False),
                              SimpleNamespace(channel=channel, self_deaf=True))
    segment, = observer.sample_presence(guild, (authority,), observed_at=1060)
    assert segment.member_id == 7
    assert segment.ledger_fields() == {"event_id": "native-fixture", "start_at": 1000,
        "member": "7", "channel_id": "300", "event_revision": 1, "occurrence_revision": 1,
        "observed_from": 1000, "observed_until": 1060, "epoch": 900}


def test_departure_and_rejoin_between_samples_excludes_only_that_member():
    from types import SimpleNamespace
    guild, channel, members, authority = presence_fixture()
    now = 100
    observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    observer.sample_presence(guild, (authority,), observed_at=1000)
    observer.voice_transition(members[7], SimpleNamespace(channel=channel), SimpleNamespace(channel=None))
    observer.voice_transition(members[7], SimpleNamespace(channel=None), SimpleNamespace(channel=channel))
    now += 60
    segment, = observer.sample_presence(guild, (authority,), observed_at=1060)
    assert segment.member_id == 8
    now += 60
    assert [s.member_id for s in observer.sample_presence(guild, (authority,), observed_at=1120)] == [7, 8]


def test_authority_revision_generation_epoch_and_missing_snapshot_break_continuity():
    from dataclasses import replace
    guild, channel, _, authority = presence_fixture()
    now = 100
    observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    observer.sample_presence(guild, (authority,), observed_at=1000)
    for changes in ({"event_revision": 2}, {"occurrence_revision": 2},
                    {"epoch": 901}, {"allowed_members": frozenset((7,))}):
        now += 60
        authority = replace(authority, **changes)
        assert observer.sample_presence(guild, (authority,), observed_at=900+now) == ()
    now += 60
    assert observer.sample_presence(guild, (), observed_at=900+now) == ()
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=900+now) == ()
    # Recreated channel has a distinct generation even for the same occurrence.
    now += 60
    channel.id = 301
    authority = replace(authority, channel_id=301)
    assert observer.sample_presence(guild, (authority,), observed_at=900+now) == ()
    now += 60
    segment, = observer.sample_presence(guild, (authority,), observed_at=900+now)
    assert segment.ledger_fields()["channel_id"] == "301"


def test_reconnect_restart_jitter_wall_clock_jump_and_missed_sample():
    guild, _, _, authority = presence_fixture()
    now, ready = 100, True
    observer = EventVoiceObservations(ready=lambda: ready, clock=lambda: now)
    observer.sample_presence(guild, (authority,), observed_at=1000)
    now += 63
    segments = observer.sample_presence(guild, (authority,), observed_at=1063)
    assert len(segments) == 2
    assert all(s.observed_until - s.observed_from == 60 and s.observed_from == 1003 for s in segments)
    now += 120
    assert observer.sample_presence(guild, (authority,), observed_at=1183) == ()
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=1244)
    now += 10
    assert observer.sample_presence(guild, (authority,), observed_at=1304) == ()
    ready = False
    assert observer.sample_presence(guild, (authority,), observed_at=1305) == ()
    ready = True
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=1365) == ()
    observer.invalidate()
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=1425) == ()
    restarted = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    now += 60
    assert restarted.sample_presence(guild, (authority,), observed_at=1485) == ()


def test_tenant_isolation_and_invalid_authorities_fail_closed():
    from dataclasses import replace
    import pytest
    guild, _, _, authority = presence_fixture()
    other, _, _, foreign = presence_fixture(2)
    now = 100
    observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    observer.sample_presence(guild, (authority,), observed_at=1000)
    observer.sample_presence(other, (foreign,), observed_at=1000)
    now += 60
    with pytest.raises(PermissionError):
        observer.sample_presence(guild, (foreign,), observed_at=1060)
    assert len(observer.sample_presence(other, (foreign,), observed_at=1060)) == 2
    assert observer.sample_presence(guild, (authority,), observed_at=1060) == ()
    now += 60
    with pytest.raises(ValueError):
        observer.sample_presence(guild, (authority, authority), observed_at=1120)
    with pytest.raises(ValueError):
        observer.sample_presence(guild, (replace(authority, epoch=1001),), observed_at=1120)
    observer.invalidate(guild.id)
    assert len(observer.sample_presence(other, (foreign,), observed_at=1120)) == 2
    assert observer.sample_presence(guild, (authority,), observed_at=1120) == ()


def test_unavailable_outside_schedule_and_unknown_cache_never_credit():
    guild, channel, members, authority = presence_fixture()
    now = 100
    observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    assert observer.sample_presence(guild, (authority,), observed_at=999) == ()
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=1059) == ()
    guild.unavailable = True
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=1119) == ()
    guild.unavailable = False
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=1179) == ()
    channel.voice_states = {}
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=1239) == ()
    channel.voice_states = {7: members[7].voice, 8: members[8].voice}
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=1299) == ()
    now += 60
    members[7].guild = presence_fixture(2)[0]
    segment, = observer.sample_presence(guild, (authority,), observed_at=1359)
    assert segment.member_id == 8
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=authority.end_at+1) == ()


def test_bounded_snapshot_drops_observations_instead_of_partial_credit(monkeypatch):
    from hosts.gamerhq import event_voice_observations as module
    guild, _, _, authority = presence_fixture()
    now = 100
    observer = EventVoiceObservations(ready=lambda: True, clock=lambda: now)
    observer.sample_presence(guild, (authority,), observed_at=1000)
    monkeypatch.setattr(module, "MAX_PRESENCE_MEMBERS", 1)
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=1060) == ()
    assert not observer._presence
    monkeypatch.setattr(module, "MAX_PRESENCE_MEMBERS", 4096)
    now += 60
    assert observer.sample_presence(guild, (authority,), observed_at=1120) == ()
