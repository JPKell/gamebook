"""Background jobs and playtest batches/runs (SPEC §2.10, §2.12)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from gamebook.db.base import Base, IdMixin, JSONBCol, UUIDCol, utcnow


class Job(IdMixin, Base):
    __tablename__ = "jobs"

    owner_sub: Mapped[str | None] = mapped_column(String(255), index=True, default=None)
    kind: Mapped[str] = mapped_column(String(32))
    #: queued | running | done | failed | cancelled
    status: Mapped[str] = mapped_column(String(16), default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    label: Mapped[str] = mapped_column(String(200), default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONBCol, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONBCol)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlaytestBatch(IdMixin, Base):
    __tablename__ = "playtest_batches"

    book_id: Mapped[str] = mapped_column(UUIDCol, ForeignKey("books.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("jobs.id", ondelete="SET NULL"))
    label: Mapped[str] = mapped_column(String(200), default="")
    tier: Mapped[str] = mapped_column(String(64))
    player: Mapped[dict[str, Any]] = mapped_column(JSONBCol)
    n_runs: Mapped[int] = mapped_column(Integer)
    seed_base: Mapped[int] = mapped_column(Integer, default=1)
    max_steps: Mapped[int] = mapped_column(Integer, default=500)
    content_hash: Mapped[str] = mapped_column(String(64))
    bundle: Mapped[dict[str, Any]] = mapped_column(JSONBCol)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONBCol)
    duration_s: Mapped[float | None] = mapped_column(Float)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PlaytestRun(Base):
    __tablename__ = "playtest_runs"
    __table_args__ = (Index("ix_playtest_runs_batch_outcome", "batch_id", "outcome"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(UUIDCol, ForeignKey("playtest_batches.id", ondelete="CASCADE"), index=True)
    index: Mapped[int] = mapped_column(Integer)
    seed: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(16))
    ending_node_id: Mapped[str | None] = mapped_column(UUIDCol)
    last_node_id: Mapped[str | None] = mapped_column(UUIDCol)
    steps: Mapped[int] = mapped_column(Integer)
    picks: Mapped[list[int]] = mapped_column(JSONBCol)
    death_cause: Mapped[str | None] = mapped_column(String(80))
    errors: Mapped[int] = mapped_column(Integer, default=0)
    error_sample: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONBCol)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
