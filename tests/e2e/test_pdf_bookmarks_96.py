"""An exported PDF has bookmarks from the headings and a tagged structure (gh #96)."""
from __future__ import annotations

import io

from conftest import api  # noqa: E402

RED = ("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='200' height='80'>"
       "<rect width='200' height='80' fill='red'/></svg>")
PARA = "Words that fill a line of the page so that it wraps around in the column. " * 4
CHART = {"mark": "bar", "data": {"values": [{"a": "x", "b": 1}, {"a": "y", "b": 2}]},
         "encoding": {"x": {"field": "a", "type": "nominal"}, "y": {"field": "b", "type": "quantitative"}}}


def _pdf(c, title: str, blocks: list[dict], settings: dict | None = None):
    import pypdf

    did = c.post("/api/docs", json={"title": title}).json()["id"]
    if settings:
        assert c.patch(f"/api/docs/{did}", json={"settings": settings}).status_code == 200
    for b in blocks:
        assert c.post(f"/api/docs/{did}/blocks", json=b).status_code in (200, 201)
    r = c.get(f"/api/docs/{did}/export", params={"format": "pdf"})
    assert r.status_code == 200
    return pypdf.PdfReader(io.BytesIO(r.content))


def _bookmarks(pdf) -> list[tuple[int, str, int]]:
    out: list[tuple[int, str, int]] = []

    def walk(items, depth):
        for i in items:
            if isinstance(i, list):
                walk(i, depth + 1)
            else:
                out.append((depth, i.title, pdf.get_destination_page_number(i) + 1))

    walk(pdf.outline, 0)
    return out


def _tags(pdf) -> list[tuple[str, str]]:
    """``(tag, alt text)`` of every element in the structure tree."""
    out: list[tuple[str, str]] = []

    def walk(node):
        node = node.get_object() if hasattr(node, "get_object") else node
        if isinstance(node, list):
            for n in node:
                walk(n)
        elif isinstance(node, dict):
            if "/S" in node:
                out.append((str(node["/S"]), str(node.get("/Alt", ""))))
            if "/K" in node:
                walk(node["/K"])

    walk(pdf.trailer["/Root"]["/StructTreeRoot"])
    return out


def test_bookmarks_follow_the_headings_once_each(server):
    paras = "\n\n".join(PARA for _ in range(14))
    pdf = _pdf(api(server), "Report", [
        {"type": "heading", "content": {"text": "Chapter one", "level": 1}},
        # One block over several pages: each page draws the whole block, clipped to its part.
        {"type": "text", "content": {"markdown": f"## Background\n\n{paras}\n\n### Detail\n\n{paras}\n\n## Close\n\nEnd."}},
        {"type": "heading", "content": {"text": "Chapter two", "level": 1}},
        {"type": "text", "content": {"markdown": "### Masthead"},
         "layout": {"span": "full", "pin": {"page": 1, "x": 0, "y": 0, "w": 150}, "repeat": "all"}},
    ])
    marks = _bookmarks(pdf)
    titles = [t for _, t, _ in marks]
    assert [t for t in titles if t != "Masthead"] == ["Chapter one", "Background", "Detail", "Close", "Chapter two"]
    assert titles.count("Masthead") == 1  # it is drawn on every page
    depth = {t: d for d, t, _ in marks}
    assert depth["Chapter one"] < depth["Background"] < depth["Detail"]
    page = {t: p for _, t, p in marks}
    assert page["Background"] == 1 and len(pdf.pages) >= page["Close"] > page["Detail"] > 1


def test_the_structure_is_tagged_with_language_and_descriptions(server):
    pdf = _pdf(api(server), "Bericht", [
        {"type": "heading", "content": {"text": "Ergebnis", "level": 1}},
        {"type": "image", "content": {"src": RED, "caption": "A red box"}},
        {"type": "image", "content": {"src": RED, "alt": "Own words", "caption": "Ignored"}},
        {"type": "chart", "content": {"spec": CHART, "caption": "Bars by group"}},
        {"type": "table", "content": {"header": True, "rows": [["Name", "Value"], ["a", "1"]]}},
    ], {"brief": {"language": "German"}, "footer": {"left": "Running footer"}})
    root = pdf.trailer["/Root"]
    assert root["/Lang"] == "de"
    assert root["/MarkInfo"]["/Marked"]
    tags = _tags(pdf)
    names = {t for t, _ in tags}
    assert {"/H1", "/Table", "/TH", "/TD", "/Figure"} <= names, names
    alts = [a for t, a in tags if t == "/Figure" and a]
    assert alts == ["A red box", "Own words", "Bars by group"]
