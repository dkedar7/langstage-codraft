r"""Word and PowerPoint exports read Markdown's backslash escapes as the editor does (gh #114):
``\[`` prints ``[`` and never opens a style, and a code span is left alone."""
from __future__ import annotations

import io

import docx
import pytest
from docx import Document
from pptx import Presentation
from test_redline_65 import check_well_formed, export, words

from langstage_codraft import exporters
from langstage_codraft.importers import from_docx, from_markdown

# Markdown, the text it prints, and the (text, style) runs that are formatted.
CASES = [
    (r"1\. The Recipient agrees.", "1. The Recipient agrees.", []),
    (r"Between \[Acme\] and \[Investor\].", "Between [Acme] and [Investor].", []),
    ("Signed: " + r"\_" * 4, "Signed: ____", []),
    (r"Rate \* 2 and more \*see note", "Rate * 2 and more *see note", []),
    ("Rate * 2 and more *see note", "Rate * 2 and more *see note", []),
    (r"Costs \$5 in a\_b", "Costs $5 in a_b", []),
    ("file_name_one stays", "file_name_one stays", []),
    ("ends with \\", "ends with \\", []),
    (r"C:\temp and \\\\server", r"C:\temp and \\server", []),
    (r"\\*soft*", r"\soft", [("soft", {"italic": True})]),
    (r"**\[Acme\] a\*b**", "[Acme] a*b", [("[Acme] a*b", {"bold": True})]),
    (r"***\[Acme\]***", "[Acme]", [("[Acme]", {"bold": True, "italic": True})]),
    (r"[see \[1\]](https://example.org/a\_b) \[x\]", "see [1] [x]",
     [("see [1]", {"link": "https://example.org/a_b"})]),
    (r"\~\~old\~\~ x\^2\^ \<sup>", "~~old~~ x^2^ <sup>", []),
    (r"run `a\_b \[x\]` or \`y\`", r"run a\_b \[x\] or `y`", [(r"a\_b \[x\]", {"code": True})]),
    (r"*use `a*b`* and ``c`\*d``", r"use a*b and c`\*d",
     [("use ", {"italic": True}), ("a*b", {"italic": True, "code": True}), (r"c`\*d", {"code": True})]),
]


@pytest.mark.parametrize("md,text,styled", CASES)
def test_runs(md, text, styled):
    runs = exporters.md_runs(md)
    assert "".join(t for t, _ in runs) == text
    assert [(t, {k: bool(v) for k, v in st.items()}) for t, st in runs if st] == [
        (t, {k: bool(v) for k, v in st.items()}) for t, st in styled]


# One line of each kind of Markdown that carries text, with what it prints.
DOC = "\n".join([
    r"## 2\. Terms \[draft\]", "", r"1\. Between \[Acme\] and", r"a\_b.", "", r"- Rate \* 2 \*see", "",
    r"1. Pay \$5", "", r"> \> quoted \_", "", r"Line one\ ".rstrip(), "line two", "",
    r"| Name \[x\] | a \| b |", "|---|---|", r"| `a\_b` | c\\ |", "", "```", r"raw \[x\]", "```"])
PRINTED = ["2. Terms [draft]", "1. Between [Acme] and a_b.", "Rate * 2 *see", "Pay $5", "> quoted _",
           "Line one line two"]


def test_word_every_kind_of_block(store):
    d = store.create_document("Doc")
    store.insert_block(d["id"], "text", {"markdown": DOC})
    store.insert_block(d["id"], "table", {"rows": [[r"\[Fee\]"], [r"\$5 \* 2"]], "header": True})
    store.insert_block(d["id"], "row", {"cells": [r"\[left\]", "```\n\\[raw\\]\n```"]})
    # A heading block is plain text: what is typed is what prints.
    store.insert_block(d["id"], "heading", {"text": r"Path C:\_x *y*", "level": 2})
    out = docx.Document(io.BytesIO(export(store, d["id"])))
    assert [p.text for p in out.paragraphs if p.text] == [*PRINTED, r"raw \[x\]", r"Path C:\_x *y*"]
    assert [[[c.text for c in r.cells] for r in t.rows] for t in out.tables] == [
        [["Name [x]", "a | b"], [r"a\_b", "c\\"]], [["[Fee]"], ["$5 * 2"]], [["[left]", r"\[raw\]"]]]


