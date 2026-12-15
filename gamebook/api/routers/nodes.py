"""Nodes and their parts."""

from fastapi import APIRouter, status
from sqlalchemy.orm import Session

from gamebook.api.deps import DatabaseDep
from gamebook.db.models import Choice, Encounter, Node, TextVariant
from gamebook.schemas.common import Reorder
from gamebook.schemas.node import (
    ChoiceCreate,
    ChoiceOut,
    ChoiceUpdate,
    EncounterIn,
    EncounterOut,
    NodeCreate,
    NodeOut,
    NodeUpdate,
    PlacementIn,
    ShopIn,
    VariantIn,
    VariantOut,
    VariantUpdate,
)
from gamebook.services import history
from gamebook.services import nodes as svc
from gamebook.services.common import require

router = APIRouter(tags=["nodes"])


def _node_label(session: Session, node_id: str, data: NodeUpdate) -> str:
    fields = data.model_fields_set
    if fields <= {"x", "y"}:
        return "Move node"
    return f"Edit node '{require(session, Node, node_id).title}'"


def _fresh(session: Session, node: Node) -> NodeOut:
    session.flush()
    session.refresh(node)
    return NodeOut.model_validate(node)


@router.post("/books/{book_id}/nodes", response_model=NodeOut, status_code=status.HTTP_201_CREATED)
async def create_node(book_id: str, data: NodeCreate, db: DatabaseDep) -> NodeOut:
    def _run(session: Session) -> NodeOut:
        history.record(session, book_id, f"Add node '{data.title}'")
        return _fresh(session, svc.create_node(session, book_id, data))

    return await db.run(_run)


@router.get("/nodes/{node_id}", response_model=NodeOut)
async def get_node(node_id: str, db: DatabaseDep) -> NodeOut:
    return await db.run(lambda s: NodeOut.model_validate(require(s, Node, node_id)))


@router.patch("/nodes/{node_id}", response_model=NodeOut)
async def update_node(node_id: str, data: NodeUpdate, db: DatabaseDep) -> NodeOut:
    def _run(session: Session) -> NodeOut:
        history.record_for(session, Node, node_id, _node_label(session, node_id, data))
        return _fresh(session, svc.update_node(session, node_id, data))

    return await db.run(_run)


