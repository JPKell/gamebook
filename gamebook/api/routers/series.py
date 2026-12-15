"""Series, rule systems, codewords and where-used."""

from typing import Literal

from fastapi import APIRouter, Query, Request, Response, status
from sqlalchemy.orm import Session

from gamebook.api.deps import DatabaseDep, SettingsDep
from gamebook.core.keys import key_problem
from gamebook.db.models import RuleSystem, Series
from gamebook.schemas.analysis import FlagUsage, RefOut, WhereUsed
from gamebook.schemas.common import In, Key
from gamebook.schemas.series import (
    RuleSystemCreate,
    RuleSystemOut,
    RuleSystemUpdate,
    SeriesCreate,
    SeriesOut,
    SeriesSummary,
    SeriesUpdate,
)
from gamebook.services import refs, transfer
from gamebook.services import series as svc
from gamebook.services.assets import Store, collect_quietly
from gamebook.services.common import require
from gamebook.services.errors import InvalidError

router = APIRouter(tags=["series"])


@router.get("/series", response_model=list[SeriesSummary])
async def list_series(db: DatabaseDep) -> list[SeriesSummary]:
    return await db.run(lambda s: [SeriesSummary.model_validate(x) for x in svc.list_series(s)])


@router.post("/series", response_model=SeriesOut, status_code=status.HTTP_201_CREATED)
async def create_series(data: SeriesCreate, db: DatabaseDep) -> SeriesOut:
    return await db.run(lambda s: SeriesOut.model_validate(svc.create_series(s, data)))


@router.get("/series/{series_id}", response_model=SeriesOut)
async def get_series(series_id: str, db: DatabaseDep) -> SeriesOut:
    return await db.run(lambda s: SeriesOut.model_validate(require(s, Series, series_id)))


@router.patch("/series/{series_id}", response_model=SeriesOut)
async def update_series(series_id: str, data: SeriesUpdate, db: DatabaseDep) -> SeriesOut:
    return await db.run(lambda s: SeriesOut.model_validate(svc.update_series(s, series_id, data)))


