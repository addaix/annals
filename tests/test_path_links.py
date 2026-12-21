"""A relative link opens the document published from the very file it names (#210).

``annals publish`` records where each document was read (``source.path``: a folder ends
with ``/``). A relative link in one document's markdown (``[b](b.md)``,
``[c](../notes/c.md)``) that is neither its own file nor a group sibling is looked up
among the documents published from that path on the same host; the doc API returns it in
``path_links`` (``{target: {id, file?}}``, matched by the exact target), which the page
follows.
"""

import io
import json
import os
import socket

import pytest
from fastapi.testclient import TestClient

from annals.__main__ import run
from annals.api import mk_app
from annals.auth import no_auth
from annals.linkcheck import path_links
from annals.store import DocStore, HidingStore, source_dir, source_dirs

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


def _doc(data, doc_id):
    client = TestClient(mk_app(store=DocStore(data), authorizer=no_auth))
    return client.get(f"/annals/api/docs/{doc_id}").json()


def _ids(links):
    return {target: link["id"] for target, link in links.items()}


def test_publish_records_where_each_document_was_read(tmp_path, monkeypatch):
    data = _env(tmp_path, monkeypatch)
    (tmp_path / "w" / "site").mkdir(parents=True)
    note = tmp_path / "w" / "a.md"
    note.write_text("# A\n")
    (tmp_path / "w" / "site" / "index.html").write_text("<title>S</title>")
    res, _ = _publish(note, tmp_path / "w" / "site")
    store = DocStore(data)
    metas = [store.meta(d["id"]) for d in res["docs"]]
    assert metas[0]["source"]["path"] == note.absolute().as_posix()
    assert metas[1]["source"]["path"] == (tmp_path / "w" / "site").absolute().as_posix() + "/"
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
    meta = _doc(data, a_res["id"])
    assert _ids(meta["path_links"]) == {"b.md": b_res["id"], "../notes/c.md": c_res["id"]}
    assert "siblings" not in meta  # no group: nothing matched by a bare name
    # published again later, a's links are found at publish time: only the dangling one warns
    _, err = _publish(a)
    assert "gone.md" in err and "b.md:" not in err and "c.md" not in err


def test_the_newest_live_document_from_that_path_wins(tmp_path):
    store = DocStore(tmp_path / "data")
    src = {"host": HOST}
    a = store.publish(text="[b](b.md)", title="A", filename="a.md", source={**src, "path": "/w/a.md"})
    old = store.publish(text="# B1", title="B1", filename="b.md", source={**src, "path": "/w/b.md"})
    new = store.publish(text="# B2", title="B2", filename="b.md", source={**src, "path": "/w/b.md"})
    assert _ids(path_links(store, store.meta(a["id"]))) == {"b.md": new["id"]}
    store.trash(new["id"])
    assert _ids(path_links(store, store.meta(a["id"]))) == {"b.md": old["id"]}


def test_another_host_or_an_unrecorded_path_never_matches(tmp_path):
    store = DocStore(tmp_path / "data")
    a = store.publish(text="[b](b.md)", title="A", filename="a.md", source={"host": HOST, "path": "/w/a.md"})
    store.publish(text="# B", title="B", filename="b.md", source={"host": "elsewhere", "path": "/w/b.md"})
    store.publish(text="# B", title="B", filename="b.md", source={"host": HOST, "cwd": "/w"})
    assert path_links(store, store.meta(a["id"])) == {}
    # a document with no recorded path links to nothing by path
    old = store.publish(text="[b](b.md)", title="Old", filename="a.md", source={"host": HOST, "cwd": "/w"})
    assert path_links(store, store.meta(old["id"])) == {}


