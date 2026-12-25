"""On a room's own page too, a tag that would not close a document is refused."""

import pytest
from fastapi.testclient import TestClient

from annals.api import mk_api
from annals.catalog import mk_catalog
from annals.sources import PUBLISHED, mk_key
from annals.store import DocStore


@pytest.fixture
def room(tmp_path):
    store = DocStore(tmp_path / "room")
    store.mark_room()
    return store


def page(store, **more):
    return store.publish(title="Plan", text="words", **more)["id"]


@pytest.mark.parametrize("tag", ["private", "Private", "private.", "x, private"])
def test_the_page_refuses_private_in_a_room_and_names_what_withdraws(room, tag):
    ref = page(room, tags=["draft"])
    client, key = TestClient(mk_api(store=room)), mk_key(PUBLISHED, ref)
    answer = client.patch(f"/items/{key}", json={"tags": ["draft", tag]})
    assert answer.status_code == 422
    assert f"annals trash {ref}" in answer.json()["detail"]
    ops = [{"key": key, "add": [tag]}, {"key": key, "add": ["final"]}]
    out = client.post("/bulk/tags", json={"ops": ops}).json()
    assert [r["key"] for r in out["refused"]] == [key]
    assert f"annals trash {ref}" in out["refused"][0]["why"]
    assert client.get(f"/items/{key}").json()["tags"] == ["draft", "final"]


def test_a_document_of_a_room_that_has_the_tag_can_still_be_edited(room):
    ref = page(room, tags=["private"])
    catalog, key = mk_catalog(room), mk_key(PUBLISHED, ref)
    assert catalog.set_tags(key, ["private", "x"])["tags"] == ["private", "x"]
    assert catalog.edit_tags(key, add=["Private", "y"])["added"] == ["y"]
    assert catalog.edit_tags(key, remove=["private"])["tags"] == ["x", "y"]
    with pytest.raises(ValueError, match="annals trash"):
        catalog.edit_tags(key, add=["private"])


def test_elsewhere_private_is_a_tag_like_before(tmp_path):
    store = DocStore(tmp_path / "data")
    key = mk_key(PUBLISHED, page(store))
    client = TestClient(mk_api(store=store))
    assert client.patch(f"/items/{key}", json={"tags": ["private"]}).status_code == 200
    out = client.post("/bulk/tags", json={"ops": [{"key": key, "add": ["Private "]}]})
    assert not out.json()["refused"]
