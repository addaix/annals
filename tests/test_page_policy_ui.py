"""In a real browser: the owner's page loads no picture, media, font, style or data from another site."""

import re

import pytest

from annals.share import Shares
from annals.store import DocStore

OTHER = "https://other.example"
DOC = f"""# Pictures

![A chart]({OTHER}/chart.png) and ![]({OTHER}/a%20b/plan.svg?v=2)

[![Status]({OTHER}/badge.svg)](https://site.example/builds)

<picture><source srcset="{OTHER}/wide.webp"><img src="{OTHER}/narrow.png" alt="Two sizes"></picture>

<img src="own.svg" srcset="own.svg 1x, {OTHER}/own.png 2x" alt="Mine">

<picture><source srcset="{OTHER}/big.webp"><img src="own.svg" alt="Mine too"></picture>

<img srcset="{OTHER}/only.png 1x, {OTHER}/twice.png 2x">

<img srcset="own.svg 1x, {OTHER}/second.png 2x" alt="Second"> <img src="{OTHER}/first.png" srcset="own.svg 2x" alt="First">

![Beds]({OTHER}/beds.png "All three beds")

<a name="here"><img src="{OTHER}/here.png" alt="In a named place"></a>

<video src="{OTHER}/film.mp4" autoplay muted></video> <video poster="{OTHER}/poster.jpg" controls></video>

<audio controls><source src="{OTHER}/talk.mp3"><source src="{OTHER}/talk.ogg"></audio>

![Upper](HTTPS://OTHER.example/x.png) ![No scheme](//other.example/y.png)

<img src="own.svg" srcset="data:image/png;base64,//8A 3x" alt="Commas">

![Made here](data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==)
"""
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30"/>'


@pytest.fixture
def opened(tmp_path, serve, request):
    """``opened(engine, store, path)``: a page of the served store, what it asked other sites for
    (answered here, so nothing leaves the machine) and what its policy refused."""
    contexts = []

    def _open(engine, store, path, *, shell_headers=True):
        base = serve(store)
        ctx = request.getfixturevalue(engine).new_context()
        contexts.append(ctx)
        page, asked, refused = ctx.new_page(), [], []

        def route(r):
            if r.request.url.startswith(base.rsplit("/", 1)[0]):
                return r.continue_()
            asked.append(r.request.url)
            return r.fulfill(status=200, body="", headers={"Access-Control-Allow-Origin": "*"})  # fmt: skip

        page.route(re.compile("^https?:"), route)
        if not shell_headers:  # a host that serves the written shell with headers of its own
            page.route(f"{base}/{path}", lambda r: r.fulfill(body=r.fetch().text(), content_type="text/html"))  # fmt: skip
        page.on("console", lambda m: refused.append(m.text) if "Content Security Policy" in m.text else None)  # fmt: skip
        page.goto(f"{base}/{path}")
        return page, asked, refused

    yield _open
    for ctx in contexts:
        ctx.close()


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_picture_or_media_on_another_site_is_a_link_to_it(tmp_path, opened, engine):
    folder = tmp_path / "doc"
    folder.mkdir()
    (folder / "doc.md").write_text(DOC)
    (folder / "own.svg").write_text(SVG)
    store = DocStore(tmp_path / "data")
    doc = store.publish(folder, title="Pictures")
    page, asked, refused = opened(engine, store, f"d/{doc['id']}")
    links = page.locator("article a.outside-media")
    links.first.wait_for()
    assert "Picture: A chart" in links.first.evaluate("a => getComputedStyle(a, '::before').content")  # fmt: skip
    assert page.get_by_role("link", name="Picture: A chart").count() == 1
    assert [(a.get_attribute("data-said"), a.get_attribute("href")) for a in links.all()] == [
        ("Picture: A chart", f"{OTHER}/chart.png"),
        ("Picture: plan.svg", f"{OTHER}/a%20b/plan.svg?v=2"),
        ("Picture: Two sizes", f"{OTHER}/narrow.png"),
        ("Picture: only.png", f"{OTHER}/only.png"),
        ("Picture: Second", f"{OTHER}/second.png"),
        ("Picture: First", f"{OTHER}/first.png"),
        ("Picture: Beds", f"{OTHER}/beds.png"),
        ("Picture: In a named place", f"{OTHER}/here.png"),
        ("Video: film.mp4", f"{OTHER}/film.mp4"),
        ("Audio: talk.mp3", f"{OTHER}/talk.mp3"),
        ("Picture: Upper", "HTTPS://OTHER.example/x.png"),
        ("Picture: No scheme", "//other.example/y.png"),
    ]
    assert page.locator('article a[title="All three beds"]').get_attribute("data-said") == "Picture: Beds"
    badge = page.locator('article a[href="https://site.example/builds"]')
    assert badge.locator("span").get_attribute("data-said") == "Status"
    assert badge.locator("a, img").count() == 0
    for alt, width in (("Mine", 40), ("Mine too", 40), ("Commas", 40), ("Made here", 1)):
        page.wait_for_function("([alt, width]) => document.querySelector(`article img[alt='${alt}']`).naturalWidth === width", arg=[alt, width])  # fmt: skip
    assert page.locator("article img").count() == 4
    assert asked == [] and refused == []  # nothing was tried, so nothing had to be refused


