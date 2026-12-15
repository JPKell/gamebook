"""Per-user app profile state keyed on OIDC sub (AUTH-002)."""

from __future__ import annotations

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from gamebook.db.base import Base, TimestampMixin


class UserProfile(TimestampMixin, Base):
    """Minimal per-user state for one-time starter demo book provisioning."""

    __tablename__ = "user_profiles"

    owner_sub: Mapped[str] = mapped_column(String(255), primary_key=True)
    demo_seeded: Mapped[bool] = mapped_column(Boolean, default=False)
