"""One selection for every list (#217), in the real page (Chromium at phone size).

The picks are @zodal/core's Selection, kept per history entry; a bulk action is planned by
acture's planSelection: it asks first when some picks are not shown, or when it cannot be
undone, and otherwise acts at once and offers one Undo.
"""

import re

import pytest

from annals.overview import TAG
from annals.store import DocStore

PHONE = {"width": 390, "height": 844}
NAMES = ["Bees", "Tides", "Moss"]

#: the record a list keeps of its picks, read from sessionStorage
_RECORD_JS = """() => {
  const k = Object.keys(sessionStorage).find((k) => k.includes(':sel:'));
  return k ? JSON.parse(sessionStorage.getItem(k)) : null;
}"""


@pytest.fixture
def site(tmp_path, serve):
    store = DocStore(tmp_path / "data")
    ids = {
        n: store.publish(text=f"# {n}", title=n, filename=f"{n}.md")["id"]
        for n in NAMES
    }
    return {"base": serve(store), "store": store, "ids": ids}


@pytest.fixture
def phone(chromium):
    ctx = chromium.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
    yield ctx.new_page()
    ctx.close()


def _select(page, base, path="/"):
    page.goto(base + path)
    page.locator("a.card, .card").first.wait_for()
    page.get_by_role("button", name="Select", exact=True).click()
    page.locator(".pick-row").first.wait_for()


def _pick(page, *names):
    for n in names:
        page.get_by_label(f"Pick “{n}”").check()


def _search(page, word):
    page.get_by_label("Search").fill(word)
    page.wait_for_function("document.querySelectorAll('.pick-row').length === 1")


def _kept(page):
    """The record of the list on screen, as its history entry names it."""
    return page.evaluate(
        """() => { const k = (history.state || {}).selKey;
          const name = Object.keys(sessionStorage).find((x) => k && x.endsWith(':sel:' + k));
          const r = name ? JSON.parse(sessionStorage.getItem(name)) : null;
          return { key: k || null, ids: r ? r.selection.ids : null }; }"""
    )


def _more(page, action):
    page.locator(".selbar").get_by_role("button", name="More").click()
    page.get_by_role("menuitem", name=re.compile("^" + action)).click()


def test_a_group_acts_on_its_ticks_in_the_group_s_order(phone, site):
    """#217 review: the ticks came back in the order they were ticked."""
    ids = site["ids"]
    group = site["store"].make_group("Nature", [ids["Bees"], ids["Tides"], ids["Moss"]])
    phone.goto(f"{site['base']}/g/{group['id']}")
    phone.locator(".selbar").wait_for()
    _pick(phone, "Moss", "Bees")
    _more(phone, "Add to group")
    title = phone.get_by_label("Name of the new group")
    assert title.input_value() == "Bees and 1 more"


def test_picks_outlast_a_toolkit_that_did_not_load(phone, site):
    """#217 review: a failed load emptied the kept picks; now the list is drawn without
    them, and they are back once the toolkit loads."""
    _select(phone, site["base"])
    _pick(phone, "Bees")
    phone.route("**/vendor/zodal-view-state.min.js", lambda route: route.abort())
    phone.reload()
    phone.get_by_text("Picking needs a part of the page").wait_for()
    phone.locator("a.card, .card").first.wait_for()
    assert phone.evaluate(_RECORD_JS)["selection"]["ids"] == [site["ids"]["Bees"]]
    phone.unroute("**/vendor/zodal-view-state.min.js")
    phone.get_by_role("button", name="Select", exact=True).click()
    phone.locator(".pick-row").first.wait_for()
    assert phone.get_by_label("Pick “Bees”").is_checked()


def test_a_toolkit_that_loads_but_throws_does_not_freeze_the_list(phone, site):
    """#217 review: a script that loaded without setting its global made a waiting list
    ask for it again, forever, and the page stopped answering."""
    _select(phone, site["base"])
    _pick(phone, "Bees")
    phone.route(
        "**/vendor/zodal-view-state.min.js",
        lambda route: route.fulfill(
            status=200,
            content_type="text/javascript",
            body="throw new Error('broken bundle');",
        ),
    )
    phone.reload()
    phone.get_by_text("Picking needs a part of the page").wait_for()
    phone.wait_for_function("true", timeout=5000)
    phone.locator("a.card, .card").first.wait_for()
    assert phone.evaluate(_RECORD_JS)["selection"]["ids"] == [site["ids"]["Bees"]]


