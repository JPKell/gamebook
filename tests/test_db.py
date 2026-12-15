"""Database and Alembic migration tests against throwaway Postgres 18 (DATA-001..003)."""

from __future__ import annotations

import asyncio

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select
from sqlalchemy.orm import Session
from suite_common.db import Base, session_factory

from app import models as _models  # noqa: F401
from gamebook.db.models import Series
from gamebook.db.repository import NotFoundError, Repository
from gamebook.db.session import Database
from tests.conftest import _truncate_all, make_test_engine


class SeriesRepo(Repository[Series]):
    model = Series


def test_repository_crud_and_rollback(_pg_schema: str | None) -> None:
    if not _pg_schema:
        pytest.skip("TEST_DATABASE_URL is not set")
    _truncate_all(_pg_schema)
    engine = make_test_engine()
    db = Database(engine, session_factory(engine))

    def _add(s: Session) -> str:
        repo = SeriesRepo(s)
        row = repo.add(Series(owner_sub="u_1", key="k1", title="One"))
        repo.add(Series(owner_sub="u_1", key="k2", title="Two"))
        assert len(row.id) == 36
        assert row.created_at is not None
        return row.id

    sid = db.run_sync(_add)

    def _check_and_delete(s: Session) -> None:
        repo = SeriesRepo(s)
        assert repo.count() == 2
        assert len(repo.list(limit=1)) == 1
        repo.delete(repo.require(sid))

    db.run_sync(_check_and_delete)

    def _missing(s: Session) -> None:
        repo = SeriesRepo(s)
        assert repo.get(sid) is None
        with pytest.raises(NotFoundError):
            repo.require(sid)

    db.run_sync(_missing)

    def _fail(s: Session) -> None:
        s.add(Series(owner_sub="u_1", key="k3", title="Rolled Back"))
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        db.run_sync(_fail)

    assert db.run_sync(lambda s: len(list(s.scalars(select(Series))))) == 1
    assert asyncio.run(db.ping()) is True
    asyncio.run(db.dispose())


def test_models_match_schema(_pg_schema: str | None) -> None:
    if not _pg_schema:
        pytest.skip("TEST_DATABASE_URL is not set")
    engine = make_test_engine()

    async def _check() -> list[object]:
        async with engine.connect() as conn:
            return await conn.run_sync(
                lambda sync_conn: compare_metadata(MigrationContext.configure(sync_conn), Base.metadata)
            )

    try:
        assert asyncio.run(_check()) == []
    finally:
        asyncio.run(engine.dispose())
