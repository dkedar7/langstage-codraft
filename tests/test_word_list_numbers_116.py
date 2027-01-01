"""Every list in the Word and PowerPoint files has its own numbers (gh #116)."""
from __future__ import annotations

import io

import pytest
from docx import Document

from langstage_codraft.exporters import md_blocks, to_docx
from langstage_codraft.importers import _WordNumbers, from_docx
from langstage_codraft.store import Store

MEMO = """To start:

1. Open the valve.
2. Press start.

To stop:

3. Press stop.
4. Close it.

Checks:

1. Daily
   1. Oil level
   2. Pressure
      - by hand
2. Weekly

- one
  - two
"""


def _store(tmp_path, *blocks):
    store = Store(tmp_path / "c.db")
    doc = store.create_document("T", blocks=[])["id"]
    store.insert_blocks(doc, list(blocks))
    return store, doc


def _numbered(data, *, without=()):
    """(level, label, text) of each list paragraph, counted as Word counts."""
    d = Document(io.BytesIO(data))
    numbers = _WordNumbers(d.part.numbering_part.element, d.styles.element)
    out = []
    for p in d.element.body.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
        got = numbers.of(p)
        text = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t") or t.tag.endswith("}delText"))
        if got:
            out.append((got[1], got[2], text))
    return out


def test_each_list_has_its_own_numbers_and_levels(tmp_path):
    store, doc = _store(tmp_path, {"type": "text", "content": {"markdown": MEMO}},
                        {"type": "text", "content": {"markdown": "1. Another block"}},
                        {"type": "references", "content": {}})
    refs = [{"id": "r", "title": "Pump care", "year": 2024}, {"id": "q", "title": "Valves", "year": 2023}]
    data = to_docx(store, doc, {}, refs)
    got = _numbered(data)
    assert [(lvl, label) for lvl, label, _ in got] == [
        (0, "1."), (0, "2."), (0, "3."), (0, "4."), (0, "1."), (1, "1."), (1, "2."), (2, ""), (0, "2."),
        (0, ""), (1, ""), (0, "1."), (0, "1."), (0, "2.")]
    text = "\n\n".join(b["content"].get("markdown", "") for b in from_docx(data).blocks)
    for line in ("3. Press stop.", "1. Daily", "    1. Oil level", "    2. Pressure", "2. Weekly"):
        assert line in text.splitlines(), text


@pytest.mark.parametrize("md,want", [
    ("1. a\n\n2. b", [(0, 1, True), (0, 2, False)]),                          # a loose list is one list
    ("1. a\n\npara\n\n1. b", [(0, 1, True), (0, 1, True)]),
    ("1. a\nmore of a\n2. b", [(0, 1, True), (0, 2, False)]),                 # its text runs on
    ("1. a\n\n   more of a\n\n2. b", [(0, 1, True), (0, 2, False)]),          # a second paragraph
    ("1. a\n## H\n1. b", [(0, 1, True), (0, 1, True)]),
    ("1. a\n2) b", [(0, 1, True), (0, 2, True)]),
    ("- a\n  1. b\n- c\n  1. d", [(0, 0, True), (1, 1, True), (0, 1, False), (1, 1, True)]),
    ("10. a\n    1. b\n11. c", [(0, 10, True), (1, 1, True), (0, 11, False)]),
    ("1. a\n\t- b\n2. c", [(0, 1, True), (1, 0, True), (0, 2, False)]),
])
def test_which_list_an_item_is_in(md, want):
    assert [(t.level, t.number, t.first) for k, t in md_blocks(md) if k in ("ul", "ol")] == want


def test_a_redline_counts_what_stays(tmp_path):
    """A deleted item has its own number and doesn't move the others."""
    store, doc = _store(tmp_path, {"type": "text", "content": {"markdown": ""}})
    block = store.list_blocks(doc)[0]
    new = "1. Alpha\n2. Beta\n3. Gamma"
    for old in ("1. Zulu things\n2. Beta\n3. Gamma", "1. Beta\n2. Gamma", "1. Alpha\n\npara\n\n1. Old\n2. Beta\n3. Gamma"):
        plan = [{"op": "edit", "block": {**block, "content": {"markdown": new}},
                 "before": {"markdown": old}, "author": "agent", "at": None}]
        data = to_docx(store, doc, {}, [], plan=plan)
        labels = {t: n for _, n, t in _numbered(data)}
        assert labels["Gamma"] == "3." and labels["Beta"] == "2."
