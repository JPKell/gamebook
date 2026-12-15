"""Print editions: preflight, proof, numbering, verification and PDF/EPUB exports."""

from fastapi import APIRouter, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy.orm import Session

from app.settings import Settings
from gamebook.api.deps import DatabaseDep, SettingsDep
from gamebook.core.matter import BookPages
from gamebook.db.session import after_commit
from gamebook.schemas.playtest import JobOut
from gamebook.schemas.printing import (
    ExportIn,
    FontOut,
    FontsOut,
    GeneratedTextOut,
    PagePreviewOut,
    PreflightOut,
    ReshuffleIn,
    ReshuffleOut,
    VerifyIn,
    VerifyOut,
)
from gamebook.services import fonts, pages, playtest, printing
from gamebook.services.assets import Store
from gamebook.services.errors import InvalidError

router = APIRouter(tags=["print"])


def _fonts(settings: Settings) -> fonts.FontStore:
    return fonts.FontStore(settings.data_dir / "fonts")


@router.get("/books/{book_id}/print/preflight", response_model=PreflightOut)
async def print_preflight(book_id: str, db: DatabaseDep, tier: str | None = None) -> PreflightOut:
    """Section count, numbering, print warnings and art problems for one tier's edition."""
    return await db.run(lambda s: PreflightOut.model_validate(printing.preflight(s, book_id, tier)))


@router.get("/books/{book_id}/print/preview", response_class=HTMLResponse)
async def print_preview(book_id: str, db: DatabaseDep, settings: SettingsDep, tier: str | None = None) -> HTMLResponse:
    """The proof: the whole edition as one HTML page (for an iframe)."""
    html = await db.run(lambda s: printing.preview_html(s, book_id, tier, _fonts(settings)))
    return HTMLResponse(
        html,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                "script-src 'none'; object-src 'none'; form-action 'none'; frame-ancestors 'self'; sandbox"
            ),
        },
    )


@router.get("/books/{book_id}/pages", response_model=BookPages)
async def get_book_pages(book_id: str, db: DatabaseDep) -> BookPages:
    """The front matter's pages, in order, with the author's text."""
    return await db.run(lambda s: pages.get_pages(s, book_id))


@router.put("/books/{book_id}/pages", response_model=BookPages)
async def save_book_pages(book_id: str, data: BookPages, db: DatabaseDep) -> BookPages:
    return await db.run(lambda s: pages.save_pages(s, book_id, data))


@router.get("/books/{book_id}/pages/{page_id}/preview", response_model=PagePreviewOut)
async def preview_book_page(book_id: str, page_id: str, db: DatabaseDep, tier: str | None = None) -> PagePreviewOut:
    """One page as the edition prints it (for a sandboxed iframe)."""
    title, document = await db.run(lambda s: pages.preview(s, book_id, page_id, tier))
    return PagePreviewOut(title=title, document=document)


@router.get("/books/{book_id}/pages/{page_id}/generated", response_model=GeneratedTextOut)
async def generated_page_text(book_id: str, page_id: str, db: DatabaseDep, tier: str | None = None) -> GeneratedTextOut:
    """A generated page's text as Markdown, to replace it with an edited copy."""
    md = await db.run(lambda s: pages.generated_text(s, book_id, page_id, tier))
    return GeneratedTextOut(markdown=md)


@router.post("/books/{book_id}/print/reshuffle", response_model=ReshuffleOut)
async def reshuffle_sections(book_id: str, data: ReshuffleIn, db: DatabaseDep) -> ReshuffleOut:
    """Renumber every section (pinned ones stay). Earlier exports' numbers won't match."""
    seed = await db.run(lambda s: printing.reshuffle(s, book_id, data.seed))
    return ReshuffleOut(seed=seed)


@router.post("/books/{book_id}/print/verify", response_model=VerifyOut)
async def verify_print(book_id: str, data: VerifyIn, db: DatabaseDep) -> VerifyOut:
    """Bots play the engine; every move must have its printed instruction and number."""
    r = await db.run(lambda s: printing.verify_book(s, book_id, data.tier, data.runs))
    return VerifyOut(
        ok=r.ok,
        runs=r.runs,
        moves=r.moves,
        arrivals=r.arrivals,
        problems=r.problems,
        samples=r.samples,
        unvisited=r.unvisited,
        structure=r.structure,
    )


