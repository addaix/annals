"""In a real browser: the owner's page loads no picture, font, style or data from another site."""

import re

import pytest

from annals.api import PAGE_CSP
from annals.store import DocStore

OTHER = "https://other.example"
DOC = f"""# Pictures

![A chart]({OTHER}/chart.png) and ![]({OTHER}/a%20b/plan.svg?v=2)

[![Status]({OTHER}/badge.svg)](https://site.example/builds)

<picture><source srcset="{OTHER}/wide.webp"><img src="{OTHER}/narrow.png" alt="Two sizes"></picture>

<img src="own.svg" srcset="own.svg 1x, {OTHER}/own.png 2x" alt="Mine">

<video poster="{OTHER}/poster.jpg"></video>

![Upper](HTTPS://OTHER.example/x.png) ![No scheme](//other.example/y.png)

![Made here](data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==)
"""
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="30"/>'


@pytest.fixture
def opened(tmp_path, serve, request):
    """``opened(engine, ref)``: a page of the served store, what it asked other sites for
    (answered here, so nothing leaves the machine) and what its policy refused."""
    contexts = []

    def _open(engine, store, ref):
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
        page.on("console", lambda m: refused.append(m.text) if "Content Security Policy" in m.text else None)  # fmt: skip
        page.goto(f"{base}/d/{ref}")
        return page, asked, refused

    yield _open
    for ctx in contexts:
        ctx.close()


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_picture_on_another_site_is_a_link_to_it(tmp_path, opened, engine):
    folder = tmp_path / "doc"
    folder.mkdir()
    (folder / "doc.md").write_text(DOC)
    (folder / "own.svg").write_text(SVG)
    store = DocStore(tmp_path / "data")
    doc = store.publish(folder, title="Pictures")
    page, asked, refused = opened(engine, store, doc["id"])
    links = page.locator("article a.outside-picture")
    links.first.wait_for()
    assert [(a.inner_text(), a.get_attribute("href")) for a in links.all()] == [
        ("Picture: A chart", f"{OTHER}/chart.png"),
        ("Picture: plan.svg", f"{OTHER}/a%20b/plan.svg?v=2"),
        ("Picture: Two sizes", f"{OTHER}/narrow.png"),
        ("Picture: Upper", "HTTPS://OTHER.example/x.png"),
        ("Picture: No scheme", "//other.example/y.png"),
    ]
    badge = page.locator('article a[href="https://site.example/builds"]')
    assert badge.inner_text() == "Status" and badge.locator("a, img").count() == 0
    page.wait_for_function("document.querySelector('article img[alt=Mine]').naturalWidth === 40")  # fmt: skip
    page.wait_for_function("document.querySelector('article img[alt=\"Made here\"]').naturalWidth === 1")  # fmt: skip
    assert page.locator("article img").count() == 2
    assert asked == [] and refused == []  # nothing was tried, so nothing had to be refused


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_browser_refuses_what_a_document_would_load_from_another_site(tmp_path, opened, engine):  # fmt: skip
    store = DocStore(tmp_path / "data")
    doc = store.publish(text="# Plain", title="Plain")
    page, asked, refused = opened(engine, store, doc["id"])
    page.locator("article h1").wait_for()
    page.evaluate(
        """async other => {
            const settled = el => new Promise(ok => { el.onload = el.onerror = ok; document.body.append(el); });
            await settled(Object.assign(new Image(), {src: other + "/i.png"}));
            await settled(Object.assign(document.createElement("link"), {rel: "stylesheet", href: other + "/s.css"}));
            await fetch(other + "/data").catch(() => 0);
            await new FontFace("Other", `url(${other}/f.woff2)`).load().catch(() => 0);
        }""",
        OTHER,
    )
    assert asked == [] and len(refused) >= 4


def test_a_framed_page_keeps_its_own_policy(tmp_path, opened):
    """An html document may show pictures of other sites: it is framed, not the page."""
    store = DocStore(tmp_path / "data")
    html = f'<title>H</title><img src="{OTHER}/in-a-frame.png">'
    doc = store.publish(text=html, title="H", filename="h.html")
    page, asked, _ = opened("chromium", store, doc["id"])
    page.frame_locator("iframe.frame").locator("img").wait_for(state="attached")
    page.wait_for_timeout(300)
    assert asked == [f"{OTHER}/in-a-frame.png"]
    assert "img-src" in PAGE_CSP
