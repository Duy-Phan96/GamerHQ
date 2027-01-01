"""Delete Member Data: everything about one ID goes, everybody else keeps theirs."""
import asyncio
import importlib.util
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
import pytest

from cogs import member_erasure as ui
from database import dailies, db
from hosts.gamerhq.skill_packages import load_external_skill_packages
from hosts.gamerhq.skill_runtime import GamerHQSkillRuntime
from services import (counting, event_cohosts, game_vote, looking_now, member_erasure as erasure, member_follows,
                      member_messages, monster_hunt, profile_thanks, say_hi, selftest_journeys as journeys, website_consent)
from services.member_erasure import ErasureError
from test_skill_managed_resources import fixture as resources  # noqa: F401

ME, OTHER, STAFF = 282135683383033866, 1537590280457289790, 1537590280457289791
GUILD = 1


@pytest.fixture
def store(resources):  # noqa: F811
    dailies.add_progress(GUILD, OTHER, "2026-12-29", "chat", 1, 5, 1)  # creates its table on first use
    return resources


def sql(statement, *values):
    with db.connect() as conn:
        return [tuple(row) for row in conn.execute(statement, values).fetchall()]


def put(key, value, skill="event-manager"):
    sql("INSERT INTO skill_storage VALUES(1,?,?,?,1)", skill, key, json.dumps(value))


def stored(key):
    rows = sql("SELECT value_json FROM skill_storage WHERE storage_key=?", key)
    return json.loads(rows[0][0]) if rows else None


def ticket(member, status="CLOSED", channel=None):
    sql("INSERT INTO support_tickets(guild_id,creator_discord_id,channel_id,subject,description,status,created_at,"
        "updated_at,assigned_staff_id) VALUES(1,?,?,'s','private words',?,1,1,?)", member, channel, status, STAFF)
    return sql("SELECT max(id) FROM support_tickets")[0][0]


def test_every_table_is_covered(store):
    """A new table has to say here whether it names members."""
    listed = {*erasure.ROWS, *erasure.KEYED, *erasure.NO_MEMBER_DATA,
              *(table for table, *_ in erasure.COLUMNS), *(table for table, _ in erasure.JSON_COLUMNS)}
    with db.connect() as conn:
        assert set(erasure._tables(conn)) - listed == set()
        for table, column in [*erasure.ROWS.items(), *(entry[:2] for entry in erasure.COLUMNS), *erasure.JSON_COLUMNS]:
            assert column in erasure._columns(conn, table)


def test_rows_go_and_shared_records_lose_only_the_person(store):
    mine, theirs = ticket(ME), ticket(OTHER)
    for number in (mine, theirs):
        sql("INSERT INTO ticket_audit(ticket_id,actor_id,action,created_at) VALUES(?,?,'closed',1)", number, ME)
        db.set_setting(f"ticket_opening:1:{number}", "77")
    db.set_setting(f"team_decline:1:{mine}", '{"note": "Sorry"}')
    for author in (ME, OTHER):
        sql("INSERT INTO suggestions(guild_id,author_discord_id,title,content,created_at,updated_at,staff_channel_id) "
            "VALUES(1,?,'t','c',1,1,5)", author)
        sql("INSERT INTO lfg_event_members VALUES(9,?,'joined')", author)
        dailies.add_progress(GUILD, author, "2026-12-29", "voice", 1, 5, 1)
    sql("INSERT INTO lfg_events(guild_id,game_id,host_id,title,start_at,max_players,status) "
        "VALUES(1,0,?,'My private party',1,5,'ended')", ME)
    sql("INSERT INTO structure_change_log(guild_id,resource_type,logical_key,actor_id,action,before_json,created_at) "
        "VALUES(1,'channel','x',?,'edit',?,1)", ME, json.dumps({"overwrites": {str(ME): 1, str(OTHER): 2}}))

    count = erasure.erase_stored(GUILD, ME)

    assert erasure.remaining(GUILD, ME) == [] and count["Tickets and applications"] == 2
    assert sql("SELECT id, assigned_staff_id FROM support_tickets") == [(theirs, STAFF)]
    assert sql("SELECT ticket_id, actor_id FROM ticket_audit") == [(theirs, None)]
    assert db.get_setting(f"team_decline:1:{mine}") is None and db.get_setting(f"ticket_opening:1:{mine}") is None
    assert db.get_setting(f"ticket_opening:1:{theirs}") == "77"
    assert sql("SELECT author_discord_id FROM suggestions") == [(OTHER,)]
    assert sql("SELECT user_id FROM lfg_event_members") == [(OTHER,)]
    assert sql("SELECT DISTINCT member_id FROM member_daily_tasks") == [(OTHER,)]
    assert sql("SELECT host_id, title FROM lfg_events") == [(0, "Deleted event")]
    actor, before = sql("SELECT actor_id, before_json FROM structure_change_log")[0]
    assert actor is None and json.loads(before) == {"overwrites": {str(OTHER): 2}}


