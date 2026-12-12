"""Git-friendly series export/import (SPEC §6.1, ADR 0004).

Layout::

    series.yaml
    rules/<key>.yaml
    enemies/<key>.yaml  items/<key>.yaml  tables/<key>.yaml
    characters/<key>.md  lore/<type>/<key>.md
    books/<NN>-<key>/book.yaml
    books/<NN>-<key>/{enemies,items,tables,characters,lore}/…   (book-specific)
    books/<NN>-<key>/acts/<NN>-<key>/act.yaml
    books/<NN>-<key>/acts/<NN>-<key>/nodes/<key>.md            (front matter + beat notes)
    books/<NN>-<key>/maps/<key>.yaml  books/<NN>-<key>/appendices.yaml
    maps/<key>.yaml                                            (series-wide maps)
    assets.yaml  assets/<sha256>.<ext>                         (the image library)

Artwork placements travel with their owner: ``art:`` in node front matter,
``act.yaml``, ``book.yaml`` and entity files.

Output is deterministic (stable ordering, no timestamps, empty values omitted)
so diffs show only real changes. Cross references are written as keys for
readability; ids are kept so identity survives a round trip.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from gamebook.core.keys import key_problem
from gamebook.db.base import utcnow
from gamebook.db.models import (
    Act,
    Appendix,
    ArtPlacement,
    Asset,
    BeatNode,
    Book,
    Character,
    Choice,
    ChoiceOutcome,
    Encounter,
    EncounterEnemy,
    Enemy,
    Item,
    LoreEntry,
    Map,
    Node,
    NodeCharacter,
    NodeItem,
    ProseVersion,
    RandomTable,
    RuleSystem,
    Series,
    ShopItem,
    StoryBeat,
    TextVariant,
)
from gamebook.ids import new_id

FORMAT = "gamebook-tree"
VERSION = 1
MANAGED = (
    "series.yaml",
    "rules",
    "enemies",
    "items",
    "tables",
    "characters",
    "lore",
    "books",
    "maps",
    "assets.yaml",
    "assets",
)
#: Image files in an export (``assets/<sha256>.<ext>``); everything else is text.
ASSET_EXTS = frozenset({"png", "jpg", "webp"})
_HEX64 = re.compile(r"[0-9a-f]{64}")


class TreeError(ValueError):
    pass


# ── YAML ────────────────────────────────────────────────────────────────


class _Dumper(yaml.SafeDumper):
    pass


def _str_representer(dumper: yaml.SafeDumper, value: str) -> yaml.Node:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _str_representer)


def _dump(data: Mapping[str, Any]) -> str:
    return yaml.dump(
        dict(data),
        Dumper=_Dumper,
        sort_keys=False,
        allow_unicode=True,
        width=100,
        default_flow_style=False,
    )


def _clean(data: Mapping[str, Any]) -> dict[str, Any]:
    """Drop top-level None, empty strings/lists/dicts and False flags (all are
    the defaults on import). Nested values are kept verbatim — e.g. an effect's
    ``once: false`` is meaningful and must survive."""
    return {
        k: v
        for k, v in data.items()
        if not (v is None or v is False or v == "" or v == [] or v == {})
    }


def _front_matter(meta: Mapping[str, Any], body: str) -> str:
    text = f"---\n{_dump(meta)}---\n"
    if body:
        text += body if body.endswith("\n") else body + "\n"
    return text


def _parse_front_matter(text: str, path: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---\n"):
        raise TreeError(f"{path}: missing front matter")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise TreeError(f"{path}: unterminated front matter")
    meta = yaml.safe_load(text[4 : end + 1]) or {}
    body = text[end + 5 :]
    if body.endswith("\n"):
        body = body[:-1]
    return meta, body


def _load_yaml(text: str, path: str) -> dict[str, Any]:
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise TreeError(f"{path}: expected a mapping")
    return data


# ── artwork ─────────────────────────────────────────────────────────────

_PLACEMENT_COLUMNS = {
    "node": "node_id",
    "act": "act_id",
    "book": "book_id",
    "character": "character_id",
    "enemy": "enemy_id",
    "item": "item_id",
    "lore": "lore_id",
}


def _art_dump(rows: list[ArtPlacement]) -> list[dict[str, Any]]:
    return [
        _clean(
            {
                "id": p.id,
                "role": p.role,
                "asset": p.asset_id,
                "variant": p.variant_id,
                "tier": p.tier,
                "media": p.media if p.media != "both" else None,
                "caption": p.caption,
                "brief": p.brief,
                "status": p.status,
                "layout": dict(sorted((p.layout or {}).items())),
                "digital": dict(sorted((p.digital or {}).items())),
            }
        )
        for p in sorted(rows, key=lambda r: (r.position, r.id))
    ]


def _art_by(session: Session, column: str, ids: list[str]) -> dict[str, list[ArtPlacement]]:
    out: dict[str, list[ArtPlacement]] = {}
    if ids:
        col = getattr(ArtPlacement, column)
        for p in session.scalars(select(ArtPlacement).where(col.in_(ids))):
            if column == "book_id" and p.target_type != "book":
                continue
            out.setdefault(getattr(p, column), []).append(p)
    return out


def _art_load(
    session: Session,
    rows: list[dict[str, Any]] | None,
    *,
    series_id: str,
    target_type: str,
    target_id: str,
    book_id: str | None,
) -> None:
    """Recreate placements; images no longer in the library become placeholders."""
    for i, d in enumerate(rows or []):
        asset = d.get("asset")
        if asset and session.get(Asset, asset) is None:
            asset = None
        p = ArtPlacement(
            id=d["id"],
            series_id=series_id,
            target_type=target_type,
            book_id=book_id,
            role=d["role"],
            asset_id=asset,
            variant_id=d.get("variant"),
            tier=d.get("tier"),
            media=d.get("media", "both"),
            position=i + 1,
            caption=d.get("caption", ""),
            brief=d.get("brief", ""),
            status=d.get("status", "final" if asset else "needed"),
            layout=d.get("layout", {}),
            digital=d.get("digital", {}),
        )
        setattr(p, _PLACEMENT_COLUMNS[target_type], target_id)
        session.add(p)


# ── export ──────────────────────────────────────────────────────────────


def _dir(position: int, key: str) -> str:
    return f"{position:02d}-{key}"


def export_series(session: Session, series_id: str) -> dict[str, str]:
    """Return ``{relative path: file content}`` for a whole series."""
    series = session.get(Series, series_id)
    if series is None:
        raise TreeError(f"Series {series_id} not found")
    files: dict[str, str] = {}

    def entity_keys(model: type[Any]) -> dict[str, str]:
        return dict(
            session.execute(select(model.id, model.key).where(model.series_id == series_id)).all()
        )

    item_keys = entity_keys(Item)
    enemy_keys = entity_keys(Enemy)
    table_keys = entity_keys(RandomTable)
    char_keys = entity_keys(Character)
    lore_keys = entity_keys(LoreEntry)
    entity_art = {
        kind: _art_by(session, column, list(ids))
        for kind, column, ids in (
            ("enemy", "enemy_id", enemy_keys),
            ("item", "item_id", item_keys),
            ("character", "character_id", char_keys),
            ("lore", "lore_id", lore_keys),
        )
    }

    files["series.yaml"] = _dump(
        _clean(
            {
                "format": FORMAT,
                "version": VERSION,
                "id": series.id,
                "key": series.key,
                "title": series.title,
                "description": series.description,
                "style": series.style,
            }
        )
    )
    for rs in sorted(series.rule_systems, key=lambda r: r.key):
        files[f"rules/{rs.key}.yaml"] = _dump(
            _clean({"id": rs.id, "key": rs.key, "name": rs.name, "is_active": rs.is_active})
            | {"definition": rs.definition}
        )

    books = sorted(series.books, key=lambda b: (b.number or 0, b.key))
    book_dirs = {b.id: f"books/{_dir(b.number or 0, b.key)}" for b in books}

    def prefix(book_id: str | None) -> str:
        return f"{book_dirs[book_id]}/" if book_id else ""

    for e in session.scalars(select(Enemy).where(Enemy.series_id == series_id).order_by(Enemy.key)):
        files[f"{prefix(e.book_id)}enemies/{e.key}.yaml"] = _dump(
            _clean(
                {
                    "id": e.id,
                    "key": e.key,
                    "name": e.name,
                    "description": e.description,
                    "tags": e.tags,
                    "default_level": e.default_level if e.default_level != 1 else None,
                    "stat_formulas": dict(sorted(e.stat_formulas.items())),
                    "abilities": e.abilities,
                    "loot": e.loot,
                    "lore": lore_keys.get(e.lore_entry_id or ""),
                    "art": _art_dump(entity_art["enemy"].get(e.id, [])),
                }
            )
        )
    for i in session.scalars(select(Item).where(Item.series_id == series_id).order_by(Item.key)):
        files[f"{prefix(i.book_id)}items/{i.key}.yaml"] = _dump(
            _clean(
                {
                    "id": i.id,
                    "key": i.key,
                    "name": i.name,
                    "description": i.description,
                    "category": i.category,
                    "slot": i.slot,
                    "stackable": i.stackable,
                    "max_stack": i.max_stack,
                    "value": i.value or None,
                    "uses": i.uses,
                    "modifiers": i.modifiers,
                    "use_effects": i.use_effects,
                    "art": _art_dump(entity_art["item"].get(i.id, [])),
                }
            )
        )
    for t in session.scalars(
        select(RandomTable).where(RandomTable.series_id == series_id).order_by(RandomTable.key)
    ):
        files[f"{prefix(t.book_id)}tables/{t.key}.yaml"] = _dump(
            _clean(
                {
                    "id": t.id,
                    "key": t.key,
                    "name": t.name,
                    "description": t.description,
                    "dice": t.dice,
                }
            )
            | {"entries": t.entries}
        )
    for c in session.scalars(
        select(Character).where(Character.series_id == series_id).order_by(Character.key)
    ):
        files[f"{prefix(c.book_id)}characters/{c.key}.md"] = _front_matter(
            _clean(
                {
                    "id": c.id,
                    "key": c.key,
                    "name": c.name,
                    "role": c.role,
                    "appearance": c.appearance,
                    "voice": c.voice,
                    "motivations": c.motivations,
                    "secrets": c.secrets,
                    "relationships": c.relationships,
                    "art": _art_dump(entity_art["character"].get(c.id, [])),
                }
            ),
            c.notes,
        )
    for le in session.scalars(
        select(LoreEntry).where(LoreEntry.series_id == series_id).order_by(LoreEntry.key)
    ):
        files[f"{prefix(le.book_id)}lore/{le.type}/{le.key}.md"] = _front_matter(
            _clean(
                {
                    "id": le.id,
                    "key": le.key,
                    "name": le.name,
                    "fields": dict(sorted(le.fields.items())),
                    "art": _art_dump(entity_art["lore"].get(le.id, [])),
                }
            ),
            le.body,
        )

    keys = _ExportKeys(item_keys, enemy_keys, table_keys, char_keys, lore_keys)
    for b in books:
        for rel, content in _book_files(session, b, keys, include_prose=True).items():
            files[f"{book_dirs[b.id]}/{rel}"] = content
        appendices = list(
            session.scalars(
                select(Appendix).where(Appendix.book_id == b.id).order_by(Appendix.position)
            )
        )
        if appendices:
            files[f"{book_dirs[b.id]}/appendices.yaml"] = _dump(
                {
                    "appendices": [
                        _clean(
                            {
                                "id": a.id,
                                "kind": a.kind,
                                "title": a.title,
                                "disabled": not a.enabled,
                                "options": a.options,
                            }
                        )
                        for a in appendices
                    ]
                }
            )
    for m in session.scalars(select(Map).where(Map.series_id == series_id).order_by(Map.key)):
        files[f"{prefix(m.book_id)}maps/{m.key}.yaml"] = _dump(
            _clean({"id": m.id, "key": m.key, "title": m.title, "asset": m.asset_id})
            | {"markers": m.markers}
        )
    library = list(
        session.scalars(select(Asset).where(Asset.series_id == series_id).order_by(Asset.sha256))
    )
    if library:
        files["assets.yaml"] = _dump(
            {
                "assets": [
                    _clean(
                        {
                            "id": a.id,
                            "sha256": a.sha256,
                            "ext": a.ext,
                            "filename": a.filename,
                            "mime": a.mime,
                            "width_px": a.width_px,
                            "height_px": a.height_px,
                            "bytes": a.bytes,
                            "alt_text": a.alt_text,
                            "caption": a.caption,
                            "credit": a.credit,
                            "licence": a.licence,
                            "tags": a.tags,
                        }
                    )
                    for a in library
                ]
            }
        )
    return dict(sorted(files.items()))


def asset_blobs(session: Session, series_id: str) -> list[tuple[str, str, str]]:
    """(export path, sha256, ext) of every image in a series' library."""
    return [
        (f"assets/{sha}.{ext}", sha, ext)
        for sha, ext in session.execute(
            select(Asset.sha256, Asset.ext)
            .where(Asset.series_id == series_id)
            .order_by(Asset.sha256)
        )
    ]


