"""Originals: a pick's files as one streamed zip, with its size known and capped up front."""

import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from annals import originals
from annals.api import mk_app
from annals.auth import no_auth
from annals.store import DocStore

API = "/annals/api"


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


@pytest.fixture
def client(store):
    return TestClient(mk_app(store=store, authorizer=no_auth), follow_redirects=False)


def _publish(store, tmp_path, name, data: bytes, title: str):
    path = tmp_path / name
    path.write_bytes(data)
    return store.publish(path, title=title)


def test_a_zip_has_one_folder_per_document_named_after_its_title(client, store, tmp_path):
    a = _publish(store, tmp_path, "talk.mp3", b"\x00audio" * 50, "The talk")
    b = _publish(store, tmp_path, "report.pdf", b"%PDF-1.4 x", "Report: Q3 / final")
    c = _publish(store, tmp_path, "other.txt", b"hello", "The talk")  # a twin title
    q = "&".join(f"doc={m['id']}" for m in (a, b, c))
    info = client.get(f"{API}/originals/info?{q}").json()
    assert info["docs"] == 3 and info["files"] == 3 and info["bytes"] == 300 + 10 + 5
    r = client.get(f"{API}/originals.zip?{q}")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"].startswith("attachment;")
    assert r.headers["x-annals-bytes"] == str(info["bytes"])
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    assert sorted(z.namelist()) == ["Report Q3 final/report.pdf", "The talk (2)/other.txt", "The talk/talk.mp3"]
    assert z.read("The talk/talk.mp3") == b"\x00audio" * 50


def test_a_pick_over_the_cap_is_refused_with_the_cap_named(client, store, tmp_path, monkeypatch):
    a = _publish(store, tmp_path, "big.bin", b"x" * 2048, "Big")
    monkeypatch.setattr(originals, "MAX_BYTES", 1024)
    for path in ("originals/info", "originals.zip"):
        r = client.get(f"{API}/{path}?doc={a['id']}")
        assert r.status_code == 413 and "1 KB" in r.json()["detail"]


def test_too_many_documents_and_no_document(client, store, tmp_path):
    ids = [_publish(store, tmp_path, f"f{i}.txt", b"x", f"D{i}")["id"] for i in range(3)]
    with pytest.raises(originals.TooBig, match="at most 2 documents"):
        originals.plan([{"id": i, "files": []} for i in ids], path_of=lambda *a: None, max_docs=2)
    assert client.get(f"{API}/originals/info").status_code == 422
    assert client.get(f"{API}/originals/info?doc=20200101-000000-gone-0000").status_code == 404


def test_a_binned_document_is_left_out(client, store, tmp_path):
    a = _publish(store, tmp_path, "a.txt", b"a", "A")
    b = _publish(store, tmp_path, "b.txt", b"b", "B")
    store.trash(b["id"])
    z = zipfile.ZipFile(io.BytesIO(client.get(f"{API}/originals.zip?doc={a['id']}&doc={b['id']}").content))
    assert z.namelist() == ["A/a.txt"]


def test_the_zip_is_streamed_in_pieces(tmp_path):
    f = tmp_path / "big.bin"
    f.write_bytes(b"y" * 100_000)
    p = originals.plan([{"id": "i", "title": "T", "files": ["big.bin"]}], path_of=lambda i, rel: tmp_path / rel)
    pieces = list(originals.stream(p, chunk=10_000))
    assert len(pieces) > 5 and max(map(len, pieces)) < 40_000  # never the whole file at once
    assert zipfile.ZipFile(io.BytesIO(b"".join(pieces))).read("T/big.bin") == b"y" * 100_000


def test_folder_names_never_collide(tmp_path):
    def doc(i, title):
        return {"id": i, "title": title, "files": ["same.txt"]}

    (tmp_path / "same.txt").write_text("x")
    titles = ["Y", "Y", "Y (2)", "Café", "Cafe\u0301", "café"]
    p = originals.plan([doc(f"d{i}", t) for i, t in enumerate(titles)], path_of=lambda i, rel: tmp_path / rel)
    names = [e.arcname for e in p.entries]
    assert len(set(n.casefold() for n in names)) == len(names) == 6
    assert names[:3] == ["Y/same.txt", "Y (2)/same.txt", "Y (2) (2)/same.txt"]


def test_a_file_gone_from_disk_is_left_out_not_fatal(client, store, tmp_path):
    a = _publish(store, tmp_path, "a.txt", b"a", "A")
    b = _publish(store, tmp_path, "b.txt", b"b", "B")
    (store.target.local_path(store.doc_rel(b["id"])) / "b.txt").unlink()
    r = client.get(f"{API}/originals.zip?doc={a['id']}&doc={b['id']}")
    assert r.status_code == 200
    assert zipfile.ZipFile(io.BytesIO(r.content)).namelist() == ["A/a.txt"]


def test_a_file_that_grew_after_the_plan_is_cut_at_the_stated_size(tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"1")
    p = originals.plan([{"id": "i", "title": "T", "files": ["a.bin"]}], path_of=lambda i, rel: tmp_path / rel)
    f.write_bytes(b"12345")
    assert zipfile.ZipFile(io.BytesIO(b"".join(originals.stream(p)))).read("T/a.bin") == b"1"


def test_invisible_characters_and_device_names_do_not_reach_a_folder_name():
    assert originals.folder_name("A\u202eB\u200b", "id") == "AB"
    assert originals.folder_name("NUL", "id") == "NUL_"
