"""The Audio tab's saved views and picks (#113), at phone size.

Saved views are @zodal/ui's view-state store (vendored), kept in the reader's settings on the
server, so a view saved on the phone is there on the tablet; a tab left open never writes its
old list over newer views, and a save the server refuses does not look saved. Select picks
overviews and acts on them together, through the same pick bar and bulk actions as the
document list, plus Mark done; every change offers one Undo.
"""

import json

import pytest

from annals.overview import TAG
from annals.store import DocStore

PHONE = {"width": 390, "height": 844}
PAGE = (
    "<!doctype html><html><head><title>{t}</title></head><body><p>{t}</p></body></html>"
)


@pytest.fixture
def site(tmp_path, serve):
    store = DocStore(tmp_path / "data")
    for name in ("Bees", "Wasps", "Tides"):
        store.publish(
            text=PAGE.format(t=name),
            title=f"Listen: {name}",
            filename=f"{name.lower()}.html",
            tags=[TAG],
        )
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


def _server_views(page):
    prefs = page.evaluate("fetch('api/prefs').then(r => r.json())")
    return prefs.get("audio-views", {}).get("savedViews", [])


def _views(page):
    return page.get_by_role("group", name="Saved views")


def _saved(page):
    return page.locator(".saved-views .btn").all_inner_texts()


def _save_view(page, name):
    page.get_by_role("button", name="Save view").click()
    field = page.get_by_role("textbox", name="Name of the view")
    field.fill(name)
    field.press("Enter")


def test_a_saved_view_comes_back_on_another_device(device, site):
    phone = device()
    _open(phone, f"{site['base']}/audio")
    assert not phone.get_by_role(
        "button", name="Save view"
    ).is_visible()  # nothing to save yet
    phone.get_by_role("searchbox", name="Search the overviews").fill("bees")
    _save_view(phone, "Bee talks")
    view = _views(phone).get_by_role("button", name="Bee talks")
    view.wait_for()
    assert view.get_attribute("aria-pressed") == "true"
    # a change by hand leaves it, and a tap brings it back with its search
    phone.get_by_role("searchbox", name="Search the overviews").fill("")
    phone.wait_for_function(
        "document.querySelector('.saved-views .btn').getAttribute('aria-pressed') === 'false'"
    )
    assert phone.locator(".audio-row").count() == 3
    view.click()
    phone.wait_for_url("**/audio?q=bees")
    assert (
        phone.get_by_role("searchbox", name="Search the overviews").input_value()
        == "bees"
    )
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
    phone.wait_for_function("!document.querySelector('.saved-views .btn')")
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


def _listening(site):
    path = site["store"].target.root / "listening" / "owner.json"
    return json.loads(path.read_text()) if path.exists() else {}


def _ids(site):
    return {m["title"].split(": ", 1)[1]: m["id"] for m in site["store"].list()}


def _statuses(page):
    return page.locator(".audio-card .status").all_inner_texts()


def test_picked_overviews_are_marked_done_and_back_with_one_undo(device, site):
    """Undo puts back each one's own mark: Bees was marked not heard (``done: false``),
    Wasps never marked (no ``done`` at all)."""
    phone = device()
    ids = _ids(site)
    _open(phone, f"{site['base']}/audio")
    phone.evaluate(
        "id => fetch('api/listening/' + id, {method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({done: false})})",
        ids["Bees"],
    )
    assert _listening(site)[ids["Bees"]]["done"] is False
    _open(phone, f"{site['base']}/audio")  # the list as it now is
    _select(phone, "Bees", "Wasps")
    assert "2 picked" in phone.locator(".selbar .sel-count").inner_text()
    phone.locator(".selbar").get_by_role(
        "button", name="Mark done"
    ).click()  # on the bar, not in More
    phone.wait_for_function(
        "[...document.querySelectorAll('.audio-card .status')].filter(e => e.textContent === 'Done').length === 2"
    )
    phone.locator(".undo-toast-undo").click()
    phone.wait_for_function(
        "![...document.querySelectorAll('.audio-card .status')].some(e => e.textContent === 'Done')"
    )
    assert set(_statuses(phone)) == {"Not started"}
    rec = _listening(site)
    assert rec[ids["Bees"]]["done"] is False
    assert "done" not in rec[ids["Wasps"]]


