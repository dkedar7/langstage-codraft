"""The README's import table lists the LaTeX page breaks on one row (gh #87).

The row was written through a non-raw string, so ``\\n`` of ``\\newpage`` became a newline
and the table rendered two broken rows.
"""
from __future__ import annotations

from pathlib import Path

README = Path(__file__).resolve().parents[1] / "README.md"


def test_the_page_break_row_is_one_row():
    lines = README.read_text(encoding="utf-8").splitlines()
    (row,) = [ln for ln in lines if "Divider and page-break blocks" in ln]
    assert row.startswith("| ") and row.count("|") == 3
    for cmd in ("\\newpage", "\\pagebreak", "\\clearpage"):
        assert cmd in row
    assert not any(ln.startswith("ewpage") for ln in lines)
