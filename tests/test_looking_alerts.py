"""Phone messages about searches: who gets one, the limits, and when phones are forgotten."""
import asyncio
import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import discord
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

import config
from database import db
from services import looking_alerts as alerts, member_erasure
from test_skill_managed_resources import fixture as resources  # noqa: F401

GAME = {"id": 5, "name": "Minecraft", "role_id": 900}
ME, OTHER = 282135683383033866, 1537590280457289790


KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ACCOUNT = {"project_id": "fixture", "client_email": "bot@fixture.invalid", "private_key": KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()}
GONE = (404, {"error": {"status": "NOT_FOUND", "details": [{"errorCode": "UNREGISTERED"}]}})


def phone(name):
    return f"fixture:{name}"


@pytest.fixture
def world(resources):  # noqa: F811
    for memory in (alerts._rounds, alerts._received, alerts._signed_in):
        memory.clear()
    people = {}
    guild = SimpleNamespace(id=1, get_member=people.get, unavailable=False)

    def member(ident, *phones, language="en", roles=(900,)):
        people[ident] = SimpleNamespace(id=ident, guild=guild, roles=[SimpleNamespace(id=role) for role in roles])
        for name in phones:
            alerts.register(people[ident], phone(name), True, language)
        return people[ident]
    clock = SimpleNamespace(now=1_800_000_000)
    with patch.object(alerts.time, "time", lambda: clock.now), \
            patch.object(config, "FCM_SERVICE_ACCOUNT", base64.b64encode(json.dumps(ACCOUNT).encode()).decode()):
        yield SimpleNamespace(guild=guild, people=people, member=member, clock=clock, post=None)


def start(world, member, *, game=GAME, hours=2, answers=None):
    """Messages that went to Google for this search."""
    async def google(_session, url, **options):
        if url == alerts.SIGN_IN:
            return 200, {"access_token": "access", "expires_in": 3600}
        return (answers or {}).get(options["json"]["message"]["token"], (200, {"name": "sent"}))
    world.post = AsyncMock(side_effect=google)

    async def run():
        alerts.started(member, game, world.clock.now + hours * 3600, "7001")
        await asyncio.gather(*alerts._tasks)
    with patch.object(alerts, "_request", world.post):
        asyncio.run(run())
    return [call.kwargs["json"]["message"] for call in world.post.await_args_list if "json" in call.kwargs]


def test_everyone_else_with_the_game_gets_one_message_per_phone(world):
    me = world.member(1, "mine")
    world.member(2, "a", "b", language="de")
    world.member(3, "c", roles=(901,))
    world.member(4)
    sent = start(world, me)
    assert [message["token"] for message in sent] == [phone("a"), phone("b")]
    assert sent[0] == {"token": phone("a"), "android": {"priority": "HIGH", "ttl": "7200s"}, "data": {
        "channelId": "player-searches", "title": "Jemand sucht Mitspieler: Minecraft",
        "message": "Tippe hier, um zu sehen, wer es ist.", "body": '{"type": "player-search", "card": "7001"}'}}
    call = world.post.await_args
    assert call.args[1] == "https://fcm.googleapis.com/v1/projects/fixture/messages:send"
    assert call.kwargs["headers"] == {"Authorization": "Bearer access"}


