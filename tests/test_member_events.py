"""Members join, leave and answer events from the website through the Event Manager."""
import asyncio
import importlib.util
import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs import event_manager
from database import db
from database import member_profiles as store
from hosts.gamerhq import member_events
from hosts.gamerhq.public_api import Refused
from hosts.gamerhq.skill_packages import load_external_skill_packages
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from services import event_cohosts, event_languages, event_reminders, public_event_cards, website_consent
from services import profile_directory_service as directory
from test_skill_managed_resources import fixture as resources  # noqa: F401

HOUR = 3600
SOON = int(time.time()) // HOUR * HOUR + 24 * HOUR


def event(ident, *, visibility="public", owner="7", members=(), status="active", **config):
    return {"id": ident, "status": status, "ownerId": owner, "members": list(members), "revision": 3,
            "config": {"name": ident, "game": "Arena", "description": "Bring friends", "visibility": visibility,
                       "maxPlayers": 3, "durationMinutes": 60, "kind": "once", **config}}


def session(ident, participants=(), start=SOON, status="scheduled"):
    return {"eventId": ident, "startAt": start, "status": status, "participants": list(participants)}


@pytest.fixture
def world(resources):  # noqa: F811
    """The website actions with a stand-in for the Event Manager."""
    guild, member = resources.guild, resources.member
    member.display_name = "Me"
    snapshot = {"events": [event("open")], "occurrences": [session("open", ("7",))]}
    invitations = []
    cog = SimpleNamespace(member_action=AsyncMock(return_value="You joined the next session."), finish=AsyncMock())

    async def finish(caller, event_id, message, *, after_member_change):
        assert after_member_change is True
        assert not public_event_cards.guild_lock(guild.id).locked()  # finish takes it again
        await caller.followup.send(message, ephemeral=True)
    cog.finish.side_effect = finish
    bot = SimpleNamespace(skill_runtime=MagicMock(), get_cog=lambda name: {"EventManager": cog}[name])

    async def answer(caller, operation, payload):
        assert (caller.user, caller.guild, caller.client) == (member, guild, bot)
        return {"invitations": {"invitations": invitations}, "leave-membership": {"message": "You left the event."},
                "invite-response": {"state": "accepted" if payload.get("accept") else "declined",
                                    "synchronizationPending": True}}[operation]
    call, ready = AsyncMock(side_effect=answer), AsyncMock()
    read, writes = member_events.actions(bot)
    with patch.object(event_manager, "call", call), patch.object(event_manager, "require_event_ready", ready), \
            patch.object(event_manager, "supports_attendance", return_value=True), \
            patch.object(member_events.event_calendar, "read_snapshot", AsyncMock(side_effect=lambda *_: snapshot)):
        yield SimpleNamespace(
            guild=guild, member=member, snapshot=snapshot, invitations=invitations, cog=cog, call=call, ready=ready,
            read=lambda: asyncio.run(read(guild, member, None)),
            bot=bot, writes=writes, write=lambda name, body: asyncio.run(answered(writes[name](guild, member, body))))


async def answered(change):
    """The answer of a change, once its follow-up in Discord is through too."""
    answer = await change
    await asyncio.gather(*member_events._running)
    return answer


def refused(world, name, body):
    with pytest.raises(Refused) as caught:
        world.write(name, body)
    return caught.value.code


def attend(action, ident="open", start=SOON):
    return {"event": ident, "start": start, "action": action}


def test_members_see_public_sessions_and_only_their_own_private_ones(world):
    world.snapshot.update(
        events=[event("open"), event("secret", visibility="private"), event("mine", visibility="private", members=("50",)),
                event("guest", visibility="private"), event("removed", visibility="private"),
                event("paused", status="paused"), event("hosted", owner="50", status="paused"), event("gone", status="deleted")],
        occurrences=[session("open", ("7", "8")), session("secret", ("7",)), session("mine", start=SOON + 1),
                     session("guest", ("50",), start=SOON + 2), session("removed", ("50",)), session("paused"),
                     session("hosted", start=SOON + 3), session("gone"), session("open", status="cancelled", start=SOON + 4),
                     session("open", start=SOON - 48 * HOUR), session("open", start=SOON + 40 * 24 * HOUR)])
    world.snapshot["events"][4]["revokedAccess"] = ["50"]
    body = world.read()
    assert [item["event"] for item in body["sessions"]] == ["open", "mine", "guest", "hosted"]
    first, mine, guest, hosted = body["sessions"]
    assert (first["players"], first["capacity"], first["joined"], first["member"], first["public"]) == (2, 3, False, False, True)
    assert (mine["member"], mine["joined"], guest["member"], guest["joined"]) == (True, False, False, True)
    assert (hosted["host"], hosted["paused"]) == (True, True)
    assert '"7"' not in json.dumps(body)  # nobody else's identity


