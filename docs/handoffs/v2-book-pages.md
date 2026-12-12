# v2: Book pages, contents and lists

**Status:** Complete · **Date:** 2026-10-20 · **Branch:** `v2` · **SPEC:** §6.3a, §6.3b

## What was built

### Book pages (`core/matter.py`, `services/pages.py`)
- **`BookPages`:** the front-matter pages in order, plus the begin line (`{n}` once).
  - **`BookPage`:** id, kind (`creation`, `rules`, `sheet`, `contents`, `text`), title,
    enabled, mode (`generated` or `custom`), intro, outro and body (Markdown).
  - Only creation and rules can be replaced; text pages are always the author's.
  - One page per generated kind; ids are unique.
- **Storage:** `book.pages` (migration 0011). Empty means the defaults, which keep the
  Phase 11 rule: no how-to-play or sheet in front when the back matter has one.
- **Round trips:** `book.yaml` carries `pages`; saves are recorded for undo.
- **`render/markdown.from_html`:** turns this app's generated HTML back into the Markdown
  subset, for "Start from the generated text". The page title and tables are left out.

### Printing (`services/printing.py`)
- `build_parts` lays out the front matter from the book's pages. HTML parts carry an
  `anchor` (`page-<id>`, `appendix-<id>`) and a contents title (`toc`); back-matter parts
  are marked `back`.
- **`page_html`:** one page: the generated fragment framed by the intro and outro (after
  its `</h1>`, before its `</section>`), or the author's own text.
- **Contents:** a `contents` part, filled once the whole book is assembled
  (`Parts.contents`).
  - It lists the front pages, then the acts with section ranges (or "The Adventure"),
    then the back matter.
  - `book.html` renders it through `appendix/contents.html`, with a `link(anchor)`
    callable. Print and the proof use `#anchor`; the EPUB maps anchors to their files;
    the sample PDF unlinks pages it left out.
  - In print, `target-counter()` adds page numbers, with optional `leader('.')`.
- `_creation` now takes the snapshot, tier and title, so a page preview needs no compile.
- **The sample PDF** keeps the back matter, with each list cut to 6 entries
  (`SAMPLE_ENTRIES`). The first fight goes before the back matter.
- **EPUB nav** lists each front page and appendix.

### Appendices (`services/appendix.py`)
- **New kind:** `contents`. Its preview renders the printed book's contents; the codex
  leaves it out (`PRINT_ONLY`).
- **`AppendixOptions.style`:** `full` or `list`, for the bestiary, items and personae.
  - Lists render `appendix/list.html`: `<dl class="entry-list">` with the name, then the
    category or role and the description.
  - Created as lists, they're titled Enemies, Items and Characters.
- `render_kind(limit=)` cuts entries short (for the sample).
- `resolver(session, book)` is public, for `[[mentions]]` in page text.

### Layout (`core/layout.py`)
- **Four new roles:** `toc`, `toc_number` (which also styles the page numbers),
  `list_name` and `list_text`.
- **`ContentsLayout`:** page numbers, leaders, section ranges, acts.
- **`ListLayout`:** columns (1 or 2), rules between entries, and whether the name sits on
  its own line or runs into the description.

### API
- `GET/PUT /books/{id}/pages`
- `GET /books/{id}/pages/{page}/preview?tier`: `{title, document}`
- `GET /books/{id}/pages/{page}/generated?tier`: `{markdown}`

### Frontend
- **`features/pages/`:** `api.ts` (`useBookPages`, with ordered optimistic saves like
  `useLayout`), `model.ts` (titles, adding, moving) and `PagesPage.tsx` at
  `/export/:bookId/pages`.
  - The front-matter list, with add, reorder and the begin line.
  - The editor: title, include, generated or your own text, text before and after, and
    a live preview.
  - **Back matter:** the appendices, a link to edit them, and **Add contents and lists**.
- **Page layout:** a **Contents** tab; the new roles appear under Text; a **Book pages**
  link.
- **Export:** a **Book pages** link.
- **Art → Appendices:** the Contents kind and a Style choice (full entries, or names and
  descriptions).

## Tests
- `tests/api/test_pages.py`:
  - defaults that follow the back matter
  - edited pages printing in order (framed, replaced, text pages, begin, contents)
  - validation; generated Markdown and previews
  - lists and the back-matter contents, including the codex
  - PDF page numbers with leaders, and without
  - the sample's back matter; layout styles
  - EPUB links across files; undo and export round trips
- `tests/core/test_matter.py`: defaults and titles, the begin line, `from_html`, contents
  and list CSS.
- `features/pages/model.test.ts`: 6 tests.
- **e2e** (`export.spec.ts`):
  - edit How to Play (text before, then your own text from the generated text)
  - add a text page, change the begin line
  - add contents and lists, set two-column lists
- **Checked by eye:** a full PDF, with the contents (dot leaders and page numbers) and the
  three lists.

## Known issues / notes
- **Replaced text is the same in every edition:** a replaced page doesn't change between
  tiers and doesn't follow later rules changes. The UI says so.
- **Contents previews compile the book:** outside a print build (Book pages or Art →
  Appendices) they're slower than other previews.
- **The pages screen needs a rule system** for its previews, like every print view.
