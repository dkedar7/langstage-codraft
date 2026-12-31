"""Small fixes from the rolling list of minor findings (gh #99)."""
from __future__ import annotations

import pytest
from langchain_core.messages import HumanMessage

from langstage_codraft import refs
from langstage_codraft.agent import demo_turn, resolve
from langstage_codraft.config import CodraftConfig
from langstage_codraft.importers import from_markdown
from langstage_codraft.store import Invalid


@pytest.mark.parametrize("authors,kept", [
    ("Williams, D. R.", "Williams, D. R."), ("Rivera, A. et al.", "Rivera, A. et al."),
    ("Acme Research.", "Acme Research"), ("Rivera, A.,", "Rivera, A."), ("Rivera and Chen", "Rivera and Chen")])
def test_a_footnote_keeps_the_authors_initial(authors, kept):
    got = refs.parse_citation(f"{authors} (2024). Fact Sheet. Example Press.")
    assert got == {"authors": kept, "year": "2024", "title": "Fact Sheet", "publisher": "Example Press"}


@pytest.mark.parametrize("heading,title", [
    ("My Tool [![license](https://example.org/x.svg)](https://example.org) ![CI](https://example.org/b.svg)", "My Tool"),
    ("My Tool [![CI][img]][ci]", "My Tool"),
    ("![Acme](https://example.org/logo.png)", "Acme"),
    ("My [linked](https://example.org) Tool", "My linked Tool")])
def test_badges_stay_out_of_the_title(heading, title):
    imp = from_markdown(f"# {heading}\n\nHello.\n\n[img]: https://example.org/x.svg\n[ci]: https://example.org\n")
    assert imp.title == imp.blocks[0]["content"]["text"] == title
    assert bool(imp.notes) == ("![" in heading and title == "My Tool")


def test_toml_front_matter():
    imp = from_markdown('+++\nversion = "2.1"\n[params]\nx = 1\n+++\n\n# Code of Conduct\n\nHello.\n')
    assert imp.title == "Code of Conduct" and len(imp.blocks) == 2
    imp = from_markdown('+++\ntitle = "Front"\nauthors = ["Dana", "Lee"]\ndate = 2026-01-05T10:00:00Z\n+++\nBody.')
    assert imp.title == "Front" and imp.blocks[1]["content"]["markdown"] == "*Dana, Lee · 2026-01-05*"
    assert from_markdown("+++\nnot toml\n+++\n").blocks[0]["content"]["markdown"].startswith("+++")


@pytest.mark.parametrize("key", ["columns", "headers"])
def test_column_names_outside_the_rows_are_refused(store, key):
    d = store.create_document("Doc")
    bad = {key: ["Item", "Cost"], "rows": [["Staff", "18,400"]]}
    with pytest.raises(Invalid, match="first row"):
        store.propose(d["id"], "insert", {"type": "table", "content": bad})
    b = store.insert_block(d["id"], "table", {"rows": [["Item", "Cost"], ["Staff", "1"]]})
    with pytest.raises(Invalid, match="first row"):
        store.propose(d["id"], "edit", {"content": bad}, block_id=b["id"])
    # A document that already holds the field still duplicates.
    store.insert_block(d["id"], "table", bad)
    assert len(store.list_blocks(store.duplicate_document(d["id"])["id"])) == 2


@pytest.mark.parametrize("ask,topic", [
    ("Write an introduction", "introduction"), ("Draft an agenda for Monday", "agenda for Monday"),
    ("Write a summary", "summary"), ("Write about the fleet", "fleet"), ("Add animals", "animals"),
    ("Write", "this topic")])
def test_the_demo_reads_its_topic(ask, topic):
    call = demo_turn([HumanMessage(ask)])["tool_calls"][0]
    assert call["args"]["content"].startswith(f"On {topic}: ")


def test_the_no_agent_hint_names_every_key(monkeypatch):
    for k in ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    hint = resolve(CodraftConfig.resolve(use_toml=False))[1]["hint"]
    assert all(k in hint for k in ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"))
