"""Say Thanks (#511 R3/R4): Host bridge against the real Event Manager 0.1.13
and Progression 0.4.0 Skill code, with in-memory storage and Discord fakes.

Offline only: this proves the Host/Skill dataflow, not live Discord behaviour.
"""
import asyncio
from copy import deepcopy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from database import db
from services import profile_thanks, progression_appreciation as bridge

try:
    from gamerhq_skill_event_manager.skill import EventManagerSkill
    from gamerhq_skill_xp_progression.progression import ProgressionSkill, DEFAULT_CONFIG
    SKILLS = bridge.EVENT_CONTRACTS <= {c.id for c in EventManagerSkill.manifest.management_apis.exposes} and (
        bridge.XP_CONTRACTS <= {c.id for c in ProgressionSkill.manifest.management_apis.exposes})
except ImportError:  # pragma: no cover - older pinned packages
    SKILLS = False

GUILD = 1
START = 1_760_000_000
EPOCH = START - 100


class Store:
    def __init__(self):
        self.data = {}

    async def get(self, key):
        return deepcopy(self.data.get(key))

    async def transact(self, *, checks, writes):
        if any(self.data.get(k) != v for k, v in checks.items()):
            return False
        for key, value in writes.items():
            if value is None:
                self.data.pop(key, None)
            else:
                self.data[key] = deepcopy(value)
        return True

    async def compare_and_set(self, key, before, after):
        return await self.transact(checks={key: before}, writes={key: after})

    async def list_keys(self, *, prefix, after, limit):
        return sorted(k for k in self.data if k.startswith(prefix) and k > after)[:limit]


class Audit:
    async def write(self, **kwargs):
        return None


class SkillDiscord:
    async def get_member(self, *, member_id):
        return SimpleNamespace(id=member_id, display_name="Member", is_bot=False)

    async def grant_role(self, **kwargs):
        return True

    async def remove_role(self, **kwargs):
        return True

    async def send_message(self, **kwargs):
        raise AssertionError("Say Thanks must not post publicly.")


class Runtime:
    """Routes management calls to the real Skill objects."""

    def __init__(self, clock):
        self.event_skill, self.xp_skill = EventManagerSkill(), ProgressionSkill()
        self.stores = {"event-manager": Store(), "progression": Store()}
        self.stores["progression"].data["config.v1"] = deepcopy(DEFAULT_CONFIG)
        self.manifests = {"event-manager": self.event_skill.manifest, "progression": self.xp_skill.manifest}
        self.registry = SimpleNamespace(contains=lambda s: s in self.manifests,
                                        get=lambda s: SimpleNamespace(manifest=self.manifests[s]))
        self.clock = clock
        self.calls = []

    async def status(self, *, guild_id, skill_id):
        return SimpleNamespace(installed=True, enabled=True, running=True)

    async def call_management(self, *, guild_id, skill_id, contract_id, payload, actor_id=None):
        assert guild_id == GUILD
        self.calls.append(contract_id)
        ctx = SimpleNamespace(guild_id=guild_id, actor_id=actor_id, storage=self.stores[skill_id],
                              audit=Audit(), discord=SkillDiscord())
        if skill_id == "event-manager":
            from gamerhq_skill_event_manager.service import EventService
            op = contract_id.removeprefix("event-manager.").removesuffix(".v1")
            with patch.object(EventService, "__init__", _clocked(self.clock)):
                return await self.event_skill.handle(ctx, op, payload)
        handlers = {"progression.get-config.v1": self.xp_skill.get_config,
                    "progression.appreciation-award.v1": self.xp_skill.record_appreciation_receipt,
                    "progression.appreciation-setup.v1": self.xp_skill.appreciation_setup,
                    "progression.member-status.v1": self.xp_skill.member_status,
                    "progression.achievement-collection.v1": self.xp_skill.achievement_collection}
        return await handlers[contract_id](ctx, payload)


def _clocked(clock):
    def init(self, storage, *, clock_override=None, **_kwargs):
        self.storage = storage
        self.clock = clock
    return init


class Member(SimpleNamespace):
    async def send(self, content):
        self.dms.append(content)


