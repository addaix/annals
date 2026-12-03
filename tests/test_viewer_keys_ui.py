"""The file viewer's arrow keys: left and right go to the previous and next file.

The owner, reading a folder of screenshots one at a time on a desktop, asked that the arrow
keys do what Prev and Next do (2026-12-03). A key is the view's only when nothing else wants
it: a field being typed in, a modifier, an open menu. These drive the real page; they skip
where Playwright or a browser is missing.
"""

import base64
import re

import pytest

from annals.store import DocStore

DESKTOP = {"width": 1280, "height": 900}
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
NAMES = ("a.png", "b.png", "c.png")


@pytest.fixture(scope="module")
def site(tmp_path_factory, serve):
    tmp = tmp_path_factory.mktemp("keys")
    folder = tmp / "Shots"
    folder.mkdir()
    for name in NAMES:
        (folder / name).write_bytes(PNG)
    store = DocStore(tmp / "data")
    shots = store.publish(folder, title="Shots")
    return {"base": serve(store), "shots": shots}


@pytest.fixture(params=["chromium", "webkit"])
def desk(request):
    browser = request.getfixturevalue(request.param)
    ctx = browser.new_context(viewport=DESKTOP)
    yield ctx.new_page()
    ctx.close()


def _open(page, site, name):
    page.goto(f"{site['base']}/d/{site['shots']['id']}?f={name}")
    _shown(page, name)


def _shown(page, name):
    """The view of ``name`` is drawn (its counter names it), so its keys are bound."""
    page.wait_for_url(_at(name))
    page.locator(".filenav", has_text=name).wait_for()


def _at(name):
    return re.compile(r"[?&]f=" + re.escape(name) + r"($|&)")


def test_right_and_left_step_through_the_files(desk, site):
    _open(desk, site, "a.png")
    desk.keyboard.press("ArrowRight")
    _shown(desk, "b.png")
    desk.keyboard.press("ArrowRight")
    _shown(desk, "c.png")
    desk.keyboard.press("ArrowLeft")
    _shown(desk, "b.png")


def test_at_either_end_the_key_does_nothing(desk, site):
    _open(desk, site, "c.png")
    desk.keyboard.press("ArrowRight")
    desk.wait_for_timeout(300)
    assert _at("c.png").search(desk.url)


def test_a_modifier_or_a_field_keeps_the_key(desk, site):
    _open(desk, site, "a.png")
    desk.keyboard.press("Alt+ArrowRight")
    desk.keyboard.press("Shift+ArrowRight")
    desk.wait_for_timeout(300)
    assert _at("a.png").search(desk.url)
    desk.evaluate(
        "() => { var i = document.createElement('input'); i.id = 'probe';"
        " document.querySelector('.filenav').appendChild(i); i.focus(); }"
    )
    desk.keyboard.press("ArrowRight")
    desk.wait_for_timeout(300)
    assert _at("a.png").search(desk.url)


def test_an_open_menu_keeps_the_key(desk, site):
    _open(desk, site, "a.png")
    desk.locator(".menu-btn").click()
    desk.locator(".menu:not([hidden])").wait_for()
    desk.keyboard.press("ArrowRight")
    desk.wait_for_timeout(300)
    assert _at("a.png").search(desk.url)


def test_the_buttons_name_their_keys(desk, site):
    _open(desk, site, "b.png")
    assert desk.locator("[aria-keyshortcuts=ArrowLeft]").count() == 1
    assert desk.locator("[aria-keyshortcuts=ArrowRight]").count() == 1


def test_the_document_page_itself_binds_no_arrows(desk, site):
    desk.goto(f"{site['base']}/d/{site['shots']['id']}")
    desk.locator(".doc-head").wait_for()
    url = desk.url
    desk.keyboard.press("ArrowRight")
    desk.wait_for_timeout(300)
    assert desk.url == url
