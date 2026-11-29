"""gh #82: an edit that removes a block's sources waits for the author in every mode,
as propose_delete does; other edits on a source-carrying block still apply in auto."""

import pytest

from langstage_codraft.tools import propose_edit

SRC = {"key": "rivera2024", "title": "Fleet costs", "authors": "Rivera, A.", "year": "2024"}
OTHER = {"key": "chen2023", "title": "Depot budgets", "url": "https://example.org/depots"}


def call(cfg, **kw):
    return propose_edit.invoke(kw, config=cfg)


@pytest.fixture
def doc(store, cfg_for):
    def make(approval="auto", refs=(SRC,)):
        d = store.create_document("Sources", settings={"approval": approval})
        b = store.insert_block(d["id"], "text", {"markdown": "Costs rose 12% [@rivera2024]."}, refs=list(refs))
        store.insert_block(d["id"], "references", {"title": "References"})
        return d, b, cfg_for(d["id"])
    return make


def test_dropping_every_reference_waits_in_auto(store, doc):
    d, b, cfg = doc()
    out = call(cfg, block_id=b["id"], content="Costs rose 12%.", references=[])
    assert "WAITING for the author" in out and "removes 1 source(s)" in out
    now = store.get_block(b["id"])
    assert now["content"]["markdown"] == "Costs rose 12% [@rivera2024]." and len(now["refs"]) == 1
    (sg,) = store.list_suggestions(d["id"], status="pending")
    assert sg["kind"] == "edit" and sg["block_id"] == b["id"]


def test_dropping_one_of_two_references_waits(store, doc):
    d, b, cfg = doc(refs=(SRC, OTHER))
    out = call(cfg, block_id=b["id"], content="Costs rose 12% [@rivera2024].", references=[SRC])
    assert "WAITING" in out and "removes 1 source(s)" in out
    assert len(store.get_block(b["id"])["refs"]) == 2


def test_emptying_a_block_that_cites_waits_even_without_references(store, doc):
    d, b, cfg = doc()
    out = call(cfg, block_id=b["id"], content="")
    assert "WAITING for the author" in out
    assert store.get_block(b["id"])["content"]["markdown"].startswith("Costs rose")


@pytest.mark.parametrize("refs", [None, [SRC], [SRC, OTHER]])
def test_keeping_or_adding_sources_still_applies_in_auto(store, doc, refs):
    d, b, cfg = doc()
    out = call(cfg, block_id=b["id"], content="Costs rose 12% this year [@rivera2024].",
               **({} if refs is None else {"references": refs}))
    assert "WAITING" not in out and out.startswith("Applied")
    now = store.get_block(b["id"])
    assert "this year" in now["content"]["markdown"] and len(now["refs"]) == len(refs or [SRC])


def test_a_block_without_sources_can_be_emptied_in_auto(store, cfg_for):
    d = store.create_document("Plain", settings={"approval": "auto"})
    b = store.insert_block(d["id"], "text", {"markdown": "Draft."})
    out = call(cfg_for(d["id"]), block_id=b["id"], content="", references=[])
    assert out.startswith("Applied") and "WAITING" not in out


def test_required_mode_still_waits_and_says_why(store, doc):
    d, b, cfg = doc(approval="required")
    out = call(cfg, block_id=b["id"], content="Costs rose 12%.", references=[])
    assert "WAITING for the author" in out
    out = call(cfg, block_id=b["id"], content="Costs rose 12% this year [@rivera2024].")
    assert "waiting for the author's approval" in out and "WAITING" not in out


def test_a_split_draft_that_drops_sources_waits(store, doc):
    d, b, cfg = doc()
    long = "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(3))
    out = call(cfg, block_id=b["id"], content=long, references=[])
    assert out.startswith("Suggestion") and "WAITING for the author" in out
    assert len(store.get_block(b["id"])["refs"]) == 1
