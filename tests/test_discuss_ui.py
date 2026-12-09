"""Discuss with AI: a document's page opens the vendored discuss-with-ai panel.

The owner asked to take a document into Claude in one press (2026-12-09). The panel is the
discuss-with-ai widget, vendored under ``ui/vendor/discuss-with-ai/`` and loaded on the first
press; annals adds the source resolver (a document's address needs the owner's login, so claude.ai
is told to read it with the bosun connector's ``read_document`` and a local Claude Code with
``annals aggregate``). The browser tests drive the real page and NEVER let a click leave it: every
link and ``window.open`` is recorded and cancelled, and any request to another host is aborted.
Set ``ANNALS_SHOTS`` to a folder to also photograph the bar and the open panel.
"""

import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from annals.api import mk_app
from annals.store import DocStore
from annals.auth import no_auth

UI = Path(__file__).resolve().parent.parent / "annals" / "data" / "ui"
VENDORED = UI / "vendor" / "discuss-with-ai"
PHONE = {"width": 390, "height": 844}
STORE_KEY = "discuss-with-ai.buttons"
# one of the reader's own buttons: with it, a phone gets the sheet instead of the one-tap press
OWN_BUTTON = json.dumps([{"id": "mine", "name": "Mine", "target": "claude", "prompt": "Summarise {title}", "createdAt": "2026-01-01T00:00:00Z"}])
DESKTOP = {"width": 1280, "height": 900}

# Records every navigation a click could make and cancels it: nothing reaches claude.ai or an app.
GUARD = """
(() => {
  const calls = (window.__calls = []);
  document.addEventListener('click', (e) => {
    const a = e.composedPath().find((n) => n instanceof HTMLAnchorElement);
    if (!a || !a.href || a.getAttribute('href').startsWith('#')) return;
    if (new URL(a.href).origin === location.origin) return;
    calls.push({ kind: 'anchor', href: a.href });
    e.preventDefault();
  }, true);
  window.open = (u) => { calls.push({ kind: 'open', href: String(u) }); return null; };
})();
"""


# -- the vendored file ----------------------------------------------------------------------
def test_the_widget_is_vendored_whole_and_its_source_is_named():
    manifest = json.loads((VENDORED / "SOURCE.json").read_text())
    assert manifest["package"] == "discuss-with-ai" and manifest["version"]
    assert len(manifest["commit"]) == 40
    assert (VENDORED / "SOURCE_COMMIT").read_text().strip() == manifest["commit"]
    on_disk = sorted(p.name for p in VENDORED.iterdir() if p.is_file() and p.name != "SOURCE.json")
    assert on_disk == sorted(manifest["sha256"])
    assert {"discuss-with-ai.min.js", "LICENSE", "SOURCE_COMMIT"} <= set(on_disk)
    for name, digest in manifest["sha256"].items():
        assert hashlib.sha256((VENDORED / name).read_bytes()).hexdigest() == digest, name


def test_the_page_serves_the_widget_and_carries_the_action(tmp_path):
    app = TestClient(mk_app(store=DocStore(tmp_path / "data"), authorizer=no_auth))
    got = app.get("/annals/api/ui/vendor/discuss-with-ai/discuss-with-ai.min.js")
    assert got.status_code == 200 and b"DiscussWithAI" in got.content
    js = (UI / "app.js").read_text()
    assert 'DWA_FILE = "vendor/discuss-with-ai/discuss-with-ai.min.js"' in js
    assert 'id: "discuss"' in js and "read_document" in js and "annals aggregate" in js
    assert re.search(r'\{ id: "discuss", bar: "Discuss", icon: "discuss"', js)  # a row of "Arrange document buttons"
    css = (UI / "style.css").read_text()
    assert "--dwa-accent" in css and "--dwa-control-radius: 9px" in css and "--dwa-radius: var(--radius)" in css


# -- the real page --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def site(tmp_path_factory, serve):
    store = DocStore(tmp_path_factory.mktemp("discuss") / "data")
    doc = store.publish(text="# Bees\n\nHives are warm in winter.", title="Bees", filename="bees.md")
    return {"base": serve(store), "doc": doc}


@pytest.fixture
def open_page(chromium):
    made = []

    def make(viewport, *, own_button=False):
        ctx = chromium.new_context(viewport=viewport, has_touch=viewport is PHONE, is_mobile=viewport is PHONE)
        ctx.add_init_script(GUARD)
        if own_button:
            ctx.add_init_script(f"localStorage.setItem({STORE_KEY!r}, {OWN_BUTTON!r})")
        # nothing but this server may be reached
        ctx.route(lambda u: urlparse(u).hostname != "127.0.0.1", lambda route: route.abort())
        page = ctx.new_page()
        page.on("popup", lambda p: pytest.fail("a popup escaped the guard"))
        made.append(ctx)
        return page

    yield make
    for c in made:
        c.close()


def _press_discuss(page, *, name="Discuss with AI", panel=True):
    """Press the action wherever the bar put it: a button, or a row of More."""
    page.locator(".actionbar .menu-btn").wait_for()
    button = page.locator('.actionbar [data-action="discuss"]')
    if button.count():
        button.click()
    else:
        page.locator(".actionbar .menu-btn").click()
        page.get_by_role("menuitem", name=name).click()
    if panel:
        page.locator("discuss-with-ai").wait_for(state="attached")
        page.get_by_role("link", name="With Claude AI").wait_for()


