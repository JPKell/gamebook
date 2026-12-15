"""A small, safe Markdown subset for author pages (custom appendices, rules text).

Everything is HTML-escaped first; only this markup is produced: headings (# to ###),
paragraphs, bullet and numbered lists, **bold**, *italic*, horizontal rules, and
``[[mentions]]`` (rendered as the entity's name). No raw HTML, links or images,
so author text can't inject markup into print or the player.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from html.parser import HTMLParser

from markupsafe import Markup

#: Mention → display name (None: show the key as written).
Resolver = Callable[[str | None, str], str | None]

_MENTION = re.compile(
    r"\[\[(?:(character|lore):)?([A-Za-z][A-Za-z0-9_]{0,63})(?:\|([^\]\n]*))?\]\]"
)


def _inline(text: str, resolve: Resolver | None) -> str:
    def mention(m: re.Match[str]) -> str:
        label = m.group(3)
        name = label or (resolve(m.group(1), m.group(2)) if resolve else None) or m.group(2)
        return f'<span class="mention">{html.escape(name)}</span>'

    parts: list[str] = []
    last = 0
    for m in _MENTION.finditer(text):
        parts.append(html.escape(text[last : m.start()]))
        parts.append(mention(m))
        last = m.end()
    parts.append(html.escape(text[last:]))
    out = "".join(parts)
    out = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<strong>\1</strong>", out)
    return re.sub(r"(?<![*\w])\*(?=\S)(.+?)(?<=\S)\*(?![*\w])", r"<em>\1</em>", out)


def to_html(source: str, resolve: Resolver | None = None) -> Markup:
    lines = (source or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    para: list[str] = []
    list_kind: str | None = None

    def flush_para() -> None:
        if para:
            out.append(f"<p>{_inline(' '.join(para), resolve)}</p>")
            para.clear()

    def close_list() -> None:
        nonlocal list_kind
        if list_kind:
            out.append(f"</{list_kind}>")
            list_kind = None

    for raw in lines:
        line = raw.strip()
        if not line:
            flush_para()
            close_list()
            continue
        if m := re.match(r"^(#{1,3})\s+(.*)$", line):
            flush_para()
            close_list()
            level = len(m.group(1)) + 1  # page title is h1/h2: author headings start at h2
            out.append(f"<h{level}>{_inline(m.group(2), resolve)}</h{level}>")
            continue
        if re.match(r"^(-{3,}|\*{3,})$", line):
            flush_para()
            close_list()
            out.append("<hr>")
            continue
        bullet = re.match(r"^[-*]\s+(.*)$", line)
        number = re.match(r"^\d+[.)]\s+(.*)$", line)
        if bullet or number:
            flush_para()
            kind = "ul" if bullet else "ol"
            if list_kind != kind:
                close_list()
                out.append(f"<{kind}>")
                list_kind = kind
            item = (bullet or number).group(1)  # type: ignore[union-attr]
            out.append(f"<li>{_inline(item, resolve)}</li>")
            continue
        close_list()
        para.append(line)
    flush_para()
    close_list()
    return Markup("\n".join(out))


class _ToMarkdown(HTMLParser):
    """Our own generated HTML back to this Markdown subset (for "edit the text")."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        #: (text, list number): items of one list stay together.
        self.blocks: list[tuple[str, int | None]] = []
        self.buf: list[str] = []
        self.prefix = ""
        self.lists: list[str] = []
        self.list_no = 0
        self.skip = 0

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf.clear()
        if text:
            item = self.prefix.startswith(("- ", "1. "))
            self.blocks.append((self.prefix + text, self.list_no if item else None))
        self.prefix = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("h1", "table", "style"):
            self.skip += 1  # the page title is separate; tables don't fit Markdown
            return
        if self.skip:
            return
        if tag in ("p", "h2", "h3", "h4", "li", "div"):
            self._flush()
            self.prefix = {"h2": "# ", "h3": "## ", "h4": "### "}.get(tag, "")
            if tag == "li":
                self.prefix = "- " if not self.lists or self.lists[-1] == "ul" else "1. "
        elif tag in ("ul", "ol"):
            self._flush()
            self.lists.append(tag)
            self.list_no += 1
        elif tag in ("strong", "b"):
            self.buf.append("**")
        elif tag in ("em", "i"):
            self.buf.append("*")
        elif tag == "hr":
            self._flush()
            self.blocks.append(("---", None))
        elif tag == "br":
            self.buf.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self.skip:
            if tag in ("h1", "table", "style"):
                self.skip -= 1
            return
        if tag in ("strong", "b"):
            self.buf.append("**")
        elif tag in ("em", "i"):
            self.buf.append("*")
        elif tag in ("ul", "ol"):
            self._flush()
            if self.lists:
                self.lists.pop()
        elif tag in ("p", "h2", "h3", "h4", "li", "div", "section"):
            self._flush()

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.buf.append(data)


def from_html(source: str) -> str:
    """Markdown for HTML this app generated: headings, paragraphs, lists, bold, italic.

    The first-level heading (the page title) and tables are left out. List items stay
    together; other blocks are separated by a blank line.
    """
    p = _ToMarkdown()
    p.feed(source)
    p.close()
    p._flush()
    out: list[str] = []
    last: int | None = None
    for block, group in p.blocks:
        if out and (group is None or group != last):
            out.append("")
        out.append(block)
        last = group
    return "\n".join(out) + ("\n" if out else "")
