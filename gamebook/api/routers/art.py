"""The asset library, art placements, page setup, maps, appendices and the shot list."""

from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.settings import Settings
from gamebook.api.deps import DatabaseDep, SettingsDep
from gamebook.core.art import PageSetup
from gamebook.core.layout import DEFAULT_STYLES, ROLES
from gamebook.db.models import Asset, Map, Series
from gamebook.schemas.art import (
    AppendixIn,
    AppendixOut,
    AppendixUpdate,
    ArtPlacementIn,
    ArtPlacementOut,
    ArtPlacementUpdate,
    AssetOut,
    AssetUpdate,
    AssetUploadOut,
    AssetUse,
    CodexIn,
    MapIn,
    MapOut,
    MapUpdate,
    PageSetupOut,
    RenderOut,
    RoleOut,
    ShotRow,
)
from gamebook.schemas.common import Out, Reorder
from gamebook.services import appendix, art, assets
from gamebook.services.common import require
from gamebook.services.errors import InvalidError

router = APIRouter(tags=["art"])


def _store(settings: Settings) -> assets.Store:
    return assets.Store(settings.data_dir / "assets")


# ── assets ────────────────────────────────────────────────────────────────


@router.get("/series/{series_id}/assets", response_model=list[AssetOut])
async def list_assets(series_id: str, db: DatabaseDep) -> list[Any]:
    def _run(session: Session) -> list[Any]:
        counts = assets.use_counts(session, series_id)
        return [assets.asset_out(a, counts.get(a.id, 0)) for a in assets.list_assets(session, series_id)]

    return await db.run(_run)


async def _read_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > assets.MAX_BYTES:
        raise InvalidError(f"Images are limited to {assets.MAX_BYTES // (1024 * 1024)} MB")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > assets.MAX_BYTES:
            raise InvalidError(f"Images are limited to {assets.MAX_BYTES // (1024 * 1024)} MB")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post(
    "/series/{series_id}/assets",
    response_model=AssetUploadOut,
    status_code=status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "image/png": {"schema": {"type": "string", "format": "binary"}},
                "image/jpeg": {"schema": {"type": "string", "format": "binary"}},
                "image/webp": {"schema": {"type": "string", "format": "binary"}},
            },
        }
    },
)
async def upload_asset(
    series_id: str,
    request: Request,
    db: DatabaseDep,
    settings: SettingsDep,
    response: Response,
    filename: str = Query(default="image", max_length=255),
) -> Any:
    """Upload an image as the raw request body. The same image twice returns the existing
    asset (200)."""
    data = await _read_body(request)
    store = _store(settings)

    def _run(session: Session) -> tuple[dict[str, Any], bool]:
        asset, created = assets.upload(session, store, series_id, filename, data)
        return {**assets.asset_out(asset), "created": created}, created

    out, created = await db.run(_run)
    if not created:
        response.status_code = status.HTTP_200_OK
    return out


@router.get("/assets/{asset_id}", response_model=AssetOut)
async def get_asset(asset_id: str, db: DatabaseDep) -> Any:
    def _run(session: Session) -> Any:
        a = require(session, Asset, asset_id)
        return assets.asset_out(a, assets.use_counts(session, a.series_id).get(a.id, 0))

    return await db.run(_run)


@router.patch("/assets/{asset_id}", response_model=AssetOut)
async def update_asset(asset_id: str, data: AssetUpdate, db: DatabaseDep) -> Any:
    def _run(session: Session) -> Any:
        a = assets.update(session, asset_id, data)
        return assets.asset_out(a, assets.use_counts(session, a.series_id).get(a.id, 0))

    return await db.run(_run)


@router.delete("/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_asset(
    asset_id: str,
    db: DatabaseDep,
    settings: SettingsDep,
    force: bool = Query(default=False),
) -> Response:
    store = _store(settings)
    await db.run(lambda s: assets.delete(s, store, asset_id, force=force))
    await db.run(lambda s: assets.collect_quietly(s, settings.data_dir, store))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/assets/{asset_id}/where-used", response_model=list[AssetUse])
async def asset_where_used(asset_id: str, db: DatabaseDep) -> list[AssetUse]:
    return await db.run(lambda s: assets.where_used(s, asset_id))


