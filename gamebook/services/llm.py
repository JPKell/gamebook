"""Turnstile model routing, prompt templates, logged model calls and cost reporting (AI-001..004)."""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from suite_common.pagination import decode_cursor, encode_cursor

from gamebook.db.models import LlmCall, PromptTemplate, Series
from gamebook.db.session import Database
from gamebook.llm import templates
from gamebook.llm.client import ChatClient, LlmError, Message, ProviderConfig, client_for
from gamebook.llm.jsonparse import BadJson, parse_object
from gamebook.schemas.llm import (
    CostRow,
    CostsOut,
    LlmCallOut,
    LlmCallPage,
    ProviderOut,
    ProviderTestOut,
    RoleModel,
    TemplateIn,
    TemplatePreviewIn,
    TemplatePreviewOut,
    WritingSettings,
)
from gamebook.services.auth_context import (
    current_owg_access_token,
    current_suite_api_url,
    current_suite_ca_file,
    current_user_sub,
)
from gamebook.services.common import require
from gamebook.services.errors import InvalidError

TURNSTILE_ID = "turnstile"
OFFLINE_ID = "offline"
DEFAULT_CONCURRENCY = 2
DEFAULT_TIMEOUT_S = 120.0

#: Tests can swap the client factory (e.g. to inject failures).
CLIENT_FACTORY = client_for
#: Optional per-model USD pricing (input_per_mtok, output_per_mtok) for cost estimation/tests.
MODEL_PRICING: dict[str, tuple[float, float]] = {}


# ── providers (Turnstile + built-in offline test model) ──────────────────


def normalize_provider_id(provider_id: str | None) -> str:
    if provider_id == OFFLINE_ID:
        return OFFLINE_ID
    return TURNSTILE_ID


def provider_config(provider_id: str | None = TURNSTILE_ID) -> ProviderConfig:
    pid = normalize_provider_id(provider_id)
    if pid == OFFLINE_ID:
        return ProviderConfig(
            id=OFFLINE_ID,
            kind="fake",
            max_concurrency=4,
            timeout_s=DEFAULT_TIMEOUT_S,
        )
    return ProviderConfig(
        id=TURNSTILE_ID,
        kind="turnstile",
        base_url=current_suite_api_url() or "",
        access_token=current_owg_access_token(),
        ca_file=current_suite_ca_file(),
        max_concurrency=DEFAULT_CONCURRENCY,
        timeout_s=DEFAULT_TIMEOUT_S,
    )


def _turnstile_models() -> tuple[bool, list[dict[str, Any]]]:
    cfg = provider_config(TURNSTILE_ID)
    if not cfg.base_url or not cfg.access_token:
        return False, []
    try:
        client = CLIENT_FACTORY(cfg)
        try:
            ids = client.list_models() if hasattr(client, "list_models") else []
        finally:
            if hasattr(client, "close"):
                client.close()
    except Exception:  # noqa: BLE001
        return False, []
    return True, [
        {"id": m, "label": m, "context_window": 32768, "input_per_mtok": 0.0, "output_per_mtok": 0.0} for m in ids[:500]
    ]


def list_providers() -> list[ProviderOut]:
    ok, models = _turnstile_models()
    return [
        ProviderOut(
            id=TURNSTILE_ID,
            name="Turnstile (suite models)",
            kind="turnstile",
            available=ok or bool(current_suite_api_url() and current_owg_access_token()),
            models=models,
            max_concurrency=DEFAULT_CONCURRENCY,
            timeout_s=DEFAULT_TIMEOUT_S,
            enabled=True,
        ),
        ProviderOut(
            id=OFFLINE_ID,
            name="Offline test model",
            kind="fake",
            available=True,
            models=[
                {
                    "id": "offline",
                    "label": "Offline (canned prose)",
                    "context_window": 8192,
                    "input_per_mtok": 0.0,
                    "output_per_mtok": 0.0,
                }
            ],
            max_concurrency=4,
            timeout_s=DEFAULT_TIMEOUT_S,
            enabled=True,
        ),
    ]


