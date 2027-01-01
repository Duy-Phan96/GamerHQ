"""Buttons expire after 3 seconds, so no background work may hold the event loop (2027-01-01)."""
import asyncio
import sqlite3
import time
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from database import db
from hosts.gamerhq.skill_host import CapabilityPermissions, GamerHQSkillStorage
from services import loop_watch


@pytest.fixture
def database(tmp_path):
    with patch.object(db, "DB_PATH", tmp_path / "state.db"):
        db.init_db()
        yield tmp_path / "state.db"


def test_a_skill_reading_many_records_lets_buttons_through(database):
    storage = GamerHQSkillStorage(guild_id=1, skill_id="event-manager",
                                  permissions=CapabilityPermissions(("storage.skill", "storage.atomic")))

    async def scenario():
        await storage.set("event:one", {"a": 1})
        done, turns = False, 0

        async def skill():
            nonlocal done
            for _ in range(200):
                assert await storage.get("event:one") == {"a": 1}
            done = True

        task = asyncio.create_task(skill())
        while not done:
            await asyncio.sleep(0)
            turns += 1
        await task
        return turns

    with patch.object(loop_watch, "TURN_SECONDS", 0):
        assert asyncio.run(scenario()) >= 200


def test_connection_is_reused_but_never_shared(database):
    with db.connect() as first:
        with db.connect() as nested:
            assert nested is not first
    with db.connect() as again:
        assert again in (first, nested)


def test_failed_work_is_rolled_back_and_not_reused(database):
    with pytest.raises(RuntimeError):
        with db.connect() as broken:
            broken.execute("INSERT INTO settings(key, value) VALUES('half', '1')")
            raise RuntimeError
    with pytest.raises(sqlite3.ProgrammingError):
        broken.execute("SELECT 1")
    assert db.get_setting("half") is None


def test_replaced_database_file_is_opened_again(database, tmp_path):
    db.set_setting("source", "old")
    with patch.object(db, "DB_PATH", tmp_path / "restored.db"):
        db.init_db()
        db.set_setting("source", "restored")
    (tmp_path / "restored.db").replace(database)
    assert db.get_setting("source") == "restored"


def test_file_replaced_during_use_is_not_kept(database, tmp_path):
    with patch.object(db, "DB_PATH", tmp_path / "restored.db"):
        db.init_db()
        db.set_setting("source", "restored")
    with db.connect() as conn:
        conn.execute("SELECT 1").fetchone()
        (tmp_path / "restored.db").replace(database)
    assert db.get_setting("source") == "restored"


def test_reused_connection_leaves_no_lock(database):
    db.set_setting("one", "1")
    db.get_setting("one")
    other = sqlite3.connect(database, timeout=0)
    other.execute("BEGIN EXCLUSIVE")
    other.close()


def test_pause_is_named_with_its_code_position(caplog):
    async def scenario():
        task = asyncio.create_task(loop_watch.run())
        await asyncio.sleep(0.05)
        time.sleep(0.6)  # the blocking work
        await asyncio.sleep(0.05)
        task.cancel()

    with patch.multiple(loop_watch, _longest=[], _reported=0, REPORT_SECONDS=0.2, BUTTON_SECONDS=0.3,
                        BEAT_SECONDS=0.02):
        assert loop_watch.summary()[0] is False
        asyncio.run(scenario())
        slow, detail = loop_watch.summary()
    assert slow and "test_loop_responsiveness.py" in detail
    assert "CPU 0.0s" in detail  # asleep, so not the code's own work
    assert "Event loop stood still" in caplog.text


def test_answer_time_counts_from_the_click_and_keeps_the_address_secret(caplog):
    clicked = (int((time.time() - 2.5) * 1000) - 1420070400000) << 22

    async def request(path):
        context, params = SimpleNamespace(), SimpleNamespace(url=SimpleNamespace(path=path))
        await loop_watch.answer_started(None, context, params)
        await loop_watch.answer_finished(None, context, params)

    with patch.multiple(loop_watch, _answers=0, _late_answers=0, _slowest_answer=(0.0, 0.0)):
        asyncio.run(request("/api/v10/guilds/1/roles"))
        assert loop_watch.answers()[0] is False
        asyncio.run(request(f"/api/v10/interactions/{clicked}/secret-token/callback"))
        late, detail = loop_watch.answers()
    assert late and "slowest 2.5s" in detail
    assert "answered 2.5s after the click" in caplog.text and "secret-token" not in caplog.text


def test_short_pauses_add_up_by_place():
    async def scenario():
        task = asyncio.create_task(loop_watch.run())
        await asyncio.sleep(0.05)
        for _ in range(3):
            time.sleep(0.2)
            await asyncio.sleep(0.05)
        task.cancel()

    with patch.multiple(loop_watch, _places=Counter(), _held_seconds=0.0, _started=None,
                        SHORT_SECONDS=0.1, BEAT_SECONDS=0.02):
        asyncio.run(scenario())
        assert loop_watch._held_seconds >= 0.5
        assert "test_loop_responsiveness.py" in loop_watch.load()


def test_self_test_names_the_longest_pauses_once_per_position():
    with patch.multiple(loop_watch, _longest=[], _reported=0):
        for seconds, place in ((1.1, "a.py:1 a"), (3.0, "b.py:2 b"), (2.0, "a.py:1 a"), (1.2, "a.py:1 a"),
                               (1.5, "c.py:3 c"), (1.3, "d.py:4 d")):
            loop_watch._record(seconds, 0.5, place)
        slow, detail = loop_watch.summary()
    assert slow and detail.startswith("6 pause(s)")
    assert [part.split("s ")[0] for part in detail.split("longest ")[1].split("; ")] == ["3.0", "2.0", "1.5"]


def test_board_check_reads_the_board_list_once_and_lets_buttons_through():
    """Three times per board held the bot for seconds on Staging (2027-01-01)."""
    from services import managed_message_service as managed
    boards = [dict(key=f"board:{n}", channel_id=n, message_id=n, content="x", buttons=[],
                   default_content="x", default_buttons=[]) for n in range(1, 31)]
    known = {board["key"]: ("Board", board["key"], []) for board in boards}
    guild = Mock(id=1)
    turns = 0

    async def turn():
        nonlocal turns
        turns += 1

    with patch.object(managed, "records", return_value=boards), \
            patch.object(managed, "specs", return_value=known) as specs, \
            patch.object(managed, "let_others_run", turn), \
            patch.object(managed.db, "get_setting", side_effect=lambda key: key.split(":")[1]):
        assert asyncio.run(managed.health(guild, messages=False)) == []
    assert specs.call_count == 1 and turns == 30