def test_a_group_sibling_wins_over_a_path_match(tmp_path):
    store = DocStore(tmp_path / "data")
    src = {"host": HOST}
    a = store.publish(text="[b](b.md)", title="A", filename="a.md", source={**src, "path": "/w/a.md"})
    by_path = store.publish(text="# B", title="B", filename="b.md", source={**src, "path": "/w/b.md"})
    grouped = store.publish(text="# B", title="B'", filename="b.md", source={**src, "path": "/x/b.md"})
    store.make_group("G", [a["id"], grouped["id"]])
    client = TestClient(mk_app(store=store, authorizer=no_auth))
    meta = client.get(f"/annals/api/docs/{a['id']}").json()
    assert meta["siblings"]["b.md"] == grouped["id"]
    assert "path_links" not in meta  # resolved by the group: not looked up by path
    assert path_links(store, store.meta(a["id"])) == {"b.md": {"id": by_path["id"]}}


def test_a_link_inside_a_folder_document_to_its_own_file_is_not_looked_up(tmp_path):
    store = DocStore(tmp_path / "data")
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.md").write_text("[own](other.md)")
    (site / "other.md").write_text("# other")
    meta = store.publish(site, source={"host": HOST, "path": site.as_posix() + "/"})
    store.publish(text="# other", title="O", filename="other.md", source={"host": HOST, "path": site.as_posix() + "/other.md"})
    assert path_links(store, meta) == {}


def test_a_dangling_link_is_never_matched_by_its_bare_name(tmp_path):
    """``../other/b.md`` was published nowhere: that ``b.md`` beside the page was is no reason
    to open it (the bare-name match is for group siblings only)."""
    store = DocStore(tmp_path / "data")
    src = {"host": HOST}
    a = store.publish(text="[mine](b.md) [theirs](../other/b.md)", title="A", filename="a.md", source={**src, "path": "/w/sub/a.md"})
    b = store.publish(text="# B", title="B", filename="b.md", source={**src, "path": "/w/sub/b.md"})
    assert _ids(path_links(store, store.meta(a["id"]))) == {"b.md": b["id"]}


def test_a_link_to_a_file_of_a_folder_document_opens_that_file(tmp_path):
    store = DocStore(tmp_path / "data")
    site = tmp_path / "site"
    (site / "sub").mkdir(parents=True)
    (site / "index.md").write_text("# home")
    (site / "sub" / "x.md").write_text("# x")
    folder = store.publish(site, source={"host": HOST, "path": "/w/site/"})
    a = store.publish(text="[x](site/sub/x.md) [home](site/index.md)", title="A", filename="a.md", source={"host": HOST, "path": "/w/a.md"})
    links = path_links(store, store.meta(a["id"]))
    assert links["site/sub/x.md"] == {"id": folder["id"], "file": "sub/x.md"}
    assert links["site/index.md"] == {"id": folder["id"]}  # its main file: the page itself


def test_a_hidden_document_is_never_named(tmp_path):
    store = DocStore(tmp_path / "data")
    src = {"host": HOST}
    a = store.publish(text="[b](b.md)", title="A", filename="a.md", source={**src, "path": "/w/a.md"})
    b = store.publish(text="# B", title="B", filename="b.md", source={**src, "path": "/w/b.md"})
    hiding = HidingStore(store, hide=lambda m: m["id"] == b["id"])
    assert path_links(hiding, hiding.meta(a["id"])) == {}


def test_a_symlink_is_recorded_as_named(tmp_path, monkeypatch):
    data = _env(tmp_path, monkeypatch)
    real = tmp_path / "real"
    real.mkdir()
    (real / "c.md").write_text("# C\n")
    notes = tmp_path / "w" / "notes"
    notes.mkdir(parents=True)
    (notes / "c.md").symlink_to(real / "c.md")
    (notes / "a.md").write_text("[c](c.md)\n")
    c_res, _ = _publish(notes / "c.md")
    a_res, err = _publish(notes / "a.md")
    assert "c.md" not in err
    assert _ids(_doc(data, a_res["id"])["path_links"]) == {"c.md": c_res["id"]}