@router.delete("/series/{series_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_series(series_id: str, db: DatabaseDep, settings: SettingsDep) -> None:
    await db.run(lambda s: svc.delete_series(s, series_id))
    store = Store(settings.data_dir / "assets")
    await db.run(lambda s: collect_quietly(s, settings.data_dir, store))


# ── rule systems ─────────────────────────────────────────────────────────


@router.get("/series/{series_id}/rule-systems", response_model=list[RuleSystemOut])
async def list_rule_systems(series_id: str, db: DatabaseDep) -> list[RuleSystemOut]:
    return await db.run(lambda s: [RuleSystemOut.model_validate(r) for r in svc.list_rule_systems(s, series_id)])


@router.post(
    "/series/{series_id}/rule-systems",
    response_model=RuleSystemOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_rule_system(series_id: str, data: RuleSystemCreate, db: DatabaseDep) -> RuleSystemOut:
    return await db.run(lambda s: RuleSystemOut.model_validate(svc.create_rule_system(s, series_id, data)))


@router.get("/rule-systems/{rule_system_id}", response_model=RuleSystemOut)
async def get_rule_system(rule_system_id: str, db: DatabaseDep) -> RuleSystemOut:
    return await db.run(lambda s: RuleSystemOut.model_validate(require(s, RuleSystem, rule_system_id)))


@router.patch("/rule-systems/{rule_system_id}", response_model=RuleSystemOut)
async def update_rule_system(rule_system_id: str, data: RuleSystemUpdate, db: DatabaseDep) -> RuleSystemOut:
    return await db.run(lambda s: RuleSystemOut.model_validate(svc.update_rule_system(s, rule_system_id, data)))


@router.delete("/rule-systems/{rule_system_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule_system(rule_system_id: str, db: DatabaseDep) -> None:
    await db.run(lambda s: svc.delete_rule_system(s, rule_system_id))


# ── references ───────────────────────────────────────────────────────────

TargetType = Literal["item", "enemy", "table", "character", "lore", "node", "flag", "skill", "class", "stat", "tier"]


@router.get("/series/{series_id}/where-used", response_model=WhereUsed)
async def where_used(
    series_id: str,
    db: DatabaseDep,
    target_type: TargetType = Query(),
    key: str = Query(),
) -> WhereUsed:
    def _run(session: Session) -> WhereUsed:
        require(session, Series, series_id)
        rows = refs.where_used_detailed(session, series_id, target_type, key)
        labels = refs.source_labels(session, ((r.source_type, r.source_id) for r, _, _ in rows))
        out = WhereUsed(
            target_type=target_type,
            target_key=key,
            refs=[
                RefOut(
                    source_type=r.source_type,
                    source_id=r.source_id,
                    book_id=r.book_id,
                    node_id=r.node_id,
                    node_title=node_title,
                    book_title=book_title,
                    source_label=labels.get((r.source_type, r.source_id)),
                    role=r.role,
                    field=r.field,
                    qty=r.qty,
                )
                for r, node_title, book_title in rows
            ],
        )
        if target_type == "item":
            counts = [refs.supply(r.role, r.qty) for r, _, _ in rows]
            out.total_qty = sum(n for n in counts if n is not None)
            out.unlimited = any(n is None for n in counts)
        return out

    return await db.run(_run)


class ItemTotal(In):
    total: int
    uses: int
    unlimited: bool = False


@router.get("/series/{series_id}/item-totals", response_model=dict[str, ItemTotal])
async def get_item_totals(series_id: str, db: DatabaseDep) -> dict[str, ItemTotal]:
    """Per item key: copies in the game (placed, given, sold, dropped) and references."""

    def _run(session: Session) -> dict[str, ItemTotal]:
        require(session, Series, series_id)
        return {k: ItemTotal(**v) for k, v in refs.item_totals(session, series_id).items()}

    return await db.run(_run)


@router.get("/series/{series_id}/flags", response_model=list[FlagUsage])
async def list_flags(series_id: str, db: DatabaseDep) -> list[FlagUsage]:
    def _run(session: Session) -> list[FlagUsage]:
        require(session, Series, series_id)
        return [
            FlagUsage(flag=f, set_count=c["set"], cleared_count=c["cleared"], tested_count=c["tested"])
            for f, c in refs.flag_usage(session, series_id).items()
        ]

    return await db.run(_run)


class FlagRename(In):
    old: Key
    new: Key


class RenameResult(In):
    changed: int


@router.post("/series/{series_id}/flags/rename", response_model=RenameResult)
async def rename_flag(series_id: str, data: FlagRename, db: DatabaseDep) -> RenameResult:
    def _run(session: Session) -> RenameResult:
        require(session, Series, series_id)
        problem = key_problem(data.new)
        if problem:
            raise InvalidError(problem, field="new")
        return RenameResult(changed=refs.rename_key(session, series_id, "flag", data.old, data.new))

    return await db.run(_run)


@router.post("/series/{series_id}/reindex", status_code=status.HTTP_204_NO_CONTENT)
async def reindex_series(series_id: str, db: DatabaseDep) -> None:
    """Rebuild the reference index from scratch (maintenance)."""

    def _run(session: Session) -> None:
        require(session, Series, series_id)
        refs.rebuild_series(session, series_id)

    await db.run(_run)


# ── export / import ──────────────────────────────────────────────────────


@router.get(
    "/series/{series_id}/export.zip",
    response_class=Response,
    responses={200: {"content": {"application/zip": {}}}},
)
async def export_series(series_id: str, db: DatabaseDep, settings: SettingsDep) -> Response:
    """Download the series as a git-friendly tree of YAML/Markdown files (plus its images)."""
    store = Store(settings.data_dir / "assets")
    filename, data = await db.run(lambda s: transfer.export_zip(s, store, series_id))
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/import",
    response_model=SeriesOut,
    status_code=status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def import_series(
    request: Request,
    settings: SettingsDep,
    db: DatabaseDep,
    replace: bool = Query(default=False),
) -> SeriesOut:
    """Import a series from an export zip (request body is the zip file)."""
    body = await request.body()
    store = Store(settings.data_dir / "assets")
    out = await db.run(lambda s: SeriesOut.model_validate(transfer.import_zip(s, store, body, replace=replace)))
    if replace:
        await db.run(lambda s: collect_quietly(s, settings.data_dir, store))
    return out