def test_settings_of_other_members_still_work(store):
    guild = store.guild
    member_follows._save(GUILD, {"followers": {str(ME): [str(OTHER)], str(OTHER): [str(ME), str(STAFF)]},
                                 "events": {str(ME): {"a": [str(OTHER)]}, str(OTHER): {"a": [str(ME)]}}})
    say_hi.set_enabled(GUILD, ME, False)
    db.set_setting("say_hi:1", json.dumps({"day": "d", "pairs": [f"{ME}:{OTHER}", f"{OTHER}:{STAFF}"]}))
    db.set_setting("profile_thanks:1", json.dumps({"day": "d", "pairs": {f"{ME}:{OTHER}": {}, f"{OTHER}:{STAFF}": {}}}))
    db.set_setting("looking_now:1", json.dumps({str(ME): {"game": 1}, str(OTHER): {"game": 2}}))
    db.set_setting("game_vote:1", json.dumps({"week": "w", "votes": {str(ME): {"game": 1}, str(OTHER): {"game": 2}}}))
    website_consent._save(website_consent.LEADERBOARD, GUILD, {str(ME): 1, str(OTHER): 2})
    event_cohosts.set_hosts(GUILD, "ev", [ME, OTHER])
    db.set_setting("selftest_members:1", f"{ME},{OTHER}")
    db.set_setting("streamer_collab_post:1:5", str(ME))
    db.set_setting("streamer_invites:1", json.dumps({
        "mine": {"streamer": ME, "counted": 1, "waiting": {str(OTHER): 1}, "weeks": {}},
        "friends": {"streamer": ME, "kind": "friend", "counted": 0, "waiting": {}, "weeks": {}},
        "other": {"streamer": OTHER, "counted": 1, "waiting": {str(ME): 1}, "weeks": {}}}))
    hunt = monster_hunt.load(guild)
    monster = {"key": "lag-snail", "hp": 3, "hunters": {str(ME): 4, str(OTHER): 5}, "last": [[str(ME), 4, False], [str(OTHER), 5, True]]}
    hunt.update(monster=monster, bag={str(ME): {"net": 1}},
                log={str(ME): [[1, "net", "lag-snail"]], str(OTHER): [[1, "net", "lag-snail"]]},
                past=[{"key": "lag-snail", "at": 1, "beaten": True, "hunters": [str(ME), str(OTHER)]}],
                rewards=[{"key": "k", "xp": 1, "at": 1, "members": [str(ME), str(OTHER)], "last": str(ME)}])
    monster_hunt.save(guild, hunt)
    count = counting.load(guild)
    count.update(count=4, member=ME, mistakes={str(ME): 2})
    counting.save(guild, count)

    erasure.erase_stored(GUILD, ME)

    assert erasure.remaining(GUILD, ME) == []
    follows = member_follows._load(GUILD)
    assert set(follows.pop("since")) == {str(OTHER), str(STAFF)}
    assert follows == {"followers": {str(OTHER): [str(STAFF)]}, "events": {str(OTHER): {"a": []}}}
    assert say_hi.enabled(GUILD, ME) and say_hi._load(GUILD, "d") == [f"{OTHER}:{STAFF}"]
    assert list(profile_thanks._load(GUILD, "d")) == [f"{OTHER}:{STAFF}"]
    assert json.loads(db.get_setting("looking_now:1")) == {str(OTHER): {"game": 2}}
    assert json.loads(db.get_setting("game_vote:1"))["votes"] == {str(OTHER): {"game": 2}}
    assert website_consent._load(website_consent.LEADERBOARD, GUILD) == {str(OTHER): 2}
    assert event_cohosts.get(GUILD, "ev") == [OTHER]
    assert db.get_setting("selftest_members:1") == str(OTHER) and db.get_setting("streamer_collab_post:1:5") is None
    assert list(json.loads(db.get_setting("streamer_invites:1"))) == ["other"]
    hunt = monster_hunt.load(guild)
    assert hunt["monster"]["hunters"] == {str(OTHER): 5} and hunt["monster"]["last"] == [[str(OTHER), 5, True]]
    assert hunt["rewards"][0]["members"] == [str(OTHER)] and hunt["bag"] == {}
    assert list(hunt["log"]) == [str(OTHER)] and hunt["past"][0]["hunters"] == [str(OTHER)]
    count = counting.load(guild)
    assert count["count"] == 4 and count["mistakes"] == {}
    assert counting.play(count, OTHER, 5, 1) == counting.COUNTED


