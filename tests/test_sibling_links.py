"""Files published together link to each other: a relative link opens the sibling document.

``annals publish summary.md 01-a.md --group T`` makes one document per file, so the
summary's ``[a](01-a.md)`` names another document, not a file of its own. Its page sends
the link there (the doc API's ``siblings``), and ``publish`` warns about a relative link
that no page can follow.
"""

import io
import json
from importlib.resources import files

from fastapi.testclient import TestClient

from annals.__main__ import run
from annals.api import mk_app
from annals.auth import no_auth
from annals.store import DocStore

SUMMARY = "# Summary\n\n1. [Inventory](01-inventory.md#top)\n2. [Prior art](02-prior-art.md)\n"


def _write(folder, name, text):
    p = folder / name
    p.write_text(text)
    return p


def _publish(env, *args):
    out, err = io.StringIO(), io.StringIO()
    code = run(["publish", "--json", *map(str, args)], out=out, err=err)
    assert code == 0, err.getvalue()
    return json.loads(out.getvalue()), err.getvalue()


def _env(tmp_path, monkeypatch):
    for var in ("ANNALS_TARGET", "ANNALS_BASE_URL", "ANNALS_OUTBOX"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "cfg" / "config.toml"))
    code = run(
        ["configure", "--target", str(tmp_path / "data"), "--base-url", "https://a.test/annals"],
        out=io.StringIO(),
        err=io.StringIO(),
    )
    assert code == 0
    src = tmp_path / "src"
    src.mkdir()
    return src


def test_a_grouped_page_links_to_its_siblings(tmp_path, monkeypatch):
    src = _env(tmp_path, monkeypatch)
    paths = [
        _write(src, "00-summary.md", SUMMARY),
        _write(src, "01-inventory.md", "# Inventory\n"),
        _write(src, "02-prior-art.md", "# Prior art\n"),
    ]
    res, err = _publish(tmp_path, *paths, "--group", "Research")
    assert "relative link" not in err  # every link has its sibling, and they share a group
    ids = [d["id"] for d in res["docs"]]
    client = TestClient(mk_app(store=DocStore(tmp_path / "data"), authorizer=no_auth))
    meta = client.get(f"/annals/api/docs/{ids[0]}").json()
    assert meta["siblings"]["01-inventory.md"] == ids[1]
    assert meta["siblings"]["02-prior-art.md"] == ids[2]
    assert "00-summary.md" not in meta["siblings"]  # never itself


def test_an_ungrouped_link_opens_by_path_and_a_dangling_one_is_a_warning(tmp_path, monkeypatch):
    """Without a group, each document records where it was read (#210), so the summary's
    link to a file published with it still opens it; one to a file published nowhere warns."""
    src = _env(tmp_path, monkeypatch)
    paths = [
        _write(src, "00-summary.md", SUMMARY),
        _write(src, "01-inventory.md", "# Inventory\n"),
    ]
    res, err = _publish(tmp_path, *paths)  # no group
    assert "01-inventory.md" not in err
    assert "02-prior-art.md: no such file" in err  # published nowhere at all
    client = TestClient(mk_app(store=DocStore(tmp_path / "data"), authorizer=no_auth))
    meta = client.get(f"/annals/api/docs/{res['docs'][0]['id']}").json()
    assert meta["siblings"] == {"01-inventory.md": res["docs"][1]["id"]}


def test_a_sibling_published_without_a_recorded_path_still_asks_for_a_group(tmp_path):
    """Read from stdin, a document has no path, so only a group lets the page find it."""
    from annals.linkcheck import unresolved_links

    problems = unresolved_links("[a](a.md)", rel="s.md", files=["s.md"], siblings=["a.md"], grouped=False)
    assert problems and "--group" in problems[0]


def test_an_ambiguous_name_is_left_out(tmp_path):
    store = DocStore(tmp_path / "data")
    a = tmp_path / "a" / "x.md"
    b = tmp_path / "b" / "x.md"
    for p in (a, b):
        p.parent.mkdir()
        p.write_text("# x\n")
    s = store.publish(text=SUMMARY, title="S")["id"]
    ids = [store.publish(a)["id"], store.publish(b)["id"]]
    store.make_group("G", [s, *ids])
    assert "x.md" not in store.sibling_files(s)


def test_the_page_follows_a_sibling_link():
    js = (files("annals") / "data" / "ui" / "app.js").read_text()
    assert "sibling: function (rel)" in js and "ctx.sibling(relOf(href))" in js


def test_clicking_a_sibling_link_opens_that_document(tmp_path, serve, chromium):
    """In a real browser: the summary's relative link lands on the sibling's page."""
    store = DocStore(tmp_path / "data")
    s = store.publish(text=SUMMARY, title="Summary", filename="00-summary.md")
    inv = store.publish(text="# Inventory\n\nforty endpoints", title="Inventory", filename="01-inventory.md")
    store.make_group("Research", [s["id"], inv["id"]])
    base = serve(store)
    page = chromium.new_page()
    try:
        page.goto(f"{base}/d/{s['id']}")
        link = page.locator("article.rendered a", has_text="Inventory")
        assert link.get_attribute("href").endswith(f"/d/{inv['id']}#top")
        unknown = page.locator("article.rendered a", has_text="Prior art")
        assert unknown.get_attribute("href") == "02-prior-art.md"  # no sibling: left as written
        link.click()
        page.wait_for_url(f"**/d/{inv['id']}#top")
        page.get_by_text("forty endpoints").wait_for()
    finally:
        page.close()
