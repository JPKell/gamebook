"""Book pages (front-matter text), the contents page and name-and-description lists."""

from __future__ import annotations

import io
import re
import zipfile

from fastapi.testclient import TestClient
from pypdf import PdfReader

from .conftest import Api, Json
from .test_layout import export_pdf, setup_body
from .test_playtest import playable

__all__ = ["playable"]


def proof(api: Api, book_id: str, tier: str = "basic") -> str:
    res = api.c.get(f"/api/books/{book_id}/print/preview", params={"tier": tier})
    assert res.status_code == 200, res.text
    return res.text


def test_default_pages_follow_the_back_matter(api: Api, playable: Json) -> None:
    bid = playable["book_id"]
    pages = api.get(f"/books/{bid}/pages")
    assert [p["kind"] for p in pages["pages"]] == ["creation", "rules", "sheet"]
    assert pages["begin"] == "Now turn to section {n} and begin your adventure."
    # A rules reference in the back matter takes How to Play out of the front.
    api.post(f"/books/{bid}/appendices", {"kind": "rules"})
    assert [p["kind"] for p in api.get(f"/books/{bid}/pages")["pages"]] == ["creation", "sheet"]


def test_edited_pages_print_in_order(api: Api, playable: Json) -> None:
    bid = playable["book_id"]
    saved = api.put(
        f"/books/{bid}/pages",
        {
            "pages": [
                {"id": "intro", "kind": "text", "title": "Before You Begin", "body": "Read *me*."},
                {"id": "contents", "kind": "contents"},
                {
                    "id": "creation",
                    "kind": "creation",
                    "mode": "custom",
                    "body": "# Heroes\n\nRoll **two dice**.",
                },
                {
                    "id": "rules",
                    "kind": "rules",
                    "title": "The Rules",
                    "intro": "Read this first.",
                    "outro": "Good luck!",
                },
                {"id": "sheet", "kind": "sheet", "enabled": False},
            ],
            "begin": "Your journey starts at {n}. Go!",
        },
    )
    assert saved["pages"][3]["title"] == "The Rules"
    text = proof(api, bid)
    assert '<div class="matter text" id="page-intro">' in text
    assert "Read <em>me</em>." in text
    # Replaced: the author's text, not the generated one.
    assert "Roll <strong>two dice</strong>." in text
    assert "Before you set out" not in text
    # Framed: the author's text around the generated rules.
    rules = text[text.index('id="page-rules"') :]
    assert (
        rules.index("Read this first.") < rules.index("<h2>Combat</h2>") < rules.index("Good luck!")
    )
    assert "Adventure Sheet" not in text
    assert re.search(r'Your journey starts at <a class="turn" href="#s1">1</a>\. Go!', text)
    # Order: title page, then the pages as listed.
    order = [text.index(x) for x in ('id="page-intro"', 'id="page-contents"', 'id="page-rules"')]
    assert order == sorted(order)
    # The contents lists the pages and the sections, linked.
    toc = text[text.index('id="page-contents"') : text.index('id="page-creation"')]
    assert 'href="#page-intro"' in toc
    assert "Before You Begin" in toc
    assert 'href="#page-rules"' in toc
    assert "The Rules" in toc
    assert "The Adventure" in toc
    assert "sections 1\u20133" in toc
    assert "page-contents" not in toc.split("</h1>", 1)[1]  # it doesn't list itself


def test_pages_are_validated(api: Api, playable: Json) -> None:
    bid = playable["book_id"]
    for body in (
        {"pages": [], "begin": "Turn to the first section."},  # no {n}
        {"pages": [{"id": "a", "kind": "rules"}, {"id": "b", "kind": "rules"}]},
        {"pages": [{"id": "a", "kind": "text"}, {"id": "a", "kind": "text"}]},
        {"pages": [{"id": "Bad Id!", "kind": "text"}]},
    ):
        api.put(f"/books/{bid}/pages", body, expect=422)


