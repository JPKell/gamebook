"""Tests for the one-time v1 SQLite -> Postgres 18 data move command (Step 6)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest
from suite_common.db import session_factory

from app.move_v1 import move_into_database
from gamebook.db.session import Database
from tests.conftest import _truncate_all, make_test_engine


def _make_sample_v1_sqlite(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE user (
            id TEXT PRIMARY KEY, oidc_sub TEXT NOT NULL, username TEXT, display_name TEXT,
            email TEXT, groups TEXT, is_admin INTEGER, demo_seeded INTEGER,
            last_login_at TEXT, created_at TEXT, updated_at TEXT
        );
        CREATE TABLE llm_provider (
            id TEXT PRIMARY KEY, name TEXT, kind TEXT, base_url TEXT, api_key_env TEXT,
            models TEXT, max_concurrency INTEGER, timeout_s REAL, headers TEXT,
            enabled INTEGER, created_at TEXT, updated_at TEXT
        );
        CREATE TABLE series (
            id TEXT PRIMARY KEY, key TEXT, title TEXT, description TEXT, style TEXT,
            writing TEXT, owner_id TEXT, created_at TEXT, updated_at TEXT
        );
        CREATE TABLE book (
            id TEXT PRIMARY KEY, series_id TEXT, key TEXT, number INTEGER, title TEXT,
            synopsis TEXT, style_overrides TEXT, start_node_id TEXT,
            print_setup TEXT, print_seed INTEGER, print_numbers TEXT, pages TEXT,
            created_at TEXT, updated_at TEXT
        );
        CREATE TABLE act (
            id TEXT PRIMARY KEY, book_id TEXT, key TEXT, position INTEGER, title TEXT,
            color TEXT, summary TEXT, created_at TEXT, updated_at TEXT
        );
        CREATE TABLE node (
            id TEXT PRIMARY KEY, book_id TEXT, act_id TEXT, key TEXT, title TEXT,
            beat_notes TEXT, summary TEXT, is_act_entry INTEGER, is_act_exit INTEGER,
            ending_kind TEXT, ending_grade TEXT, ending_label TEXT, location_id TEXT,
            canonical_predecessor_id TEXT, style_override TEXT, section_pin INTEGER,
            on_enter TEXT, is_shop INTEGER, shop_sell_rate REAL, x REAL, y REAL,
            collapsed INTEGER, created_at TEXT, updated_at TEXT
        );
        CREATE TABLE history_entry (
            id INTEGER PRIMARY KEY, book_id TEXT, stack TEXT, label TEXT,
            snapshot TEXT, created_at TEXT
        );
        CREATE TABLE llm_call (
            id TEXT PRIMARY KEY, created_at TEXT, role TEXT, template_id TEXT,
            template_version INTEGER, provider_id TEXT, model TEXT, messages TEXT,
            response TEXT, status TEXT, error TEXT, prompt_tokens INTEGER,
            completion_tokens INTEGER, latency_ms INTEGER, cost_usd REAL,
            series_id TEXT, book_id TEXT, node_id TEXT, job_id TEXT,
            pipeline_run_id TEXT, owner_id TEXT
        );
        """
    )
    uid = "01a26bc5-1bb1-72b5-97cb-452123866dce"
    pid = "01a152e9-216d-74f8-a1b8-398d7b5f84f6"
    sid = "01a14e25-a08c-7474-90b2-a38598b776bd"
    bid = "01a14e25-a08c-7474-90b2-a38598b776be"
    aid = "01a14e25-a08c-7474-90b2-a38598b776bf"
    n1 = "01a14e25-a08c-7474-90b2-a38598b776c0"
    n2 = "01a14e25-a08c-7474-90b2-a38598b776c1"
    cid = "01a14e25-a08c-7474-90b2-a38598b776c2"
    ts = "2026-10-18 08:34:11.212408"

    conn.execute(
        "INSERT INTO user VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (uid, "sub-jpk", "jpk", "JPK", "jpk@example.com", "[]", 1, 1, ts, ts, ts),
    )
    conn.execute(
        "INSERT INTO llm_provider VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (pid, "Local", "openai", "http://local", None, "[]", 2, 120.0, "{}", 1, ts, ts),
    )
    conn.execute(
        "INSERT INTO series VALUES (?,?,?,?,?,?,?,?,?)",
        (
            sid,
            "drobyn",
            "Drobyn",
            "Desc",
            "{}",
            json.dumps({"roles": {"writer": {"provider_id": pid, "model": "qwen3.6"}}}),
            uid,
            ts,
            ts,
        ),
    )
    conn.execute(
        "INSERT INTO book VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (bid, sid, "book_1", 1, "Book One", "", "{}", n1, "{}", 42, "{}", "[]", ts, ts),
    )
    conn.execute(
        "INSERT INTO act VALUES (?,?,?,?,?,?,?,?,?)",
        (aid, bid, "act_1", 0, "Act 1", None, "", ts, ts),
    )
    conn.execute(
        "INSERT INTO node VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            n1,
            bid,
            aid,
            "start",
            "Start",
            "",
            "",
            1,
            0,
            None,
            None,
            "",
            None,
            None,
            None,
            None,
            "[]",
            0,
            50,
            0.0,
            0.0,
            0,
            ts,
            ts,
        ),
    )
    conn.execute(
        "INSERT INTO node VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            n2,
            bid,
            aid,
            "next",
            "Next",
            "",
            "",
            0,
            0,
            None,
            None,
            "",
            None,
            n1,
            None,
            None,
            "[]",
            0,
            50,
            100.0,
            0.0,
            0,
            ts,
            ts,
        ),
    )
    conn.execute(
        "INSERT INTO history_entry VALUES (?,?,?,?,?,?)",
        (7, bid, "undo", "Initial", "{}", ts),
    )
    conn.execute(
        "INSERT INTO llm_call VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            cid,
            ts,
            "writer",
            None,
            2,
            pid,
            "qwen3.6",
            "[]",
            "Hello",
            "ok",
            None,
            10,
            5,
            100,
            0.001,
            sid,
            bid,
            n1,
            None,
            None,
            uid,
        ),
    )
    conn.commit()
    conn.close()


