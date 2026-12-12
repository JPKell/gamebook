"""Tests for openWeightGym OIDC SSO, legacy jpk linking, demo seeding and multi-user isolation."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import select

from gamebook.api import create_app
from gamebook.config import Settings
from gamebook.db.base import utcnow
from gamebook.db.models import Series, User, UserSession
from gamebook.db.session import Database
from gamebook.services import llm as llm_svc
from gamebook.services.oidc import OidcService, hash_session_token


class FakeOwgProvider:
    """In-memory mock of openWeightGym's OIDC endpoints (RS256 + PKCE S256 + rotation)."""

    def __init__(self, issuer: str = "https://auth.jpk.sh", client_id: str = "owg_test") -> None:
        self.issuer = issuer
        self.client_id = client_id
        self.client_secret = "owgs_secret"
        self.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "key-1"
        self.codes: dict[str, dict[str, Any]] = {}
        self.refresh_tokens: dict[str, dict[str, Any]] = {}
        self.spent_refresh_tokens: set[str] = set()
        self.revoked: list[str] = []
        self.access_tokens: dict[str, dict[str, Any]] = {}
        self.token_counter = 0

    def _jwks(self) -> dict[str, Any]:
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.private_key.public_key()))
        jwk["kid"] = self.kid
        jwk["use"] = "sig"
        jwk["alg"] = "RS256"
        return {"keys": [jwk]}

    def issue_code(
        self, *, auth_url: str, claims: dict[str, Any], scope: str | None = None
    ) -> dict[str, str]:
        parsed = urlparse(auth_url)
        qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        assert qs["response_type"] == "code"
        assert qs["code_challenge_method"] == "S256"
        assert qs["client_id"] == self.client_id
        code = f"code_{len(self.codes) + 1}"
        self.codes[code] = {
            "challenge": qs["code_challenge"],
            "nonce": qs["nonce"],
            "redirect_uri": qs["redirect_uri"],
            "scope": scope or qs["scope"],
            "claims": claims,
        }
        return {"code": code, "state": qs["state"], "iss": self.issuer}

    def _sign_id_token(self, claims: dict[str, Any], nonce: str | None = None) -> str:
        now = int(time.time())
        payload = {
            "iss": self.issuer,
            "aud": self.client_id,
            "azp": self.client_id,
            "iat": now,
            "exp": now + 300,
            "auth_time": now,
            "sid": claims.get("sid", "sid-1"),
            **claims,
        }
        if nonce is not None:
            payload["nonce"] = nonce
        return jwt.encode(payload, self.private_key, algorithm="RS256", headers={"kid": self.kid})

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path == "/.well-known/openid-configuration":
                return httpx.Response(
                    200,
                    json={
                        "issuer": self.issuer,
                        "authorization_endpoint": f"{self.issuer}/oauth/authorize",
                        "token_endpoint": f"{self.issuer}/oauth/token",
                        "userinfo_endpoint": f"{self.issuer}/oauth/userinfo",
                        "jwks_uri": f"{self.issuer}/oauth/jwks",
                        "end_session_endpoint": f"{self.issuer}/oauth/end-session",
                        "revocation_endpoint": f"{self.issuer}/oauth/revoke",
                    },
                )
            if path == "/oauth/jwks":
                return httpx.Response(200, json=self._jwks())
            if path == "/oauth/token":
                body = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
                grant = body.get("grant_type")
                if grant == "authorization_code":
                    entry = self.codes.pop(body.get("code", ""), None)
                    if entry is None:
                        return httpx.Response(400, json={"error": "invalid_grant"})
                    verifier = body.get("code_verifier", "")
                    expected = (
                        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                        .rstrip(b"=")
                        .decode()
                    )
                    if expected != entry["challenge"]:
                        return httpx.Response(400, json={"error": "invalid_grant"})
                    self.token_counter += 1
                    access = f"lc_tok_{self.token_counter}"
                    refresh = f"owgr_tok_{self.token_counter}"
                    self.access_tokens[access] = entry["claims"]
                    self.refresh_tokens[refresh] = {
                        "claims": entry["claims"],
                        "scope": entry["scope"],
                    }
                    return httpx.Response(
                        200,
                        json={
                            "access_token": access,
                            "token_type": "Bearer",
                            "expires_in": 300,
                            "refresh_token": refresh,
                            "id_token": self._sign_id_token(entry["claims"], entry["nonce"]),
                            "scope": entry["scope"],
                        },
                    )
                if grant == "refresh_token":
                    old_ref = body.get("refresh_token", "")
                    if old_ref in self.spent_refresh_tokens or old_ref not in self.refresh_tokens:
                        return httpx.Response(400, json={"error": "invalid_grant"})
                    data = self.refresh_tokens.pop(old_ref)
                    self.spent_refresh_tokens.add(old_ref)
                    self.token_counter += 1
                    access = f"lc_tok_{self.token_counter}"
                    refresh = f"owgr_tok_{self.token_counter}"
                    self.access_tokens[access] = data["claims"]
                    self.refresh_tokens[refresh] = data
                    return httpx.Response(
                        200,
                        json={
                            "access_token": access,
                            "token_type": "Bearer",
                            "expires_in": 300,
                            "refresh_token": refresh,
                            "id_token": self._sign_id_token(data["claims"]),
                            "scope": data["scope"],
                        },
                    )
                return httpx.Response(400, json={"error": "unsupported_grant_type"})
            if path == "/oauth/userinfo":
                auth = request.headers.get("authorization", "")
                tok = auth.removeprefix("Bearer ").strip()
                claims = self.access_tokens.get(tok)
                if claims is None:
                    return httpx.Response(401, json={"error": "invalid_token"})
                return httpx.Response(200, json=claims)
            if path == "/oauth/revoke":
                body = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
                self.revoked.append(body.get("token", ""))
                return httpx.Response(200)
            return httpx.Response(404)

        return httpx.MockTransport(handler)


