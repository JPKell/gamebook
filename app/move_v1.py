"""One-time move of Gamebook Studio v1 (SQLite + DATA_DIR files) into PostgreSQL 18.

Usage: ``app move-v1 <old_db> <old_data_dir> <report.json>``

Reads the source SQLite database read-only, maps the 35 domain tables into the
Postgres schema in one transaction (breaking FK cycles safely and advancing
serial sequences), copies ``assets/``, ``exports/`` and ``fonts/`` into
``DATA_DIR``, verifies row counts + per-table canonical content hashes + file
SHA-256 digests against a fresh readback from Postgres, and writes
``report.json``. Refuses to run if Postgres already has data, and exits
non-zero on any mismatch.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import Session
from suite_common.db import Base, create_engine, session_factory

from app import models as _models  # noqa: F401 - register ORM tables on Base.metadata
from app.settings import Settings
from gamebook.db.session import Database

#: Source SQLite table name -> target Postgres table name, in FK-safe insertion order.
TABLE_MAP: tuple[tuple[str, str], ...] = (
    ("user", "user_profiles"),
    ("series", "series"),
    ("rule_system", "rule_systems"),
    ("book", "books"),
    ("act", "acts"),
    ("lore_entry", "lore_entries"),
    ("character", "characters"),
    ("enemy", "enemies"),
    ("item", "items"),
    ("random_table", "random_tables"),
    ("asset", "assets"),
    ("node", "nodes"),
    ("node_character", "node_characters"),
    ("story_beat", "story_beats"),
    ("story_beat_node", "story_beat_nodes"),
    ("text_variant", "text_variants"),
    ("encounter", "encounters"),
    ("encounter_enemy", "encounter_enemies"),
    ("choice", "choices"),
    ("choice_outcome", "choice_outcomes"),
    ("node_item", "node_items"),
    ("shop_item", "shop_items"),
    ("art_placement", "art_placements"),
    ("map", "maps"),
    ("appendix", "appendices"),
    ("history_entry", "history_entries"),
    ("ref_index", "ref_index"),
    ("prompt_template", "prompt_templates"),
    ("job", "jobs"),
    ("llm_call", "llm_calls"),
    ("pipeline_run", "pipeline_runs"),
    ("prose_version", "prose_versions"),
    ("assist_item", "assist_items"),
    ("playtest_batch", "playtest_batches"),
    ("playtest_run", "playtest_runs"),
)

_SERIAL_TABLES = ("history_entries", "ref_index", "playtest_runs")
_NONEMPTY_GUARD_TABLES = ("user_profiles", "series", "jobs", "llm_calls")
_COPY_SUBDIRS = ("assets", "exports", "fonts")
_CHUNK_SIZE = 2000


def _open_sqlite(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _parse_dt(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    dt = datetime.fromisoformat(str(value))
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _parse_json(value: Any) -> Any:
    if value is None or not isinstance(value, str):
        return value
    return json.loads(value)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _normalize_for_hash(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="microseconds")
    if isinstance(value, dict):
        return {str(k): _normalize_for_hash(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [_normalize_for_hash(v) for v in value]
    if isinstance(value, float):
        return round(value, 6)
    return value


def _table_hash(table_name: str, rows: list[dict[str, Any]]) -> str:
    table = Base.metadata.tables[table_name]
    pk_cols = [c.name for c in table.primary_key.columns]
    col_names = [c.name for c in table.columns]
    ordered = sorted(rows, key=lambda r: tuple(str(r.get(k)) for k in pk_cols))
    h = hashlib.sha256()
    for row in ordered:
        canon = {c: _normalize_for_hash(row.get(c)) for c in col_names}
        h.update(json.dumps(canon, sort_keys=True, separators=(",", ":")).encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def _coerce_row(table_name: str, raw: dict[str, Any]) -> dict[str, Any]:
    table = Base.metadata.tables[table_name]
    out: dict[str, Any] = {}
    for col in table.columns:
        val = raw.get(col.name)
        if val is None:
            out[col.name] = None
        elif isinstance(col.type, DateTime):
            out[col.name] = _parse_dt(val)
        elif isinstance(col.type, Boolean):
            out[col.name] = bool(val)
        elif isinstance(col.type, Integer):
            out[col.name] = int(val)
        elif col.type.__class__.__name__.upper() in ("JSON", "JSONB"):
            out[col.name] = _parse_json(val)
        else:
            out[col.name] = val
    return out


def _rewrite_provider_id(pid: Any, fake_providers: set[str]) -> str:
    if pid is None:
        return "turnstile"
    return "offline" if str(pid) in fake_providers or str(pid) == "offline" else "turnstile"


def _sqlite_tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}


def build_plan(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    """Read v1 SQLite rows and return transformed target rows keyed by Postgres table name."""
    present = _sqlite_tables(conn)

    def fetch(src: str) -> list[dict[str, Any]]:
        if src not in present:
            return []
        return [dict(r) for r in conn.execute(f'SELECT * FROM "{src}"').fetchall()]  # noqa: S608

    # Map v1 user.id -> oidc_sub and identify fake LLM providers for rewriting.
    user_rows = fetch("user")
    user_id_to_sub = {str(u["id"]): str(u["oidc_sub"]) for u in user_rows}
    default_sub = user_rows[0]["oidc_sub"] if len(user_rows) == 1 else None

    fake_providers = {str(p["id"]) for p in fetch("llm_provider") if str(p.get("kind", "")).lower() == "fake"}

    planned: dict[str, list[dict[str, Any]]] = {}

    for src_name, dst_name in TABLE_MAP:
        src_rows = fetch(src_name)
        rows: list[dict[str, Any]] = []
        for raw in src_rows:
            d = dict(raw)
            if src_name == "user":
                d = {
                    "owner_sub": str(raw["oidc_sub"]),
                    "demo_seeded": bool(raw.get("demo_seeded", 0)),
                    "created_at": raw.get("created_at"),
                    "updated_at": raw.get("updated_at") or raw.get("created_at"),
                }
            elif src_name == "series":
                oid = raw.get("owner_id")
                sub = user_id_to_sub.get(str(oid)) if oid is not None else default_sub
                if not sub:
                    raise SystemExit(f"series {raw['id']!r} has owner_id={oid!r} with no matching user")
                d["owner_sub"] = sub
                writing = _parse_json(raw.get("writing")) or {}
                if isinstance(writing, dict) and isinstance(writing.get("roles"), dict):
                    new_roles = {}
                    for role, cfg in writing["roles"].items():
                        if isinstance(cfg, dict) and "provider_id" in cfg:
                            new_roles[role] = {
                                **cfg,
                                "provider_id": _rewrite_provider_id(cfg.get("provider_id"), fake_providers),
                            }
                        else:
                            new_roles[role] = cfg
                    writing = {**writing, "roles": new_roles}
                d["writing"] = writing
            elif src_name == "job":
                oid = raw.get("owner_id")
                d["owner_sub"] = user_id_to_sub.get(str(oid)) if oid is not None else default_sub
            elif src_name == "llm_call":
                oid = raw.get("owner_id")
                d["owner_sub"] = user_id_to_sub.get(str(oid)) if oid is not None else default_sub
                role = str(raw.get("role", "writer"))
                tv = raw.get("template_version")
                d["prompt_id"] = role
                d["prompt_version"] = str(tv) if tv is not None else "1"
                d["settings"] = {"provider": _rewrite_provider_id(raw.get("provider_id"), fake_providers)}
                d["request_id"] = None
                d["response_id"] = None
            elif src_name == "playtest_batch":
                player = _parse_json(raw.get("player")) or {}
                if isinstance(player, dict) and "provider_id" in player:
                    player = {
                        **player,
                        "provider_id": _rewrite_provider_id(player.get("provider_id"), fake_providers),
                    }
                d["player"] = player
            rows.append(_coerce_row(dst_name, d))
        planned[dst_name] = rows

    return planned


def _copy_data_files(old_data_dir: Path, new_data_dir: Path) -> list[dict[str, Any]]:
    """Copy assets/, exports/, and fonts/ from old_data_dir into new_data_dir and verify hashes."""
    copied: list[dict[str, Any]] = []
    new_data_dir.mkdir(parents=True, exist_ok=True)
    for sub in _COPY_SUBDIRS:
        src_root = old_data_dir / sub
        if not src_root.is_dir():
            continue
        for src_file in sorted(p for p in src_root.rglob("*") if p.is_file()):
            rel = src_file.relative_to(old_data_dir)
            dst_file = new_data_dir / rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            src_sha = _file_sha256(src_file)
            dst_sha = _file_sha256(dst_file)
            copied.append(
                {
                    "path": rel.as_posix(),
                    "bytes": dst_file.stat().st_size,
                    "source_sha256": src_sha,
                    "target_sha256": dst_sha,
                    "ok": src_sha == dst_sha,
                }
            )
    return copied


def move_into_database(
    db: Database,
    old_db: Path,
    old_data_dir: Path,
    new_data_dir: Path,
) -> dict[str, Any]:
    """Execute the v1 -> Postgres migration and return the verification report."""
    if not old_db.is_file():
        raise SystemExit(f"Source database not found: {old_db}")

    conn = _open_sqlite(old_db)
    try:
        planned = build_plan(conn)
    finally:
        conn.close()

    def _insert_all(session: Session) -> None:
        # Refuse if target already has domain data.
        for guard in _NONEMPTY_GUARD_TABLES:
            table = Base.metadata.tables[guard]
            existing = session.scalar(select(table.c[0]).limit(1))
            if existing is not None:
                raise SystemExit(f"Target database is not empty ({guard} already has rows)")

        deferred_book_starts: list[tuple[str, str]] = []
        deferred_node_preds: list[tuple[str, str]] = []
        deferred_prose_parents: list[tuple[str, str]] = []

        for _, dst_name in TABLE_MAP:
            rows = planned[dst_name]
            if not rows:
                continue
            table = Base.metadata.tables[dst_name]
            to_insert: list[dict[str, Any]] = []
            for row in rows:
                r = dict(row)
                if dst_name == "books" and r.get("start_node_id") is not None:
                    deferred_book_starts.append((r["id"], r["start_node_id"]))
                    r["start_node_id"] = None
                elif dst_name == "nodes" and r.get("canonical_predecessor_id") is not None:
                    deferred_node_preds.append((r["id"], r["canonical_predecessor_id"]))
                    r["canonical_predecessor_id"] = None
                elif dst_name == "prose_versions" and r.get("parent_id") is not None:
                    deferred_prose_parents.append((r["id"], r["parent_id"]))
                    r["parent_id"] = None
                to_insert.append(r)
            for i in range(0, len(to_insert), _CHUNK_SIZE):
                session.execute(insert(table), to_insert[i : i + _CHUNK_SIZE])

        books_t = Base.metadata.tables["books"]
        for bid, start_id in deferred_book_starts:
            session.execute(
                update(books_t)
                .where(books_t.c.id == bid)
                .values(start_node_id=start_id, updated_at=books_t.c.updated_at)
            )

        nodes_t = Base.metadata.tables["nodes"]
        for nid, pred_id in deferred_node_preds:
            session.execute(
                update(nodes_t)
                .where(nodes_t.c.id == nid)
                .values(canonical_predecessor_id=pred_id, updated_at=nodes_t.c.updated_at)
            )

        prose_t = Base.metadata.tables["prose_versions"]
        for pid, parent_id in deferred_prose_parents:
            session.execute(update(prose_t).where(prose_t.c.id == pid).values(parent_id=parent_id))

        for seq_table in _SERIAL_TABLES:
            session.execute(
                text(
                    f"SELECT setval(pg_get_serial_sequence('{seq_table}', 'id'), "  # noqa: S608 - fixed table allowlist
                    f"COALESCE((SELECT MAX(id) FROM {seq_table}), 1), "
                    f"(SELECT COUNT(*) > 0 FROM {seq_table}))"
                )
            )

    def _verify_all(session: Session) -> dict[str, dict[str, Any]]:
        results: dict[str, dict[str, Any]] = {}
        for _, dst_name in TABLE_MAP:
            table = Base.metadata.tables[dst_name]
            target_rows = [dict(r) for r in session.execute(select(table)).mappings().all()]
            src_rows = planned[dst_name]
            src_hash = _table_hash(dst_name, src_rows)
            dst_hash = _table_hash(dst_name, target_rows)
            results[dst_name] = {
                "source_count": len(src_rows),
                "target_count": len(target_rows),
                "source_sha256": src_hash,
                "target_sha256": dst_hash,
                "ok": len(src_rows) == len(target_rows) and src_hash == dst_hash,
            }
        return results

    db.run_sync(_insert_all)
    table_checks = db.run_sync(_verify_all)
    file_checks = _copy_data_files(old_data_dir, new_data_dir)

    all_tables_ok = all(t["ok"] for t in table_checks.values())
    all_files_ok = all(f["ok"] for f in file_checks)
    return {
        "moved_at": datetime.now(UTC).isoformat(),
        "source_db": str(old_db),
        "source_data_dir": str(old_data_dir),
        "target_data_dir": str(new_data_dir),
        "ok": all_tables_ok and all_files_ok,
        "tables": table_checks,
        "files": file_checks,
    }


async def _run_async(old_db: Path, old_data_dir: Path, report_path: Path) -> dict[str, Any]:
    settings = Settings()  # type: ignore[call-arg]
    engine: AsyncEngine = create_engine(settings)
    db = Database(engine, session_factory(engine))
    db.attach_loop(asyncio.get_running_loop())
    try:
        report = await asyncio.to_thread(move_into_database, db, old_db, old_data_dir, settings.data_dir)
    finally:
        await db.dispose()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    return report


def run_move(old_db: Path, old_data_dir: Path, report_path: Path) -> None:
    report = asyncio.run(_run_async(old_db, old_data_dir, report_path))
    if not report["ok"]:
        sys.exit(f"Migration verification failed; see {report_path}")
    total_rows = sum(t["target_count"] for t in report["tables"].values())
    sys.stdout.write(
        f"Moved {total_rows} rows across {len(report['tables'])} tables and "
        f"{len(report['files'])} files. Report: {report_path}\n"
    )
