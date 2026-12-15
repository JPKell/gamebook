"""Minimum bar (docs/testing.md): start, health shape, auth on every route, owner checks, events, redaction."""

from __future__ import annotations

import asyncio
import re

from sqlalchemy import select
from suite_common.events import OutboxRow
from suite_common.testing import assert_no_secrets_logged
from suite_schemas import parse_event

from tests.conftest import make_test_engine

SAMPLE_ID = "0193b7e0-0000-7000-8000-000000000001"

PUBLIC = {
    "/health",
    "/health/ready",
    "/auth/login",
    "/auth/callback",
    "/api/v1/openapi.json",
    "/api/v1/docs",
    "/docs/oauth2-redirect",
}


def test_health_shape(client) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    body = client.get("/health/ready").json()
    assert {"status", "service", "version", "standards", "uptime_s", "time", "checks"} <= body.keys()
    assert body["checks"]["database"]["status"] == "ok"


def test_every_route_needs_sign_in(client) -> None:
    """TEST-004: walk app.openapi()["paths"] and verify every non-public route returns 401."""
    checked = 0
    for path, ops in client.raw.app.openapi()["paths"].items():
        if path in PUBLIC or not path.startswith(("/api", "/auth")):
            continue
        for method in ops:
            r = client.raw.request(method.upper(), re.sub(r"\{[^}]+\}", SAMPLE_ID, path))
            assert r.status_code == 401, f"{method} {path} answered {r.status_code} without sign-in"
            assert r.json()["error"]["code"] == "unauthenticated"
            checked += 1
    assert checked >= 100, f"expected >= 100 protected routes, found {checked}"


def test_owner_isolation_and_events(client) -> None:
    """Owner checks return 404 not_found for foreign rows; mutations emit valid outbox events (TEST-003)."""
    r = client.post("/api/v1/series", json={"title": "Owned Series"})
    assert r.status_code == 201
    series_id = r.json()["id"]

    rb = client.post(f"/api/v1/series/{series_id}/books", json={"title": "Owned Book"})
    assert rb.status_code == 201
    book_id = rb.json()["id"]

    # Another user cannot read or mutate the series or book.
    client.who["sub"] = "u_other"
    assert client.get(f"/api/v1/series/{series_id}").status_code == 404
    assert client.get(f"/api/v1/series/{series_id}").json()["error"]["code"] == "not_found"
    assert client.get(f"/api/v1/books/{book_id}").status_code == 404
    assert client.get("/api/v1/series").json() == []

    # Verify transactional outbox rows validate against suite-schemas (TEST-003).
    async def _read_outbox():
        eng = make_test_engine()
        try:
            async with eng.connect() as conn:
                rows = (await conn.execute(select(OutboxRow))).mappings().all()
                return list(rows)
        finally:
            await eng.dispose()

    rows = asyncio.run(_read_outbox())
    subjects = {row["subject"] for row in rows}
    assert "suite.gamebook.series.created" in subjects
    assert "suite.gamebook.book.created" in subjects
    for row in rows:
        env = parse_event(row["payload"])
        assert env.source == "gamebook"
        assert env.sensitivity == "s1"


def test_validation_error_shape(client) -> None:
    r = client.post("/api/v1/series", json={"title": ""})
    assert r.status_code == 422
    body = r.json()
    assert body["error"]["code"] == "validation_failed"
    assert "request_id" in body["error"]


def test_admin_route_forbids_non_admin(client) -> None:
    client.who["groups"] = ["users"]
    r = client.get("/api/v1/checkpoints")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "forbidden"


def test_no_secrets_logged() -> None:
    assert_no_secrets_logged()
