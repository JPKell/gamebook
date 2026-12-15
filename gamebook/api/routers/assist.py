"""LLM authoring assists: consistency checks, suggested sections, lore extraction."""

from typing import Any

from fastapi import APIRouter
from sqlalchemy.orm import Session

from gamebook.api.deps import DatabaseDep
from gamebook.api.routers.playtest import RunnerDep
from gamebook.db.models import Act, Node
from gamebook.schemas.assist import (
    AcceptLoreIn,
    AcceptSuggestionIn,
    AssistItemOut,
    ConsistencyIn,
    ExtractLoreIn,
    RejectSuggestionIn,
    StatusIn,
    SuggestIn,
)
from gamebook.schemas.playtest import JobOut
from gamebook.services import assist as svc
from gamebook.services.common import require

router = APIRouter(tags=["assist"])


@router.post("/books/{book_id}/consistency", response_model=JobOut, status_code=201)
async def check_book_consistency(book_id: str, data: ConsistencyIn, db: DatabaseDep, runner: RunnerDep) -> JobOut:
    """Check every section with prose (optionally one act) against lore, digest and mechanics."""
    return await db.run(
        lambda s: JobOut.model_validate(svc.start_consistency(s, runner, book_id=book_id, act_id=data.act_id))
    )


@router.post("/nodes/{node_id}/consistency", response_model=JobOut, status_code=201)
async def check_node_consistency(node_id: str, db: DatabaseDep, runner: RunnerDep) -> JobOut:
    def _run(session: Session) -> JobOut:
        node = require(session, Node, node_id)
        return JobOut.model_validate(svc.start_consistency(session, runner, book_id=node.book_id, node_id=node_id))

    return await db.run(_run)


@router.post("/acts/{act_id}/suggest", response_model=JobOut, status_code=201)
async def suggest_sections(act_id: str, data: SuggestIn, db: DatabaseDep, runner: RunnerDep) -> JobOut:
    """Propose new sections and choices for an act's uncovered beats (a draft subgraph)."""

    def _run(session: Session) -> JobOut:
        require(session, Act, act_id)
        return JobOut.model_validate(svc.start_suggest(session, runner, act_id, data.notes))

    return await db.run(_run)


@router.post("/books/{book_id}/extract-lore", response_model=JobOut, status_code=201)
async def extract_lore(book_id: str, data: ExtractLoreIn, db: DatabaseDep, runner: RunnerDep) -> JobOut:
    """Propose new and updated characters and lore from approved prose."""
    return await db.run(lambda s: JobOut.model_validate(svc.start_extract(s, runner, book_id, data.act_id)))


@router.get("/books/{book_id}/assist", response_model=list[AssistItemOut])
async def list_assist_items(
    book_id: str,
    db: DatabaseDep,
    kind: str | None = None,
    status: str | None = None,
    node_id: str | None = None,
) -> list[dict[str, Any]]:
    return await db.run(lambda s: svc.list_items(s, book_id, kind, status, node_id))


@router.patch("/assist/{item_id}", response_model=AssistItemOut)
async def set_assist_status(item_id: str, data: StatusIn, db: DatabaseDep) -> AssistItemOut:
    """Dismiss a finding (or reopen it), or reject a lore draft."""
    return await db.run(lambda s: AssistItemOut.model_validate(svc.set_status(s, item_id, data.status)))


@router.post("/assist/{item_id}/accept-suggestion", response_model=AssistItemOut)
async def accept_suggestion(item_id: str, data: AcceptSuggestionIn, db: DatabaseDep) -> AssistItemOut:
    return await db.run(lambda s: AssistItemOut.model_validate(svc.accept_suggestion(s, item_id, data)))


@router.post("/assist/{item_id}/reject-suggestion", response_model=AssistItemOut)
async def reject_suggestion(item_id: str, data: RejectSuggestionIn, db: DatabaseDep) -> AssistItemOut:
    return await db.run(lambda s: AssistItemOut.model_validate(svc.reject_suggestion(s, item_id, data)))


@router.post("/assist/{item_id}/accept-lore", response_model=AssistItemOut)
async def accept_lore(item_id: str, data: AcceptLoreIn, db: DatabaseDep) -> AssistItemOut:
    return await db.run(lambda s: AssistItemOut.model_validate(svc.accept_lore(s, item_id, data)))