def _calls(page):
    return page.evaluate("window.__calls")


def _shot(page, name):
    folder = os.environ.get("ANNALS_SHOTS")
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(folder) / f"{name}.png"))


@pytest.mark.parametrize("viewport,name", [(DESKTOP, "desktop"), (PHONE, "phone")])
def test_pressing_the_action_opens_the_panel_and_claude_ai_is_told_to_use_the_connector(open_page, site, viewport, name):
    page = open_page(viewport, own_button=viewport is PHONE)
    page.goto(f"{site['base']}/d/{site['doc']['id']}")
    page.locator(".actionbar .menu-btn").wait_for()
    _shot(page, f"{name}-1-doc-bar")
    _press_discuss(page)
    _shot(page, f"{name}-2-panel-open")
    page.get_by_role("link", name="With Claude AI").click()
    (call,) = _calls(page)
    assert call["kind"] == "anchor" and call["href"].startswith("https://claude.ai/new?q=")
    prompt = parse_qs(urlparse(call["href"]).query)["q"][0]
    assert f"{site['base']}/d/{site['doc']['id']}" in prompt
    assert "read_document" in prompt and "bosun" in prompt
    assert prompt.endswith("If you cannot read it, say which tool failed.")
    assert "Hives" not in prompt  # the link goes, never the text
    # the panel's own status line says it; annals adds no toast on top (that would say it twice)
    page.locator("discuss-with-ai").get_by_text("Opened Claude AI").wait_for()
    assert page.locator(".toast.show").count() == 0
    assert page.locator("discuss-with-ai h2").inner_text() == "Discuss this document"
    _shot(page, f"{name}-3-panel-sent")


def test_the_local_claude_code_buttons_read_the_document_with_annals(open_page, site):
    page = open_page(DESKTOP)
    page.goto(f"{site['base']}/d/{site['doc']['id']}")
    _press_discuss(page)
    assert page.get_by_role("link", name="With Claude Code").count() == 1
    assert page.get_by_role("button", name="Copy Claude Code command", exact=True).count() == 1
    page.get_by_role("link", name="With Claude Code").click()
    (call,) = _calls(page)
    assert call["href"].startswith("claude://code/new?q=")
    prompt = parse_qs(urlparse(call["href"]).query)["q"][0]
    assert f"`annals aggregate {site['base']}/d/{site['doc']['id']}`" in prompt


def test_a_phone_on_a_private_page_offers_only_claude_ai_and_says_why(open_page, site):
    page = open_page(PHONE, own_button=True)
    page.goto(f"{site['base']}/d/{site['doc']['id']}")
    _press_discuss(page)
    assert page.get_by_role("link", name="With Claude AI").count() == 1
    assert page.get_by_role("link", name="With Claude Code").count() == 0
    assert page.get_by_role("button", name="Copy Claude Code command").count() == 0
    page.get_by_text("Claude Code: on a computer").wait_for()
    _shot(page, "phone-2b-sheet-notice")


def test_a_phone_with_one_destination_and_no_own_buttons_delivers_in_one_tap(open_page, site):
    page = open_page(PHONE)
    page.goto(f"{site['base']}/d/{site['doc']['id']}")
    page.locator(".actionbar .menu-btn").wait_for()
    page.locator(".actionbar .menu-btn").click()
    row = page.get_by_role("menuitem", name="Discuss with Claude AI")
    row.wait_for()
    page.wait_for_function("window.DiscussWithAI")   # the widget is loaded ahead of the tap
    _shot(page, "phone-1b-more-open")
    row.click()
    page.wait_for_function("window.__calls.length > 0")
    (call,) = _calls(page)
    assert call["kind"] == "open" and call["href"].startswith("https://claude.ai/new?q=")
    prompt = parse_qs(urlparse(call["href"]).query)["q"][0]
    assert f"{site['base']}/d/{site['doc']['id']}" in prompt and "read_document" in prompt
    assert "Hives" not in prompt
    assert page.locator("discuss-with-ai").count() == 0   # no sheet: delivered at once
    assert "Opened Claude AI" in page.locator(".toast").inner_text()   # the toast is the only message


def test_phone_dark_sheet_edge_shows(open_page, site, chromium):
    ctx = chromium.new_context(viewport=PHONE, has_touch=True, is_mobile=True, color_scheme="dark")
    ctx.add_init_script(GUARD)
    ctx.add_init_script(f"localStorage.setItem({STORE_KEY!r}, {OWN_BUTTON!r})")
    ctx.route(lambda u: urlparse(u).hostname != "127.0.0.1", lambda route: route.abort())
    try:
        page = ctx.new_page()
        page.goto(f"{site['base']}/d/{site['doc']['id']}")
        _press_discuss(page)
        _shot(page, "phone-dark-panel-open")
        assert _calls(page) == []
    finally:
        ctx.close()


def test_the_action_is_one_of_the_buttons_the_reader_arranges(open_page, site):
    page = open_page(DESKTOP)
    page.goto(f"{site['base']}/settings")
    page.locator("ol.order").wait_for()
    assert "Discuss" in page.locator("ol.order").inner_text()
    assert _calls(page) == []