@dataclass(frozen=True)
class _ExportKeys:
    item: Mapping[str, str]
    enemy: Mapping[str, str]
    table: Mapping[str, str]
    character: Mapping[str, str]
    lore: Mapping[str, str]

    @classmethod
    def load(cls, session: Session, series_id: str) -> _ExportKeys:
        def ids(model: type[Any]) -> dict[str, str]:
            return dict(
                session.execute(
                    select(model.id, model.key).where(model.series_id == series_id)
                ).all()
            )

        return cls(ids(Item), ids(Enemy), ids(RandomTable), ids(Character), ids(LoreEntry))


def _book_files(
    session: Session, b: Book, keys: _ExportKeys, *, include_prose: bool = False
) -> dict[str, str]:
    """Files for one book, relative to its directory (book.yaml, acts/…)."""
    files: dict[str, str] = {}
    nodes = list(session.scalars(select(Node).where(Node.book_id == b.id).order_by(Node.key)))
    node_keys = {n.id: n.key for n in nodes}
    node_art = _art_by(session, "node_id", list(node_keys))
    act_art = _art_by(session, "act_id", [a.id for a in b.acts])
    book_art = _art_by(session, "book_id", [b.id]).get(b.id, [])
    files["book.yaml"] = _dump(
        _clean(
            {
                "id": b.id,
                "key": b.key,
                "number": b.number,
                "title": b.title,
                "synopsis": b.synopsis,
                "style_overrides": b.style_overrides,
                "print_setup": dict(sorted((b.print_setup or {}).items())),
                "pages": b.pages or None,
                # Print numbering travels with the book (not with undo: see restore_book).
                "print_seed": b.print_seed if include_prose and b.print_seed != 1 else None,
                "print_numbers": dict(sorted((b.print_numbers or {}).items()))
                if include_prose
                else None,
                "start": node_keys.get(b.start_node_id or ""),
                "art": _art_dump(book_art),
            }
        )
    )
    acts = sorted(b.acts, key=lambda a: a.position)
    act_dirs = {a.id: f"acts/{_dir(a.position + 1, a.key)}" for a in acts}
    for a in acts:
        files[f"{act_dirs[a.id]}/act.yaml"] = _dump(
            _clean(
                {
                    "id": a.id,
                    "key": a.key,
                    "title": a.title,
                    "color": a.color,
                    "summary": a.summary,
                    "beats": [
                        _clean(
                            {
                                "id": bt.id,
                                "title": bt.title,
                                "description": bt.description,
                                "nodes": [node_keys[n] for n in bt.node_ids if n in node_keys],
                            }
                        )
                        for bt in a.beats
                    ],
                    "art": _art_dump(act_art.get(a.id, [])),
                }
            )
        )
    # Approved prose travels with the git tree (not with undo snapshots: prose has its
    # own version history, which undo must not rewind).
    approved: dict[str, ProseVersion] = {}
    if include_prose:
        for pv in session.scalars(
            select(ProseVersion).where(
                ProseVersion.book_id == b.id, ProseVersion.status == "approved"
            )
        ):
            approved[pv.variant_id] = pv
    for n in nodes:
        meta = _node_meta(
            n, node_keys, keys.item, keys.enemy, keys.table, keys.character, keys.lore
        )
        prose = [
            _clean(
                {
                    "variant": v.id,
                    "text": approved[v.id].text,
                    "summary": approved[v.id].summary,
                    "inputs_hash": approved[v.id].inputs_hash,
                }
            )
            for v in n.variants
            if v.id in approved
        ]
        if prose:
            meta["prose"] = prose
        if art := _art_dump(node_art.get(n.id, [])):
            meta["art"] = art
        files[f"{act_dirs[n.act_id]}/nodes/{n.key}.md"] = _front_matter(meta, n.beat_notes)
    return files


