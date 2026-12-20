"""Which documents each reader opened (:mod:`annals.opened`), so the list marks the unread ones (#196).

Opening a document's page records it per reader; the list then marks, and can filter, what
they have not opened since it was published or changed. Documents published before their
first open count as read, so turning this on does not mark every old report unread.
"""

import pytest
from fastapi.testclient import TestClient

from annals import opened as O
from annals.api import mk_api, mk_app
from annals.auth import no_auth
from annals.store import DocStore

T0, T1, T2 = (
    "2026-12-20T10:00:00+00:00",
    "2026-12-20T11:00:00+00:00",
    "2026-12-20T12:00:00+00:00",
)


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


def _client(store, who="me@example.com", **kw):
    return TestClient(mk_api(store=store, reader=lambda request: who, **kw))


def test_an_open_is_recorded_per_reader_and_counted(store):
    doc = store.publish(text="# A", title="A", filename="a.md")
    me, you = _client(store), _client(store, who="you@example.com")
    assert me.get("/opened").json() == {
        "since": None,
        "docs": {},
        "states": list(O.STATES),
    }
    first = me.post(f"/opened/{doc['id']}").json()
    assert first["n"] == 1 and first["first"] == first["last"]
    assert me.post(f"/opened/{doc['id']}").json()["n"] == 2
    got = _client(store).get("/opened").json()  # another device, same reader
    assert got["docs"][doc["id"]]["n"] == 2 and got["since"] == first["first"]
    assert you.get("/opened").json()["docs"] == {}


def test_a_version_counts_for_its_document(store, tmp_path):
    doc = store.publish(text="# A1", title="A", filename="a.md")
    store.publish(text="# A2", title="A", filename="a.md", replace=doc["id"])
    me = _client(store)
    assert me.post(f"/opened/{doc['id']}@1").status_code == 200
    assert list(me.get("/opened").json()["docs"]) == [doc["id"]]


def test_an_unknown_document_is_404_and_nothing_is_kept(store):
    me = _client(store)
    assert me.post("/opened/20261220-100000-nope-0000").status_code == 404
    assert me.get("/opened").json()["docs"] == {}


@pytest.mark.parametrize("off", [None, False])
def test_without_a_store_the_routes_are_404_and_the_page_is_told(store, off):
    c = _client(store, opened=off)
    assert c.get("/opened").status_code == 404
    assert c.get("/sources").json()["opened"] is False
    assert _client(store).get("/sources").json()["opened"] is True


def test_a_room_records_no_opens(store):
    with pytest.raises(ValueError, match="opened"):
        mk_api(store=store, room=True, opened=O.for_reader(store.target.root))
    room = TestClient(mk_api(store=store, room=True))
    assert room.get("/opened").status_code == 404
    assert room.get("/sources").json()["opened"] is False


def test_a_record_from_another_site_is_refused(store):
    doc = store.publish(text="# A", title="A", filename="a.md")
    r = _client(store).post(
        f"/opened/{doc['id']}", headers={"Origin": "https://elsewhere.example"}
    )
    assert r.status_code == 403


def test_the_standalone_reader_is_the_gates_user(store):
    doc = store.publish(text="# A", title="A", filename="a.md")
    c = TestClient(mk_app(store=store, authorizer=no_auth))
    assert c.post(f"/annals/api/opened/{doc['id']}").status_code == 200
    assert (store.target.root / O.FOLDER / "owner.json").exists()


@pytest.mark.parametrize(
    "meta, record, since, state",
    [
        (
            {"created": T1},
            None,
            None,
            O.READ,
        ),  # nothing recorded yet: nothing is unread
        (
            {"created": T1},
            None,
            T0,
            O.UNREAD,
        ),  # published after the first open, never opened
        ({"created": T0}, None, T1, O.READ),  # published before it
        ({"created": T0}, {"first": T1, "last": T1}, T1, O.READ),
        (
            {"created": T0, "updated": T2},
            {"first": T1, "last": T1},
            T1,
            O.UPDATED,
        ),  # a new version since
        ({"created": T0, "updated": T1}, {"first": T1, "last": T2}, T1, O.READ),
    ],
)
def test_read_state(meta, record, since, state):
    assert O.read_state(meta, record, since=since) == state


def test_since_is_the_first_open_and_bad_entries_are_ignored():
    assert O.since({}) is None
    assert (
        O.since(
            {"a": {"first": T1, "last": T2}, "b": {"first": T0, "last": T0}, "c": 3}
        )
        == T0
    )