def member(ident, channel, *, bot=False):
    return Member(id=ident, bot=bot, display_name=f"M{ident}", dms=[],
                  voice=SimpleNamespace(channel=channel))


@unittest.skipUnless(SKILLS, "Say Thanks Skill packages are not installed")
class SayThanksEndToEndTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.patches = [patch("database.db.DB_PATH", Path(self.directory.name) / "test.db"),
                        patch("config.GUILD_ID", GUILD)]
        for item in self.patches:
            item.start()
        db.init_db()
        self.now = START + 10
        self.runtime = Runtime(lambda: self.now)
        self.bot = SimpleNamespace(skill_runtime=self.runtime)
        self.channel = discord.VoiceChannel.__new__(discord.VoiceChannel)
        self.channel.id = 55
        self.sent = []
        self.channel.guild = None
        self.members = {}
        self.guild = SimpleNamespace(id=GUILD, unavailable=False, name="Test", me=SimpleNamespace(id=999),
                                     get_channel=lambda cid: self.channel if cid == 55 else None,
                                     get_member=lambda mid: self.members.get(mid),
                                     fetch_member=self.fetch_member)
        self.channel.guild = self.guild
        self.seed_event()

    async def fetch_member(self, ident):
        return self.members[ident]

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.directory.cleanup()

    def seed_event(self):
        store = self.runtime.stores["event-manager"].data
        store["event.v2:raid"] = {"id": "raid", "status": "active", "revision": 3, "ownerId": "11",
                                  "members": ["11", "22", "33"],
                                  "config": {"name": "Raid", "voiceEnabled": True, "durationMinutes": 180}}
        store[f"occurrence.v2:raid:{START}"] = {"id": f"raid:{START}", "startAt": START, "status": "active",
                                                "revision": 2, "participants": ["11", "22", "33"]}
        store["event-voice.v1:raid"] = {"voice": {"resourceKey": "voice:raid", "channelId": "55"},
                                        "pending": False, "joinGraceUntil": START}

    def connect(self, *ids, bot_ids=()):
        self.members = {i: member(i, self.channel) for i in ids}
        for i in bot_ids:
            self.members[i] = member(i, self.channel, bot=True)

    async def run_minutes(self, sampler, minutes):
        cursors = {}
        with patch.object(discord.VoiceChannel, "members", property(lambda ch: list(self.members.values()))), \
                patch.object(bridge, "ensure_entry", self.fake_entry), \
                patch("time.monotonic", lambda: float(self.now)):
            for _ in range(minutes):
                await bridge.cycle(self.bot, self.guild, sampler, cursors, now=self.now)
                self.now += 60

    async def fake_entry(self, bot, guild, authority):
        self.sent.append(authority.channel_id)

    async def test_full_flow_presence_thanks_xp_and_private_achievements(self):
        # Off by default: nothing is sampled or stored.
        sampler = bridge.PresenceSampler(clock=lambda: float(self.now))
        self.connect(11, 22, bot_ids=(77,))
        await self.run_minutes(sampler, 2)
        self.assertFalse(any(k.startswith("presence") for k in self.runtime.stores["event-manager"].data))
        self.assertEqual(self.sent, [])

        await bridge.set_enabled(self.bot, GUILD, True, now=EPOCH)
        self.assertEqual(bridge.cutover(GUILD, now=self.now), EPOCH)
        self.assertEqual(await bridge.ready(self.bot, GUILD, now=self.now), EPOCH)

        await self.run_minutes(sampler, 61)
        self.assertIn(55, self.sent)
        data = self.runtime.stores["event-manager"].data
        self.assertNotIn(f"presence.v1:raid:{START}:77", data)  # bots never count
        epoch, candidates = await bridge.candidates(self.bot, self.guild, "raid", 11)
        self.assertTrue(candidates["available"], candidates)
        self.assertEqual([r["memberId"] for r in candidates["recipients"]], ["22"])

        result = await bridge.accept(self.bot, self.guild, "raid", START, 11, [22])
        self.assertTrue(result["results"][0]["accepted"])
        again = await bridge.accept(self.bot, self.guild, "raid", START, 11, [22])
        self.assertTrue(again["results"][0]["duplicate"])

        with patch.object(discord.VoiceChannel, "members", property(lambda ch: [])):
            await bridge.cycle(self.bot, self.guild, sampler, {}, now=self.now)
        xp = self.runtime.stores["progression"].data
        self.assertEqual(xp["member.v1:11"]["totalXp"], 5)
        self.assertEqual(xp["member.v1:22"]["totalXp"], 0)
        self.assertIn("thank-you", xp["member.v1:22"]["achievements"])
        self.assertTrue(any("Thank You" in dm for dm in self.members[22].dms))
        self.assertFalse(any(k.startswith("thanks-pending") for k in data))
        stats = await bridge.member_stats(self.bot, GUILD, 22)
        self.assertEqual(stats, {"given": 0, "received": 1, "distinctRecipients": 0, "distinctGivers": 1})

        # Turning off keeps history and stops delivery.
        await bridge.set_enabled(self.bot, GUILD, False)
        self.assertIsNone(await bridge.ready(self.bot, GUILD, now=self.now))
        self.assertIn("thank-you", self.runtime.stores["progression"].data["member.v1:22"]["achievements"])

    async def test_fixed_place_counts_presence_and_allows_thanks(self):
        from services import event_voice_place
        if not bridge.places_supported(self.bot):
            self.skipTest("Event Manager 0.1.15 not installed")
        store = self.runtime.stores["event-manager"].data
        store["event.v2:raid"]["config"]["voiceEnabled"] = False
        del store["event-voice.v1:raid"]
        event_voice_place.set_place(GUILD, "raid", 55)
        await bridge.set_enabled(self.bot, GUILD, True, now=EPOCH)
        sampler = bridge.PresenceSampler(clock=lambda: float(self.now))
        self.connect(11, 22)
        await self.run_minutes(sampler, 61)
        self.assertIn(55, self.sent)
        _epoch, data = await bridge.candidates(self.bot, self.guild, "raid", 11)
        self.assertTrue(data["available"], data)
        result = await bridge.accept(self.bot, self.guild, "raid", START, 11, [22])
        self.assertTrue(result["results"][0]["accepted"])

    async def test_giver_below_sixty_minutes_and_gaps_do_not_count(self):
        await bridge.set_enabled(self.bot, GUILD, True, now=EPOCH)
        sampler = bridge.PresenceSampler(clock=lambda: float(self.now))
        self.connect(11, 22)
        await self.run_minutes(sampler, 31)
        self.now += 600  # bot offline ten minutes: no credit for the gap
        await self.run_minutes(sampler, 30)
        _epoch, data = await bridge.candidates(self.bot, self.guild, "raid", 11)
        self.assertFalse(data["available"])
        self.assertEqual(data["giverSeconds"], 3600 - 60)  # 30 + 29 paired minutes
        result = await bridge.accept(self.bot, self.guild, "raid", START, 11, [22])
        self.assertFalse(result["results"][0]["accepted"])