def test_the_sign_in_is_signed_and_kept_for_an_hour(world):
    me = world.member(1)
    world.member(2, "a")

    def signed_in():
        return [call.kwargs["data"] for call in world.post.await_args_list if call.args[1] == alerts.SIGN_IN]
    start(world, me)
    head, claims, signature = signed_in()[0]["assertion"].split(".")

    def decode(part):
        return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
    KEY.public_key().verify(decode(signature), f"{head}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
    assert json.loads(decode(claims)) == {"iss": ACCOUNT["client_email"], "scope": alerts.SCOPE, "aud": alerts.SIGN_IN,
                                          "iat": world.clock.now, "exp": world.clock.now + 3600}
    world.clock.now += 1800
    assert len(start(world, world.member(3))) == 1 and not signed_in()
    world.clock.now += 1800
    assert len(start(world, world.member(4), answers={phone("a"): (401, {})})) == 1 and len(signed_in()) == 1
    assert not alerts._signed_in and "2" in alerts._load(1)


@pytest.mark.parametrize("value", ["", "no base64!", base64.b64encode(b'{"project_id": "x"}').decode(), base64.b64encode(b"[]").decode()])
def test_nothing_happens_without_a_usable_key(world, value, caplog):
    me = world.member(1)
    world.member(2, "a")
    with patch.object(config, "FCM_SERVICE_ACCOUNT", value):
        assert not alerts.available()
        assert start(world, me) == []
        world.post.assert_not_awaited()
    assert not value or value not in caplog.text
    assert len(start(world, me)) == 1  # the round was not used up


def test_limits_per_search_and_per_receiver(world):
    me, second = world.member(1), world.member(5)
    world.member(2, "a")
    assert len(start(world, me)) == 1
    world.clock.now += 1800
    assert start(world, me) == []  # one round per member and game in 4 hours
    assert len(start(world, second)) == 1
    world.clock.now += 1799
    assert start(world, world.member(6)) == []  # half an hour per receiver
    for ident in (7, 8, 9):
        world.clock.now += 1800
        assert len(start(world, world.member(ident))) == 1
    world.clock.now += 1800
    assert start(world, world.member(10)) == []  # five a day
    world.clock.now += 86400
    assert len(start(world, me)) == 1


def test_a_phone_belongs_to_the_last_sender_and_can_be_turned_off(world):
    first, second = world.member(1, "a"), world.member(2, "a")
    assert list(alerts._load(1)) == ["2"]
    alerts.register(first, phone("a"), False, "en")
    assert alerts._load(1) == {}
    for number in range(12):
        world.clock.now += 1
        alerts.register(second, phone(f"n{number}"), True, "xx")
    owned = alerts._load(1)["2"]
    assert len(owned) == alerts.PHONES and phone("n0") not in owned
    assert {entry["language"] for entry in owned.values()} == {"en"}


def test_only_phones_google_no_longer_knows_are_deleted(world):
    me = world.member(1)
    world.member(2, "a", "b", "c", "d")
    start(world, me, answers={phone("a"): GONE, phone("b"): None, phone("c"): (404, {"error": {"status": "NOT_FOUND"}})})
    assert list(alerts._load(1)["2"]) == [phone("b"), phone("c"), phone("d")]


def test_phones_end_after_60_days_departure_or_deletion(world):
    world.member(ME, "a")
    world.member(OTHER, "b")
    raw = member_erasure.Person(ME).scrub_text(db.get_setting(alerts._key(1)))
    assert list(json.loads(raw)) == [str(OTHER)]
    world.guild.fetch_member = AsyncMock(side_effect=discord.NotFound(MagicMock(status=404), {"code": 10007, "message": ""}))
    del world.people[ME]
    asyncio.run(alerts.forget_departed(world.guild))
    assert list(alerts._load(1)) == [str(OTHER)]
    world.clock.now += alerts.KEEP
    assert start(world, world.member(3)) == []
    asyncio.run(alerts.sync(world.guild))
    assert alerts._load(1) == {}


@pytest.mark.parametrize("outcome, calls", [
    ((200, {}), 1), ((404, {}), 1), ((503, {}), 3), ((429, {}), 3), (aiohttp.ServerDisconnectedError(), 1), (TimeoutError(), 1)])
def test_only_certainly_refused_requests_are_repeated(outcome, calls):
    class Answer:
        async def __aenter__(self):
            if isinstance(outcome, Exception):
                raise outcome
            return SimpleNamespace(status=outcome[0], json=AsyncMock(return_value=outcome[1]))

        async def __aexit__(self, *_):
            return False
    session = MagicMock()
    session.post = MagicMock(side_effect=lambda *_, **__: Answer())
    with patch.object(alerts.asyncio, "sleep", AsyncMock()):
        assert asyncio.run(alerts._request(session, alerts.SIGN_IN)) == (
            outcome if isinstance(outcome, tuple) and calls == 1 else None)
    assert session.post.call_count == calls
