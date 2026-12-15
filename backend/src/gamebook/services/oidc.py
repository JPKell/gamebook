"""OpenID Connect SSO service for openWeightGym (Authorization Code + PKCE S256).

Implements discovery, RS256 JWKS signature verification, state/nonce/iss checks,
serialized refresh-token rotation, user provisioning (including legacy ``jpk``
account linking and demo book cloning), logout/revocation, and ``owg-models``
access-token resolution.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from jwt import PyJWK
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from gamebook.config import Settings
from gamebook.db.base import utcnow
from gamebook.db.models import Job, LlmCall, OidcAuthState, Series, User, UserSession
from gamebook.db.session import Database
from gamebook.services import demo
from gamebook.services.assets import Store

log = logging.getLogger(__name__)

DISCOVERY_TTL_S = 300.0
JWKS_TTL_S = 300.0
AUTH_STATE_TTL_S = 600
REFRESH_LEEWAY_S = 30


class OidcError(Exception):
    """Base error for OIDC operations."""

    def __init__(self, message: str, *, code: str = "oidc_error", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class OidcUnavailableError(OidcError):
    """Raised when openWeightGym SSO is disabled or returning 503."""

    def __init__(self, message: str = "Single sign-on is temporarily unavailable") -> None:
        super().__init__(message, code="sso_unavailable", status=503)


class OidcCallbackError(OidcError):
    """Raised when the OIDC callback fails validation or the provider returned an error."""


class SessionRevokedError(OidcError):
    """Raised when a refresh token is rejected (invalid_grant) and the user must sign in again."""

    def __init__(self, message: str = "Session expired or revoked") -> None:
        super().__init__(message, code="session_revoked", status=401)


@dataclass(frozen=True)
class OidcDiscovery:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    userinfo_endpoint: str
    jwks_uri: str
    end_session_endpoint: str | None = None
    revocation_endpoint: str | None = None


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _pkce_challenge(verifier: str) -> str:
    return _b64url(hashlib.sha256(verifier.encode("ascii")).digest())


def sanitize_next_path(next_path: str | None) -> str:
    """Allow only local relative paths to prevent open redirects."""
    if not next_path:
        return "/"
    trimmed = next_path.strip()
    if not trimmed.startswith("/") or trimmed.startswith("//") or "\\" in trimmed:
        return "/"
    return trimmed


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class OidcService:
    """Thread-safe openWeightGym OIDC client and session manager."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings
        self._http = http_client or httpx.Client(timeout=15.0, follow_redirects=False)
        self._owns_http = http_client is None
        self._discovery: OidcDiscovery | None = None
        self._discovery_at: float = 0.0
        self._discovery_lock = threading.Lock()
        self._jwks: dict[str, PyJWK] = {}
        self._jwks_at: float = 0.0
        self._jwks_lock = threading.Lock()
        self._refresh_locks: dict[str, threading.Lock] = {}
        self._refresh_locks_guard = threading.Lock()

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def _session_lock(self, session_id: str) -> threading.Lock:
        with self._refresh_locks_guard:
            lock = self._refresh_locks.get(session_id)
            if lock is None:
                lock = threading.Lock()
                self._refresh_locks[session_id] = lock
            return lock

    def _issuer_base(self) -> str:
        if not self.settings.oidc_issuer:
            raise OidcUnavailableError("SSO issuer is not configured")
        return self.settings.oidc_issuer.rstrip("/")

    def get_discovery(self, *, force: bool = False) -> OidcDiscovery:
        now = time.monotonic()
        with self._discovery_lock:
            if (
                not force
                and self._discovery is not None
                and now - self._discovery_at < DISCOVERY_TTL_S
            ):
                return self._discovery
            url = f"{self._issuer_base()}/.well-known/openid-configuration"
            try:
                res = self._http.get(url)
            except httpx.HTTPError as exc:
                raise OidcUnavailableError(f"Could not reach SSO issuer: {exc}") from exc
            if res.status_code == 503:
                raise OidcUnavailableError("Single sign-on is temporarily unavailable")
            if res.status_code >= 400:
                raise OidcUnavailableError(f"OIDC discovery failed with HTTP {res.status_code}")
            data = res.json()
            disc = OidcDiscovery(
                issuer=str(data["issuer"]).rstrip("/"),
                authorization_endpoint=str(data["authorization_endpoint"]),
                token_endpoint=str(data["token_endpoint"]),
                userinfo_endpoint=str(data["userinfo_endpoint"]),
                jwks_uri=str(data["jwks_uri"]),
                end_session_endpoint=data.get("end_session_endpoint"),
                revocation_endpoint=data.get("revocation_endpoint"),
            )
            self._discovery = disc
            self._discovery_at = now
            return disc

    def _get_jwk(self, jwks_uri: str, kid: str | None) -> PyJWK:
        now = time.monotonic()
        with self._jwks_lock:
            if (
                self._jwks
                and now - self._jwks_at < JWKS_TTL_S
                and (kid is None or kid in self._jwks)
            ):
                if kid is not None:
                    return self._jwks[kid]
                return next(iter(self._jwks.values()))

            try:
                res = self._http.get(jwks_uri)
            except httpx.HTTPError as exc:
                raise OidcUnavailableError(f"Could not fetch JWKS: {exc}") from exc
            if res.status_code == 503:
                raise OidcUnavailableError("Single sign-on JWKS is temporarily unavailable")
            if res.status_code >= 400:
                raise OidcError(f"JWKS request failed with HTTP {res.status_code}", status=502)
            keys = res.json().get("keys") or []
            parsed: dict[str, PyJWK] = {}
            for idx, key_data in enumerate(keys):
                if key_data.get("use") not in (None, "sig"):
                    continue
                jwk = PyJWK.from_dict(key_data)
                k = str(key_data.get("kid") or f"_idx_{idx}")
                parsed[k] = jwk
            if not parsed:
                raise OidcError("No signing keys published by OIDC issuer", status=502)
            self._jwks = parsed
            self._jwks_at = now
            if kid is not None:
                if kid not in self._jwks:
                    raise OidcCallbackError(f"Unknown signing key id {kid!r}")
                return self._jwks[kid]
            return next(iter(self._jwks.values()))

    def verify_id_token(
        self,
        id_token: str,
        disc: OidcDiscovery,
        *,
        expected_nonce: str | None = None,
    ) -> dict[str, Any]:
        if not self.settings.oidc_client_id:
            raise OidcUnavailableError("OIDC client ID is not configured")
        try:
            header = jwt.get_unverified_header(id_token)
        except jwt.PyJWTError as exc:
            raise OidcCallbackError(f"Invalid ID token header: {exc}") from exc
        if header.get("alg") != "RS256":
            raise OidcCallbackError(f"Unsupported ID token algorithm: {header.get('alg')}")
        jwk = self._get_jwk(disc.jwks_uri, header.get("kid"))
        try:
            claims: dict[str, Any] = jwt.decode(
                id_token,
                jwk.key,
                algorithms=["RS256"],
                audience=self.settings.oidc_client_id,
                issuer=disc.issuer,
                options={"require": ["sub", "iss", "aud", "exp", "iat"]},
                leeway=30,
            )
        except jwt.PyJWTError as exc:
            raise OidcCallbackError(f"ID token verification failed: {exc}") from exc
        if expected_nonce is not None and claims.get("nonce") != expected_nonce:
            raise OidcCallbackError("ID token nonce mismatch")
        return claims

    def _client_auth(self, form: dict[str, str]) -> tuple[dict[str, str], tuple[str, str] | None]:
        client_id = (self.settings.oidc_client_id or "").strip()
        client_secret = (self.settings.oidc_client_secret or "").strip()
        if client_secret:
            return form, (client_id, client_secret)
        return {**form, "client_id": client_id}, None

    def _post_form(self, url: str, form: dict[str, str]) -> httpx.Response:
        body, basic = self._client_auth(form)
        if basic is not None:
            return self._http.post(url, data=body, auth=basic)
        return self._http.post(url, data=body)

    def start_login(
        self,
        session: Session,
        *,
        next_path: str | None = None,
        prompt: str | None = None,
        login_hint: str | None = None,
    ) -> str:
        if not self.settings.sso_configured:
            raise OidcUnavailableError(
                "SSO is not configured yet (set GAMEBOOK_OIDC_CLIENT_ID and GAMEBOOK_OIDC_CLIENT_SECRET)"
            )
        disc = self.get_discovery()
        now = utcnow()
        # Clean up expired in-flight auth states.
        session.execute(delete(OidcAuthState).where(OidcAuthState.expires_at < now))

        state = _b64url(secrets.token_bytes(32))
        nonce = _b64url(secrets.token_bytes(32))
        verifier = _b64url(secrets.token_bytes(64))
        challenge = _pkce_challenge(verifier)
        safe_next = sanitize_next_path(next_path)

        session.add(
            OidcAuthState(
                state=state,
                nonce=nonce,
                code_verifier=verifier,
                next_path=safe_next,
                created_at=now,
                expires_at=now + timedelta(seconds=AUTH_STATE_TTL_S),
            )
        )
        session.flush()

        params: dict[str, str] = {
            "client_id": (self.settings.oidc_client_id or "").strip(),
            "redirect_uri": self.settings.oidc_redirect_uri,
            "response_type": "code",
            "scope": self.settings.oidc_scopes,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "nonce": nonce,
        }
        if prompt in ("none", "login", "consent"):
            params["prompt"] = prompt
        if login_hint:
            params["login_hint"] = login_hint[:512]
        return f"{disc.authorization_endpoint}?{urlencode(params)}"

    def _fetch_userinfo(self, disc: OidcDiscovery, access_token: str) -> dict[str, Any]:
        try:
            res = self._http.get(
                disc.userinfo_endpoint,
                headers={"Authorization": f"Bearer {access_token}"},
            )
        except httpx.HTTPError as exc:
            log.warning("OIDC userinfo request failed: %s", exc)
            return {}
        if res.status_code == 401:
            raise OidcCallbackError("Access token rejected by userinfo endpoint")
        if res.status_code >= 400:
            log.warning("OIDC userinfo returned HTTP %d", res.status_code)
            return {}
        data = res.json()
        return data if isinstance(data, dict) else {}

    def _check_allowed_groups(self, groups: list[str]) -> None:
        allowed = [g.strip() for g in self.settings.oidc_allowed_groups if g.strip()]
        if not allowed:
            return
        if not set(groups).intersection(allowed):
            raise OidcCallbackError(
                "Your account is not in an allowed group for Gamebook Studio",
                code="access_denied",
                status=403,
            )

    def _is_admin(self, username: str, groups: list[str]) -> bool:
        if username.lower() == self.settings.legacy_owner_username.lower():
            return True
        admin_groups = {g.strip().lower() for g in self.settings.oidc_admin_groups if g.strip()}
        return any(g.lower() in admin_groups for g in groups)

    def _upsert_user(self, session: Session, store: Store, claims: dict[str, Any]) -> User:
        sub = str(claims["sub"])
        username = str(claims.get("preferred_username") or claims.get("name") or sub)
        display_name = str(claims.get("name") or username)
        email_raw = claims.get("email")
        email = str(email_raw) if email_raw else None
        raw_groups = claims.get("groups") or []
        groups = [str(g) for g in raw_groups] if isinstance(raw_groups, list) else []

        self._check_allowed_groups(groups)
        now = utcnow()

        user = session.scalar(select(User).where(User.oidc_sub == sub))
        if user is None:
            # Link pre-seeded legacy user (e.g. `jpk`) on their first OIDC login.
            user = session.scalar(
                select(User).where(
                    User.oidc_sub.is_(None),
                    func.lower(User.username) == username.lower(),
                )
            )
            if user is not None:
                user.oidc_sub = sub
                log.info("Linked legacy user %r to OIDC sub %s", user.username, sub)

        if user is None:
            user = User(
                oidc_sub=sub,
                username=username,
                display_name=display_name,
                email=email,
                groups=groups,
                is_admin=self._is_admin(username, groups),
                demo_seeded=False,
                last_login_at=now,
            )
            session.add(user)
            session.flush()
        else:
            user.username = username
            user.display_name = display_name
            user.email = email
            user.groups = groups
            user.is_admin = self._is_admin(username, groups)
            user.last_login_at = now
            session.flush()

        # If this is the legacy owner, also claim any unowned series (e.g. CLI imports).
        if username.lower() == self.settings.legacy_owner_username.lower():
            unowned = list(session.scalars(select(Series).where(Series.owner_id.is_(None))))
            for s in unowned:
                s.owner_id = user.id
            if unowned:
                user.demo_seeded = True
                session.flush()

        # Every new user gets their own editable copy of the demo book.
        if not user.demo_seeded:
            demo.seed_demo_for_user(session, store, user)

        return user

    def complete_callback(
        self,
        session: Session,
        store: Store,
        *,
        code: str | None,
        state: str | None,
        iss: str | None,
        error: str | None = None,
        error_description: str | None = None,
    ) -> tuple[User, str, str]:
        if not self.settings.sso_configured:
            raise OidcUnavailableError("SSO is not configured")
        disc = self.get_discovery()

        # Consume state record first so it cannot be replayed.
        if not state:
            raise OidcCallbackError("Missing OIDC state parameter")
        auth_state = session.get(OidcAuthState, state)
        if auth_state is None:
            raise OidcCallbackError("Invalid or expired sign-in state; please try again")
        next_path = auth_state.next_path
        expected_nonce = auth_state.nonce
        verifier = auth_state.code_verifier
        expires_at = _as_utc(auth_state.expires_at)
        session.delete(auth_state)
        session.flush()

        if expires_at is not None and expires_at < utcnow():
            raise OidcCallbackError("Sign-in request expired; please try again")

        if iss is not None and iss.rstrip("/") != disc.issuer:
            raise OidcCallbackError("OIDC issuer mismatch")

        if error:
            desc = error_description or error
            raise OidcCallbackError(
                desc, code=error, status=403 if error == "access_denied" else 400
            )

        if not iss:
            raise OidcCallbackError("Missing OIDC iss parameter")
        if not code:
            raise OidcCallbackError("Missing authorization code")

        try:
            res = self._post_form(
                disc.token_endpoint,
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.settings.oidc_redirect_uri,
                    "code_verifier": verifier,
                },
            )
        except httpx.HTTPError as exc:
            raise OidcUnavailableError(f"Token exchange failed: {exc}") from exc
        if res.status_code == 503:
            raise OidcUnavailableError("Single sign-on is temporarily unavailable")
        if res.status_code >= 400:
            err_body = _parse_oauth_error(res)
            raise OidcCallbackError(
                err_body.get("error_description")
                or err_body.get("error")
                or "Token exchange failed",
                code=err_body.get("error") or "token_error",
            )
        token_data = res.json()
        id_token = token_data.get("id_token")
        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")
        if not id_token or not access_token:
            raise OidcCallbackError("OIDC token response missing id_token or access_token")

        id_claims = self.verify_id_token(id_token, disc, expected_nonce=expected_nonce)
        userinfo = self._fetch_userinfo(disc, access_token)
        if userinfo and userinfo.get("sub") and userinfo["sub"] != id_claims["sub"]:
            raise OidcCallbackError("OIDC userinfo subject does not match ID token")
        merged = {**id_claims, **userinfo}

        user = self._upsert_user(session, store, merged)

        now = utcnow()
        expires_in = int(token_data.get("expires_in") or 300)
        raw_token = _b64url(secrets.token_bytes(32))
        user_session = UserSession(
            token_hash=hash_session_token(raw_token),
            user_id=user.id,
            oidc_sid=str(id_claims["sid"]) if id_claims.get("sid") else None,
            access_token=str(access_token),
            refresh_token=str(refresh_token) if refresh_token else None,
            id_token=str(id_token),
            scope=str(token_data.get("scope") or self.settings.oidc_scopes),
            access_token_expires_at=now + timedelta(seconds=expires_in),
            expires_at=now + timedelta(days=self.settings.session_max_age_days),
        )
        session.add(user_session)
        session.flush()
        return user, raw_token, next_path

    def refresh_session_tokens(self, db: Database, user_session_id: str) -> str | None:
        """Rotate refresh token for ``user_session_id`` (serialized per session)."""
        lock = self._session_lock(user_session_id)
        with lock:
            with db.session() as s:
                us = s.get(UserSession, user_session_id)
                if us is None:
                    raise SessionRevokedError()
                now = utcnow()
                exp = _as_utc(us.access_token_expires_at)
                if (
                    us.access_token
                    and exp is not None
                    and exp > now + timedelta(seconds=REFRESH_LEEWAY_S)
                ):
                    return us.access_token
                refresh_tok = us.refresh_token
                if not refresh_tok:
                    # Session-bound token without refresh token expired; require re-login.
                    s.delete(us)
                    raise SessionRevokedError()

            disc = self.get_discovery()
            try:
                res = self._post_form(
                    disc.token_endpoint,
                    {"grant_type": "refresh_token", "refresh_token": refresh_tok},
                )
            except httpx.HTTPError as exc:
                raise OidcUnavailableError(f"Token refresh failed: {exc}") from exc

            if res.status_code == 503:
                raise OidcUnavailableError("Single sign-on is temporarily unavailable")
            if res.status_code in (400, 401):
                err = _parse_oauth_error(res)
                if err.get("error") in ("invalid_grant", "invalid_client"):
                    with db.session() as s:
                        us = s.get(UserSession, user_session_id)
                        if us is not None:
                            s.delete(us)
                    raise SessionRevokedError(err.get("error_description") or "Session revoked")
                raise OidcError(err.get("error_description") or "Token refresh failed")
            if res.status_code >= 400:
                raise OidcUnavailableError(f"Token refresh returned HTTP {res.status_code}")

            token_data = res.json()
            new_access = token_data.get("access_token")
            if not new_access:
                raise OidcError("Refresh response missing access_token")
            new_refresh = token_data.get("refresh_token")
            new_id_token = token_data.get("id_token")
            expires_in = int(token_data.get("expires_in") or 300)
            new_scope = token_data.get("scope")

            id_claims: dict[str, Any] | None = None
            if new_id_token:
                id_claims = self.verify_id_token(new_id_token, disc)

            with db.session() as s:
                us = s.get(UserSession, user_session_id)
                if us is None:
                    raise SessionRevokedError()
                now = utcnow()
                us.access_token = str(new_access)
                if new_refresh:
                    us.refresh_token = str(new_refresh)
                if new_id_token:
                    us.id_token = str(new_id_token)
                if new_scope:
                    us.scope = str(new_scope)
                us.access_token_expires_at = now + timedelta(seconds=expires_in)

                if id_claims is not None:
                    user = s.get(User, us.user_id)
                    if user is not None:
                        username = str(
                            id_claims.get("preferred_username")
                            or id_claims.get("name")
                            or user.username
                        )
                        raw_groups = id_claims.get("groups")
                        if isinstance(raw_groups, list):
                            groups = [str(g) for g in raw_groups]
                            try:
                                self._check_allowed_groups(groups)
                            except OidcCallbackError as exc:
                                s.delete(us)
                                raise SessionRevokedError(str(exc)) from exc
                            user.groups = groups
                        user.username = username
                        user.display_name = str(id_claims.get("name") or username)
                        if "email" in id_claims:
                            user.email = str(id_claims["email"]) if id_claims["email"] else None
                        user.is_admin = self._is_admin(user.username, user.groups)
            return str(new_access)

    def authenticate_session(
        self, db: Database, raw_token: str | None
    ) -> tuple[User, UserSession] | None:
        if not raw_token:
            return None
        th = hash_session_token(raw_token)
        with db.session() as s:
            us = s.scalar(select(UserSession).where(UserSession.token_hash == th))
            if us is None:
                return None
            now = utcnow()
            if (_as_utc(us.expires_at) or now) <= now:
                s.delete(us)
                return None
            needs_refresh = us.access_token_expires_at is not None and (
                _as_utc(us.access_token_expires_at) or now
            ) <= now + timedelta(seconds=REFRESH_LEEWAY_S)
            session_id = us.id
            user_id = us.user_id

        if needs_refresh:
            try:
                self.refresh_session_tokens(db, session_id)
            except SessionRevokedError:
                return None
            except OidcUnavailableError:
                # If OWG is momentarily 503 and the local cookie is still within
                # its expiry, fail closed once the access token has actually expired.
                with db.session() as s:
                    us = s.get(UserSession, session_id)
                    if us is None:
                        return None
                    exp = _as_utc(us.access_token_expires_at)
                    if exp is not None and exp <= utcnow():
                        return None

        with db.session() as s:
            us = s.get(UserSession, session_id)
            user = s.get(User, user_id)
            if us is None or user is None:
                return None
            s.expunge(us)
            s.expunge(user)
            return user, us

    def get_owg_models_token(self, db: Database, user_session_id: str) -> str | None:
        """Return a fresh OWG access token if the session holds the ``owg-models`` scope."""
        with db.session() as s:
            us = s.get(UserSession, user_session_id)
            if us is None:
                return None
            scopes = set((us.scope or "").split())
            if "owg-models" not in scopes:
                return None
            exp = _as_utc(us.access_token_expires_at)
            if us.access_token and (
                exp is None or exp > utcnow() + timedelta(seconds=REFRESH_LEEWAY_S)
            ):
                return us.access_token
        try:
            return self.refresh_session_tokens(db, user_session_id)
        except OidcError as exc:
            log.warning(
                "Could not refresh owg-models token for session %s: %s", user_session_id, exc
            )
            return None

    def logout(self, session: Session, raw_token: str | None) -> str | None:
        """Clear local session, revoke upstream tokens (best-effort) and build end-session URL."""
        id_token: str | None = None
        refresh_token: str | None = None
        access_token: str | None = None

        if raw_token:
            th = hash_session_token(raw_token)
            us = session.scalar(select(UserSession).where(UserSession.token_hash == th))
            if us is not None:
                id_token = us.id_token
                refresh_token = us.refresh_token
                access_token = us.access_token
                session.delete(us)
                session.flush()

        if not self.settings.sso_configured:
            return None
        try:
            disc = self.get_discovery()
        except OidcError:
            return None

        if disc.revocation_endpoint and (refresh_token or access_token):
            tok = refresh_token or access_token or ""
            try:
                self._post_form(disc.revocation_endpoint, {"token": tok})
            except httpx.HTTPError as exc:
                log.debug("OIDC token revocation skipped: %s", exc)

        if not disc.end_session_endpoint:
            return None
        params: dict[str, str] = {
            "post_logout_redirect_uri": self.settings.oidc_post_logout_redirect_uri,
            "state": _b64url(secrets.token_bytes(16)),
        }
        if id_token:
            params["id_token_hint"] = id_token
        elif self.settings.oidc_client_id:
            params["client_id"] = self.settings.oidc_client_id
        return f"{disc.end_session_endpoint}?{urlencode(params)}"


def ensure_legacy_owner_linked(session: Session, legacy_username: str) -> None:
    """Ensure any unowned series/jobs/llm_calls are attached to ``legacy_username``."""
    unowned_series = list(session.scalars(select(Series).where(Series.owner_id.is_(None))))
    if not unowned_series:
        return
    user = session.scalar(select(User).where(func.lower(User.username) == legacy_username.lower()))
    if user is None:
        user = User(
            oidc_sub=None,
            username=legacy_username,
            display_name=legacy_username,
            email=None,
            groups=[],
            is_admin=True,
            demo_seeded=True,
        )
        session.add(user)
        session.flush()
    for s in unowned_series:
        s.owner_id = user.id
    for j in session.scalars(select(Job).where(Job.owner_id.is_(None))):
        j.owner_id = user.id
    for c in session.scalars(select(LlmCall).where(LlmCall.owner_id.is_(None))):
        c.owner_id = user.id
    session.flush()


def _parse_oauth_error(res: httpx.Response) -> dict[str, str]:
    try:
        body = res.json()
        if isinstance(body, dict):
            return {k: str(v) for k, v in body.items() if v is not None}
    except Exception:
        pass
    return {"error": f"http_{res.status_code}", "error_description": res.text[:300]}
