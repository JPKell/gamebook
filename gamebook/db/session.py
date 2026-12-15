"""Async SQLAlchemy 2 + asyncpg database handle with sync-service bridge.

Every FastAPI route runs inside ``await db.run(fn)`` using ``AsyncSession.run_sync`` so the
existing synchronous domain services execute on the single ``asyncpg`` pool in the same
transaction as ``suite_outbox`` event writes. Background worker threads call ``db.run_sync(fn)``,
which dispatches onto the application's running event loop while preserving ``AuthContext``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TypeVar

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from gamebook.services.auth_context import AuthContext, auth_scope, get_auth

T = TypeVar("T")


def after_commit(session: Session, fn: Callable[[], None]) -> None:
    """Register a callback to run once the enclosing ``Database.run`` transaction commits."""
    session.info.setdefault("_after_commit", []).append(fn)


class Database:
    """Owns the async engine, session factory and event loop reference for one database."""

    def __init__(
        self,
        engine: AsyncEngine,
        factory: async_sessionmaker[AsyncSession],
        *,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> None:
        self.engine = engine
        self.factory = factory
        self._loop = loop

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def run(self, fn: Callable[[Session], T], *, auth: AuthContext | None = None) -> T:
        """Execute ``fn(sync_session)`` inside one asyncpg transaction."""
        ctx = auth if auth is not None else get_auth()
        callbacks: list[Callable[[], None]] = []

        def _wrapped(session: Session) -> T:
            with auth_scope(ctx):
                res = fn(session)
            callbacks.extend(session.info.pop("_after_commit", []))
            return res

        async with self.factory() as async_session, async_session.begin():
            result = await async_session.run_sync(_wrapped)
        if callbacks:
            with auth_scope(ctx):
                for cb in callbacks:
                    cb()
        return result

    def run_sync(self, fn: Callable[[Session], T]) -> T:
        """Bridge for background worker threads and synchronous CLI/test helpers."""
        ctx = get_auth()
        coro = self.run(fn, auth=ctx)
        if self._loop is not None and self._loop.is_running():
            return asyncio.run_coroutine_threadsafe(coro, self._loop).result()
        return asyncio.run(coro)

    async def ping(self) -> bool:
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001
            return False
        return True

    async def dispose(self) -> None:
        await self.engine.dispose()
