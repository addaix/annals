"""A page withdrawn from a room stays withdrawn there, and a tag that cannot close one says so."""

import io
import json
import os
import shutil

import pytest
from fastapi.testclient import TestClient

from annals.__main__ import run
from annals.api import mk_api
from annals.share import Shares
from annals.store import DocStore


@pytest.fixture
def places(tmp_path, monkeypatch):
    """The owner's annals and a client's room, both in a temporary folder."""
    for name in ("ANNALS_TARGET", "ANNALS_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "cfg" / "config.toml"))
    main, room = tmp_path / "main", tmp_path / "room"
    ok("configure", "--target", str(main), "--base-url", "https://a.test/annals")
    to = ("--target", str(room), "--base-url", "https://a.test/client", "--room")
    ok("configure", "--to", "client", *to)
    return DocStore(main), DocStore(room)


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    return run(list(argv), out=out, err=err), out.getvalue(), err.getvalue()


def ok(*argv):
    code, out, err = cli(*argv)
    assert code == 0, err
    return out, err


def pages(store, *words):
    """One page per word, which its text holds, and a group of them all."""
    ids = [store.publish(title=w, text=f"# {w}\n\ntext-{w}")["id"] for w in words]
    return [*ids, store.make_group("Pack", ids)["id"]]


def seen_in(room, *ids):
    """Which of ``ids`` a reader of the room can open."""
    client = TestClient(mk_api(store=room, room=True))
    listed = {d["id"] for d in client.get("/docs").json()["docs"]}
    opened = {i for i in ids if client.get(f"/docs/{i}").status_code == 200}
    assert opened == listed & set(ids)
    return opened


# A group copied again ---------------------------------------------------------------------


def test_a_withdrawn_page_stays_withdrawn_when_its_group_is_copied(places):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    link = Shares(room).create(prices)["token"]
    ok("trash", prices, "--to", "client")
    main.publish(title="offer", text="# offer\n\nsecond", replace=offer)
    out, err = ok("copy", pack, "--to", "client")
    assert seen_in(room, offer, prices) == {offer}
    assert "second" in room.read_text(offer)
    assert not Shares(room).included(Shares(room).status(link)[1])
    assert prices not in out and f"withdrawn from there: {prices}" in err


def test_a_group_copy_names_what_it_left_out(places):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    said = json.loads(ok("copy", pack, "--to", "client", "--json")[0])
    assert [d["id"] for d in said["docs"]] == [offer]
    assert said["left_out"] == [prices]


def test_a_page_withdrawn_and_deleted_there_stays_out_too(places):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    ok("purge", prices, "--to", "client")
    _, err = ok("copy", pack, "--to", "client")
    assert seen_in(room, offer, prices) == {offer} and prices in err
    other = main.make_group("Other", [prices])["id"]  # nor through another group
    ok("copy", other, "--to", "client")
    assert seen_in(room, prices) == set()
    kept = "".join(p.name + p.read_text() for p in room.target.root.glob("purged/*"))
    assert kept and "prices" not in kept  # no word of its title is kept there


@pytest.mark.parametrize("damage", [None, "{", "[]"])
def test_a_binned_page_nobody_can_read_stays_out(places, damage):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    record = room.target.root / "trash" / prices / "meta.json"
    record.unlink() if damage is None else record.write_text(damage)
    ok("copy", pack, "--to", "client")
    assert not (room.target.root / "docs" / prices).exists()
    client = TestClient(mk_api(store=room, room=True))
    for path in ("/groups", f"/groups/{pack}"):  # its id holds words of its title
        assert client.get(path).status_code == 200 and prices not in client.get(path).text


def test_a_page_withdrawn_while_its_group_is_copied_stays_out(places, monkeypatch):
    from annals import tools

    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    copy_doc = tools._copy_doc

    def and_withdraw(src, dst, doc_id, **kw):
        done = copy_doc(src, dst, doc_id, **kw)
        if doc_id == offer:
            DocStore(room.target.root).trash(prices)
        return done

    monkeypatch.setattr(tools, "_copy_doc", and_withdraw)
    _, err = ok("copy", pack, "--to", "client")
    assert seen_in(room, offer, prices) == {offer} and prices in err


def test_a_page_withdrawn_while_it_is_fetched_stays_out(places, monkeypatch):
    from annals.target import LocalTarget

    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    get_tree = LocalTarget.get_tree

    def and_withdraw(self, rel, dest):
        get_tree(self, rel, dest)
        if rel.endswith(prices):
            DocStore(room.target.root).trash(prices)

    monkeypatch.setattr(LocalTarget, "get_tree", and_withdraw)
    _, err = ok("copy", pack, "--to", "client")
    assert seen_in(room, offer, prices) == {offer} and prices in err


@pytest.mark.parametrize("by", ["page", "path"])
def test_a_room_remembers_what_was_deleted_from_it_by_any_name(places, by):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    if by == "path":
        ok("purge", prices, "--target", str(room.target.root))
    else:
        owner = TestClient(mk_api(store=room))
        assert owner.delete(f"/docs/{prices}").status_code == 200
    ok("copy", pack, "--to", "client")
    assert seen_in(room, offer, prices) == {offer}
    client = TestClient(mk_api(store=room, room=True))
    assert prices not in client.get("/groups").text


def test_a_document_deleted_from_the_owners_annals_leaves_no_record(places):
    main, _ = places
    offer, _ = pages(main, "offer")
    ok("trash", offer)
    ok("purge", offer)
    assert not (main.target.root / "purged").exists()
    assert not (main.target.root / "room.json").exists()


def test_a_withdrawn_page_that_is_private_does_not_hold_up_its_group(places):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    ok("tag", prices, "private")
    ok("copy", pack, "--to", "client")
    assert seen_in(room, offer, prices) == {offer}
    ok("copy", pack, "--to", "client", "--allow-private")  # nor does this bring it back
    assert seen_in(room, offer, prices) == {offer}


def test_a_group_of_withdrawn_pages_alone_copies_nothing(places):
    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    _, err = ok("copy", pack, "--to", "client")
    assert seen_in(room, prices) == set() and prices in err


# Bringing one back ------------------------------------------------------------------------


def test_restore_brings_a_page_back_and_its_group_shows_it(places):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    ok("copy", pack, "--to", "client")
    _, err = ok("restore", prices, "--to", "client")
    assert seen_in(room, offer, prices) == {offer, prices}
    assert "readers" in err and prices in err
    client = TestClient(mk_api(store=room, room=True))
    assert prices in client.get(f"/groups/{pack}").text


@pytest.mark.parametrize("purged", [False, True])
def test_a_page_named_by_itself_comes_back_and_the_command_says_so(places, purged):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    if purged:
        ok("purge", prices, "--to", "client")
    _, err = ok("copy", prices, "--to", "client")
    assert seen_in(room, prices) == {prices}
    assert "open to its readers again" in err and prices in err
    client = TestClient(mk_api(store=room, room=True))
    assert prices in client.get(f"/groups/{pack}").text  # in its place at once
    _, err = ok("copy", pack, "--to", "client")  # it is one of the group's again
    assert seen_in(room, offer, prices) == {offer, prices} and not err


@pytest.mark.parametrize("command", ["copy", "restore"])
def test_nothing_comes_back_when_one_of_those_named_is_not_there(places, command):
    main, room = places
    _, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    missing = "20260101-000000-nope-ab12"
    code, _, err = cli(command, prices, missing, "--to", "client")
    assert code != 0 and missing in err and seen_in(room, prices) == set()


def test_a_copy_that_fails_half_way_says_what_it_brought_back(places, monkeypatch):
    from annals import tools

    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    copy_doc = tools._copy_doc

    def fails_on_offer(src, dst, doc_id, **kw):
        if doc_id == offer:
            raise OSError("the disk is full")
        return copy_doc(src, dst, doc_id, **kw)

    monkeypatch.setattr(tools, "_copy_doc", fails_on_offer)
    code, _, err = cli("copy", prices, offer, "--to", "client")
    assert code != 0 and "disk is full" in err and f"until now: {prices}" in err


def test_the_answer_as_json_names_what_came_back(places):
    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    said = json.loads(ok("copy", prices, "--to", "client", "--json")[0])
    assert said["brought_back"] == [prices] and said["id"] == prices


def test_an_outbox_cannot_say_what_was_withdrawn_and_says_so(places, tmp_path):
    main, _ = places
    _, pack = pages(main, "offer")
    to = ("--target", str(tmp_path / "out"), "--base-url", "https://a.test/far")
    ok("configure", "--to", "far", *to, "--room", "--outbox")
    assert "cannot be seen from here" in ok("copy", pack, "--to", "far")[1]


def test_a_page_that_was_never_there_or_never_left_is_copied_without_a_word(places):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    for _ in range(2):
        for ref in (pack, offer):
            assert not ok("copy", ref, "--to", "client")[1]
    assert seen_in(room, offer, prices) == {offer, prices}


# A tag in a room --------------------------------------------------------------------------


@pytest.mark.parametrize("tags", ["private", "Private", "report, PRIVATE"])
def test_a_private_tag_in_a_room_is_refused_and_names_what_closes_a_page(places, tags):
    main, room = places
    offer, _ = pages(main, "offer")
    ok("copy", offer, "--to", "client")
    code, _, err = cli("tag", offer, tags, "--to", "client")
    assert code != 0 and f"annals trash {offer} --to client" in err
    assert not (room.target.root / "tags").exists()  # and nothing was written
    ok("trash", offer, "--to", "client")  # what it named does close it
    assert seen_in(room, offer) == set()


@pytest.mark.parametrize(
    "tags", ["private;report", "#private", "'private'", "private report", "ｐｒｉｖａｔｅ", "pri\u200bvate"]
)
def test_what_reads_as_private_is_refused_in_a_room_too(places, tags):
    main, room = places
    offer, _ = pages(main, "offer")
    ok("copy", offer, "--to", "client")
    code, _, err = cli("tag", offer, tags, "--to", "client")
    assert code != 0 and "annals trash" in err
    ok("tag", offer, "privateer,privately-held", "--to", "client")
    assert seen_in(room, offer) == {offer}


def test_a_group_s_id_is_not_a_document_to_withdraw(places):
    main, _ = places
    _, pack = pages(main, "offer")
    ok("copy", pack, "--to", "client")
    code, _, err = cli("tag", pack, "private", "--to", "client")
    assert code != 0 and "no such document" in err and "annals trash" not in err


@pytest.mark.parametrize("name", ["folder", "other name"])
def test_a_room_is_one_by_whatever_name_it_is_reached(places, name):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    root = str(room.target.root)
    there = ("--target", root, "--base-url", "https://a.test/client")
    if name == "other name":
        ok("configure", "--to", "again", *there)
        there = ("--to", "again")
    else:
        ok("configure", "--to", "again", "--target", root + "-x", "--base-url", "https://a.test/x")
        there = ("--to", "again", *there)
    _, err = ok("copy", pack, *there)
    assert seen_in(room, offer, prices) == {offer} and prices in err
    kept = [json.loads(p.read_text()) for p in room.target.root.glob("docs/*/meta.json")]
    assert not any("cwd" in (m.get("source") or {}) for m in kept)
    by = there if name == "other name" else ("--target", root)
    _, err = ok("restore", prices, *by)
    assert "readers can open" in err and prices in err


def test_a_room_that_does_not_say_so_yet_is_known_by_its_configured_place(places):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    (room.target.root / "room.json").unlink()  # written to before it was marked
    ok("trash", prices, "--target", str(room.target.root))
    (room.target.root / "room.json").unlink()
    ok("purge", prices, "--target", str(room.target.root))
    ok("copy", pack, "--to", "client")
    assert seen_in(room, offer, prices) == {offer}


def test_nothing_comes_back_when_another_one_named_is_in_the_bin_here(places):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    ok("trash", offer)
    assert cli("copy", prices, offer, "--to", "client")[0] != 0
    assert seen_in(room, prices) == set()


def test_a_page_withdrawn_while_its_copy_arrives_stays_out(places, monkeypatch):
    from annals.target import LocalTarget

    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    put_tree = LocalTarget.put_tree

    def meanwhile(self, src, rel):
        put_tree(self, src, rel)
        ok("trash", prices, "--to", "client")

    monkeypatch.setattr(LocalTarget, "put_tree", meanwhile)
    _, err = ok("copy", pack, "--to", "client")
    assert prices in err and seen_in(room, prices) == set()
    assert not list((room.target.root / "docs").glob(".*"))  # nothing left behind


def test_a_page_named_by_itself_and_withdrawn_meanwhile_stays_out(places, monkeypatch):
    from annals.target import LocalTarget

    main, room = places
    prices, _ = pages(main, "prices")
    ok("copy", prices, "--to", "client")
    put_tree = LocalTarget.put_tree

    def meanwhile(self, src, rel):
        put_tree(self, src, rel)
        ok("trash", prices, "--to", "client")

    monkeypatch.setattr(LocalTarget, "put_tree", meanwhile)
    _, err = ok("copy", prices, "--to", "client")
    assert "left out" in err and prices in err and seen_in(room, prices) == set()


class Stopped(BaseException):
    """As a Ctrl-C."""


@pytest.mark.parametrize("error", [RuntimeError, Stopped])
@pytest.mark.parametrize("done", [False, True], ids=["before", "after"])
@pytest.mark.parametrize("at", [1, 2])
def test_a_copy_cut_between_its_renames_loses_no_page(
    places, monkeypatch, error, done, at
):
    from annals.target import LocalTarget

    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    main.publish(title="prices", text="new", replace=prices)
    move, moves = LocalTarget.move, []

    def cut(self, src, dst):
        if ".copying-" in src or dst.endswith("/old"):
            moves.append(src)
            if len(moves) == at:
                if done:
                    move(self, src, dst)
                raise error("cut")
        move(self, src, dst)

    monkeypatch.setattr(LocalTarget, "move", cut)
    with pytest.raises((RuntimeError, Stopped)) as caught:
        room.take_in(main.target.root / "docs" / prices, prices)
    assert "cut" in str(caught.value) and len(moves) == at
    assert seen_in(room, prices) == {prices}
    new = room.read_text(prices) == "new"
    assert new == (at == 2 and done)
    assert not list((room.target.root / "docs").glob(".*"))
    ok("copy", pack, "--to", "client")
    assert room.read_text(prices) == "new"


def test_a_copy_that_a_crash_cut_is_put_right_by_the_next_reader(places, monkeypatch):
    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    docs = room.target.root / "docs"
    lock, half = docs / f".lock-{prices}", docs / f".copying-0-ab-{prices}"
    lock.mkdir()
    (lock / "lock.json").write_text(json.dumps({"since": 0, "copied": True}))
    (docs / prices).rename(lock / "old")
    (half / "next").mkdir(parents=True)
    assert room.meta(prices)["id"] == prices and not lock.exists()
    assert seen_in(room, prices) == {prices}
    ok("copy", pack, "--to", "client")  # sweeps what was left beside it
    assert not half.exists()
    (half / "next").mkdir(parents=True)
    ok("trash", prices, "--to", "client")
    ok("purge", prices, "--to", "client")
    assert not half.exists()


@pytest.mark.parametrize("act", ["trash", "restore"])
def test_an_older_copy_in_the_bin_is_not_taken_for_the_page_between_its_renames(
    places, monkeypatch, act
):
    from annals.target import LocalTarget

    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    ok("copy", prices, "--to", "client")  # live, and an earlier copy still in the bin
    main.publish(title="prices", text="new", replace=prices)
    move, tries = LocalTarget.move, []

    def meanwhile(self, src, dst):
        move(self, src, dst)
        if dst.endswith("/old") and not tries:
            tries.append(cli(act, prices, "--to", "client"))

    monkeypatch.setattr(LocalTarget, "move", meanwhile)
    ok("copy", prices, "--to", "client")
    assert tries[0][0] != 0  # it did not do it, and does not say that it did
    assert room.read_text(prices) == "new"
    ok("trash", prices, "--to", "client")
    ok("copy", pack, "--to", "client")
    assert seen_in(room, prices) == set()


def test_a_page_withdrawn_as_it_is_restored_is_not_left_in_two_halves(places, monkeypatch):
    from annals.target import LocalTarget

    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    move, tries = LocalTarget.move, []

    def meanwhile(self, src, dst):
        move(self, src, dst)
        if dst == f"docs/{prices}" and not tries:
            tries.append(cli("trash", prices, "--to", "client"))

    monkeypatch.setattr(LocalTarget, "move", meanwhile)
    ok("restore", prices, "--to", "client")
    assert tries[0][0] != 0 and "try again" in tries[0][2]
    assert room.read_text(prices) and seen_in(room, prices) == {prices}


def test_a_page_named_with_its_group_goes_once(places, monkeypatch):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    take_in, times = DocStore.take_in, []

    def then_withdrawn(self, folder, doc_id, **kw):
        done = take_in(self, folder, doc_id, **kw)
        times.append(doc_id)
        if doc_id == prices and times.count(prices) == 1:
            ok("trash", prices, "--to", "client")
        return done

    ok("copy", prices, "--to", "client")
    ok("trash", prices, "--to", "client")
    monkeypatch.setattr(DocStore, "take_in", then_withdrawn)
    ok("copy", prices, pack, "--to", "client")
    assert sorted(times) == sorted([offer, prices])
    assert seen_in(room, offer, prices) == {offer}


def test_a_page_that_a_crash_left_in_its_lock_is_not_a_withdrawn_one(places):
    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    docs = room.target.root / "docs"
    lock = docs / f".lock-{prices}"
    lock.mkdir()
    (lock / "lock.json").write_text(json.dumps({"since": 0, "copied": True}))
    (docs / prices).rename(lock / "old")
    _, err = ok("copy", pack, "--to", "client")
    assert "withdrawn" not in err and seen_in(room, prices) == {prices}


def test_a_page_in_the_bin_of_an_outbox_goes_when_it_is_named(places, tmp_path):
    main, _ = places
    offer, pack = pages(main, "offer")
    to = ("--target", str(tmp_path / "out"), "--base-url", "https://a.test/far")
    ok("configure", "--to", "far", *to, "--room", "--outbox")
    ok("copy", pack, "--to", "far")
    ok("trash", offer, "--to", "far")
    ok("copy", offer, "--to", "far")
    assert (tmp_path / "out" / "docs" / offer).is_dir()


def test_an_empty_lock_does_not_bring_back_a_page_only_its_group_names(places):
    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    ok("purge", prices, "--to", "client")
    for record in (room.target.root / "purged").glob("*.json"):
        record.rename(room.target.root / record.name)  # as before rooms kept one
    lock = room.target.root / "docs" / f".lock-{prices}"
    lock.mkdir()
    (lock / "lock.json").write_text(json.dumps({"since": 0}))
    _, err = ok("copy", pack, "--to", "client")
    assert prices in err and seen_in(room, prices) == set()


def test_a_page_that_goes_live_as_its_place_is_looked_up_is_live(places, monkeypatch):
    from annals.target import LocalTarget

    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    ok("copy", prices, "--to", "client")  # live, and an earlier copy still in the bin
    docs = room.target.root / "docs"
    lock = docs / f".lock-{prices}"
    exists = LocalTarget.exists

    def arrives(self, rel):
        if rel == f"docs/.lock-{prices}/old" and (lock / "old").exists():
            (lock / "old").rename(docs / prices)
        return exists(self, rel)

    for ask in (room._root_of, room.withdrawn):
        lock.mkdir(exist_ok=True)
        (docs / prices).rename(lock / "old")
        monkeypatch.setattr(LocalTarget, "exists", arrives)
        assert ask(prices) in ("docs", False)
        monkeypatch.setattr(LocalTarget, "exists", exists)


def test_a_page_that_goes_live_as_the_room_is_listed_is_not_a_withdrawn_one(
    places, monkeypatch
):
    from annals.target import LocalTarget

    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    docs = room.target.root / "docs"
    lock = docs / f".lock-{prices}"
    lock.mkdir()
    (docs / prices).rename(lock / "old")
    list_dirs = LocalTarget.list_dirs

    def then_arrives(self, rel):
        found = list_dirs(self, rel)
        if rel == "docs" and (lock / "old").exists():
            (lock / "old").rename(docs / prices)
        return found

    monkeypatch.setattr(LocalTarget, "list_dirs", then_arrives)
    assert room.taken_out() == set() and (docs / prices).exists()


def test_a_page_a_crash_left_in_the_lock_of_the_bin_is_withdrawn(places):
    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    trash = room.target.root / "trash"
    lock = trash / f".lock-{prices}"
    lock.mkdir()
    (trash / prices).rename(lock / "old")
    assert room.withdrawn(prices)
    (room.target.root / "groups" / f"{pack}.json").unlink()
    _, err = ok("copy", pack, "--to", "client")
    assert prices in err and seen_in(room, prices) == set()


def test_a_page_a_crash_left_in_its_lock_takes_a_new_version(places):
    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    ok("copy", prices, "--to", "client")
    docs = room.target.root / "docs"
    lock = docs / f".lock-{prices}"
    lock.mkdir()
    (lock / "lock.json").write_text(json.dumps({"since": 0, "copied": True}))
    (docs / prices).rename(lock / "old")
    assert not room.withdrawn(prices)
    room.publish(title="prices", text="newer", replace=prices)
    assert room.read_text(prices) == "newer"


def test_only_a_room_says_that_its_readers_can_open_a_page_again(places, tmp_path):
    main, _ = places
    prices, _ = pages(main, "prices")
    to = ("--target", str(tmp_path / "own"), "--base-url", "https://a.test/own")
    ok("configure", "--to", "own", *to)
    ok("copy", prices, "--to", "own")
    ok("trash", prices, "--to", "own")
    assert "again" not in ok("copy", prices, "--to", "own")[1]


def test_an_outbox_that_was_emptied_takes_the_group_again(places, tmp_path):
    main, _ = places
    offer, pack = pages(main, "offer")
    to = ("--target", str(tmp_path / "out"), "--base-url", "https://a.test/far")
    ok("configure", "--to", "far", *to, "--room", "--outbox")
    ok("copy", pack, "--to", "far")
    (tmp_path / "out" / "docs").rename(tmp_path / "pulled")
    ok("copy", pack, "--to", "far")
    assert (tmp_path / "out" / "docs" / offer).is_dir()


def test_a_copy_that_does_not_arrive_changes_nothing(places, monkeypatch):
    from annals.target import LocalTarget

    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    before = room.read_text(prices)
    main.publish(title="prices", text="new", replace=prices)
    put_tree = LocalTarget.put_tree

    def breaks(self, src, rel):
        put_tree(self, src, rel)
        raise RuntimeError("the line went down")

    monkeypatch.setattr(LocalTarget, "put_tree", breaks)
    assert cli("copy", prices, "--to", "client")[0] != 0
    assert room.read_text(prices) == before and seen_in(room, prices) == {prices}
    ok("trash", prices, "--to", "client")
    assert cli("copy", prices, "--to", "client")[0] != 0  # the same, of a withdrawn one
    assert seen_in(room, prices) == set() and room.withdrawn(prices)
    assert not list((room.target.root / "docs").glob(".*"))


def test_a_copy_leaves_nothing_of_the_text_before_it(places):
    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    path = main.target.root / "docs" / prices / "document.md"
    was = path.stat()
    path.write_text("x" * was.st_size)
    os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns))  # same size, same date
    ok("copy", pack, "--to", "client")
    assert room.read_text(prices) == "x" * was.st_size


