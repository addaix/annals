"""A share answers with the version of a page that it checked, also while it is replaced."""

import json
import subprocess
import threading
import time

import pytest
from fastapi.testclient import TestClient

from annals import share_api
from annals.api import mk_api
from annals.catalog import mk_catalog
from annals.jsonstore import JsonFileStore
from annals.share import (
    Shares,
    TagFileError,
    make_share,
    remove_unshared_ids,
    tags_through,
)
from annals.share_api import mk_share_api
from annals.sources import PUBLISHED, mk_key
from annals.store import DocStore
from annals.target import SshTarget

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


def test_an_open_page_replaced_meanwhile_shows_its_new_version(
    store, folder, monkeypatch
):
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
    with pytest.raises(
        ValueError, match="not there"
    ):  # nor written: it held the others
        mk_catalog(store).set_tags(mk_key(PUBLISHED, page), ["x"])
    assert path.is_symlink()


@pytest.mark.parametrize("what", ["link", "file"])
def test_tags_where_no_folder_is_cannot_be_read(store, tmp_path, what):
    page = store.publish(title="p", text="x")["id"]
    tags = store.target.root / "tags"
    assert not tags.exists()
    if what == "file":
        tags.write_text("x")
    else:
        try:
            tags.symlink_to(tmp_path / "gone")
        except OSError:
            pytest.skip("no links here")
    with pytest.raises(TagFileError):
        tags_through(store.target)
    with pytest.raises(TagFileError):
        make_share(Shares(store), page)


@pytest.mark.parametrize("path", PATHS)
def test_a_version_published_after_the_owner_closed_the_page_is_not_shown(
    store, folder, path
):
    page = store.publish(folder("open"))["id"]
    token = make_share(Shares(store), page)["token"]
    client = visitor(store, ttl_s=60)
    url = f"/{token}/{path.format(i=page)}"
    assert "open" in client.get(url).text  # the owner's tags were read for this
    tags = store.target.root / "tags" / "tags.json"
    tags.parent.mkdir(exist_ok=True)
    tags.write_text(json.dumps({mk_key(PUBLISHED, page): ["private"]}))
    store.publish(folder(SECRET), replace=page)
    answer = client.get(url)
    assert answer.status_code == 404 and SECRET not in answer.text


@pytest.mark.parametrize("before", ["%20", "%22", "%28", "%2520", "%252520", "?q=%22"])
@pytest.mark.parametrize("dash", ["-", "%2D", "%252D"])
def test_an_id_right_after_an_escape_is_removed_too(before, dash):
    ref = "20260101-120000-unlisted-words-90ce"
    text = f"see{before}{ref.replace('-', dash)}%22 end"
    out = remove_unshared_ids(text, lambda i: None)
    assert out == f"see{before}(not shared)%22 end"
    assert remove_unshared_ids(text, lambda i: i if i == ref else None) == text


@pytest.mark.parametrize("ref", [
    "20260101-120000-unlisted%2Dwords%2D90ce",
    "20260101-120000-unlisted-words%2D90ce",
    "%32%30260101-120000-unlisted-word%73-90ce",
])  # fmt: skip
def test_an_id_encoded_in_part_is_removed_whole(ref):
    whole = "20260101-120000-unlisted-words-90ce"
    assert remove_unshared_ids(f"a {ref} b", lambda i: None) == "a (not shared) b"
    kept = remove_unshared_ids(f"a {ref} b", lambda i: i if i == whole else None)
    assert kept == f"a {ref} b"


def test_text_with_many_nested_escapes_takes_no_time():
    text = "%" + "25" * 20_000 + " " + "%2525" * 8_000 + "%32" * 8_000
    start = time.perf_counter()
    remove_unshared_ids(text, lambda i: None)
    nested = "20260101%" + "25" * 20_000 + "2D120000-a"
    assert remove_unshared_ids(nested, lambda i: None) == "(not shared)"
    assert time.perf_counter() - start < 1


def test_a_link_that_is_locked_revoked_or_asked_for_another_page_reads_no_page(
    store, folder, monkeypatch
):
    page = store.publish(folder("open"))["id"]
    shares = Shares(store)
    locked = make_share(shares, page, password="a long pass word")["token"]
    revoked, live = make_share(shares, page)["token"], make_share(shares, page)["token"]
    shares.revoke(revoked)
    client = visitor(store)
    assert client.get(f"/{live}/docs/{page}").status_code == 200
    asked, state_of = [], Shares.state_of
    monkeypatch.setattr(
        Shares, "state_of", lambda self, ids: asked.extend(ids) or state_of(self, ids)
    )
    other = "20260101-120000-nope-90ce"
    codes = [
        client.get(f"/{t}/docs/{i}").status_code
        for t, i in ((locked, page), (revoked, page), (live, other))
    ]
    assert codes == [401, 404, 404] and not asked


def test_the_answer_to_come_back_is_private_too(store, folder, monkeypatch):
    page = store.publish(folder("open"))["id"]
    token = make_share(Shares(store), page)["token"]
    raw = share_api.raw_response

    def changes(*a, **k):
        store.publish(folder("open"), replace=page)
        return raw(*a, **k)

    monkeypatch.setattr(share_api, "raw_response", changes)
    answer = visitor(store).get(f"/{token}/raw/{page}/data.bin")
    assert answer.status_code == 503
    for name, value in share_api.PRIVATE_HEADERS.items():
        assert name in answer.headers