def test_a_bulk_call_that_fails_says_its_error(phone, site):
    """#217 review: acture reports a rejected run as every item failed; the page said
    "Nothing was changed" instead of what went wrong."""
    _select(phone, site["base"])
    _pick(phone, "Bees")
    phone.route(
        "**/api/bulk/trash",
        lambda route: route.fulfill(
            status=500,
            content_type="application/json",
            json={"detail": "the disk is full"},
        ),
    )
    _more(phone, "Move to bin")
    phone.get_by_text(re.compile("^That did not work")).wait_for()
    assert not _in_trash(site, "Bees")


def _in_trash(site, name):
    return site["store"].meta(site["ids"][name])["in_trash"]


def test_the_picks_are_kept_as_a_selection(phone, site):
    _select(phone, site["base"])
    _pick(phone, "Tides", "Bees")
    rec = phone.evaluate(_RECORD_JS)
    assert rec["on"] is True
    assert rec["selection"] == {
        "kind": "ids",
        "ids": [site["ids"]["Tides"], site["ids"]["Bees"]],
    }
    assert set(rec["rows"]) == {site["ids"]["Tides"], site["ids"]["Bees"]}


def test_a_record_kept_before_the_shared_selection_is_still_read(phone, site):
    """A tab open across the upgrade keeps its picks (the record had `picked` only)."""
    _select(phone, site["base"])
    _pick(phone, "Bees")
    moss = site["ids"]["Moss"]
    phone.evaluate(
        """(moss) => {
          const k = Object.keys(sessionStorage).find((k) => k.includes(':sel:'));
          sessionStorage.setItem(k, JSON.stringify(
            {on: true, picked: {[moss]: {id: moss, title: 'Moss', kind: 'md', tags: []}}}));
        }""",
        moss,
    )
    phone.reload()
    phone.locator(".pick-row").first.wait_for()
    assert phone.get_by_label("Pick “Moss”").is_checked()
    assert not phone.get_by_label("Pick “Bees”").is_checked()
    assert phone.locator(".sel-count").inner_text() == "1 picked"


def test_move_to_bin_asks_first_when_some_picks_are_not_shown(phone, site):
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    _search(phone, "Tides")
    phone.locator(".selbar").get_by_role("button", name="More").click()
    phone.get_by_role("menuitem", name=re.compile("^Move to bin")).click()
    sheet = phone.locator(".sheet")
    assert "1 of them are not shown" in sheet.inner_text()
    sheet.get_by_role("button", name="Move 2 to bin").click()
    phone.get_by_text("Moved 2 documents to the bin.").wait_for()
    assert _in_trash(site, "Bees") and _in_trash(site, "Tides")


def test_restore_asks_first_when_some_picks_are_not_shown(phone, site):
    """New with the shared rule: Restore went at once even on picks the list did not show."""
    for n in ("Bees", "Tides"):
        site["store"].trash(site["ids"][n])
    _select(phone, site["base"], "/trash")
    _pick(phone, "Bees", "Tides")
    _search(phone, "Tides")
    phone.locator(".selbar").get_by_role("button", name="Restore").click()
    sheet = phone.locator(".sheet")
    sheet.wait_for()
    assert _in_trash(site, "Bees")  # nothing ran before the yes
    assert "1 of them are not shown" in sheet.inner_text()
    sheet.get_by_role("button", name="Restore 2").click()
    phone.get_by_text("Restored 2 documents.").wait_for()
    assert not _in_trash(site, "Bees") and not _in_trash(site, "Tides")


def test_restore_of_shown_picks_goes_at_once(phone, site):
    for n in ("Bees", "Tides"):
        site["store"].trash(site["ids"][n])
    _select(phone, site["base"], "/trash")
    _pick(phone, "Bees")
    phone.locator(".selbar").get_by_role("button", name="Restore").click()
    phone.get_by_text("Restored 1 document.").wait_for()
    assert phone.locator(".sheet").count() == 0
    assert not _in_trash(site, "Bees") and _in_trash(site, "Tides")


@pytest.fixture
def overview(site):
    """One spoken overview beside the documents, so the Audio tab has a row."""
    from tests.test_audio_views_ui import PAGE

    site["store"].publish(
        text=PAGE.format(t="Bees"),
        title="Listen: Bees",
        filename="bees.html",
        tags=[TAG],
    )
    return site