@pytest.mark.parametrize("how", ["one", "many"])
def test_a_page_that_is_changing_is_refused_by_name_on_the_owners_page(places, how):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    owner = TestClient(mk_api(store=room))
    with room._locked("docs", offer):
        if how == "one":
            assert owner.post(f"/docs/{offer}/trash").status_code == 409
        else:
            said = owner.post("/bulk/trash", json={"ids": [offer, prices]}).json()
            assert said["done"] == [prices] and "try again" in said["refused"][0]["why"]
            assert seen_in(room, offer, prices) == {offer}


@pytest.mark.parametrize("group", ["the same", "another"])
def test_a_page_deleted_from_a_room_that_kept_no_record_stays_out(places, group):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    (room.target.root / "room.json").unlink()
    owner = TestClient(mk_api(store=room))
    owner.post(f"/docs/{prices}/trash")
    assert owner.delete(f"/docs/{prices}").status_code == 200
    for record in room.target.root.glob("purged/*"):
        record.rename(room.target.root / record.name)
    if group == "another":
        pack = main.make_group("Other", [prices, offer])["id"]
    _, err = ok("copy", pack, "--to", "client")
    assert seen_in(room, offer, prices) == {offer} and prices in err


def test_a_page_brought_back_still_prints_its_link_alone(places):
    main, _ = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    assert ok("copy", prices, "--to", "client")[0].strip().endswith(f"/d/{prices}")


