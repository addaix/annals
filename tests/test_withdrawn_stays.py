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
    assert prices not in out and prices in err and "stays withdrawn" in err


def test_a_group_copy_names_what_it_left_out(places):
    main, room = places
    offer, prices, pack = pages(main, "offer", "prices")
    ok("copy", pack, "--to", "client")
    ok("trash", prices, "--to", "client")
    said = json.loads(ok("copy", pack, "--to", "client", "--json")[0])
    assert [d["id"] for d in said["docs"]] == [offer]
    assert said["withdrawn"] == [prices]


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
    assert "was withdrawn" in err and prices in err
    _, err = ok("copy", pack, "--to", "client")  # it is one of the group's again
    assert seen_in(room, offer, prices) == {offer, prices} and not err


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
