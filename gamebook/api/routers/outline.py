"""Act outlines (story beats) and the state digest."""

from fastapi import APIRouter, Query, Response

from gamebook.api.deps import DatabaseDep
from gamebook.schemas.common import Reorder
from gamebook.schemas.outline import (
    BeatCreate,
    BeatOut,
    BeatUpdate,
    BookDigestOut,
    NodeDigestOut,
    OutlineOut,
)
from gamebook.services import outline as svc

router = APIRouter(tags=["outline"])


@router.get("/books/{book_id}/outline", response_model=OutlineOut)
async def get_outline(book_id: str, db: DatabaseDep) -> OutlineOut:
    """Acts with their summaries and story beats."""
    return await db.run(lambda s: svc.outline(s, book_id))


@router.post("/acts/{act_id}/beats", response_model=BeatOut, status_code=201)
async def create_beat(act_id: str, data: BeatCreate, db: DatabaseDep) -> BeatOut:
    return await db.run(lambda s: BeatOut.model_validate(svc.create_beat(s, act_id, data)))


@router.patch("/beats/{beat_id}", response_model=BeatOut)
async def update_beat(beat_id: str, data: BeatUpdate, db: DatabaseDep) -> BeatOut:
    return await db.run(lambda s: BeatOut.model_validate(svc.update_beat(s, beat_id, data)))


@router.delete("/beats/{beat_id}", status_code=204)
async def delete_beat(beat_id: str, db: DatabaseDep) -> Response:
    await db.run(lambda s: svc.delete_beat(s, beat_id))
    return Response(status_code=204)


@router.put("/acts/{act_id}/beats/order", response_model=list[BeatOut])
async def reorder_beats(act_id: str, data: Reorder, db: DatabaseDep) -> list[BeatOut]:
    return await db.run(lambda s: [BeatOut.model_validate(b) for b in svc.reorder_beats(s, act_id, data)])


@router.get("/books/{book_id}/digest", response_model=BookDigestOut)
async def get_book_digest(book_id: str, db: DatabaseDep, tier: str | None = Query(default=None)) -> BookDigestOut:
    """What readers must / may have at every node (default tier: the highest)."""
    return await db.run(lambda s: svc.book_digest(s, book_id, tier))


@router.get("/nodes/{node_id}/digest", response_model=NodeDigestOut)
async def get_node_digest(node_id: str, db: DatabaseDep, tier: str | None = Query(default=None)) -> NodeDigestOut:
    return await db.run(lambda s: svc.node_digest(s, node_id, tier))