def test_sessions_link_their_card_in_discord(world):
    assert world.read()["sessions"][0]["url"] is None
    card = {"eventId": "open", "channelId": 20, "messageId": 30}
    public_event_cards.save(1, "open", {**card, "pending": True})
    assert world.read()["sessions"][0]["url"] is None
    public_event_cards.save(1, "open", card)
    assert world.read()["sessions"][0]["url"] == "https://discord.com/channels/1/20/30"


def test_sessions_show_the_languages_of_their_event(world):
    assert world.read()["sessions"][0]["languages"] == []
    event_languages.set_languages(world.guild.id, "open", ["de", "en"])
    assert world.read()["sessions"][0]["languages"] == ["de", "en"]


def people(world, **names):
    """Members by name, each with a posted member card."""
    found = {}
    for number, (key, name) in enumerate(names.items()):
        person = MagicMock(spec=discord.Member)
        person.id, person.guild, person.bot, person.display_name = 60 + number, world.guild, False, name
        person.joined_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
        record = store.ensure(world.guild.id, person.id, directory.membership_epoch(person))
        store.finish_publish(store.start_publish(record, 500, "digest"), 7000 + number)
        found[key] = person
    by_id = {person.id: person for person in found.values()}
    world.guild.get_member.side_effect = by_id.get
    return SimpleNamespace(by_id=by_id, **found)


def test_sessions_name_the_organizer_before_the_co_hosts(world):
    who = people(world, nova="Nova", ada="Ada", zoe="Zoe")
    world.snapshot["events"] = [event("open", owner=str(who.zoe.id))]
    event_cohosts.set_hosts(world.guild.id, "open", [who.nova.id, 99, who.ada.id])  # 99 left the server
    website_consent.set_consent(website_consent.CARD_HIDDEN, who.zoe, True)  # hosts stay named, as in Discord
    assert world.read()["sessions"][0]["hosts"] == ["Zoe", "Nova", "Ada"]


def test_players_are_named_only_with_a_visible_member_card(world):
    who = people(world, nova="nova", ada="Ada", zoe="Zoe", left="Left", kicked="Kicked", away="Away")
    no_card = MagicMock(spec=discord.Member, id=80, bot=False, display_name="No card")
    who.by_id[80] = no_card
    del who.by_id[who.left.id]
    world.snapshot["events"][0]["revokedAccess"] = [str(who.kicked.id)]
    world.snapshot["occurrences"] = [session("open", [
        str(ident) for ident in (who.zoe.id, who.nova.id, who.ada.id, who.left.id, who.kicked.id, 80)])]

    def shown():
        item, = world.read()["sessions"]
        assert item["players"] == 6  # always everyone
        return item["playerNames"]
    assert shown() == ["Ada", "nova", "Zoe"]
    website_consent.set_consent(website_consent.CARD_HIDDEN, who.nova, True)
    assert shown() == ["Ada", "Zoe"]
    website_consent.set_consent(website_consent.CARD_HIDDEN, who.nova, False)
    assert shown() == ["Ada", "nova", "Zoe"]


def test_names_can_be_missing_and_never_carry_ids(world):
    item, = world.read()["sessions"]
    assert (item["hosts"], item["playerNames"], item["players"]) == ([], [], 1)


def test_join_uses_the_same_steps_as_the_card(world):
    assert world.write("events", attend("join")) == {"saved": True, "pending": True}
    world.ready.assert_awaited_once()
    assert world.ready.await_args.kwargs == {"public": True}
    call = world.cog.member_action.await_args
    assert call.args[1:] == ("open", "join") and call.kwargs == {"start_at": SOON, "defer_finish": True}