def test_private_message_topics_lose_only_the_person(store):
    topics = {topic: {str(ME): 5, str(OTHER): 6} for topic in member_messages.TOPICS}
    items = [{"name": "Raid", "url": "https://discord.com/channels/1/2/3"}]
    db.set_setting("member_messages:1", json.dumps(topics))
    db.set_setting("member_messages_outbox:1", json.dumps([
        {"topic": "giveaways", "items": items, "to": [str(ME), str(OTHER)], "until": 99},
        {"topic": "giveaways", "items": items, "to": [str(ME)], "until": 99}]))
    erasure.erase_stored(GUILD, ME)
    assert erasure.remaining(GUILD, ME) == []
    assert all(ids == {str(OTHER): 6} for ids in member_messages._get("member_messages", 1, "{}").values())
    assert member_messages._take(1, 50) == ("giveaways", items, str(OTHER))
    assert member_messages._take(1, 50) is None


def test_thanks_receipts_pairs_and_finished_events(store):
    import hashlib
    def pair(a, b):
        return "thanks-pair.v1:" + hashlib.sha256(f"{a}:{b}".encode()).hexdigest()
    for ident, giver, recipient in (("x", OTHER, ME), ("y", OTHER, STAFF)):
        put("thanks.v1:" + ident, {"evidence": {"giverId": str(giver), "recipientId": str(recipient)}})
        put("thanks-pending.v1:" + ident, {"receiptId": ident})
        put(pair(giver, recipient), {"exists": True})
        put(f"receipt.v1:{OTHER}:appreciation:{ident}", {"evidence": {"recipientId": str(recipient)}}, "progression")
    put(f"thanks-stats.v1:{OTHER}", {"given": 2})
    config = {"name": "Secret plans", "description": "At my place", "game": "Halo"}
    put("event.v2:e", {"id": "e", "status": "deleted", "ownerId": str(ME), "createdBy": str(ME), "config": config,
                       "members": [str(ME), str(OTHER)]})
    put("occurrence.v2:e:5", {"id": "e:5", "participants": [str(ME), str(OTHER)], "configSnapshot": config})
    put("change.v2:e:1", {"revision": 1, "ownerId": str(ME), "config": config, "members": [str(ME)]})
    put("event.v2:e2", {"id": "e2", "status": "active", "ownerId": str(OTHER), "createdBy": str(ME), "config": config,
                        "members": [str(OTHER)]})

    erasure.erase_stored(GUILD, ME)

    assert erasure.remaining(GUILD, ME) == []
    assert stored("thanks.v1:x") is stored("thanks-pending.v1:x") is stored(pair(OTHER, ME)) is None
    assert stored(f"receipt.v1:{OTHER}:appreciation:x") is None
    assert stored("thanks.v1:y") and stored("thanks-pending.v1:y") and stored(pair(OTHER, STAFF))
    assert stored(f"receipt.v1:{OTHER}:appreciation:y") and stored(f"thanks-stats.v1:{OTHER}") == {"given": 2}
    empty = {"name": "Deleted event", "description": "", "game": "Halo"}
    assert stored("event.v2:e")["config"] == stored("occurrence.v2:e:5")["configSnapshot"] == empty
    assert stored("change.v2:e:1")["config"] == empty and stored("event.v2:e")["ownerId"] is None
    assert stored("occurrence.v2:e:5")["participants"] == [str(OTHER)]
    assert stored("event.v2:e2")["config"] == config  # somebody else runs it now


