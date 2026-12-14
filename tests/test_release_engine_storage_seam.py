"""Offline composition regression for existing SQLite primitives (#528).

Only temporary synthetic databases are used. This is not an engine,
deployment procedure, real-release migration test or operational receipt.
"""

from contextlib import closing
import sqlite3

from database import db
from tools import backup_database as backup, production_preflight as preflight


def _logical_state(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        return (
            conn.execute("SELECT value FROM settings WHERE key='r5_fixture'").fetchone(),
            conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name='managed_message_content'"
            ).fetchone(),
        )


def test_existing_storage_primitives_compose_without_mutating_fixture(tmp_path, monkeypatch):
    source = tmp_path / "source.db"
    snapshot = tmp_path / "snapshot.db"
    restored = tmp_path / "restored.db"
    monkeypatch.setattr(db, "DB_PATH", source)
    db.init_db()

    with closing(sqlite3.connect(source)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        # Deliberately omit a table that the existing additive migration
        # can initialize, using only an artificial database.
        writer.execute("DROP TABLE managed_message_content")
        writer.execute("INSERT INTO settings VALUES ('r5_fixture', 'original')")
        writer.commit()
        backup.backup_database(snapshot, source=source)
        backup.verify(snapshot)

        # The snapshot must retain the committed state at capture rather
        # than follow subsequent independent changes to the source.
        writer.execute("UPDATE settings SET value='later' WHERE key='r5_fixture'")
        writer.commit()
        expected = (("original",), None)
        assert _logical_state(snapshot) == expected
        assert _logical_state(source) == (("later",), None)

        # The existing preflight rehearses migrations on its own temporary
        # copy; neither of our fixture databases should acquire the table.
        values = {
            "DISCORD_TOKEN": "synthetic-" + "x" * 40,
            "GUILD_ID": "123",
            "CHOOSE_GAMES_CHANNEL_ID": "456",
            "GAMERHQ_DB_PATH": str(snapshot),
        }
        original_bytes = snapshot.read_bytes()
        errors, notices = preflight.check(values, backup_dir=tmp_path)
        assert errors == []
        assert notices
        assert snapshot.read_bytes() == original_bytes
        assert _logical_state(snapshot) == expected
        assert _logical_state(source) == (("later",), None)

        # Use a distinct disposable destination; do not overwrite either
        # database. The result remains the original pre-migration snapshot.
        backup.backup_database(restored, source=snapshot)
        backup.verify(restored)
        assert _logical_state(restored) == expected
        assert _logical_state(source) == (("later",), None)
        assert _logical_state(snapshot) == expected
