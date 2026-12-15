"""CRUD for series entities, generated per kind with typed schemas."""

from typing import Any

from fastapi import APIRouter, Query, status
from pydantic import BaseModel

from gamebook.api.deps import DatabaseDep
from gamebook.schemas import entities as s
from gamebook.services import entities as svc
from gamebook.services.common import require

router = APIRouter(tags=["entities"])

# kind, plural path, singular name, create, update, out
_SPECS: list[tuple[str, str, str, type[BaseModel], type[BaseModel], type[BaseModel]]] = [
    ("enemy", "enemies", "enemy", s.EnemyCreate, s.EnemyUpdate, s.EnemyOut),
    ("item", "items", "item", s.ItemCreate, s.ItemUpdate, s.ItemOut),
    ("table", "tables", "table", s.TableCreate, s.TableUpdate, s.TableOut),
    ("character", "characters", "character", s.CharacterCreate, s.CharacterUpdate, s.CharacterOut),
    ("lore", "lore", "lore_entry", s.LoreCreate, s.LoreUpdate, s.LoreOut),
]


def _register(
    kind_name: str,
    plural: str,
    singular: str,
    create_model: type[BaseModel],
    update_model: type[BaseModel],
    out_model: type[BaseModel],
) -> None:
    kind = svc.KINDS[kind_name]

    async def list_(
        series_id: str,
        db: DatabaseDep,
        book_id: str | None = Query(default=None, description="Only entities usable in this book"),
    ) -> list[Any]:
        return await db.run(
            lambda session: [out_model.model_validate(x) for x in svc.list_entities(session, kind, series_id, book_id)]
        )

    async def create(series_id: str, data: create_model, db: DatabaseDep) -> Any:  # type: ignore[valid-type]
        return await db.run(lambda session: out_model.model_validate(svc.create_entity(session, kind, series_id, data)))

    async def get(entity_id: str, db: DatabaseDep) -> Any:
        return await db.run(lambda session: out_model.model_validate(require(session, kind.model, entity_id)))

    async def update(entity_id: str, data: update_model, db: DatabaseDep) -> Any:  # type: ignore[valid-type]
        return await db.run(lambda session: out_model.model_validate(svc.update_entity(session, kind, entity_id, data)))

    async def delete(entity_id: str, db: DatabaseDep, force: bool = Query(default=False)) -> None:
        await db.run(lambda session: svc.delete_entity(session, kind, entity_id, force=force))

    list_model: Any = list[out_model]  # type: ignore[valid-type]
    router.add_api_route(
        f"/series/{{series_id}}/{plural}",
        list_,
        methods=["GET"],
        response_model=list_model,
        name=f"list_{plural}",
    )
    router.add_api_route(
        f"/series/{{series_id}}/{plural}",
        create,
        methods=["POST"],
        response_model=out_model,
        status_code=status.HTTP_201_CREATED,
        name=f"create_{singular}",
    )
    router.add_api_route(
        f"/{plural}/{{entity_id}}",
        get,
        methods=["GET"],
        response_model=out_model,
        name=f"get_{singular}",
    )
    router.add_api_route(
        f"/{plural}/{{entity_id}}",
        update,
        methods=["PATCH"],
        response_model=out_model,
        name=f"update_{singular}",
    )
    router.add_api_route(
        f"/{plural}/{{entity_id}}",
        delete,
        methods=["DELETE"],
        status_code=status.HTTP_204_NO_CONTENT,
        name=f"delete_{singular}",
    )


for _spec in _SPECS:
    _register(*_spec)
