"""A copy from a room back to an annals keeps the versions of a page as that annals had them."""

import io
import json

import pytest

from annals.__main__ import run
from annals.catalog import mk_catalog
from annals.overview import combined_document
from annals.share import private_among, withdrawn_among
from annals.share import tags_through
from annals.sources import PUBLISHED, mk_key
from annals.store import DocStore


@pytest.fixture
def places(tmp_path, monkeypatch):
    """The owner's annals (also a named target, ``home``), and a room."""
    for name in ("ANNALS_TARGET", "ANNALS_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "cfg" / "config.toml"))
    main, room = str(tmp_path / "main"), str(tmp_path / "room")
    ok("configure", "--target", main, "--base-url", "https://a.test/annals")
    ok("configure", "--to", "home", "--target", main, "--base-url", "https://a.test/annals")  # fmt: skip
    ok("configure", "--to", "client", "--target", room, "--base-url", "https://a.test/client", "--room")  # fmt: skip
    return DocStore(main), DocStore(room)


def ok(*argv):
    out, err = io.StringIO(), io.StringIO()
    assert run(list(argv), out=out, err=err) == 0, err.getvalue()
    return out.getvalue(), err.getvalue()


def page(store, word, **more):
    return store.publish(title=word, text=f"text-{word}", **more)["id"]


def again(store, ref, text, **more):
    store.publish(title="t", text=text, replace=ref, **more)


def site(store, folder, words, data, **more):
    (folder / "data").mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text(f"<p>{words}</p>")
    (folder / "data" / "meta.json").write_text(data)
    return store.publish(folder, title="site", **more)["id"]


def tag(store, ref, *tags):
    mk_catalog(store).set_tags(mk_key(PUBLISHED, ref), list(tags))


def is_open(store, ref):
    return not withdrawn_among(store, [ref]) and not private_among(
        store, [ref], [tags_through(store.target)]
    )


def comes_home(ref):
    ok("copy", ref, "--source", "client", "--to", "home")


def lift(store, ref):
    """The owner opens the page: their own tag off, and the publisher's with a new version."""
    tag(store, ref)
    again(store, ref, "clean, again", drop_tags=["private", "noindex"])
    assert is_open(store, ref)


# A page's own file that has a record's name ------------------------------------------------


@pytest.mark.parametrize("data", ['{"rows": [1, 2]}', '{"source": "x", "rows": 1}', '{ "a" :1}'])  # fmt: skip
def test_a_version_with_a_file_named_as_a_record_is_the_same_one_in_the_room(
    places, tmp_path, data
):
    main, room = places
    own = site(main, tmp_path / "site", "first", data)
    ok("copy", own, "--to", "client")
    tag(main, own, "private")
    again(main, own, "second")
    tag(main, own)
    ok("copy", own, "--to", "client", "--allow-private")
    comes_home(own)
    assert not is_open(main, f"{own}@1")
    [first] = main.meta(own)["versions"]
    assert "private" in first["owner_tags"]
    kept = main.target.root / "docs" / own / ".versions" / "1" / "data" / "meta.json"
    assert kept.read_text() == data  # and its file is the one that was there


def test_a_version_made_from_a_withdrawn_page_with_such_a_file_stays_closed(
    places, tmp_path
):
    main, room = places
    prices = page(main, "prices")
    own = site(main, tmp_path / "s", "text-prices", '{"a":1}', source={"of": prices, "of_version": 1})  # fmt: skip
    ok("copy", own, "--to", "client")
    again(main, own, "clean", drop_tags=["private"])
    ok("copy", own, "--to", "client")
    main.trash(prices)
    comes_home(own)
    assert not is_open(main, f"{own}@1")


# The version that is current at home, when the room has a later one -------------------------


@pytest.fixture(params=["the owner's tag", "its publisher's tag", "what it is made from"])
def closed_since(request, places):
    """A page whose current version is closed at home since it was copied to the room, which
    has a later version of its own."""
    main, room = places
    prices = page(main, "prices")
    if request.param == "what it is made from":
        own = combined_document(main, [main.meta(prices), main.meta(page(main, "x"))], title="t")["id"]  # fmt: skip
    else:
        own = page(main, "own")
    again(main, own, main.read_text(own) + "\nmore")
    ok("copy", own, "--to", "client")
    again(room, own, "from the room", drop_tags=["private"])
    if request.param == "what it is made from":
        main.trash(prices)
    elif request.param == "the owner's tag":
        tag(main, own, "private")
    else:
        meta = main.target.root / "docs" / own / "meta.json"
        meta.write_text(json.dumps({**json.loads(meta.read_text()), "tags": ["private"]}))  # fmt: skip
    return own


@pytest.mark.parametrize("times", [1, 2])
def test_the_version_that_was_current_at_home_stays_closed_once_the_page_is_open(
    places, closed_since, times
):
    main, _ = places
    before = main.read_text(closed_since)
    assert not is_open(main, closed_since)
    for _ in range(times):
        comes_home(closed_since)
    assert main.read_text(closed_since) == "from the room"
    lift(main, closed_since)
    assert main.read_text(f"{closed_since}@2") == before
    assert not is_open(main, f"{closed_since}@2")


def test_what_the_room_published_since_was_never_closed(places):
    main, room = places
    own = page(main, "own")
    ok("copy", own, "--to", "client")
    for text in ("from the room", "from the room, again"):
        again(room, own, text)
    tag(main, own, "private")
    comes_home(own)
    tag(main, own)
    assert not is_open(main, f"{own}@1")
    assert is_open(main, f"{own}@2") and is_open(main, own)


@pytest.mark.parametrize("text", ["{", "[]", '{"id": "x", "version": "one"}'])
def test_with_a_damaged_record_the_version_of_the_same_text_is_closed(places, text):
    main, room = places
    own = page(main, "own")
    ok("copy", own, "--to", "client")
    again(room, own, "from the room")
    (main.target.root / "docs" / own / "meta.json").write_text(text)
    comes_home(own)
    lift(main, own)
    assert main.read_text(f"{own}@1") == "text-own" and not is_open(main, f"{own}@1")


def test_the_owners_tag_stays_on_the_versions_a_text_from_the_room_comes_after(places):
    main, room = places
    own = page(main, "own")
    again(main, own, "second")
    ok("copy", own, "--to", "client")
    main_only = main.publish(title="t", text="third", replace=own)
    tag(main, own, "private")
    again(room, own, "from the room")
    comes_home(own)
    assert main_only["id"] and main.read_text(own) == "from the room"
    tag(main, own)
    assert [is_open(main, f"{own}@{n}") for n in (1, 2)] == [False, False]


def test_an_open_page_is_as_it_was_but_for_the_version_that_is_kept(places):
    main, room = places
    own = page(main, "own", source={"host": "h"})
    ok("copy", own, "--to", "client")
    again(room, own, "from the room")
    comes_home(own)
    [first] = main.meta(own)["versions"]
    assert "owner_tags" not in first and first["title"] == "own"
    assert main.meta(f"{own}@1")["source"]["host"] == "h"  # its own record, not the room's
    assert is_open(main, f"{own}@1") and is_open(main, own)
    comes_home(own)
    assert main.meta(own)["versions"] == [first]


def test_the_owners_tag_given_as_the_copy_travels_closes_the_version_it_replaces(
    places, monkeypatch
):
    main, room = places
    own = page(main, "own")
    ok("copy", own, "--to", "client")
    again(room, own, "from the room")
    take_in, told = DocStore.take_in, []

    def meanwhile(self, folder, doc_id, **kw):
        if not told:
            told.append(tag(main, own, "private"))
        return take_in(self, folder, doc_id, **kw)

    monkeypatch.setattr(DocStore, "take_in", meanwhile)
    comes_home(own)
    tag(main, own)
    assert told and not is_open(main, f"{own}@1")


# What closed a version in the room stays on it, too ----------------------------------------


def make(store, where, text, *, own_file, replace=None, **more):
    """A page, or a new version of one: a text, or a folder with a file named as a record."""
    if own_file:
        return site(store, where, text, '{"a" :1}', replace=replace, **more)
    return store.publish(title="t", text=text, replace=replace, **more)["id"]


@pytest.mark.parametrize("archived, own_file", [(False, False), (False, True), (True, True)])  # fmt: skip
def test_a_version_closed_with_the_page_in_the_room_stays_closed(
    places, tmp_path, archived, own_file
):
    main, room = places
    at = {"own_file": own_file}
    own = make(main, tmp_path / "1", "one", **at)
    ok("copy", own, "--to", "client")
    if archived:
        make(main, tmp_path / "2", "two", replace=own, **at)
    make(room, tmp_path / "3", "room 2", replace=own, **at)
    make(room, tmp_path / "4", "room 3", replace=own, tags=["private"], **at)
    comes_home(own)
    lift(main, own)
    assert not is_open(main, f"{own}@1")


def test_a_version_its_publisher_closed_in_the_room_stays_closed(places):
    main, room = places
    own = page(main, "own")
    ok("copy", own, "--to", "client")
    again(main, own, "the same")
    again(room, own, "the same", tags=["private"])
    again(room, own, "clean", drop_tags=["private"])
    comes_home(own)
    assert is_open(main, own) and not is_open(main, f"{own}@2")


def test_a_version_made_from_what_the_room_withdrew_stays_closed(places, tmp_path):
    main, room = places
    ok("configure", "--to", "other", "--target", str(tmp_path / "other"), "--base-url", "https://a.test/other")  # fmt: skip
    other = DocStore(tmp_path / "other")
    prices = page(other, "prices")
    own = combined_document(other, [other.meta(prices), other.meta(page(other, "x"))], title="t")["id"]  # fmt: skip
    ok("copy", own, "--source", "other", "--to", "home")
    ok("copy", own, prices, "--source", "other", "--to", "client")
    room.trash(prices)
    again(room, own, "clean", drop_tags=["private"])
    assert is_open(main, own)
    comes_home(own)
    assert is_open(main, own) and not is_open(main, f"{own}@1")


def test_a_version_with_such_a_file_made_from_a_page_closed_since_stays_closed(places, tmp_path):  # fmt: skip
    main, room = places
    prices = page(main, "prices")
    own = site(main, tmp_path / "s", "text-prices", '{"a": 1}', source={"of": prices, "of_version": 1})  # fmt: skip
    ok("copy", own, "--to", "client")
    again(main, own, "clean", drop_tags=["private"])
    ok("copy", own, "--to", "client")
    tag(main, prices, "private")
    comes_home(own)
    assert not is_open(main, f"{own}@1")


def test_a_version_the_room_says_is_made_from_a_page_closes_with_it(places):
    main, room = places
    prices = page(main, "prices")
    own = page(main, "over", source={"of": prices, "of_version": 1})
    ok("copy", own, "--to", "client")
    again(main, own, "the same", drop_tags=["private"])
    again(room, own, "the same")
    again(room, own, "clean", drop_tags=["private"])
    comes_home(own)
    assert is_open(main, f"{own}@2")
    main.trash(prices)
    assert not is_open(main, f"{own}@2") and is_open(main, own)


@pytest.mark.parametrize("close", ["bin", "tag"])
def test_a_version_that_came_with_its_source_closes_with_it(places, close):
    main, room = places
    prices, own = page(main, "prices"), page(main, "own")
    ok("copy", own, "--to", "client")
    again(main, own, "the same")
    again(room, own, "the same", source={"of": prices, "of_version": 1})
    again(room, own, "clean", drop_tags=["private"])
    comes_home(own)
    assert is_open(main, f"{own}@2")
    main.trash(prices) if close == "bin" else tag(main, prices, "private")
    assert not is_open(main, f"{own}@2")


def test_a_page_with_a_read_only_folder_comes_back(places, tmp_path):
    main, room = places
    folder = tmp_path / "s"
    (folder / "data").mkdir(parents=True)
    (folder / "index.html").write_text("<p>one</p>")
    (folder / "data" / "a.csv").write_text("1")
    (folder / "data").chmod(0o555)
    try:
        own = main.publish(folder, title="site")["id"]
        ok("copy", own, "--to", "client")
        again(room, own, "from the room")
        comes_home(own)
        assert main.read_text(own) == "from the room"
        assert main.read_text(f"{own}@1", "data/a.csv") == "1"
    finally:
        for at in tmp_path.rglob("data"):
            at.chmod(0o755)


# Damaged data ------------------------------------------------------------------------------


@pytest.mark.parametrize("version", ["3", None, [3]])
@pytest.mark.parametrize("texts", [1, 2])
def test_a_version_number_the_room_damaged_does_not_stop_the_return(places, version, texts):
    main, room = places
    own = page(main, "one")
    if texts == 2:
        again(main, own, "two")
    ok("copy", own, "--to", "client")
    again(room, own, "from the room")
    path = room.target.root / "docs" / own / "meta.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "version": version}))
    comes_home(own)
    assert main.read_text(own) == "from the room"


@pytest.mark.parametrize("version", [True, 0, -1, 1.5])
def test_a_record_with_no_number_for_its_version_is_a_damaged_one(places, version):
    main, room = places
    own = page(main, "own")
    ok("copy", own, "--to", "client")
    again(room, own, "from the room")
    record = main.target.root / "docs" / own / "meta.json"
    record.write_text(json.dumps({**json.loads(record.read_text()), "version": version}))
    comes_home(own)
    assert not is_open(main, f"{own}@1") and is_open(main, own)
    assert [v["n"] for v in main.meta(own)["versions"]] == [1]


def test_a_file_among_the_versions_is_not_one(places):
    main, room = places
    own = page(main, "own", tags=["private"])
    ok("copy", own, "--to", "client", "--allow-private")
    again(room, own, "from the room", drop_tags=["private"])
    kept = main.target.root / "docs" / own / ".versions"
    kept.mkdir()
    (kept / "1").write_text("x")
    comes_home(own)
    lift(main, own)
    assert main.read_text(f"{own}@1") == "text-own" and not is_open(main, f"{own}@1")


def test_a_version_closed_with_what_is_no_list_of_tags(places):
    main, _ = places
    own = page(main, "own")
    again(main, own, "second")
    record = main.target.root / "docs" / own / "meta.json"
    said = json.loads(record.read_text())
    said["versions"][0]["owner_tags"] = 5
    record.write_text(json.dumps(said))
    again(main, own, "third")
    assert main.read_text(own) == "third"
    tag(main, own, "private")
    again(main, own, "fourth")
    assert main.meta(own)["versions"][0]["owner_tags"] == ["noindex", "private"]
