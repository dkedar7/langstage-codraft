"""Page breaks inside a listing fall between its lines (gh #105), and a list item taller
than a page continues on the next one, with the items after it (gh #106)."""
from __future__ import annotations

import io
import re

import pytest
from conftest import api  # noqa: E402

from langstage_codraft.standalone import cut_off_of


#: Every rendered line of text that a page edge or a block's cut goes through. The export
#: prints this same page, where a block's piece is a box that hides the rest of it.
SLICED = """() => {
  const sliced = [];
  for (const root of document.querySelectorAll(".cd-md")) {
    let clip = root.parentElement;
    while (clip && getComputedStyle(clip).overflowY !== "hidden") clip = clip.parentElement;
    if (!clip) continue;
    const box = clip.getBoundingClientRect();
    const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      if (!n.textContent.trim()) continue;
      const range = document.createRange();
      range.selectNodeContents(n);
      for (const r of range.getClientRects()) {
        for (const y of [box.top, box.bottom]) {
          if (r.width > 0 && r.top < y - 1 && r.bottom > y + 1) sliced.push([Math.round(r.top - y), Math.round(r.bottom - y)]);
        }
      }
    }
  }
  return sliced;
}"""


def _export(server, browser, markdown: str) -> tuple[list[str], list]:
    """Each page's text without spaces, and the blocks reported as cut off."""
    import pypdfium2 as pdfium

    c = api(server)
    did = c.post("/api/docs", json={"title": "Runbook"}).json()["id"]
    block = {"type": "text", "content": {"markdown": markdown}}
    assert c.post(f"/api/docs/{did}/blocks", json=block).status_code in (200, 201)
    r = c.get(f"/api/docs/{did}/export", params={"format": "pdf"})
    assert r.status_code == 200
    page = browser.new_page()
    page.goto(f"{server}/print/{did}", wait_until="networkidle")
    page.evaluate("() => document.fonts.ready")
    assert page.evaluate(SLICED) == []
    page.close()
    pdf = pdfium.PdfDocument(io.BytesIO(r.content))
    text = [pdf[i].get_textpage().get_text_range() for i in range(len(pdf))]
    return ["".join(t.split()) for t in text], cut_off_of(r)


def _once(pages: list[str], pattern: str, count: int) -> None:
    """Every numbered line is printed, on one page only: a line sliced by a page break is
    often drawn on both pages, half on each."""
    found = [m for p in pages for m in re.findall(pattern, p)]
    assert sorted(set(found)) == [f"{i:03d}" for i in range(1, count + 1)]
    assert sorted(m for m in set(found) if found.count(m) > 1) == []


def _listing(name: str, n: int, indent: str = "") -> str:
    code = "\n".join(f"{indent}{name}_{i:03d} = compute({i})" for i in range(1, n + 1))
    return f"{indent}```python\n{code}\n{indent}```"


@pytest.mark.parametrize("n", [60, 80, 120, 200])
def test_no_line_of_a_listing_is_sliced(server, browser, n):
    pages, cut = _export(server, browser, f"Intro.\n\n{_listing('line', n)}\n\nAfter.")
    assert cut == [] and len(pages) > 1
    _once(pages, r"line_(\d{3})", n)


def test_nor_when_lines_wrap(server, browser):
    code = "\n".join(f"line_{i:03d} = compute({i}, " + "argument, " * (i % 7) * 3 + ")" for i in range(1, 91))
    _, cut = _export(server, browser, f"Intro.\n\n```python\n{code}\n```\n\nAfter.")
    assert cut == []


def test_nor_in_a_quote(server, browser):
    quoted = "\n".join(f"> {x}" for x in _listing("line", 90).splitlines())
    pages, cut = _export(server, browser, f"Intro.\n\n{quoted}")
    assert cut == []
    _once(pages, r"line_(\d{3})", 90)


def test_a_step_with_a_long_listing_continues(server, browser):
    steps = [f"{s}. Step {s}: apply this.\n\n{_listing(f'key{s}', n, '   ')}\n\n   Then check step {s}.\n"
             for s, n in ((1, 5), (2, 70), (3, 5))]
    pages, cut = _export(server, browser, "\n".join(steps))
    assert cut == []
    _once(pages, r"key2_(\d{3})", 70)
    text = "".join(pages)
    assert all(f"Thencheckstep{s}." in text for s in (1, 2, 3))


def test_a_long_clause_continues(server, browser):
    para = "The supplier shall keep records of every delivery, and shows them on request. " * 4
    clauses = ["1. First clause.\n", "2. Second clause.\n" + "".join(
        f"\n   P{i:03d} {para}\n" for i in range(1, 16)), "3. Third clause.\n"]
    pages, cut = _export(server, browser, "\n".join(clauses))
    assert cut == []
    _once(pages, r"P(\d{3})The", 15)
    assert "Thirdclause." in " ".join(pages)


def test_a_long_nested_list_continues(server, browser):
    nested = "\n".join(f"  - item_{i:03d} of the list" for i in range(1, 91))
    pages, cut = _export(server, browser, f"- Everything needed:\n{nested}\n- Last")
    assert cut == []
    _once(pages, r"item_(\d{3})", 90)
    assert "Last" in " ".join(pages)
