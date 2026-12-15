"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles

from gamebook import __version__
from gamebook.api.errors import ErrorResponse, install_error_handlers
from gamebook.api.routers import (
    art,
    assist,
    auth,
    books,
    entities,
    health,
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
from gamebook.config import Settings, get_settings
from gamebook.db import migrate
from gamebook.db.session import Database
from gamebook.logging_setup import configure_logging
from gamebook.services import playtest as playtest_svc
from gamebook.services import simpool
from gamebook.services.auth_context import AuthContext, auth_scope
from gamebook.services.oidc import OidcService, ensure_legacy_owner_linked

log = logging.getLogger(__name__)

API_PREFIX = "/api"


def _operation_id(route: APIRoute) -> str:
    # Stable, readable operation ids (= Python function names) for the
    # generated TypeScript client.
    return route.name


def create_app(
    settings: Settings | None = None,
    *,
    database: Database | None = None,
    oidc_service: OidcService | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        if settings.auto_migrate and database is None:
            migrate.upgrade(settings.database_url)
        app.state.db = database or Database(settings.database_url)
        app.state.oidc = oidc_service or OidcService(settings)
        if settings.sso_enabled:
            with app.state.db.session() as s:
                ensure_legacy_owner_linked(s, settings.legacy_owner_username)
            if not settings.sso_configured:
                log.warning(
                    "SSO is enabled (issuer=%s) but GAMEBOOK_OIDC_CLIENT_ID is not configured yet",
                    settings.oidc_issuer,
                )
        app.state.jobs = playtest_svc.Runner(app.state.db)
        if recovered := app.state.jobs.recover():
            playtest_svc.recover(app.state.db)
            log.warning("Marked %d interrupted job(s) as failed", recovered)
        log.info("Gamebook Studio started", extra={"version": __version__})
        try:
            yield
        finally:
            app.state.jobs.shutdown()
            simpool.shutdown()
            if oidc_service is None:
                app.state.oidc.close()
            if database is None:
                app.state.db.dispose()

    app = FastAPI(
        title="Gamebook Studio",
        version=__version__,
        lifespan=lifespan,
        generate_unique_id_function=_operation_id,
        responses={500: {"model": ErrorResponse}},
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_error_handlers(app)

    if settings.sso_enabled:
        _install_auth_middleware(app, settings)

    for module in (
        health,
        auth,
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
        app.include_router(module.router, prefix=API_PREFIX)

    if settings.frontend_dist is not None:
        _mount_frontend(app, settings.frontend_dist)
    return app


def _is_public_api_path(path: str) -> bool:
    return (
        path == f"{API_PREFIX}/health"
        or path == f"{API_PREFIX}/auth"
        or path.startswith(f"{API_PREFIX}/auth/")
    )


def _install_auth_middleware(app: FastAPI, settings: Settings) -> None:
    @app.middleware("http")
    async def sso_auth_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if (
            request.method == "OPTIONS"
            or not (path == API_PREFIX or path.startswith(API_PREFIX + "/"))
            or _is_public_api_path(path)
        ):
            return await call_next(request)

        raw_token = request.cookies.get(settings.session_cookie_name)
        oidc: OidcService = request.app.state.oidc
        db: Database = request.app.state.db
        authenticated = await run_in_threadpool(oidc.authenticate_session, db, raw_token)
        if authenticated is None:
            resp = JSONResponse(
                status_code=401,
                content={"detail": "Authentication required", "code": "unauthenticated"},
            )
            if raw_token:
                resp.delete_cookie(
                    key=settings.session_cookie_name,
                    path="/",
                    secure=settings.session_cookie_secure,
                    httponly=True,
                    samesite="lax",
                )
            return resp

        user, user_session = authenticated
        sid = user_session.id

        def resolve_token() -> str | None:
            return oidc.get_owg_models_token(db, sid)

        ctx = AuthContext(
            user_id=user.id,
            is_admin=user.is_admin,
            session_id=sid,
            token_resolver=resolve_token,
        )
        with auth_scope(ctx):
            return await call_next(request)


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built SPA.

    Implemented as a 404 fallback rather than a catch-all route so API method
    semantics stay intact (e.g. POST to an unknown /api path is 404, not 405).
    """
    dist = dist.resolve()
    index = dist / "index.html"
    if not index.is_file():
        log.warning("frontend_dist has no index.html; not serving UI", extra={"dist": str(dist)})
        return
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.middleware("http")
    async def spa_fallback(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        path = request.url.path
        if (
            response.status_code != 404
            or request.method not in ("GET", "HEAD")
            or path == API_PREFIX
            or path.startswith(API_PREFIX + "/")
        ):
            return response
        candidate = (dist / path.lstrip("/")).resolve()
        if candidate.is_file() and candidate.is_relative_to(dist):
            return FileResponse(candidate)
        return FileResponse(index)
