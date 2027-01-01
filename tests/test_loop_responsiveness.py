"""Buttons expire after 3 seconds, so no background work may hold the event loop (2027-01-01)."""
import asyncio
import sqlite3
import time
from unittest.mock import patch

import pytest

from database import db
from hosts.gamerhq import skill_host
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

    with patch.object(skill_host, "_STORAGE_TURN_SECONDS", 0):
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

    with patch.multiple(loop_watch, _longest=(0.0, ""), _reported=0, REPORT_SECONDS=0.2, BUTTON_SECONDS=0.3,
                        BEAT_SECONDS=0.02):
        assert loop_watch.summary()[0] is False
        asyncio.run(scenario())
        slow, detail = loop_watch.summary()
    assert slow and "test_loop_responsiveness.py" in detail
    assert "Event loop stood still" in caplog.text
