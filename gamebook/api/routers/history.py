"""Undo/redo per book and whole-library admin checkpoints."""

from datetime import datetime

from fastapi import APIRouter, status
from sqlalchemy.orm import Session

from gamebook.api.deps import AdminDep, DatabaseDep, SettingsDep
from gamebook.db.models import Book
from gamebook.schemas.common import In, Out, Title
from gamebook.services import checkpoints, history
from gamebook.services.common import require

router = APIRouter(tags=["history"])


class HistoryOut(Out):
    can_undo: bool
    can_redo: bool
    undo_label: str | None
    redo_label: str | None
    depth: int


class HistoryStep(HistoryOut):
    #: The change that was undone/redone.
    applied: str


def _state(session: Session, book_id: str) -> HistoryOut:
    return HistoryOut.model_validate(history.state(session, book_id), from_attributes=True)


@router.get("/books/{book_id}/history", response_model=HistoryOut)
async def get_history(book_id: str, db: DatabaseDep) -> HistoryOut:
    def _run(session: Session) -> HistoryOut:
        require(session, Book, book_id)
        return _state(session, book_id)

    return await db.run(_run)


@router.post("/books/{book_id}/undo", response_model=HistoryStep)
async def undo(book_id: str, db: DatabaseDep) -> HistoryStep:
    def _run(session: Session) -> HistoryStep:
        require(session, Book, book_id)
        applied = history.undo(session, book_id)
        return HistoryStep(applied=applied, **_state(session, book_id).model_dump())

    return await db.run(_run)


@router.post("/books/{book_id}/redo", response_model=HistoryStep)
async def redo(book_id: str, db: DatabaseDep) -> HistoryStep:
    def _run(session: Session) -> HistoryStep:
        require(session, Book, book_id)
        applied = history.redo(session, book_id)
        return HistoryStep(applied=applied, **_state(session, book_id).model_dump())

    return await db.run(_run)


# ── checkpoints ──────────────────────────────────────────────────────────


class CheckpointIn(In):
    name: Title


class CheckpointOut(Out):
    id: str
    name: str
    created_at: datetime
    size: int


@router.get("/checkpoints", response_model=list[CheckpointOut])
async def list_checkpoints(settings: SettingsDep, _admin: AdminDep) -> list[CheckpointOut]:
    return [CheckpointOut.model_validate(c) for c in checkpoints.list_all(settings.data_dir)]


@router.post("/checkpoints", response_model=CheckpointOut, status_code=status.HTTP_201_CREATED)
async def create_checkpoint(
    data: CheckpointIn, db: DatabaseDep, settings: SettingsDep, _admin: AdminDep
) -> CheckpointOut:
    return await db.run(lambda s: CheckpointOut.model_validate(checkpoints.create(s, settings.data_dir, data.name)))


@router.post("/checkpoints/{checkpoint_id}/restore", response_model=CheckpointOut)
async def restore_checkpoint(
    checkpoint_id: str, db: DatabaseDep, settings: SettingsDep, _admin: AdminDep
) -> CheckpointOut:
    """Restore the library tables from a checkpoint. Returns the safety checkpoint taken first."""
    return await db.run(
        lambda s: CheckpointOut.model_validate(checkpoints.restore(s, settings.data_dir, checkpoint_id))
    )


@router.delete("/checkpoints/{checkpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_checkpoint(checkpoint_id: str, settings: SettingsDep, _admin: AdminDep) -> None:
    checkpoints.delete_checkpoint(settings.data_dir, checkpoint_id)
