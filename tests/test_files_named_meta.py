"""A published folder's own files named ``meta.json``: files like any other, but at the top."""

import pytest
from fastapi.testclient import TestClient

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


def test_a_folder_that_holds_nothing_else_is_published(store, tmp_path):
    doc = store.publish(folder(tmp_path, data__meta_json="[1]"), title="D")
    assert doc["files"] == ["data/meta.json"] == [doc["main"]]


def test_a_file_of_that_name_alone_is_refused_with_the_reason(store, tmp_path):
    only = folder(tmp_path, meta_json="{}")
    for source in (only, only / "meta.json"):
        with pytest.raises(ValueError, match="nothing to publish: .*another name"):
            store.publish(source, title="M")