def test_powerpoint_every_kind_of_block(store):
    d = store.create_document("Doc")
    ids = [store.insert_block(d["id"], "text", {"markdown": DOC})["id"],
           store.insert_block(d["id"], "heading", {"text": r"Path C:\_x *y*", "level": 2})["id"]]
    items = [{"id": i, "x": 0, "y": 0, "w": 400, "h": 400, "fragment": False} for i in ids]
    data = exporters.to_pptx(store, d["id"], {"page_px": (816, 1056), "pages": [{"items": items}]})
    slide = Presentation(io.BytesIO(data)).slides[0]
    text = [p.text for s in slide.shapes for p in s.text_frame.paragraphs]
    assert text == [*PRINTED[:2], "• " + PRINTED[2], "1. " + PRINTED[3], *PRINTED[4:], "Name [x]  |  a | b", "a\\_b  |  c\\",
                    r"raw \[x\]", r"Path C:\_x *y*"]


def test_redline_reads_escapes_on_both_sides(store):
    d = store.create_document("Doc")
    b = store.insert_block(d["id"], "text", {"markdown": r"## \[Part\] 1" + "\n\n" + r"1\. \[Acme\] pays \$5 \*now"})
    cp = store.create_checkpoint(d["id"], "Sent")
    store.edit_block(b["id"], content={"markdown": r"## \[Part\] 2" + "\n\n" + r"1\. \[Acme\] pays \$6 \*now"})
    red = export(store, d["id"], store.redline_since(d["id"], cp["id"]))
    check_well_formed(red)
    assert " ".join(words(red, "del")) == "[Part] 1 1. [Acme] pays $5 *now"
    assert " ".join(words(red, "ins")) == "[Part] 2 1. [Acme] pays $6 *now"


def test_an_escaped_bracket_is_not_a_citation(store):
    d = store.create_document("Doc")
    store.insert_block(d["id"], "text", {"markdown": r"Costs [@acme], \[@acme]"},
                       refs=[{"title": "Costs", "key": "acme"}])
    assert docx.Document(io.BytesIO(export(store, d["id"]))).paragraphs[0].text == "Costs [1], [@acme]"


def test_a_word_file_comes_back_as_it_was(store):
    lines = ["1. The Recipient agrees.", "Between [Acme] and [Investor].", "Signed: ____________",
             "Rate * 2 and more *see note", r"Saved in \\server\share\_old and C:" + "\\", "# not a heading",
             "file_name_one `tick`"]
    d = Document()
    for t in lines:
        d.add_paragraph(t)
    d.add_paragraph().add_run("[Acme] * 2").bold = True
    cells = ["[Fee] ____", r"\\server\_old", "2 * 3 *"]
    t = d.add_table(rows=2, cols=3)
    for i, c in enumerate(cells):
        t.cell(0, i).text = t.cell(1, i).text = c
    buf = io.BytesIO()
    d.save(buf)
    doc = store.create_document("Doc")
    for b in from_docx(buf.getvalue()).blocks:
        store.insert_block(doc["id"], b["type"], b["content"])
    out = docx.Document(io.BytesIO(export(store, doc["id"])))
    paras = [p for p in out.paragraphs if p.text]
    assert [p.text for p in paras] == [*lines, "[Acme] * 2"]
    assert [bool(r.bold) for r in paras[-1].runs] == [True]
    assert [[c.text for c in r.cells] for r in out.tables[0].rows] == [cells, cells]


def test_a_markdown_table_keeps_its_backslashes():
    rows = from_markdown("| Path |\n|---|\n| \\\\\\\\server |\n").blocks[0]["content"]["rows"]
    assert "".join(t for t, _ in exporters.md_runs(rows[1][0])) == r"\\server"


def test_an_escape_inside_a_links_address_is_kept():
    assert exporters.md_runs(r"see [a\_b](https://example.org/a\_b\(1) and \*") == [
        ("see ", {}), ("a_b", {"link": "https://example.org/a_b(1"}), (" and *", {})]