def test_move_v1_transfers_verifies_and_refuses_nonempty(tmp_path: Path, _pg_schema: str | None) -> None:
    if not _pg_schema:
        pytest.skip("TEST_DATABASE_URL is not set")
    _truncate_all(_pg_schema)

    old_data = tmp_path / "old_data"
    (old_data / "assets").mkdir(parents=True)
    (old_data / "assets" / "abc.png").write_bytes(b"fake-png-bytes")
    (old_data / "exports").mkdir(parents=True)
    (old_data / "exports" / "out.pdf").write_bytes(b"%PDF-1.7")
    old_db = old_data / "gamebook.db"
    _make_sample_v1_sqlite(old_db)

    new_data = tmp_path / "new_data"
    eng = make_test_engine()
    db = Database(eng, session_factory(eng))
    try:
        report = move_into_database(db, old_db, old_data, new_data)
        assert report["ok"] is True
        assert report["tables"]["user_profiles"]["target_count"] == 1
        assert report["tables"]["series"]["target_count"] == 1
        assert report["tables"]["books"]["target_count"] == 1
        assert report["tables"]["nodes"]["target_count"] == 2
        assert report["tables"]["history_entries"]["target_count"] == 1
        assert report["tables"]["llm_calls"]["target_count"] == 1
        assert len(report["files"]) == 2
        assert all(f["ok"] for f in report["files"])

        # Verify provider_id was rewritten to "turnstile" and cycle FKs restored.
        from gamebook.db.models import Book, LlmCall, Node, Series

        def _check(s):
            series = s.get(Series, "01a14e25-a08c-7474-90b2-a38598b776bd")
            assert series.owner_sub == "sub-jpk"
            assert series.writing["roles"]["writer"]["provider_id"] == "turnstile"
            book = s.get(Book, "01a14e25-a08c-7474-90b2-a38598b776be")
            assert book.start_node_id == "01a14e25-a08c-7474-90b2-a38598b776c0"
            n2 = s.get(Node, "01a14e25-a08c-7474-90b2-a38598b776c1")
            assert n2.canonical_predecessor_id == "01a14e25-a08c-7474-90b2-a38598b776c0"
            call = s.get(LlmCall, "01a14e25-a08c-7474-90b2-a38598b776c2")
            assert call.owner_sub == "sub-jpk"
            assert call.prompt_id == "writer"
            assert call.prompt_version == "2"

        db.run_sync(_check)

        # Running again on a non-empty target must refuse.
        with pytest.raises(SystemExit, match="not empty"):
            move_into_database(db, old_db, old_data, new_data)
    finally:
        asyncio.run(db.dispose())