def test_a_tab_left_open_adds_to_what_another_saved(device, site):
    old_tab, other = device(), device()
    _open(old_tab, f"{site['base']}/audio?q=wasps")  # opened first, then left alone
    _open(other, f"{site['base']}/audio?q=bees")
    _save_view(other, "Bees")
    _views(other).get_by_role("button", name="Bees").wait_for()
    _save_view(old_tab, "Wasps")
    _views(old_tab).get_by_role("button", name="Wasps").wait_for()
    assert _saved(old_tab) == [
        "Bees",
        "Wasps",
    ]  # what the other saved meanwhile is kept and drawn
    prefs = old_tab.evaluate("fetch('api/prefs').then(r => r.json())")
    assert [v["name"] for v in prefs["audio-views"]["savedViews"]] == ["Bees", "Wasps"]


def test_a_view_deleted_elsewhere_is_said_and_the_list_redrawn(device, site):
    phone, tablet = device(), device()
    _open(phone, f"{site['base']}/audio?q=bees")
    _save_view(phone, "Bees")
    _open(tablet, f"{site['base']}/audio?q=bees")
    _views(tablet).get_by_role("button", name="Bees").wait_for()
    phone.get_by_role("button", name="Delete view").click()
    phone.wait_for_function("!document.querySelector('.saved-views .btn')")
    tablet.get_by_role("button", name="Rename").click()
    tablet.get_by_role("textbox", name="Name of the view").fill("Hives")
    tablet.get_by_role("button", name="Save", exact=True).click()
    tablet.get_by_text("changed on another device").wait_for()
    tablet.wait_for_function("!document.querySelector('.saved-views .btn')")


def test_the_pick_bar_offers_what_works_on_overviews(device, site):
    phone = device()
    _open(phone, f"{site['base']}/audio")
    _select(phone, "Bees")
    bar = phone.locator(".selbar")
    mark = bar.get_by_role("button", name="Mark done")
    assert mark.is_visible()
    assert (
        mark.inner_text().strip() == "Done"
    )  # short enough for the bar at 390 px (#221)
    assert (
        bar.get_by_role("button", name="Listen").count() == 0
    )  # an overview is already spoken
    bar.get_by_role("button", name="More actions").click()
    phone.get_by_role("menuitem", name="Mark not done").wait_for()
    assert phone.get_by_role("menuitem", name="Listen").count() == 0  # nor in More


def test_where_listening_is_not_kept_no_mark_is_offered(device, site):
    """#221: Mark done left the bar there already; Mark not done leaves More too."""
    phone = device()

    def untracked(route):
        got = route.fetch()
        route.fulfill(response=got, json={**got.json(), "tracked": False})

    phone.route("**/api/audio*", untracked)
    _open(phone, f"{site['base']}/audio")
    _select(phone, "Bees")
    bar = phone.locator(".selbar")
    bar.get_by_role("button", name="Share").wait_for()
    assert bar.get_by_role("button", name="Mark done").count() == 0
    bar.get_by_role("button", name="More actions").click()
    phone.get_by_role("menu").wait_for()
    assert phone.get_by_role("menuitem", name="Mark not done").count() == 0
    assert phone.get_by_role("menuitem", name="Mark done").count() == 0


