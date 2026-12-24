"""A page withdrawn from a room stays withdrawn there, and a tag that cannot close one says so."""

import io
import json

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


def test_a_page_is_not_withdrawn_unseen_while_its_copy_arrives(places, monkeypatch):
    from annals.target import LocalTarget

    main, room = places
    prices, pack = pages(main, "prices")
    ok("copy", pack, "--to", "client")
    put_tree, tries = LocalTarget.put_tree, []

    def meanwhile(self, src, rel):
        if rel.endswith(prices):
            tries.append(cli("trash", prices, "--to", "client"))
        put_tree(self, src, rel)

    monkeypatch.setattr(LocalTarget, "put_tree", meanwhile)
    ok("copy", pack, "--to", "client")
    ((code, _, err),) = tries
    assert code != 0 and "try again" in err
    ok("trash", prices, "--to", "client")
    assert seen_in(room, prices) == set()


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
