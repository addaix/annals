"""A published folder's own files named ``meta.json``: files like any other, but at the top."""

import io
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from annals.__main__ import run
from annals.api import mk_api, mk_app
from annals.auth import no_auth
from annals.share import Shares, make_share
from annals.store import DocStore


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


def folder(tmp_path, **files):
    root = tmp_path / "site"
    for name, text in files.items():
        path = root / name.replace("__", "/").replace("_", ".")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_a_page_finds_its_data_in_a_file_of_that_name(store, tmp_path):
    page = "<p>x</p><script>fetch('data/meta.json')</script>"
    doc = store.publish(folder(tmp_path, index_html=page, data__meta_json='{"rows": 3}'), title="S")  # fmt: skip
    assert doc["main"] == "index.html" and "data/meta.json" in doc["files"]
    assert doc["sizes"]["data/meta.json"] == 11
    app = mk_app(store=store, authorizer=no_auth)
    here = TestClient(app).get(f"/annals/api/raw/{doc['id']}/data/meta.json")
    assert here.status_code == 200 and here.json() == {"rows": 3}
    token = make_share(Shares(store), doc["id"])["token"]
    shared = TestClient(app).get(f"/annals/shared/{token}/raw/{doc['id']}/data/meta.json")  # fmt: skip
    assert shared.status_code == 200 and shared.json() == {"rows": 3}


def test_the_documents_own_record_is_no_file_of_it(store, tmp_path):
    doc = store.publish(folder(tmp_path, a_md="# A", meta_json='{"title": "T"}'), title="A")  # fmt: skip
    assert doc["files"] == ["a.md"]
    client = TestClient(mk_app(store=store, authorizer=no_auth))
    assert client.get(f"/annals/api/raw/{doc['id']}/meta.json").status_code == 404
    again = store.publish(folder(tmp_path, a_md="# B"), title="A", replace=doc["id"])
    assert again["files"] == ["a.md"]


def test_one_beside_the_main_file_does_not_change_what_a_document_is(store, tmp_path):
    talk = folder(tmp_path, talk_mp3="x", made__meta_json="{}")
    doc = store.publish(talk, title="Talk")
    assert (doc["main"], doc["kind"]) == ("talk.mp3", "audio")
    assert doc["files"] == ["made/meta.json", "talk.mp3"]


SAID = {"host": "h-1", "cwd": "/w/x", "session": "s-1"}


def answers(store, doc):
    """What the owner's page and a share of ``doc`` answer for each of its files, in one text."""
    app = TestClient(mk_app(store=store, authorizer=no_auth))
    token = make_share(Shares(store), doc["id"])["token"]
    got = [app.get(f"/annals/{at}/{doc['id']}/{f}") for f in doc["files"] for at in ("api/raw", f"shared/{token}/raw")]  # fmt: skip
    return " ".join(r.text for r in got)


def test_a_record_of_another_document_is_never_one_of_the_files(store, tmp_path):
    theirs = DocStore(tmp_path / "theirs")
    one = theirs.publish(text="# One", title="One", source=SAID)["id"]
    theirs.publish(text="# One again", replace=one, source=SAID)
    two = theirs.publish(text="# Two", title="Two", source=SAID)["id"]
    docs = tmp_path / "theirs" / "docs"
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / "a.md").write_text("# A")
    (linked / "one").symlink_to(docs / one)
    for sources in ([docs], [docs.parent], [docs / one, docs / two], [linked]):
        for more in ({}, {"exclude": ()}):
            doc = store.publish(*sources, title="All", **more)
            assert not [f for f in doc["files"] if f.endswith("meta.json")]
            at = tmp_path / "data" / "docs" / doc["id"]
            assert [p for p in at.rglob("meta.json")] == [at / "meta.json"]
            assert "h-1" not in answers(store, doc)