async def _file(db: DatabaseDep, settings: Settings, asset_id: str, thumb: bool) -> FileResponse:
    store = _store(settings)
    path, mime = await db.run(lambda s: assets.file_for(s, store, asset_id, thumb=thumb))
    if not path.exists():
        raise InvalidError("The image file is missing from the asset store")
    return FileResponse(
        path,
        media_type=mime,
        headers={
            "Cache-Control": "private, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/assets/{asset_id}/file", response_class=FileResponse)
async def asset_file(asset_id: str, db: DatabaseDep, settings: SettingsDep) -> FileResponse:
    return await _file(db, settings, asset_id, thumb=False)


@router.get("/assets/{asset_id}/thumb", response_class=FileResponse)
async def asset_thumb(asset_id: str, db: DatabaseDep, settings: SettingsDep) -> FileResponse:
    return await _file(db, settings, asset_id, thumb=True)


class GcOut(Out):
    removed: int


@router.post("/assets/gc", response_model=GcOut)
async def collect_asset_garbage(db: DatabaseDep, settings: SettingsDep) -> GcOut:
    """Remove image files no asset (live or in a checkpoint) refers to."""
    store = _store(settings)
    removed = await db.run(lambda s: assets.collect_garbage(s, settings.data_dir, store))
    return GcOut(removed=removed)


# ── placements ────────────────────────────────────────────────────────────


@router.get("/placements", response_model=list[ArtPlacementOut])
async def list_placements(
    db: DatabaseDep,
    series_id: str | None = None,
    book_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
) -> list[Any]:
    if not (series_id or book_id or target_id):
        raise InvalidError("Filter by series_id, book_id or target")
    if target_id and not target_type:
        raise InvalidError("target_id needs target_type", field="target_type")
    if target_type and target_type not in art.TARGET_MODELS:
        raise InvalidError(f"Unknown target type {target_type!r}", field="target_type")
    return await db.run(
        lambda s: art.list_placements(
            s,
            series_id=series_id,
            book_id=book_id,
            target_type=target_type,
            target_id=target_id,
        )
    )


@router.post("/placements", response_model=ArtPlacementOut, status_code=status.HTTP_201_CREATED)
async def create_placement(data: ArtPlacementIn, db: DatabaseDep) -> Any:
    return await db.run(lambda s: art.placement_out(s, art.create_placement(s, data)))


@router.patch("/placements/{placement_id}", response_model=ArtPlacementOut)
async def update_placement(placement_id: str, data: ArtPlacementUpdate, db: DatabaseDep) -> Any:
    return await db.run(lambda s: art.placement_out(s, art.update_placement(s, placement_id, data)))


@router.delete("/placements/{placement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_placement(placement_id: str, db: DatabaseDep) -> Response:
    await db.run(lambda s: art.delete_placement(s, placement_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/placements/reorder", response_model=list[ArtPlacementOut])
async def reorder_placements(data: Reorder, db: DatabaseDep) -> list[Any]:
    return await db.run(lambda s: [art.placement_out(s, p) for p in art.reorder_placements(s, data.ids)])


@router.get("/series/{series_id}/shot-list", response_model=list[ShotRow])
async def shot_list(
    series_id: str,
    db: DatabaseDep,
    status_: str | None = Query(default=None, alias="status"),
    book_id: str | None = None,
    format_: Literal["json", "csv", "md"] = Query(default="json", alias="format"),
) -> Any:
    """Every placement with its brief, status and printed size; CSV or Markdown for illustrators."""

    def _run(session: Session) -> tuple[list[Any], str, str]:
        rows = art.shot_list(session, series_id, status=status_, book_id=book_id)
        if format_ == "json":
            return rows, "", ""
        series = require(session, Series, series_id)
        return rows, series.title, series.key

    rows, title, key = await db.run(_run)
    if format_ == "json":
        return rows
    if format_ == "csv":
        body, media, ext = art.shot_list_csv(rows), "text/csv", "csv"
    else:
        body, media, ext = art.shot_list_markdown(title, rows), "text/markdown", "md"
    return Response(
        body,
        media_type=f"{media}; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{key}-shot-list.{ext}"'},
    )


# ── page setup ────────────────────────────────────────────────────────────


def _setup_out(p: PageSetup) -> PageSetupOut:
    return PageSetupOut(
        **p.model_dump(),
        text_width=round(p.text_width_mm, 1),
        text_height=round(p.text_height_mm, 1),
        roles=[
            RoleOut(key=k, label=label, description=d, default=DEFAULT_STYLES[k]) for k, (label, d) in ROLES.items()
        ],
    )


@router.get("/books/{book_id}/page-setup", response_model=PageSetupOut)
async def get_page_setup(book_id: str, db: DatabaseDep) -> PageSetupOut:
    return await db.run(lambda s: _setup_out(art.get_page_setup(s, book_id)))


@router.put("/books/{book_id}/page-setup", response_model=PageSetupOut)
async def save_page_setup(book_id: str, data: PageSetup, db: DatabaseDep) -> PageSetupOut:
    return await db.run(lambda s: _setup_out(art.save_page_setup(s, book_id, data)))


# ── maps ──────────────────────────────────────────────────────────────────


@router.get("/series/{series_id}/maps", response_model=list[MapOut])
async def list_maps(series_id: str, db: DatabaseDep, book_id: str | None = None) -> list[Any]:
    return await db.run(lambda s: [art.map_out(s, m) for m in art.list_maps(s, series_id, book_id)])


@router.post("/series/{series_id}/maps", response_model=MapOut, status_code=status.HTTP_201_CREATED)
async def create_map(series_id: str, data: MapIn, db: DatabaseDep) -> Any:
    return await db.run(lambda s: art.map_out(s, art.create_map(s, series_id, data)))


@router.get("/maps/{map_id}", response_model=MapOut)
async def get_map(map_id: str, db: DatabaseDep) -> Any:
    return await db.run(lambda s: art.map_out(s, require(s, Map, map_id)))


@router.patch("/maps/{map_id}", response_model=MapOut)
async def update_map(map_id: str, data: MapUpdate, db: DatabaseDep) -> Any:
    return await db.run(lambda s: art.map_out(s, art.update_map(s, map_id, data)))


@router.delete("/maps/{map_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_map(map_id: str, db: DatabaseDep) -> Response:
    await db.run(lambda s: art.delete_map(s, map_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── appendices ────────────────────────────────────────────────────────────


@router.get("/books/{book_id}/appendices", response_model=list[AppendixOut])
async def list_appendices(book_id: str, db: DatabaseDep) -> list[AppendixOut]:
    return await db.run(lambda s: [AppendixOut.model_validate(a) for a in appendix.list_appendices(s, book_id)])


@router.post("/books/{book_id}/appendices", response_model=AppendixOut, status_code=status.HTTP_201_CREATED)
async def create_appendix(book_id: str, data: AppendixIn, db: DatabaseDep) -> AppendixOut:
    return await db.run(lambda s: AppendixOut.model_validate(appendix.create(s, book_id, data)))


@router.post("/books/{book_id}/appendices/reorder", response_model=list[AppendixOut])
async def reorder_appendices(book_id: str, data: Reorder, db: DatabaseDep) -> list[AppendixOut]:
    return await db.run(lambda s: [AppendixOut.model_validate(a) for a in appendix.reorder(s, book_id, data.ids)])


@router.patch("/appendices/{appendix_id}", response_model=AppendixOut)
async def update_appendix(appendix_id: str, data: AppendixUpdate, db: DatabaseDep) -> AppendixOut:
    return await db.run(lambda s: AppendixOut.model_validate(appendix.update(s, appendix_id, data)))


@router.delete("/appendices/{appendix_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_appendix(appendix_id: str, db: DatabaseDep) -> Response:
    await db.run(lambda s: appendix.delete(s, appendix_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class RenderedOut(RenderOut):
    #: A standalone page (styles inlined) for an iframe preview.
    document: str


@router.get("/appendices/{appendix_id}/render", response_model=RenderedOut)
async def render_appendix(appendix_id: str, db: DatabaseDep) -> RenderedOut:
    title, fragment, doc = await db.run(lambda s: appendix.render_document(s, appendix_id))
    return RenderedOut(title=title, html=fragment, document=doc)


class CodexEntry(Out):
    id: str
    title: str
    document: str


@router.post("/books/{book_id}/codex", response_model=list[CodexEntry])
async def book_codex(book_id: str, data: CodexIn, db: DatabaseDep) -> list[CodexEntry]:
    """The player's codex: enabled appendices, with bestiary and items limited to what the
    reader has met."""
    return await db.run(
        lambda s: [CodexEntry(id=i, title=t, document=d) for i, t, d in appendix.codex(s, book_id, data)]
    )