def test_a_pressed_view_or_status_keeps_the_focus(device, site):
    """#221: the chips and status buttons are drawn again; the focus goes to the new one."""
    phone = device()
    _open(phone, f"{site['base']}/audio?q=tides")
    _save_view(phone, "Sea")
    _views(phone).get_by_role("button", name="Sea").wait_for()
    phone.get_by_role("searchbox", name="Search the overviews").fill("")
    phone.wait_for_function(
        "document.querySelector('.saved-views .btn').getAttribute('aria-pressed') === 'false'"
    )
    _views(phone).get_by_role("button", name="Sea").focus()
    phone.keyboard.press("Enter")
    phone.wait_for_url("**/audio?q=tides")
    assert phone.evaluate("document.activeElement.textContent") == "Sea"
    assert (
        phone.evaluate("document.activeElement.getAttribute('aria-pressed')") == "true"
    )
    done = phone.get_by_role("group", name="Show").get_by_role("button", name="Done 0")
    done.focus()
    phone.keyboard.press("Enter")
    phone.wait_for_url("**status=done*")
    assert phone.evaluate("document.activeElement.textContent") == "Done 0"


def test_a_name_another_tab_took_meanwhile_is_refused_too(device, site):
    """#221: the tab's own list is stale; the check runs again on the list the server has."""
    phone, tablet = device(), device()
    _open(phone, f"{site['base']}/audio?q=tides")
    _open(tablet, f"{site['base']}/audio?q=bees")
    _save_view(phone, "Sea")
    _views(phone).get_by_role("button", name="Sea").wait_for()
    _save_view(tablet, "sea")  # the tablet has not seen the phone's view
    tablet.get_by_role("alert").filter(has_text="already called").wait_for()
    assert tablet.get_by_role("textbox", name="Name of the view").is_visible()
    assert [v["name"] for v in _server_views(tablet)] == ["Sea"]


def test_undo_does_not_bring_back_a_name_saved_again_meanwhile(device, site):
    """#221 review: the tablet saves "Sea" again after the phone deleted it, and gets the
    same id (ids are made from names); the phone's Undo must not make a second "Sea"."""
    phone, tablet = device(), device()
    _open(phone, f"{site['base']}/audio?q=tides")
    _save_view(phone, "Sea")
    _views(phone).get_by_role("button", name="Sea").wait_for()
    phone.get_by_role("button", name="Delete view").click()
    phone.wait_for_function("!document.querySelector('.saved-views .btn')")
    _open(tablet, f"{site['base']}/audio?q=bees")
    _save_view(tablet, "Sea")
    _views(tablet).get_by_role("button", name="Sea").wait_for()
    phone.locator(".undo-toast-undo").click()
    phone.get_by_text("the deleted one was not brought back").wait_for()
    assert [v["name"] for v in _server_views(phone)] == ["Sea"]
    _views(phone).get_by_role("button", name="Sea").wait_for()
    assert _saved(phone) == ["Sea"]


def test_the_focus_stays_on_a_status_through_a_redraw_it_did_not_ask_for(device, site):
    """#221: every render keeps it, not only the press: here the poll while one is made."""
    phone = device()

    def making(route):
        got = route.fetch()
        one = {
            "doc": "x",
            "title": "Listen: Being made",
            "state": "running",
            "requested": "2026-01-01T00:00:00Z",
        }
        route.fulfill(response=got, json={**got.json(), "unmade": [one]})

    phone.route("**/api/audio*", making)
    _open(phone, f"{site['base']}/audio")
    status = phone.get_by_role("group", name="Show").get_by_role(
        "button", name="Done 0"
    )
    status.focus()
    with phone.expect_response("**/api/audio*", timeout=15000):  # the next poll redraws
        pass
    phone.wait_for_timeout(200)
    assert (
        phone.evaluate("document.activeElement.getAttribute('data-status')") == "done"
    )


