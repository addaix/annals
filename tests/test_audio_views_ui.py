"""The Audio tab's saved views and picks (#113), at phone size.

Saved views are @zodal/ui's view-state store (vendored), kept in the reader's settings on the
server, so a view saved on the phone is there on the tablet. Select picks overviews and acts
on them together, through the same pick bar and bulk actions as the document list, plus Mark
as heard; every change offers one Undo.
"""

import pytest

from annals.overview import TAG
from annals.store import DocStore

PHONE = {"width": 390, "height": 844}
PAGE = "<!doctype html><html><head><title>{t}</title></head><body><p>{t}</p></body></html>"


@pytest.fixture
def site(tmp_path, serve):
    store = DocStore(tmp_path / "data")
    for name in ("Bees", "Wasps", "Tides"):
        store.publish(text=PAGE.format(t=name), title=f"Listen: {name}", filename=f"{name.lower()}.html", tags=[TAG])
    return {"base": serve(store), "store": store}


@pytest.fixture
def device(chromium):
    contexts = []

    def make():
        ctx = chromium.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
        contexts.append(ctx)
        return ctx.new_page()

    yield make
    for c in contexts:
        c.close()


def _open(page, url):
    page.goto(url)
    page.locator(".audio-row, .pick-row").first.wait_for()


def _views(page):
    return page.get_by_role("group", name="Saved views")


def _save_view(page, name):
    page.get_by_role("button", name="Save view").click()
    field = page.get_by_role("textbox", name="Name of the view")
    field.fill(name)
    field.press("Enter")


def test_a_saved_view_comes_back_on_another_device(device, site):
    phone = device()
    _open(phone, f"{site['base']}/audio")
    assert not phone.get_by_role("button", name="Save view").is_visible()  # nothing to save yet
    phone.get_by_role("searchbox", name="Search the overviews").fill("bees")
    _save_view(phone, "Bee talks")
    view = _views(phone).get_by_role("button", name="Bee talks")
    view.wait_for()
    assert view.get_attribute("aria-pressed") == "true"
    # a change by hand leaves it, and a tap brings it back with its search
    phone.get_by_role("searchbox", name="Search the overviews").fill("")
    phone.wait_for_function("document.querySelector('.saved-views .btn').getAttribute('aria-pressed') === 'false'")
    assert phone.locator(".audio-row").count() == 3
    view.click()
    phone.wait_for_url("**/audio?q=bees")
    assert phone.get_by_role("searchbox", name="Search the overviews").input_value() == "bees"
    assert phone.locator(".audio-row").count() == 1
    # the tablet reads it from the server
    tablet = device()
    _open(tablet, f"{site['base']}/audio")
    _views(tablet).get_by_role("button", name="Bee talks").wait_for()


def test_a_saved_view_is_renamed_and_deleted_with_undo(device, site):
    phone = device()
    _open(phone, f"{site['base']}/audio?q=tides")
    _save_view(phone, "Sea")
    _views(phone).get_by_role("button", name="Sea").wait_for()
    phone.get_by_role("button", name="Rename").click()
    field = phone.get_by_role("textbox", name="Name of the view")
    field.fill("The sea")
    field.press("Enter")
    _views(phone).get_by_role("button", name="The sea").wait_for()
    phone.get_by_role("button", name="Delete view").click()
    phone.wait_for_function("document.querySelector('.saved-views').hidden")
    phone.locator(".undo-toast-undo").click()
    _views(phone).get_by_role("button", name="The sea").wait_for()
    # and it is on the server again
    other = device()
    _open(other, f"{site['base']}/audio")
    _views(other).get_by_role("button", name="The sea").wait_for()


def _select(page, *titles):
    page.get_by_role("button", name="Select").click()
    for t in titles:
        page.get_by_role("checkbox", name=f"Pick “{t}”").check()


def _menu_action(page, name):
    page.locator(".selbar").get_by_role("button", name="More actions").click()
    page.get_by_role("menuitem", name=name).click()


def _statuses(page):
    return page.locator(".audio-card .status").all_inner_texts()


def test_picked_overviews_are_marked_as_heard_and_back_with_one_undo(device, site):
    phone = device()
    _open(phone, f"{site['base']}/audio")
    _select(phone, "Bees", "Wasps")
    assert "2 picked" in phone.locator(".selbar .sel-count").inner_text()
    _menu_action(phone, "Mark as heard")
    phone.wait_for_function("[...document.querySelectorAll('.audio-card .status')].filter(e => e.textContent === 'Done').length === 2")
    phone.locator(".undo-toast-undo").click()
    phone.wait_for_function("![...document.querySelectorAll('.audio-card .status')].some(e => e.textContent === 'Done')")
    assert set(_statuses(phone)) == {"Not started"}


def test_picks_survive_a_reload_and_move_to_the_bin_with_undo(device, site):
    phone = device()
    _open(phone, f"{site['base']}/audio")
    _select(phone, "Tides")
    phone.reload()
    phone.locator(".pick-row").first.wait_for()
    assert phone.get_by_role("checkbox", name="Pick “Tides”").is_checked()
    _menu_action(phone, "Move to bin")
    phone.wait_for_function("document.querySelectorAll('.pick-row').length === 2")
    assert site["store"].list(trash=True)[0]["title"] == "Listen: Tides"
    phone.locator(".undo-toast-undo").click()
    phone.wait_for_function("document.querySelectorAll('.pick-row').length === 3")
    assert not site["store"].list(trash=True)
