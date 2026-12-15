"""Turnstile providers, prompt templates, the call log and costs (AI-001..004)."""

from fastapi import APIRouter, Query
from fastapi.concurrency import run_in_threadpool

from gamebook.api.deps import AdminDep, DatabaseDep
from gamebook.db.models import LlmCall
from gamebook.schemas.llm import (
    CostsOut,
    LlmCallDetail,
    LlmCallPage,
    ProviderOut,
    ProviderTestOut,
    TemplateIn,
    TemplateOut,
    TemplatePreviewIn,
    TemplatePreviewOut,
    WritingSettings,
)
from gamebook.services import llm as svc
from gamebook.services import writing
from gamebook.services.auth_context import auth_scope, get_auth
from gamebook.services.common import require

router = APIRouter(tags=["llm"])


@router.get("/llm/providers", response_model=list[ProviderOut])
async def list_providers() -> list[ProviderOut]:
    """List the built-in Turnstile router and offline test model (AI-001)."""
    ctx = get_auth()

    def _run() -> list[ProviderOut]:
        with auth_scope(ctx):
            return svc.list_providers()

    return await run_in_threadpool(_run)


@router.post("/llm/providers/{provider_id}/test", response_model=ProviderTestOut)
async def test_provider(provider_id: str) -> ProviderTestOut:
    """Connect and list models available through Turnstile or the offline test model."""
    ctx = get_auth()

    def _run() -> ProviderTestOut:
        with auth_scope(ctx):
            return svc.test_provider(provider_id)

    return await run_in_threadpool(_run)


@router.get("/llm/templates", response_model=list[TemplateOut])
async def list_templates(db: DatabaseDep, role: str | None = None) -> list[TemplateOut]:
    return await db.run(lambda s: [TemplateOut.model_validate(t) for t in svc.list_templates(s, role)])


@router.post("/llm/templates/{role}", response_model=TemplateOut, status_code=201)
async def save_template(role: str, data: TemplateIn, db: DatabaseDep, _admin: AdminDep) -> TemplateOut:
    """Save a new version of a role's template and make it active."""
    return await db.run(lambda s: TemplateOut.model_validate(svc.save_template(s, role, data)))


@router.post("/llm/templates/{template_id}/activate", response_model=TemplateOut)
async def activate_template(template_id: str, db: DatabaseDep, _admin: AdminDep) -> TemplateOut:
    return await db.run(lambda s: TemplateOut.model_validate(svc.activate_template(s, template_id)))


@router.post("/llm/templates/{role}/preview", response_model=TemplatePreviewOut)
async def preview_template(role: str, data: TemplatePreviewIn, db: DatabaseDep) -> TemplatePreviewOut:
    """Render a template (the active one, or the given text) against a real node's context."""
    return await db.run(lambda s: svc.preview_template(s, role, data, writing.context(s, data.variant_id).ctx))


@router.get("/llm/calls", response_model=LlmCallPage)
async def list_calls(
    db: DatabaseDep,
    series_id: str | None = None,
    node_id: str | None = None,
    role: str | None = None,
    status: str | None = None,
    pipeline_run_id: str | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> LlmCallPage:
    return await db.run(
        lambda s: svc.list_calls(
            s,
            series_id=series_id,
            node_id=node_id,
            role=role,
            status=status,
            pipeline_run_id=pipeline_run_id,
            cursor=cursor,
            limit=limit,
        )
    )


@router.get("/llm/calls/{call_id}", response_model=LlmCallDetail)
async def get_call(call_id: str, db: DatabaseDep) -> LlmCallDetail:
    return await db.run(lambda s: LlmCallDetail.model_validate(require(s, LlmCall, call_id)))


@router.get("/llm/costs", response_model=CostsOut)
async def get_costs(db: DatabaseDep, series_id: str | None = None) -> CostsOut:
    return await db.run(lambda s: svc.costs(s, series_id))


@router.get("/series/{series_id}/writing-settings", response_model=WritingSettings)
async def get_writing_settings(series_id: str, db: DatabaseDep) -> WritingSettings:
    return await db.run(lambda s: svc.writing_settings(s, series_id))


@router.put("/series/{series_id}/writing-settings", response_model=WritingSettings)
async def put_writing_settings(series_id: str, data: WritingSettings, db: DatabaseDep) -> WritingSettings:
    return await db.run(lambda s: svc.save_writing_settings(s, series_id, data))
