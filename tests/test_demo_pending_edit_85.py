"""The keyless demo never proposes read_blocks labels as text (gh #85).

``read_blocks`` shows a block with a pending agent edit in two labelled parts, and the
demo co-author treated everything after the header line as the block's text. So
"Address all comments" twice proposed ``ACCEPTED (what the author's document has now,
N words):`` as content. It also counted ``propose_edit`` calls rather than recorded
suggestions, and told the author "Proposed a revision" before knowing whether one was.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from langstage_codraft.agent import _demo_block_bodies, build_demo_agent
from langstage_codraft.config import CodraftConfig
from langstage_codraft.server import create_app
from langstage_codraft.store import Store

TEXT = "Tides are caused by the Moon. The Sun matters too."


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = CodraftConfig.resolve(overrides={"data_dir": tmp_path / "data", "port": 8798}, use_toml=False)
    store = Store(tmp_path / "data" / "codraft.db")
    app = create_app(cfg, build_demo_agent(), {"kind": "demo", "label": "demo", "missing_tools": []}, store=store)
    with TestClient(app) as c:
        yield c


def _chat(c, did, message):
    with c.stream("POST", f"/api/docs/{did}/chat", json={"message": message}) as r:
        return "".join(r.iter_text())


def _doc(c, did):
    return c.get(f"/api/docs/{did}").json()


def _pending(c, did):
    return [s for s in _doc(c, did)["suggestions"] if s["status"] == "pending"]


def _replies(c, did):
    doc = _doc(c, did)
    out = []
    for cm in doc.get("comments", []):
        out += [r.get("body", "") for r in cm.get("replies", [])]
    return out


@pytest.fixture
def commented(app):
    did = app.post("/api/docs", json={"title": "Repro"}).json()["id"]
    b = app.post(f"/api/docs/{did}/blocks", json={"type": "text", "content": {"markdown": TEXT}}).json()["id"]
    app.post(f"/api/docs/{did}/comments", json={"body": "Make this shorter", "block_id": b})
    return did


def test_a_second_pass_proposes_no_labels(app, commented):
    did = commented
    _chat(app, did, "Address all comments")
    (first,) = _pending(app, did)
    assert first["payload"]["content"] == {"markdown": "Tides are caused by the Moon."}

    reply = _chat(app, did, "Address all comments")
    pending = _pending(app, did)
    assert [s["id"] for s in pending] == [first["id"]]  # nothing new, nothing replaced
    for s in pending:
        assert "ACCEPTED" not in str(s["payload"]) and "PENDING EDIT" not in str(s["payload"])
    assert "Nothing new to propose" in reply
    assert "proposed 1 edit" not in reply


def test_replies_only_when_a_suggestion_was_recorded(app, commented):
    did = commented
    first = _chat(app, did, "Address all comments")
    assert "Done. I proposed 1 edit(s)" in first
    assert _replies(app, did) == ["Proposed a revision; accept or reject it on the block."]
    _chat(app, did, "Address all comments")
    # The earlier suggestion still stands, so no second "Proposed a revision".
    assert _replies(app, did) == ["Proposed a revision; accept or reject it on the block."]


def test_a_revision_that_changes_nothing_is_not_counted(app):
    did = app.post("/api/docs", json={"title": "Formal"}).json()["id"]
    b = app.post(f"/api/docs/{did}/blocks",
                 json={"type": "text", "content": {"markdown": "The tide rises twice a day."}}).json()["id"]
    app.post(f"/api/docs/{did}/comments", json={"body": "Make this more formal", "block_id": b})
    reply = _chat(app, did, "Address all comments")
    assert _pending(app, did) == []
    assert "I didn't propose any edits" in reply
    assert "proposed 1 edit" not in reply
    assert _replies(app, did) == ["The demo agent found nothing to change here."]


def test_the_parser_reads_the_authors_text_not_the_labels():
    out = (
        "[blk_1] text · 1 version(s) · layout {} · 6 words\n"
        "ACCEPTED (what the author's document has now, 10 words):\n"
        f"{TEXT}\n"
        "YOUR PENDING EDIT sug_1 (waiting for the author; a new propose_edit replaces it; 6 words):\n"
        "Tides are caused by the Moon.\n\n"
        "[blk_2] text · 1 version(s) · layout {} · 3 words\nJust plain text."
    )
    assert _demo_block_bodies(out) == {"blk_1": ("text", TEXT), "blk_2": ("text", "Just plain text.")}
