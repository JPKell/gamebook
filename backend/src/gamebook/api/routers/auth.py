"""OpenID Connect SSO endpoints (/api/auth/*)."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from pydantic import Field

from gamebook.api.deps import DatabaseDep, SessionDep, SettingsDep
from gamebook.schemas.common import Out
from gamebook.services.assets import Store
from gamebook.services.oidc import OidcError, OidcService, sanitize_next_path

router = APIRouter(tags=["auth"])


class UserOut(Out):
    id: str
    username: str
    display_name: str
    email: str | None = None
    groups: list[str] = Field(default_factory=list)
    is_admin: bool = False
    has_models_scope: bool = False


class AuthMeOut(Out):
    sso_enabled: bool
    configured: bool
    authenticated: bool
    user: UserOut | None = None


class LogoutOut(Out):
    logout_url: str | None = None


def _oidc(request: Request) -> OidcService:
    svc: OidcService = request.app.state.oidc
    return svc


@router.get("/auth/me", response_model=AuthMeOut)
async def auth_me(request: Request, db: DatabaseDep, settings: SettingsDep) -> AuthMeOut:
    """Current authentication state (always returns 200 so the UI can bootstrap cleanly)."""
    if not settings.sso_enabled:
        return AuthMeOut(sso_enabled=False, configured=False, authenticated=True, user=None)
    raw = request.cookies.get(settings.session_cookie_name)
    auth = await run_in_threadpool(_oidc(request).authenticate_session, db, raw)
    if auth is None:
        return AuthMeOut(
            sso_enabled=True,
            configured=settings.sso_configured,
            authenticated=False,
            user=None,
        )
    user, us = auth
    scopes = set((us.scope or "").split())
    return AuthMeOut(
        sso_enabled=True,
        configured=settings.sso_configured,
        authenticated=True,
        user=UserOut(
            id=user.id,
            username=user.username,
            display_name=user.display_name or user.username,
            email=user.email,
            groups=list(user.groups or []),
            is_admin=user.is_admin,
            has_models_scope="owg-models" in scopes,
        ),
    )


@router.get("/auth/login")
async def auth_login(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    next: str | None = Query(default="/"),
    prompt: str | None = Query(default=None),
    login_hint: str | None = Query(default=None),
) -> RedirectResponse:
    """Begin the openWeightGym Authorization Code + PKCE sign-in flow."""
    if not settings.sso_enabled:
        return RedirectResponse(url=sanitize_next_path(next), status_code=302)
    url = await run_in_threadpool(
        _oidc(request).start_login,
        session,
        next_path=next,
        prompt=prompt,
        login_hint=login_hint,
    )
    return RedirectResponse(url=url, status_code=302)


@router.get("/auth/callback")
async def auth_callback(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    iss: str | None = Query(default=None),
    error: str | None = Query(default=None),
    error_description: str | None = Query(default=None),
) -> RedirectResponse:
    """Complete OIDC sign-in, provision the user (+ demo book for new users), set cookie."""
    if not settings.sso_enabled:
        return RedirectResponse(url="/", status_code=302)
    store = Store(settings.data_dir / "assets")
    try:
        _user, raw_token, next_path = await run_in_threadpool(
            _oidc(request).complete_callback,
            session,
            store,
            code=code,
            state=state,
            iss=iss,
            error=error,
            error_description=error_description,
        )
    except OidcError as exc:
        qs = urlencode({"auth_error": str(exc), "auth_error_code": exc.code})
        return RedirectResponse(url=f"/?{qs}", status_code=302)

    resp = RedirectResponse(url=next_path, status_code=302)
    resp.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        max_age=settings.session_max_age_days * 86400,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
        path="/",
    )
    return resp


@router.post("/auth/logout", response_model=LogoutOut)
async def auth_logout_post(
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
) -> LogoutOut:
    """Clear local session cookie, revoke tokens, and return the OIDC end-session URL."""
    raw = request.cookies.get(settings.session_cookie_name)
    logout_url = await run_in_threadpool(_oidc(request).logout, session, raw)
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return LogoutOut(logout_url=logout_url)


@router.get("/auth/logout")
async def auth_logout_get(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
) -> RedirectResponse:
    """Browser-navigable logout: clears cookie and redirects to OIDC end-session."""
    raw = request.cookies.get(settings.session_cookie_name)
    logout_url = await run_in_threadpool(_oidc(request).logout, session, raw)
    resp = RedirectResponse(url=logout_url or "/", status_code=302)
    resp.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return resp