@pytest.mark.parametrize("by", ["place", "mark"])
def test_what_is_published_to_a_room_by_its_folder_says_nothing_of_here(
    places, tmp_path, monkeypatch, by
):
    main, room = places
    root = str(room.target.root)
    if by == "mark":  # a machine whose config does not know it
        ok("copy", pages(main, "offer")[0], "--to", "client")
        monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "bare.toml"))
    page = tmp_path / "plan.md"
    page.write_text("# plan")
    there = ("--target", root, "--base-url", "https://a.test/client")
    _, err = ok("publish", str(page), *there)
    metas = [json.loads(p.read_text()) for p in room.target.root.glob("docs/*/meta.json")]
    assert metas and not any(m.get("source") for m in metas)
    assert ("room.json" in err) == (by == "mark")  # said where nothing else says it
    assert room.is_room
    code, _, err = cli("publish", str(page), "--tags", "#private", *there)
    assert code != 0 and "does not go to a room" in err


def test_a_named_room_with_no_target_yet_stops_nothing(places, tmp_path):
    (tmp_path / "cfg" / "config.toml").open("a").write("\n[targets.draft]\nroom = true\n")
    page = tmp_path / "plan.md"
    page.write_text("# plan")
    ok("publish", str(page))


def test_a_link_names_a_page_to_restore(places):
    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    ok("restore", f"https://a.test/client/d/{prices}", "--to", "client")
    assert seen_in(room, prices) == {prices}


