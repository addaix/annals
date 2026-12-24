"""A share answers with the version of a page that it checked, also while it is replaced."""

import threading
import time

import pytest
from fastapi.testclient import TestClient

from annals import share_api
from annals.share import Shares, TagFileError, make_share, tags_through
from annals.share_api import mk_share_api
from annals.store import DocStore

SECRET = "the words of the closed version"


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


@pytest.fixture
def folder(tmp_path):
    """Writes the page and a file beside it, both saying ``word``."""
    site = tmp_path / "site"
    site.mkdir()

    def write(word):
        (site / "index.md").write_text(f"# Plan\n\n{word}\n")
        (site / "data.bin").write_bytes(word.encode() * 40_000)  # several chunks
        return site

    return write


def visitor(store, **more):
    app = mk_share_api(shares=Shares(store, **more))
    return TestClient(app, base_url="https://s.test")


PATHS = [
    "raw/{i}/index.md",
    "raw/{i}/data.bin",
    "docs/{i}",
    "d/{i}",
    "",
    "source/{i}/index.md",
    "export/{i}?format=md",
    "aggregate",
    "share.md",
]


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("asked_before", [False, True])
def test_a_page_closed_between_the_check_and_the_reading_is_not_shown(
    store, folder, monkeypatch, path, asked_before
):
    page = store.publish(folder("open"))["id"]
    token = make_share(Shares(store), page)["token"]
    client = visitor(store)
    url = f"/{token}/{path.format(i=page)}"
    if asked_before:  # an answer is kept for a moment: it is about that version alone
        assert "open" in client.get(url).text
        store.publish(folder(SECRET), replace=page, tags=["private"])
        answer = client.get(url)
    else:
        status, times = Shares.status, []

        def then_closed(self, *a, **k):
            found = status(self, *a, **k)
            if not times:
                times.append(1)
                store.publish(folder(SECRET), replace=page, tags=["private"])
            return found

        monkeypatch.setattr(Shares, "status", then_closed)
        answer = client.get(url)
        assert times
    assert answer.status_code == 404 and SECRET not in answer.text


@pytest.mark.parametrize("headers", [{}, {"Range": "bytes=10-200000"}])
def test_a_page_replaced_as_its_file_is_opened_is_not_shown(
    store, folder, monkeypatch, headers
):
    page = store.publish(folder("open"))["id"]
    token = make_share(Shares(store), page)["token"]
    raw, times = share_api.raw_response, []

    def then_closed(*a, **k):
        if not times:
            times.append(1)
            store.publish(folder(SECRET), replace=page, tags=["private"])
        return raw(*a, **k)

    monkeypatch.setattr(share_api, "raw_response", then_closed)
    answer = visitor(store).get(f"/{token}/raw/{page}/data.bin", headers=headers)
    assert times and answer.status_code == 404 and SECRET not in answer.text


def test_an_open_page_replaced_meanwhile_shows_its_new_version(store, folder, monkeypatch):
    page = store.publish(folder("first"))["id"]
    token = make_share(Shares(store), page)["token"]
    raw, times = share_api.raw_response, []

    def then_new(*a, **k):
        if not times:
            times.append(1)
            store.publish(folder("second"), replace=page)
        return raw(*a, **k)

    monkeypatch.setattr(share_api, "raw_response", then_new)
    answer = visitor(store).get(f"/{token}/raw/{page}/data.bin")
    assert answer.status_code == 200 and answer.content == b"second" * 40_000


def test_a_page_that_never_stops_changing_asks_to_come_back(store, folder, monkeypatch):
    page = store.publish(folder("open"))["id"]
    token = make_share(Shares(store), page)["token"]
    raw = share_api.raw_response

    def changes(*a, **k):
        store.publish(folder("open"), replace=page)
        return raw(*a, **k)

    monkeypatch.setattr(share_api, "raw_response", changes)
    answer = visitor(store).get(f"/{token}/raw/{page}/data.bin")
    assert answer.status_code == 503 and answer.headers["retry-after"] == "1"