def test_a_folder_reached_through_a_symlink_is_matched_by_either_name(tmp_path, monkeypatch):
    """``~/Dropbox`` is often a symlink: a file published by its absolute path (as named)
    and one published from inside it by a relative path (the shell's ``$PWD``, not the
    resolved ``getcwd()``) still link to each other."""
    data = _env(tmp_path, monkeypatch)
    real = tmp_path / "real" / "proj"
    real.mkdir(parents=True)
    (real / "b.md").write_text("# B\n")
    (real / "a.md").write_text("[b](b.md)\n")
    link = tmp_path / "Dropbox"
    link.symlink_to(tmp_path / "real")
    b_res, _ = _publish(link / "proj" / "b.md")
    monkeypatch.chdir(link / "proj")
    monkeypatch.setenv("PWD", str(link / "proj"))
    a_res, err = _publish("a.md")
    assert "b.md" not in err
    meta = _doc(data, a_res["id"])
    assert meta["source"]["path"] == f"{link}/proj/a.md"
    assert meta["source"]["real"] == f"{real.resolve()}/a.md"
    assert _ids(meta["path_links"]) == {"b.md": b_res["id"]}
    # and from the resolved side: a document recorded by its real name only
    store = DocStore(data)
    c = store.publish(text="[b](b.md)", title="C", filename="c.md", source={"host": HOST, "path": f"{real.resolve()}/c.md"})
    assert _ids(path_links(store, store.meta(c["id"]))) == {"b.md": b_res["id"]}


def test_a_relative_path_up_through_a_symlinked_folder_records_the_file_read(tmp_path, monkeypatch):
    """``cd link`` (``link -> real/deep/sub``) then ``publish ../x.md`` reads ``real/deep/x.md``:
    that is what is recorded, not the lexical ``<tmp>/x.md``."""
    from annals.tools import _with_path

    sub = tmp_path / "real" / "deep" / "sub"
    sub.mkdir(parents=True)
    (tmp_path / "real" / "deep" / "x.md").write_text("# X\n")
    link = tmp_path / "link"
    link.symlink_to(sub)
    monkeypatch.chdir(link)
    monkeypatch.setenv("PWD", str(link))
    src = _with_path({}, os.path.join("..", "x.md"))
    assert src["path"] == f"{(tmp_path / 'real' / 'deep' / 'x.md').resolve()}"
    assert "real" not in src


def test_both_names_of_a_folder_are_its_folders():
    meta = {"source": {"path": "/link/a.md", "real": "/real/a.md"}}
    assert source_dirs(meta) == ["/link", "/real"]
    assert source_dirs({"source": {"path": "/w/a.md", "real": "/w/a.md"}}) == ["/w"]


def test_a_large_folder_is_read_for_links_only_up_to_a_budget(tmp_path):
    store = DocStore(tmp_path / "data")
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.md").write_text("[b](../b.md)\n" + "x" * 2000)
    (site / "huge.md").write_text("[c](../c.md)\n" + "x" * 5000)
    folder = store.publish(site, source={"host": HOST, "path": "/w/site/"})
    b = store.publish(text="# B", title="B", filename="b.md", source={"host": HOST, "path": "/w/b.md"})
    c = store.publish(text="# C", title="C", filename="c.md", source={"host": HOST, "path": "/w/c.md"})
    meta = store.meta(folder["id"])
    assert _ids(path_links(store, meta)) == {"../b.md": b["id"], "../c.md": c["id"]}
    assert _ids(path_links(store, meta, max_bytes=3000)) == {"../b.md": b["id"]}


def _forget_sizes(store, doc_id):
    """The document as one published before sizes were recorded."""
    from annals.store import META

    rel = f"{store.doc_rel(doc_id)}/{META}"
    meta = json.loads(store.target.read_text(rel))
    meta.pop("sizes", None)
    store.target.write_text(rel, json.dumps(meta))


