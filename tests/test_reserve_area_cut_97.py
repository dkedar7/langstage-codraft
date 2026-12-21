"""A reserved area that cuts the author's text off says so, or is refused (gh #97).

``reserve_area`` is styling, so it applies at once. A rectangle over the whole content
box (``repeat="all"``) pushed every block onto a page of its own and cut most of a long
paragraph out of every export, and the tool answered a plain "Reserved ...". It now
carries the OVERFLOW note like the other look-changing tools (#92), refuses a rectangle
that leaves no content area, and the export's hint names the reserved area.

The real measurement needs Chromium; these use a stand-in renderer.
"""
from __future__ import annotations

import httpx
import pytest
from click.testing import CliRunner

from langstage_codraft import cli, render, standalone
from langstage_codraft.server import cut_off_message, has_reserved_area
from langstage_codraft.tools import reserve_area


class _Renderer:
    def __init__(self, cut):
        self.cut, self.calls = cut, 0

    def call(self, value):
        return value

    def cut_off(self, doc_id, preview=False):
        self.calls += 1
        return [{"block_id": b, "page": 2, "type": "text"} for b in self.cut()]


@pytest.fixture
def doc(store):
    d = store.create_document("Q3 report")
    ids = [store.insert_block(d["id"], "text", {"markdown": f"Paragraph {i} of the author's findings."},
                              author="author")["id"] for i in range(3)]
    return d, ids


def _spacers(store, doc_id):
    return [b for b in store.list_blocks(doc_id) if b["type"] == "spacer"]


def _use(monkeypatch, cut):
    r = _Renderer(cut)
    monkeypatch.setattr(render, "get_renderer", lambda: r)
    return r


def _reserve(cfg, **kw):
    args = {"page": 1, "x_px": 76, "y_px": 76, "w_px": 665, "h_px": 300, **kw}
    return reserve_area.func(config=cfg, **args)


def test_a_reservation_that_cuts_blocks_off_says_so_and_names_the_area_as_the_fix(store, cfg_for, doc, monkeypatch):
    d, ids = doc
    _use(monkeypatch, lambda: ids if _spacers(store, d["id"]) else [])
    out = _reserve(cfg_for(d["id"]), h_px=800, repeat="all")
    assert out.startswith("Reserved 665x800px at (76,76) on page 1: blk_")
    assert "OVERFLOW: 3 block(s) cut off" in out and ids[0] in out
    assert "shrink or move the reserved area" in out and "remove=True" in out and "restore_design" in out
    # the page and the boxes aren't the cause: that advice would send the agent the wrong way
    assert "a larger page" not in out and "auto_height" not in out


def test_a_reservation_that_cuts_nothing_off_is_a_plain_success(store, cfg_for, doc, monkeypatch):
    d, _ = doc
    r = _use(monkeypatch, lambda: [])
    out = _reserve(cfg_for(d["id"]))
    assert out.startswith("Reserved 665x300px") and "OVERFLOW" not in out and r.calls == 1


def test_without_a_renderer_the_reservation_still_applies(store, cfg_for, doc):
    d, _ = doc
    out = _reserve(cfg_for(d["id"]))
    assert out.startswith("Reserved") and "OVERFLOW" not in out and len(_spacers(store, d["id"])) == 1


def test_a_reservation_over_the_whole_content_box_is_refused_and_nothing_changes(store, cfg_for, doc):
    d, _ = doc
    history = store.design_history(d["id"])
    # The issue's rectangle: the Letter content box (20 mm margins) on every page.
    out = _reserve(cfg_for(d["id"]), h_px=905, repeat="all")
    assert "REFUSED, nothing changed" in out and "10 mm" in out
    assert _spacers(store, d["id"]) == []
    assert store.design_history(d["id"]) == history


def test_a_reservation_bigger_than_the_page_is_refused(store, cfg_for, doc):
    d, _ = doc
    out = _reserve(cfg_for(d["id"]), x_px=0, y_px=0, w_px=816, h_px=1056)
    assert "REFUSED, nothing changed" in out and _spacers(store, d["id"]) == []


@pytest.mark.parametrize("rect", [
    {"h_px": 860},                       # about 12 mm free below
    {"x_px": 120, "w_px": 621, "h_px": 905},  # a strip free on the left
    {"y_px": 130, "h_px": 851},          # a strip free above
])
def test_a_reservation_that_leaves_a_strip_free_is_applied(store, cfg_for, doc, rect):
    d, _ = doc
    out = _reserve(cfg_for(d["id"]), **rect)
    assert out.startswith("Reserved"), out
    assert len(_spacers(store, d["id"])) == 1


def test_removing_a_reservation_is_never_refused(store, cfg_for, doc, monkeypatch):
    d, _ = doc
    _reserve(cfg_for(d["id"]))
    r = _use(monkeypatch, lambda: [])
    out = _reserve(cfg_for(d["id"]), x_px=0, y_px=0, w_px=816, h_px=1056, remove=True)
    assert out.startswith("Removed 1 reserved area(s)") and _spacers(store, d["id"]) == []
    assert r.calls == 0  # freeing room can't cut anything off: no measuring


def test_a_pageless_document_has_no_room_check(store, cfg_for, doc):
    d, _ = doc
    store.update_document(d["id"], settings={"mode": "pageless"})
    assert store.get_document(d["id"])["settings"]["mode"] == "pageless"
    out = _reserve(cfg_for(d["id"]), h_px=905)
    assert "REFUSED" not in out


# ------------------------------------------------------------- the export's hint
def test_the_export_hint_names_a_reserved_area_only_when_there_is_one(store, doc):
    d, ids = doc
    rec = [{"block_id": ids[0], "page": 2}]
    assert "reserved area" not in cut_off_message(rec)
    assert "Give the block more height" in cut_off_message(rec)
    assert "shrink or remove a reserved area (Design)" in cut_off_message(rec, reserved=True)
    assert not has_reserved_area(store.list_blocks(d["id"]))
    store.reserve_area(d["id"], {"page": 1, "x": 76, "y": 76, "w": 665, "h": 300})
    assert has_reserved_area(store.list_blocks(d["id"]))


class _Standalone:
    def __init__(self, data_dir=None, *, cfg=None, store=None):
        pass

    def start(self):
        return self

    def close(self):
        pass

    def get(self, doc_id, fmt="pdf", strict=False):
        headers = {"content-type": "application/pdf", "x-codraft-cut-off": "blk_long@2"}
        if doc_id == "doc_reserved":
            headers["x-codraft-reserved-area"] = "1"
        return httpx.Response(200, content=b"pdf", headers=headers)


def test_the_cli_warning_names_a_reserved_area_when_the_export_says_there_is_one(monkeypatch, tmp_path):
    monkeypatch.setattr(standalone, "Standalone", _Standalone)
    out = tmp_path / "r.pdf"
    res = CliRunner().invoke(cli.main, ["export", "doc_reserved", "-o", str(out), "--data-dir", str(tmp_path / "d")])
    assert res.exit_code == 0, res.output
    assert "shrink or remove a reserved area (Design)" in res.output and "--strict" in res.output
    res = CliRunner().invoke(cli.main, ["export", "doc_plain", "-o", str(out), "--data-dir", str(tmp_path / "d")])
    assert "[warn]" in res.output and "reserved area" not in res.output