def test_provider(provider_id: str) -> ProviderTestOut:
    if provider_id not in (TURNSTILE_ID, OFFLINE_ID):
        raise InvalidError(f"Unknown provider {provider_id!r}")
    if provider_id == OFFLINE_ID:
        return ProviderTestOut(
            ok=True,
            message="Offline test model ready",
            models=["offline"],
            latency_ms=0,
        )
    started = time.monotonic()
    try:
        client = CLIENT_FACTORY(provider_config(TURNSTILE_ID))
        try:
            models = client.list_models() if hasattr(client, "list_models") else []
        finally:
            if hasattr(client, "close"):
                client.close()
    except (LlmError, OSError) as exc:
        return ProviderTestOut(ok=False, message=str(exc))
    except Exception as exc:  # noqa: BLE001
        return ProviderTestOut(ok=False, message=f"{type(exc).__name__}: {exc}")
    ms = int((time.monotonic() - started) * 1000)
    return ProviderTestOut(
        ok=True,
        message=f"Connected; {len(models)} model(s) listed" if models else "Connected",
        models=models[:500],
        latency_ms=ms,
    )


# ── templates ────────────────────────────────────────────────────────────


def ensure_templates(session: Session) -> None:
    """Seed version 1 of every role from prompts/<role>.md."""
    have = set(session.scalars(select(PromptTemplate.role).distinct()))
    for role in templates.ROLES:
        if role not in have:
            system, user = templates.DEFAULTS[role]
            session.add(
                PromptTemplate(
                    role=role,
                    version=1,
                    system=system,
                    user=user,
                    notes="Built-in default",
                    is_active=True,
                )
            )
    session.flush()


def active_template(session: Session, role: str) -> PromptTemplate:
    ensure_templates(session)
    t = session.scalar(select(PromptTemplate).where(PromptTemplate.role == role, PromptTemplate.is_active))
    if t is None:
        raise InvalidError(f"No active template for {role}")
    return t


def list_templates(session: Session, role: str | None = None) -> list[PromptTemplate]:
    ensure_templates(session)
    q = select(PromptTemplate).order_by(PromptTemplate.role, PromptTemplate.version.desc())
    if role:
        q = q.where(PromptTemplate.role == role)
    return list(session.scalars(q))


def save_template(session: Session, role: str, data: TemplateIn) -> PromptTemplate:
    if role not in templates.ROLES:
        raise InvalidError(f"Unknown role {role!r}", field="role")
    for name, src in (("system", data.system), ("user", data.user)):
        error = templates.check(src)
        if error:
            raise InvalidError(f"Template error in the {name} prompt: {error}", field=name)
    ensure_templates(session)
    latest = session.scalar(select(func.max(PromptTemplate.version)).where(PromptTemplate.role == role))
    for t in session.scalars(select(PromptTemplate).where(PromptTemplate.role == role)):
        t.is_active = False
    t = PromptTemplate(
        role=role,
        version=(latest or 0) + 1,
        system=data.system,
        user=data.user,
        notes=data.notes,
        is_active=True,
    )
    session.add(t)
    session.flush()
    return t


def activate_template(session: Session, template_id: str) -> PromptTemplate:
    t = require(session, PromptTemplate, template_id)
    for other in session.scalars(select(PromptTemplate).where(PromptTemplate.role == t.role)):
        other.is_active = other.id == t.id
    session.flush()
    return t


