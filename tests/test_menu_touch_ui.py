"""On a phone, the open "More actions" menu holds the page behind it (#256).

A finger dragged on the menu or beside it does not scroll the page; a menu taller than its
room scrolls itself; a swipe down from the top of the sheet closes it. Real touches, sent to
Chromium at phone size; skipped where Playwright or a browser is missing.
"""

import pytest

from annals.store import DocStore

PHONE = {"width": 390, "height": 844}
SHORT = {"width": 390, "height": 420}  # the menu is taller than its 75vh


@pytest.fixture(scope="module")
def url(tmp_path_factory, serve):
    store = DocStore(tmp_path_factory.mktemp("menu") / "data")
    text = "# Bees\n\n" + "\n\n".join(f"Paragraph {i} on hives." for i in range(200))
    doc = store.publish(text=text, title="Bees", filename="bees.md")
    return f"{serve(store)}/d/{doc['id']}"


@pytest.fixture
def open_menu(chromium, url):
    """``open_menu(viewport)``: the page, scrolled a little, with its menu open."""
    made = []

    def _open(viewport=PHONE):
        ctx = chromium.new_context(viewport=viewport, has_touch=True, is_mobile=True)
        made.append(ctx)
        page = ctx.new_page()
        page.goto(url)
        page.locator(".actionbar .menu-btn").wait_for()
        page.get_by_text("Paragraph 150 on hives.").wait_for(state="attached")
        page.evaluate("window.scrollTo(0, 40)")
        page.locator(".actionbar .menu-btn").tap()
        page.locator(".menu:visible").wait_for()
        return page

    yield _open
    for ctx in made:
        ctx.close()


def _drag(page, x, y, dy, steps=12):
    """One finger down at ``x, y``, moved by ``dy``, and lifted."""
    cdp = page.context.new_cdp_session(page)
    send = lambda kind, pts: cdp.send(  # noqa: E731
        "Input.dispatchTouchEvent", {"type": kind, "touchPoints": pts}
    )
    send("touchStart", [{"x": x, "y": y}])
    for i in range(1, steps + 1):
        send("touchMove", [{"x": x, "y": y + dy * i / steps}])
        page.wait_for_timeout(16)
    send("touchEnd", [])
    page.wait_for_timeout(300)  # a fling would still be running


def _scroll_y(page):
    return page.evaluate("Math.round(window.scrollY)")


def _menu(page):
    return page.locator(".menu:visible")


def test_a_drag_on_the_menu_or_beside_it_leaves_the_page_where_it_was(open_menu):
    page = open_menu()
    before, box = _scroll_y(page), _menu(page).bounding_box()
    middle = box["y"] + box["height"] / 2
    for x, y, dy in (
        (195, middle, -200),
        (195, middle, 200),
        (195, 150, -120),
        (195, 60, 90),
    ):
        _drag(page, x, y, dy)
        assert _scroll_y(page) == before
    # closed, the page scrolls again
    page.keyboard.press("Escape")
    _menu(page).wait_for(state="hidden")
    assert _scroll_y(page) == before
    _drag(page, 195, 600, -300)
    assert _scroll_y(page) > before


def test_the_drag_is_refused_where_hidden_overflow_still_scrolls(open_menu):
    """Safari on iOS scrolls a page whose overflow is hidden: the rule is there, and the page
    stays without it too."""
    page = open_menu()
    assert (
        page.evaluate("getComputedStyle(document.documentElement).overflowY")
        == "hidden"
    )
    page.add_style_tag(content="html { overflow: visible !important }")
    before, box = _scroll_y(page), _menu(page).bounding_box()
    for y in (box["y"] + box["height"] / 2, 150):
        _drag(page, 195, y, -120)
        assert _scroll_y(page) == before


def test_closing_leaves_what_is_read_in_its_place(open_menu):
    page = open_menu()
    at = lambda: page.locator(".actionbar .menu-btn").bounding_box()["y"]  # noqa: E731
    before = at()
    page.evaluate(
        "document.querySelector('.actionbar').insertAdjacentHTML('beforebegin', '<div style=height:150px></div>')"
    )
    page.keyboard.press("Escape")
    _menu(page).wait_for(state="hidden")
    assert abs(at() - before) <= 1


def test_a_menu_taller_than_its_room_scrolls_itself(open_menu):
    page = open_menu(SHORT)
    before, box = _scroll_y(page), _menu(page).bounding_box()
    top = lambda: page.evaluate(
        "document.querySelector('.menu:not([hidden])').scrollTop"
    )  # noqa: E731
    _drag(page, 195, box["y"] + box["height"] - 30, -150)
    assert top() > 0 and _scroll_y(page) == before
    for _ in range(4):  # on past its end
        _drag(page, 195, box["y"] + box["height"] - 30, -200)
    assert _scroll_y(page) == before and _menu(page).is_visible()


def test_a_swipe_down_from_the_top_closes_it_and_a_short_one_does_not(open_menu):
    page = open_menu()
    before, box = _scroll_y(page), _menu(page).bounding_box()
    _drag(page, 195, box["y"] + 10, 30)
    assert _menu(page).bounding_box() == box  # back in its place
    _drag(page, 195, box["y"] + 10, 160)
    _menu(page).wait_for(state="hidden")
    assert _scroll_y(page) == before
    # opened again, it is in its place
    page.locator(".actionbar .menu-btn").tap()
    assert _menu(page).bounding_box() == box
