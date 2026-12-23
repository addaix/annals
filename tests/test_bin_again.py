"""A document that is binned, copied to the place again and binned again leaves it each time."""

import io
import json
import shutil

import pytest
from fastapi.testclient import TestClient

from annals.__main__ import run
from annals.api import mk_api
from annals.catalog import mk_catalog
from annals.sources import PUBLISHED, mk_key
from annals.store import DocStore


@pytest.fixture
def places(tmp_path, monkeypatch):
    monkeypatch.delenv("ANNALS_TARGET", raising=False)
    monkeypatch.delenv("ANNALS_BASE_URL", raising=False)
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "cfg" / "config.toml"))
    main, room = tmp_path / "main", tmp_path / "room"
    _run("configure", "--target", str(main), "--base-url", "https://a.test/annals")
    _run("configure", "--to", "client", "--target", str(room), "--base-url", "https://a.test/client", "--room")  # fmt: skip
    return DocStore(main), DocStore(room)


def _run(*argv):
    out, err = io.StringIO(), io.StringIO()
    assert run(list(argv), out=out, err=err) == 0, err.getvalue()
    return out.getvalue().strip()


def _publish(tmp_path, text, *more):
    page = tmp_path / "plan.md"
    page.write_text(text)
    return _run("publish", str(page), *more)


def _reader_sees(room, doc_id):
    client = TestClient(mk_api(store=room, room=True))
    return client.get(f"/raw/{doc_id}/plan.md").status_code == 200


def test_a_document_can_leave_a_room_more_than_once(places, tmp_path):
    _, room = places
    link = _publish(tmp_path, "# Plan\n\nfirst")
    doc_id = link.rsplit("/", 1)[1]
    for text in ("second", "third"):
        _run("copy", link, "--to", "client")
        assert _reader_sees(room, doc_id)
        _run("trash", doc_id, "--to", "client")
        assert not _reader_sees(room, doc_id)
        assert room.meta(doc_id)["in_trash"]
        _publish(tmp_path, f"# Plan\n\n{text}", "--replace", link)


def test_the_last_one_binned_takes_the_place_of_the_one_in_the_bin(places, tmp_path):
    _, room = places
    link = _publish(tmp_path, "# Plan\n\nfirst")
    doc_id = link.rsplit("/", 1)[1]
    _run("copy", link, "--to", "client")
    _run("trash", doc_id, "--to", "client")
    _publish(tmp_path, "# Plan\n\nsecond", "--replace", link)
    _run("copy", link, "--to", "client")
    assert "second" in room.read_text(doc_id)
    _run("trash", doc_id, "--to", "client")
    assert "second" in room.read_text(doc_id)  # what is in the bin is the last one
    assert [m["id"] for m in room.list(trash=True)] == [doc_id]
    _run("restore", doc_id, "--to", "client")
    assert _reader_sees(room, doc_id) and "second" in room.read_text(doc_id)


def test_a_document_already_in_both_places_can_be_binned(tmp_path):
    store = DocStore(tmp_path / "data")
    doc_id = store.publish(title="Plan", text="# Plan\n\nold")["id"]
    store.trash(doc_id)
    store.target.get_tree(f"trash/{doc_id}", tmp_path / "copy")
    store.target.put_tree(tmp_path / "copy", f"docs/{doc_id}")
    assert store.meta(doc_id)["in_trash"] is False
    assert store.trash(doc_id)["in_trash"]
    assert store.meta(doc_id)["in_trash"]
    assert not store.target.exists(f"docs/{doc_id}")
    store.purge(doc_id)
    with pytest.raises(KeyError):
        store.meta(doc_id)


def _in_both_places(store, tmp_path, doc_id, *, change):
    """Bin the document, then put back a copy of it that ``change`` altered."""
    store.trash(doc_id)
    copied = tmp_path / "copy"
    store.target.get_tree(f"trash/{doc_id}", copied)
    change(copied)
    store.target.put_tree(copied, f"docs/{doc_id}")


