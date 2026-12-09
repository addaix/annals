"""Discuss with AI keeps the reader's custom buttons in the platform's per-user store.

The page reads and writes ``/api/landing/store/discuss-with-ai/button/<id>`` (through the vendored
enlace-store) when that store answers, and keeps the widget's localStorage default when it does not
(not on the platform, or signed out). Here the platform's routes are faked in the browser context
(``/auth/csrf`` and the store, honouring ``If-Match`` / ``If-None-Match`` and an ETag), and every
request that is not this local server is aborted, so no click can reach a real site or app.
"""

import hashlib
import json
from urllib.parse import urlparse

import pytest

from annals.store import DocStore
from test_discuss_ui import DESKTOP, GUARD, OWN_BUTTON, PHONE, STORE_KEY, UI, _calls, _press_discuss

VENDORED = UI / "vendor" / "enlace-store"
PREFIX = "discuss-with-ai/button/"
STORE_PATH = "/api/landing/store"
LOCAL_BUTTON = json.loads(OWN_BUTTON)[0]


def test_enlace_store_is_vendored_whole_and_its_source_is_named():
    manifest = json.loads((VENDORED / "SOURCE.json").read_text())
    assert manifest["package"] == "enlace-store" and len(manifest["commit"]) == 40
    assert (VENDORED / "SOURCE_COMMIT").read_text().strip() == manifest["commit"]
    on_disk = sorted(p.name for p in VENDORED.iterdir() if p.is_file() and p.name != "SOURCE.json")
    assert on_disk == sorted(manifest["sha256"]) and "enlace-store.min.js" in on_disk and "LICENSE" in on_disk
    for name, digest in manifest["sha256"].items():
        assert hashlib.sha256((VENDORED / name).read_bytes()).hexdigest() == digest, name


class FakePlatform:
    """The platform's csrf endpoint and per-user store, as far as the client uses them."""

    def __init__(self, *, signed_in=True, fail_writes=False):
        self.signed_in, self.fail_writes = signed_in, fail_writes
        self.data, self.log = {}, []

    def etag(self, key):
        return '"' + hashlib.sha1(json.dumps(self.data[key], sort_keys=True).encode()).hexdigest()[:12] + '"'

    def handle(self, route):
        req = route.request
        path = urlparse(req.url).path
        self.log.append((req.method, path, dict(req.headers)))
        json_reply = lambda status, body: route.fulfill(status=status, content_type="application/json", body=json.dumps(body))
        if not self.signed_in:
            return json_reply(401, {"detail": "not signed in"})
        if path == "/auth/csrf":
            return json_reply(200, {"csrf": "tok-1"})
        key = path[len(STORE_PATH) :].lstrip("/")
        if not key:
            prefix = parse_prefix(req.url)
            return json_reply(200, {"items": {k: {"value": v, "etag": self.etag(k)} for k, v in sorted(self.data.items()) if k.startswith(prefix)}, "truncated": False})
        if req.method == "GET":
            if key not in self.data:
                return json_reply(404, {"detail": "no_key"})
            return json_reply(200, {"value": self.data[key], "etag": self.etag(key)})
        if req.headers.get("x-csrf-token") != "tok-1":
            return json_reply(403, {"detail": "csrf_failed"})
        if self.fail_writes:
            return json_reply(500, {"detail": "boom"})
        have = self.etag(key) if key in self.data else None
        if req.method == "PUT":
            if req.headers.get("if-none-match") == "*" and have:
                return json_reply(412, {"value": self.data[key], "etag": have})
            if req.headers.get("if-match") and req.headers["if-match"] != have:
                return json_reply(412, {"value": self.data.get(key), "etag": have})
            self.data[key] = json.loads(req.post_data)["value"]
            return json_reply(200, {"etag": self.etag(key)})
        if req.method == "DELETE":
            if req.headers.get("if-match") and req.headers["if-match"] != have:
                return json_reply(412, {"value": self.data.get(key), "etag": have})
            if not have:
                return json_reply(404, {"detail": "no_key"})
            del self.data[key]
            return json_reply(200, {})
        return json_reply(405, {})

    def writes(self):
        return [(m, p, h) for m, p, h in self.log if m in ("PUT", "DELETE")]


def parse_prefix(url):
    from urllib.parse import parse_qs

    return parse_qs(urlparse(url).query).get("prefix", [""])[0]


@pytest.fixture(scope="module")
def site(tmp_path_factory, serve):
    store = DocStore(tmp_path_factory.mktemp("discuss-store") / "data")
    doc = store.publish(text="# Bees\n\nHives are warm in winter.", title="Bees", filename="bees.md")
    return {"base": serve(store), "doc": doc}