def test_a_dead_link_s_password_form_sends_to_the_page(store, folder):
    page = store.publish(folder(SECRET), tags=["private"])["id"]
    shares = Shares(store)
    token = make_share(shares, page, allow_private=True)["token"]
    shares.revoke(token)
    answer = visitor(store).post(f"/{token}/unlock", content=b"password=x", follow_redirects=False)  # fmt: skip
    assert answer.status_code == 303 and answer.headers["location"].endswith(
        f"/{token}/"
    )


def test_a_listing_of_links_reads_no_page_twice(store, folder, monkeypatch):
    page = store.publish(folder("open"))["id"]
    shares = Shares(store)
    make_share(shares, page)
    monkeypatch.setattr(Shares, "state_of", lambda self, ids: 1 / 0)
    assert len(shares.with_closed(shares.list())) == 1


@pytest.mark.parametrize("name", [
    "shot 20240101-120000-a.png", "shot-20240101-120000-a.png", "20240101-120000-a.png", "20240101-120000-day/a.png",
])  # fmt: skip
def test_a_page_s_own_file_named_like_an_id_is_shown(store, tmp_path, name):
    site = tmp_path / "site"
    site.mkdir()
    (site / name).parent.mkdir(exist_ok=True)
    (site / name).write_bytes(b"png")
    coded = name.replace(" ", "%20")
    other = "20240101-120000-unlisted"
    (site / "index.md").write_text(f"![a]({coded})\n\n{other} {coded}{other}\n")
    page = store.publish(site)["id"]
    token = make_share(Shares(store), page)["token"]
    client = visitor(store)
    text = client.get(f"/{token}/raw/{page}/index.md").text
    assert f"]({coded})" in text and "unlisted" not in text
    assert client.get(f"/{token}/raw/{page}/{coded}").content == b"png"
    shown = client.get(f"/{token}/d/{page}").text
    assert coded in shown and "unlisted" not in shown


@pytest.mark.parametrize("what", ["link", "file", "folder", "none"])
def test_tags_where_no_folder_is_cannot_be_read_over_ssh_either(
    tmp_path, monkeypatch, what
):
    root = tmp_path / "far"
    root.mkdir()
    if what == "link":
        (root / "tags").symlink_to(tmp_path / "gone")
    elif what == "file":
        (root / "tags").write_text("x")
    elif what == "folder":
        (root / "tags").mkdir()

    def here(self, script, *, stdin=None):
        done = subprocess.run(["sh", "-c", script], input=stdin, capture_output=True, text=True)  # fmt: skip
        if done.returncode:
            raise RuntimeError(done.stderr)
        return done.stdout

    monkeypatch.setattr(SshTarget, "_ssh", here)
    target = SshTarget("host", str(root))
    if what in ("folder", "none"):
        assert tags_through(target) == {}
    else:
        with pytest.raises(TagFileError):
            tags_through(target)


def test_a_record_that_cannot_be_written_is_said_not_a_crash(store, tmp_path):
    page = store.publish(title="p", text="x")["id"]

    def dangling(kind):
        path = tmp_path / f"{kind}.json"
        path.symlink_to(tmp_path / "gone.json")
        return lambda who: JsonFileStore(path)

    app = mk_api(store=store, opened=dangling("opened"), prefs=dangling("prefs"), listening=dangling("listening"))  # fmt: skip
    client = TestClient(app)
    for answer in (
        client.post(f"/opened/{page}"),
        client.delete("/prefs/list"),
        client.delete(f"/listening/{page}"),
    ):
        assert answer.status_code == 422 and "not there" in answer.json()["detail"]


@pytest.mark.parametrize("written", ["a & 20240101-120000-b.png", "a &amp; 20240101-120000-b.png", "a%20&amp;%2020240101-120000-b.png", "a%20%26%2020240101-120000-b.png"])  # fmt: skip
def test_a_file_s_name_is_known_however_it_is_written(written):
    def cleaned(text):
        return remove_unshared_ids(text, lambda i: None, files=["x/a & 20240101-120000-b.png", "é-20240101-120000-c.png"])  # fmt: skip

    assert cleaned(f"see ({written})") == f"see ({written})"
    assert cleaned("(%c3%a9-20240101-120000-c.png)") == "(%c3%a9-20240101-120000-c.png)"
    for other in ("20240101-120000-b", "b & 20240101-120000-b.png", "za & 20240101-120000-b.png", "a & 20240101-120000-b-c.png"):  # fmt: skip
        assert "20240101" not in cleaned(f"see ({other})")


def test_a_page_of_many_photos_named_by_their_date_takes_no_time():
    names = [f"IMG_{n}-20240101-{n:06d}-a.png" for n in range(6_000)]
    text = " ".join(f"![]({n})" for n in names) + f" {names[7]}" * 12_000
    start = time.perf_counter()
    assert remove_unshared_ids(text, lambda i: None, files=names) == text
    assert time.perf_counter() - start < 2