def export_book(session: Session, book_id: str) -> dict[str, str]:
    """One book's story graph (no entities), as used by undo history."""
    book = session.get(Book, book_id)
    if book is None:
        raise TreeError(f"Book {book_id} not found")
    return dict(
        sorted(_book_files(session, book, _ExportKeys.load(session, book.series_id)).items())
    )


def restore_book(session: Session, book_id: str, files: Mapping[str, str]) -> None:
    """Replace a book's acts and nodes (and its own fields) with an ``export_book`` snapshot.

    Raises TreeError if the snapshot refers to entities that no longer exist.
    """
    from gamebook.services import refs  # local import: export ← services is one-way

    book = session.get(Book, book_id)
    if book is None:
        raise TreeError(f"Book {book_id} not found")
    try:
        meta = _load_yaml(files["book.yaml"], "book.yaml")
    except KeyError as exc:
        raise TreeError("Snapshot has no book.yaml") from exc
    keys = _EntityKeys(session, book.series_id)
    book.start_node_id = None
    session.flush()
    for node in list(session.scalars(select(Node).where(Node.book_id == book_id))):
        refs.drop_node_tree(session, node)
        session.delete(node)
    session.flush()
    refs.drop(session, "beat", [b.id for a in book.acts for b in a.beats])
    refs.drop_placements(session, "act_id", [a.id for a in book.acts])
    for p in list(
        session.scalars(
            select(ArtPlacement).where(
                ArtPlacement.book_id == book_id, ArtPlacement.target_type == "book"
            )
        )
    ):
        refs.drop(session, "placement", [p.id])
        session.delete(p)
    for act in list(book.acts):
        session.delete(act)
    session.flush()
    session.expire(book)
    book.key = _k(meta)
    book.number = meta.get("number")
    book.title = meta["title"]
    book.synopsis = meta.get("synopsis", "")
    book.style_overrides = meta.get("style_overrides", {})
    book.print_setup = meta.get("print_setup", {})
    book.pages = meta.get("pages") or {}
    _import_book(session, book, files, keys)
    session.flush()
    ctx = refs.RefContext(session, book.series_id)
    for node in session.scalars(select(Node).where(Node.book_id == book_id)):
        refs.reindex_node_tree(session, node, ctx)
    for beat in session.scalars(
        select(StoryBeat).join(Act, StoryBeat.act_id == Act.id).where(Act.book_id == book_id)
    ):
        refs.reindex(session, "beat", beat, ctx)
    for p in session.scalars(
        select(ArtPlacement).where(
            ArtPlacement.book_id == book_id, ArtPlacement.target_type.in_(("act", "book"))
        )
    ):
        refs.reindex(session, "placement", p, ctx)