@pytest.mark.parametrize("path", ["/", "/audio"])
def test_a_list_draws_when_the_toolkit_arrives_after_its_rows(phone, overview, path):
    """The selection toolkit loads on demand: a list whose rows come first still draws
    (it asked the toolkit whether a row was picked before it was there)."""
    import time

    def late(route):
        time.sleep(1.5)
        route.continue_()

    phone.route("**/vendor/zodal-view-state.min.js", late)
    errors = []
    phone.on("pageerror", lambda e: errors.append(str(e)))
    phone.goto(overview["base"] + path)
    phone.locator(".card, .audio-row").first.wait_for()
    phone.wait_for_timeout(2000)  # the toolkit has arrived since
    assert errors == []


def test_select_tapped_before_the_toolkit_loads_stays_with_its_list(phone, site):
    """#238: Select tapped, then the Bin opened before the toolkit arrived; when it came,
    the first list's tap was carried out on the Bin's history entry, and the Bin opened in
    Select mode after a reload."""
    held = []
    phone.route("**/vendor/zodal-view-state.min.js", held.append)
    phone.goto(site["base"] + "/")
    phone.locator("a.card, .card").first.wait_for()
    phone.get_by_role("button", name="Select", exact=True).click()
    phone.wait_for_function("true")
    assert held, "the toolkit was asked for"
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    for route in held:
        route.continue_()
    phone.unroute("**/vendor/zodal-view-state.min.js")
    phone.wait_for_function("!!window.ZodalViewState")
    phone.wait_for_timeout(300)
    assert "selKey" not in (phone.evaluate("history.state") or {})
    phone.reload()
    select = phone.get_by_role("button", name="Select", exact=True)
    select.wait_for()
    assert select.get_attribute("aria-pressed") == "false"


def test_two_select_taps_while_the_toolkit_loads_leave_select_off(phone, site):
    """#240: on, then off, before the toolkit arrived: both taps read Select as off, and
    it came on."""
    held = []
    phone.route("**/vendor/zodal-view-state.min.js", held.append)
    phone.goto(site["base"] + "/")
    phone.locator("a.card, .card").first.wait_for()
    select = phone.get_by_role("button", name="Select", exact=True)
    select.click()
    select.click()
    phone.wait_for_function("true")
    for route in held:
        route.continue_()
    phone.unroute("**/vendor/zodal-view-state.min.js")
    phone.wait_for_function("!!window.ZodalViewState")
    phone.wait_for_timeout(300)
    assert select.get_attribute("aria-pressed") == "false"
    assert phone.locator(".pick-row").count() == 0


def test_a_select_tap_stays_with_its_list_while_the_next_page_loads(phone, site):
    """#240: /sources failed once, so the next page fetches it again; meanwhile the first
    list was still attached, and its Select tap was written into the next page's entry."""
    calls, held_sources, held_kit = [], [], []

    def sources(route):
        calls.append(route)
        if len(calls) == 1:
            route.abort()  # the first load falls back, and every route asks again
        else:
            held_sources.append(route)

    phone.route("**/api/sources", sources)
    phone.route("**/vendor/zodal-view-state.min.js", held_kit.append)
    phone.goto(site["base"] + "/")
    phone.locator("a.card, .card").first.wait_for()
    phone.get_by_role("button", name="Select", exact=True).click()
    phone.wait_for_function("true")
    assert held_kit, "the toolkit was asked for"
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    phone.wait_for_function("true")
    for route in held_kit:  # the toolkit comes while the Bin still waits for /sources
        route.continue_()
    phone.wait_for_function("!!window.ZodalViewState")
    phone.wait_for_timeout(300)
    phone.unroute("**/api/sources")
    for route in held_sources:
        route.continue_()
    phone.get_by_role("button", name="Select", exact=True).wait_for()
    assert "selKey" not in (phone.evaluate("history.state") or {})


def test_a_group_left_while_it_loads_does_not_draw_over_the_next_page(phone, site):
    """#240: the group page drew itself (or its toast) on whatever page was shown when
    its data came."""
    group = site["store"].make_group("Nature", [site["ids"]["Bees"]])
    held = []
    phone.route(f"**/api/groups/{group['id']}", held.append)
    phone.goto(f"{site['base']}/g/{group['id']}")
    phone.get_by_text("Loading…").wait_for()
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    phone.get_by_role("button", name="Select", exact=True).wait_for()
    for route in held:
        route.continue_()
    phone.wait_for_timeout(500)
    assert phone.get_by_role("button", name="Select", exact=True).is_visible()
    assert phone.locator(".pick-row").count() == 0
    assert phone.get_by_text("Nature", exact=True).count() == 0


