"""Named whole-library checkpoints stored as gzipped JSON snapshots under DATA_DIR/checkpoints.

Works on PostgreSQL 18 under the runtime data-only role (DATA-001) without touching
``suite_sessions``, ``suite_outbox`` or ``alembic_version``. Each checkpoint also writes a
``<id>.assets.json`` manifest so asset GC keeps images referenced by any checkpoint.
"""

from __future__ import annotations

import gzip
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import DateTime, delete, insert, select, text, update
from sqlalchemy.orm import Session

from gamebook.db.base import Base
from gamebook.db.models import Asset, Book, Node
from gamebook.services.errors import InvalidError

_NAME_RE = re.compile(r"[^A-Za-z0-9_-]+")
_SKIP_TABLES = frozenset({"suite_sessions", "suite_outbox", "suite_processed_events", "alembic_version"})

#: Insertion order respecting foreign keys (break cycles via deferred updates).
_TABLE_ORDER = (
    "user_profiles",
    "series",
    "rule_systems",
    "books",
    "acts",
    "lore_entries",
    "characters",
    "enemies",
    "items",
    "random_tables",
    "assets",
    "nodes",
    "node_characters",
    "story_beats",
    "story_beat_nodes",
    "text_variants",
    "encounters",
    "encounter_enemies",
    "choices",
    "choice_outcomes",
    "node_items",
    "shop_items",
    "art_placements",
    "maps",
    "appendices",
    "history_entries",
    "ref_index",
    "prompt_templates",
    "jobs",
    "llm_calls",
    "pipeline_runs",
    "prose_versions",
    "assist_items",
    "playtest_batches",
    "playtest_runs",
)


@dataclass(frozen=True)
class Checkpoint:
    id: str
    name: str
    created_at: datetime
    size: int


def checkpoint_dir(data_dir: Path) -> Path:
    d = data_dir / "checkpoints"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _parse(path: Path) -> Checkpoint:
    stem = path.name.removesuffix(".json.gz")
    stamp, _, slug = stem.partition("__")
    created = datetime.strptime(stamp, "%Y%m%dT%H%M%S%f").replace(tzinfo=UTC)
    return Checkpoint(id=stem, name=slug.replace("-", " "), created_at=created, size=path.stat().st_size)


