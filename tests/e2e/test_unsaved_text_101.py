"""gh #101: text typed into a block was lost when the save failed or the page reloaded.

The editor closed before the save succeeded, a failed reload of a loaded document
replaced it with "Could not open the document", and nothing warned before a reload.
"""
from __future__ import annotations

import time

import httpx


def _open_block(page, server, text="Original."):
    c = httpx.Client(base_url=server, timeout=30)
    did = c.post("/api/docs", json={"title": "Draft"}).json()["id"]
    bid = c.post(f"/api/docs/{did}/blocks", json={"type": "text", "content": {"markdown": text}}).json()["id"]
    page.goto(f"{server}/d/{did}")
    page.locator(f"[data-block-id={bid}]").first.dblclick()
    page.wait_for_selector("[data-testid=text-editor]")
    page.keyboard.press("Control+End")
    page.keyboard.type(" Twenty minutes of new writing.")
    return c, bid


def _stored(c, bid):
    return [v["content"]["markdown"] for v in c.get(f"/api/blocks/{bid}/versions").json()["versions"]]


def test_a_failed_save_keeps_the_editor_open_and_done_retries(page, server):
    c, bid = _open_block(page, server)
    failing = {"on": True}

    def patch(route):
        if failing["on"] and route.request.method == "PATCH":
            route.abort()
        else:
            route.continue_()

    page.route("**/api/blocks/**", patch)
    page.keyboard.press("Control+Enter")
    page.wait_for_selector("text=Not saved", timeout=10000)
    editor = page.locator("[data-testid=text-editor]")
    assert editor.count() == 1
    assert "Twenty minutes of new writing." in editor.inner_text()
    assert _stored(c, bid) == ["Original."]

    failing["on"] = False
    page.keyboard.press("Control+Enter")
    page.wait_for_selector("[data-testid=text-editor]", state="detached", timeout=10000)
    assert "Original. Twenty minutes of new writing." in _stored(c, bid)


def test_offline_save_keeps_the_document_on_screen(page, server):
    c, bid = _open_block(page, server)
    page.context.set_offline(True)
    page.keyboard.press("Control+Enter")
    page.wait_for_selector("text=Not saved", timeout=10000)
    time.sleep(0.5)
    assert "Could not open the document" not in page.inner_text("body")
    assert page.locator("[data-testid=text-editor]").count() == 1
    page.context.set_offline(False)
    page.keyboard.press("Control+Enter")
    page.wait_for_selector("[data-testid=text-editor]", state="detached", timeout=15000)
    assert "Original. Twenty minutes of new writing." in _stored(c, bid)


def test_reloading_with_an_open_edit_asks_first(page, server):
    _open_block(page, server)
    dialogs = []

    def on_dialog(d):
        dialogs.append(d.type)
        d.dismiss()

    page.on("dialog", on_dialog)
    try:
        page.reload(timeout=3000)
    except Exception:  # noqa: BLE001 - a dismissed beforeunload cancels the navigation
        pass
    assert dialogs == ["beforeunload"]
    assert "Twenty minutes of new writing." in page.locator("[data-testid=text-editor]").inner_text()
