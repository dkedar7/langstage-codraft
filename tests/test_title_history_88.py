"""The agent's rename of a document is a design step the author can undo (gh #88).

``set_document_style(title=...)`` renamed the document at once, in ``required`` mode too,
and nothing kept the old title: no suggestion, no design-history step, no checkpoint. The
title is printed (``{title}`` in headers and footers, export names), and styling is the
agent's to change without approval only because it is cheap to undo. So a rename is now
logged with the look: its step keeps the old title, ``restore_design`` and the restyle
notice's Undo put it back, and the step's summary tells the author what happened.
"""
from __future__ import annotations

import asyncio
import json
import re
import sys

import pytest
from fastapi.testclient import TestClient

from langstage_codraft.agent import build_demo_agent
from langstage_codraft.config import CodraftConfig
from langstage_codraft.design_history import summarize, with_titles
from langstage_codraft.server import create_app
from langstage_codraft.store import Store
from langstage_codraft.tools import begin_turn, list_design_history, set_document_style


def _cfg(doc_id):
    return {"configurable": {"thread_id": doc_id}}


def test_the_agents_rename_is_a_step_that_undo_reverses(store):
    d = store.create_document("Q3 Board Report")
    assert store.get_document(d["id"])["settings"]["approval"] == "required"
    begin_turn(d["id"], "msg-1")
    out = set_document_style.func(title="Totally Different Title", config=_cfg(d["id"]))
    assert "Renamed 'Q3 Board Report' to 'Totally Different Title'" in out
    (step,) = store.design_history(d["id"])
    assert step["kind"] == "agent" and step["undoable"]
    assert step["summary"] == "renamed 'Q3 Board Report' → 'Totally Different Title'"
    assert "renamed 'Q3 Board Report'" in list_design_history.func(config=_cfg(d["id"]))
    assert store.last_agent_design(d["id"])["id"] == step["id"]

    res = store.restore_design(d["id"], step["id"], only=True)
    assert res["changed"] and res["settings"]
    assert store.get_document(d["id"])["title"] == "Q3 Board Report"
    # The undo is a step too, so the rename can be redone the same way.
    undo = store.design_history(d["id"])[0]
    assert undo["restore_of"] == step["id"]
    store.restore_design(d["id"], undo["id"], only=True)
    assert store.get_document(d["id"])["title"] == "Totally Different Title"


def test_a_rename_in_one_turn_with_a_restyle_is_one_step(store):
    d = store.create_document("Brief")
    begin_turn(d["id"], "msg-1")
    set_document_style.func(columns=2, config=_cfg(d["id"]))
    set_document_style.func(title="Board brief", config=_cfg(d["id"]))
    (step,) = store.design_history(d["id"])
    assert "renamed 'Brief' → 'Board brief'" in step["summary"] and "1 → 2 columns" in step["summary"]
    store.restore_design(d["id"], step["id"], only=False)
    doc = store.get_document(d["id"])
    assert doc["title"] == "Brief" and doc["settings"]["columns"] == 1


def test_undoing_the_agents_restyle_keeps_the_authors_later_rename(store):
    d = store.create_document("Draft")
    begin_turn(d["id"], "msg-1")
    set_document_style.func(title="Agent name", config=_cfg(d["id"]))
    agent_step = store.design_history(d["id"])[0]
    store.update_document(d["id"], title="Author name", by="author")
    res = store.restore_design(d["id"], agent_step["id"], only=True)
    assert store.get_document(d["id"])["title"] == "Author name"
    assert res["kept"] == 1


def test_a_style_change_without_a_rename_says_nothing_about_the_title(store):
    d = store.create_document("Same")
    begin_turn(d["id"], "msg-1")
    out = set_document_style.func(columns=2, config=_cfg(d["id"]))
    assert "Renamed" not in out
    (step,) = store.design_history(d["id"])
    assert "renamed" not in step["summary"]
    out = set_document_style.func(title="Same", config=_cfg(d["id"]))
    assert "Renamed" not in out


def test_steps_logged_before_titles_were_recorded_leave_the_title_alone(store):
    d = store.create_document("Old doc")
    store.update_document(d["id"], settings={"columns": 2}, by="agent", group="t1")
    # A step written by 0.12.9: its settings_before has no title.
    row = store._one("SELECT id, settings_before FROM design_history WHERE doc_id = ?", (d["id"],))
    before = json.loads(row["settings_before"])
    before.pop("title")
    store._db.execute("UPDATE design_history SET settings_before = ? WHERE id = ?", (json.dumps(before), row["id"]))
    store._db.commit()
    store.update_document(d["id"], title="Renamed later", by="author")
    steps = store.design_history(d["id"])
    old = steps[-1]
    assert old["summary"] == "1 → 2 columns"
    store.restore_design(d["id"], old["id"], only=False)
    doc = store.get_document(d["id"])
    assert doc["settings"]["columns"] == 1
    # Undoing everything from the old step also undoes the later (recorded) rename.
    assert doc["title"] == "Old doc"


def test_with_titles_fills_missing_titles_from_the_state_after():
    entries = [{"settings_before": {"columns": 1}}, {"settings_before": None},
               {"settings_before": {"columns": 2, "title": "B"}}]
    with_titles(entries, "C")
    assert entries[0]["settings_before"]["title"] == "B"
    assert entries[2]["settings_before"]["title"] == "B"


def test_summary_quotes_and_shortens_long_titles():
    long = "x" * 60
    s = summarize({"title": "A"}, {"title": long})
    assert s.startswith("renamed 'A' → 'xxx") and s.endswith("…'") and len(s) < 70


def test_the_editor_sees_the_rename_in_the_design_history_route(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = CodraftConfig.resolve(overrides={"data_dir": tmp_path / "data", "port": 8797}, use_toml=False)
    st = Store(tmp_path / "data" / "codraft.db")
    app = create_app(cfg, build_demo_agent(), {"kind": "demo", "label": "demo", "missing_tools": []}, store=st)
    with TestClient(app) as c:
        did = c.post("/api/docs", json={"title": "Plan"}).json()["id"]
        st.update_document(did, title="Agent plan", by="agent", group="turn-1")
        (step,) = c.get(f"/api/docs/{did}/design-history").json()["steps"]
        assert step["kind"] == "agent" and step["undoable"] and "renamed 'Plan' → 'Agent plan'" in step["summary"]
        r = c.post(f"/api/docs/{did}/design-history/{step['id']}/restore", json={"only": True})
        assert r.status_code == 200 and r.json()["doc"]["title"] == "Plan"


def test_the_issue_repro_over_mcp_stdio(tmp_path):
    mcp = pytest.importorskip("mcp")
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def main():
        params = StdioServerParameters(command=sys.executable,
                                       args=["-m", "langstage_codraft.cli", "mcp", "--data-dir", str(tmp_path), "--port", "1"])
        async with stdio_client(params) as (r, w):
            async with mcp.ClientSession(r, w) as s:
                await s.initialize()

                async def call(name, **a):
                    return (await s.call_tool(name, a)).content[0].text

                out = await call("create_document", title="Q3 Board Report", template="report")
                doc = re.search(r"doc_\w+", out).group(0)
                await call("set_document_style", doc_id=doc, title="Totally Different Title")
                hist = await call("list_design_history", doc_id=doc)
                assert "renamed 'Q3 Board Report' → 'Totally Different Title'" in hist
                step = re.search(r"dsn_\w+", hist).group(0)
                await call("restore_design", doc_id=doc, step_id=step)
                return await call("get_document", doc_id=doc)

    first = asyncio.run(main()).splitlines()[0]
    assert "'Q3 Board Report'" in first