@pytest.fixture
def sso_env(tmp_path: Path) -> Iterator[tuple[TestClient, FakeOwgProvider, Settings]]:
    provider = FakeOwgProvider()
    settings = Settings(
        data_dir=tmp_path / "data",
        cors_origins=["http://testserver"],
        oidc_issuer=provider.issuer,
        oidc_client_id=provider.client_id,
        oidc_client_secret=provider.client_secret,
        oidc_redirect_uri="https://gamebook.jpk.sh/api/auth/callback",
        oidc_post_logout_redirect_uri="https://gamebook.jpk.sh/",
        oidc_scopes="openid profile email groups owg-models",
        session_cookie_secure=False,
    )
    http = httpx.Client(transport=provider.transport())
    oidc = OidcService(settings, http_client=http)
    app = create_app(settings, oidc_service=oidc)
    with TestClient(app) as client:
        yield client, provider, settings
    http.close()


def _sign_in(client: TestClient, provider: FakeOwgProvider, claims: dict[str, Any]) -> None:
    login = client.get("/api/auth/login", follow_redirects=False)
    assert login.status_code == 302
    params = provider.issue_code(auth_url=login.headers["location"], claims=claims)
    cb = client.get("/api/auth/callback", params=params, follow_redirects=False)
    assert cb.status_code == 302
    assert cb.headers["location"] == "/"


def test_sso_blocks_unauthenticated_and_seeds_demo_for_new_users(
    sso_env: tuple[TestClient, FakeOwgProvider, Settings],
) -> None:
    client, provider, _settings = sso_env

    # Unauthenticated requests to API fail with 401; /api/health and /api/auth/me stay open.
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/series").status_code == 401
    me = client.get("/api/auth/me").json()
    assert me == {
        "sso_enabled": True,
        "configured": True,
        "authenticated": False,
        "user": None,
    }

    # Alice signs in for the first time and automatically receives her own demo book.
    _sign_in(
        client,
        provider,
        {
            "sub": "sub-alice",
            "preferred_username": "alice",
            "name": "Alice Writer",
            "email": "alice@example.com",
            "groups": ["writers"],
        },
    )
    me_alice = client.get("/api/auth/me").json()
    assert me_alice["authenticated"] is True
    assert me_alice["user"]["username"] == "alice"
    assert me_alice["user"]["is_admin"] is False
    assert me_alice["user"]["has_models_scope"] is True

    alice_series = client.get("/api/series").json()
    assert len(alice_series) == 1
    assert alice_series[0]["key"] == "demo_series"
    alice_demo_id = alice_series[0]["id"]

    # Non-admin cannot access whole-DB checkpoints.
    assert client.get("/api/checkpoints").status_code == 403

    # Alice creates a private series.
    r = client.post("/api/series", json={"title": "Alice Private"})
    assert r.status_code == 201
    alice_private_id = r.json()["id"]

    # Bob signs in in a separate cookie jar; he gets his OWN demo book and cannot see Alice's data.
    client.cookies.clear()
    _sign_in(
        client,
        provider,
        {
            "sub": "sub-bob",
            "preferred_username": "bob",
            "name": "Bob",
            "groups": ["writers"],
        },
    )
    bob_series = client.get("/api/series").json()
    assert len(bob_series) == 1
    assert bob_series[0]["key"] == "demo_series"
    assert bob_series[0]["id"] != alice_demo_id

    # Cross-tenant access returns 404.
    assert client.get(f"/api/series/{alice_private_id}").status_code == 404
    assert client.get(f"/api/series/{alice_demo_id}").status_code == 404


