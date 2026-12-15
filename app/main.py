"""Entry point: `uvicorn app.main:app`. Everything standard comes from suite-backend-common and suite-auth."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, FastAPI
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncEngine
from suite_auth import SuiteAuth
from suite_common import create_app, mount_spa
from suite_common.db import create_engine, database_check, session_factory
from suite_common.events import JetStreamPublisher, events_check, relay_forever
from suite_common.health import models_check
from suite_common.http import suite_client

from app import __version__
from app import models as _models  # noqa: F401 - register ORM tables on Base.metadata
from app.settings import Settings
from gamebook.api.deps import require_auth_context
from gamebook.api.errors import install_domain_error_handlers
from gamebook.api.routers import (
    art,
    assist,
    books,
    entities,
    history,
    llm,
    mechanics,
    nodes,
    outline,
    playtest,
    printing,
    series,
    tools,
    writing,
)
from gamebook.db.session import Database
from gamebook.services import playtest as playtest_svc
from gamebook.services import simpool

log = logging.getLogger("gamebook.main")

API_PREFIX = "/api/v1"
MAX_BODY_BYTES = 100 * 1024 * 1024  # 100 MiB (40 MiB images + series zip imports)


def _operation_id(route: APIRoute) -> str:
    # Stable, readable operation ids (= Python function names) for openapi-typescript.
    return route.name


def build(
    settings: Settings | None = None,
    engine: AsyncEngine | None = None,
    *,
    auto_seed_demo: bool = True,
) -> FastAPI:
    settings = settings or Settings(app_version=__version__)  # type: ignore[call-arg]
    engine = engine or create_engine(settings)
    sessions = session_factory(engine)
    db = Database(engine, sessions)
    jobs = playtest_svc.Runner(db)

    checks = [database_check(engine)]
    if settings.suite_api_url:
        checks.append(models_check(lambda: suite_client(settings), str(settings.suite_api_url)))

    background = []
    if settings.suite_events_url:
        publisher = JetStreamPublisher(
            settings.suite_events_url,
            str(settings.suite_events_creds_file or "") or None,
            str(settings.suite_ca_file) if settings.suite_ca_file else None,
        )
        background.append(lambda: relay_forever(sessions, publisher))
        checks.append(events_check(sessions))  # EVT-008: report when events stop leaving

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db.attach_loop(asyncio.get_running_loop())
        try:
            recovered = await jobs.recover()
            if recovered:
                await playtest_svc.recover(db)
                log.warning("Marked %d interrupted job(s) as failed", recovered)
        except Exception:  # noqa: BLE001 - OpenAPI generation / unmigrated scratch DB
            log.debug("Job recovery skipped at startup", exc_info=True)
        log.info("Gamebook Studio started", extra={"event": "app.started", "version": __version__})
        try:
            yield
        finally:
            await asyncio.to_thread(jobs.shutdown)
            await asyncio.to_thread(simpool.shutdown)
            await db.dispose()

    # CodeMirror 6 + React Flow use style sheets via nonce and inline style attributes for layout
    # transforms; print/sample previews render in same-origin / blob iframes.
    csp_extra = {
        "style-src-attr": "'unsafe-inline'",
        "frame-src": "'self' blob:",
    }
    app = create_app(
        settings,
        checks=checks,
        lifespan=lifespan,
        background=background,
        max_body_bytes=MAX_BODY_BYTES,
        csp_extra=csp_extra,
        style_nonce=True,
    )
    app.router.generate_unique_id_function = _operation_id
    install_domain_error_handlers(app)

    app.state.db = db
    app.state.sessions = sessions
    app.state.jobs = jobs
    app.state.demo_seeded_subs = set()
    app.state.auto_seed_demo = auto_seed_demo

    SuiteAuth(settings, sessions).install(app)

    api = APIRouter(
        prefix=API_PREFIX,
        dependencies=[Depends(require_auth_context)],
        generate_unique_id_function=_operation_id,
    )
    for module in (
        art,
        printing,
        series,
        books,
        nodes,
        entities,
        history,
        mechanics,
        outline,
        playtest,
        llm,
        writing,
        assist,
        tools,
    ):
        api.include_router(module.router)
    app.include_router(api)

    web_dir = settings.studio_web_dir()
    if web_dir.is_dir():
        mount_spa(app, web_dir)
    return app


def __getattr__(name: str):  # lazy, so importing the module in tests does not need env vars
    if name == "app":
        return build()
    raise AttributeError(name)
