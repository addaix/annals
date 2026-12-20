"""A relative link opens the document published from the very file it names (#210).

``annals publish`` records where each document was read (``source.path``: a folder ends
with ``/``). A relative link in one document's markdown (``[b](b.md)``,
``[c](../notes/c.md)``) that is neither its own file nor a group sibling is looked up
among the documents published from that path on the same host; the doc API returns it in
``siblings``, which the page follows.
"""

import io
import json
import socket

import pytest
from fastapi.testclient import TestClient

from annals.__main__ import run
from annals.api import mk_app
from annals.auth import no_auth
from annals.store import DocStore, source_dir

HOST = socket.gethostname()


def _env(tmp_path, monkeypatch):
    for var in ("ANNALS_TARGET", "ANNALS_BASE_URL", "ANNALS_OUTBOX"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "cfg" / "config.toml"))
    argv = ["configure", "--target", str(tmp_path / "data"), "--base-url", "https://a.test/annals"]
    assert run(argv, out=io.StringIO(), err=io.StringIO()) == 0
    return tmp_path / "data"


def _publish(*args):
    out, err = io.StringIO(), io.StringIO()
    code = run(["publish", "--json", *map(str, args)], out=out, err=err)
    assert code == 0, err.getvalue()
    return json.loads(out.getvalue()), err.getvalue()


def _siblings(data, doc_id):
    client = TestClient(mk_app(store=DocStore(data), authorizer=no_auth))
    return client.get(f"/annals/api/docs/{doc_id}").json().get("siblings", {})


def test_publish_records_where_each_document_was_read(tmp_path, monkeypatch):
    data = _env(tmp_path, monkeypatch)
    (tmp_path / "w" / "site").mkdir(parents=True)
    note = tmp_path / "w" / "a.md"
    note.write_text("# A\n")
    (tmp_path / "w" / "site" / "index.html").write_text("<title>S</title>")
    res, _ = _publish(note, tmp_path / "w" / "site")
    store = DocStore(data)
    metas = [store.meta(d["id"]) for d in res["docs"]]
    assert metas[0]["source"]["path"] == note.resolve().as_posix()
    assert metas[1]["source"]["path"] == (tmp_path / "w" / "site").resolve().as_posix() + "/"
    assert source_dir(metas[0]) == source_dir(metas[1]).rsplit("/", 1)[0]


def test_meta_cannot_forge_the_path(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    note = tmp_path / "a.md"
    note.write_text("# A\n")
    err = io.StringIO()
    assert run(["publish", str(note), "--meta", "path=/etc/x.md"], out=io.StringIO(), err=err) == 1
    assert "cannot set 'path'" in err.getvalue()


def test_a_link_to_a_file_published_alone_opens_it(tmp_path, monkeypatch):
    data = _env(tmp_path, monkeypatch)
    w = tmp_path / "w"
    (w / "notes").mkdir(parents=True)
    (w / "sub").mkdir()
    a = w / "sub" / "a.md"
    a.write_text("# A\n\nsee [b](b.md#part), [c](../notes/c.md) and [gone](gone.md)\n")
    (w / "sub" / "b.md").write_text("# B\n")
    (w / "notes" / "c.md").write_text("# C\n")
    a_res, err = _publish(a)
    assert "gone.md: no such file" in err and "b.md" in err  # nothing published yet
    b_res, _ = _publish(w / "sub" / "b.md")
    c_res, _ = _publish(w / "notes" / "c.md")
    sib = _siblings(data, a_res["id"])
    assert sib == {"b.md": b_res["id"], "../notes/c.md": c_res["id"]}
    # published again later, a's links are found at publish time: only the dangling one warns
    _, err = _publish(a)
    assert "gone.md" in err and "b.md:" not in err and "c.md" not in err


def test_the_newest_live_document_from_that_path_wins(tmp_path):
    store = DocStore(tmp_path / "data")
    src = {"host": HOST}
    a = store.publish(text="[b](b.md)", title="A", filename="a.md", source={**src, "path": "/w/a.md"})
    old = store.publish(text="# B1", title="B1", filename="b.md", source={**src, "path": "/w/b.md"})
    new = store.publish(text="# B2", title="B2", filename="b.md", source={**src, "path": "/w/b.md"})
    assert store.path_links(store.meta(a["id"])) == {"b.md": new["id"]}
    store.trash(new["id"])
    assert store.path_links(store.meta(a["id"])) == {"b.md": old["id"]}


def test_another_host_or_an_unrecorded_path_never_matches(tmp_path):
    store = DocStore(tmp_path / "data")
    a = store.publish(text="[b](b.md)", title="A", filename="a.md", source={"host": HOST, "path": "/w/a.md"})
    store.publish(text="# B", title="B", filename="b.md", source={"host": "elsewhere", "path": "/w/b.md"})
    store.publish(text="# B", title="B", filename="b.md", source={"host": HOST, "cwd": "/w"})
    assert store.path_links(store.meta(a["id"])) == {}
    # a document with no recorded path links to nothing by path
    old = store.publish(text="[b](b.md)", title="Old", filename="a.md", source={"host": HOST, "cwd": "/w"})
    assert store.path_links(store.meta(old["id"])) == {}


def test_a_group_sibling_wins_over_a_path_match(tmp_path):
    store = DocStore(tmp_path / "data")
    src = {"host": HOST}
    a = store.publish(text="[b](b.md)", title="A", filename="a.md", source={**src, "path": "/w/a.md"})
    by_path = store.publish(text="# B", title="B", filename="b.md", source={**src, "path": "/w/b.md"})
    grouped = store.publish(text="# B", title="B'", filename="b.md", source={**src, "path": "/x/b.md"})
    store.make_group("G", [a["id"], grouped["id"]])
    client = TestClient(mk_app(store=store, authorizer=no_auth))
    assert client.get(f"/annals/api/docs/{a['id']}").json()["siblings"]["b.md"] == grouped["id"]
    assert by_path["id"] != grouped["id"]


def test_a_link_inside_a_folder_document_to_its_own_file_is_not_looked_up(tmp_path):
    store = DocStore(tmp_path / "data")
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.md").write_text("[own](other.md)")
    (site / "other.md").write_text("# other")
    meta = store.publish(site, source={"host": HOST, "path": site.as_posix() + "/"})
    store.publish(text="# other", title="O", filename="other.md", source={"host": HOST, "path": site.as_posix() + "/other.md"})
    assert store.path_links(meta) == {}


@pytest.mark.parametrize("path", ["relative/a.md", "", None, 3])
def test_a_path_that_is_not_absolute_is_no_folder(path):
    assert source_dir({"source": {"path": path}}) is None


def test_clicking_a_link_to_a_file_published_alone_opens_it(tmp_path, serve, chromium):
    """In a real browser: ``../notes/c.md`` leaves the document's root and lands on c's page."""
    store = DocStore(tmp_path / "data")
    src = {"host": HOST}
    a = store.publish(text="# A\n\n[See c](../notes/c.md#top)\n", title="A", filename="a.md", source={**src, "path": "/w/sub/a.md"})
    c = store.publish(text="# C\n\nthe notes", title="C", filename="c.md", source={**src, "path": "/w/notes/c.md"})
    base = serve(store)
    page = chromium.new_page()
    try:
        page.goto(f"{base}/d/{a['id']}")
        link = page.locator("article.rendered a", has_text="See c")
        assert link.get_attribute("href").endswith(f"/d/{c['id']}#top")
        link.click()
        page.wait_for_url(f"**/d/{c['id']}#top")
        page.get_by_text("the notes").wait_for()
    finally:
        page.close()
