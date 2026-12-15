"""Starter demo book provisioning for new user accounts."""

from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from gamebook.db.models import Series, User
from gamebook.services import transfer
from gamebook.services.assets import Store

log = logging.getLogger(__name__)

DEMO_ZIP = Path(__file__).resolve().parent.parent / "demo" / "demo_series.zip"


def seed_demo_for_user(session: Session, store: Store, user: User) -> Series | None:
    """Give a newly created user their own editable copy of the demo book.

    Idempotent: once ``user.demo_seeded`` is True, never seeds again (so if the
    user deletes the demo book later, it stays deleted).
    """
    if user.demo_seeded:
        return None
    if not DEMO_ZIP.is_file():
        log.warning("Bundled demo archive missing at %s; skipping demo seed", DEMO_ZIP)
        return None
    existing = session.scalar(
        select(Series).where(Series.owner_id == user.id, Series.key == "demo_series")
    )
    if existing is not None:
        user.demo_seeded = True
        session.flush()
        return existing
    series = transfer.import_zip(
        session,
        store,
        DEMO_ZIP.read_bytes(),
        replace=False,
        owner_id=user.id,
        rekey=True,
    )
    user.demo_seeded = True
    session.flush()
    log.info("Seeded demo book for user %s (%s)", user.username, user.id)
    return series
