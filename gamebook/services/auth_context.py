"""Per-request and per-job authentication context (thread- and async-safe)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass


@dataclass(frozen=True)
class AuthContext:
    """Identity and token accessor for the currently executing request or job."""

    owner_sub: str | None = None
    is_admin: bool = False
    #: Callable returning a fresh Turnstile access token (user's owg-models token).
    token_resolver: Callable[[], str | None] | None = None
    #: Turnstile base URL (SUITE_API_URL) for model calls.
    suite_api_url: str | None = None
    #: Path to suite CA bundle for internal TLS.
    suite_ca_file: str | None = None


_EMPTY = AuthContext()
_CTX: ContextVar[AuthContext] = ContextVar("gamebook_auth_context", default=_EMPTY)


def get_auth() -> AuthContext:
    return _CTX.get()


def current_user_sub() -> str | None:
    return _CTX.get().owner_sub


def current_user_is_admin() -> bool:
    return _CTX.get().is_admin


def current_owg_access_token() -> str | None:
    resolver = _CTX.get().token_resolver
    return resolver() if resolver is not None else None


def current_suite_api_url() -> str | None:
    return _CTX.get().suite_api_url


def current_suite_ca_file() -> str | None:
    return _CTX.get().suite_ca_file


def set_auth(ctx: AuthContext) -> Token[AuthContext]:
    return _CTX.set(ctx)


def reset_auth(token: Token[AuthContext]) -> None:
    _CTX.reset(token)


@contextmanager
def auth_scope(ctx: AuthContext) -> Iterator[None]:
    token = _CTX.set(ctx)
    try:
        yield
    finally:
        _CTX.reset(token)
