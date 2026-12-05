"""Each reader's page preferences (:mod:`annals.prefs`), through the API.

The owner reads on a phone, a tablet and a desktop, and on an iPhone the home-screen app
and Safari keep separate browser storage, so a setting kept only in the browser would have
to be made four times (2026-12-03). The page owns what a section means; the server keeps it
per reader and refuses only what no section could be.
"""

import pytest
from fastapi.testclient import TestClient

from annals import prefs as P
from annals.api import mk_api, mk_app
from annals.auth import no_auth
from annals.store import DocStore

BAR = {"order": ["listen", "links", "file"]}


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


def _client(store, who="me@example.com", **kw):
    return TestClient(mk_api(store=store, reader=lambda request: who, **kw))


def test_a_section_is_kept_per_reader_and_follows_them(store):
    me, you = _client(store), _client(store, who="you@example.com")
    assert me.get("/prefs").json() == {}
    assert me.put("/prefs/bar", json=BAR).json() == {"bar": BAR}
    assert _client(store).get("/prefs").json() == {"bar": BAR}  # another device, same reader
    assert you.get("/prefs").json() == {}


def test_reset_forgets_the_section_so_the_defaults_apply(store):
    me = _client(store)
    me.put("/prefs/bar", json=BAR)
    assert me.delete("/prefs/bar").json() == {}
    assert me.delete("/prefs/bar").json() == {}  # forgetting twice is not an error


@pytest.mark.parametrize(
    "section, body",
    [
        ("Bar", BAR),  # not a slug
        ("bar", ["listen"]),  # not an object
        ("bar", {"order": ["x" * 40] * 120}),  # too big
    ],
)
def test_what_no_section_could_be_is_refused(store, section, body):
    r = _client(store).put(f"/prefs/{section}", json=body)
    assert r.status_code == 422
    assert _client(store).get("/prefs").json() == {}


def test_the_number_of_sections_is_bounded(store):
    me = _client(store)
    for i in range(P.MAX_SECTIONS):
        assert me.put(f"/prefs/s{i}", json={}).status_code == 200
    assert me.put("/prefs/one-more", json={}).status_code == 422
    assert me.put("/prefs/s0", json={"a": 1}).status_code == 200  # replacing is fine


@pytest.mark.parametrize("off", [None, False])
def test_without_a_prefs_store_the_routes_are_404(store, off):
    c = _client(store, prefs=off)
    assert c.get("/prefs").status_code == 404
    assert c.put("/prefs/bar", json=BAR).status_code == 404


def test_a_room_keeps_no_preferences(store):
    with pytest.raises(ValueError, match="prefs"):
        mk_api(store=store, room=True, prefs=P.for_reader(store.target.root))
    assert TestClient(mk_api(store=store, room=True)).get("/prefs").status_code == 404


def test_the_standalone_reader_is_the_gates_user(store):
    c = TestClient(mk_app(store=store, authorizer=no_auth))
    assert c.put("/annals/api/prefs/bar", json=BAR).status_code == 200
    assert (store.target.root / P.FOLDER / "owner.json").exists()


def test_a_write_from_another_site_is_refused(store):
    r = _client(store).put(
        "/prefs/bar", json=BAR, headers={"Origin": "https://elsewhere.example"}
    )
    assert r.status_code == 403


def test_the_page_is_told_whether_settings_are_kept(store):
    assert _client(store).get("/sources").json()["prefs"] is True
    assert _client(store, prefs=None).get("/sources").json()["prefs"] is False
    assert TestClient(mk_api(store=store, room=True)).get("/sources").json()["prefs"] is False
