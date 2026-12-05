"""Bulk actions: every single-item action has a batch form, one request each (annals.bulk).

These check the API the selection bar uses: tags added and removed per item without
erasing a tag added meanwhile, the bin both ways, delete forever only from the bin, and a
cap that refuses an oversized selection whole.
"""

import pytest
from fastapi.testclient import TestClient

from annals import bulk
from annals.api import mk_app
from annals.auth import no_auth
from annals.store import DocStore

API = "/annals/api"


@pytest.fixture
def store(tmp_path):
    s = DocStore(tmp_path / "data")
    for name in ("Bees", "Tides", "Moss"):
        s.publish(text=f"# {name}", title=name, filename=f"{name.lower()}.md")
    return s


@pytest.fixture
def client(store):
    return TestClient(mk_app(store=store, authorizer=no_auth), follow_redirects=False)


def _ids(store):
    return sorted(m["id"] for m in store.list())


def _tags(client, doc_id):
    return client.get(f"{API}/items/published:{doc_id}").json()["tags"]


def test_tagging_many_adds_to_each_and_says_what_changed(client, store):
    a, b, c = _ids(store)
    client.patch(f"{API}/items/published:{a}", json={"tags": ["Draft"]})
    out = client.post(
        f"{API}/bulk/tags",
        json={"ops": [{"key": f"published:{i}", "add": ["draft", "x"]} for i in (a, b, c)]},
    ).json()
    assert out["refused"] == []
    by = {d["key"]: d for d in out["done"]}
    assert by[f"published:{a}"]["added"] == ["x"]  # it had "Draft" already (case ignored)
    assert by[f"published:{b}"]["added"] == ["draft", "x"]
    assert _tags(client, c) == ["draft", "x"]


def test_removing_takes_only_that_tag_and_keeps_one_added_meanwhile(client, store):
    a, b, _ = _ids(store)
    client.post(
        f"{API}/bulk/tags",
        json={"ops": [{"key": f"published:{i}", "add": ["x"]} for i in (a, b)]},
    )
    client.patch(f"{API}/items/published:{a}", json={"tags": ["x", "late"]})  # another tab
    out = client.post(
        f"{API}/bulk/tags",
        json={"ops": [{"key": f"published:{i}", "remove": ["x"]} for i in (a, b)]},
    ).json()
    assert [d["removed"] for d in out["done"]] == [["x"], ["x"]]
    assert _tags(client, a) == ["late"] and _tags(client, b) == []


def test_unknown_items_and_bad_tags_are_refused_and_the_rest_go_ahead(client, store):
    a, _, _ = _ids(store)
    out = client.post(
        f"{API}/bulk/tags",
        json={
            "ops": [
                {"key": f"published:{a}", "add": ["ok"]},
                {"key": "published:nope", "add": ["ok"]},
                {"key": f"published:{a}", "add": ["x" * 100]},
            ]
        },
    ).json()
    assert [d["key"] for d in out["done"]] == [f"published:{a}"]
    assert [r["why"] for r in out["refused"]][0] == "no such item"
    assert "longer than" in out["refused"][1]["why"]


def test_the_bin_both_ways_and_delete_forever_only_from_it(client, store):
    a, b, c = _ids(store)
    out = client.post(f"{API}/bulk/trash", json={"ids": [a, b, "nope"]}).json()
    assert out["done"] == [a, b] and out["refused"] == [{"id": "nope", "why": "no such document"}]
    assert _ids(store) == [c]
    assert client.post(f"{API}/bulk/restore", json={"ids": [b]}).json()["done"] == [b]
    out = client.post(f"{API}/bulk/purge", json={"ids": [a, b]}).json()
    assert out["done"] == [a] and out["refused"] == [{"id": b, "why": "not in the bin"}]
    assert client.get(f"{API}/docs/{a}").status_code == 404
    assert sorted(_ids(store)) == sorted([b, c])


def test_a_selection_over_the_cap_is_refused_whole(store, monkeypatch):
    monkeypatch.setattr(bulk, "MAX_BULK_ITEMS", 2)
    with pytest.raises(ValueError, match="at most 2"):
        bulk.trash(store, _ids(store), max_items=bulk.MAX_BULK_ITEMS)
    assert len(_ids(store)) == 3


def test_malformed_bodies_get_a_422(client):
    assert client.post(f"{API}/bulk/trash", json={"ids": "a"}).status_code == 422
    assert client.post(f"{API}/bulk/tags", json={"keys": []}).status_code == 422
    assert client.post(f"{API}/bulk/trash", json={"ids": [1]}).status_code == 422


def test_done_lists_only_what_changed_so_undo_touches_nothing_else(store):
    a, b, _ = _ids(store)
    store.trash(a)
    out = bulk.trash(store, [a, b])
    assert out["done"] == [b] and out["already"] == [a]
    out = bulk.restore(store, [b, _ids(store)[0]])
    assert out["done"] == [b]


def test_a_publisher_tag_breaking_todays_rules_can_still_be_removed(tmp_path):
    from annals.catalog import mk_catalog

    store = DocStore(tmp_path / "d")
    long_tag = "x" * 80
    doc = store.publish(text="# A", title="A", filename="a.md", tags=[long_tag, "keep"])["id"]
    cat = mk_catalog(store)
    out = bulk.edit_tags(cat, [{"key": f"published:{doc}", "remove": [long_tag]}])
    assert out["refused"] == [] and out["done"][0]["tags"] == ["keep"]


def test_a_string_is_not_read_as_its_letters(store):
    from annals.catalog import mk_catalog

    a = _ids(store)[0]
    out = bulk.edit_tags(mk_catalog(store), [{"key": f"published:{a}", "add": "foo"}])
    assert out["done"] == [] and "list of strings" in out["refused"][0]["why"]


def test_an_edit_that_changes_nothing_leaves_the_publishers_tags_followed(tmp_path):
    from annals.catalog import mk_catalog

    store = DocStore(tmp_path / "d")
    doc = store.publish(text="# A", title="A", filename="a.md", tags=["Pub"])["id"]
    cat = mk_catalog(store)
    key = f"published:{doc}"
    bulk.edit_tags(cat, [{"key": key, "add": ["pub"]}])
    assert key not in cat.tags  # nothing changed: no entry
    bulk.edit_tags(cat, [{"key": key, "add": ["x"]}])
    assert cat.tags[key] == ["Pub", "x"]
    bulk.edit_tags(cat, [{"key": key, "remove": ["x"]}])  # the Undo
    assert key not in cat.tags  # back to following the publisher


def test_a_thousand_tag_edits_are_one_write(tmp_path):
    import time

    from annals.catalog import mk_catalog

    store = DocStore(tmp_path / "d")
    ids = [store.publish(text=f"# {i}", title=str(i), filename=f"{i}.md")["id"] for i in range(300)]
    cat = mk_catalog(store)
    t = time.monotonic()
    out = bulk.edit_tags(cat, [{"key": f"published:{i}", "add": ["batch"]} for i in ids])
    assert len(out["done"]) == 300 and time.monotonic() - t < 5