def test_the_member_does_not_wait_for_discord(world):
    async def scenario():
        release = asyncio.Event()

        async def slow(*_, **__):
            await release.wait()
        world.cog.finish.side_effect = slow
        change = world.writes["events"](world.guild, world.member, attend("join"))
        assert await asyncio.wait_for(change, 5) == {"saved": True, "pending": True}
        release.set()
        await asyncio.gather(*member_events._running)
        world.cog.finish.assert_awaited_once()
    asyncio.run(scenario())


def test_a_failed_follow_up_keeps_the_saved_choice(world):
    world.cog.finish.side_effect = RuntimeError("Discord is down")
    assert world.write("events", attend("join"))["saved"] is True


def test_the_follow_up_runs_in_its_own_guild_operation(world):
    """The request's guild operation ends with the answer; the follow-up needs a fresh one."""
    started = []

    def create_retry(guild_id, callback):
        started.append(guild_id)
        return asyncio.create_task(callback())
    world.bot.guild_routes = SimpleNamespace(create_retry=create_retry)
    world.write("events", attend("join"))
    assert started == [world.guild.id]
    world.cog.finish.assert_awaited_once()


@pytest.mark.parametrize("change,code", [
    ({"events": [event("open", status="paused", members=("50",))]}, "paused"),
    ({"events": [event("open", participationMode="application_required")]}, "application"),
    ({"occurrences": [session("open", ("7", "8", "9"))]}, "full"),
    ({"events": [event("open", visibility="private")]}, "changed"),
    ({"occurrences": []}, "changed"),
])
def test_join_refusals(world, change, code):
    world.snapshot.update(change)
    assert refused(world, "events", attend("join")) == code
    world.cog.member_action.assert_not_awaited()


def test_hosts_cannot_give_up_an_event_by_accident(world):
    world.snapshot["events"] = [event("open", owner="50")]
    assert refused(world, "events", attend("leave")) == "host"
    world.snapshot["events"] = [event("open", owner="50", kind="recurring")]
    assert refused(world, "events", attend("leave-event")) == "host"
    world.write("events", attend("leave"))  # skipping one weekly session changes nothing for others
    world.cog.member_action.assert_awaited_once()


def test_leaving_a_weekly_event_for_good_uses_the_current_revision(world):
    world.snapshot["events"] = [event("open", members=("50",), kind="recurring")]
    world.write("events", attend("leave-event"))
    assert world.call.await_args.args[1:] == ("leave-membership", {"eventId": "open", "revision": 3})


def test_event_manager_refusals_stay_short(world):
    world.cog.member_action.side_effect = ValueError("An upcoming session is full. Try again later.")
    assert refused(world, "events", attend("join")) == "full"
    world.cog.member_action.side_effect = PermissionError("internal detail")
    assert refused(world, "events", attend("join")) == "changed"
    world.cog.finish.assert_not_awaited()


def test_changes_during_a_discord_update_are_saved_after_it(world):
    busy = event_manager.SkillManagementConflictError("busy")
    world.cog.member_action.side_effect = [busy, "You joined the next session."]
    with patch.object(event_manager.asyncio, "sleep", AsyncMock()):
        assert world.write("events", attend("join"))["saved"] is True
        world.cog.member_action.side_effect = busy
        assert refused(world, "events", attend("join")) == "changed"


def test_invitations(world):
    assert refused(world, "invitations", {"event": "x", "revision": 1, "accept": True}) == "changed"
    world.invitations.append({"eventId": "x", "name": "Raid", "revision": 1})
    assert world.read()["invitations"] == [{"event": "x", "revision": 1, "title": "Raid", "needsApplication": False}]
    assert world.write("invitations", {"event": "x", "revision": 1, "accept": True})["saved"] is True
    assert world.call.await_args.args[1:] == ("invite-response", {"eventId": "x", "revision": 1, "accept": True})
    world.invitations[0]["participationMode"] = "application_required"
    assert refused(world, "invitations", {"event": "x", "revision": 1, "accept": True}) == "application"
    world.write("invitations", {"event": "x", "revision": 1, "accept": False})


def test_reminder_messages_can_be_switched_off(world):
    assert world.read()["reminders"] is True
    world.write("reminders", {"on": False})
    assert world.read()["reminders"] is False
    assert event_reminders.dm_enabled(1, "51") is True


def test_events_can_be_off(world):
    world.snapshot = None
    with patch.object(member_events.event_calendar, "read_snapshot", AsyncMock(return_value=None)):
        assert world.read()["available"] is False
        assert refused(world, "events", attend("join")) == "events_off"
        assert refused(world, "invitations", {"event": "x", "revision": 1, "accept": True}) == "events_off"