def _encode_value(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def _decode_row(table: Any, raw: dict[str, Any]) -> dict[str, Any]:
    out = dict(raw)
    for col in table.columns:
        val = out.get(col.name)
        if val is not None and isinstance(col.type, DateTime) and isinstance(val, str):
            out[col.name] = datetime.fromisoformat(val)
    return out


def create(session: Session, data_dir: Path, name: str) -> Checkpoint:
    slug = _NAME_RE.sub("-", name.strip()).strip("-")[:60] or "checkpoint"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
    cid = f"{stamp}__{slug}"
    folder = checkpoint_dir(data_dir)
    target = folder / f"{cid}.json.gz"
    manifest = folder / f"{cid}.assets.json"

    tables_data: dict[str, list[dict[str, Any]]] = {}
    for tname in _TABLE_ORDER:
        table = Base.metadata.tables.get(tname)
        if table is None or tname in _SKIP_TABLES:
            continue
        rows = session.execute(select(table)).mappings().all()
        tables_data[tname] = [{k: _encode_value(v) for k, v in r.items()} for r in rows]

    asset_hashes = sorted(set(session.scalars(select(Asset.sha256))))
    with gzip.open(target, "wt", encoding="utf-8") as gz:
        json.dump({"version": 1, "tables": tables_data}, gz, separators=(",", ":"))
    manifest.write_text(json.dumps({"asset_hashes": asset_hashes}), encoding="utf-8")
    return _parse(target)


def list_all(data_dir: Path) -> list[Checkpoint]:
    folder = checkpoint_dir(data_dir)
    return sorted(
        (_parse(p) for p in folder.glob("*__*.json.gz")),
        key=lambda c: c.created_at,
        reverse=True,
    )


def _find(data_dir: Path, checkpoint_id: str) -> Path:
    if "/" in checkpoint_id or "\\" in checkpoint_id or ".." in checkpoint_id:
        raise InvalidError("Bad checkpoint id")
    path = checkpoint_dir(data_dir) / f"{checkpoint_id}.json.gz"
    if not path.is_file():
        raise InvalidError(f"No checkpoint {checkpoint_id!r}")
    return path


def referenced_hashes(data_dir: Path) -> set[str]:
    """Asset hashes referenced by every saved checkpoint."""
    folder = checkpoint_dir(data_dir)
    hashes: set[str] = set()
    for p in folder.glob("*__*.json.gz"):
        cid = p.name.removesuffix(".json.gz")
        mpath = folder / f"{cid}.assets.json"
        if mpath.is_file():
            data = json.loads(mpath.read_text(encoding="utf-8"))
            hashes.update(str(h) for h in data.get("asset_hashes", []))
        else:
            with gzip.open(p, "rt", encoding="utf-8") as gz:
                payload = json.load(gz)
            for row in payload.get("tables", {}).get("assets", []):
                if sha := row.get("sha256"):
                    hashes.add(str(sha))
    return hashes


def restore(session: Session, data_dir: Path, checkpoint_id: str) -> Checkpoint:
    """Replace all domain tables with a checkpoint inside one transaction. Saves a safety copy first."""
    path = _find(data_dir, checkpoint_id)
    safety = create(session, data_dir, "before-restore")
    with gzip.open(path, "rt", encoding="utf-8") as gz:
        payload = json.load(gz)
    tables_data: dict[str, list[dict[str, Any]]] = payload.get("tables", {})

    # Break cyclic foreign keys before deleting.
    session.execute(update(Book).values(start_node_id=None))
    session.execute(update(Node).values(canonical_predecessor_id=None))
    for tname in reversed(_TABLE_ORDER):
        table = Base.metadata.tables.get(tname)
        if table is not None and tname not in _SKIP_TABLES:
            session.execute(delete(table))
    session.flush()

    deferred_book_starts: list[tuple[str, str]] = []
    deferred_node_preds: list[tuple[str, str]] = []
    for tname in _TABLE_ORDER:
        table = Base.metadata.tables.get(tname)
        rows = tables_data.get(tname, [])
        if table is None or not rows:
            continue
        decoded = [_decode_row(table, r) for r in rows]
        if tname == "books":
            for r in decoded:
                if r.get("start_node_id"):
                    deferred_book_starts.append((r["id"], r["start_node_id"]))
                    r["start_node_id"] = None
        elif tname == "nodes":
            for r in decoded:
                if r.get("canonical_predecessor_id"):
                    deferred_node_preds.append((r["id"], r["canonical_predecessor_id"]))
                    r["canonical_predecessor_id"] = None
        session.execute(insert(table), decoded)

    for book_id, start_id in deferred_book_starts:
        session.execute(update(Book).where(Book.id == book_id).values(start_node_id=start_id))
    for node_id, pred_id in deferred_node_preds:
        session.execute(update(Node).where(Node.id == node_id).values(canonical_predecessor_id=pred_id))
    session.flush()

    # Reset PostgreSQL serial sequences after restoring explicit integer primary keys.
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        for seq_table in ("history_entries", "ref_index", "playtest_runs"):
            session.execute(
                text(
                    f"SELECT setval(pg_get_serial_sequence('{seq_table}', 'id'), "  # noqa: S608 - fixed allowlist of table names
                    f"COALESCE((SELECT MAX(id) FROM {seq_table}), 1), "
                    f"(SELECT COUNT(*) > 0 FROM {seq_table}))"
                )
            )
    return safety


def delete_checkpoint(data_dir: Path, checkpoint_id: str) -> None:
    path = _find(data_dir, checkpoint_id)
    path.unlink()
    manifest = checkpoint_dir(data_dir) / f"{checkpoint_id}.assets.json"
    manifest.unlink(missing_ok=True)
