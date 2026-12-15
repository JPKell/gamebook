"""RefIndex: a derived table of every reference in the content."""

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from gamebook.db.base import Base, UUIDCol


class RefIndex(Base):
    __tablename__ = "ref_index"
    __table_args__ = (
        Index("ix_ref_index_source", "source_type", "source_id"),
        Index("ix_ref_index_target_id", "target_type", "target_id"),
        Index("ix_ref_index_target_key", "series_id", "target_type", "target_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[str] = mapped_column(UUIDCol, ForeignKey("series.id", ondelete="CASCADE"))
    book_id: Mapped[str | None] = mapped_column(UUIDCol, ForeignKey("books.id", ondelete="CASCADE"))
    source_type: Mapped[str] = mapped_column(String(16))
    source_id: Mapped[str] = mapped_column(UUIDCol)
    node_id: Mapped[str | None] = mapped_column(UUIDCol)
    target_type: Mapped[str] = mapped_column(String(16))
    target_key: Mapped[str] = mapped_column(String(64))
    target_id: Mapped[str | None] = mapped_column(UUIDCol)
    role: Mapped[str] = mapped_column(String(32))
    field: Mapped[str] = mapped_column(String(128), default="")
    qty: Mapped[int | None] = mapped_column(Integer)