def test_a_select_tap_after_a_failed_load_tries_again(phone, site):
    """#241 review: after a failed load the tap stayed waiting, so the next one turned
    Select 'off' and nothing happened."""
    asked = []

    def first_fails(route):
        asked.append(route)
        if len(asked) == 1:
            route.abort()
        else:
            route.continue_()

    phone.route("**/vendor/zodal-view-state.min.js", first_fails)
    phone.goto(site["base"] + "/")
    phone.locator("a.card, .card").first.wait_for()
    select = phone.get_by_role("button", name="Select", exact=True)
    select.click()
    phone.get_by_text("Picking needs a part of the page").wait_for()
    select.click()
    phone.locator(".pick-row").first.wait_for()
    assert select.get_attribute("aria-pressed") == "true" and len(asked) == 2


def test_a_group_overtaken_while_sources_load_does_not_draw(phone, site):
    """#241 review: /sources failed once, so each page fetches it again; a group opened and
    left before it came drew itself over the next page."""
    group = site["store"].make_group("Nature", [site["ids"]["Bees"]])
    calls, held = [], []

    def sources(route):
        calls.append(route)
        if len(calls) == 1:
            route.abort()
        else:
            held.append(route)

    phone.route("**/api/sources", sources)
    phone.goto(site["base"] + "/")
    phone.locator("a.card, .card").first.wait_for()
    phone.evaluate(
        "(u) => { history.pushState({}, '', u); dispatchEvent(new PopStateEvent('popstate')); }",
        f"{site['base']}/g/{group['id']}",
    )
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    for route in held:
        route.continue_()
    phone.unroute("**/api/sources")
    phone.get_by_role("button", name="Select", exact=True).wait_for()
    phone.wait_for_timeout(500)
    assert phone.get_by_text("Nature", exact=True).count() == 0
    assert "Nature" not in phone.title()


def test_select_turned_off_before_a_failed_load_shows_no_toast(phone, site):
    """#242: Select on while the toolkit loads, then off, then the load fails: the toast
    asked to try again, though Select was already off."""
    held = []
    phone.route("**/vendor/zodal-view-state.min.js", held.append)
    phone.goto(site["base"] + "/")
    phone.locator("a.card, .card").first.wait_for()
    select = phone.get_by_role("button", name="Select", exact=True)
    select.click()
    phone.wait_for_function("true")
    select.click()
    assert held, "the toolkit was asked for"
    for route in held:
        route.abort()
    phone.wait_for_timeout(500)
    assert phone.get_by_text("Picking needs a part of the page").count() == 0
    assert select.get_attribute("aria-pressed") == "false"


def test_picks_binned_after_the_list_was_left_are_gone_on_back(phone, site):
    """#242: a list left before its Move to bin ended kept the binned picks in its entry,
    so Back showed them still picked; clearing them there must not write the record's key
    into the page now on screen either."""
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    _search(phone, "Tides")
    held = []
    phone.route("**/api/bulk/trash", held.append)
    _more(phone, "Move to bin")
    phone.locator(".sheet").get_by_role("button", name="Move 2 to bin").click()
    phone.wait_for_timeout(300)
    assert held, "the bin call was sent"
    phone.go_back()  # the sheet closes; the call still waits
    phone.locator(".sheet").wait_for(state="hidden")
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    for route in held:
        route.continue_()
    phone.unroute("**/api/bulk/trash")
    phone.wait_for_timeout(500)
    assert _in_trash(site, "Bees") and _in_trash(site, "Tides")
    assert "selKey" not in (phone.evaluate("history.state") or {})
    phone.go_back()
    phone.wait_for_timeout(800)
    kept = _kept(phone)
    assert kept["key"] and kept["ids"] == [], kept