@unittest.skipUnless(SKILLS, "Say Thanks Skill packages are not installed")
class ProfileThanksTests(unittest.IsolatedAsyncioTestCase):
    """Owner 24.12.: Say Thanks on member cards and profiles, once a day per member."""
    setUp, tearDown = SayThanksEndToEndTests.setUp, SayThanksEndToEndTests.tearDown
    seed_event, connect = SayThanksEndToEndTests.seed_event, SayThanksEndToEndTests.connect
    fetch_member = SayThanksEndToEndTests.fetch_member

    async def asyncSetUp(self):
        self.connect(11, 22, 33, bot_ids=(77,))
        await bridge.set_enabled(self.bot, GUILD, True, now=EPOCH)

    async def thank(self, giver, recipient, now=START):
        return await profile_thanks.send(self.bot, self.guild, self.members[giver], recipient, now=now)

    def xp(self, ident):
        return self.runtime.stores["progression"].data[f"member.v1:{ident}"]

    async def test_once_a_day_per_member_with_xp_achievements_and_stats(self):
        self.assertEqual(await self.thank(11, 22), 5)
        with self.assertRaisesRegex(profile_thanks.ThanksError, "already thanked"):
            await self.thank(11, 22, START + 60)
        self.assertEqual(await self.thank(11, 33), 5)
        self.assertEqual(await self.thank(22, 11), 5)
        self.assertEqual(await self.thank(11, 22, START + 86400), 5)
        self.assertEqual((self.xp(11)["sourceXp"]["sayThanks"], self.xp(33)["totalXp"]), (15, 0))
        self.assertTrue(any("Thank You" in dm for dm in self.members[22].dms))
        self.assertEqual(await bridge.member_stats(self.bot, GUILD, 11),
                         {"given": 3, "received": 1, "distinctRecipients": 2, "distinctGivers": 1})

    async def test_refused_achievement_dm_does_not_hide_the_thanks(self):
        # Staging 24.12.: two-server mode refuses DMs with GuildAdmissionError (a PermissionError).
        with patch.object(Member, "send", side_effect=PermissionError("no guild resource")):
            self.assertEqual(await self.thank(11, 22), 5)

    async def test_day_changes_at_berlin_midnight(self):
        midnight = profile_thanks.next_reset(START)
        await self.thank(11, 22, midnight - 1)
        self.assertEqual(await self.thank(11, 22, midnight), 5)

    async def test_switching_off_and_on_does_not_allow_a_second_thanks(self):
        await self.thank(11, 22)
        await bridge.set_enabled(self.bot, GUILD, False)
        with self.assertRaisesRegex(profile_thanks.ThanksError, "not enabled"):
            await self.thank(11, 33)
        await bridge.set_enabled(self.bot, GUILD, True, now=START + 10)
        with self.assertRaisesRegex(profile_thanks.ThanksError, "already thanked"):
            await self.thank(11, 22, START + 20)
        self.assertEqual(await self.thank(11, 33, START + 20), 5)

    async def test_never_yourself_bots_or_former_members(self):
        for recipient, reason in ((11, "yourself"), (77, "Bots")):
            with self.assertRaisesRegex(profile_thanks.ThanksError, reason):
                await self.thank(11, recipient)
        gone = discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), {"code": 10007, "message": "x"})
        with patch.object(self.guild, "fetch_member", side_effect=gone), \
                self.assertRaisesRegex(profile_thanks.ThanksError, "no longer"):
            await self.thank(11, 99)

    async def test_double_click_and_lost_answer_count_once(self):
        results = await asyncio.gather(self.thank(11, 22), self.thank(11, 22), return_exceptions=True)
        self.assertEqual([r for r in results if r == 5], [5])
        call, lost = self.runtime.call_management, []

        async def lose_answer(**kwargs):
            result = await call(**kwargs)
            if kwargs["contract_id"] == bridge.AWARD:
                lost.append(result)
                raise RuntimeError("lost response")
            return result
        with patch.object(self.runtime, "call_management", lose_answer), \
                self.assertRaisesRegex(profile_thanks.ThanksError, "try again"):
            await self.thank(11, 33)
        self.assertEqual(len(lost), 2)
        self.assertEqual(await self.thank(11, 33, START + 30), 5)  # reports the XP already given
        self.assertEqual(self.xp(11)["totalXp"], 10)

    async def test_button_answers_privately_and_never_pings(self):
        button = profile_thanks.ProfileThanksButton
        self.assertIsNotNone(profile_thanks.view(GUILD, 22))
        match = button.__discord_ui_compiled_template__.fullmatch("gamerhq:profile-thanks:22")
        item = await button.from_custom_id(None, None, match)
        giver = MagicMock(spec=discord.Member, id=11, bot=False)
        interaction = SimpleNamespace(client=self.bot, guild=self.guild, user=giver,
                                      response=SimpleNamespace(defer=AsyncMock()),
                                      followup=SimpleNamespace(send=AsyncMock()))
        await item.callback(interaction)
        text, kwargs = interaction.followup.send.await_args.args[0], interaction.followup.send.await_args.kwargs
        self.assertIn("Thanks sent to <@22>. **+5 XP**", text)
        self.assertTrue(kwargs["ephemeral"])
        self.assertEqual(kwargs["allowed_mentions"].to_dict(), {"parse": []})