def _node_meta(
    n: Node,
    node_keys: Mapping[str, str],
    item_keys: Mapping[str, str],
    enemy_keys: Mapping[str, str],
    table_keys: Mapping[str, str],
    char_keys: Mapping[str, str],
    lore_keys: Mapping[str, str],
) -> dict[str, Any]:
    ending = (
        _clean({"kind": n.ending_kind, "grade": n.ending_grade, "label": n.ending_label})
        if n.ending_kind
        else None
    )
    return _clean(
        {
            "id": n.id,
            "key": n.key,
            "title": n.title,
            "summary": n.summary,
            "act_entry": n.is_act_entry,
            "act_exit": n.is_act_exit,
            "ending": ending,
            "location": lore_keys.get(n.location_id or ""),
            "characters": sorted(
                char_keys[c.character_id] for c in n.characters if c.character_id in char_keys
            ),
            "canonical_predecessor": node_keys.get(n.canonical_predecessor_id or ""),
            "style_override": n.style_override,
            "section_pin": n.section_pin,
            "on_enter": n.on_enter,
            "items": [
                {"item": item_keys[p.item_id], "qty": p.qty}
                for p in n.items
                if p.item_id in item_keys
            ],
            "shop": (
                _clean(
                    {
                        "enabled": True,
                        "sell_rate": n.shop_sell_rate,
                        "items": [
                            _clean(
                                {"item": item_keys[s.item_id], "price": s.price, "stock": s.stock}
                            )
                            for s in n.shop_items
                            if s.item_id in item_keys
                        ],
                    }
                )
                if n.is_shop
                else None
            ),
            "variants": [
                _clean(
                    {
                        "id": v.id,
                        "label": v.label,
                        "condition": v.condition,
                        "priority": v.priority or None,
                    }
                )
                for v in n.variants
            ],
            "encounters": [
                _clean(
                    {
                        "id": e.id,
                        "label": e.label,
                        "mode": e.mode if e.mode != "fixed" else None,
                        "fight": e.fight if e.fight != "sequential" else None,
                        "table": table_keys.get(e.table_id or ""),
                        "enemies": [
                            {"enemy": enemy_keys[x.enemy_id], "level": x.level, "count": x.count}
                            for x in e.enemies
                            if x.enemy_id in enemy_keys
                        ],
                    }
                )
                for e in n.encounters
            ],
            "choices": [
                _clean(
                    {
                        "id": c.id,
                        "label": c.label,
                        "kind": c.kind if c.kind != "goto" else None,
                        "condition": c.condition,
                        "unmet_display": c.unmet_display if c.unmet_display != "hide" else None,
                        "print_text": c.print_text,
                        "min_tier": c.min_tier,
                        "effects": c.effects,
                        "dice": c.dice,
                        "test": c.test,
                        "encounter": c.encounter_id,
                        "flee_allowed": c.flee_allowed,
                        "outcomes": [
                            {
                                "key": o.key,
                                "target": node_keys.get(o.target_node_id or ""),
                                **(
                                    {"range": [o.range_lo, o.range_hi]}
                                    if o.range_lo is not None or o.range_hi is not None
                                    else {}
                                ),
                            }
                            for o in c.outcomes
                        ],
                    }
                )
                for c in n.choices
            ],
            "layout": _clean({"x": n.x, "y": n.y, "collapsed": n.collapsed})
            or {"x": 0.0, "y": 0.0},
        }
    )


# ── files on disk / zip ─────────────────────────────────────────────────


