"""Word's clause numbers survive the import: automatic ones (gh #110) and typed ones (gh #111)."""
from __future__ import annotations

import io

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from langstage_codraft.importers import _word_number, from_docx

LEGAL = [("decimal", "%1."), ("decimal", "%1.%2"), ("lowerLetter", "(%3)")]
OUTLINE = [("decimal", "%1."), ("lowerLetter", "%2."), ("lowerRoman", "%3.")]


def _numbering(d, levels, *, styles=()):
    """Add a multi-level list to ``d``; with ``styles``, level i is linked to styles[i]."""
    root = d.part.numbering_part.element
    lvls = "".join(
        f'<w:lvl w:ilvl="{i}"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/>'
        + (f'<w:pStyle w:val="{styles[i]}"/>' if i < len(styles) else "")
        + f'<w:lvlText w:val="{text}"/></w:lvl>' for i, (fmt, text) in enumerate(levels))
    root.insert(0, parse_xml(f'<w:abstractNum {nsdecls("w")} w:abstractNumId="90">{lvls}</w:abstractNum>'))
    root.append(parse_xml(f'<w:num {nsdecls("w")} w:numId="90"><w:abstractNumId w:val="90"/></w:num>'))
    root.append(parse_xml(f'<w:num {nsdecls("w")} w:numId="91"><w:abstractNumId w:val="90"/>'
                          '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>'))


def _numpr(level=None, num="90"):
    ilvl = f'<w:ilvl w:val="{level}"/>' if level is not None else ""
    return parse_xml(f'<w:numPr {nsdecls("w")}>{ilvl}<w:numId w:val="{num}"/></w:numPr>')


def _item(d, text, level, num="90"):
    p = d.add_paragraph(text)
    p._p.get_or_add_pPr().append(_numpr(level, num))
    return p


def _read(d, **kw):
    buf = io.BytesIO()
    d.save(buf)
    return [b["content"].get("markdown") or b["content"].get("text") or b["content"].get("rows")
            for b in from_docx(buf.getvalue(), **kw).blocks]


def test_a_list_counts_on_after_another_paragraph():
    d = Document()
    d.add_paragraph("Definitions.", style="List Number")
    d.add_paragraph("Confidentiality.", style="List Number")
    d.add_paragraph("This clause survives termination.")
    d.add_paragraph("Payment is due in 30 days.", style="List Number")
    assert _read(d) == ["1. Definitions.\n2. Confidentiality.", "This clause survives termination.",
                        "3. Payment is due in 30 days."]


def test_numbering_on_the_paragraphs():
    d = Document()
    _numbering(d, LEGAL)
    for text, level in [("Term", 0), ("Two years.", 1), ("Payment", 0), ("Fees.", 1), ("Late fees.", 1),
                        ("Interest.", 2), ("Tax.", 1), ("Notices", 0)]:
        _item(d, text, level)
    assert _read(d) == ["1. Term\n\n    1.1 Two years.\n2. Payment\n\n    2.1 Fees.\n\n    2.2 Late fees.\n\n"
                        "    (a) Interest.\n\n    2.3 Tax.\n3. Notices"]


def test_numbering_in_the_styles():
    d = Document()
    clause = d.styles.add_style("Clause", 1)
    child = d.styles.add_style("Clause Indented", 1)
    child.base_style = clause
    _numbering(d, LEGAL, styles=["Heading1", clause.style_id])
    d.styles["Heading 1"].element.get_or_add_pPr().append(_numpr())
    clause.element.get_or_add_pPr().append(_numpr())
    d.add_heading("Term", 1)
    d.add_paragraph("Two years.", style="Clause")
    d.add_heading("Payment", 1)
    d.add_paragraph("Fees.", style="Clause")
    d.add_paragraph("As set out in clause 2.1.", style="Clause Indented")
    d.add_paragraph("Not numbered.")
    assert _read(d) == ["1. Term", "1.1 Two years.", "2. Payment", "2.1 Fees.",
                        "2.2 As set out in clause 2.1.", "Not numbered."]


def test_letters_restarts_and_a_number_switched_off():
    d = Document()
    _numbering(d, OUTLINE)
    _item(d, "One", 0)
    _item(d, "Sub", 1)
    _item(d, "Sub sub", 2)
    off = _item(d, "Plain", 0, num="0")
    _item(d, "Two", 0)
    _item(d, "Again", 0, num="91")  # "Restart at 1"
    assert off._p.pPr.find(qn("w:numPr")) is not None
    assert _read(d) == ["1. One\n\n    a. Sub\n\n    i. Sub sub", "Plain", "2. Two", "1. Again"]


def test_an_empty_numbered_paragraph_and_a_table_cell_count_too():
    d = Document()
    _numbering(d, LEGAL)
    _item(d, "One", 0)
    _item(d, "", 0)
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).paragraphs[0].text = "Buyer"
    t.cell(0, 0).paragraphs[0]._p.get_or_add_pPr().append(_numpr(0))
    t.cell(0, 1).text = "Example Council"
    _item(d, "Four", 0)
    assert _read(d) == ["1. One", [["3. Buyer", "Example Council"]], "4. Four"]


@pytest.mark.parametrize("n, fmt, text", [
    (1, "decimal", "1"), (4, "lowerRoman", "iv"), (1999, "upperRoman", "MCMXCIX"), (26, "lowerLetter", "z"),
    (28, "upperLetter", "BB"), (3, "decimalZero", "03"), (22, "ordinal", "22nd"), (11, "ordinal", "11th"),
    (5, "none", ""), (0, "lowerLetter", "0"), (7, "chineseCounting", "7"),
])
def test_number_formats(n, fmt, text):
    assert _word_number(n, fmt) == text


def test_damaged_numbering_still_imports():
    d = Document()
    _item(d, "Points at no list", 0, num="777")
    root = d.part.numbering_part.element
    root.append(parse_xml(f'<w:num {nsdecls("w")} w:numId="92"><w:abstractNumId w:val="555"/></w:num>'))
    _item(d, "Points at no levels", 0, num="92")
    assert len(_read(d)) >= 1


def test_a_typed_number_has_its_backslash_before_the_dot():
    d = Document()
    d.add_paragraph("1.\tThe Recipient will keep the information secret.")
    d.add_paragraph("2) The term is two years.")
    d.add_paragraph("- typed dash")
    d.add_paragraph("3.5 percent")
    assert _read(d) == ["1\\. The Recipient will keep the information secret.", "2\\) The term is two years.",
                        "\\- typed dash", "3.5 percent"]