@pytest.mark.parametrize(
    "text",
    [
        '{"id": "a", "title": "T", "sessions": [{"name": "s-1"}]}',
        '{"title": "T", "source": {"cwd": "/w/x"}}',
        '{"title": "T", "kind": "md", "main": "a.md"}',
        '{"id": "a", "source": {"host": "h-1"',  # cut short
    ],
)
def test_what_may_be_a_record_is_left_out(store, tmp_path, text):
    doc = store.publish(folder(tmp_path, a_md="# A", data__meta_json=text), title="A")
    assert doc["files"] == ["a.md"]


@pytest.mark.parametrize("text", ['{"id": "a", "title": "T"}', '{"source": "a survey", "rows": 3}', "[1, 2]"])  # fmt: skip
def test_data_that_is_no_record_is_kept(store, tmp_path, text):
    doc = store.publish(folder(tmp_path, a_md="# A", data__meta_json=text), title="A")
    assert doc["files"] == ["a.md", "data/meta.json"]


def test_the_record_is_the_documents_own_whatever_the_case_of_the_file(store, tmp_path):
    src = folder(tmp_path, a_md="# A")
    (src / "META.JSON").write_text('{"title": "T"}')
    doc = store.publish(src, title="A", source=SAID)
    assert "h-1" not in answers(store, doc)