def write_tree(
    files: Mapping[str, str], root: Path, blobs: Mapping[str, bytes] | None = None
) -> None:
    """Write an export, removing stale managed files (other files are untouched)."""
    root.mkdir(parents=True, exist_ok=True)
    real_root = root.resolve()
    for name in MANAGED:
        target = root / name
        if target.is_symlink():
            raise TreeError(f"{target} is a symlink; refusing to manage it")
        if target.is_file():
            target.unlink()
        elif target.is_dir():
            for p in sorted(target.rglob("*"), reverse=True):
                p.unlink() if p.is_file() else p.rmdir()
            target.rmdir()
    for rel, content in files.items():
        path = root / rel
        if not path.resolve().is_relative_to(real_root):
            raise TreeError(f"Refusing to write outside the export folder: {rel}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    for rel, data in (blobs or {}).items():
        path = root / rel
        if not path.resolve().is_relative_to(real_root):
            raise TreeError(f"Refusing to write outside the export folder: {rel}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _is_blob(rel: str) -> bool:
    parts = rel.split("/")
    return len(parts) == 2 and parts[0] == "assets" and rel.rsplit(".", 1)[-1] in ASSET_EXTS


def read_blobs(root: Path) -> dict[str, bytes]:
    """The image files of an export folder (``assets/<sha256>.<ext>``)."""
    folder = root / "assets"
    if not folder.is_dir():
        return {}
    return {
        f"assets/{p.name}": p.read_bytes()
        for p in sorted(folder.iterdir())
        if p.is_file() and _is_blob(f"assets/{p.name}")
    }


def read_tree(root: Path) -> dict[str, str]:
    if not (root / "series.yaml").is_file():
        raise TreeError(f"{root} has no series.yaml")
    files: dict[str, str] = {}
    for name in MANAGED:
        target = root / name
        paths = (
            [target] if target.is_file() else sorted(target.rglob("*")) if target.is_dir() else []
        )
        for p in paths:
            if p.is_file() and p.suffix in (".yaml", ".md"):
                files[p.relative_to(root).as_posix()] = p.read_text(encoding="utf-8")
    return files


def to_zip(files: Mapping[str, str], blobs: Mapping[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel, content in files.items():
            info = zipfile.ZipInfo(rel, date_time=(2000, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, content)
        for rel, data in sorted((blobs or {}).items()):
            info = zipfile.ZipInfo(rel, date_time=(2000, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED  # images are already compressed
            zf.writestr(info, data)
    return buf.getvalue()


MAX_ZIP_ENTRIES = 50_000
#: Extracted size cap (images included).
MAX_ZIP_BYTES = 1024 * 1024 * 1024


def from_zip(data: bytes) -> dict[str, str]:
    """The text files of an export zip."""
    return from_zip_all(data)[0]


def from_zip_all(data: bytes) -> tuple[dict[str, str], dict[str, bytes]]:
    """(text files, image files) of an export zip."""
    files: dict[str, str] = {}
    blobs: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise TreeError("Too many files in the zip")
        if sum(i.file_size for i in infos) > MAX_ZIP_BYTES:
            raise TreeError("The zip is too large once extracted")
        for info in infos:
            path = PurePosixPath(info.filename)
            if info.is_dir() or path.is_absolute() or ".." in path.parts:
                continue
            if _is_blob(path.as_posix()):
                blobs[path.as_posix()] = zf.read(info)
            else:
                files[path.as_posix()] = zf.read(info).decode("utf-8")
    return files, blobs


# ── import ──────────────────────────────────────────────────────────────


#: Checks and stores an import's image (sha256, ext, bytes or None when the archive has no
#: file) and returns its real (mime, width, height), or None if no file exists for it.
BlobWriter = Callable[[str, str, bytes | None], tuple[str, int, int] | None]


_UUID_RE = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
    re.IGNORECASE,
)


def rekey_files(files: Mapping[str, str]) -> dict[str, str]:
    """Replace every UUID across an exported tree with fresh unique IDs, preserving links."""
    mapping: dict[str, str] = {}

    def _sub(match: re.Match[str]) -> str:
        old = match.group(0).lower()
        new = mapping.get(old)
        if new is None:
            new = new_id()
            mapping[old] = new
        return new

    return {rel: _UUID_RE.sub(_sub, content) for rel, content in files.items()}


def import_series(
    session: Session,
    files: Mapping[str, str],
    *,
    replace: bool = False,
    blobs: Mapping[str, bytes] | None = None,
    write_blob: BlobWriter | None = None,
    owner_id: str | None = None,
    rekey: bool = False,
) -> Series:
    """Create a series from an export (see ``_import_series``); malformed files raise TreeError."""
    try:
        effective = rekey_files(files) if rekey else files
        return _import_series(
            session,
            effective,
            replace=replace,
            blobs=blobs,
            write_blob=write_blob,
            owner_id=owner_id,
        )
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        if isinstance(exc, TreeError):
            raise
        raise TreeError(f"Malformed export: {type(exc).__name__}: {exc}") from exc


def _import_series(
    session: Session,
    files: Mapping[str, str],
    *,
    replace: bool = False,
    blobs: Mapping[str, bytes] | None = None,
    write_blob: BlobWriter | None = None,
    owner_id: str | None = None,
) -> Series:
    """Create a series from an export. With ``replace``, an existing series with
    the same id is deleted first. The RefIndex is rebuilt afterwards."""
    from gamebook.services import refs  # local import: export ← services is one-way

    if "series.yaml" not in files:
        raise TreeError("Missing series.yaml")
    meta = _load_yaml(files["series.yaml"], "series.yaml")
    if meta.get("format") != FORMAT:
        raise TreeError("series.yaml is not a gamebook tree export")
    if int(meta.get("version", 0)) > VERSION:
        raise TreeError(f"Export version {meta['version']} is newer than this app supports")

    existing = session.get(Series, meta["id"])
    if existing is not None:
        if existing.owner_id != owner_id:
            # Another user owns this exact UUID (e.g. importing a shared export zip):
            # transparently assign fresh IDs for the importing user.
            files = rekey_files(files)
            meta = _load_yaml(files["series.yaml"], "series.yaml")
            existing = None
        else:
            if not replace:
                raise TreeError(f"Series {meta['key']!r} already exists (use replace)")
            from gamebook.services.series import delete_series

            delete_series(session, existing.id)
    clash = session.scalar(
        select(Series).where(Series.owner_id == owner_id, Series.key == meta["key"])
    )
    if clash is not None:
        raise TreeError(f"Another series already uses the key {meta['key']!r}")

    series = Series(
        id=meta["id"],
        owner_id=owner_id,
        key=_k(meta),
        title=meta["title"],
        description=meta.get("description", ""),
        style=meta.get("style", {}),
    )
    session.add(series)
    session.flush()

    # Group files by book directory.
    book_dirs: dict[str, dict[str, str]] = {}
    series_files: dict[str, str] = {}
    for rel, content in files.items():
        parts = rel.split("/")
        if parts[0] == "books" and len(parts) > 2:
            book_dirs.setdefault(parts[1], {})["/".join(parts[2:])] = content
        elif parts[0] != "books":
            series_files[rel] = content

    for rel, content in _under(series_files, "rules"):
        data = _load_yaml(content, rel)
        session.add(
            RuleSystem(
                id=data["id"],
                series_id=series.id,
                key=_k(data),
                name=data["name"],
                is_active=bool(data.get("is_active", False)),
                definition=data["definition"],
            )
        )

    books: list[tuple[Book, dict[str, str]]] = []
    for dirname in sorted(book_dirs):
        bfiles = book_dirs[dirname]
        if "book.yaml" not in bfiles:
            raise TreeError(f"books/{dirname} has no book.yaml")
        data = _load_yaml(bfiles["book.yaml"], f"books/{dirname}/book.yaml")
        book = Book(
            id=data["id"],
            series_id=series.id,
            key=_k(data),
            number=data.get("number"),
            title=data["title"],
            synopsis=data.get("synopsis", ""),
            style_overrides=data.get("style_overrides", {}),
            print_setup=data.get("print_setup", {}),
            pages=data.get("pages") or {},
            print_seed=int(data.get("print_seed", 1)),
            print_numbers={str(k): int(v) for k, v in (data.get("print_numbers") or {}).items()},
        )
        session.add(book)
        books.append((book, bfiles))
    session.flush()

    _import_assets(session, series.id, files.get("assets.yaml"), blobs or {}, write_blob)
    session.flush()

    # Lore (any scope) first — enemies may link to it — then other entities.
    entity_art: list[tuple[str, str, str | None, list[dict[str, Any]]]] = []
    _import_lore(session, series.id, None, series_files, "", entity_art)
    for book, bfiles in books:
        _import_lore(session, series.id, book.id, bfiles, f"books/{book.key}/", entity_art)
    session.flush()
    _import_entities(session, series.id, None, series_files, "", entity_art)
    for book, bfiles in books:
        _import_entities(session, series.id, book.id, bfiles, f"books/{book.key}/", entity_art)
    session.flush()
    for kind, entity_id, book_id, rows in entity_art:
        _art_load(
            session,
            rows,
            series_id=series.id,
            target_type=kind,
            target_id=entity_id,
            book_id=book_id,
        )

    keys = _EntityKeys(session, series.id)
    for book, bfiles in books:
        _import_book(session, book, bfiles, keys)
    session.flush()
    _import_maps(session, series.id, None, series_files, "")
    for book, bfiles in books:
        _import_maps(session, series.id, book.id, bfiles, f"books/{book.key}/")
        _import_appendices(session, book.id, bfiles.get("appendices.yaml"))
    session.flush()
    refs.rebuild_series(session, series.id)
    return series


def _import_assets(
    session: Session,
    series_id: str,
    text: str | None,
    blobs: Mapping[str, bytes],
    write_blob: BlobWriter | None,
) -> None:
    """Library rows from ``assets.yaml``. The file's type and size come from the image
    itself, never the YAML; an entry with no image (in the archive or the store) is
    skipped, so its placements import as placeholders."""
    if not text:
        return
    seen: set[str] = set()
    for d in _load_yaml(text, "assets.yaml").get("assets", []):
        sha, ext = str(d.get("sha256", "")), str(d.get("ext", ""))
        if ext not in ASSET_EXTS or not _HEX64.fullmatch(sha):
            raise TreeError(f"assets.yaml: bad asset {d.get('filename')!r}")
        if sha in seen:
            raise TreeError(f"assets.yaml lists {sha} twice")
        seen.add(sha)
        blob = blobs.get(f"assets/{sha}.{ext}")
        if blob is not None and hashlib.sha256(blob).hexdigest() != sha:
            raise TreeError(f"assets/{sha}.{ext} doesn't match its hash")
        info = write_blob(sha, ext, blob) if write_blob is not None else None
        if info is None:
            continue
        mime, width, height = info
        session.add(
            Asset(
                id=d["id"],
                series_id=series_id,
                sha256=sha,
                ext=ext,
                mime=mime,
                filename=str(d.get("filename") or f"{sha[:12]}.{ext}")[:255],
                width_px=width,
                height_px=height,
                bytes=len(blob) if blob is not None else int(d.get("bytes", 0)),
                alt_text=d.get("alt_text", ""),
                caption=d.get("caption", ""),
                credit=d.get("credit", ""),
                licence=d.get("licence", ""),
                tags=d.get("tags", []),
            )
        )


def _import_maps(
    session: Session, series_id: str, book_id: str | None, files: Mapping[str, str], where: str
) -> None:
    for rel, content in _under(files, "maps"):
        d = _load_yaml(content, where + rel)
        asset = d.get("asset")
        session.add(
            Map(
                id=d["id"],
                series_id=series_id,
                book_id=book_id,
                key=_k(d),
                title=d["title"],
                asset_id=asset if asset and session.get(Asset, asset) else None,
                markers=d.get("markers", []),
            )
        )


def _import_appendices(session: Session, book_id: str, text: str | None) -> None:
    if not text:
        return
    for i, d in enumerate(_load_yaml(text, "appendices.yaml").get("appendices", [])):
        session.add(
            Appendix(
                id=d["id"],
                book_id=book_id,
                kind=d["kind"],
                title=d.get("title", d["kind"].title()),
                position=i + 1,
                enabled=not d.get("disabled", False),
                options=d.get("options", {}),
            )
        )


def _under(files: Mapping[str, str], folder: str) -> list[tuple[str, str]]:
    return sorted((k, v) for k, v in files.items() if k.startswith(f"{folder}/"))


class _EntityKeys:
    def __init__(self, session: Session, series_id: str) -> None:
        def keys(model: type[Any]) -> dict[str, str]:
            return dict(
                session.execute(
                    select(model.key, model.id).where(model.series_id == series_id)
                ).all()
            )

        self.item = keys(Item)
        self.enemy = keys(Enemy)
        self.table = keys(RandomTable)
        self.character = keys(Character)
        self.lore = keys(LoreEntry)

    @staticmethod
    def required(table: Mapping[str, str], key: str, where: str) -> str:
        if key not in table:
            raise TreeError(f"{where}: unknown key {key!r}")
        return table[key]

    @staticmethod
    def get(table: Mapping[str, str], key: str | None, where: str) -> str | None:
        if key is None:
            return None
        if key not in table:
            raise TreeError(f"{where}: unknown key {key!r}")
        return table[key]


LORE_TYPES = frozenset({"location", "faction", "history", "glossary", "other"})


def _k(data: Mapping[str, Any]) -> str:
    """A validated key from imported data (keys end up in file paths on export)."""
    key = data.get("key")
    if not isinstance(key, str) or (problem := key_problem(key)) is not None:
        raise TreeError(f"Invalid key {key!r}: {problem if isinstance(key, str) else 'missing'}")
    return key


#: (target type, entity id, book id, placement rows) gathered while importing entities.
_EntityArt = list[tuple[str, str, str | None, list[dict[str, Any]]]]


def _import_lore(
    session: Session,
    series_id: str,
    book_id: str | None,
    files: Mapping[str, str],
    where: str,
    art: _EntityArt,
) -> None:
    for rel, content in _under(files, "lore"):
        meta, body = _parse_front_matter(content, where + rel)
        lore_type = rel.split("/")[1]
        if lore_type not in LORE_TYPES:
            raise TreeError(f"{where}{rel}: unknown lore type {lore_type!r}")
        session.add(
            LoreEntry(
                id=meta["id"],
                series_id=series_id,
                book_id=book_id,
                key=_k(meta),
                name=meta["name"],
                type=lore_type,
                body=body,
                fields=meta.get("fields", {}),
            )
        )
        art.append(("lore", meta["id"], book_id, meta.get("art", [])))


def _import_entities(
    session: Session,
    series_id: str,
    book_id: str | None,
    files: Mapping[str, str],
    where: str,
    art: _EntityArt,
) -> None:
    all_lore = dict(
        session.execute(
            select(LoreEntry.key, LoreEntry.id).where(LoreEntry.series_id == series_id)
        ).all()
    )
    for rel, content in _under(files, "enemies"):
        d = _load_yaml(content, where + rel)
        session.add(
            Enemy(
                id=d["id"],
                series_id=series_id,
                book_id=book_id,
                key=_k(d),
                name=d["name"],
                description=d.get("description", ""),
                tags=d.get("tags", []),
                default_level=d.get("default_level", 1),
                stat_formulas=d.get("stat_formulas", {}),
                abilities=d.get("abilities", []),
                loot=d.get("loot", []),
                lore_entry_id=_EntityKeys.get(all_lore, d.get("lore"), where + rel),
            )
        )
        art.append(("enemy", d["id"], book_id, d.get("art", [])))
    for rel, content in _under(files, "items"):
        d = _load_yaml(content, where + rel)
        session.add(
            Item(
                id=d["id"],
                series_id=series_id,
                book_id=book_id,
                key=_k(d),
                name=d["name"],
                description=d.get("description", ""),
                category=d.get("category", "treasure"),
                slot=d.get("slot"),
                stackable=d.get("stackable", False),
                max_stack=d.get("max_stack"),
                value=d.get("value", 0),
                uses=d.get("uses"),
                modifiers=d.get("modifiers", []),
                use_effects=d.get("use_effects", []),
            )
        )
        art.append(("item", d["id"], book_id, d.get("art", [])))
    for rel, content in _under(files, "tables"):
        d = _load_yaml(content, where + rel)
        session.add(
            RandomTable(
                id=d["id"],
                series_id=series_id,
                book_id=book_id,
                key=_k(d),
                name=d["name"],
                description=d.get("description", ""),
                dice=d.get("dice", "1d6"),
                entries=d.get("entries", []),
            )
        )
    for rel, content in _under(files, "characters"):
        meta, body = _parse_front_matter(content, where + rel)
        session.add(
            Character(
                id=meta["id"],
                series_id=series_id,
                book_id=book_id,
                key=_k(meta),
                name=meta["name"],
                role=meta.get("role", ""),
                appearance=meta.get("appearance", ""),
                voice=meta.get("voice", ""),
                motivations=meta.get("motivations", ""),
                secrets=meta.get("secrets", ""),
                notes=body,
                relationships=meta.get("relationships", []),
            )
        )
        art.append(("character", meta["id"], book_id, meta.get("art", [])))


def _import_book(session: Session, book: Book, files: Mapping[str, str], keys: _EntityKeys) -> None:
    act_files = sorted(k for k in files if k.startswith("acts/") and k.endswith("/act.yaml"))
    node_metas: list[tuple[str, dict[str, Any], str, str]] = []  # (act id, meta, body, path)
    act_art: list[tuple[str, list[dict[str, Any]]]] = []
    beat_data: list[tuple[str, list[dict[str, Any]], str]] = []  # (act id, beats, path)
    for position, act_rel in enumerate(act_files):
        d = _load_yaml(files[act_rel], act_rel)
        act = Act(
            id=d["id"],
            book_id=book.id,
            key=_k(d),
            position=position,
            title=d["title"],
            color=d.get("color"),
            summary=d.get("summary", ""),
        )
        session.add(act)
        beat_data.append((act.id, d.get("beats", []), act_rel))
        act_art.append((act.id, d.get("art", [])))
        act_dir = act_rel.rsplit("/", 1)[0]
        for rel in sorted(k for k in files if k.startswith(f"{act_dir}/nodes/")):
            meta, body = _parse_front_matter(files[rel], rel)
            node_metas.append((act.id, meta, body, rel))
    session.flush()

    node_ids = {meta["key"]: meta["id"] for _, meta, _, _ in node_metas}

    def node_ref(key: str | None, where: str) -> str | None:
        return _EntityKeys.get(node_ids, key, where)

    for act_id, meta, body, rel in node_metas:
        ending = meta.get("ending") or {}
        layout = meta.get("layout") or {}
        shop = meta.get("shop")
        node = Node(
            id=meta["id"],
            book_id=book.id,
            act_id=act_id,
            key=_k(meta),
            title=meta["title"],
            beat_notes=body,
            summary=meta.get("summary", ""),
            is_act_entry=meta.get("act_entry", False),
            is_act_exit=meta.get("act_exit", False),
            ending_kind=ending.get("kind"),
            ending_grade=ending.get("grade"),
            ending_label=ending.get("label", ""),
            location_id=_EntityKeys.get(keys.lore, meta.get("location"), rel),
            style_override=meta.get("style_override", {}),
            section_pin=meta.get("section_pin"),
            on_enter=meta.get("on_enter", []),
            is_shop=shop is not None,
            shop_sell_rate=(shop or {}).get("sell_rate"),
            x=float(layout.get("x", 0.0)),
            y=float(layout.get("y", 0.0)),
            collapsed=layout.get("collapsed", False),
        )
        node.characters = [
            NodeCharacter(character_id=_EntityKeys.required(keys.character, k, rel))
            for k in meta.get("characters", [])
        ]
        node.items = [
            NodeItem(
                item_id=_EntityKeys.required(keys.item, p["item"], rel),
                qty=p.get("qty", 1),
                position=i,
            )
            for i, p in enumerate(meta.get("items", []))
        ]
        node.shop_items = [
            ShopItem(
                item_id=_EntityKeys.required(keys.item, s["item"], rel),
                price=s.get("price", 0),
                stock=s.get("stock"),
                position=i,
            )
            for i, s in enumerate((shop or {}).get("items", []))
        ]
        node.variants = [
            TextVariant(
                id=v["id"],
                label=v.get("label", "Default"),
                condition=v.get("condition"),
                priority=v.get("priority", 0),
                position=i,
            )
            for i, v in enumerate(meta.get("variants", []))
        ]
        node.encounters = [
            Encounter(
                id=e["id"],
                label=e.get("label", ""),
                mode=e.get("mode", "fixed"),
                fight=e.get("fight", "sequential"),
                table_id=_EntityKeys.get(keys.table, e.get("table"), rel),
                position=i,
                enemies=[
                    EncounterEnemy(
                        enemy_id=_EntityKeys.required(keys.enemy, x["enemy"], rel),
                        level=x.get("level", 1),
                        count=x.get("count", 1),
                        position=j,
                    )
                    for j, x in enumerate(e.get("enemies", []))
                ],
            )
            for i, e in enumerate(meta.get("encounters", []))
        ]
        session.add(node)
    session.flush()

    for _act_id, meta, _body, rel in node_metas:
        for i, c in enumerate(meta.get("choices", [])):
            choice = Choice(
                id=c["id"],
                node_id=meta["id"],
                position=i,
                label=c.get("label", ""),
                kind=c.get("kind", "goto"),
                condition=c.get("condition"),
                unmet_display=c.get("unmet_display", "hide"),
                print_text=c.get("print_text"),
                min_tier=c.get("min_tier"),
                effects=c.get("effects", []),
                dice=c.get("dice"),
                test=c.get("test"),
                encounter_id=c.get("encounter"),
                flee_allowed=c.get("flee_allowed", False),
            )
            choice.outcomes = [
                ChoiceOutcome(
                    key=o.get("key", "default"),
                    position=j,
                    target_node_id=node_ref(o.get("target"), rel),
                    range_lo=(o.get("range") or [None, None])[0],
                    range_hi=(o.get("range") or [None, None])[1],
                )
                for j, o in enumerate(c.get("outcomes", []))
            ]
            session.add(choice)
        stored = session.get(Node, meta["id"])
        assert stored is not None
        stored.canonical_predecessor_id = node_ref(meta.get("canonical_predecessor"), rel)
        variant_ids = {v.id for v in stored.variants}
        for p in meta.get("prose", []):
            if p.get("variant") not in variant_ids:
                raise TreeError(f"{rel}: prose for unknown variant {p.get('variant')!r}")
            session.add(
                ProseVersion(
                    book_id=book.id,
                    node_id=stored.id,
                    variant_id=p["variant"],
                    text=p.get("text", ""),
                    summary=p.get("summary", ""),
                    inputs_hash=p.get("inputs_hash", ""),
                    status="approved",
                    source="human",
                    approved_at=utcnow(),
                )
            )
    for act_id, beats, rel in beat_data:
        for i, bt in enumerate(beats):
            beat = StoryBeat(
                id=bt["id"],
                act_id=act_id,
                position=i,
                title=bt.get("title", ""),
                description=bt.get("description", ""),
            )
            beat.links = [
                BeatNode(node_id=nid, position=j)
                for j, key in enumerate(bt.get("nodes", []))
                if (nid := node_ref(key, rel)) is not None
            ]
            session.add(beat)
    book_meta = _load_yaml(files["book.yaml"], "book.yaml")
    book.start_node_id = node_ref(book_meta.get("start"), "book.yaml")
    session.flush()
    art = {"series_id": book.series_id, "book_id": book.id}
    _art_load(session, book_meta.get("art"), target_type="book", target_id=book.id, **art)
    for act_id, rows in act_art:
        _art_load(session, rows, target_type="act", target_id=act_id, **art)
    for _act_id, meta, _body, _rel in node_metas:
        _art_load(session, meta.get("art"), target_type="node", target_id=meta["id"], **art)
