"""A link to a place in a shared html page (``#end``) stays in the page (#277): the page is
served with a ``<base>``, for its own files, and a browser reads ``#end`` against that too."""

import pytest
from fastapi.testclient import TestClient

from annals.share import ScryptHasher, Shares
from annals.share_api import mk_share_api
from annals.store import DocStore

PAGE = """<!doctype html><html><head><title>Long</title><link rel="stylesheet" href="a.css"></head>
<body><nav><a href="#end">to the end</a> <a href="#own" id="own">own way</a>
<a href="b.html">b</a> <a href="#end" id="ticks"><input type="checkbox">tick</a>
<span id="made"></span> <a href="#end"><span id="icon"></span></a> <a href="#end" id="next">next</a></nav><div style="height:4000px"></div><h2 id="end">End</h2><p id="said"></p>
<script>
window.loaded = Math.random();
window.errors = [];
addEventListener("error", function (e) { errors.push(e.message); });
function matches(row) { throw new Error("the page's own, called with " + row); }
document.getElementById("made").innerHTML = "<a href=" + "\\u0023end>made by a script</a>";
document.getElementById("icon").attachShadow({mode: "open"}).innerHTML = "<b>icon</b>";
document.getElementById("next").addEventListener("click", function () {
  setTimeout(function () { document.getElementById("next").setAttribute("href", "#said"); });
});
document.getElementById("own").addEventListener("click", function (e) {
  e.preventDefault();
  document.querySelector(this.getAttribute("href")).textContent = "scrolled its own way";
});
</script></body></html>"""


@pytest.fixture(params=["", "site/"])
def shared(request, tmp_path):
    """``(store, shares, document id, token)`` of one page, at the top or in a sub-folder."""
    src = tmp_path / "out"
    (src / request.param).mkdir(parents=True, exist_ok=True)
    (src / request.param / "index.html").write_text(PAGE)
    (src / request.param / "b.html").write_text("<title>B</title><p>the other page")
    (src / request.param / "a.css").write_text("h2 { color: rgb(1, 2, 3); }")
    store = DocStore(tmp_path / "data")
    doc = store.publish(src, title="Long")["id"]
    shares = Shares(store, hasher=ScryptHasher(n=2**4))
    return store, shares, doc, shares.create(doc)["token"], request.param


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_link_to_a_place_stays_in_the_page(shared, engine, serve, request):
    store, _, doc, token, _ = shared
    browser = request.getfixturevalue(engine)
    home = f"{serve(store)}/shared/{token}/"
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    for address in (home, f"{home}d/{doc}"):
        page = ctx.new_page()
        page.goto(address)
        first = page.evaluate("window.loaded")
        page.click("text=to the end")
        page.wait_for_function("window.scrollY > 2000")
        assert page.url == f"{address}#end"
        # its own files load, and a page's own answer to a tap is left alone
        assert page.evaluate("getComputedStyle(document.getElementById('end')).color") == "rgb(1, 2, 3)"  # fmt: skip
        page.click("text=own way")
        assert page.inner_text("#own") == "scrolled its own way"
        assert page.url == f"{address}#end"
        page.go_back()
        page.wait_for_function("window.scrollY < 100")
        assert page.url == address and page.evaluate("window.loaded") == first
        page.click("#ticks input")  # a box in a link: the browser ticks it and stays
        assert page.is_checked("#ticks input") and page.url == address
        for link in ("text=made by a script", "text=icon", "#next"):
            page.evaluate("window.scrollTo(0, 0)")
            page.click(link)
            page.wait_for_function("window.scrollY > 2000")
        assert page.evaluate("window.loaded") == first
        page.wait_for_function("document.querySelector('nav a').getAttribute('href') === '#end'")
        page.click("#end")  # no link: nothing of the page's is called
        assert page.evaluate("window.errors") == []
        # and an address that the page gives its link during the tap stays
        page.wait_for_function("document.getElementById('next').getAttribute('href') === '#said'")
        page.click("nav a[href='b.html']")
        page.wait_for_selector("text=the other page")
        page.close()
    page = ctx.new_page()  # as "Open in a new tab" does
    page.goto(f"{home}raw/{doc}/{shared[-1]}#end")
    page.wait_for_function("window.scrollY > 2000")
    assert page.url == f"{home}#end"
    ctx.close()


def test_the_folder_of_a_shared_page_is_the_page(shared, tmp_path):
    store, shares, doc, token, folder = shared
    client = TestClient(mk_share_api(shares=shares, thumbnailer=None), follow_redirects=False)  # fmt: skip
    sent = client.get(f"/{token}/raw/{doc}/{folder}")
    assert (sent.status_code, sent.headers["location"]) == (307, f"/{token}/")
    group = store.make_group("G", [doc])["id"]
    in_group = shares.create(group)["token"]
    sent = client.get(f"/{in_group}/raw/{doc}/{folder}")
    assert sent.headers["location"] == f"/{in_group}/d/{doc}"
    # and no other folder, page or link is
    text = store.publish(text="# T", title="T")["id"]
    other = shares.create(text)["token"]
    locked = shares.create(doc, password="tide-pool-2026")["token"]
    for path, status in (
        (f"/{token}/raw/{doc}/nope/", 404),
        (f"/{token}/raw/{doc}/{folder}x", 404),
        (f"/{token}/raw/{text}/", 404),
        (f"/{other}/raw/{text}/", 404),
        (f"/{other}/raw/{doc}/{folder}", 404),
        (f"/{locked}/raw/{doc}/{folder}", 401),
        (f"/nope/raw/{doc}/{folder}", 404),
    ):
        assert client.get(path).status_code == status, path
    # a new version whose page the link was not made for
    other = tmp_path / "new" / folder
    other.mkdir(parents=True)
    (other / "c.html").write_text(PAGE)
    store.publish(tmp_path / "new", title="Long", replace=doc)
    assert store.meta(doc)["main"] == f"{folder}c.html"
    assert client.get(f"/{token}/raw/{doc}/{folder}").status_code == 404
