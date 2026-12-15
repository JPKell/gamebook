"""Transactional outbox events for Gamebook Studio (docs/contracts.md, EVT-002..003)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session
from suite_common.events import OutboxRow, subject_for
from suite_schemas import EventEnvelope, ObjectRef, new_event

from gamebook.services.auth_context import current_user_sub

APP_SOURCE = "gamebook"


def build_event(
    event_type: str,
    *,
    object_type: str,
    object_id: str,
    version: int = 1,
    actor_sub: str | None = None,
    data: dict[str, Any] | None = None,
) -> EventEnvelope:
    """Create a validated suite event envelope at sensitivity s1."""
    return new_event(
        source=APP_SOURCE,
        type=event_type,
        subject=ObjectRef(type=object_type, id=UUID(str(object_id)), version=version),
        sensitivity="s1",
        actor_sub=actor_sub or current_user_sub(),
        data=data or {},
    )


def emit_sync(
    session: Session,
    event_type: str,
    *,
    object_type: str,
    object_id: str,
    version: int = 1,
    actor_sub: str | None = None,
    data: dict[str, Any] | None = None,
) -> EventEnvelope:
    """Write an outbox row inside the caller's synchronous SQLAlchemy transaction."""
    env = build_event(
        event_type,
        object_type=object_type,
        object_id=object_id,
        version=version,
        actor_sub=actor_sub,
        data=data,
    )
    payload = env.model_dump(mode="json")
    session.add(OutboxRow(id=UUID(payload["id"]), subject=subject_for(env), payload=payload))
    return env