def test_a_longer_number_is_somebody_else(store):
    db.set_setting("looking_now:1", json.dumps({f"{ME}1": {"game": 1}}))
    assert erasure.preview(GUILD, ME) == ({}, []) and erasure.erase_stored(GUILD, ME) == {}
    assert json.loads(db.get_setting("looking_now:1")) == {f"{ME}1": {"game": 1}}


def test_preview_changes_nothing_and_counts_like_the_deletion(store):
    ticket(ME)
    say_hi.set_enabled(GUILD, ME, False)
    with db.connect() as conn:
        before = list(conn.iterdump())
    count, reasons = erasure.preview(GUILD, ME)
    with db.connect() as conn:
        assert list(conn.iterdump()) == before
    assert reasons == [] and erasure.erase_stored(GUILD, ME) == count


def test_unknown_place_undoes_everything(store):
    number = ticket(ME)
    sql("CREATE TABLE brand_new(member INTEGER)")
    sql("INSERT INTO brand_new VALUES(?)", ME)
    with pytest.raises(ErasureError, match="brand_new.member"):
        erasure.erase_stored(GUILD, ME)
    assert sql("SELECT id FROM support_tickets") == [(number,)]


@pytest.mark.parametrize("prepare, words", [
    (lambda: ticket(ME, "OPEN"), "is open"),
    (lambda: put("event.v2:e", {"status": "active", "ownerId": str(ME), "config": {"name": "Raid"}}), "Raid"),
    (lambda: db.set_setting("bot_member:1:music", ME), "bot"),
    (lambda: (put("completion.v1:e:1", {"participants": [str(ME)]}),
              put("completion-pending.v1:e:1", {"receiptId": "e:1"})), "still being booked"),
    (lambda: sql("INSERT INTO temp_voice_channels VALUES(5,?,0)", ME), "room"),
])
def test_unfinished_things_block(store, prepare, words):
    prepare()
    assert words in " ".join(erasure.preview(GUILD, ME)[1])
    with pytest.raises(ErasureError, match=words):
        erasure.erase_stored(GUILD, ME)
    assert erasure.remaining(GUILD, ME)


def not_found():
    return discord.NotFound(SimpleNamespace(status=404, reason="x"), {"code": 10003, "message": "x"})


def discord_side(store, topic="gamerhq:ticket:1:1"):
    guild, message = store.guild, MagicMock(delete=AsyncMock())
    message.author.id = guild.me.id
    chat = MagicMock(topic=topic, delete=AsyncMock(), fetch_message=AsyncMock(return_value=message))
    guild.get_channel_or_thread = lambda _ident: chat
    guild.fetch_channel = AsyncMock(return_value=chat)
    guild.get_member = lambda _ident: None
    return SimpleNamespace(guild=guild, chat=chat, message=message, bot=SimpleNamespace(
        skill_runtime=None, fetch_user=AsyncMock(return_value=SimpleNamespace(id=ME, name="me", bot=False))))


def run_erase(side):
    with patch("services.event_calendar.read_snapshot", AsyncMock(return_value=None)), \
            patch("services.server_log_service.emit", AsyncMock()) as emit:
        return asyncio.run(erasure.erase(side.bot, side.guild, ME)), emit


def test_departed_member_loses_card_suggestion_and_ticket_chat(store):
    side = discord_side(store)
    assert ticket(ME, channel=70) == 1
    sql("INSERT INTO suggestions(guild_id,author_discord_id,title,content,created_at,updated_at,staff_channel_id,"
        "staff_message_id) VALUES(1,?,'t','c',1,1,5,6)", ME)
    (count, notes), emit = run_erase(side)
    side.chat.delete.assert_awaited_once()
    side.message.delete.assert_awaited_once()
    assert notes == [] and erasure.remaining(GUILD, ME) == []
    assert str(ME) not in str(emit.await_args) and str(sum(count.values())) in str(emit.await_args)


def test_missing_discord_messages_are_fine_but_errors_keep_the_data(store):
    side = discord_side(store)
    ticket(ME, channel=70)
    side.guild.fetch_channel = AsyncMock(side_effect=RuntimeError("Discord is down"))
    with pytest.raises(ErasureError, match="untouched"):
        run_erase(side)
    assert erasure.remaining(GUILD, ME)
    side.guild.fetch_channel = AsyncMock(side_effect=not_found())
    run_erase(side)
    assert erasure.remaining(GUILD, ME) == []