def test_generated_text_and_page_preview(api: Api, playable: Json) -> None:
    bid = playable["book_id"]
    md = api.get(f"/books/{bid}/pages/rules/generated?tier=basic")["markdown"]
    assert "# Combat" in md
    assert "1. Your attack strength is" in md
    assert "How to Play" not in md  # the title is separate
    creation = api.get(f"/books/{bid}/pages/creation/generated?tier=basic")["markdown"]
    assert creation.startswith("Before you set out")
    assert "- **Skill**:" in creation

    # Start a replacement from it: the page prints the edited copy.
    pages = api.get(f"/books/{bid}/pages")
    pages["pages"][1].update(mode="custom", body=md.replace("# Combat", "# Fighting"))
    api.put(f"/books/{bid}/pages", pages)
    doc = api.get(f"/books/{bid}/pages/rules/preview?tier=basic")
    assert doc["title"] == "How to Play"
    assert "<h2>Fighting</h2>" in doc["document"]
    # The generated text is still there to start again from.
    assert "# Combat" in api.get(f"/books/{bid}/pages/rules/generated")["markdown"]

    api.get(f"/books/{bid}/pages/nope/preview", expect=422)
    pages["pages"].append({"id": "notes", "kind": "text", "body": "x"})
    api.put(f"/books/{bid}/pages", pages)
    api.get(f"/books/{bid}/pages/notes/generated", expect=422)


def _orc_description(api: Api, series: Json) -> None:
    orc = next(e for e in api.get(f"/series/{series['id']}/enemies") if e["key"] == "orc")
    api.patch(f"/enemies/{orc['id']}", {"description": "Green and grumpy."})
    rope = next(i for i in api.get(f"/series/{series['id']}/items") if i["key"] == "rope")
    api.patch(f"/items/{rope['id']}", {"description": "Fifty feet of hemp."})
    api.post(
        f"/series/{series['id']}/characters",
        {"name": "Mara", "role": "Guide", "appearance": "Tall, with a lantern."},
    )


def test_lists_and_contents_in_the_back_matter(api: Api, series: Json, playable: Json) -> None:
    bid = playable["book_id"]
    _orc_description(api, series)
    toc = api.post(f"/books/{bid}/appendices", {"kind": "contents"})
    assert toc["title"] == "Contents"
    lists = [
        api.post(f"/books/{bid}/appendices", {"kind": kind, "options": {"style": "list"}})
        for kind in ("personae", "items", "bestiary")
    ]
    assert [a["title"] for a in lists] == ["Characters", "Items", "Enemies"]

    text = proof(api, bid)
    assert '<dl class="entry-list">' in text
    assert "<dt>Orc</dt>" in text
    assert "Green and grumpy." in text
    assert "<dt>Rope</dt>" in text
    assert "Fifty feet of hemp." in text
    assert "<dt>Mara</dt>" in text
    assert '<span class="tag">Guide</span>' in text
    assert "SKILL" not in text[text.index("<dt>Orc</dt>") :]  # no stat blocks in a list
    # The back-matter contents lists the front pages, the sections and the lists.
    back = text[text.index(f'id="appendix-{toc["id"]}"') :]
    for title, a in zip(("Characters", "Items", "Enemies"), lists, strict=True):
        assert f'href="#appendix-{a["id"]}"' in back
        assert title in back
    assert 'href="#page-rules"' in back

    # The appendix preview renders the same contents.
    doc = api.get(f"/appendices/{toc['id']}/render")["document"]
    assert "How to Play" in doc
    assert "Enemies" in doc

    # The codex leaves the contents out (it's for the printed page).
    codex = api.post(f"/books/{bid}/codex", {"tier": "basic", "enemies": ["orc"]}, expect=200)
    assert "Contents" not in [c["title"] for c in codex]
    orcs = next(c for c in codex if c["title"] == "Enemies")
    assert "Green and grumpy." in orcs["document"]


def test_contents_in_print_has_page_numbers(api: Api, series: Json, playable: Json) -> None:
    bid = playable["book_id"]
    api.post(f"/books/{bid}/appendices", {"kind": "contents"})
    api.post(f"/books/{bid}/appendices", {"kind": "bestiary", "options": {"style": "list"}})
    _, pdf = export_pdf(api, bid, imposed=False)
    pages = [p.extract_text() for p in pdf.pages]
    toc = next(t for t in pages if "Contents" in t and "Enemies" in t)
    enemies_page = next(i for i, t in enumerate(pages) if "Enemies" in t and t is not toc) + 1
    line = next(x for x in toc.splitlines() if "Enemies" in x)
    assert line.rstrip().endswith(str(enemies_page)), line
    assert "." * 5 in line  # leaders

    # Without page numbers: just the titles.
    api.put(
        f"/books/{bid}/page-setup",
        setup_body(api, bid, contents={"page_numbers": False}),
    )
    _, pdf = export_pdf(api, bid, imposed=False)
    toc = next(t for t in (p.extract_text() for p in pdf.pages) if "Contents" in t)
    line = next(x for x in toc.splitlines() if "Enemies" in x)
    assert not line.rstrip()[-1].isdigit(), line


