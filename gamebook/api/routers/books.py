"""Books, acts, the graph view and validation."""

from fastapi import APIRouter, Query, status
from sqlalchemy.orm import Session

from gamebook.api.deps import DatabaseDep
from gamebook.core.analysis import validate_book
from gamebook.db.models import Act, Book, Series
from gamebook.schemas.analysis import ProblemCounts, ProblemOut, ProblemsOut
from gamebook.schemas.book import (
    ActCreate,
    ActOut,
    ActUpdate,
    BookCreate,
    BookGraph,
    BookOut,
    BookUpdate,
)
from gamebook.schemas.common import Reorder
from gamebook.schemas.node import DuplicateRequest, DuplicateResult, LayoutUpdate, NodeOut
from gamebook.schemas.series import BookSummary
from gamebook.services import art, assist, history, snapshot, writing
from gamebook.services import books as svc
from gamebook.services import nodes as node_svc
from gamebook.services.common import require

router = APIRouter(tags=["books"])


@router.get("/series/{series_id}/books", response_model=list[BookSummary])
async def list_books(series_id: str, db: DatabaseDep) -> list[BookSummary]:
    return await db.run(lambda s: [BookSummary.model_validate(b) for b in require(s, Series, series_id).books])


@router.post("/series/{series_id}/books", response_model=BookOut, status_code=status.HTTP_201_CREATED)
async def create_book(series_id: str, data: BookCreate, db: DatabaseDep) -> BookOut:
    return await db.run(lambda s: BookOut.model_validate(svc.create_book(s, series_id, data)))


@router.get("/books/{book_id}", response_model=BookOut)
async def get_book(book_id: str, db: DatabaseDep) -> BookOut:
    return await db.run(lambda s: BookOut.model_validate(require(s, Book, book_id)))


@router.patch("/books/{book_id}", response_model=BookOut)
async def update_book(book_id: str, data: BookUpdate, db: DatabaseDep) -> BookOut:
    def _run(session: Session) -> BookOut:
        history.record(session, book_id, "Edit book")
        return BookOut.model_validate(svc.update_book(session, book_id, data))

    return await db.run(_run)


@router.delete("/books/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_book(book_id: str, db: DatabaseDep) -> None:
    await db.run(lambda s: svc.delete_book(s, book_id))


@router.get("/books/{book_id}/graph", response_model=BookGraph)
async def get_book_graph(book_id: str, db: DatabaseDep) -> BookGraph:
    def _run(session: Session) -> BookGraph:
        book = require(session, Book, book_id)
        thumbs = art.node_thumbs(session, book_id)
        return BookGraph(
            book=BookOut.model_validate(book),
            acts=[ActOut.model_validate(a) for a in book.acts],
            nodes=[
                NodeOut.model_validate(n).model_copy(update={"art_thumb": thumbs.get(n.id)})
                for n in snapshot.load_book_nodes(session, book_id)
            ],
        )

    return await db.run(_run)


@router.get("/books/{book_id}/problems", response_model=ProblemsOut)
async def get_book_problems(book_id: str, db: DatabaseDep) -> ProblemsOut:
    def _run(session: Session) -> ProblemsOut:
        snap = snapshot.book_snapshot(session, book_id)
        problems = (
            validate_book(snap)
            + writing.stale_problems(session, book_id, snap)
            + assist.finding_problems(session, book_id)
            + art.problems(session, book_id)
        )
        return ProblemsOut(
            counts=ProblemCounts(
                errors=sum(p.severity == "error" for p in problems),
                warnings=sum(p.severity == "warning" for p in problems),
                info=sum(p.severity == "info" for p in problems),
            ),
            problems=[ProblemOut.model_validate(p) for p in problems],
        )

    return await db.run(_run)


@router.put("/books/{book_id}/layout", status_code=status.HTTP_204_NO_CONTENT)
async def save_layout(book_id: str, data: LayoutUpdate, db: DatabaseDep) -> None:
    def _run(session: Session) -> None:
        history.record(session, book_id, "Move nodes")
        node_svc.save_layout(session, book_id, data)

    await db.run(_run)


@router.post("/books/{book_id}/duplicate", response_model=DuplicateResult)
async def duplicate_nodes(book_id: str, data: DuplicateRequest, db: DatabaseDep) -> DuplicateResult:
    def _run(session: Session) -> DuplicateResult:
        history.record(session, book_id, f"Duplicate {len(data.node_ids)} node(s)")
        return DuplicateResult(mapping=node_svc.duplicate_nodes(session, book_id, data))

    return await db.run(_run)


# ── acts ─────────────────────────────────────────────────────────────────


@router.post("/books/{book_id}/acts", response_model=ActOut, status_code=status.HTTP_201_CREATED)
async def create_act(book_id: str, data: ActCreate, db: DatabaseDep) -> ActOut:
    def _run(session: Session) -> ActOut:
        history.record(session, book_id, f"Add act '{data.title}'")
        return ActOut.model_validate(svc.create_act(session, book_id, data))

    return await db.run(_run)


@router.put("/books/{book_id}/acts/order", response_model=list[ActOut])
async def reorder_acts(book_id: str, data: Reorder, db: DatabaseDep) -> list[ActOut]:
    def _run(session: Session) -> list[ActOut]:
        history.record(session, book_id, "Reorder acts")
        return [ActOut.model_validate(a) for a in svc.reorder_acts(session, book_id, data.ids)]

    return await db.run(_run)


@router.patch("/acts/{act_id}", response_model=ActOut)
async def update_act(act_id: str, data: ActUpdate, db: DatabaseDep) -> ActOut:
    def _run(session: Session) -> ActOut:
        history.record_for(session, Act, act_id, "Edit act")
        return ActOut.model_validate(svc.update_act(session, act_id, data))

    return await db.run(_run)


@router.delete("/acts/{act_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_act(act_id: str, db: DatabaseDep, force: bool = Query(default=False)) -> None:
    def _run(session: Session) -> None:
        history.record_for(session, Act, act_id, "Delete act")
        svc.delete_act(session, act_id, force=force)

    await db.run(_run)
