"""A published folder's own files named ``meta.json``: files like any other, but at the top."""

import io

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
        assert places("copy", doc, "--to", "club") == (0, "")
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