@pytest.fixture
def places(store, tmp_path, monkeypatch):
    """``places(*argv)`` runs a command, with a room named ``club`` beside the annals."""
    for name in ("ANNALS_TARGET", "ANNALS_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "cfg" / "config.toml"))

    def ran(*argv):
        out, err = io.StringIO(), io.StringIO()
        return run([str(a) for a in argv], out=out, err=err), err.getvalue()

    ran("configure", "--target", tmp_path / "data", "--base-url", "https://a.example/annals")  # fmt: skip
    ran("configure", "--to", "home", "--target", tmp_path / "data", "--base-url", "https://a.example/annals")  # fmt: skip
    ran("configure", "--to", "club", "--target", tmp_path / "room", "--base-url", "https://a.example/club", "--room")  # fmt: skip
    return ran


DATA = '{"rows": 3, "source": "a survey"}'


def test_a_room_lists_no_file_of_that_name(store, places, tmp_path):
    src = folder(tmp_path, a_csv="1", b_csv="2", data__meta_json=DATA)
    doc = store.publish(src, title="A")["id"]
    store.publish(src, title="A", replace=doc)
    assert places("copy", doc, "--to", "club")[0] == 0
    room = DocStore(tmp_path / "room")
    for ref in (doc, f"{doc}@1"):
        assert "data/meta.json" in store.meta(ref)["files"]
        got = room.meta(ref)
        assert got["files"] == ["a.csv", "b.csv"] == list(got["sizes"])
        assert (got["size"], got["excerpt"]) == (2, "2 text")
        app = TestClient(mk_app(store=room, authorizer=no_auth))
        assert app.get(f"/annals/api/raw/{ref}/data/meta.json").status_code == 404
    assert [v["size"] for v in room.meta(doc)["versions"]] == [2]
    for path in (tmp_path / "room").rglob("data/meta.json"):  # there, and not shown
        assert path.read_text() == '{"rows": 3}'


@pytest.mark.parametrize("more", [[], ["--all-files"]])
def test_nor_when_it_is_published_there(places, tmp_path, more):
    src = folder(tmp_path, a_md="# A", data__meta_json=DATA)
    assert places("publish", src, "--to", "club", *more)[0] == 0
    room = DocStore(tmp_path / "room")
    (doc,) = room.list()
    room.publish(src, title="A", replace=doc["id"])
    for ref in (doc["id"], f"{doc['id']}@1"):
        assert room.meta(ref)["files"] == ["a.md"]
    assert not list((tmp_path / "room").rglob("data/meta.json"))


def test_nor_through_an_outbox(places, tmp_path):
    places("configure", "--to", "out", "--target", tmp_path / "out", "--base-url", "https://a.example/club", "--room", "--outbox")  # fmt: skip
    src = folder(tmp_path, a_md="# A", data__meta_json=DATA)
    assert places("publish", src, "--to", "out")[0] == 0
    (doc,) = DocStore(tmp_path / "out", settle=False).list()
    assert doc["files"] == ["a.md"]


def test_nor_is_one_shown_that_came_by_another_way(places, tmp_path):
    unmarked = DocStore(tmp_path / "room")
    doc = unmarked.publish(folder(tmp_path, a_md="# A", data__meta_json=DATA), title="A")["id"]  # fmt: skip
    assert "data/meta.json" in unmarked.meta(doc)["files"]
    room = TestClient(mk_api(store=unmarked, room=True))
    assert room.get(f"/docs/{doc}").json()["files"] == ["a.md"]
    assert room.get(f"/raw/{doc}/a.md").status_code == 200
    assert room.get(f"/raw/{doc}/data/meta.json").status_code == 404


@pytest.mark.parametrize("versions", [1, 2])
@pytest.mark.parametrize("read_only", [False, True])
def test_the_page_here_keeps_it_when_the_page_comes_back(store, places, tmp_path, versions, read_only):  # fmt: skip
    src = folder(tmp_path, a_csv="1", data__b_csv="2", data__meta_json=DATA)
    (src / "data").chmod(0o555 if read_only else 0o755)
    try:
        doc = store.publish(src, title="A")["id"]
        for _ in range(versions - 1):
            store.publish(src, title="A", replace=doc)
        before = store.meta(doc)
        code, said = places("copy", doc, "--to", "club")
        assert code == 0 and said.count("warning") == 1
        assert f"left out of {doc}: data/meta.json, since a room" in said
        for _ in range(1 if read_only else 2):
            assert places("copy", doc, "--source", "club", "--to", "home") == (0, "")
        for ref in (doc, f"{doc}@1")[:versions]:
            now = store.meta(ref)
            assert now["files"] == ["a.csv", "data/b.csv", "data/meta.json"]
            assert store.read_text(ref, "data/meta.json") == DATA
        assert {k: before[k] for k in ("sizes", "size", "excerpt")} == {k: store.meta(doc)[k] for k in ("sizes", "size", "excerpt")}  # fmt: skip
    finally:
        for at in tmp_path.rglob("data"):
            at.chmod(0o755)


def test_a_later_text_from_the_room_does_not_take_it(store, places, tmp_path):
    src = folder(tmp_path, a_md="# A", data__meta_json=DATA)
    doc = store.publish(src, title="A")["id"]
    places("copy", doc, "--to", "club")
    DocStore(tmp_path / "room").publish(title="A", text="# B", replace=doc)
    places("copy", doc, "--source", "club", "--to", "home")
    assert store.read_text(doc) == "# B" and "data/meta.json" not in store.meta(doc)["files"]
    assert store.read_text(f"{doc}@1", "data/meta.json") == DATA


def test_a_page_with_a_list_in_that_file_is_not_copied_to_a_room(store, places, tmp_path):  # fmt: skip
    doc = store.publish(folder(tmp_path, a_md="# A", data__meta_json="[1]"), title="A")["id"]  # fmt: skip
    code, said = places("copy", doc, "--to", "club")
    assert code != 0 and "data/meta.json to a room: it is not a json object" in said
    assert "a new page with it under another name" in said
    assert DocStore(tmp_path / "room").list() == []


def test_what_is_published_is_left_as_it_was(store, tmp_path):
    record = '{"title": "T", "kind": "md", "main": "a.md"}'
    src = folder(tmp_path, a_md="# A", meta_json=record, data__meta_json=record)
    (tmp_path / "linked").symlink_to(src)
    (src / "data").chmod(0o555)
    try:
        for at in (src, tmp_path / "linked"):
            assert store.publish(at, title="A")["files"] == ["a.md"]
    finally:
        (src / "data").chmod(0o755)
    left = sorted(str(p.relative_to(src)) for p in src.rglob("*") if p.is_file())
    assert left == ["a.md", "data/meta.json", "meta.json"]


def test_a_folder_that_holds_nothing_else_is_no_document(store, tmp_path):
    with pytest.raises(ValueError, match="nothing to publish"):
        store.publish(folder(tmp_path, data__meta_json="[1]"), title="D")


def test_a_file_of_that_name_alone_is_refused_with_the_reason(store, tmp_path):
    only = folder(tmp_path, meta_json="{}")
    for source in (only, only / "meta.json"):
        with pytest.raises(ValueError, match="nothing to publish: .*another name"):
            store.publish(source, title="M")


def test_such_a_file_is_left_out_by_the_same_rules_as_the_files_beside_it(store, places, tmp_path):  # fmt: skip
    """What keeps a file of a folder from being published keeps this one too, by each way in."""
    src = folder(tmp_path, a_md="# A", data__meta_json=DATA, data__b_csv="1")
    for at in (".hidden", "__pycache__", "drafts"):
        for name in ("meta.json", "b.csv"):
            (src / at).mkdir(exist_ok=True)
            (src / at / name).write_text(DATA)
    seen = ["a.md", "data/b.csv", "data/meta.json"]
    drafts = ["drafts/b.csv", "drafts/meta.json"]
    assert store.publish(src, title="A")["files"] == seen + drafts
    but = store.publish(src, title="A", exclude=(".*", "__pycache__", "drafts"))
    assert but["files"] == seen
    no_json = store.publish(src, title="A", exclude=(".*", "__pycache__", "*.json"))
    assert no_json["files"] == ["a.md", "data/b.csv", "drafts/b.csv"]
    code, said = places("publish", src, "--to", "home", "--title", "By command")
    assert code == 0, said
    (made,) = [d for d in store.list() if d["title"] == "By command"]
    assert made["files"] == seen + drafts
    for doc in (but, no_json, made):
        kept = {p.name for p in (tmp_path / "data" / "docs" / doc["id"]).iterdir()}
        assert not kept & {".hidden", "__pycache__"}


# A store as the release before wrote it ----------------------------------------------------

OLD = "20260301-101500-beds-2e11"
OLD_LINK = "bKR5qFbwM69Kp56qW5wLHg"
OLD_RECORD = {
    "id": OLD,
    "title": "Beds",
    "kind": "md",
    "main": "beds.md",
    "files": ["beds.md", "data/beds.csv"],
    "tags": [],
    "source": {},
    "created": "2026-03-01T10:15:00+00:00",
    "size": 10,
    "sizes": {"beds.md": 6, "data/beds.csv": 4},
    "excerpt": "",
}
OLD_ENTRY = {
    "n": 1,
    "title": "Beds",
    "kind": "md",
    "size": 10,
    "created": "2026-03-01T10:15:00+00:00",
    "from_pending": None,
}
OLD_SHARE = {
    "token": OLD_LINK,
    "created": "2026-03-01T10:15:00+00:00",
    "title": "Beds",
    "root": {"kind": "doc", "id": OLD},
    "docs": {OLD: ["beds.md", "data/beds.csv"]},
    "allow_private": False,
    "expires": None,
    "password": None,
    "revoked": None,
}


@pytest.fixture
def old(tmp_path):
    """That store: a page with two versions and a link to it. The file is in its folder, and
    its record does not name it."""
    page = tmp_path / "data" / "docs" / OLD
    now = {**OLD_RECORD, "version": 2, "versions": [OLD_ENTRY]}
    for at, record in ((page, now), (page / ".versions" / "1", OLD_RECORD)):
        (at / "data").mkdir(parents=True)
        (at / "beds.md").write_text("# Beds")
        (at / "data" / "beds.csv").write_text("a,1\n")
        (at / "data" / "meta.json").write_text(DATA)
        (at / "meta.json").write_text(json.dumps(record, indent=1))
    shares = tmp_path / "data" / "shares"
    shares.mkdir()
    (shares / f"{OLD_LINK}.json").write_text(json.dumps(OLD_SHARE, indent=1))
    return DocStore(tmp_path / "data")


def statuses(store, name):
    """What the page, its first version and the link to it answer for the file ``name``."""
    app = TestClient(mk_app(store=store, authorizer=no_auth))
    paths = (f"api/raw/{OLD}", f"api/raw/{OLD}@1", f"shared/{OLD_LINK}/raw/{OLD}")
    return [app.get(f"/annals/{at}/{name}").status_code for at in paths]


def test_a_page_published_before_does_not_start_to_show_one(old, places):
    def unchanged():
        assert statuses(old, "data/beds.csv") == [200, 200, 200]
        assert statuses(old, "data/meta.json") == [404, 404, 404]
        for ref in (OLD, f"{OLD}@1"):
            assert old.meta(ref)["files"] == ["beds.md", "data/beds.csv"]

    unchanged()
    old.trash(OLD)
    old.restore(OLD)
    unchanged()
    assert places("copy", OLD, "--to", "club") == (0, "")
    assert places("copy", OLD, "--source", "club", "--to", "home") == (0, "")
    unchanged()


def test_nor_does_its_link_when_the_page_is_published_again(old, tmp_path):
    src = folder(tmp_path, beds_md="# Beds", data__beds_csv="a,1", data__meta_json=DATA)
    old.publish(src, title="Beds", replace=OLD)
    assert statuses(old, "data/meta.json") == [200, 404, 404]


def test_nor_when_it_is_renamed_tagged_or_highlighted(old, places):
    assert places("rename", OLD, "Beds, again") == (0, "")
    assert places("tag", OLD, "garden") == (0, "")
    assert places("highlight-add", OLD, "Beds", "--reader", "me@example.org")[0] == 0
    assert old.meta(OLD)["title"] == "Beds, again"
    assert statuses(old, "data/meta.json") == [404, 404, 404]
    for ref in (OLD, f"{OLD}@1"):
        assert old.meta(ref)["files"] == ["beds.md", "data/beds.csv"]


# What is said of one that is left out --------------------------------------------------------


@pytest.mark.parametrize("text", ['{"id": "a", "files": []}', "{not json"])
def test_publishing_names_one_that_it_leaves_out(store, places, tmp_path, text):
    src = folder(tmp_path, a_md="# A", data__meta_json=text, more__data__meta_json=DATA)
    code, said = places("publish", src)
    assert code == 0 and "left out: data/meta.json, since it reads like the record" in said
    (doc,) = store.list()
    assert doc["files"] == ["a.md", "more/data/meta.json"]
    record = tmp_path / "data" / "docs" / doc["id"] / "meta.json"
    assert "left_out" not in json.loads(record.read_text())
    code, said = places("publish", src, "--replace", doc["id"])
    assert code == 0 and "left out: data/meta.json" in said


def test_publishing_says_nothing_when_all_of_it_is_there(places, tmp_path):
    src = folder(tmp_path, a_md="# A", data__meta_json=DATA, meta_json="{}")
    (src / ".git").mkdir()
    (src / ".git" / "meta.json").write_text("{not json")
    assert places("publish", src) == (0, "")


def test_a_room_says_which_it_does_not_show(store, places, tmp_path):
    src = folder(tmp_path, a_md="# A", data__meta_json=DATA)
    why = "data/meta.json, since a room shows no file named meta.json"
    code, said = places("publish", src, "--to", "club")
    assert code == 0 and f"left out: {why}" in said
    doc = store.publish(src, title="A")["id"]
    plain = store.publish(text="# B", title="B")["id"]
    code, said = places("copy", doc, plain, "--to", "club")
    assert code == 0 and f"left out of {doc}: {why}" in said and plain not in said


@pytest.mark.parametrize("through", ["publish", "outbox", "pattern"])
@pytest.mark.parametrize("what", ["folder", "link", "dangling"])
def test_a_room_takes_nothing_of_that_name_whatever_it_is(places, tmp_path, what, through):  # fmt: skip
    src = folder(tmp_path, a_md="# A", data__b_csv="1")
    elsewhere = tmp_path / "elsewhere"
    named = elsewhere if what == "link" else src / "data" / "meta.json"
    if what != "dangling":
        (named / "deep").mkdir(parents=True)
        (named / "deep" / "x.csv").write_text("2")
        (named / "more.md").write_text("# More")
    if what != "folder":
        (src / "data" / "meta.json").symlink_to(elsewhere)
    if through == "pattern":
        doc = DocStore(tmp_path / "other").publish(src, title="A", exclude=("meta.json",))
        assert doc["files"] == ["a.md", "data/b.csv"]
        return
    if through == "outbox":
        places("configure", "--to", "club", "--outbox")
    assert places("publish", src, "--to", "club")[0] == 0
    (kept,) = (tmp_path / "room" / "docs").iterdir()
    files = {str(p.relative_to(kept)) for p in kept.rglob("*") if p.is_file()}
    assert files == {"a.md", "data/b.csv", "meta.json"}


def test_a_name_that_is_told_holds_no_key_and_stays_in_its_line(places, tmp_path):
    src = folder(tmp_path, a_md="# A")
    key = "ghp_" + "a1B2c3D4e5F6" * 3
    for name in (key, "one\nannals: warning: two\x1b[31m"):
        (src / name).mkdir()
        (src / name / "meta.json").write_text("{not json")
    code, said = places("publish", src)
    assert code == 0 and "left out: " in said and key not in said
    assert "\nannals: warning: two" not in said and "\x1b" not in said


@pytest.mark.skipif(sys.platform != "linux", reason="other disks take no such name")
def test_a_name_that_is_no_utf_8_stops_nothing(store, places, tmp_path):
    src = folder(tmp_path, a_md="# A")
    odd = Path(os.fsdecode(os.fsencode(src) + b"/caf\xe9"))
    try:
        odd.mkdir()
    except OSError:
        pytest.skip("this disk takes names in UTF-8 only")
    (odd / "meta.json").write_text("{not json")
    code, said = places("publish", src)
    assert code == 0 and "left out: caf?/meta.json" in said
    (odd / "meta.json").write_text(DATA)
    for argv in (("publish", src), ("copy", store.publish(src, title="B")["id"])):
        code, said = places(*argv, "--to", "club")
        assert code == 0 and "caf?/meta.json, since a room" in said, argv
    (odd / "meta.json").write_text("[1]")
    code, said = places("copy", store.publish(src, title="C")["id"], "--to", "club")
    assert code == 1 and "refusing to copy caf?/meta.json" in said


def test_a_refusal_holds_no_key_and_stays_in_its_line(store, places, tmp_path):
    key = "ghp_" + "a1B2c3D4e5F6" * 3
    for name in (key, "one\ntwo\x1b[31m"):
        src = tmp_path / "pages" / str(len(name))
        (src / name).mkdir(parents=True)
        (src / "a.md").write_text("# A")
        (src / name / "meta.json").write_text("[1]")
        doc = store.publish(src, title="A")["id"]
        code, said = places("copy", doc, "--to", "club", "--allow-keys")
        assert code == 1 and "refusing to copy" in said
        assert key not in said and "\ntwo" not in said and "\x1b" not in said


def test_what_a_pattern_or_its_place_leaves_out_is_neither_read_nor_named(store, places, tmp_path, monkeypatch):  # fmt: skip
    src = folder(tmp_path, a_md="# A", data__meta_json=DATA, meta_json="{}")
    code, said = places("publish", src, "--to", "club")
    assert code == 0 and said.count("meta.json,") == 1 and "data/meta.json," in said
    read = type(src).read_text

    def refused(path, *args, **kw):
        if path.parent.parent == src or path.parent == src and path.name == "meta.json":
            raise PermissionError(13, "Permission denied", str(path))
        return read(path, *args, **kw)

    monkeypatch.setattr(type(src), "read_text", refused)
    for exclude in (["*.json"], ["*.json", "meta.json"]):
        doc = store.publish(src, title="A", exclude=exclude)
        assert doc["files"] == ["a.md"] and "left_out" not in doc
    assert store.publish(src, title="A", exclude=["meta.json"])["left_out"] == ["data/meta.json"]  # fmt: skip


def test_a_name_is_told_once_and_only_when_no_file_has_that_place(store, tmp_path):
    for name, text in (("p", "{not json"), ("q", DATA)):
        (tmp_path / name / "x" / "data").mkdir(parents=True)
        (tmp_path / name / "x" / "a.md").write_text("# A")
        (tmp_path / name / "x" / "data" / "meta.json").write_text(text)
    left, there = tmp_path / "p" / "x", tmp_path / "q" / "x"
    assert store.publish(left, left, title="A")["left_out"] == ["x/data/meta.json"]
    both = store.publish(left, there, title="B")
    assert "x/data/meta.json" in both["files"] and "left_out" not in both


def test_each_is_told_by_its_own_reason(places, tmp_path):
    src = folder(tmp_path, a_md="# A", data__meta_json=DATA)
    (src / "META").mkdir()
    (src / "META" / "Meta.json").write_text("{not json")
    code, said = places("publish", src, "--to", "club")
    assert code == 0 and "data/meta.json, since a room shows no file" in said
    assert "META/Meta.json, since it reads like the record" in said


def test_only_what_is_left_out_is_told_and_of_which_page(store, places, tmp_path):
    src = folder(tmp_path, a_md="# A", data__meta_json=DATA)
    (tmp_path / "b.md").write_text("# B")
    code, said = places("publish", src, tmp_path / "b.md", "--to", "club")
    (doc,) = [m for m in DocStore(tmp_path / "room").list() if m["title"] != "B"]
    assert code == 0 and f"left out of {doc['id']}: data/meta.json" in said
    own = store.publish(src, title="A")["id"]
    places("configure", "--to", "far", "--target", tmp_path / "far", "--base-url", "https://a.example/far")  # fmt: skip
    code, said = places("copy", own, "--to", "far")
    assert code == 0 and "left out" not in said  # no room: it is there
    waiting = DocStore(store.target.root, settle=False)
    src.joinpath("data", "meta.json").write_text("{not json")
    assert waiting.publish(src, replace=own)["left_out"] == ["data/meta.json"]


def test_one_in_each_of_two_folders_is_named_by_its_place(store, tmp_path):
    for name in ("one", "two"):
        (tmp_path / name / "data").mkdir(parents=True)
        (tmp_path / name / "a.md").write_text("# A")
        (tmp_path / name / "data" / "meta.json").write_text("{not json")
    doc = store.publish(tmp_path / "one", tmp_path / "two", title="Both")
    assert doc["left_out"] == ["one/data/meta.json", "two/data/meta.json"]
    assert "left_out" not in store.meta(doc["id"])


def test_one_that_cannot_be_read_stops_the_publish_as_any_file_does(store, tmp_path, monkeypatch):  # fmt: skip
    src = folder(tmp_path, a_md="# A", data__meta_json=DATA)
    read = type(src).read_text

    def refused(path, *args, **kw):
        if path == src / "data" / "meta.json":
            raise PermissionError(13, "Permission denied", str(path))
        return read(path, *args, **kw)

    monkeypatch.setattr(type(src), "read_text", refused)
    with pytest.raises(OSError, match="Permission denied"):
        store.publish(src, title="A")
    assert store.list() == []


def test_no_pattern_to_leave_out_is_said_with_none_too(store, tmp_path):
    src = folder(tmp_path, a_md="# A")
    (src / ".notes").write_text("n")
    for nothing in (None, ()):
        assert store.publish(src, title="A", exclude=nothing)["files"] == [".notes", "a.md"]
