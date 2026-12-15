"""In-app player, bot batches, run replays, the coverage walker and jobs."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from gamebook.api.deps import DatabaseDep, SettingsDep
from gamebook.core.sim import BOT_DESCRIPTIONS, BOT_NAMES
from gamebook.db.repository import NotFoundError
from gamebook.db.session import after_commit
from gamebook.schemas.playtest import (
    BatchDetail,
    BatchIn,
    BatchOut,
    BotOut,
    CoverageIn,
    JobOut,
    PlayIn,
    PlayOut,
    ResumeIn,
    RunPage,
)
from gamebook.services import play, playtest, simpool
from gamebook.services.auth_context import get_auth

router = APIRouter(tags=["playtest"])

#: An SSE stream ends after this long; EventSource clients reconnect.
STREAM_LIMIT_S = 15 * 60


def get_runner(request: Request) -> playtest.Runner:
    runner: playtest.Runner = request.app.state.jobs
    return runner


RunnerDep = Annotated[playtest.Runner, Depends(get_runner)]


@router.get("/playtest/bots", response_model=list[BotOut])
async def list_bots() -> list[BotOut]:
    return [BotOut(name=n, description=BOT_DESCRIPTIONS[n]) for n in BOT_NAMES]


@router.post("/books/{book_id}/play", response_model=PlayOut)
async def play_book(book_id: str, data: PlayIn, db: DatabaseDep) -> PlayOut:
    """Replay the reader's inputs from scratch and describe the result."""
    return await db.run(lambda s: play.play(s, book_id, data))


# ── batches ──────────────────────────────────────────────────────────────


@router.post("/books/{book_id}/batches", response_model=BatchOut, status_code=201)
async def create_batch(
    book_id: str, data: BatchIn, db: DatabaseDep, runner: RunnerDep, settings: SettingsDep
) -> BatchOut:
    workers = simpool.processes(settings.sim_processes)

    def _run(session: Session) -> BatchOut:
        batch = playtest.create_batch(session, book_id, data)
        out = BatchOut.model_validate(playtest._batch_out(batch, batch.content_hash))
        after_commit(session, lambda: playtest.start_batch(runner, workers, batch))
        return out

    return await db.run(_run)


@router.post("/batches/{batch_id}/resume", response_model=BatchOut)
async def resume_batch(
    batch_id: str, data: ResumeIn, db: DatabaseDep, runner: RunnerDep, settings: SettingsDep
) -> BatchOut:
    """Continue an LLM batch that was cancelled, failed or ran out of budget."""
    workers = simpool.processes(settings.sim_processes)

    def _run(session: Session) -> BatchOut:
        batch = playtest.resume_batch(session, batch_id, data)
        out = BatchOut.model_validate(playtest._batch_out(batch, None))
        after_commit(session, lambda: playtest.start_batch(runner, workers, batch))
        return out

    return await db.run(_run)


@router.get("/books/{book_id}/batches", response_model=list[BatchOut])
async def list_batches(book_id: str, db: DatabaseDep) -> list[BatchOut]:
    return await db.run(lambda s: playtest.list_batches(s, book_id))


@router.get("/batches/{batch_id}", response_model=BatchDetail)
async def get_batch(batch_id: str, db: DatabaseDep) -> BatchDetail:
    return await db.run(lambda s: playtest.get_batch(s, batch_id))


@router.delete("/batches/{batch_id}", status_code=204)
async def delete_batch(batch_id: str, db: DatabaseDep, runner: RunnerDep) -> Response:
    await db.run(lambda s: playtest.delete_batch(s, runner, batch_id))
    return Response(status_code=204)


@router.get("/batches/{batch_id}/runs", response_model=RunPage)
async def list_runs(
    batch_id: str,
    db: DatabaseDep,
    outcome: str | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
) -> RunPage:
    return await db.run(lambda s: playtest.list_runs(s, batch_id, outcome, offset, limit))


@router.get("/batches/{batch_id}/runs/{index}/replay", response_model=PlayOut)
async def replay_run(
    batch_id: str,
    index: int,
    db: DatabaseDep,
    upto: int | None = Query(default=None, ge=0),
) -> PlayOut:
    """A stored run replayed on the bundle it was played on (optionally after ``upto`` steps)."""
    return await db.run(lambda s: playtest.replay(s, batch_id, index, upto))


# ── coverage ─────────────────────────────────────────────────────────────


@router.post("/books/{book_id}/coverage", response_model=JobOut, status_code=201)
async def start_coverage(book_id: str, data: CoverageIn, db: DatabaseDep, runner: RunnerDep) -> JobOut:
    """Start a coverage walk; the result lands on the job."""

    def _run(session: Session) -> JobOut:
        job = playtest.create_coverage(session, book_id, data)
        job_id = job.id
        out = JobOut.model_validate(job)
        after_commit(session, lambda: runner.submit(job_id, playtest.coverage_job(book_id, data)))
        return out

    return await db.run(_run)


# ── jobs ─────────────────────────────────────────────────────────────────


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: str, db: DatabaseDep) -> JobOut:
    return await db.run(lambda s: JobOut.model_validate(playtest.get_job(s, job_id)))


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
async def cancel_job(job_id: str, db: DatabaseDep, runner: RunnerDep) -> JobOut:
    return await db.run(lambda s: JobOut.model_validate(playtest.cancel_job(s, runner, job_id)))


@router.get("/jobs/{job_id}/events", response_class=StreamingResponse)
async def job_events(job_id: str, request: Request, db: DatabaseDep) -> StreamingResponse:
    """Server-sent events: the job (as ``JobOut`` JSON) whenever it changes, until it ends."""
    auth_ctx = get_auth()
    await db.run(lambda s: playtest.get_job(s, job_id), auth=auth_ctx)  # 404 before streaming

    async def snapshot() -> dict[str, Any] | None:
        try:
            return await db.run(
                lambda s: JobOut.model_validate(playtest.get_job(s, job_id)).model_dump(mode="json"),
                auth=auth_ctx,
            )
        except NotFoundError:
            return None

    async def stream() -> AsyncIterator[str]:
        last = None
        deadline = time.monotonic() + STREAM_LIMIT_S
        while time.monotonic() < deadline and not await request.is_disconnected():
            job = await snapshot()
            if job is None:
                return
            if job != last:
                last = job
                yield f"data: {json.dumps(job)}\n\n"
            if job["status"] not in ("queued", "running"):
                return
            await asyncio.sleep(0.3)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
