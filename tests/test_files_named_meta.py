"""A published folder's own files named ``meta.json``: files like any other, but at the top."""

import io

import pytest
from fastapi.testclient import TestClient

from annals.__main__ import run
from annals.api import mk_app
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
            try:
                doc = store.publish(*sources, title="All", **more)
            except ValueError:  # refused: it holds versions at the top
                continue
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


def test_a_room_lists_no_file_of_that_name(store, tmp_path, monkeypatch):
    for name in ("ANNALS_TARGET", "ANNALS_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "cfg" / "config.toml"))
    here, there = str(tmp_path / "data"), str(tmp_path / "room")
    data = '{"rows": 3, "source": "a survey"}'
    doc = store.publish(folder(tmp_path, a_md="# A", data__meta_json=data), title="A")["id"]
    store.publish(folder(tmp_path, a_md="# A2"), title="A", replace=doc)
    for argv in (
        ["configure", "--target", here, "--base-url", "https://a.example/annals"],
        ["configure", "--to", "club", "--target", there, "--base-url", "https://a.example/club", "--room"],  # fmt: skip
        ["copy", doc, "--to", "club"],
    ):
        assert run(argv, out=io.StringIO(), err=io.StringIO()) == 0
    room = DocStore(there)
    for ref in (doc, f"{doc}@1"):
        assert store.meta(ref)["files"] == ["a.md", "data/meta.json"]
        got = room.meta(ref)
        assert got["files"] == ["a.md"] and list(got["sizes"]) == ["a.md"]
        app = TestClient(mk_app(store=room, authorizer=no_auth))
        assert app.get(f"/annals/api/raw/{ref}/data/meta.json").status_code == 404


def test_a_folder_that_holds_nothing_else_is_no_document(store, tmp_path):
    with pytest.raises(ValueError, match="nothing to publish"):
        store.publish(folder(tmp_path, data__meta_json="[1]"), title="D")


def test_a_file_of_that_name_alone_is_refused_with_the_reason(store, tmp_path):
    only = folder(tmp_path, meta_json="{}")
    for source in (only, only / "meta.json"):
        with pytest.raises(ValueError, match="nothing to publish: .*another name"):
            store.publish(source, title="M")