def test_a_bin_call_ending_after_leaving_keeps_picks_made_since(phone, site):
    """#243 review: the left view saved its own empty picks over the record, so a pick made
    after Back (the same record) was lost when the call ended."""
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    _search(phone, "Tides")
    held = []
    phone.route("**/api/bulk/trash", held.append)
    _more(phone, "Move to bin")
    phone.locator(".sheet").get_by_role("button", name="Move 2 to bin").click()
    phone.wait_for_timeout(300)
    assert held, "the bin call was sent"
    phone.go_back()
    phone.locator(".sheet").wait_for(state="hidden")
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    phone.go_back()
    phone.get_by_label("Search").fill("")
    phone.get_by_label("Pick “Moss”").check()
    for route in held:
        route.continue_()
    phone.unroute("**/api/bulk/trash")
    phone.wait_for_timeout(800)
    ids = _kept(phone)["ids"]
    assert site["ids"]["Moss"] in ids, ids
    assert site["ids"]["Bees"] not in ids and site["ids"]["Tides"] not in ids, ids
    # #244: the view on screen drops them too (it showed "3 picked", and its next pick
    # wrote them back)
    phone.wait_for_function(
        "document.querySelector('.sel-count').textContent.startsWith('1 picked')"
    )
    phone.get_by_label("Pick “Moss”").uncheck()
    phone.get_by_label("Pick “Moss”").check()
    assert _kept(phone)["ids"] == [site["ids"]["Moss"]]


def test_picks_binned_in_another_tab_meanwhile_leave_a_left_list_too(phone, site):
    """#244: a document the server answers as already binned (another tab binned it
    meanwhile) stayed in a left list's record, though the list on screen drops it."""
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    _search(phone, "Tides")
    site["store"].trash(site["ids"]["Bees"])  # elsewhere, before this call
    held = []
    phone.route("**/api/bulk/trash", held.append)
    _more(phone, "Move to bin")
    phone.locator(".sheet").get_by_role("button", name="Move 2 to bin").click()
    phone.wait_for_timeout(300)
    assert held, "the bin call was sent"
    phone.go_back()
    phone.locator(".sheet").wait_for(state="hidden")
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    for route in held:
        route.continue_()
    phone.unroute("**/api/bulk/trash")
    phone.wait_for_timeout(500)
    phone.go_back()
    phone.wait_for_timeout(800)
    kept = _kept(phone)
    assert kept["key"] and kept["ids"] == [], kept


def test_an_undo_pressed_after_coming_back_keeps_picks_made_since(phone, site):
    """#243 review: Undo of a Move to bin, pressed after the Bin and Back, wiped a pick made
    on the list since."""
    _select(phone, site["base"])
    _pick(phone, "Bees")
    _more(phone, "Move to bin")
    phone.get_by_text("Moved 1 document to the bin.").wait_for()
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    phone.go_back()
    phone.get_by_label("Pick “Moss”").check()
    phone.get_by_role("button", name="Undo").click()
    phone.wait_for_timeout(800)
    assert not _in_trash(site, "Bees")
    assert site["ids"]["Moss"] in _kept(phone)["ids"]


def test_a_record_kept_before_217_loses_its_binned_picks_too(phone, site):
    """#244: dropLeft returned early on a record kept before #217 (picked, no selection),
    so a left list's old record kept the binned picks."""
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    _search(phone, "Tides")
    phone.evaluate(
        """() => { const k = Object.keys(sessionStorage).find((x) => x.includes(':sel:'));
          const r = JSON.parse(sessionStorage.getItem(k));
          sessionStorage.setItem(k, JSON.stringify({ on: r.on, picked: r.rows })); }"""
    )
    held = []
    phone.route("**/api/bulk/trash", held.append)
    _more(phone, "Move to bin")
    phone.locator(".sheet").get_by_role("button", name="Move 2 to bin").click()
    phone.wait_for_timeout(300)
    assert held, "the bin call was sent"
    phone.go_back()
    phone.locator(".sheet").wait_for(state="hidden")
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    for route in held:
        route.continue_()
    phone.unroute("**/api/bulk/trash")
    phone.wait_for_timeout(500)
    phone.go_back()
    phone.wait_for_timeout(800)
    kept = _kept(phone)
    assert kept["key"] and kept["ids"] == [], kept


