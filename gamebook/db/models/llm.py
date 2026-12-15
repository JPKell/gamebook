"""Prompt templates, logged model calls, prose versions, pipeline runs and assists."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from gamebook.db.base import Base, IdMixin, JSONBCol, UUIDCol, utcnow


class PromptTemplate(IdMixin, Base):
    """One version of a role's prompt (Jinja2). Editing creates a new version."""

    __tablename__ = "prompt_templates"
    __table_args__ = (Index("ix_prompt_templates_role_version", "role", "version", unique=True),)

    #: writer | critic | editor | summarizer | consistency | suggester | lore_extractor | player
    role: Mapped[str] = mapped_column(String(32))
    version: Mapped[int] = mapped_column(Integer)
    system: Mapped[str] = mapped_column(Text)
    user: Mapped[str] = mapped_column(Text)
    notes: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LlmCall(IdMixin, Base):
    """Every model call, for the log browser, traceability (AI-004) and cost tracking."""

    __tablename__ = "llm_calls"
    __table_args__ = (Index("ix_llm_calls_series_created", "series_id", "created_at"),)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    role: Mapped[str] = mapped_column(String(32))
    prompt_id: Mapped[str] = mapped_column(String(64), default="")
    prompt_version: Mapped[str] = mapped_column(String(32), default="")
    template_id: Mapped[str | None] = mapped_column(UUIDCol)
    template_version: Mapped[int | None] = mapped_column(Integer)
    model: Mapped[str] = mapped_column(String(200))
    settings: Mapped[dict[str, Any]] = mapped_column(JSONBCol, default=dict)
    request_id: Mapped[str | None] = mapped_column(String(128))
    response_id: Mapped[str | None] = mapped_column(String(128))
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSONBCol)
    response: Mapped[str] = mapped_column(Text, default="")
    #: ok | error
    status: Mapped[str] = mapped_column(String(16), default="ok")
    error: Mapped[str | None] = mapped_column(Text)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    #: Kept (as NULL) when the series is deleted or replaced: the cost history stays.
    owner_sub: Mapped[str | None] = mapped_column(String(255), index=True, default=None)
    series_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("series.id", ondelete="SET NULL"), index=True)
    book_id: Mapped[str | None] = mapped_column(UUIDCol)
    node_id: Mapped[str | None] = mapped_column(UUIDCol, index=True)
    job_id: Mapped[str | None] = mapped_column(UUIDCol)
    pipeline_run_id: Mapped[str | None] = mapped_column(UUIDCol, index=True)


class PipelineRun(IdMixin, Base):
    """One writer → critic → editor run for a text variant."""

    __tablename__ = "pipeline_runs"

    book_id: Mapped[str] = mapped_column(UUIDCol, ForeignKey("books.id", ondelete="CASCADE"), index=True)
    node_id: Mapped[str] = mapped_column(UUIDCol, index=True)
    variant_id: Mapped[str] = mapped_column(UUIDCol, index=True)
    job_id: Mapped[str | None] = mapped_column(UUIDCol)
    #: running | done | failed | cancelled
    status: Mapped[str] = mapped_column(String(16), default="running")
    notes: Mapped[str] = mapped_column(Text, default="")
    #: [{"kind": "draft"|"critique"|"edit", "text"?, "report"?, "call_id"}]
    trail: Mapped[list[dict[str, Any]]] = mapped_column(JSONBCol, default=list)
    iterations: Mapped[int] = mapped_column(Integer, default=0)
    final_score: Mapped[float | None] = mapped_column(Float)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProseVersion(IdMixin, Base):
    """A version of a text variant's prose (SPEC §2.8).

    ``node_id``/``variant_id`` are soft references: undo rebuilds nodes and
    variants with the same ids, and prose history must survive that.
    """

    __tablename__ = "prose_versions"
    __table_args__ = (Index("ix_prose_versions_variant", "variant_id", "created_at"),)

    book_id: Mapped[str] = mapped_column(UUIDCol, ForeignKey("books.id", ondelete="CASCADE"), index=True)
    node_id: Mapped[str] = mapped_column(UUIDCol, index=True)
    variant_id: Mapped[str] = mapped_column(UUIDCol)
    text: Mapped[str] = mapped_column(Text)
    #: draft | in_review | approved | rejected | superseded
    status: Mapped[str] = mapped_column(String(16), default="draft")
    #: human | llm
    source: Mapped[str] = mapped_column(String(16), default="human")
    pipeline_run_id: Mapped[str | None] = mapped_column(UUIDCol)
    parent_id: Mapped[str | None] = mapped_column(UUIDCol)
    #: Hash of the context the text was written for (stale when it no longer matches).
    inputs_hash: Mapped[str] = mapped_column(String(64), default="")
    #: Two-to-three sentence summary, fed to later nodes' "story so far".
    summary: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssistItem(IdMixin, Base):
    """Something an assist pipeline proposes, for the author to accept or dismiss."""

    __tablename__ = "assist_items"
    __table_args__ = (Index("ix_assist_items_book_kind_status", "book_id", "kind", "status"),)

    book_id: Mapped[str] = mapped_column(UUIDCol, ForeignKey("books.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    #: open | accepted | partial | rejected | dismissed | superseded
    status: Mapped[str] = mapped_column(String(16), default="open")
    node_id: Mapped[str | None] = mapped_column(UUIDCol, index=True)
    act_id: Mapped[str | None] = mapped_column(UUIDCol)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONBCol, default=dict)
    checked_hash: Mapped[str | None] = mapped_column(String(64))
    job_id: Mapped[str | None] = mapped_column(UUIDCol)
    call_id: Mapped[str | None] = mapped_column(UUIDCol)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