class SamplerTests(unittest.TestCase):
    def authority(self, **changes):
        values = dict(event_id="raid", start_at=100, end_at=10_000, channel_id=55, event_revision=1,
                      revision=1, members=frozenset({11, 22}))
        values.update(changes)
        return bridge.Authority(**values)

    def test_move_out_between_samples_breaks_the_pair(self):
        channel = discord.VoiceChannel.__new__(discord.VoiceChannel)
        channel.id = 55
        guild = SimpleNamespace(id=1, unavailable=False, get_channel=lambda cid: channel)
        channel.guild = guild
        people = [member(11, channel), member(22, channel)]
        clock = [0.0]
        sampler = bridge.PresenceSampler(clock=lambda: clock[0])
        with patch.object(discord.VoiceChannel, "members", property(lambda ch: people)):
            self.assertEqual(sampler.sample(guild, (self.authority(),), now=200), ())
            sampler.voice_transition(SimpleNamespace(id=22, guild=guild),
                                     SimpleNamespace(channel=channel), SimpleNamespace(channel=None))
            clock[0] = 60.0
            segments = sampler.sample(guild, (self.authority(),), now=260)
            self.assertEqual([(m, s, e) for _a, m, s, e in segments], [(11, 200, 260)])
            clock[0] = 200.0  # 140 s gap: no credit
            self.assertEqual(sampler.sample(guild, (self.authority(),), now=400), ())
            clock[0] = 260.0
            changed = self.authority(revision=2)
            self.assertEqual(sampler.sample(guild, (changed,), now=460), ())

    def test_authority_parse_rejects_bad_identities(self):
        good = {"eventId": "raid", "startAt": 100, "endAt": 200, "channelId": "55",
                "eventRevision": 1, "revision": 1, "members": ["11"]}
        self.assertEqual(bridge.Authority.parse(good).channel_id, 55)
        for bad in ({**good, "channelId": "x"}, {**good, "endAt": 100}, {**good, "members": ["-1"]},
                    {**good, "eventId": "../x"}):
            with self.assertRaises(ValueError):
                bridge.Authority.parse(bad)

    def test_terminal_results(self):
        row = {"receiptId": "a" * 64, "giverId": "7"}
        base = {"receiptId": "a" * 64, "memberId": 7}
        self.assertEqual(bridge.terminal_result({**base, "awardedXp": 5, "reason": "awarded"}, row), "awarded")
        self.assertEqual(bridge.terminal_result({**base, "awardedXp": 0, "reason": "recorded"}, row), "recorded")
        self.assertIsNone(bridge.terminal_result({**base, "awardedXp": 0, "reason": "disabled"}, row))
        self.assertIsNone(bridge.terminal_result({**base, "memberId": 8, "awardedXp": 5, "reason": "awarded"}, row))


class WebGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_say_thanks_contracts_are_denied_on_the_web(self):
        from hosts.gamerhq.web_platform import GamerHQWebPlatformService, WebPlatformAuthorizationError
        service = GamerHQWebPlatformService.__new__(GamerHQWebPlatformService)
        service._require_guild = lambda guild_id, allowed: SimpleNamespace(id=guild_id)
        for skill, contract in (("event-manager", "event-manager.appreciation-accept.v1"),
                                ("event-manager", "event-manager.appreciation-presence.v1"),
                                ("progression", "progression.appreciation-award.v1"),
                                ("progression", "progression.appreciation-setup.v1"),
                                ("progression", "progression.catalog-setup.v1")):
            with self.assertRaises(WebPlatformAuthorizationError):
                await service.call_management(guild_id=1, skill_id=skill, contract_id=contract,
                                              payload={}, authorized_guild_ids=[1])


class FixedPlaceAndChatEntryTests(unittest.IsolatedAsyncioTestCase):
    """Owner 22.12.: Say Thanks in fixed meeting places (Chill Lounge) and the event chat."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.patches = [patch("database.db.DB_PATH", Path(self.directory.name) / "test.db"),
                        patch("config.GUILD_ID", GUILD)]
        for item in self.patches:
            item.start()
        db.init_db()
        self.sent = []
        self.lounge = self.channel(discord.VoiceChannel, 70)
        self.chat = self.channel(discord.TextChannel, 80)
        channels = {70: self.lounge, 80: self.chat}
        self.guild = SimpleNamespace(id=GUILD, me=SimpleNamespace(id=999), get_channel=channels.get)

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.directory.cleanup()

    def channel(self, kind, ident):
        sent = self.sent

        class Fake(kind):
            def permissions_for(self, _me):
                return SimpleNamespace(view_channel=True, send_messages=True)

            async def send(self, text, **_kwargs):
                sent.append((ident, text))
                return SimpleNamespace(id=1000 + len(sent))
        channel = Fake.__new__(Fake)
        channel.id = ident
        return channel

    def authority(self, **changes):
        values = dict(event_id="meet", start_at=START, end_at=START + 3600, channel_id=70, event_revision=1,
                      revision=1, members=frozenset({11}), fixed_place=True)
        values.update(changes)
        return bridge.Authority(**values)

    def test_fixed_places_lists_existing_voice_places_only(self):
        from services import event_voice_place
        event_voice_place.set_place(GUILD, "meet", 70)
        event_voice_place.set_place(GUILD, "gone", 71)
        event_voice_place.set_place(GUILD, "chat", 80)
        self.assertEqual(bridge.fixed_places(self.guild), {"meet": "70"})

    def test_authority_parse_and_payload_carry_fixed_place(self):
        raw = {"eventId": "meet", "startAt": START, "endAt": START + 60, "channelId": "70", "eventRevision": 1,
               "revision": 1, "members": ["11"], "fixedPlace": True}
        authority = bridge.Authority.parse(raw)
        self.assertTrue(authority.fixed_place)
        self.assertIs(authority.payload(11, START, START + 60, EPOCH)["fixedPlace"], True)
        plain = bridge.Authority.parse({k: v for k, v in raw.items() if k != "fixedPlace"})
        self.assertNotIn("fixedPlace", plain.payload(11, START, START + 60, EPOCH))

    def test_places_only_for_event_manager_0115(self):
        def bot(version):
            manifest = SimpleNamespace(version=version)
            registry = SimpleNamespace(get=lambda _s: SimpleNamespace(manifest=manifest))
            return SimpleNamespace(skill_runtime=SimpleNamespace(registry=registry))
        self.assertFalse(bridge.places_supported(bot("0.1.14")))
        self.assertTrue(bridge.places_supported(bot("0.1.15")))
        self.assertFalse(bridge.places_supported(SimpleNamespace()))

    async def test_entry_per_session_in_place_and_event_chat(self):
        with patch.object(bridge, "event_chat", lambda _g, _e: self.chat):
            self.assertTrue(await bridge.ensure_entry(None, self.guild, self.authority()))
            self.assertFalse(await bridge.ensure_entry(None, self.guild, self.authority()))
            self.assertEqual([c for c, _ in self.sent], [70, 80])
            for message_id in (1001, 1002):
                self.assertEqual(bridge.entry_event(GUILD, message_id), "meet")
            await bridge.ensure_entry(None, self.guild, self.authority(start_at=START + 604800))
        self.assertEqual([c for c, _ in self.sent], [70, 80, 70, 80])
        self.assertIn("event's voice channel", self.sent[1][1])

    async def test_event_chat_reads_current_managed_text_resource(self):
        import json
        with db.connect() as conn:
            columns = [row[1] for row in conn.execute("PRAGMA table_info(skill_managed_resources)")]
        values = {c: None for c in columns}
        values.update(guild_id=GUILD, skill_id="event-manager", kind="text", resource_key="event:meet",
                      state_json=json.dumps({"channelId": 80}))
        values = {k: (v if v is not None else 0) for k, v in values.items()}
        with db.connect() as conn:
            try:
                conn.execute(f"INSERT INTO skill_managed_resources({','.join(values)}) VALUES "
                             f"({','.join('?' * len(values))})", tuple(values.values()))
            except Exception as exc:  # pragma: no cover - schema has stricter columns
                self.skipTest(f"schema: {exc}")
        self.assertIs(bridge.event_chat(self.guild, "meet"), self.chat)
        self.assertIsNone(bridge.event_chat(self.guild, "other"))
