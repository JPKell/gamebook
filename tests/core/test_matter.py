"""Book pages (front matter) and the HTML → Markdown used to start replacing a page."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from gamebook.core.layout import (
    ContentsLayout,
    ListLayout,
    RunningLine,
    SectionLayout,
    TitlePage,
    stylesheet,
)
from gamebook.core.matter import BookPage, BookPages, begin_parts, default_pages
from gamebook.render.markdown import from_html, to_html


def test_defaults_and_titles() -> None:
    assert [p.kind for p in default_pages().pages] == ["creation", "rules", "sheet"]
    assert [p.kind for p in default_pages(rules=False).pages] == ["creation", "sheet"]
    assert BookPage(id="r", kind="rules").heading == "How to Play"
    assert BookPage(id="r", kind="rules", title="  Rules ").heading == "Rules"
    # Only creation and rules can be replaced; text pages are always the author's.
    assert BookPage(id="r", kind="rules", mode="custom").custom
    assert not BookPage(id="s", kind="sheet", mode="custom").custom
    assert BookPage(id="t", kind="text").custom


def test_begin_line() -> None:
    assert begin_parts(BookPages().begin) == ("Now turn to section ", " and begin your adventure.")
    assert BookPages(begin="  ").begin == BookPages().begin
    with pytest.raises(ValidationError):
        BookPages(begin="Turn to {n} or {n}")
    with pytest.raises(ValidationError):
        BookPages(pages=[BookPage(id="a", kind="contents"), BookPage(id="b", kind="contents")])


def test_from_html_round_trips_the_markdown_subset() -> None:
    md = "Intro with **bold** and *italic*.\n\n# Heading\n\n- one\n- two\n\n1. first\n1. second\n"
    assert from_html(f"<section><h1>Title</h1>{to_html(md)}</section>") == md
    assert from_html("<h1>T</h1><table><tr><td>x</td></tr></table><p>a &amp; b</p>") == "a & b\n"


def test_contents_and_list_css() -> None:
    def css(**kw: object) -> str:
        return stylesheet(
            styles={},
            header=RunningLine(),
            footer=RunningLine(),
            title_page=TitlePage(),
            sections=SectionLayout(),
            **kw,  # type: ignore[arg-type]
        )

    paged = css(paged=True)
    assert "leader('.') target-counter(attr(href), page)" in paged
    assert "target-counter" not in css(paged=False)  # the proof has no pages
    assert "leader" not in css(paged=True, contents=ContentsLayout(leaders=False))
    assert "target-counter" not in css(paged=True, contents=ContentsLayout(page_numbers=False))
    two = css(paged=False, lists=ListLayout(columns=2, rules=True, name_above=False))
    assert "columns: 2" in two
    assert "border-bottom" in two
    assert "float: left" in two
