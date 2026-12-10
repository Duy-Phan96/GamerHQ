import unittest
from types import SimpleNamespace
from services.progression_voice import VoiceWindowTracker
from cogs.progression_activity import eligible_voice_members


class VoiceWindowTests(unittest.TestCase):
    def test_exact_elapsed_window_retry_and_adjacent_interval(self):
        tracker = VoiceWindowTracker()
        policy = (10, True, 1)
        for minute in range(1000, 1010):
            self.assertEqual(tracker.sample(1, {7}, minute, 10, policy=policy), ())
        first, = tracker.sample(1, {7}, 1010, 10, policy=policy)
        self.assertEqual(first["windowEndAt"] - first["windowStartAt"], 600)
        self.assertEqual(first["occurredAt"], first["windowEndAt"])
        self.assertEqual(tracker.sample(1, {7}, 1010, 10, policy=policy), (first,))
        self.assertEqual(tracker.sample(1, {7}, 1011, 10, policy=policy), (first,))
        self.assertFalse(tracker.ack(1, 7, "wrong"))
        self.assertTrue(tracker.ack(1, 7, first["dedupeKey"]))
        for minute in range(1012, 1021):
            self.assertEqual(tracker.sample(1, {7}, minute, 10, policy=policy), ())
        second, = tracker.sample(1, {7}, 1021, 10, policy=policy)
        self.assertGreaterEqual(second["windowStartAt"], first["windowEndAt"])
        self.assertNotEqual(second["dedupeKey"], first["dedupeKey"])

    def test_missed_duplicate_minutes_leave_policy_change_and_guild_isolation(self):
        tracker = VoiceWindowTracker()
        policy = (2, True, 1)
        self.assertEqual(tracker.sample(1, {7}, 100, 2, policy=policy), ())
        self.assertEqual(tracker.sample(1, {7}, 100, 2, policy=policy), ())
        self.assertEqual(tracker.sample(2, {7}, 101, 2, policy=policy), ())
        self.assertEqual(tracker.sample(1, {7}, 103, 2, policy=policy), ())
        self.assertEqual(tracker.sample(1, {}, 104, 2, policy=policy), ())
        self.assertEqual(tracker.sample(1, {7}, 105, 2, policy=policy), ())
        self.assertEqual(tracker.sample(1, {7}, 106, 2, policy=(2, True, 2)), ())
        self.assertEqual(tracker.sample(1, {7}, 107, 2, policy=(2, True, 2)), ())
        award, = tracker.sample(1, {7}, 108, 2, policy=(2, True, 2))
        self.assertEqual(award["windowStartAt"], 106 * 60)
        self.assertEqual(tracker.sample(2, {7}, 108, 2, policy=policy), ())
        tracker.clear_guild(1)
        self.assertEqual(tracker.sample(1, {7}, 109, 2, policy=policy), ())

    def test_deafened_policy_needs_two_eligible_humans(self):
        def member(i, *, bot=False, deaf=False, muted=False):
            return SimpleNamespace(id=i, bot=bot, voice=SimpleNamespace(self_deaf=deaf, deaf=False, self_mute=muted))
        channel = SimpleNamespace(id=12, members=[member(1, muted=True), member(2, deaf=True), member(3, bot=True)])
        guild = SimpleNamespace(afk_channel=None)
        self.assertEqual(eligible_voice_members(guild, channel, exclude_deafened=True), ())
        channel.members.append(member(4))
        self.assertEqual(tuple(m.id for m in eligible_voice_members(guild, channel, exclude_deafened=True)), (1, 4))
        guild.afk_channel = SimpleNamespace(id=12)
        self.assertEqual(eligible_voice_members(guild, channel, exclude_deafened=True), ())