def test_a_foreign_channel_is_never_deleted(store):
    side = discord_side(store, topic="general")
    ticket(ME, channel=70)
    with pytest.raises(ErasureError, match="could not be verified"):
        run_erase(side)
    side.chat.delete.assert_not_awaited()


def test_only_real_people_are_accepted(store):
    side = discord_side(store)
    assert asyncio.run(erasure.find_user(side.bot, side.guild, ME)).id == ME
    for answer, words in ((AsyncMock(side_effect=not_found()), "no user"), (AsyncMock(side_effect=OSError), "right now"),
                          (AsyncMock(return_value=SimpleNamespace(bot=True)), "a bot")):
        side.bot.fetch_user = answer
        with pytest.raises(ErasureError, match=words):
            asyncio.run(erasure.find_user(side.bot, side.guild, ME))
    with pytest.raises(ErasureError):
        erasure.preview(GUILD, 1234)


def interaction(user_id, bot=None):
    return SimpleNamespace(user=SimpleNamespace(id=user_id), client=bot, edit_original_response=AsyncMock(),
                           followup=SimpleNamespace(send=AsyncMock()),
                           response=SimpleNamespace(send_message=AsyncMock(), send_modal=AsyncMock(), defer=AsyncMock(),
                                                    edit_message=AsyncMock(), is_done=lambda: False))


def test_owner_sees_the_preview_first_and_nobody_else_gets_in(store):
    async def scenario():
        side = discord_side(store)
        side.guild.owner_id = STAFF
        ticket(ME)
        click = interaction(OTHER)
        await ui.open_erasure(click, side.guild, OTHER)
        click.response.send_modal.assert_not_awaited()
        modal = ui.ErasureModal(side.guild, STAFF)
        modal.member._value = str(ME)
        await modal.on_submit(interaction(OTHER, side.bot))
        click = interaction(STAFF, side.bot)
        await modal.on_submit(click)
        text, view = click.followup.send.await_args.args[0], click.followup.send.await_args.kwargs["view"]
        assert "Tickets and applications: **1**" in text and "cannot be undone" in text
        assert [button.label for button in view.children] == ["Delete Permanently", "Cancel"]
        assert erasure.remaining(GUILD, ME)
        with patch("services.event_calendar.read_snapshot", AsyncMock(return_value=None)), \
                patch("services.server_log_service.emit", AsyncMock()):
            await view.confirm(click)
        assert "✅ Member data deleted" in click.edit_original_response.await_args.kwargs["content"]
        assert erasure.remaining(GUILD, ME) == []
        ticket(ME, "OPEN")
        await modal.on_submit(click)
        assert click.followup.send.await_args.kwargs["view"] is discord.utils.MISSING
    asyncio.run(scenario())


@pytest.mark.skipif(importlib.util.find_spec("gamerhq_skill_event_manager") is None,
                    reason="Install the approved private Skill artifact for combined acceptance.")
def test_real_skills_forget_a_departed_member(store):
    """The same journey runs on Staging after every deploy."""
    async def scenario():
        guild, store.member.bot = store.guild, False
        bot = SimpleNamespace(guilds=[guild], get_guild=lambda ident: guild if ident == 1 else None)
        db.set_setting("skill_resources:1:event-manager", json.dumps({"categoryId": 10, "allowPublic": True}))
        bot.skill_runtime = runtime = GamerHQSkillRuntime(bot)
        load_external_skill_packages(runtime, ("event-manager", "progression"))
        await runtime.register_all()
        for skill in ("event-manager", "progression"):
            await runtime.install_skill(guild_id=1, skill_id=skill)
            await runtime.enable_skill(guild_id=1, skill_id=skill)
        sql("INSERT OR REPLACE INTO skill_domain_authority VALUES(1,'event-manager','event-manager','a','b',1)")
        try:
            assert "nothing left" in await journeys.erasure_journey(bot, guild, 50)
            assert "nothing left" in await journeys.erasure_journey(bot, guild, 50)
        finally:
            await runtime.close()
    asyncio.run(scenario())
