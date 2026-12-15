"""Helpers shared by services."""

import re
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from gamebook.core.keys import key_problem, slugify, unique_key
from gamebook.db.repository import NotFoundError
from gamebook.services.auth_context import current_user_sub
from gamebook.services.errors import ConflictError, InvalidError


def is_valid_uuid(value: str) -> bool:
    try:
        UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return False
    return True


_is_valid_uuid = is_valid_uuid


def _series_owner_sub(session: Session, series_id: str) -> str | None:
    from gamebook.db.models import Series

    return session.scalar(select(Series.owner_sub).where(Series.id == series_id))


def _book_owner_sub(session: Session, book_id: str) -> str | None:
    from gamebook.db.models import Book, Series

    return session.scalar(select(Series.owner_sub).join(Book, Book.series_id == Series.id).where(Book.id == book_id))


def _act_owner_sub(session: Session, act_id: str) -> str | None:
    from gamebook.db.models import Act, Book, Series

    return session.scalar(
        select(Series.owner_sub)
        .join(Book, Book.series_id == Series.id)
        .join(Act, Act.book_id == Book.id)
        .where(Act.id == act_id)
    )


def _node_owner_sub(session: Session, node_id: str) -> str | None:
    from gamebook.db.models import Book, Node, Series

    return session.scalar(
        select(Series.owner_sub)
        .join(Book, Book.series_id == Series.id)
        .join(Node, Node.book_id == Book.id)
        .where(Node.id == node_id)
    )


def _choice_owner_sub(session: Session, choice_id: str) -> str | None:
    from gamebook.db.models import Book, Choice, Node, Series

    return session.scalar(
        select(Series.owner_sub)
        .join(Book, Book.series_id == Series.id)
        .join(Node, Node.book_id == Book.id)
        .join(Choice, Choice.node_id == Node.id)
        .where(Choice.id == choice_id)
    )


def _encounter_owner_sub(session: Session, encounter_id: str) -> str | None:
    from gamebook.db.models import Book, Encounter, Node, Series

    return session.scalar(
        select(Series.owner_sub)
        .join(Book, Book.series_id == Series.id)
        .join(Node, Node.book_id == Book.id)
        .join(Encounter, Encounter.node_id == Node.id)
        .where(Encounter.id == encounter_id)
    )


def _batch_owner_sub(session: Session, batch_id: str) -> str | None:
    from gamebook.db.models import Book, PlaytestBatch, Series

    return session.scalar(
        select(Series.owner_sub)
        .join(Book, Book.series_id == Series.id)
        .join(PlaytestBatch, PlaytestBatch.book_id == Book.id)
        .where(PlaytestBatch.id == batch_id)
    )


def object_owner_sub(session: Session, obj: Any) -> tuple[bool, str | None]:
    """Return ``(is_scoped, owner_sub)`` for any ORM model instance.

    Global tables (prompt templates) return ``(False, None)``.
    """
    from gamebook.db.models import Job, LlmCall, Series

    if isinstance(obj, Series):
        return True, obj.owner_sub
    if isinstance(obj, Job):
        return True, obj.owner_sub
    if isinstance(obj, LlmCall):
        if obj.owner_sub is not None:
            return True, obj.owner_sub
        if obj.series_id is not None:
            return True, _series_owner_sub(session, obj.series_id)
        return True, None

    if hasattr(obj, "series_id") and obj.series_id is not None:
        return True, _series_owner_sub(session, obj.series_id)
    if hasattr(obj, "book_id") and obj.book_id is not None:
        return True, _book_owner_sub(session, obj.book_id)
    if hasattr(obj, "act_id") and obj.act_id is not None:
        return True, _act_owner_sub(session, obj.act_id)
    if hasattr(obj, "node_id") and obj.node_id is not None:
        return True, _node_owner_sub(session, obj.node_id)
    if hasattr(obj, "choice_id") and obj.choice_id is not None:
        return True, _choice_owner_sub(session, obj.choice_id)
    if hasattr(obj, "encounter_id") and obj.encounter_id is not None:
        return True, _encounter_owner_sub(session, obj.encounter_id)
    if hasattr(obj, "batch_id") and obj.batch_id is not None:
        return True, _batch_owner_sub(session, obj.batch_id)
    return False, None


def assert_owned(session: Session, obj: Any, model: type[Any], id_: str) -> None:
    """When a user is authenticated, ensure ``obj`` belongs to them (else 404)."""
    sub = current_user_sub()
    if sub is None:
        return
    scoped, owner_sub = object_owner_sub(session, obj)
    if scoped and owner_sub != sub:
        raise NotFoundError(model, id_)


def safe_get[T](session: Session, model: type[T], id_: str | None) -> T | None:
    if not id_ or not is_valid_uuid(id_):
        return None
    return session.get(model, id_)


def require[T](session: Session, model: type[T], id_: str) -> T:
    obj = safe_get(session, model, id_)
    if obj is None:
        raise NotFoundError(model, id_)
    assert_owned(session, obj, model, id_)
    return obj


def taken_keys(session: Session, model: type[Any], **scope: Any) -> set[str]:
    stmt = select(model.key).filter_by(**scope)
    return set(session.scalars(stmt))


def assign_key(
    session: Session,
    model: type[Any],
    requested: str | None,
    title: str,
    *,
    exclude_id: str | None = None,
    **scope: Any,
) -> str:
    """Validate a requested key, or derive a free one from the title."""
    taken = taken_keys(session, model, **scope)
    if exclude_id is not None and _is_valid_uuid(exclude_id):
        current = session.get(model, exclude_id)
        if current is not None:
            taken.discard(current.key)
    if requested is not None:
        problem = key_problem(requested)
        if problem:
            raise InvalidError(problem, field="key")
        if requested in taken:
            raise ConflictError(f"Key {requested!r} is already used", field="key")
        return requested
    return unique_key(slugify(title, fallback=model.__tablename__), taken)


def next_position(session: Session, column: Any, **scope: Any) -> int:
    model = column.class_
    stmt = select(func.max(column)).where(*(getattr(model, k) == v for k, v in scope.items()))
    current = session.scalar(stmt)
    return 0 if current is None else current + 1


def apply_order(items: list[Any], ids: list[str]) -> None:
    """Set ``position`` from an explicit id order (must be a permutation)."""
    by_id = {i.id: i for i in items}
    if sorted(ids) != sorted(by_id):
        raise InvalidError("Order must list every item exactly once")
    for pos, id_ in enumerate(ids):
        by_id[id_].position = pos


def key_follows_title(current_key: str, old_title: str, fallback: str) -> bool:
    """True when a key was derived from the title (``slug`` or ``slug_N``), so a
    title change should carry the key along. Hand-picked keys never move."""
    base = slugify(old_title, fallback=fallback)
    return current_key == base or re.fullmatch(rf"{re.escape(base[:60])}_\d+", current_key) is not None