@pytest.fixture
def new_context(chromium):
    made = []

    def make(platform, viewport=DESKTOP, *, local_button=False, context=None):
        ctx = context or chromium.new_context(viewport=viewport, has_touch=viewport is PHONE, is_mobile=viewport is PHONE)
        ctx.add_init_script(GUARD)
        if local_button:
            # only the first page of the context seeds it: a reload must not put it back
            ctx.add_init_script(f"if (!sessionStorage.getItem('seeded')) {{ sessionStorage.setItem('seeded', '1'); localStorage.setItem({STORE_KEY!r}, {OWN_BUTTON!r}); }}")
        ctx.route(lambda u: urlparse(u).hostname != "127.0.0.1", lambda route: route.abort())   # nothing reaches a real site
        ctx.route(lambda u: urlparse(u).path == "/auth/csrf" or urlparse(u).path.startswith(STORE_PATH), platform.handle)
        made.append(ctx)
        return ctx

    yield make
    for c in made:
        c.close()


def _open(ctx, site):
    page = ctx.new_page()
    page.on("popup", lambda p: pytest.fail("a popup escaped the guard"))
    page.goto(f"{site['base']}/d/{site['doc']['id']}")
    return page


def _save_a_button(page, name):
    page.get_by_role("button", name="Adjust: With Claude AI").click()
    page.get_by_role("button", name="Save as button…").click()
    page.get_by_label("Button name").fill(name)
    page.get_by_role("button", name="Save", exact=True).click()


def test_a_button_made_in_the_panel_is_put_to_the_server_and_listed_after_a_reload(new_context, site):
    platform = FakePlatform()
    ctx = new_context(platform)
    page = _open(ctx, site)
    _press_discuss(page)
    _save_a_button(page, "Mine on the server")
    page.get_by_role("link", name="Mine on the server").wait_for()
    ((method, path, headers),) = platform.writes()
    assert method == "PUT" and path.startswith(f"{STORE_PATH}/{PREFIX}") and headers["x-csrf-token"] == "tok-1"
    assert headers.get("if-none-match") == "*"
    (stored,) = platform.data.values()
    assert stored["name"] == "Mine on the server" and path.endswith("/" + stored["id"])
    assert page.evaluate(f"localStorage.getItem({STORE_KEY!r})") in (None, "[]")   # nothing went to the browser
    page.reload()
    _press_discuss(page)
    page.get_by_role("link", name="Mine on the server").wait_for()
    assert len(platform.writes()) == 1
    assert _calls(page) == []


def test_a_server_that_refuses_a_write_says_so_in_the_panel(new_context, site):
    platform = FakePlatform(fail_writes=True)
    page = _open(new_context(platform), site)
    _press_discuss(page)
    _save_a_button(page, "Never kept")
    panel = page.locator("discuss-with-ai")
    panel.get_by_text("boom").or_(panel.get_by_text("failed")).or_(panel.get_by_text("Saving")).first.wait_for()
    assert platform.data == {}


def test_buttons_made_before_the_server_held_them_are_copied_up_once(new_context, site):
    platform = FakePlatform()
    ctx = new_context(platform, local_button=True)
    page = _open(ctx, site)
    _press_discuss(page)
    page.get_by_role("link", name="Mine", exact=True).wait_for()
    assert list(platform.data) == [PREFIX + "mine"] and platform.data[PREFIX + "mine"]["prompt"] == LOCAL_BUTTON["prompt"]
    assert json.loads(page.evaluate(f"localStorage.getItem({STORE_KEY!r})"))[0]["id"] == "mine"   # the local copy is left as it was
    # the reader deletes it on the server: a reload does not bring it back from the local copy
    platform.data.clear()
    page.reload()
    _press_discuss(page)
    page.get_by_role("link", name="With Claude AI").wait_for()
    assert platform.data == {}
    assert [w for w in platform.writes() if w[0] == "PUT"].__len__() == 1


def test_signed_out_the_buttons_stay_in_the_browser(new_context, site):
    platform = FakePlatform(signed_in=False)
    ctx = new_context(platform, local_button=True)
    page = _open(ctx, site)
    _press_discuss(page)
    page.get_by_role("link", name="Mine", exact=True).wait_for()   # read from localStorage
    _save_a_button(page, "Local only")
    page.get_by_role("link", name="Local only").wait_for()
    assert platform.writes() == []
    assert len(json.loads(page.evaluate(f"localStorage.getItem({STORE_KEY!r})"))) == 2


def test_a_phone_counts_the_servers_buttons_for_the_one_tap(new_context, site):
    # none on the server and none local: one tap delivers; one on the server: the sheet opens instead
    page = _open(new_context(FakePlatform(), PHONE), site)
    page.locator(".actionbar .menu-btn").click()
    page.get_by_role("menuitem", name="Discuss with Claude AI").wait_for()
    platform = FakePlatform()
    platform.data[PREFIX + "mine"] = LOCAL_BUTTON
    page = _open(new_context(platform, PHONE), site)
    _press_discuss(page)   # waits for the sheet; there is no "Claude AI" menu row
    assert _calls(page) == []
