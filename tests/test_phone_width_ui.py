"""No page is wider than a phone's screen (#286): the header's links wrap, and a wide table
or a long line of code scrolls inside its own box. Drives the page in both engines."""

import pytest

from annals.store import DocStore

WIDTHS = (320, 360, 375, 390, 414)
LONG = "m" * 32  # one word, wider than any of them
WIDE = (
    "# Beds\n\n| a | b | c | d |\n|---|---|---|---|\n|"
    + "abcdefghijklmnopqrst|" * 4
    + "\n\n```\n"
    + "x = 1; " * 60
    + "\n```\n"
)
SCROLLS = """s => { let e = document.querySelector(s);
  while (e && e.scrollWidth <= e.clientWidth + 1) e = e.parentElement;
  return !!e && ['auto', 'scroll'].includes(getComputedStyle(e).overflowX); }"""


@pytest.fixture(scope="module")
def site(tmp_path_factory, serve):
    store = DocStore(tmp_path_factory.mktemp("w") / "data")
    folder = tmp_path_factory.mktemp("ledger")
    (folder / "x.md").write_text("# x")
    code = store.publish(text="x = 1\n" * 400, filename="a.py", title="Code")["id"]
    md = store.publish(text=WIDE, title="Beds")["id"]
    html = store.publish(text="<h1>Hi</h1>", filename="p.html", title="Page")["id"]
    return {
        "bases": [
            serve(store),
            serve(store, sources={"ledger": str(folder), "notes": str(folder)}),
            serve(store, title=LONG, sources={LONG: str(folder)}),
        ],
        "no_gear": serve(store, prefs=None),
        "code": f"/d/{code}",
        "paths": ["", f"/d/{md}", f"/d/{html}"],
    }


@pytest.fixture(params=["chromium", "webkit"])
def phone(request):
    ctx = request.getfixturevalue(request.param).new_context(
        viewport={"width": WIDTHS[0], "height": 844}, has_touch=True, is_mobile=True
    )
    yield ctx.new_page()
    ctx.close()


def _at_each_width(phone, base, path):
    """The links of the header, at each width of the screen; the last is the gear."""
    phone.goto(base + path)
    links = phone.locator("header.bar nav a")
    links.last.wait_for()
    phone.wait_for_load_state("networkidle")
    for width in WIDTHS:
        phone.set_viewport_size({"width": width, "height": 844})
        yield width, [a.bounding_box() for a in links.all()]


def test_no_page_is_wider_than_the_screen(phone, site):
    for base in site["bases"]:
        for path in site["paths"]:
            for width, links in _at_each_width(phone, base, path):
                wide = phone.evaluate("document.documentElement.scrollWidth")
                assert wide <= width, (base, path, width)
                assert all(0 <= b["x"] and b["x"] + b["width"] <= width for b in links)


def test_the_gear_is_over_neither_the_name_nor_a_link(phone, site):
    for base in site["bases"]:
        for width, (*links, gear) in _at_each_width(phone, base, ""):
            name = phone.locator("header.bar h1 a").bounding_box()
            for b in (name, *links):
                beside = b["x"] + b["width"] <= gear["x"]
                assert beside or b["y"] >= gear["y"] + gear["height"], (base, width)


def test_the_name_has_the_whole_line_where_there_is_no_gear(phone, site):
    room = "getComputedStyle(document.querySelector('header.bar h1')).paddingRight"
    for base, kept in ((site["no_gear"], False), (site["bases"][0], True)):
        phone.goto(base)
        phone.locator("header.bar nav a").first.wait_for()
        assert (phone.evaluate(room) != "0px") == kept


def test_what_sticks_under_the_header_stays_clear_of_it(phone, site):
    for base in site["bases"]:
        phone.goto(base + site["code"])
        phone.locator(".code-wrap.whole .code-copy").wait_for()
        for width in WIDTHS:
            phone.set_viewport_size({"width": width, "height": 844})
            phone.evaluate("scrollTo(0, 900)")
            phone.wait_for_function(
                """() => { const at = s => document.querySelector(s).getBoundingClientRect();
                  return scrollY > 800 && Math.abs(at('.code-copy').top - at('header.bar').bottom) < 12; }""",
                timeout=3000,
            )


def test_a_wide_table_and_a_long_line_scroll_in_their_own_box(phone, site):
    phone.goto(site["bases"][0] + site["paths"][1])
    phone.locator(".rendered table").wait_for()
    for what in (".rendered table", ".rendered pre code"):
        assert phone.evaluate(SCROLLS, what), what