def test_sample_pdf_includes_the_back_matter(api: Api, series: Json, playable: Json) -> None:
    bid = playable["book_id"]
    _orc_description(api, series)
    api.post(f"/books/{bid}/appendices", {"kind": "bestiary", "options": {"style": "list"}})
    res = api.c.get(f"/api/books/{bid}/print/sample", params={"tier": "basic"})
    assert res.status_code == 200
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(res.content)).pages)
    assert "Enemies" in text
    assert "Green and grumpy." in text


def test_layout_styles_contents_and_lists(api: Api, playable: Json) -> None:
    bid = playable["book_id"]
    page = api.get(f"/books/{bid}/page-setup")
    roles = {r["key"] for r in page["roles"]}
    assert {"toc", "toc_number", "list_name", "list_text"} <= roles
    assert page["contents"] == {
        "page_numbers": True,
        "leaders": True,
        "section_ranges": True,
        "acts": True,
    }
    api.put(
        f"/books/{bid}/page-setup",
        setup_body(
            api,
            bid,
            styles={"list_name": {"italic": True}, "toc": {"size_pt": 12}},
            lists={"columns": 2, "rules": True, "name_above": True},
            contents={"section_ranges": False},
        ),
    )
    api.post(f"/books/{bid}/appendices", {"kind": "contents"})
    text = proof(api, bid)
    assert "body .entry-list dt { font-weight: bold; font-style: italic; }" in text
    assert "body .toc li { font-size: 12pt" in text
    assert "body .entry-list { columns: 2" in text
    assert "sections 1\u20133" not in text


def test_epub_contents_links_across_files(api: Api, playable: Json) -> None:
    bid = playable["book_id"]
    api.post(f"/books/{bid}/appendices", {"kind": "contents"})
    api.post(f"/books/{bid}/appendices", {"kind": "items", "options": {"style": "list"}})
    job = api.post(f"/books/{bid}/print/exports", {"tier": "basic", "format": "epub"})
    from .test_print import wait_job

    assert wait_job(api, job["id"])["status"] == "done"
    z = zipfile.ZipFile(io.BytesIO(api.c.get(f"/api/print/exports/{job['id']}").content))
    back = z.read("OEBPS/back.xhtml").decode()
    assert 'href="front.xhtml#page-rules"' in back
    assert re.search(r'href="back.xhtml#appendix-[^"]+"', back)
    assert 'href="sections-001.xhtml#s1"' in back or 'href="front.xhtml#begin"' in back
    nav = z.read("OEBPS/nav.xhtml").decode()
    assert "How to Play" in nav
    assert "Items" in nav


def test_pages_survive_undo_and_export(
    api: Api, client: TestClient, series: Json, playable: Json
) -> None:
    bid = playable["book_id"]
    body = {"pages": [{"id": "intro", "kind": "text", "body": "Hello."}], "begin": "Go to {n}."}
    api.put(f"/books/{bid}/pages", body)
    zipped = client.get(f"/api/series/{series['id']}/export.zip").content
    res = client.post(
        "/api/import",
        content=zipped,
        params={"replace": True},
        headers={"Content-Type": "application/zip"},
    )
    assert res.status_code == 201, res.text
    pages = api.get(f"/books/{bid}/pages")
    assert pages["begin"] == "Go to {n}."
    assert pages["pages"][0]["body"] == "Hello."

    api.put(f"/books/{bid}/pages", {**body, "begin": "Off to {n}."})
    assert api.get(f"/books/{bid}/history")["undo_label"] == "Edit book pages"
    api.post(f"/books/{bid}/undo", expect=200)
    assert api.get(f"/books/{bid}/pages")["begin"] == "Go to {n}."
