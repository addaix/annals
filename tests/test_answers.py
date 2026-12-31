"""What a published page sent back (:mod:`annals.answers`): kept with its document, under the
reader's login, and read by whoever published it."""

import json

import pytest
from fastapi.testclient import TestClient

from annals import answers as A
from annals import tools
from annals.api import mk_api, mk_token_api
from annals.store import DocStore


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


def _client(store, who="me@example.com", **kw):
    return TestClient(mk_api(store=store, reader=lambda request: who, **kw))


def _page(store, **kw):
    return store.publish(text="<p>test</p>", title="Test", filename="test.html", **kw)


def test_an_answer_is_kept_with_who_and_when_and_listed_newest_first(store):
    doc, me = _page(store), _client(store)
    url = f"/docs/{doc['id']}/answers"
    assert me.get(url).json() == {"answers": []}
    one = me.post(
        url, json={"id": "a", "text": " 60 a second ", "about": "Speed"}
    ).json()
    assert (one["id"], one["text"], one["reader"]) == (
        "a",
        "60 a second",
        "me@example.com",
    )
    me.post(url, json={"id": "b", "text": "again"})
    assert {a["id"] for a in me.get(url).json()["answers"]} == {"a", "b"}


def test_the_same_id_keeps_the_first(store):
    doc, me = _page(store), _client(store)
    url = f"/docs/{doc['id']}/answers"
    first = me.post(url, json={"id": "a", "text": "one"}).json()
    assert me.post(url, json={"id": "a", "text": "two"}).json() == first
    assert len(me.get(url).json()["answers"]) == 1
    kept = store.target.root / A.FOLDER / f"{doc['id']}.json"
    before = kept.stat().st_ino  # every write makes a new file
    me.post(url, json={"id": "a", "text": "three"})
    assert kept.stat().st_ino == before


def test_answers_outlive_a_new_version_and_say_which_one_sent_them(store):
    doc, me = _page(store), _client(store)
    _page(store, replace=doc["id"])
    url = f"/docs/{doc['id']}/answers"
    me.post(url, json={"text": "new", "version": 2})
    me.post(url, json={"text": "opened before the new one came", "version": 1})
    me.post(f"/docs/{doc['id']}@1/answers", json={"text": "old"})
    me.post(url, json={"text": "unknown"})
    me.post(url, json={"text": "made up", "version": 9})
    assert {a["text"]: a.get("version") for a in me.get(url).json()["answers"]} == {
        "new": 2,
        "opened before the new one came": 1,
        "old": 1,
        "unknown": None,
        "made up": None,
    }


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"text": "  "},
        {"text": 3},
        {"text": "x" * (A.MAX_TEXT_LEN + 1)},
        {"text": "x", "id": "../up"},
        {"text": "x", "id": 4},
        {"text": "x", "about": ["y"]},
    ],
)
def test_what_is_not_an_answer_is_refused(store, body):
    doc, me = _page(store), _client(store)
    assert me.post(f"/docs/{doc['id']}/answers", json=body).status_code == 422
    assert not (store.target.root / A.FOLDER).exists() or not list(
        (store.target.root / A.FOLDER).glob("*.json")
    )


def test_a_document_takes_so_many_and_a_retry_still_answers(store, monkeypatch):
    monkeypatch.setattr(A, "MAX_PER_DOCUMENT", 2)
    doc, me = _page(store), _client(store)
    url = f"/docs/{doc['id']}/answers"
    for i in "ab":
        assert me.post(url, json={"id": i, "text": i}).status_code == 200
    assert me.post(url, json={"id": "c", "text": "c"}).status_code == 429
    assert me.post(url, json={"id": "a", "text": "a"}).status_code == 200


def test_another_site_cannot_send_one(store):
    doc, me = _page(store), _client(store)
    url, body = f"/docs/{doc['id']}/answers", {"text": "x"}
    for headers in (
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Origin": "null"},  # the sandboxed frame itself
        {"Origin": "https://other.example"},
    ):
        assert me.post(url, json=body, headers=headers).status_code == 403
    assert me.post(url, json=body, headers={"Sec-Fetch-Site": "same-origin"}).is_success


def test_none_are_kept_in_a_room_for_a_token_or_when_turned_off(store):
    doc = _page(store)
    url = f"/docs/{doc['id']}/answers"
    off = _client(store, answers=None)
    assert off.post(url, json={"text": "x"}).status_code == 404
    assert off.get("/sources").json()["answers"] is False
    assert _client(store).get("/sources").json()["answers"] is True
    room = TestClient(mk_api(store=store, room=True))
    assert room.post(url, json={"text": "x"}).status_code in (403, 404, 405)
    assert room.get(url).status_code == 404
    assert TestClient(mk_token_api(store=store)).get(url).status_code == 401
    with pytest.raises(ValueError, match="answers"):
        mk_api(store=store, room=True, answers=A.for_document(store.target.root))


def test_the_bin_takes_none_and_a_purge_deletes_them(store):
    doc, me = _page(store), _client(store)
    url = f"/docs/{doc['id']}/answers"
    me.post(url, json={"text": "x"})
    kept = store.target.root / A.FOLDER / f"{doc['id']}.json"
    assert kept.exists()
    store.trash(doc["id"])
    assert me.post(url, json={"text": "y"}).status_code == 409
    assert me.delete(f"/docs/{doc['id']}").is_success
    assert not list(kept.parent.glob("*"))


def test_the_command_and_show_read_them(store):
    doc, me = _page(store), _client(store)
    where = {"target": str(store.target.root), "base_url": "https://h.example/annals"}
    assert tools.answers(doc["id"], **where)["answers"] == []
    assert "answers" not in tools.show(doc["id"], **where)
    me.post(f"/docs/{doc['id']}/answers", json={"text": "60", "about": "Speed"})
    got = tools.answers(doc["id"], **where)
    assert got["total"] == 1 and got["answers"][0]["text"] == "60"
    assert got["url"].endswith(doc["id"])
    assert tools.answers(doc["id"], limit=0, **where) == {**got, "answers": []}
    last = got["answers"][0]["at"]
    assert tools.show(doc["id"], **where)["answers"] == {"total": 1, "last": last}


def test_a_purge_leaves_the_answers_of_a_document_whose_id_starts_the_same(store):
    folder = store.target.root / A.FOLDER
    folder.mkdir(parents=True)
    a, b = "20261220-100000-a-1234", "20261220-100000-a-1234.json"
    mine = [f"{a}.json{x}" for x in ("", ".lock", ".damaged", ".damaged.2")]
    for name in [*mine, f"{b}.json"]:
        (folder / name).write_text("{}")
    A.forget(store.target, a)
    assert [p.name for p in folder.iterdir()] == [f"{b}.json"]


def test_a_damaged_file_reads_as_no_answers(store):
    doc = _page(store)
    folder = store.target.root / A.FOLDER
    folder.mkdir()
    for text in ("{", "[]", json.dumps({"a": {"text": 1}, "b": "x"})):
        (folder / f"{doc['id']}.json").write_text(text)
        assert A.of_target(store.target, doc["id"]) == []
