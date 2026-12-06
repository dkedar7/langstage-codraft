"""An exported PDF's /Title is the document's title, not "Codraft" (gh #89).

Chromium takes the PDF title from the print page's ``document.title``, which was the app
shell's. HTML, DOCX and PPTX exports already used the document's title.
"""
from __future__ import annotations

import io

from conftest import api  # noqa: E402


def test_the_pdf_title_is_the_documents(server):
    import pypdf

    c = api(server)
    did = c.post("/api/docs", json={"title": "Q3 Board Report"}).json()["id"]
    c.post(f"/api/docs/{did}/blocks", json={"type": "text", "content": {"markdown": "Revenue rose."}})
    r = c.get(f"/api/docs/{did}/export", params={"format": "pdf"})
    assert r.status_code == 200
    assert pypdf.PdfReader(io.BytesIO(r.content)).metadata.get("/Title") == "Q3 Board Report"
