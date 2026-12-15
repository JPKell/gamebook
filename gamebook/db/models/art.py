"""Artwork: the asset library, placements, maps and appendices (SPEC §2.13-2.14)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from gamebook.db.base import Base, IdMixin, JSONBCol, TimestampMixin, UUIDCol


class Asset(IdMixin, TimestampMixin, Base):
    """An image in a series' library. The file lives at ``<data_dir>/assets/<sha256>.<ext>``."""

    __tablename__ = "assets"
    #: Identical uploads to one series are the same asset.
    __table_args__ = (UniqueConstraint("series_id", "sha256"),)

    series_id: Mapped[str] = mapped_column(UUIDCol, ForeignKey("series.id", ondelete="CASCADE"), index=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    #: png | jpg | webp
    ext: Mapped[str] = mapped_column(String(8))
    mime: Mapped[str] = mapped_column(String(32))
    filename: Mapped[str] = mapped_column(String(255))
    width_px: Mapped[int] = mapped_column(Integer)
    height_px: Mapped[int] = mapped_column(Integer)
    bytes: Mapped[int] = mapped_column(Integer)
    alt_text: Mapped[str] = mapped_column(Text, default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    credit: Mapped[str] = mapped_column(String(300), default="")
    licence: Mapped[str] = mapped_column(String(200), default="")
    tags: Mapped[list[str]] = mapped_column(JSONBCol, default=list)


class ArtPlacement(IdMixin, TimestampMixin, Base):
    """Where artwork appears: a node, act, book or entity, with print and digital layout."""

    __tablename__ = "art_placements"

    series_id: Mapped[str] = mapped_column(UUIDCol, ForeignKey("series.id", ondelete="CASCADE"), index=True)
    #: node | act | book | character | enemy | item | lore
    target_type: Mapped[str] = mapped_column(String(16))
    book_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("books.id", ondelete="CASCADE"), index=True)
    node_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("nodes.id", ondelete="CASCADE"), index=True)
    act_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("acts.id", ondelete="CASCADE"), index=True)
    character_id: Mapped[str | None] = mapped_column(
        UUIDCol, ForeignKey("characters.id", ondelete="CASCADE"), index=True
    )
    enemy_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("enemies.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("items.id", ondelete="CASCADE"), index=True)
    lore_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("lore_entries.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))
    asset_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("assets.id", ondelete="SET NULL"), index=True)
    variant_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("text_variants.id", ondelete="CASCADE"))
    tier: Mapped[str | None] = mapped_column(String(64))
    media: Mapped[str] = mapped_column(String(8), default="both")
    position: Mapped[int] = mapped_column(Integer, default=0)
    caption: Mapped[str] = mapped_column(Text, default="")
    brief: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(8), default="needed")
    layout: Mapped[dict[str, Any]] = mapped_column(JSONBCol, default=dict)
    digital: Mapped[dict[str, Any]] = mapped_column(JSONBCol, default=dict)


class Map(IdMixin, TimestampMixin, Base):
    """A map over an image, with markers linking to nodes or lore locations."""

    __tablename__ = "maps"
    __table_args__ = (UniqueConstraint("series_id", "key"),)

    series_id: Mapped[str] = mapped_column(UUIDCol, ForeignKey("series.id", ondelete="CASCADE"), index=True)
    book_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("books.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(200))
    asset_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("assets.id", ondelete="SET NULL"))
    markers: Mapped[list[dict[str, Any]]] = mapped_column(JSONBCol, default=list)


class Appendix(IdMixin, TimestampMixin, Base):
    """Generated back matter for a book (SPEC §2.14)."""

    __tablename__ = "appendices"

    book_id: Mapped[str] = mapped_column(UUIDCol, ForeignKey("books.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    options: Mapped[dict[str, Any]] = mapped_column(JSONBCol, default=dict)