@router.delete("/nodes/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_node(node_id: str, db: DatabaseDep) -> None:
    def _run(session: Session) -> None:
        history.record_for(session, Node, node_id, f"Delete node '{require(session, Node, node_id).title}'")
        svc.delete_node(session, node_id)

    await db.run(_run)


# ── variants ─────────────────────────────────────────────────────────────


@router.post("/nodes/{node_id}/variants", response_model=VariantOut, status_code=status.HTTP_201_CREATED)
async def create_variant(node_id: str, data: VariantIn, db: DatabaseDep) -> VariantOut:
    def _run(session: Session) -> VariantOut:
        history.record_for(session, Node, node_id, "Add text variant")
        return VariantOut.model_validate(svc.create_variant(session, node_id, data))

    return await db.run(_run)


@router.put("/nodes/{node_id}/variants/order", response_model=list[VariantOut])
async def reorder_variants(node_id: str, data: Reorder, db: DatabaseDep) -> list[VariantOut]:
    def _run(session: Session) -> list[VariantOut]:
        history.record_for(session, Node, node_id, "Reorder text variants")
        return [VariantOut.model_validate(v) for v in svc.reorder_variants(session, node_id, data.ids)]

    return await db.run(_run)


@router.patch("/variants/{variant_id}", response_model=VariantOut)
async def update_variant(variant_id: str, data: VariantUpdate, db: DatabaseDep) -> VariantOut:
    def _run(session: Session) -> VariantOut:
        history.record_for(session, TextVariant, variant_id, "Edit text variant")
        return VariantOut.model_validate(svc.update_variant(session, variant_id, data))

    return await db.run(_run)


@router.delete("/variants/{variant_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_variant(variant_id: str, db: DatabaseDep) -> None:
    def _run(session: Session) -> None:
        history.record_for(session, TextVariant, variant_id, "Delete text variant")
        svc.delete_variant(session, variant_id)

    await db.run(_run)


# ── choices ──────────────────────────────────────────────────────────────


@router.post("/nodes/{node_id}/choices", response_model=ChoiceOut, status_code=status.HTTP_201_CREATED)
async def create_choice(node_id: str, data: ChoiceCreate, db: DatabaseDep) -> ChoiceOut:
    def _run(session: Session) -> ChoiceOut:
        history.record_for(session, Node, node_id, "Add choice")
        return ChoiceOut.model_validate(svc.create_choice(session, node_id, data))

    return await db.run(_run)


@router.put("/nodes/{node_id}/choices/order", response_model=list[ChoiceOut])
async def reorder_choices(node_id: str, data: Reorder, db: DatabaseDep) -> list[ChoiceOut]:
    def _run(session: Session) -> list[ChoiceOut]:
        history.record_for(session, Node, node_id, "Reorder choices")
        return [ChoiceOut.model_validate(c) for c in svc.reorder_choices(session, node_id, data.ids)]

    return await db.run(_run)


@router.patch("/choices/{choice_id}", response_model=ChoiceOut)
async def update_choice(choice_id: str, data: ChoiceUpdate, db: DatabaseDep) -> ChoiceOut:
    def _run(session: Session) -> ChoiceOut:
        history.record_for(session, Choice, choice_id, "Edit choice")
        return ChoiceOut.model_validate(svc.update_choice(session, choice_id, data))

    return await db.run(_run)


@router.delete("/choices/{choice_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_choice(choice_id: str, db: DatabaseDep) -> None:
    def _run(session: Session) -> None:
        history.record_for(session, Choice, choice_id, "Delete choice")
        svc.delete_choice(session, choice_id)

    await db.run(_run)


# ── encounters, items, shop ──────────────────────────────────────────────


@router.post("/nodes/{node_id}/encounters", response_model=EncounterOut, status_code=status.HTTP_201_CREATED)
async def create_encounter(node_id: str, data: EncounterIn, db: DatabaseDep) -> EncounterOut:
    def _run(session: Session) -> EncounterOut:
        history.record_for(session, Node, node_id, "Add encounter")
        return EncounterOut.model_validate(svc.create_encounter(session, node_id, data))

    return await db.run(_run)


@router.put("/encounters/{encounter_id}", response_model=EncounterOut)
async def update_encounter(encounter_id: str, data: EncounterIn, db: DatabaseDep) -> EncounterOut:
    def _run(session: Session) -> EncounterOut:
        history.record_for(session, Encounter, encounter_id, "Edit encounter")
        return EncounterOut.model_validate(svc.update_encounter(session, encounter_id, data))

    return await db.run(_run)


@router.delete("/encounters/{encounter_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_encounter(encounter_id: str, db: DatabaseDep) -> None:
    def _run(session: Session) -> None:
        history.record_for(session, Encounter, encounter_id, "Delete encounter")
        svc.delete_encounter(session, encounter_id)

    await db.run(_run)


@router.put("/nodes/{node_id}/items", response_model=NodeOut)
async def set_node_items(node_id: str, data: list[PlacementIn], db: DatabaseDep) -> NodeOut:
    def _run(session: Session) -> NodeOut:
        history.record_for(session, Node, node_id, "Edit items found")
        return _fresh(session, svc.set_placements(session, node_id, data))

    return await db.run(_run)


@router.put("/nodes/{node_id}/shop", response_model=NodeOut)
async def set_node_shop(node_id: str, data: ShopIn, db: DatabaseDep) -> NodeOut:
    def _run(session: Session) -> NodeOut:
        history.record_for(session, Node, node_id, "Edit shop")
        return _fresh(session, svc.set_shop(session, node_id, data))

    return await db.run(_run)
