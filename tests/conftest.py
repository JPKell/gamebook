"""Pytest fixtures on a throwaway PostgreSQL 18 database (TEST-002)."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool
from suite_auth import SuiteUser
from suite_auth.fastapi import admin_user, current_user
from suite_common.db import Base
from suite_common.errors import Forbidden

from app import models as _models  # noqa: F401
from app.main import build
from app.settings import Settings

DB_URL = os.environ.get("TEST_DATABASE_URL")


def _require_db_url() -> str:
    if not DB_URL:
        if os.environ.get("CI"):
            pytest.fail("TEST_DATABASE_URL is not set in CI")
        pytest.skip("TEST_DATABASE_URL is not set; run `make test`")
    return DB_URL


@pytest.fixture(scope="session")
def _pg_schema() -> str | None:
    """Create all tables once per test session on the throwaway Postgres."""
    if not DB_URL:
        return None
    engine = create_async_engine(DB_URL, poolclass=NullPool)

    async def _init() -> None:
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
            await conn.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(_init())
    return DB_URL


def _truncate_all(url: str) -> None:
    engine = create_async_engine(url, poolclass=NullPool)
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)

    async def _clean() -> None:
        async with engine.begin() as conn:
            if tables:
                await conn.execute(text(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE"))
        await engine.dispose()

    asyncio.run(_clean())


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep repo .env variables from leaking into suite settings during tests."""
    for key in list(os.environ):
        if key in ("SESSION_SECRET", "DATABASE_URL", "OIDC_CLIENT_SECRET", "SERVICE_TOKEN") or key.startswith(
            ("GAMEBOOK_OIDC_", "OIDC_", "SUITE_")
        ):
            monkeypatch.delenv(key, raising=False)
    yield


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    secret = tmp_path / "session_secret"
    secret.write_text("s" * 40)
    return Settings(
        app_name="gamebook",
        public_url="https://gamebook.jpk.sh",  # type: ignore[arg-type]
        env="test",
        oidc_client_id="gamebook",
        session_secret_file=secret,
        data_dir=tmp_path / "data",
    )


def make_test_engine() -> AsyncEngine:
    return create_async_engine(_require_db_url(), poolclass=NullPool)


def make_test_app(
    settings: Settings,
    *,
    sub: str = "u_test",
    groups: list[str] | None = None,
    auto_seed_demo: bool = False,
) -> tuple[object, dict[str, object]]:
    engine = make_test_engine()
    app = build(settings, engine, auto_seed_demo=auto_seed_demo)
    who: dict[str, object] = {"sub": sub, "groups": ["admins"] if groups is None else groups}

    def _user() -> SuiteUser:
        return SuiteUser(
            sub=str(who["sub"]),
            name="Test User",
            groups=list(who["groups"]),  # type: ignore[arg-type]
        )

    def _admin() -> SuiteUser:
        u = _user()
        if not u.is_admin(settings.app_name):
            raise Forbidden()
        return u

    app.dependency_overrides[current_user] = _user
    app.dependency_overrides[admin_user] = _admin
    return app, who


@pytest.fixture
def client(settings: Settings, _pg_schema: str | None) -> Iterator[TestClient]:
    url = _require_db_url()
    _truncate_all(url)
    app, who = make_test_app(settings)
    with TestClient(app, base_url="https://gamebook.jpk.sh") as c:  # type: ignore[arg-type]
        c.who = who  # type: ignore[attr-defined]
        c.raw = TestClient(  # type: ignore[attr-defined]
            build(settings, make_test_engine(), auto_seed_demo=False),
            base_url="https://gamebook.jpk.sh",
        )
        yield c