def test_a_folder_without_recorded_sizes_is_read_by_its_files_bytes(tmp_path):
    """#216: no recorded size is no unbounded read; the budget counts bytes, not characters."""
    store = DocStore(tmp_path / "data")
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.md").write_text("[b](../b.md)\n" + "x" * 2000)
    (site / "wide.md").write_text(
        "[c](../c.md)\n" + "é" * 1000, encoding="utf-8"
    )  # 2000 bytes
    folder = store.publish(site, source={"host": HOST, "path": "/w/site/"})
    b = store.publish(
        text="# B", title="B", filename="b.md", source={"host": HOST, "path": "/w/b.md"}
    )
    c = store.publish(
        text="# C", title="C", filename="c.md", source={"host": HOST, "path": "/w/c.md"}
    )
    _forget_sizes(store, folder["id"])
    meta = store.meta(folder["id"])
    assert "sizes" not in meta
    assert _ids(path_links(store, meta)) == {"../b.md": b["id"], "../c.md": c["id"]}
    # by characters wide.md would fit (1013 after index.md's 2013); by bytes it does not
    assert _ids(path_links(store, meta, max_bytes=3500)) == {"../b.md": b["id"]}


def test_a_file_known_by_two_names_opens_its_newest_document(tmp_path):
    """#216: published as /link/b.md (real /real/b.md), then as /real/b.md: the newer one."""
    store = DocStore(tmp_path / "data")
    src = {"host": HOST}
    a = store.publish(
        text="[b](b.md)",
        title="A",
        filename="a.md",
        source={**src, "path": "/link/a.md", "real": "/real/a.md"},
    )
    store.publish(
        text="# B1",
        title="B1",
        filename="b.md",
        source={**src, "path": "/link/b.md", "real": "/real/b.md"},
    )
    newer = store.publish(
        text="# B2", title="B2", filename="b.md", source={**src, "path": "/real/b.md"}
    )
    assert _ids(path_links(store, store.meta(a["id"]))) == {"b.md": newer["id"]}


def test_a_symlinked_file_is_found_by_its_real_name_not_its_link_name(tmp_path):
    """#216: a.md -> real/b.md was real/b.md, never real/a.md."""
    store = DocStore(tmp_path / "data")
    src = {"host": HOST}
    linked = store.publish(
        text="# B",
        title="B",
        filename="a.md",
        source={**src, "path": "/w/a.md", "real": "/w/real/b.md"},
    )
    c = store.publish(
        text="[b](b.md) [a](a.md)",
        title="C",
        filename="c.md",
        source={**src, "path": "/w/real/c.md"},
    )
    assert _ids(path_links(store, store.meta(c["id"]))) == {"b.md": linked["id"]}
    up = store.publish(
        text="[a](a.md)",
        title="Up",
        filename="up.md",
        source={**src, "path": "/w/up.md"},
    )
    assert _ids(path_links(store, store.meta(up["id"]))) == {"a.md": linked["id"]}


def test_a_link_to_a_folder_is_said_to_be_one():
    from annals.linkcheck import unresolved_links

    (up,) = unresolved_links("[up](../)", rel="s.md", files=["s.md"])
    assert "a link to a folder" in up and "publish .. too" not in up
    (here,) = unresolved_links("[here](./#top)", rel="sub/s.md", files=["sub/s.md"])
    assert "a link to a folder" in here
    for href, rel in ((".", "sub/s.md"), ("..", "a/b/s.md"), ("../", "a/b/s.md")):  # nested too
        (nested,) = unresolved_links(f"[x]({href})", rel=rel, files=[rel])
        assert "a link to a folder" in nested and "publish" not in nested, (href, nested)
    (file,) = unresolved_links("[f](missing.md)", rel="s.md", files=["s.md"])
    assert "publish it too" in file


def test_a_folder_link_spelled_with_encoded_dots_is_said_to_be_one():
    """#233: %2E%2E was decoded for the target, not for the folder check."""
    from annals.linkcheck import unresolved_links

    for href in ("%2E%2E", "%2e%2e/", "sub/%2E"):
        (msg,) = unresolved_links(f"[x]({href})", rel="sub/s.md", files=["sub/s.md"])
        assert "a link to a folder" in msg and "publish" not in msg, (href, msg)