def test_a_room_named_by_its_folder_refuses_the_tag_too(places):
    main, room = places
    offer, _ = pages(main, "offer")
    ok("copy", offer, "--to", "client")
    there = ("--target", str(room.target.root))
    code, _, err = cli("tag", f"{offer}@1", "private", *there)
    assert code != 0 and f"annals trash {offer} --target {there[1]}" in err


def test_another_tag_in_a_room_and_a_private_one_at_home_are_set(places):
    main, room = places
    offer, _ = pages(main, "offer")
    ok("copy", offer, "--to", "client")
    assert json.loads(ok("tag", offer, "report", "--to", "client")[0])["tags"] == ["report"]
    assert json.loads(ok("tag", offer, "private")[0])["tags"] == ["private"]


def test_a_room_on_another_machine_refuses_the_tag_with_the_same_words(places):
    to = ("--target", "box.test:/srv/room", "--base-url", "https://a.test/far", "--room")
    ok("configure", "--to", "far", *to)
    code, _, err = cli("tag", "20260101-000000-offer-ab12", "private", "--to", "far")
    assert code != 0 and "annals trash 20260101-000000-offer-ab12 --to far" in err


@pytest.mark.skipif(not shutil.which("rsync"), reason="needs rsync")
def test_the_same_holds_in_a_room_on_another_machine(places, tmp_path, monkeypatch):
    main, _ = places
    fake = tmp_path / "bin" / "ssh"  # runs the remote command here: real rsync, real shell
    fake.parent.mkdir()
    fake.write_text(
        '#!/bin/sh\nwhile [ "$1" = "-o" ]; do shift 2; done\nshift\nexec sh -c "$*"\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    far = DocStore(tmp_path / "far")
    to = ("--target", f"loop:{tmp_path / 'far'}", "--base-url", "https://a.test/far")
    ok("configure", "--to", "far", *to, "--room")
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "far")
    path = main.target.root / "docs" / offer / "document.md"
    was = path.stat()
    path.write_text("x" * was.st_size)
    os.utime(path, ns=(was.st_atime_ns, was.st_mtime_ns))  # rsync sees no change in it
    ok("trash", prices, "--to", "far")
    _, err = ok("copy", pack, "--to", "far")
    assert seen_in(far, offer, prices) == {offer} and prices in err
    assert far.read_text(offer) == "x" * was.st_size
    ok("purge", prices, "--to", "far")
    ok("copy", pack, "--to", "far")
    assert seen_in(far, offer, prices) == {offer}
    ok("copy", prices, "--to", "far")
    assert seen_in(far, offer, prices) == {offer, prices}
    assert not list((far.target.root / "docs").glob(".*"))