def test_an_error_of_its_own_is_still_an_error(store, folder, monkeypatch):
    page = store.publish(folder("open"))["id"]
    token = make_share(Shares(store), page)["token"]

    def breaks(*a, **k):
        raise RuntimeError("the disk")

    monkeypatch.setattr(share_api, "raw_response", breaks)
    with pytest.raises(RuntimeError, match="the disk"):
        visitor(store).get(f"/{token}/raw/{page}/data.bin")


def test_a_visitor_never_reads_the_closed_version_of_a_page_open_in_turn(store):
    page = store.publish(text="# R\n\nopen", title="R")["id"]
    token = make_share(Shares(store), page)["token"]
    stop, got, codes = threading.Event(), [], set()

    def reads():
        client = visitor(store)
        while not stop.is_set():
            answer = client.get(f"/{token}/raw/{page}/document.md")
            codes.add(answer.status_code)
            got.extend([answer.text] if SECRET in answer.text else [])

    reader = threading.Thread(target=reads)
    reader.start()
    try:
        until = time.monotonic() + 4
        while time.monotonic() < until:
            store.publish(text=f"# R\n\n{SECRET}", replace=page, tags=["private"])
            store.publish(text="# R\n\nopen", replace=page, drop_tags=["private"])
    finally:
        stop.set()
        reader.join()
    assert not got and codes <= {200, 404, 503} and 200 in codes


def test_a_new_version_waits_for_the_one_that_is_going_live(store, monkeypatch):
    page = store.publish(text="# R\n\none", title="R")["id"]
    move, times = type(store.target).move, []

    def meanwhile(self, src, dst):
        move(self, src, dst)
        if dst.endswith("/old") and not times:  # the page is out of its place now
            other = DocStore(store.target.root)
            times.append(
                threading.Thread(
                    target=lambda: other.publish(text="# R\n\nthree", replace=page)
                )
            )
            times[0].start()
            time.sleep(0.2)

    failed = []
    monkeypatch.setattr(threading, "excepthook", lambda a: failed.append(a.exc_value))
    monkeypatch.setattr(type(store.target), "move", meanwhile)
    store.publish(text="# R\n\ntwo", replace=page)
    times[0].join()
    assert not failed
    assert "three" in store.read_text(page) and store.meta(page)["version"] == 3


def test_a_document_that_is_not_there_is_still_none_to_replace(store):
    with pytest.raises(KeyError, match="to replace"):
        store.publish(text="x", replace="20260101-000000-nope-ab12")


@pytest.mark.parametrize("dash", ["%2D", "%2d", "%252D"])
def test_an_encoded_id_is_removed_from_a_shared_text_as_a_plain_one(store, dash):
    other = store.publish(title="unlisted words", text="x")["id"]
    coded = other.replace("-", dash)
    text = f"[a](https://a.test/x/{coded}) {coded}"
    page = store.publish(title="p", text=text)["id"]
    token = make_share(Shares(store), page)["token"]
    client = visitor(store)
    for path in (f"raw/{page}/document.md", f"d/{page}", f"docs/{page}"):
        answer = client.get(f"/{token}/{path}")
        assert answer.status_code == 200 and "unlisted" not in answer.text
    own = store.publish(title="own", text="x")["id"]
    store.publish(text=f"# p\n\n{own.replace('-', dash)}", replace=page)
    group = store.make_group("G", [page, own])["id"]
    token = make_share(Shares(store), group)["token"]
    assert "own" in client.get(f"/{token}/raw/{page}/document.md").text


def test_a_tag_file_that_is_a_dangling_link_cannot_be_read(store, tmp_path):
    page = store.publish(title="p", text="x")["id"]
    assert tags_through(store.target) == {}
    path = store.target.root / "tags" / "tags.json"
    path.parent.mkdir(exist_ok=True)
    try:
        path.symlink_to(tmp_path / "gone.json")
    except OSError:
        pytest.skip("no links here")
    with pytest.raises(TagFileError):
        tags_through(store.target)
    with pytest.raises(TagFileError):
        make_share(Shares(store), page)
