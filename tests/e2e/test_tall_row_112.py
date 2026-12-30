"""A table row taller than a page continues on the next one, and the rows after it print
(gh #112). A row that fits on a page still moves there whole."""
from __future__ import annotations

import io
import re

import pytest
from conftest import api  # noqa: E402

from langstage_codraft.standalone import cut_off_of

SLICED = """() => {
  const sliced = [];
  for (const root of document.querySelectorAll("table")) {
    let clip = root.parentElement;
    while (clip && getComputedStyle(clip).overflowY !== "hidden") clip = clip.parentElement;
    if (!clip) continue;
    const box = clip.getBoundingClientRect();
    for (const cell of root.querySelectorAll("tbody td")) {
      const range = document.createRange();
      range.selectNodeContents(cell);
      for (const r of range.getClientRects())
        for (const y of [box.top, box.bottom])
          if (r.width > 0 && r.top < y - 2 && r.bottom > y + 2) sliced.push([r.top - y, r.bottom - y]);
    }
  }
  return sliced;
}"""


def _long(n: int, mark: str = "R") -> str:
    return " ".join(f"{mark}{i:03d} the supplier shall keep records and make them available." for i in range(1, n + 1))


def _export(server, browser, block: dict) -> tuple[list[str], list]:
    import pypdfium2 as pdfium

    c = api(server)
    did = c.post("/api/docs", json={"title": "Order"}).json()["id"]
    assert c.post(f"/api/docs/{did}/blocks", json=block).status_code in (200, 201)
    r = c.get(f"/api/docs/{did}/export", params={"format": "pdf"})
    assert r.status_code == 200
    page = browser.new_page()
    page.goto(f"{server}/print/{did}", wait_until="networkidle")
    page.evaluate("() => document.fonts.ready")
    assert page.evaluate(SLICED) == []
    page.close()
    pdf = pdfium.PdfDocument(io.BytesIO(r.content))
    return [pdf[i].get_textpage().get_text_range() for i in range(len(pdf))], cut_off_of(r)


def _table(rows: list[list[str]]) -> dict:
    return {"type": "table", "content": {"rows": rows, "header": True}}


def _printed_once(pages: list[str], n: int, mark: str = "R") -> None:
    found = [m for p in pages for m in re.findall(mark + r"(\d{3})", p)]
    assert found == [f"{i:03d}" for i in range(1, n + 1)]


@pytest.mark.parametrize("before, after", [(1, 2), (0, 0), (3, 1)])
def test_a_tall_row_and_the_rows_after_it_print(server, browser, before, after):
    rows = [["Item", "Detail"]] + [[f"Before{i}", "x"] for i in range(before)] + [["Deliverables", _long(120)]]
    pages, cut = _export(server, browser, _table(rows + [[f"After{i}", "y"] for i in range(after)]))
    assert cut == [] and len(pages) > 1
    _printed_once(pages, 120)
    text = "".join(pages)
    assert all(text.count(f"After{i}") == 1 for i in range(after))
    assert all("Detail" in p for p in pages if "supplier" in p)  # the header repeats


def test_two_tall_cells_of_different_lengths(server, browser):
    pages, cut = _export(server, browser, _table([["A", "B"], [_long(90, "R"), _long(70, "Q")], ["End", "z"]]))
    assert cut == []
    _printed_once(pages, 90, "R")
    _printed_once(pages, 70, "Q")


def test_a_table_inside_a_text_block(server, browser):
    md = f"Intro.\n\n| Item | Detail |\n|---|---|\n| Long | {_long(110)} |\n| Price | GBP |\n\nAfterwards."
    pages, cut = _export(server, browser, {"type": "text", "content": {"markdown": md}})
    assert cut == [] and "Price" in "".join(pages) and "Afterwards" in "".join(pages)
    _printed_once(pages, 110)


def test_a_row_that_fits_moves_whole(server, browser):
    rows = [["Item", "Detail"]] + [[f"Row{i}", _long(24, f"{'ABCDEF'[i]}")] for i in range(5)]
    pages, cut = _export(server, browser, _table(rows))
    assert cut == []
    for m in "ABCDE":
        assert len([p for p in pages if re.search(m + r"\d{3}", p)]) == 1