def test_a_poll_keeps_the_focus_without_scrolling_the_reader_back(device, site):
    """#221: refocusing the status after a poll's redraw must not scroll the page to it."""
    phone = device()

    def making(route):
        got = route.fetch()
        body = got.json()
        many = [
            dict(body["docs"][0], id=f"{body['docs'][0]['id']}-{n}") for n in range(80)
        ]
        one = {
            "doc": "x",
            "title": "Listen: Being made",
            "state": "running",
            "requested": "2026-01-01T00:00:00Z",
        }
        route.fulfill(response=got, json={**body, "docs": many, "unmade": [one]})

    phone.route("**/api/audio*", making)
    _open(phone, f"{site['base']}/audio")
    phone.get_by_role("group", name="Show").get_by_role("button", name="All 80").focus()
    phone.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    down = phone.evaluate("window.scrollY")
    assert down > 500
    with phone.expect_response("**/api/audio*", timeout=15000):
        pass
    phone.wait_for_timeout(300)
    assert phone.evaluate("document.activeElement.getAttribute('data-status')") == ""
    assert phone.evaluate("window.scrollY") == down


def test_the_status_buttons_are_two_by_two_on_a_phone(device, site):
    """#221: at 390 px 'Done 0' used to wrap alone onto a second row."""
    phone = device()
    _open(phone, f"{site['base']}/audio")
    boxes = [
        b.bounding_box()
        for b in phone.get_by_role("group", name="Show").get_by_role("button").all()
    ]
    assert len(boxes) == 4
    rows = sorted({round(b["y"]) for b in boxes})
    assert len(rows) == 2
    assert [sum(1 for b in boxes if round(b["y"]) == y) for y in rows] == [2, 2]


def test_two_views_cannot_share_a_name(device, site):
    """#221: two chips of one name could not be told apart; the sheet says so and stays."""
    phone = device()
    _open(phone, f"{site['base']}/audio?q=tides")
    _save_view(phone, "Sea")
    _views(phone).get_by_role("button", name="Sea").wait_for()
    _open(phone, f"{site['base']}/audio?q=bees")
    _save_view(phone, "sea")
    phone.get_by_role("alert").filter(has_text="already called").wait_for()
    assert phone.get_by_role("textbox", name="Name of the view").is_visible()
    assert _saved(phone) == ["Sea"]
    field = phone.get_by_role("textbox", name="Name of the view")
    field.fill("Bees")
    field.press("Enter")
    _views(phone).get_by_role("button", name="Bees").wait_for()
    assert sorted(_saved(phone)) == ["Bees", "Sea"]


def test_a_save_the_server_refuses_does_not_look_saved(device, site):
    phone = device()
    _open(phone, f"{site['base']}/audio?q=tides")
    phone.route(
        "**/api/prefs/audio-views",
        lambda route: route.fulfill(
            status=422,
            content_type="application/json",
            body='{"detail": "a section is at most 4096 bytes of JSON"}',
        ),
    )
    _save_view(phone, "Sea")
    phone.get_by_text("Too many saved views").wait_for()
    assert _saved(phone) == []
    assert phone.get_by_role(
        "textbox", name="Name of the view"
    ).is_visible()  # the sheet stays, to try again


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


def test_a_poll_updates_the_status_buttons_in_place(device, site):
    """#234: every poll while an overview is made rebuilt the status buttons (and the views),
    so a screen reader resting on one could be told it again every 5 s."""
    phone = device()

    def making(route):
        got = route.fetch()
        one = {
            "doc": "x",
            "title": "Listen: Being made",
            "state": "running",
            "requested": "2026-01-01T00:00:00Z",
        }
        route.fulfill(response=got, json={**got.json(), "unmade": [one]})

    _open(phone, f"{site['base']}/audio?q=tides")
    _save_view(phone, "Sea")
    _views(phone).get_by_role("button", name="Sea").wait_for()
    phone.route("**/api/audio*", making)
    phone.reload()
    phone.locator(".audio-row").first.wait_for()
    # the saved views load apart from the list: their buttons must be there before marking
    _views(phone).get_by_role("button", name="Sea").wait_for()
    status = phone.get_by_role("group", name="Show").get_by_role(
        "button", name="Done 0"
    )
    status.focus()
    phone.evaluate(
        """() => { for (const el of document.querySelectorAll('[data-status], [data-view], [data-tool]'))
                     el.dataset.kept = '1'; }"""
    )
    with phone.expect_response("**/api/audio*", timeout=15000):  # the next poll redraws
        pass
    phone.wait_for_timeout(300)
    fresh = phone.evaluate(
        "[...document.querySelectorAll('[data-status], [data-view], [data-tool]')]"
        ".filter(el => !el.dataset.kept).map(el => el.outerHTML)"
    )
    assert fresh == []
    assert (
        phone.evaluate("document.activeElement.getAttribute('data-status')") == "done"
    )
    status.click()  # a press updates the same buttons too
    assert status.get_attribute("aria-pressed") == "true"
    assert (
        phone.evaluate("document.querySelector('[data-status=\"done\"]').dataset.kept")
        == "1"
    )


