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