def test_a_folder_link_with_no_trailing_slash_is_said_to_be_one_at_publish(tmp_path, monkeypatch):
    """#233: `[x](sub)` naming a real folder was told to publish `sub` too."""
    _env(tmp_path, monkeypatch)
    w = tmp_path / "w"
    (w / "sub").mkdir(parents=True)
    (w / "sub" / "c.md").write_text("# C\n")
    (w / "a.md").write_text("[the folder](sub) [gone](nowhere)\n")
    _, err = _publish(w / "a.md")
    assert "line 1 sub: a link to a folder" in err, err
    assert "if sub is not published yet" not in err
    assert "if nowhere is not published yet, publish it too" in err


def test_a_link_with_a_name_too_long_for_the_disk_still_publishes(tmp_path, monkeypatch):
    """#248 review: asking the disk whether a 300-character name is a folder raised
    `File name too long` after the document was stored."""
    _env(tmp_path, monkeypatch)
    w = tmp_path / "w"
    w.mkdir()
    long = "a" * 300 + ".md"
    (w / "a.md").write_text(f"[x]({long}) [y]({'é' * 150})\n")
    _, err = _publish(w / "a.md")
    assert f"if {long} is not published yet, publish it too" in err


def test_a_folder_beside_the_real_file_of_a_link_is_a_folder_link(tmp_path, monkeypatch):
    """#248 review: a markdown file published through a link names folders beside the file
    it links to (as link_paths reads it)."""
    _env(tmp_path, monkeypatch)
    real = tmp_path / "w" / "real.md"
    (real.parent / "sub").mkdir(parents=True)
    real.write_text("[f](sub)\n")
    other = tmp_path / "other"
    other.mkdir()
    (other / "ln.md").symlink_to(real)
    _, err = _publish(other / "ln.md")
    assert "line 1 sub: a link to a folder" in err, err


def test_an_outbox_is_not_listed_for_links(tmp_path, monkeypatch):
    """Publishing through an outbox: the pulling machine empties it, so it is not read (the
    warning stands, and says to publish the file too)."""
    _env(tmp_path, monkeypatch)
    monkeypatch.setenv("ANNALS_OUTBOX", "1")
    w = tmp_path / "w"
    w.mkdir()
    (w / "b.md").write_text("# B\n")
    (w / "a.md").write_text("[b](b.md)\n")
    _publish(w / "b.md")
    listed = []
    real_list = DocStore.list
    monkeypatch.setattr(DocStore, "list", lambda self, *a, **k: listed.append(1) or real_list(self, *a, **k))
    _, err = _publish(w / "a.md")
    assert not listed
    assert "if b.md is not published yet, publish it too" in err


def test_search_does_not_match_where_a_document_was_read(tmp_path):
    store = DocStore(tmp_path / "data")
    store.publish(text="# B", title="B", filename="b.md", source={"host": HOST, "path": "/w/zebrafolder/b.md", "real": "/r/okapifolder/b.md"})
    assert store.search("zebrafolder") == []
    assert store.search("okapifolder") == []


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


def test_clicking_a_link_to_a_file_of_a_folder_document_opens_that_file(tmp_path, serve, chromium):
    """The page puts the file in ``?f=`` (a space and a ``#`` in its name kept) and the hash after."""
    store = DocStore(tmp_path / "data")
    site = tmp_path / "site"
    (site / "sub").mkdir(parents=True)
    (site / "index.md").write_text("# Home\n")
    (site / "sub" / "my file#1.md").write_text("# Deep\n\nthe deep file\n")
    folder = store.publish(site, source={"host": HOST, "path": "/w/site/"})
    a = store.publish(text="# A\n\n[Deep](site/sub/my%20file%231.md#sec)\n", title="A", filename="a.md", source={"host": HOST, "path": "/w/a.md"})
    base = serve(store)
    page = chromium.new_page()
    try:
        page.goto(f"{base}/d/{a['id']}")
        link = page.locator("article.rendered a", has_text="Deep")
        assert link.get_attribute("href").endswith(f"/d/{folder['id']}?f=sub%2Fmy%20file%231.md#sec")
        link.click()
        page.get_by_text("the deep file").wait_for()
    finally:
        page.close()