@router.post("/books/{book_id}/print/exports", response_model=JobOut, status_code=201)
async def start_print_export(
    book_id: str,
    data: ExportIn,
    db: DatabaseDep,
    settings: SettingsDep,
    request: Request,
) -> JobOut:
    """Build the PDF, EPUB or web player in the background; download it when the job is done."""
    runner: playtest.Runner = request.app.state.jobs

    def _run(session: Session) -> JobOut:
        job = printing.start_export(session, book_id, data.tier, data.format)
        payload = job.payload or {}
        job_id = job.id
        tier = payload["tier"]
        out = JobOut.model_validate(job)
        after_commit(
            session,
            lambda: runner.submit(
                job_id,
                printing.export_job(
                    book_id,
                    tier,
                    data.format,
                    Store(settings.data_dir / "assets"),
                    printing.exports_dir(settings.data_dir),
                    settings.web_player_dist(),
                    fonts=_fonts(settings),
                    imposed=data.imposed,
                ),
            ),
        )
        return out

    return await db.run(_run)


@router.get("/print/exports/{job_id}", response_class=FileResponse)
async def download_print_export(
    job_id: str, db: DatabaseDep, settings: SettingsDep, inline: bool = Query(default=False)
) -> FileResponse:
    path, name, media = await db.run(lambda s: printing.export_file(s, printing.exports_dir(settings.data_dir), job_id))
    return FileResponse(
        path,
        media_type=media,
        filename=name,
        content_disposition_type="inline" if inline else "attachment",
    )


@router.get("/books/{book_id}/print/sample", response_class=Response)
async def print_sample(
    book_id: str,
    db: DatabaseDep,
    settings: SettingsDep,
    tier: str | None = None,
    imposed: bool = False,
) -> Response:
    """A quick PDF of the front matter and first sections, to check a layout."""
    out = await db.run(
        lambda s: printing.pdf(
            s,
            Store(settings.data_dir / "assets"),
            book_id,
            tier,
            fonts=_fonts(settings),
            imposed=imposed,
            sample=True,
        )
    )
    return Response(
        out.data,
        media_type="application/pdf",
        headers={"Content-Disposition": "inline", "Cache-Control": "no-store"},
    )


# ── fonts ─────────────────────────────────────────────────────────────────


def _font_out(f: fonts.FontFile) -> FontOut:
    return FontOut(id=f.id, file=f.file, family=f.family, weight=f.weight, italic=f.italic, bytes=f.bytes)


@router.get("/print/fonts", response_model=FontsOut)
async def list_fonts(settings: SettingsDep) -> FontsOut:
    """Families a layout can use: installed ones, uploaded files and CSS generics."""
    return FontsOut(
        system=list(fonts.system_families()),
        uploaded=[_font_out(f) for f in _fonts(settings).list()],
        generic=fonts.GENERIC,
    )


@router.post(
    "/print/fonts",
    response_model=FontOut,
    status_code=status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def upload_font(request: Request, settings: SettingsDep) -> FontOut:
    """Upload a TrueType, OpenType or WOFF font as the raw request body."""
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > fonts.MAX_BYTES:
            raise InvalidError("Font files must be at most 15 MB")
        chunks.append(chunk)
    f = await run_in_threadpool(_fonts(settings).add, b"".join(chunks))
    return _font_out(f)


@router.delete("/print/fonts/{font_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_font(font_id: str, settings: SettingsDep) -> Response:
    """Remove an uploaded font (layouts using it fall back to the default font)."""
    _fonts(settings).delete(font_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/print/fonts/{name}", response_class=FileResponse)
async def font_file(name: str, settings: SettingsDep) -> FileResponse:
    path = _fonts(settings).path(name)
    if not path.is_file():
        raise fonts.NotFoundError("No such font")
    return FileResponse(
        path,
        media_type=fonts.MIMES[path.suffix[1:]],
        headers={"Access-Control-Allow-Origin": "*", "Cache-Control": "max-age=31536000"},
    )
