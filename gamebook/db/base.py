"""Declarative base and shared column mixins (suite-standards/docs/data.md)."""

from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from suite_common.db import Base

from gamebook.ids import new_id

#: Native Postgres UUID column exposed as canonical 36-char Python strings.
UUIDCol = Uuid(as_uuid=False)
#: Native Postgres JSONB column (falls back to JSON on other dialects).
JSONBCol = JSON().with_variant(JSONB, "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


class IdMixin:
    """UUIDv7 primary key stored as native Postgres uuid."""

    id: Mapped[str] = mapped_column(UUIDCol, primary_key=True, default=new_id)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


__all__ = ["Base", "IdMixin", "JSONBCol", "TimestampMixin", "UUIDCol", "utcnow"]
