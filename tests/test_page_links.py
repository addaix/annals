"""The row of links to the owner's other pages (config ``[links]``), on a phone and a desktop.

#114: a person who runs several of these pages side by side should not need a launcher to get
from one to the next. The links come from configuration; with none, the page is as before.
"""

import pytest
from fastapi.testclient import TestClient

from annals.api import mk_api
from annals.config import page_links
from annals.store import DocStore

PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}
LINKS = [{"label": "Sessions", "href": "/crowsnest/"}, {"label": "Tasks", "href": "https://tasks.example.com/board"}]


def test_the_config_table_is_read_in_order_and_unsafe_addresses_are_dropped(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        '[links]\nSessions = "/crowsnest/"\nTasks = "https://t.example.com/b"\n'
        'Evil = "javascript:alert(1)"\nProto = "//evil.example.com"\nEmpty = ""\n'
    )
    assert page_links(config_path=cfg) == [
        {"label": "Sessions", "href": "/crowsnest/"},
        {"label": "Tasks", "href": "https://t.example.com/b"},
    ]
    assert page_links(config_path=tmp_path / "none.toml") == []
    nested = tmp_path / "n.toml"
    nested.write_text('[annals.links]\nA = "/a"\n')
    assert page_links(config_path=nested) == [{"label": "A", "href": "/a"}]


def test_the_api_tells_the_page_its_links_and_a_room_tells_none(tmp_path):
    store = DocStore(tmp_path / "d")
    on = TestClient(mk_api(store=store, links=LINKS, listening=False)).get("/sources").json()
    assert on["links"] == LINKS
    off = TestClient(mk_api(store=store, links=[], listening=False)).get("/sources").json()
    assert off["links"] == []
    room = TestClient(mk_api(store=store, room=True)).get("/sources").json()
    assert not room.get("links")


@pytest.fixture(scope="module")
def sites(tmp_path_factory, serve):
    def made(name, **opts):
        store = DocStore(tmp_path_factory.mktemp(name) / "data")
        store.publish(text="# Bees\n\nhives", title="Bees", filename="bees.md")
        return serve(store, **opts)

    return {"with": made("with", links=LINKS), "without": made("without", links=[])}


def _page(chromium, viewport):
    ctx = chromium.new_context(viewport=viewport, has_touch=viewport is PHONE, is_mobile=viewport is PHONE)
    return ctx, ctx.new_page()


def test_a_desktop_shows_a_row_of_links_that_open_the_top_window(chromium, sites):
    ctx, page = _page(chromium, DESKTOP)
    page.goto(sites["with"] + "/")
    page.wait_for_selector(".otherpages .pages-row a")
    row = page.locator(".otherpages .pages-row a")
    assert row.all_inner_texts() == ["Sessions", "Tasks"]
    assert [row.nth(i).get_attribute("href") for i in range(2)] == ["/crowsnest/", "https://tasks.example.com/board"]
    assert row.first.get_attribute("target") == "_top"
    assert not page.locator(".otherpages .pages-menu").is_visible()
    ctx.close()


def test_a_phone_puts_them_behind_one_menu_button_with_big_targets(chromium, sites):
    ctx, page = _page(chromium, PHONE)
    page.goto(sites["with"] + "/")
    page.wait_for_selector(".otherpages summary")
    assert not page.locator(".otherpages .pages-row").is_visible()
    button = page.locator(".otherpages summary")
    assert button.bounding_box()["height"] >= 44
    button.tap()
    items = page.locator(".otherpages .pages-menu nav a")
    assert items.all_inner_texts() == ["Sessions", "Tasks"]
    assert all(items.nth(i).bounding_box()["height"] >= 44 for i in range(2))
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    ctx.close()


def test_the_page_whose_address_it_is_is_marked(chromium, tmp_path_factory, serve):
    store = DocStore(tmp_path_factory.mktemp("cur") / "data")
    base = serve(store, links=[{"label": "Home", "href": "/annals/"}, {"label": "Other", "href": "/other/"}])
    ctx, page = _page(chromium, DESKTOP)
    page.goto(base + "/")
    page.wait_for_selector(".otherpages .pages-row a")
    assert page.locator('.otherpages .pages-row a[aria-current="page"]').all_inner_texts() == ["Home"]
    ctx.close()


def test_with_no_links_the_page_is_as_before(chromium, sites):
    ctx, page = _page(chromium, DESKTOP)
    page.goto(sites["without"] + "/")
    page.wait_for_selector("header.bar")
    page.wait_for_selector(".list")
    assert page.locator(".otherpages").count() == 0
    ctx.close()


@pytest.mark.parametrize(
    "href",
    [
        "https://localhost:99999/",
        "https://[",
        "http://a_b%zz/",
        "/\\evil.example",
        "https://good.example\\@evil.example/",
        "//evil.example",
        "javascript:alert(1)",
    ],
)
def test_an_address_a_browser_would_reject_or_send_off_site_is_not_a_link(href, tmp_path):
    from annals.config import is_safe_href

    assert not is_safe_href(href)
    cfg = tmp_path / "c.toml"
    cfg.write_text(f'[links]\nGood = "/ok/"\nBad = {href!r}\n'.replace("\\", "\\\\"))
    assert page_links(config_path=cfg) == [{"label": "Good", "href": "/ok/"}]


def test_links_given_to_mk_api_get_the_same_check_as_the_config_file(tmp_path):
    store = DocStore(tmp_path / "data")
    rows = [{"label": "Ok", "href": "/ok/"}, {"label": "Bad", "href": "javascript:alert(1)"}, {"label": "Off", "href": "/\\evil.example"}]
    got = TestClient(mk_api(store=store, links=rows, listening=False)).get("/sources").json()
    assert got["links"] == [{"label": "Ok", "href": "/ok/"}]