@pytest.mark.parametrize("name,body", [
    ("events", None), ("events", {"event": "open", "start": SOON, "action": "delete"}),
    ("events", {"event": "open", "start": True, "action": "join"}), ("events", {**attend("join"), "member": "7"}),
    ("invitations", {"event": "x", "revision": 1, "accept": 1}), ("reminders", {"on": "no"}),
])
def test_only_known_changes(world, name, body):
    assert refused(world, name, body) == "invalid"


@pytest.mark.skipif(importlib.util.find_spec("gamerhq_skill_event_manager") is None,
                    reason="Install the approved private Skill artifact for combined acceptance.")
def test_with_the_real_event_manager(resources):  # noqa: F811
    async def scenario():
        guild, member = resources.guild, resources.member
        host_member = MagicMock(spec=discord.Member)
        host_member.id, host_member.guild, host_member.bot, member.bot = 7, guild, False, False
        guild.get_member.side_effect = {7: host_member, 50: member}.get
        cog = event_manager.EventManager.__new__(event_manager.EventManager)
        bot = SimpleNamespace(guilds=[guild], get_guild=lambda ident: guild if ident == 1 else None, get_cog=lambda name: cog)
        db.set_setting("skill_resources:1:event-manager", json.dumps({"categoryId": 10, "allowPublic": True}))
        runtime = bot.skill_runtime = GamerHQSkillRuntime(bot)
        load_external_skill_packages(runtime, ("event-manager",))
        await runtime.register_all()
        await runtime.install_skill(guild_id=1, skill_id="event-manager")
        await runtime.enable_skill(guild_id=1, skill_id="event-manager")

        async def host(operation, payload):
            return await runtime.call_management(guild_id=1, skill_id="event-manager",
                                                 contract_id=f"event-manager.{operation}.v1", payload=payload, actor_id=7)

        async def create(name, **values):
            draft = (await host("describe", {}))["defaultDraft"]
            draft.update(name=name, voiceEnabled=False, requestId=name, **values)
            return (await host("create", draft))["event"]["id"]
        read, writes = member_events.actions(bot)
        try:
            once = await create("once", visibility="public")
            weekly = await create("weekly", visibility="public", kind="recurring", weekdays=list(range(7)))
            await create("hidden", visibility="private")
            invited = await create("invited", visibility="private", invited="50")
            for ident in (once, weekly, invited):
                await host("attendance-plan", {"eventId": ident})

            async def mine():
                body = await read(guild, member, None)
                return body, {(item["title"], item["start"]): item for item in body["sessions"]}
            body, found = await mine()
            assert {title for title, _ in found} == {"once", "weekly"}
            start = {title: min(at for name, at in found if name == title) for title in ("once", "weekly")}

            async def attendance(*args):
                return await answered(writes["events"](*args))
            with patch.object(cog, "finish", AsyncMock()):
                await attendance(guild, member, {"event": once, "start": start["once"], "action": "join"})
                await attendance(guild, member, {"event": weekly, "start": start["weekly"], "action": "join"})
                _, found = await mine()
                assert found["once", start["once"]]["joined"]
                assert all(item["joined"] for (title, _), item in found.items() if title == "weekly")
                await attendance(guild, member, {"event": weekly, "start": start["weekly"], "action": "leave"})
                _, found = await mine()
                assert [at for (title, at), item in found.items() if title == "weekly" and not item["joined"]] == [start["weekly"]]
                await attendance(guild, member, {"event": weekly, "start": start["weekly"], "action": "leave-event"})
                await attendance(guild, member, {"event": once, "start": start["once"], "action": "leave"})
                _, found = await mine()
                assert not any(item["joined"] or item["member"] for item in found.values())
            invitation, = body["invitations"]
            with patch.object(cog, "finish", AsyncMock(wraps=cog.finish)) as finish:
                answer = await answered(writes["invitations"](guild, member, {
                    "event": invited, "revision": invitation["revision"], "accept": True}))
            assert answer == {"saved": True, "pending": True}
            caller, _, message = finish.await_args.args
            assert caller.message == message  # the event chat was opened for the member
            body, found = await mine()
            assert body["invitations"] == [] and "invited" in {title for title, _ in found}
        finally:
            await runtime.close()
    asyncio.run(scenario())
