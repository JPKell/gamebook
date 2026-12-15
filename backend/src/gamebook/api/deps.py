"""FastAPI dependencies."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from gamebook.config import Settings
from gamebook.db.session import Database
from gamebook.services.auth_context import current_user_id, current_user_is_admin


def get_database(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def require_admin(settings: Annotated[Settings, Depends(get_app_settings)]) -> None:
    """Restrict admin-only global endpoints (e.g. whole-DB checkpoints) when SSO is enabled."""
    if not settings.sso_enabled:
        return
    if current_user_id() is None or not current_user_is_admin():
        raise HTTPException(status_code=403, detail="Administrator access required")


def get_session(db: Annotated[Database, Depends(get_database)]) -> Iterator[Session]:
    """Unit of work around the path operation.

    Used with ``scope="function"`` so the commit happens *before* the response
    is sent. (FastAPI's default runs yield-dependency teardown after sending,
    which let clients read stale data right after a write, and would report
    success for a write whose commit then failed.)
    """
    with db.session() as session:
        yield session


DatabaseDep = Annotated[Database, Depends(get_database)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
AdminDep = Annotated[None, Depends(require_admin)]