@pytest.mark.parametrize("shell_headers", [True, False], ids=["app", "written shell"])
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_browser_refuses_what_a_document_would_load_from_another_site(tmp_path, opened, engine, shell_headers):  # fmt: skip
    store = DocStore(tmp_path / "data")
    doc = store.publish(text="# Plain", title="Plain")
    page, asked, refused = opened(engine, store, f"d/{doc['id']}", shell_headers=shell_headers)
    page.locator("article h1").wait_for()
    page.evaluate(
        """async other => {
            const soon = tried => Promise.race([tried, new Promise(ok => setTimeout(ok, 2000))]);
            const settled = el => soon(new Promise(ok => { el.onload = el.onerror = ok; document.body.append(el); }));
            await settled(Object.assign(new Image(), {src: other + "/i.png"}));
            await settled(Object.assign(document.createElement("link"), {rel: "stylesheet", href: other + "/s.css"}));
            const video = document.createElement("video");
            await soon(new Promise(ok => { video.onerror = ok; video.src = other + "/v.mp4"; document.body.append(video); }));
            await soon(fetch(other + "/data").catch(() => 0));
            await soon(new FontFace("Other", `url(${other}/f.woff2)`).load().catch(() => 0));
        }""",
        OTHER,
    )
    assert asked == [] and len(refused) >= 5


def test_a_highlight_across_such_a_picture_is_still_marked(tmp_path, opened):
    store = DocStore(tmp_path / "data")
    text = f"The oven ![dial]({OTHER}/d.png) stays warm, [![b]({OTHER}/b.png)](https://site.example) and bright."
    doc = store.publish(text=text, title="Oven")
    page, *_ = opened("chromium", store, f"d/{doc['id']}")
    page.locator("article a.outside-media").wait_for()
    said = page.evaluate("document.querySelector('article p').textContent")
    assert said == "The oven  stays warm,  and bright."
    base = page.url.split("/d/")[0]
    quote = {"source": {"id": doc["id"], "title": "Oven", "url": f"d/{doc['id']}"}, "part": "body", "quote": {"exact": said}}  # fmt: skip
    assert page.request.post(f"{base}/api/highlights", data={"target": quote, "comment": "c"}).ok  # fmt: skip
    page.reload()
    page.wait_for_function("said => [...CSS.highlights.values()].some(marks => [...marks].map(String).join('') === said)", arg=said, timeout=5000)  # fmt: skip


def test_a_long_srcset_does_not_hold_the_page(tmp_path, opened):
    store = DocStore(tmp_path / "data")
    sets = ["own.svg 1x" + "," * 20_000, "a" + " " * 20_000 + "b", "a" + ", " * 20_000]
    text = "# Long\n\n" + "\n\n".join(f'<img src="own.svg" srcset="{s}">' for s in sets)
    doc = store.publish(text=text, title="Long")
    page, *_ = opened("chromium", store, f"d/{doc['id']}")
    page.locator("article h1").wait_for(timeout=10_000)
    assert page.locator("article img").count() == 3


def test_a_framed_page_keeps_its_own_policy(tmp_path, opened):
    """An html document may show pictures of other sites: it is framed, not the page."""
    store = DocStore(tmp_path / "data")
    html = f'<title>H</title><img src="{OTHER}/in-a-frame.png">'
    doc = store.publish(text=html, title="H", filename="h.html")
    page, asked, _ = opened("chromium", store, f"d/{doc['id']}")
    page.frame_locator("iframe.frame").locator("img").wait_for(state="attached")
    page.wait_for_timeout(300)
    assert asked == [f"{OTHER}/in-a-frame.png"]


def test_a_shared_page_shows_its_pictures_as_before(tmp_path, opened):
    """The viewer of a share link has its own policy, which lets pictures of other sites in."""
    store = DocStore(tmp_path / "data")
    doc = store.publish(text=f"# P\n\n![A chart]({OTHER}/chart.png)", title="P")
    token = Shares(store).create(doc["id"])["token"]
    page, asked, refused = opened("chromium", store, f"shared/{token}/?viewer")
    page.locator("article img[alt='A chart']").wait_for(state="attached")
    page.wait_for_timeout(300)
    assert asked == [f"{OTHER}/chart.png"] and refused == []
    assert page.locator("a.outside-media").count() == 0