def preview_template(session: Session, role: str, data: TemplatePreviewIn, ctx: dict[str, Any]) -> TemplatePreviewOut:
    active = active_template(session, role)
    variables = {
        "ctx": ctx,
        "notes": "",
        "draft": "(the draft goes here)",
        "issues": [{"quote": "...", "problem": "(an issue)", "suggestion": "(a fix)"}],
        "text": "(the text to summarise goes here)",
    }
    try:
        system = templates.render(data.system if data.system is not None else active.system, **variables)
        user = templates.render(data.user if data.user is not None else active.user, **variables)
    except Exception as exc:  # noqa: BLE001
        return TemplatePreviewOut(system="", user="", tokens=0, error=str(exc))
    return TemplatePreviewOut(system=system, user=user, tokens=(len(system) + len(user)) // 4)


# ── writing settings ─────────────────────────────────────────────────────


def writing_settings(session: Session, series_id: str) -> WritingSettings:
    s = require(session, Series, series_id)
    ws = WritingSettings.model_validate(s.writing or {})
    for rm in ws.roles.values():
        rm.provider_id = normalize_provider_id(rm.provider_id)
    return ws


def save_writing_settings(session: Session, series_id: str, data: WritingSettings) -> WritingSettings:
    s = require(session, Series, series_id)
    for role, rm in data.roles.items():
        if rm.provider_id is not None and rm.provider_id not in (TURNSTILE_ID, OFFLINE_ID):
            raise InvalidError(f"{role}: unknown provider {rm.provider_id!r}", field=f"roles.{role}")
        rm.provider_id = normalize_provider_id(rm.provider_id)
    s.writing = data.model_dump(mode="json")
    session.flush()
    return data


# ── calls ────────────────────────────────────────────────────────────────


@dataclass
class CallScope:
    """Where a call belongs, for the log."""

    series_id: str | None = None
    book_id: str | None = None
    node_id: str | None = None
    job_id: str | None = None
    pipeline_run_id: str | None = None


@dataclass
class CallResult:
    text: str
    call_id: str
    cost_usd: float


def resolve_role(settings: WritingSettings, role: str) -> tuple[ProviderConfig, RoleModel]:
    """The provider config and model for a role (falling back to writer's model)."""
    own = settings.roles.get(role)  # type: ignore[call-overload]
    writer = settings.roles.get("writer")
    rm = own
    if rm is None or not rm.model:
        if writer is None:
            rm = None
        elif own is None:
            rm = writer
        else:
            rm = own.model_copy(update={"provider_id": writer.provider_id, "model": writer.model})
    if rm is None or not rm.model:
        raise InvalidError(f"No model is set for the {role}. Choose one in Writing → Pipeline settings.")
    pid = normalize_provider_id(rm.provider_id)
    return provider_config(pid), rm.model_copy(update={"provider_id": pid})


def call(
    db: Database,
    *,
    role: str,
    variables: dict[str, Any],
    settings: WritingSettings,
    scope: CallScope,
    json_schema: dict[str, Any] | None = None,
    client: ChatClient | None = None,
    nudge: str | None = None,
    previous: str | None = None,
) -> CallResult:
    """Render the role's active template, call Turnstile/offline, log it (AI-004)."""
    pcfg, rm = resolve_role(settings, role)

    def _prepare(s: Session) -> tuple[str, int, list[Message]]:
        tpl = active_template(s, role)
        try:
            msgs: list[Message] = [
                {"role": "system", "content": templates.render(tpl.system, **variables)},
                {"role": "user", "content": templates.render(tpl.user, **variables)},
            ]
        except Exception as exc:  # noqa: BLE001
            raise LlmError(f"The {role} template failed to render: {exc}") from exc
        if previous is not None:
            msgs.append({"role": "assistant", "content": previous})
        if nudge:
            msgs.append({"role": "user", "content": nudge})
        return tpl.id, tpl.version, msgs

    tpl_id, tpl_version, messages = db.run_sync(_prepare)
    model = rm.model or ""
    status, error, text = "ok", None, ""
    prompt_tokens = completion_tokens = latency = 0
    request_id: str | None = None
    response_id: str | None = None
    owned = client is None
    chat = client or CLIENT_FACTORY(pcfg)
    try:
        completion = chat.complete(
            model,
            messages,
            role=role,
            temperature=rm.temperature,
            max_tokens=rm.max_tokens,
            json_schema=json_schema,
        )
        text = completion.text
        prompt_tokens = completion.prompt_tokens
        completion_tokens = completion.completion_tokens
        latency = completion.latency_ms
        request_id = completion.request_id
        response_id = completion.response_id
    except LlmError as exc:
        status, error = "error", str(exc)
    finally:
        if owned and hasattr(chat, "close"):
            chat.close()

    prompt_id, base_version = templates.PROMPT_META.get(role, (role, "1"))
    prompt_version = f"{base_version}" if tpl_version == 1 else f"{base_version}.t{tpl_version}"
    call_settings = {
        "temperature": rm.temperature,
        "max_tokens": rm.max_tokens,
        "provider": pcfg.id,
    }
    inp_rate, out_rate = MODEL_PRICING.get(model, (0.0, 0.0))
    cost = (prompt_tokens * inp_rate + completion_tokens * out_rate) / 1_000_000

    def _record(s: Session) -> str:
        owner_sub = current_user_sub()
        if owner_sub is None and scope.series_id is not None:
            owner_sub = s.scalar(select(Series.owner_sub).where(Series.id == scope.series_id))
        row = LlmCall(
            owner_sub=owner_sub,
            role=role,
            prompt_id=prompt_id,
            prompt_version=prompt_version,
            template_id=tpl_id,
            template_version=tpl_version,
            model=model,
            settings=call_settings,
            request_id=request_id,
            response_id=response_id,
            messages=messages,
            response=text,
            status=status,
            error=error,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency,
            cost_usd=round(cost, 6),
            series_id=scope.series_id,
            book_id=scope.book_id,
            node_id=scope.node_id,
            job_id=scope.job_id,
            pipeline_run_id=scope.pipeline_run_id,
        )
        s.add(row)
        s.flush()
        return row.id

    call_id = db.run_sync(_record)
    if error is not None:
        raise LlmError(error, cost_usd=cost)
    return CallResult(text=text.strip(), call_id=call_id, cost_usd=cost)


def call_json(db: Database, **kw: Any) -> tuple[dict[str, Any], CallResult]:
    """``call`` expecting a JSON object; re-asks once if the reply isn't valid JSON."""
    first = call(db, **kw)
    try:
        return parse_object(first.text), first
    except BadJson:
        pass
    retry = call(
        db,
        **{
            **kw,
            "previous": first.text,
            "nudge": "Your previous reply was not valid JSON. Reply with only the JSON object.",
        },
    )
    combined = CallResult(text=retry.text, call_id=retry.call_id, cost_usd=first.cost_usd + retry.cost_usd)
    try:
        return parse_object(retry.text), combined
    except BadJson as exc:
        raise LlmError(f"The {kw['role']} didn't return valid JSON twice: {exc}", cost_usd=combined.cost_usd) from exc


# ── log & costs ──────────────────────────────────────────────────────────


def list_calls(
    session: Session,
    *,
    series_id: str | None,
    node_id: str | None,
    role: str | None,
    status: str | None,
    pipeline_run_id: str | None,
    cursor: str | None = None,
    limit: int = 50,
) -> LlmCallPage:
    q = select(LlmCall)
    sub = current_user_sub()
    if sub is not None:
        q = q.where(LlmCall.owner_sub == sub)
    for col, value in (
        (LlmCall.series_id, series_id),
        (LlmCall.node_id, node_id),
        (LlmCall.role, role),
        (LlmCall.status, status),
        (LlmCall.pipeline_run_id, pipeline_run_id),
    ):
        if value:
            q = q.where(col == value)
    total = session.scalar(select(func.count()).select_from(q.subquery())) or 0
    if cursor:
        cur = decode_cursor(cursor)
        after_id = cur.get("id")
        if after_id:
            q = q.where(LlmCall.id < after_id)
    rows = list(session.scalars(q.order_by(LlmCall.id.desc()).limit(limit + 1)))
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = encode_cursor({"id": page_rows[-1].id}) if has_more and page_rows else None
    return LlmCallPage(
        total=total,
        items=[LlmCallOut.model_validate(r) for r in page_rows],
        next_cursor=next_cursor,
    )


def costs(session: Session, series_id: str | None) -> CostsOut:
    q = select(LlmCall)
    sub = current_user_sub()
    if sub is not None:
        q = q.where(LlmCall.owner_sub == sub)
    if series_id:
        q = q.where(LlmCall.series_id == series_id)
    groups: dict[str, dict[str, list[float]]] = {
        "role": defaultdict(lambda: [0, 0, 0, 0.0]),
        "model": defaultdict(lambda: [0, 0, 0, 0.0]),
        "day": defaultdict(lambda: [0, 0, 0, 0.0]),
    }
    total = 0.0
    for c in session.scalars(q):
        total += c.cost_usd
        for name, key in (
            ("role", c.role),
            ("model", c.model),
            ("day", c.created_at.date().isoformat()),
        ):
            g = groups[name][key]
            g[0] += 1
            g[1] += c.prompt_tokens
            g[2] += c.completion_tokens
            g[3] += c.cost_usd

    def rows(name: str) -> list[CostRow]:
        return [
            CostRow(
                key=k,
                calls=int(v[0]),
                prompt_tokens=int(v[1]),
                completion_tokens=int(v[2]),
                cost_usd=round(v[3], 6),
            )
            for k, v in sorted(groups[name].items())
        ]

    return CostsOut(total_usd=round(total, 6), by_role=rows("role"), by_model=rows("model"), by_day=rows("day"))