def test_a_left_view_s_late_listing_does_not_hide_the_view_on_screen(phone, site):
    """#245 review: a left view's listing answered late redrew it and took the record's
    place, so the bin call's end missed the view on screen, which wrote a binned pick back."""
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    _search(phone, "Tides")
    site["store"].trash(site["ids"]["Bees"])  # another tab
    held = []
    phone.route("**/api/bulk/trash", held.append)
    _more(phone, "Move to bin")
    phone.locator(".sheet").get_by_role("button", name="Move 2 to bin").click()
    phone.wait_for_timeout(300)
    assert held, "the bin call was sent"
    phone.go_back()
    phone.locator(".sheet").wait_for(state="hidden")
    items = []

    def hold_first(route):
        if not items:
            items.append(route)
        else:
            route.continue_()

    phone.route("**/api/items**", hold_first)
    phone.get_by_label("Search").fill("")
    phone.wait_for_timeout(700)
    assert items, "V1's listing held"
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    phone.wait_for_timeout(500)
    phone.go_back()
    phone.locator(".pick-row").first.wait_for()
    phone.wait_for_timeout(500)
    before = phone.locator(".sel-count").text_content()
    items[0].continue_()  # V1's late listing lands on a left view
    phone.wait_for_timeout(500)
    for r in held:
        r.continue_()
    phone.unroute("**/api/bulk/trash")
    phone.wait_for_timeout(800)
    after = phone.locator(".sel-count").text_content()
    phone.get_by_label("Pick “Moss”").check()
    kept = _kept(phone)
    assert site["ids"]["Tides"] not in kept["ids"], (before, after, kept)


def test_a_left_view_s_late_listing_writes_nothing_into_another_page_s_entry(
    phone, site
):
    """#245 review: a left list's late listing kept its picks into the Bin's history entry."""
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    _search(phone, "Tides")
    site["store"].trash(site["ids"]["Bees"])  # another tab
    items = []

    def hold_first(route):
        if not items:
            items.append(route)
        else:
            route.continue_()

    phone.route("**/api/items**", hold_first)
    phone.get_by_label("Search").fill("")
    phone.wait_for_timeout(700)
    assert items, "the first listing was held"
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    phone.wait_for_timeout(500)
    items[0].continue_()  # lands while the Bin is the page
    phone.wait_for_timeout(500)
    st = phone.evaluate("history.state")
    phone.reload()
    phone.wait_for_timeout(1200)
    assert "selKey" not in (st or {}), st


def test_a_group_made_after_the_list_was_left_turns_its_select_off(phone, site):
    """#245 review: once a left view wrote nothing, a group made after leaving kept its
    picks and Select on, so Back showed the list picking a group's documents again (main
    cleared them, but into the Bin's history entry)."""
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    on_bar = phone.locator(".selbar [data-action=group]")
    if on_bar.count():
        on_bar.click()
    else:
        _more(phone, "Add to group")
    held = []
    phone.route(
        re.compile(r".*/api/groups$"),
        lambda r: held.append(r) if r.request.method == "POST" else r.continue_(),
    )
    phone.get_by_role("button", name="Make the group").click()
    phone.wait_for_timeout(300)
    assert held, "the group call was sent"
    phone.go_back()
    phone.locator(".sheet").wait_for(state="hidden")
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    phone.wait_for_timeout(300)
    for route in held:
        route.continue_()
    phone.wait_for_timeout(800)
    assert "selKey" not in (phone.evaluate("history.state") or {})
    phone.go_back()
    phone.locator(".card").first.wait_for()
    phone.wait_for_timeout(800)
    assert _kept(phone)["ids"] == []
    select = phone.get_by_role("button", name="Select", exact=True)
    assert select.get_attribute("aria-pressed") == "false"


def test_a_group_made_after_back_to_the_list_turns_the_view_on_screen_off(phone, site):
    """#246: the group call ends after Bin and Back to the list, a newer view of the same
    record: the old view's turning off wrote nothing (the newer one holds the record), so
    the list on screen kept Select on with both picks, and a reload kept them."""
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    on_bar = phone.locator(".selbar [data-action=group]")
    if on_bar.count():
        on_bar.click()
    else:
        _more(phone, "Add to group")
    held = []
    phone.route(
        re.compile(r".*/api/groups$"),
        lambda r: held.append(r) if r.request.method == "POST" else r.continue_(),
    )
    phone.get_by_role("button", name="Make the group").click()
    phone.wait_for_timeout(300)
    assert held, "the group call was sent"
    phone.go_back()
    phone.locator(".sheet").wait_for(state="hidden")
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    phone.go_back()  # a newer view of the same list, its picks read from the record
    phone.locator(".card").first.wait_for()
    phone.wait_for_timeout(500)
    select = phone.get_by_role("button", name="Select", exact=True)
    assert select.get_attribute("aria-pressed") == "true", (
        "the picks came back with the view"
    )
    assert phone.locator(".sel-count").inner_text() == "2 picked"
    for route in held:
        route.continue_()
    phone.wait_for_timeout(800)
    assert select.get_attribute("aria-pressed") == "false"
    assert not any("picked" in t for t in phone.locator(".sel-count").all_inner_texts())
    assert _kept(phone)["ids"] == []
    phone.reload()
    phone.locator(".card").first.wait_for()
    phone.wait_for_timeout(800)
    assert _kept(phone)["ids"] == []
    select = phone.get_by_role("button", name="Select", exact=True)
    assert select.get_attribute("aria-pressed") == "false"


