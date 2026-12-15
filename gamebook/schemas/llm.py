"""Turnstile model configuration, prompt templates, the call log and writing settings."""

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from gamebook.schemas.common import In, Out

ProviderKind = Literal["turnstile", "fake"]
ProviderId = Literal["turnstile", "offline"]

Role = Literal[
    "writer",
    "critic",
    "editor",
    "summarizer",
    "consistency",
    "suggester",
    "lore_extractor",
    "player",
]


class ModelInfo(In):
    id: str = Field(min_length=1, max_length=200)
    label: str = ""
    context_window: int = Field(default=8192, ge=512, le=10_000_000)
    input_per_mtok: float = Field(default=0.0, ge=0)
    output_per_mtok: float = Field(default=0.0, ge=0)


class ProviderOut(Out):
    id: str
    name: str
    kind: ProviderKind
    available: bool
    models: list[dict[str, Any]]
    max_concurrency: int
    timeout_s: float
    enabled: bool = True


class ProviderTestOut(Out):
    ok: bool
    message: str
    models: list[str] = Field(default_factory=list)
    latency_ms: int | None = None


class TemplateIn(In):
    system: str = Field(max_length=50_000)
    user: str = Field(max_length=50_000)
    notes: str = Field(default="", max_length=2000)


class TemplateOut(Out):
    id: str
    role: str
    version: int
    system: str
    user: str
    notes: str
    is_active: bool
    created_at: datetime


class TemplatePreviewIn(In):
    variant_id: str
    system: str | None = None
    user: str | None = None


class TemplatePreviewOut(Out):
    system: str
    user: str
    tokens: int
    error: str | None = None


class LlmCallOut(Out):
    id: str
    created_at: datetime
    role: str
    prompt_id: str
    prompt_version: str
    template_version: int | None
    model: str
    settings: dict[str, Any] = Field(default_factory=dict)
    request_id: str | None = None
    response_id: str | None = None
    status: str
    error: str | None
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int
    cost_usd: float
    book_id: str | None
    node_id: str | None
    pipeline_run_id: str | None


class LlmCallDetail(LlmCallOut):
    messages: list[dict[str, Any]]
    response: str


class LlmCallPage(Out):
    total: int
    items: list[LlmCallOut]
    next_cursor: str | None = None


class CostRow(Out):
    key: str
    calls: int
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


class CostsOut(Out):
    total_usd: float
    by_role: list[CostRow]
    by_model: list[CostRow]
    by_day: list[CostRow]


class RoleModel(In):
    provider_id: str | None = "turnstile"
    model: str | None = None
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_tokens: int = Field(default=1500, ge=16, le=32_000)


class WritingSettings(In):
    roles: dict[Role, RoleModel] = Field(default_factory=dict)
    #: The critic's overall score (0-10) a draft needs to skip further editing.
    pass_threshold: float = Field(default=7.5, ge=0, le=10)
    #: Editor rewrites after the first draft.
    max_iterations: int = Field(default=2, ge=0, le=6)
    #: Token budget for the assembled context.
    context_tokens: int = Field(default=6000, ge=500, le=200_000)