@pytest.mark.parametrize("lacks", ["an earlier version", "its page"])
def test_what_only_the_binned_copy_has_stays_in_the_bin(tmp_path, lacks):
    store = DocStore(tmp_path / "data")
    doc_id = store.publish(title="Plan", text="# Plan\n\nfirst")["id"]
    store.publish(title="Plan", text="# Plan\n\nsecond", replace=doc_id)
    main = store.meta(doc_id)["main"]
    mk_catalog(store).set_tags(mk_key(PUBLISHED, doc_id), ["private"])

    def change(copied):
        if lacks == "its page":
            (copied / main).unlink()
        else:
            shutil.rmtree(copied / ".versions")

    _in_both_places(store, tmp_path, doc_id, change=change)
    assert store.trash(doc_id)["in_trash"]
    assert store.list() == []  # it left, whatever the bin had
    (kept,) = [m["id"] for m in store.list(trash=True) if m["id"] != doc_id]
    assert "second" in store.read_text(kept) and "first" in store.read_text(f"{kept}@1")
    assert "private" in store.meta(kept)["tags"]
    store.purge(kept)
    store.purge(doc_id)
    assert store.list(trash=True) == []


def test_binning_what_is_in_the_bin_keeps_it(tmp_path):
    store = DocStore(tmp_path / "data")
    doc_id = store.publish(title="Plan", text="# Plan")["id"]
    store.trash(doc_id)
    assert store.trash(doc_id)["in_trash"]
    assert store.restore(doc_id)["in_trash"] is False


def test_an_edit_made_only_in_the_binned_copy_stays_in_the_bin(places, tmp_path):
    main, room = places
    _publish(tmp_path, "# Plan\n\nfirst")
    (doc,) = main.list()
    _run("copy", doc["id"], "--to", "client")
    _publish(
        tmp_path, "# Plan\n\nedited there", "--replace", doc["id"], "--to", "client"
    )
    _run("trash", doc["id"], "--to", "client")
    _publish(tmp_path, "# Plan\n\nedited here", "--replace", doc["id"])
    _run("copy", doc["id"], "--to", "client")
    _run("trash", doc["id"], "--to", "client")
    assert room.list() == []
    binned = {room.read_text(m["id"]) for m in room.list(trash=True)}
    assert any("edited here" in text for text in binned)
    assert any("edited there" in text for text in binned)


def test_a_binned_copy_that_cannot_be_read_now_is_left_alone(tmp_path, monkeypatch):
    store = DocStore(tmp_path / "data")
    doc_id = store.publish(title="Plan", text="# Plan")["id"]
    _in_both_places(store, tmp_path, doc_id, change=lambda copied: None)
    binned = tmp_path / "data" / "trash" / doc_id / "meta.json"
    before, read_text = binned.read_text(), type(store.target).read_text

    def cut(self, rel, *a, **kw):
        if str(rel).startswith("trash/"):
            raise RuntimeError("the connection was cut")
        return read_text(self, rel, *a, **kw)

    monkeypatch.setattr(type(store.target), "read_text", cut)
    with pytest.raises(RuntimeError):
        store.trash(doc_id)
    monkeypatch.undo()
    assert binned.read_text() == before and [m["id"] for m in store.list()] == [doc_id]
    assert store.trash(doc_id)["in_trash"] and store.list() == []


@pytest.mark.parametrize("damaged", [b"{", b"\xff\xfe", b"[]"])
def test_a_binned_copy_with_a_damaged_meta_does_not_keep_the_document_here(
    tmp_path, damaged
):
    store = DocStore(tmp_path / "data")
    doc_id = store.publish(title="Plan", text="# Plan")["id"]
    _in_both_places(store, tmp_path, doc_id, change=lambda copied: None)
    (tmp_path / "data" / "trash" / doc_id / "meta.json").write_bytes(damaged)
    assert store.trash(doc_id)["in_trash"]
    assert store.list() == [] and "# Plan" in store.read_text(doc_id)
    assert len(list((tmp_path / "data" / "trash").iterdir())) == 2


def test_a_history_that_cannot_be_read_does_not_replace_the_binned_copy(tmp_path):
    store = DocStore(tmp_path / "data")
    doc_id = store.publish(title="Plan", text="# Plan")["id"]

    def damage(copied):
        meta = json.loads((copied / "meta.json").read_text())
        (copied / "meta.json").write_text(json.dumps({**meta, "versions": [{}]}))

    _in_both_places(store, tmp_path, doc_id, change=damage)
    assert store.trash(doc_id)["in_trash"]
    assert store.list() == [] and len(store.list(trash=True)) == 2