def _group_held_then_back(phone, site):
    """Select, pick Bees and Tides, Make the group (its call held), Back, Bin, Back to the
    list: a newer view of the same record, its picks read back."""
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    on_bar = phone.locator(".selbar [data-action=group]")
    if on_bar.count():
        on_bar.click()
    else:
        _more(phone, "Add to group")
    held = []
    phone.route(
        re.compile(r".*/api/groups$"),
        lambda r: held.append(r) if r.request.method == "POST" else r.continue_(),
    )
    phone.get_by_role("button", name="Make the group").click()
    phone.wait_for_timeout(300)
    assert held, "the group call was sent"
    phone.go_back()
    phone.locator(".sheet").wait_for(state="hidden")
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    phone.go_back()
    phone.locator(".card").first.wait_for()
    phone.wait_for_timeout(500)
    return held


def test_a_late_group_keeps_a_pick_made_since_on_the_view_on_screen(phone, site):
    """#247 review: Moss, picked after coming back, is not in the group: Select stays on."""
    held = _group_held_then_back(phone, site)
    _pick(phone, "Moss")
    for route in held:
        route.continue_()
    phone.wait_for_timeout(800)
    assert site["ids"]["Moss"] in _kept(phone)["ids"]
    select = phone.get_by_role("button", name="Select", exact=True)
    assert select.get_attribute("aria-pressed") == "true"


def test_a_late_group_keeps_a_selection_started_afresh_since(phone, site):
    """#247 review: Select off and on again, then only Moss: the group's call ending later
    must not wipe it."""
    held = _group_held_then_back(phone, site)
    select = phone.get_by_role("button", name="Select", exact=True)
    select.click()
    phone.wait_for_timeout(200)
    select.click()
    phone.locator(".pick-row").first.wait_for()
    _pick(phone, "Moss")
    for route in held:
        route.continue_()
    phone.wait_for_timeout(800)
    assert _kept(phone)["ids"] == [site["ids"]["Moss"]]
    assert phone.locator(".sel-count").inner_text() == "1 picked"


def test_a_late_add_to_a_group_keeps_a_pick_made_since_that_the_group_already_held(
    phone, site
):
    """#247 review round 2: added to an existing group that already holds Moss, the newer
    view's later pick of Moss is not one the call sent: it stays."""
    ids = site["ids"]
    site["store"].make_group("G0", [ids["Moss"]])
    _select(phone, site["base"])
    _pick(phone, "Bees", "Tides")
    on_bar = phone.locator(".selbar [data-action=group]")
    if on_bar.count():
        on_bar.click()
    else:
        _more(phone, "Add to group")
    held = []
    phone.route(
        re.compile(r".*/api/groups/[^/]+/docs$"),
        lambda r: held.append(r) if r.request.method == "POST" else r.continue_(),
    )
    phone.locator(".add-pick", has_text="G0").click()
    phone.wait_for_timeout(300)
    assert held, "the add call was sent"
    phone.go_back()
    phone.locator(".sheet").wait_for(state="hidden")
    phone.get_by_role("link", name="Bin", exact=True).click()
    phone.wait_for_url("**/trash")
    phone.go_back()
    phone.locator(".card").first.wait_for()
    phone.wait_for_timeout(500)
    _pick(phone, "Moss")
    for route in held:
        route.continue_()
    phone.wait_for_timeout(800)
    assert ids["Moss"] in _kept(phone)["ids"]
    select = phone.get_by_role("button", name="Select", exact=True)
    assert select.get_attribute("aria-pressed") == "true"
