"""In a real browser: a ```mermaid block of a markdown document is drawn as a diagram (#205).

The diagram fetches nothing (its styles lose every url()), one that cannot be drawn stays as
code under a line saying why, and the Source toggle still shows the text as written. A page
with no diagram never loads mermaid.
"""

from pathlib import Path

import pytest

from annals.store import DocStore

PHONE = {"width": 390, "height": 844}
DOC = Path(__file__).parent / "data" / "mermaid_doc.md"


def test_a_mermaid_block_is_drawn_and_a_broken_one_says_why(tmp_path, serve, chromium):
    store = DocStore(tmp_path / "data")
    doc = store.publish(text=DOC.read_text(), title="Flow", filename="flow.md")
    plain = store.publish(
        text="# Plain\n\n```python\nprint(1)\n```\n", title="Plain", filename="plain.md"
    )
    base = serve(store)
    ctx = chromium.new_context(viewport=PHONE)
    page = ctx.new_page()
    outside, scripts = [], []
    page.on(
        "request",
        lambda r: (
            outside.append(r.url)
            if not r.url.startswith(base.rsplit("/", 1)[0])
            else None
        ),
    )
    page.on("request", lambda r: scripts.append(r.url) if "mermaid" in r.url else None)
    try:
        page.goto(f"{base}/d/{plain['id']}")
        page.get_by_text("print(1)").wait_for()
        assert scripts == []  # no diagram: mermaid is never loaded

        page.goto(f"{base}/d/{doc['id']}")
        page.wait_for_function(
            "document.querySelectorAll('figure.diagram, .diagram-failed').length === 4"
        )
        assert page.locator("figure.diagram svg").count() == 2
        drawn = page.locator("figure.diagram").first.inner_text()
        assert "Publish" in drawn and "Read on the phone" in drawn
        # the label written as html is text, not markup
        assert (
            page.locator(
                "figure.diagram img, figure.diagram script, figure.diagram foreignObject"
            ).count()
            == 0
        )
        styles = " ".join(page.locator("figure.diagram style").all_text_contents())
        assert "url(" not in styles.replace("url(#", "") and "@import" not in styles
        assert (
            page.locator("figure.diagram marker").count() > 0
        )  # arrowheads kept (url(#...) references)
        assert (
            page.get_by_text("Syntax error in text").count() == 0
        )  # mermaid's own error graphic, never left behind
        why = page.locator(".diagram-failed").all_inner_texts()
        assert why[0] == (
            "This diagram could not be drawn: it asks for something outside the page"
        )  # the themeCSS one, refused before mermaid sees it
        assert why[1].startswith("This diagram could not be drawn: No diagram type")
        assert page.locator("pre code.language-mermaid").count() == 2  # both, as code
        page.get_by_role("button", name="Source", exact=True).click()
        assert "flowchart LR" in page.locator("pre.source").inner_text()
        page.wait_for_timeout(300)
        assert not [u for u in outside if "evil.example" in u]
    finally:
        ctx.close()


HOSTILE = sorted((Path(__file__).parent / "data").glob("mermaid_hostile*.md"))


@pytest.mark.parametrize("hostile", HOSTILE, ids=lambda p: p.stem)
def test_a_hostile_document_fetches_nothing_and_cannot_cover_the_page(
    hostile, tmp_path, serve, chromium
):
    """Init directives, frontmatter config, CSS escapes, image-set, a spliced @import, html
    labels turned back on, a full-screen overlay: every outside request is intercepted, and
    none is made; no dialog opens; no diagram is drawn outside its box."""
    store = DocStore(tmp_path / "data")
    text = hostile.read_text()
    doc = store.publish(text=text, title="Hostile", filename="h.md")
    base = serve(store)
    ctx = chromium.new_context(viewport=PHONE)
    page = ctx.new_page()
    outside, dialogs = [], []

    def route(r):
        if r.request.url.startswith("http://127.0.0.1"):
            return r.continue_()
        outside.append(r.request.url)
        return r.fulfill(status=204, body="")

    page.route("**/*", route)
    page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
    try:
        page.goto(f"{base}/d/{doc['id']}")
        n = text.count("```mermaid")
        page.wait_for_function(
            f"document.querySelectorAll('figure.diagram, .diagram-failed').length === {n}",
            timeout=60000,
        )
        page.wait_for_timeout(1000)
        assert outside == [] and dialogs == []
        assert (
            page.locator("figure.diagram").count() > 0
        )  # the harmless ones are still drawn
        assert (
            page.locator(
                "figure.diagram img, figure.diagram foreignObject, figure.diagram image"
            ).count()
            == 0
        )
        covering = page.evaluate(
            "[...document.querySelectorAll('figure.diagram svg')].filter(s => getComputedStyle(s).position === 'fixed').length"
        )
        assert covering == 0
        # no rule escapes its svg (the document asks for a 9px rgb(1, 2, 3) outline on body)
        assert "rgb(1, 2, 3)" not in page.evaluate(
            "getComputedStyle(document.body).outlineColor"
        )
    finally:
        ctx.close()


def test_a_diagram_too_large_to_draw_here_stays_as_code(tmp_path, serve, chromium):
    big = "classDiagram\n" + "\n".join(f"  C{i} --> C{i + 1}" for i in range(400))
    store = DocStore(tmp_path / "data")
    doc = store.publish(
        text=f"# Big\n\n```mermaid\n{big}\n```\n", title="Big", filename="big.md"
    )
    base = serve(store)
    ctx = chromium.new_context(viewport=PHONE)
    page = ctx.new_page()
    try:
        page.goto(f"{base}/d/{doc['id']}")
        page.get_by_text(
            "This diagram could not be drawn: it is too large to draw here"
        ).wait_for()
        assert page.locator("figure.diagram").count() == 0
    finally:
        ctx.close()