def test_undo_of_a_view_already_back_as_it_was_says_so_plainly(device, site):
    """#234: the same view (name and filters) saved again elsewhere: the Undo said "the
    deleted one was not brought back", which read as a failure that did not happen."""
    phone, tablet = device(), device()
    _open(phone, f"{site['base']}/audio?q=tides")
    _save_view(phone, "Sea")
    _views(phone).get_by_role("button", name="Sea").wait_for()
    phone.get_by_role("button", name="Delete view").click()
    phone.wait_for_function("!document.querySelector('.saved-views .btn')")
    _open(tablet, f"{site['base']}/audio?q=Tides")
    _save_view(tablet, "sea")
    _views(tablet).get_by_role("button", name="sea").wait_for()
    phone.locator(".undo-toast-undo").click()
    phone.get_by_text("“Sea” is already there").wait_for()
    assert phone.get_by_text("was not brought back").count() == 0
    assert [v["name"] for v in _server_views(phone)] == ["sea"]


def test_two_refusals_within_a_frame_say_the_newer_name(device, site):
    """#234: the older refusal's late write could overwrite the newer one's."""
    phone = device()
    for q, name in (("tides", "Sea"), ("bees", "Hive")):
        _open(phone, f"{site['base']}/audio?q={q}")
        _save_view(phone, name)
        _views(phone).get_by_role("button", name=name).wait_for()
    _open(phone, f"{site['base']}/audio?q=tide")
    phone.get_by_role("button", name="Save view").click()
    field = phone.get_by_role("textbox", name="Name of the view")
    field.wait_for()
    phone.evaluate(
        """() => { const input = document.querySelector('input.add-title'), form = input.form;
                   const alert = document.getElementById('view-name-taken');
                   window.__said = [];
                   new MutationObserver(() => { if (alert.textContent) window.__said.push(alert.textContent); })
                     .observe(alert, { childList: true, characterData: true, subtree: true });
                   for (const name of ['Sea', 'Hive']) { input.value = name; form.requestSubmit(); } }"""
    )
    alert = phone.get_by_role("alert").filter(has_text="already called")
    alert.wait_for()
    phone.wait_for_timeout(200)
    assert "“Hive”" in alert.inner_text()
    said = phone.evaluate("window.__said")
    assert said and all("“Hive”" in t for t in said), said  # the older name never shows


def test_a_view_saved_from_the_keyboard_leaves_the_focus_on_its_tools(device, site):
    """#250 review: Save view goes away once saved; the focus fell to the page (the view's
    name, a span, came first among the tools) where main put it on Rename."""
    phone = device()
    _open(phone, f"{site['base']}/audio?q=tides")
    phone.get_by_role("button", name="Save view").focus()
    phone.keyboard.press("Enter")
    field = phone.get_by_role("textbox", name="Name of the view")
    field.fill("Sea")
    field.press("Enter")
    _views(phone).get_by_role("button", name="Sea").wait_for()
    phone.wait_for_timeout(300)
    assert phone.evaluate("document.activeElement.getAttribute('data-tool')") == "rename"
