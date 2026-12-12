"""Book pages: the front matter's pages and text (SPEC §6.3b, ``core.matter``)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from gamebook.core.matter import BookPage, BookPages, default_pages
from gamebook.db.models import Appendix, Book
from gamebook.render import appendix as render
from gamebook.render.markdown import from_html
from gamebook.services import history, snapshot
from gamebook.services.common import require
from gamebook.services.errors import InvalidError


def book_pages(session: Session, book: Book) -> BookPages:
    """The saved pages, or the defaults: rules and sheet unless the back matter has them."""
    if book.pages:
        return BookPages.model_validate(book.pages)
    kinds = set(
        session.scalars(
            select(Appendix.kind).where(Appendix.book_id == book.id, Appendix.enabled.is_(True))
        )
    )
    return default_pages(rules="rules" not in kinds, sheet="sheet" not in kinds)


def get_pages(session: Session, book_id: str) -> BookPages:
    return book_pages(session, require(session, Book, book_id))


def save_pages(session: Session, book_id: str, data: BookPages) -> BookPages:
    book = require(session, Book, book_id)
    history.record(session, book_id, "Edit book pages")
    book.pages = data.model_dump()
    session.flush()
    return data


def _page(session: Session, book: Book, page_id: str) -> BookPage:
    page = next((p for p in book_pages(session, book).pages if p.id == page_id), None)
    if page is None:
        raise InvalidError(f"No page {page_id!r} in this book", field="page_id")
    return page


def _html(session: Session, book_id: str, page_id: str, tier: str | None, generated: bool) -> str:
    from gamebook.services import appendix, printing  # local: printing imports this module

    book = require(session, Book, book_id)
    page = _page(session, book, page_id)
    snap = snapshot.book_snapshot(session, book.id)
    key = printing.tier_key(snap, tier)
    resolve = appendix.resolver(session, book)
    if page.kind == "contents":
        try:
            entries, empty = printing.contents_entries(session, book_id, key), None
        except InvalidError as e:  # e.g. no sections yet
            entries, empty = [], e.message
        return render.fragment(
            "contents",
            page.heading,
            {
                "entries": entries,
                "empty": empty,
                "intro": printing.render_md(page.intro, resolve),
                "outro": printing.render_md(page.outro, resolve),
                "link": lambda a: f"#{a}",
            },
        )
    return printing.page_html(
        session,
        book,
        snap,
        key,
        page,
        appendix.default_asset_url,
        resolve,
        generated_only=generated,
    )


def preview(session: Session, book_id: str, page_id: str, tier: str | None) -> tuple[str, str]:
    """(title, standalone document) of one page as the edition prints it."""
    book = require(session, Book, book_id)
    page = _page(session, book, page_id)
    return page.heading, render.document(
        page.heading, _html(session, book_id, page_id, tier, generated=False)
    )


def generated_text(session: Session, book_id: str, page_id: str, tier: str | None) -> str:
    """A generated page's text as Markdown: a starting point for replacing it."""
    book = require(session, Book, book_id)
    page = _page(session, book, page_id)
    if page.kind in ("text", "contents"):
        raise InvalidError("Only generated pages have generated text", field="page_id")
    return from_html(_html(session, book_id, page_id, tier, generated=True))
