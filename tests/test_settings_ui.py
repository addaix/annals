"""Settings: the reader orders a document's actions; the first that fit are buttons.

The owner asked to choose which actions are buttons and which stay in More, and to take the
PDF button off the content (2026-12-03). The design team chose one ordered list (the first
that apply and fit are buttons, a fixed number per width class, More last), kept for the
reader's account so every device shows the same order, and the PDF in More inside annals
with a footer link at the end of a page opened on its own. These drive the real page; they
skip where Playwright or a browser is missing.
"""

import pytest

from annals.store import DocStore

PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 900}
#: its own global ``f``, which the PDF footer's frame line must leave alone
PAGE = (
    "<!doctype html><html><head><title>Guide</title></head><body><h1>Guide</h1><p>text</p>"
    "<script>function f(){ return 42; }</script></body></html>"
)


@pytest.fixture(scope="module")
def site(tmp_path_factory, serve):
    tmp = tmp_path_factory.mktemp("settings")
    store = DocStore(tmp / "data")
    md = store.publish(text="# Bees\n\nhives", title="Bees", filename="bees.md")
    src = tmp / "src" / "guide.html"
    src.parent.mkdir()
    src.write_text(PAGE)
    page = store.publish(src, pdf_renderer=lambda p: b"%PDF-1.4 fake")
    return {"base": serve(store), "md": md, "page": page, "store": store}


@pytest.fixture
def context(chromium):
    made = []

    def make(viewport=PHONE):
        ctx = chromium.new_context(viewport=viewport)
        made.append(ctx)
        return ctx.new_page()

    yield make
    for c in made:
        c.close()


@pytest.fixture(autouse=True)
def default_order(site):
    """Each test starts from the default order (the server keeps it per reader)."""
    import shutil

    from annals.prefs import FOLDER

    shutil.rmtree(site["store"].target.root / FOLDER, ignore_errors=True)
    yield


def _doc(page, site, key="md"):
    page.goto(f"{site['base']}/d/{site[key]['id']}")
    page.locator(".actionbar .menu-btn").wait_for()


def _bar(page):
    """The ids of the actions on the bar, in order (the view toggle and More aside)."""
    return page.locator(".actionbar [data-action]").evaluate_all("els => els.map(e => e.dataset.action)")


def _settings(page, site):
    page.goto(f"{site['base']}/settings")
    page.locator("ol.order").wait_for()


def test_a_phone_shows_four_buttons_and_a_desktop_six(context, site):
    phone = context(PHONE)
    _doc(phone, site)
    assert len(_bar(phone)) == 3  # the Source toggle is the fourth
    desk = context(DESKTOP)
    _doc(desk, site)
    assert len(_bar(desk)) == 5 and _bar(desk)[:2] == _bar(phone)[:2]


def test_moving_an_action_to_the_top_puts_it_first_on_every_device(context, site):
    phone = context(PHONE)
    _settings(phone, site)
    phone.locator('[data-id="address"][data-move="top"]').click()
    phone.locator('ol.order li.order-row').first.filter(has_text="Copy my private address").wait_for()
    phone.wait_for_load_state("networkidle")
    other = context(DESKTOP)  # another device: nothing shared but the account
    _doc(other, site)
    other.wait_for_function("document.querySelector('.actionbar [data-action]').dataset.action === 'address'")
    assert _bar(other)[0] == "address"


def test_the_order_is_applied_at_once_and_can_be_reset(context, site):
    page = context(PHONE)
    _settings(page, site)
    assert page.locator("text=Reset to the default order").count() == 0
    page.locator('[data-id="share"][data-move="down"]').click()
    assert page.locator('ol.order li.order-row').nth(1).get_attribute("data-id") == "share"
    # focus stays with the moved item, so a keyboard can keep moving it
    assert page.evaluate("document.activeElement.dataset.id") == "share"
    page.locator("text=Reset to the default order").click()
    assert page.locator('ol.order li.order-row').first.get_attribute("data-id") == "share"


def test_more_ends_with_the_way_to_arrange_it(context, site):
    page = context(DESKTOP)
    _doc(page, site)
    page.locator(".actionbar .menu-btn").click()
    rows = page.locator(".menu:not([hidden]) [role=menuitem]")
    assert "Arrange document buttons" in rows.last.inner_text()
    rows.last.click()
    page.wait_for_url("**/settings#bar")
    page.locator("ol.order").wait_for()


def test_move_to_bin_never_goes_on_the_bar(context, site):
    page = context(DESKTOP)
    _doc(page, site)
    assert page.locator(".actionbar > .btn", has_text="bin").count() == 0
    page.locator(".actionbar .menu-btn").click()
    assert page.locator(".menu:not([hidden]) [role=menuitem]", has_text="Move to bin").count() == 1


def test_the_bar_redraws_when_the_window_crosses_a_width_class(context, site):
    page = context(DESKTOP)
    _doc(page, site)
    wide = len(_bar(page))
    page.set_viewport_size(PHONE)
    page.wait_for_function(f"document.querySelectorAll('.actionbar [data-action]').length < {wide}")


def test_a_page_with_a_ready_pdf_offers_it_in_annals_and_not_over_the_content(context, site):
    page = context(DESKTOP)
    _doc(page, site, "page")
    pdf = page.locator(".actionbar a[data-action=pdf]")
    assert pdf.count() == 1 and pdf.get_attribute("href").endswith("/guide.pdf")
    frame = page.frame_locator("iframe.frame")
    frame.locator("h1").wait_for()
    assert frame.locator("#annals-pdf-foot").count() == 0  # taken out inside annals' frame
    framed = next(f for f in page.frames if f.url.endswith("/guide.html"))
    assert framed.evaluate("typeof f === 'function' && f()") == 42  # the page's own globals
    alone = context(PHONE)  # the page opened on its own: the link is a footer after the text
    alone.goto(f"{site['base']}/api/raw/{site['page']['id']}/guide.html")
    foot = alone.locator("#annals-pdf-foot")
    foot.wait_for()
    assert alone.evaluate("getComputedStyle(document.getElementById('annals-pdf')).position") == "static"
    assert foot.bounding_box()["y"] > alone.locator("p").bounding_box()["y"]


def test_without_a_settings_store_settings_are_not_offered(chromium, tmp_path, serve):
    store = DocStore(tmp_path / "data")
    md = store.publish(text="# Bees", title="Bees", filename="bees.md")
    base = serve(store, prefs=None)
    ctx = chromium.new_context(viewport=DESKTOP)
    page = ctx.new_page()
    page.goto(f"{base}/d/{md['id']}")
    page.locator(".actionbar .menu-btn").click()
    assert page.locator(".menu:not([hidden]) [role=menuitem]", has_text="Arrange").count() == 0
    assert page.locator("header.bar a.nav-gear").count() == 0
    ctx.close()


def test_an_order_saved_before_links_became_share_keeps_its_place(context, site):
    page = context(DESKTOP)

    def bar_after_saving(order):
        _doc(page, site)
        put = page.evaluate(
            """([b, order]) => fetch(b + '/api/prefs/bar', {method: 'PUT',
                 headers: {'Content-Type': 'application/json'},
                 body: JSON.stringify({order})}).then(r => r.status)""",
            [site["base"], order],
        )
        assert put == 200
        _doc(page, site)
        page.wait_for_function("document.querySelector('.actionbar [data-action]').dataset.action === 'address'")
        return _bar(page)

    old = bar_after_saving(["address", "links"])
    assert "share" in old and old == bar_after_saving(["address", "share"])
