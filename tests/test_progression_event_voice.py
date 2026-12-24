"""XP for time in the event voice, against the real Skill code (offline)."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import discord

from services import progression_appreciation as bridge, progression_board, progression_event_voice as timed
from services import progression_structure as structure
from tests import test_progression_appreciation as say_thanks


def with_source(config, **changes):
    config["xpSources"][timed.SOURCE] = {**timed.planned_source({}), **changes}
    return config


@unittest.skipUnless(say_thanks.SKILLS, "Skill packages are not installed")
class EventVoiceXpTests(unittest.IsolatedAsyncioTestCase):
    setUp = say_thanks.SayThanksEndToEndTests.setUp
    tearDown = say_thanks.SayThanksEndToEndTests.tearDown
    seed_event = say_thanks.SayThanksEndToEndTests.seed_event
    fetch_member = say_thanks.SayThanksEndToEndTests.fetch_member
    connect = say_thanks.SayThanksEndToEndTests.connect
    fake_entry = say_thanks.SayThanksEndToEndTests.fake_entry

    async def asyncSetUp(self):
        await bridge.set_enabled(self.bot, say_thanks.GUILD, True, now=say_thanks.EPOCH)
        self.xp = self.runtime.stores["progression"].data
        with_source(self.xp["config.v1"])
        self.sampler = bridge.PresenceSampler(clock=lambda: float(self.now))
        self.tracker = timed.EventVoiceTracker()
        self.lose_answers = 0
        original = self.runtime.call_management

        async def call(*, contract_id, payload, **kwargs):
            if contract_id != "progression.record-activity.v1":
                return await original(contract_id=contract_id, payload=payload, **kwargs)
            ctx = say_thanks.SimpleNamespace(guild_id=kwargs["guild_id"], actor_id=None, audit=say_thanks.Audit(),
                                             storage=self.runtime.stores["progression"],
                                             discord=say_thanks.SkillDiscord())
            result = await self.runtime.xp_skill.record_activity(ctx, payload)
            if self.lose_answers:
                self.lose_answers -= 1
                raise RuntimeError("lost answer")
            return result
        self.runtime.call_management = call

    async def run_minutes(self, minutes):
        with patch.object(discord.VoiceChannel, "members", property(lambda ch: list(self.members.values()))), \
                patch.object(bridge, "ensure_entry", self.fake_entry), \
                patch("cogs.progression_activity.emit_progression_award_notice"):
            for _ in range(minutes):
                await bridge.cycle(self.bot, self.guild, self.sampler, {}, now=self.now, event_voice=self.tracker)
                self.now += 60

    def earned(self, member):
        return self.xp.get(f"member.v1:{member}", {}).get("sourceXp", {}).get(timed.SOURCE, 0)

    async def test_ten_minutes_then_hour_bonus_once(self):
        self.connect(11, 22, 44, bot_ids=(77,))  # 44 did not join the event
        await self.run_minutes(10)
        self.assertEqual(self.earned(11), 0)
        await self.run_minutes(1)
        self.assertEqual((self.earned(11), self.earned(22), self.earned(44), self.earned(77)), (5, 5, 0, 0))
        await self.run_minutes(45)  # 55 confirmed minutes
        self.assertEqual(self.earned(11), 5 * 5 + 20)
        await self.run_minutes(65)  # two hours: no second bonus
        self.assertEqual(self.earned(11), 12 * 5 + 20)

    async def test_alone_deafened_or_with_a_guest_earns_nothing(self):
        self.connect(11)
        await self.run_minutes(12)
        self.connect(11, 44)
        await self.run_minutes(12)
        self.connect(11, 22)
        self.xp["config.v1"]["xpSources"]["voice"]["excludeDeafened"] = True
        self.members[22].voice.self_deaf = True
        await self.run_minutes(12)
        self.assertEqual((self.earned(11), self.earned(22)), (0, 0))

    async def test_short_break_keeps_the_minutes(self):
        self.connect(11, 22)
        await self.run_minutes(6)
        self.connect(22)
        await self.run_minutes(5)
        self.connect(11, 22)
        await self.run_minutes(6)
        self.assertEqual(self.earned(11), 5)

    async def test_lost_answer_and_restart_never_pay_twice(self):
        self.connect(11, 22)
        self.lose_answers = 2
        await self.run_minutes(13)
        self.assertEqual((self.earned(11), self.tracker.pending(say_thanks.GUILD, now=self.now)), (5, []))
        await self.run_minutes(43)
        self.assertEqual(self.earned(11), 45)
        self.tracker = timed.EventVoiceTracker()
        await self.run_minutes(5)
        self.assertEqual(self.earned(11), 45)

    async def test_disabled_source_and_finished_session_leave_nothing_behind(self):
        self.connect(11, 22)
        with_source(self.xp["config.v1"], enabled=False)
        await self.run_minutes(15)
        self.assertEqual((self.earned(11), self.tracker._rows), (0, {}))
        with_source(self.xp["config.v1"])
        await self.run_minutes(5)
        self.assertTrue(self.tracker._rows)
        self.now = say_thanks.START + 181 * 60
        await self.run_minutes(1)
        self.assertEqual(self.tracker._rows, {})


class TrackerTests(unittest.TestCase):
    """Runs without the Event Manager package, so also in CI."""

    def test_units_hour_bonus_and_unsent_awards(self):
        tracker = timed.EventVoiceTracker()
        session = SimpleNamespace(event_id="raid", start_at=600, end_at=10_000)
        for minute in range(60):
            tracker.add(1, session, 7, 600 + minute * 60, 660 + minute * 60, total=(minute + 1) * 60)
        rows = tracker.pending(1, now=4200)
        self.assertEqual([payload["units"] for _, payload in rows], [1, 1, 1, 1, 1, timed.HOUR_UNITS, 1])
        self.assertEqual(len({payload["dedupeKey"] for _, payload in rows}), 7)
        self.assertEqual(tracker.pending(2, now=4200), [])
        self.assertEqual(len(tracker.pending(1, now=10_001)), 7)  # retried after the session
        for key, payload in rows:
            tracker.ack(key, payload)
        self.assertEqual((tracker.pending(1, now=10_001), tracker._rows), ([], {}))


class TextAndSetupTests(unittest.TestCase):
    def config(self):
        return {"xpSources": {}, "appreciationXp": {"enabled": True, "xp": 5, "dailyCap": 1_000_000}}

    def test_apply_template_adds_the_source_once(self):
        sources, _, notes = structure.planned_policy(self.config())
        self.assertEqual(sources[timed.SOURCE], {"enabled": True, "xp": 5, "dailyCap": progression_board.NO_DAILY_LIMIT})
        self.assertTrue(any("event voice" in note for note in notes))
        tuned = with_source(self.config(), enabled=False, xp=9)
        self.assertEqual(structure.planned_policy(tuned)[0][timed.SOURCE]["xp"], 9)

    def test_guide_promises_it_only_while_presence_is_counted(self):
        line = "5 XP per 10 minutes, +20 XP after about an hour"
        config = with_source(self.config())
        self.assertIn(line, structure.info_text(config))
        config["appreciationXp"]["enabled"] = False
        self.assertNotIn(line, structure.info_text(config))


if __name__ == "__main__":
    unittest.main()
