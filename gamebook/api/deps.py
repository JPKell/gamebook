"""FastAPI dependencies wired to suite-auth and the asyncpg Database."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy.exc import MissingGreenlet
from sqlalchemy.util import await_only
from suite_auth import AdminUser, CurrentUser, SuiteAuth, SuiteUser
from suite_auth.sessions import SessionRow

from app.settings import Settings
from gamebook.db.session import Database
from gamebook.services.assets import Store
from gamebook.services.auth_context import AuthContext, auth_scope
from gamebook.services.demo import seed_demo_for_user


def blocking_resolver(
    fetch: Callable[[], Coroutine[Any, Any, str | None]],
    loop: asyncio.AbstractEventLoop,
    fallback: str | None,
) -> Callable[[], str | None]:
    """A synchronous token lookup that works wherever service code runs.

    On the event loop's own thread (inside ``Database.run``) blocking on the loop would deadlock,
    so the coroutine is awaited through SQLAlchemy's greenlet. From a worker thread it is handed
    to the loop. With no running loop it runs on its own.
    """
    loop_thread = threading.get_ident()

    def resolve() -> str | None:
        if threading.get_ident() == loop_thread:
            coro = fetch()
            try:
                return await_only(coro)
            except MissingGreenlet:
                coro.close()
                return fallback
        if loop.is_running():
            return asyncio.run_coroutine_threadsafe(fetch(), loop).result(timeout=15)
        return asyncio.run(fetch())

    return resolve


def get_database(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


async def _fresh_session_token(suite_auth: SuiteAuth, id_hash: str) -> str | None:
    async with suite_auth.store.factory() as db:
        row = await db.get(SessionRow, id_hash)
        if row is None:
            return None
        session = suite_auth.store._to_session(row)  # noqa: SLF001
    if session is None:
        return None
    if not session.tokens.expiring():
        return session.tokens.access_token
    async with suite_auth._locks[id_hash]:  # noqa: SLF001
        tokens = await suite_auth.store.refresh_tokens(id_hash, suite_auth.issuer.refresh)
    return tokens.access_token if tokens is not None else None


async def require_auth_context(
    request: Request,
    user: CurrentUser,
) -> AsyncIterator[SuiteUser]:
    """Bind per-request AuthContext (owner_sub, admin flag, Turnstile token resolver)
    and seed the one-time starter demo book for first-time users."""
    settings: Settings = request.app.state.settings
    db: Database = request.app.state.db
    suite_auth: SuiteAuth | None = getattr(request.app.state, "suite_auth", None)

    authz = request.headers.get("authorization", "")
    bearer_token = authz[7:].strip() if authz.lower().startswith("bearer ") else None
    suite_session = getattr(request.state, "suite_session", None)
    session_id_hash: str | None = suite_session.id_hash if suite_session is not None else None
    initial_token: str | None = (
        bearer_token
        if bearer_token is not None
        else (suite_session.tokens.access_token if suite_session is not None else None)
    )
    if bearer_token is not None or session_id_hash is None or suite_auth is None:
        fixed = bearer_token if bearer_token is not None else initial_token

        def resolve_token() -> str | None:
            return fixed

    else:
        auth, id_hash = suite_auth, session_id_hash
        resolve_token = blocking_resolver(
            lambda: _fresh_session_token(auth, id_hash), asyncio.get_running_loop(), initial_token
        )

    ctx = AuthContext(
        owner_sub=user.sub,
        is_admin=user.is_admin(settings.app_name),
        token_resolver=resolve_token,
        suite_api_url=str(settings.suite_api_url).rstrip("/") if settings.suite_api_url else None,
        suite_ca_file=str(settings.suite_ca_file) if settings.suite_ca_file else None,
    )

    seeded: set[str] = request.app.state.demo_seeded_subs
    if user.sub not in seeded and getattr(request.app.state, "auto_seed_demo", True):
        store = Store(settings.data_dir / "assets")
        await db.run(lambda s: seed_demo_for_user(s, store, user.sub), auth=ctx)
        seeded.add(user.sub)

    with auth_scope(ctx):
        yield user


DatabaseDep = Annotated[Database, Depends(get_database)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
UserDep = Annotated[SuiteUser, Depends(require_auth_context)]
AdminDep = AdminUser
