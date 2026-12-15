"""Book pages: the text of the front matter (SPEC §6.3b).

The printed book opens with the title page, then these pages in order, then the
"turn to 1" page. Generated pages (character creation, how to play, the adventure
sheet, contents) are built from the rules and the book; the author can put text
before and after the generated text, or replace it (creation and rules). Text pages
are the author's own: an introduction, a prologue, credits.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PageKind = Literal["creation", "rules", "sheet", "contents", "text"]

DEFAULT_TITLES: dict[str, str] = {
    "creation": "Your Character",
    "rules": "How to Play",
    "sheet": "Adventure Sheet",
    "contents": "Contents",
    "text": "Introduction",
}
#: Kinds whose generated text the author may replace with their own.
REPLACEABLE = frozenset({"creation", "rules"})
#: Kinds a book has at most one of.
SINGLE = frozenset({"creation", "rules", "sheet", "contents"})

DEFAULT_BEGIN = "Now turn to section {n} and begin your adventure."
MAX_PAGES = 40

_ID = r"^[a-z0-9][a-z0-9_-]{0,39}$"


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class BookPage(_Model):
    """One front-matter page."""

    #: Stable within the book: the page's anchor and its key in the editor.
    id: str = Field(pattern=_ID)
    kind: PageKind
    #: Empty: the kind's default title.
    title: str = Field(default="", max_length=200)
    enabled: bool = True
    #: Creation and rules: "custom" prints ``body`` instead of the generated text.
    mode: Literal["generated", "custom"] = "generated"
    #: Markdown before and after the generated text.
    intro: str = Field(default="", max_length=20_000)
    outro: str = Field(default="", max_length=20_000)
    #: Markdown: a text page's text, or a replaced page's.
    body: str = Field(default="", max_length=50_000)

    @property
    def heading(self) -> str:
        return self.title.strip() or DEFAULT_TITLES[self.kind]

    @property
    def custom(self) -> bool:
        return self.kind == "text" or (self.mode == "custom" and self.kind in REPLACEABLE)


class BookPages(_Model):
    pages: list[BookPage] = Field(default_factory=list, max_length=MAX_PAGES)
    #: The page before section 1; ``{n}`` is where the start's number goes.
    begin: str = Field(default=DEFAULT_BEGIN, max_length=500)

    @field_validator("begin")
    @classmethod
    def _begin(cls, v: str) -> str:
        v = v.strip() or DEFAULT_BEGIN
        if v.count("{n}") != 1:
            raise ValueError("Put {n} once where the first section's number goes")
        return v

    @model_validator(mode="after")
    def _unique(self) -> BookPages:
        ids = [p.id for p in self.pages]
        if len(ids) != len(set(ids)):
            raise ValueError("Each page needs its own id")
        for kind in SINGLE:
            if sum(p.kind == kind for p in self.pages) > 1:
                raise ValueError(f"A book has only one {DEFAULT_TITLES[kind]} page")
        return self


def default_pages(*, rules: bool = True, sheet: bool = True) -> BookPages:
    """A new book's front matter: rules and sheet unless the back matter has them."""
    kinds: list[PageKind] = ["creation"]
    if rules:
        kinds.append("rules")
    if sheet:
        kinds.append("sheet")
    return BookPages(pages=[BookPage(id=k, kind=k) for k in kinds])


def begin_parts(text: str) -> tuple[str, str]:
    """The begin line split around ``{n}``."""
    before, _, after = text.partition("{n}")
    return before, after
