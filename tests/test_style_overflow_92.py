"""A document-wide style change reports blocks the PAGE cuts off, not only boxed ones (gh #92).

``set_document_style(page_w_mm=89, page_h_mm=51)`` (a business card) or a huge
``set_typography`` font cut off every ordinary flowing block in the print view, and the
tool still said a plain "Style updated". The OVERFLOW note ran only when some block had a
fixed height or pin box. Margins that leave no content area at all are refused.

The real measurement needs Chromium; these use a stand-in renderer.
"""
from __future__ import annotations

import pytest

from langstage_codraft import render
from langstage_codraft.tools import set_document_style, set_typography


class _Renderer:
    def __init__(self, cut):
        self.cut, self.calls = cut, 0

    def call(self, value):
        return value

    def cut_off(self, doc_id, preview=False):
        self.calls += 1
        return [{"block_id": b, "page": 1, "type": "text"} for b in self.cut()]


@pytest.fixture
def doc(store):
    d = store.create_document("Card")
    ids = [store.insert_block(d["id"], "text", {"markdown": f"Paragraph {i} of the author's text."},
                              author="author")["id"] for i in range(8)]
    return d, ids


def _use(monkeypatch, cut):
    r = _Renderer(cut)
    monkeypatch.setattr(render, "get_renderer", lambda: r)
    return r


def test_a_page_size_that_cuts_flowing_blocks_off_says_so(store, cfg_for, doc, monkeypatch):
    d, ids = doc
    small = lambda: store.get_document(d["id"])["settings"].get("page_w_mm") == 89  # noqa: E731
    _use(monkeypatch, lambda: ids if small() else [])
    out = set_document_style.func(page_w_mm=89, page_h_mm=51, config=cfg_for(d["id"]))
    assert out.startswith("Style updated:")
    assert "OVERFLOW: 8 block(s) cut off" in out and ids[0] in out and "(and 2 more)" in out
    assert "a larger page, smaller margins or a smaller font" in out
    assert "auto_height" not in out  # none of them has a box: that advice doesn't apply
    assert "restore_design" in out


def test_a_font_size_that_cuts_flowing_blocks_off_says_so(store, cfg_for, doc, monkeypatch):
    d, ids = doc
    _use(monkeypatch, lambda: ids[:1])
    out = set_typography.func(font_size_px=40, config=cfg_for(d["id"]))
    assert "OVERFLOW: 1 block(s) cut off" in out and ids[0] in out


def test_boxed_and_page_cut_offs_get_both_fixes(store, cfg_for, doc, monkeypatch):
    d, ids = doc
    store.set_layout(ids[0], {"height": 30})
    _use(monkeypatch, lambda: ids[:2])
    out = set_typography.func(font_size_px=30, config=cfg_for(d["id"]))
    assert "auto_height=True" in out and "a larger page" in out


def test_nothing_cut_off_is_a_plain_success(store, cfg_for, doc, monkeypatch):
    d, _ = doc
    r = _use(monkeypatch, lambda: [])
    out = set_document_style.func(columns=2, config=cfg_for(d["id"]))
    assert out.startswith("Style updated:") and "OVERFLOW" not in out and r.calls == 1


def test_without_a_renderer_the_change_still_applies(store, cfg_for, doc):
    d, _ = doc
    out = set_typography.func(font_size_px=18, config=cfg_for(d["id"]))
    assert "OVERFLOW" not in out and not out.startswith("ERROR")


@pytest.mark.parametrize("kw", [
    {"page_size": "a5", "margin_mm": 75},
    {"page_w_mm": 89, "page_h_mm": 51, "margin_mm": 22},
    {"margin_left_mm": 105, "margin_right_mm": 105},
])
def test_margins_that_leave_no_room_are_refused(store, cfg_for, doc, kw):
    d, _ = doc
    before = store.get_document(d["id"])["settings"]
    out = set_document_style.func(config=cfg_for(d["id"]), **kw)
    assert out.startswith("ERROR: REFUSED, nothing changed") and "no block would print" in out
    assert store.get_document(d["id"])["settings"] == before


def test_a_small_page_with_room_is_allowed(store, cfg_for, doc):
    d, _ = doc
    out = set_document_style.func(page_w_mm=89, page_h_mm=51, margin_mm=5, config=cfg_for(d["id"]))
    assert out.startswith("Style updated:")