def test_legacy_jpk_data_linked_on_first_sso_login(tmp_path: Path) -> None:
    # Step 1: Create legacy data while SSO is disabled (simulating pre-existing DB).
    data_dir = tmp_path / "data"
    legacy_settings = Settings(data_dir=data_dir, cors_origins=["http://testserver"])
    with TestClient(create_app(legacy_settings)) as legacy_client:
        r = legacy_client.post("/api/series", json={"key": "drobyn", "title": "Drobyn"})
        assert r.status_code == 201
        drobyn_id = r.json()["id"]

    # Step 2: Boot the app with SSO enabled.
    provider = FakeOwgProvider()
    sso_settings = Settings(
        data_dir=data_dir,
        cors_origins=["http://testserver"],
        oidc_issuer=provider.issuer,
        oidc_client_id=provider.client_id,
        oidc_client_secret=provider.client_secret,
        session_cookie_secure=False,
    )
    http = httpx.Client(transport=provider.transport())
    oidc = OidcService(sso_settings, http_client=http)
    with TestClient(create_app(sso_settings, oidc_service=oidc)) as client:
        _sign_in(
            client,
            provider,
            {
                "sub": "sub-jpk-permanent",
                "preferred_username": "jpk",
                "name": "JPK",
                "groups": ["admin"],
            },
        )
        me = client.get("/api/auth/me").json()
        assert me["user"]["is_admin"] is True
        series = client.get("/api/series").json()
        assert [s["id"] for s in series] == [drobyn_id]
        # Admin can access checkpoints.
        assert client.get("/api/checkpoints").status_code == 200

        # Verify oidc_sub is now permanently bound in DB.
        db = Database(sso_settings.database_url)
        with db.session() as s:
            u = s.scalar(select(User).where(User.oidc_sub == "sub-jpk-permanent"))
            assert u is not None
            assert u.username == "jpk"
            owned = s.get(Series, drobyn_id)
            assert owned is not None
            assert owned.owner_id == u.id
    http.close()


def test_refresh_token_rotation_and_logout_and_owg_models(
    sso_env: tuple[TestClient, FakeOwgProvider, Settings],
) -> None:
    client, provider, settings = sso_env
    _sign_in(
        client,
        provider,
        {
            "sub": "sub-jpk",
            "preferred_username": "jpk",
            "name": "JPK",
            "groups": ["admin"],
        },
    )
    raw_cookie = client.cookies.get(settings.session_cookie_name)
    assert raw_cookie is not None

    # Force access token to be expired so next request rotates the refresh token.
    db = Database(settings.database_url)
    with db.session() as s:
        us = s.scalar(
            select(UserSession).where(UserSession.token_hash == hash_session_token(raw_cookie))
        )
        assert us is not None
        old_refresh = us.refresh_token
        us.access_token_expires_at = utcnow() - timedelta(seconds=10)

    r = client.get("/api/series")
    assert r.status_code == 200
    with db.session() as s:
        us = s.scalar(
            select(UserSession).where(UserSession.token_hash == hash_session_token(raw_cookie))
        )
        assert us is not None
        assert us.refresh_token != old_refresh
        assert old_refresh in provider.spent_refresh_tokens
        current_access = us.access_token

    # Test that an OWG provider resolves the user's access token automatically.
    p = client.post(
        "/api/llm/providers",
        json={
            "name": "OWG",
            "kind": "openai",
            "base_url": settings.owg_models_url,
            "api_key_env": "OWG_ACCESS_TOKEN",
        },
    )
    assert p.status_code == 201
    assert p.json()["api_key_present"] is True
    assert current_access is not None
    assert current_access.startswith("lc_tok_")

    # Verify provider config receives the user's owg-models token via auth context.
    with db.session() as s:
        from gamebook.db.models import LlmProvider
        from gamebook.services.auth_context import AuthContext, auth_scope

        prov = s.get(LlmProvider, p.json()["id"])
        assert prov is not None
        with auth_scope(AuthContext(user_id="u", token_resolver=lambda: current_access)):
            assert llm_svc.config(prov).api_key == current_access

    # Logout revokes token, deletes session, and returns end-session URL.
    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    logout_url = out.json()["logout_url"]
    assert logout_url.startswith("https://auth.jpk.sh/oauth/end-session?")
    assert "post_logout_redirect_uri=" in logout_url
    assert len(provider.revoked) == 1
    assert client.get("/api/series").status_code == 401
