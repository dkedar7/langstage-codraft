"""A code listing, block quote or callout taller than a page continues on the next page
in the export instead of being cut off (gh #103). Measured in a real browser."""
from __future__ import annotations

import io

import pytest
from conftest import api  # noqa: E402

from langstage_codraft.standalone import cut_off_of

CODE = "\n".join(f"line_{i:03d} = compute({i})" for i in range(1, 81))
PARAS = [f"Quoted{i:02d} paragraph, one line of the author's own text." for i in range(1, 31)]


def _pdf_text(c, did) -> tuple[str, list]:
    import pypdfium2 as pdfium

    r = c.get(f"/api/docs/{did}/export", params={"format": "pdf"})
    assert r.status_code == 200
    pdf = pdfium.PdfDocument(io.BytesIO(r.content))
    text = " ".join(pdf[i].get_textpage().get_text_range() for i in range(len(pdf)))
    return " ".join(text.replace("­", "").replace("￾", "").split()), cut_off_of(r)


def _doc(c, blocks: list[dict]) -> str:
    did = c.post("/api/docs", json={"title": "Runbook"}).json()["id"]
    for b in blocks:
        assert c.post(f"/api/docs/{did}/blocks", json=b).status_code in (200, 201)
    return did


@pytest.mark.parametrize("kind", ["code", "quote", "callout"])
def test_a_unit_taller_than_a_page_prints_whole(server, kind):
    c = api(server)
    if kind == "code":
        block = {"type": "text", "content": {"markdown": f"Intro.\n\n```python\n{CODE}\n```\n\nAfter."}}
        want = [f"line_{i:03d}" for i in range(1, 81)] + ["After."]
    elif kind == "quote":
        block = {"type": "text", "content": {"markdown": "Intro.\n\n" + "\n>\n".join(f"> {p}" for p in PARAS)}}
        want = [p.split()[0] for p in PARAS]
    else:
        block = {"type": "callout", "content": {"tone": "info", "markdown": "\n\n".join(PARAS)}}
        want = [p.split()[0] for p in PARAS]
    did = _doc(c, [block])
    text, cut = _pdf_text(c, did)
    assert cut == []
    missing = [w for w in want if w not in text]
    assert missing == [], missing[:5]
    assert c.get(f"/api/docs/{did}/layout-check").json() == {"ok": True, "cut_off": []}


def test_a_listing_that_fits_a_page_prints_whole(server):
    # 30 lines fit a page: after a long intro it goes to the next page (paginate.test.ts checks it moves whole).
    c = api(server)
    short = "\n".join(f"line_{i:03d} = compute({i})" for i in range(1, 31))
    intro = "\n\n".join(f"Intro paragraph {i} with enough words to take a full line." for i in range(30))
    did = _doc(c, [{"type": "text", "content": {"markdown": f"{intro}\n\n```python\n{short}\n```"}}])
    layout = c.get(f"/api/docs/{did}/layout-check").json()
    assert layout["ok"] is True
    text, _ = _pdf_text(c, did)
    assert all(f"line_{i:03d}" in text for i in range(1, 31))
