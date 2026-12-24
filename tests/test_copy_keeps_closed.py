"""A copy to another annals keeps what closes a page: the bin on either side, the owner's tags."""

import io
import json

import pytest

from annals.__main__ import run
from annals.catalog import mk_catalog
from annals.overview import combined_document
from annals.share import PrivateShareError, Shares, make_share
from annals.sources import PUBLISHED, mk_key
from annals.store import DocStore


@pytest.fixture
def places(tmp_path, monkeypatch):
    """The owner's annals, another one, and a room, all in a temporary folder."""
    for name in ("ANNALS_TARGET", "ANNALS_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "cfg" / "config.toml"))
    at = {n: str(tmp_path / n) for n in ("main", "other", "room")}
    ok("configure", "--target", at["main"], "--base-url", "https://a.test/annals")
    ok("configure", "--to", "other", "--target", at["other"], "--base-url", "https://b.test/annals")  # fmt: skip
    ok("configure", "--to", "client", "--target", at["room"], "--base-url", "https://a.test/client", "--room")  # fmt: skip
    return DocStore(at["main"]), DocStore(at["other"])


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    return run(list(argv), out=out, err=err), out.getvalue(), err.getvalue()


def ok(*argv):
    code, out, err = cli(*argv)
    assert code == 0, err
    return out, err


def page(store, word, **more):
    return store.publish(title=word, text=f"# {word}\n\ntext-{word}", **more)["id"]


def tag(store, ref, *tags):
    mk_catalog(store).set_tags(mk_key(PUBLISHED, ref), list(tags))


def can_share(store, ref):
    try:
        return bool(make_share(Shares(store), ref))
    except PrivateShareError:
        return False


def is_live(store, ref):
    return store.holds(ref) and not store.meta(ref)["in_trash"]


# The bin ----------------------------------------------------------------------------------


@pytest.mark.parametrize("binned_at", ["here", "there", "both"])
def test_a_page_in_the_bin_on_either_side_is_left_out_of_its_group(places, binned_at):
    main, other = places
    offer, prices = page(main, "offer"), page(main, "prices")
    pack = main.make_group("Pack", [offer, prices])["id"]
    ok("copy", pack, "--to", "other")
    if binned_at != "there":
        main.trash(prices)
    if binned_at != "here":
        other.trash(prices)
    main.publish(title="offer", text="# offer\n\nsecond", replace=offer)
    main_before = main.read_text(prices)
    _, err = ok("copy", pack, "--to", "other")
    assert "second" in other.read_text(offer) and prices in err
    assert is_live(other, prices) == (binned_at == "here")  # as it was there
    assert main.read_text(prices) == main_before


def test_a_page_binned_before_its_group_was_copied_does_not_go(places):
    main, other = places
    offer, prices = page(main, "offer"), page(main, "prices")
    pack = main.make_group("Pack", [offer, prices])["id"]
    main.trash(prices)
    _, err = ok("copy", pack, "--to", "other")
    assert is_live(other, offer) and not other.holds(prices) and prices in err


@pytest.mark.parametrize("to", ["other", "client"])
def test_a_page_restored_here_goes_with_its_group_the_next_time(places, to):
    main, _ = places
    offer, prices = page(main, "offer"), page(main, "prices")
    pack = main.make_group("Pack", [offer, prices])["id"]
    main.trash(prices)
    ok("copy", pack, "--to", to)
    main.restore(prices)
    said = json.loads(ok("copy", pack, "--to", to, "--json")[0])
    assert {d["id"] for d in said["docs"]} == {offer, prices} and "left_out" not in said


def test_a_page_in_the_bin_here_is_not_copied_by_itself(places):
    main, other = places
    prices = page(main, "prices")
    main.trash(prices)
    code, _, err = cli("copy", prices, "--to", "other")
    assert code != 0 and "in the bin" in err and not other.holds(prices)
    main.restore(prices)
    ok("copy", prices, "--to", "other")
    assert is_live(other, prices)


def test_a_room_that_still_shows_a_page_binned_here_is_told(places):
    main, _ = places
    offer, prices = page(main, "offer"), page(main, "prices")
    pack = main.make_group("Pack", [offer, prices])["id"]
    ok("copy", pack, "--to", "client")
    main.trash(prices)
    _, err = ok("copy", pack, "--to", "client")
    assert f"annals trash {prices} --to client" in err
    ok("trash", prices, "--to", "client")
    assert "annals trash" not in ok("copy", pack, "--to", "client")[1]


@pytest.mark.parametrize("to", ["other", "client"])
def test_a_member_that_is_missing_or_unreadable_here_is_named_as_such(places, to):
    main, _ = places
    offer, lost, torn = (page(main, w) for w in ("offer", "lost", "torn"))
    pack = main.make_group("Pack", [offer, lost, torn])["id"]
    docs = main.target.root / "docs"
    (docs / lost).rename(main.target.root / "elsewhere")
    (docs / torn / "meta.json").write_text("{")
    out, err = ok("copy", pack, "--to", to, "--json")
    said = json.loads(out)
    assert {d["id"] for d in said["docs"]} == {offer}
    assert set(said["left_out"]) == {lost, torn}
    assert f"not here: {lost}" in err and f"cannot be read here: {torn}" in err
    assert "in the bin here" not in err


def test_a_page_binned_here_keeps_its_place_in_the_group_there(places):
    main, other = places
    offer, prices = page(main, "offer"), page(main, "prices")
    pack = main.make_group("Pack", [offer, prices])["id"]
    ok("copy", pack, "--to", "other")
    main.trash(prices)
    ok("copy", pack, "--to", "other")
    assert other.group(pack)["docs"] == [offer, prices]


def test_a_page_named_while_in_the_bin_there_is_back_and_said_to_be(places):
    main, other = places
    prices = page(main, "prices")
    ok("copy", prices, "--to", "other")
    other.trash(prices)
    out, err = ok("copy", prices, "--to", "other", "--json")
    assert json.loads(out)["brought_back"] == [prices] and prices in err
    assert is_live(other, prices)


def test_a_page_binned_there_as_its_copy_travels_stays_in_the_bin(places, monkeypatch):
    main, other = places
    prices = page(main, "prices")
    ok("copy", prices, "--to", "other")
    take_in = DocStore.take_in

    def meanwhile(self, folder, doc_id, **kw):
        other.trash(doc_id)
        return take_in(self, folder, doc_id, **kw)

    monkeypatch.setattr(DocStore, "take_in", meanwhile)
    _, err = ok("copy", prices, "--to", "other")
    assert prices in err and not is_live(other, prices)


# The owner's tags -------------------------------------------------------------------------


@pytest.mark.parametrize("closes", ["private", "Private", "noindex"])
def test_the_owners_tag_goes_with_the_copy(places, closes):
    main, other = places
    pay = page(main, "pay", tags=["report"])
    tag(main, pay, closes, "mine")
    ok("copy", pay, "--to", "other")
    assert other.meta(pay)["tags"] == [closes.casefold(), "report"]
    assert can_share(other, pay) == (closes == "noindex")
    assert main.meta(pay)["tags"] == [
        "report"
    ]  # the publisher's record here is as it was


def test_a_link_open_there_closes_with_the_copy_and_opens_with_the_next(places):
    main, other = places
    pay = page(main, "pay")
    ok("copy", pay, "--to", "other")
    link = make_share(Shares(other), pay)["token"]
    tag(main, pay, "private")
    ok("copy", pay, "--to", "other")
    assert Shares(other).status(link)[0] == "missing"
    tag(main, pay)
    ok("copy", pay, "--to", "other")
    assert Shares(other).status(link)[0] == "ok"


@pytest.mark.parametrize("by", ["publisher", "owner"])
def test_a_combined_page_copied_without_its_private_source_stays_closed(places, by):
    main, other = places
    offer = page(main, "offer")
    pay = page(main, "pay", tags=["private"] if by == "publisher" else [])
    both = combined_document(main, [main.meta(offer), main.meta(pay)], title="Both")
    said = page(main, "said", source={"of": both["id"], "of_version": 1})
    if by == "owner":
        tag(main, pay, "private")
    for ref in (both["id"], said):
        ok("copy", ref, "--to", "other")
        assert not can_share(other, ref)
    assert not other.holds(pay)


def test_a_combined_page_of_open_pages_is_as_open_there(places):
    main, other = places
    refs = [page(main, "offer"), page(main, "prices")]
    both = combined_document(main, [main.meta(i) for i in refs], title="Both")["id"]
    ok("copy", both, "--to", "other")
    assert can_share(other, both) and other.meta(both)["tags"] == ["combined"]


def test_an_earlier_version_that_was_closed_stays_closed_there(places):
    main, other = places
    pay = page(main, "pay")
    tag(main, pay, "private")
    main.publish(title="pay", text="# pay\n\nclean", replace=pay)
    tag(main, pay)  # the clean version is open, the first one is not
    first = page(main, "first", source={"of": pay, "of_version": 1})
    ok("copy", pay, "--to", "other")
    assert can_share(other, pay)
    kept = json.loads(
        (other.target.root / "docs" / pay / ".versions/1/meta.json").read_text()
    )
    assert "private" in kept["tags"]
    assert not can_share(main, first)
    ok("copy", first, "--to", "other")
    assert not can_share(other, first)


def test_a_group_carries_the_tags_of_each_page(places):
    main, other = places
    offer, pay = page(main, "offer"), page(main, "pay")
    pack = main.make_group("Pack", [offer, pay])["id"]
    tag(main, pay, "private")
    ok("copy", pack, "--to", "other")
    assert can_share(other, offer) and not can_share(other, pay)


@pytest.mark.parametrize("record", ["{", "[]", "null", ""])
def test_an_earlier_version_nobody_can_read_goes_and_stays_closed(places, record):
    main, other = places
    prices = page(main, "prices")
    main.publish(title="prices", text="second", replace=prices)
    old = main.target.root / "docs" / prices / ".versions" / "1" / "meta.json"
    assert old.is_file()
    old.write_text(record)
    ok("copy", prices, "--to", "other")
    assert other.read_text(prices) == "second"
    assert can_share(other, prices)


def test_all_goes_to_a_room_on_request_whatever_the_tags_say(places):
    main, _ = places
    prices = page(main, "prices")
    (main.target.root / "tags").mkdir(exist_ok=True)
    (main.target.root / "tags" / "tags.json").write_text("{")
    assert cli("copy", prices, "--to", "client")[0] != 0
    ok("copy", prices, "--to", "client", "--allow-private")


def test_tags_nobody_can_read_stop_the_copy(places):
    main, other = places
    pay = page(main, "pay")
    tag(main, pay, "private")
    (main.target.root / "tags" / "tags.json").write_text("{")
    code, _, err = cli("copy", pay, "--to", "other")
    assert code != 0 and "cannot read the owner's tags" in err and not other.holds(pay)


# What happens on the way, and there -------------------------------------------------------


@pytest.mark.parametrize("alone_first", [False, True])
def test_a_copy_deleted_there_does_not_come_back_with_its_group(places, alone_first):
    main, other = places
    offer, prices = page(main, "offer"), page(main, "prices")
    pack = main.make_group("Pack", [offer, prices])["id"]
    ok("copy", prices if alone_first else pack, "--to", "other")
    ok("trash", prices, "--to", "other")
    ok("purge", prices, "--to", "other")
    main.trash(prices)
    ok("copy", pack, "--to", "other")
    main.restore(prices)
    _, err = ok("copy", pack, "--to", "other")
    assert prices in err and not other.holds(prices)
    kept = "".join(p.name + p.read_text() for p in other.target.root.glob("purged/*"))
    assert kept and "prices" not in kept  # not a word of its title
    ok("copy", prices, "--to", "other")
    assert is_live(other, prices)


@pytest.mark.parametrize("to", ["other", "client"])
@pytest.mark.parametrize("act", ["tag", "bin", "replace"])
def test_a_page_closed_here_as_it_travels_does_not_arrive_open(
    places, monkeypatch, to, act
):
    main, other = places
    offer, prices = page(main, "offer"), page(main, "prices")
    pack = main.make_group("Pack", [offer, prices])["id"]
    there = other if to == "other" else DocStore(main.target.root.parent / "room")
    take_in, times = DocStore.take_in, []

    def meanwhile(self, folder, doc_id, **kw):
        if doc_id == prices and not times:
            times.append(1)
            if act == "tag":
                tag(main, prices, "private")
            elif act == "bin":
                main.trash(prices)
            else:
                main.publish(title="prices", text="x", replace=prices, tags=["private"])
        return take_in(self, folder, doc_id, **kw)

    monkeypatch.setattr(DocStore, "take_in", meanwhile)
    code, _, err = cli("copy", pack, "--to", to)
    assert times and there.holds(offer)
    if act == "bin" or to == "client":
        assert not there.holds(prices) and "prices" in err
        assert code == (0 if act == "bin" else 1)
    else:
        assert there.holds(prices) and not can_share(there, prices)


def test_a_page_that_never_stops_changing_here_is_not_copied(places, monkeypatch):
    main, other = places
    prices = page(main, "prices")
    take_in = DocStore.take_in

    def meanwhile(self, folder, doc_id, **kw):
        main.publish(title="prices", text="x", replace=prices)
        return take_in(self, folder, doc_id, **kw)

    monkeypatch.setattr(DocStore, "take_in", meanwhile)
    code, _, err = cli("copy", prices, "--to", "other")
    assert code != 0 and "try again" in err and not other.holds(prices)


@pytest.mark.parametrize("by_group", [False, True])
def test_a_page_closed_there_stays_closed_when_it_is_copied_again(places, by_group):
    main, other = places
    prices = page(main, "prices")
    pack = main.make_group("Pack", [prices])["id"]
    ok("copy", pack, "--to", "other")
    other.publish(title="prices", text="theirs", replace=prices, tags=["private"])
    _, err = ok("copy", pack if by_group else prices, "--to", "other")
    assert not can_share(other, prices) and prices in err and "private" in err
    _, err = ok("copy", prices, "--to", "other")  # and the next time too
    assert not can_share(other, prices) and prices in err
    other.publish(title="prices", text="open", replace=prices, drop_tags=["private"])
    _, err = ok("copy", prices, "--to", "other")
    assert can_share(other, prices) and "private" not in err


def test_a_page_whose_record_there_nobody_can_read_arrives_closed(places):
    main, other = places
    prices = page(main, "prices")
    ok("copy", prices, "--to", "other")
    (other.target.root / "docs" / prices / "meta.json").write_text("{")
    _, err = ok("copy", prices, "--to", "other")
    assert not can_share(other, prices) and prices in err


@pytest.mark.parametrize("by", ["owner", "source"])
def test_a_room_keeps_out_of_an_index_what_is_kept_out_here(places, by):
    from annals.records import records

    main, _ = places
    room = DocStore(main.target.root.parent / "room")
    prices = page(main, "prices")
    tag(main, prices, "noindex")
    ref = prices if by == "owner" else page(main, "said", source={"of": prices})
    ok("copy", ref, "--to", "client")
    assert room.meta(ref)["tags"] == ["noindex"]
    assert not list(records(to="client"))
    tag(main, prices)
    ok("copy", ref, "--to", "client")
    assert room.meta(ref)["tags"] == []
    assert [r["id"] for r in records(to="client", include_derived=True)]


@pytest.mark.parametrize("by", ["owner", "publisher", "source"])
def test_a_private_page_sent_to_a_room_on_request_stays_out_of_an_index(places, by):
    from annals.records import records

    main, _ = places
    prices = page(main, "prices", tags=["private"] if by == "publisher" else [])
    ref = page(main, "said", source={"of": prices}) if by == "source" else prices
    if by != "publisher":
        tag(main, prices, "private")
    ok("copy", ref, "--to", "client", "--allow-private")
    assert not list(records(to="client", include_derived=True, skip_tags=["noindex"]))


def test_a_version_made_there_from_a_private_page_stays_closed(places):
    main, other = places
    prices, secret = page(main, "prices"), page(other, "secret", tags=["private"])
    ok("copy", prices, "--to", "other")
    other.publish(title="prices", text="x", replace=prices, source={"of": secret})
    assert not can_share(other, prices)
    _, err = ok("copy", prices, "--to", "other")
    assert not can_share(other, prices) and prices in err and "private" in err


def test_tagging_another_page_meanwhile_does_not_send_a_page_again(places, monkeypatch):
    main, other = places
    offer, prices = page(main, "offer"), page(main, "prices")
    main.publish(title="prices", text="second", replace=prices)
    take_in, times = DocStore.take_in, []

    def meanwhile(self, folder, doc_id, **kw):
        times.append(doc_id)
        tag(main, offer, f"t{len(times)}")
        return take_in(self, folder, doc_id, **kw)

    monkeypatch.setattr(DocStore, "take_in", meanwhile)
    ok("copy", prices, "--to", "other")
    assert times == [prices] and is_live(other, prices)


def test_a_page_in_the_bin_there_without_a_record_comes_back_closed(places):
    main, other = places
    prices = page(main, "prices")
    ok("copy", prices, "--to", "other")
    other.trash(prices)
    (other.target.root / "trash" / prices / "meta.json").unlink()
    _, err = ok("copy", prices, "--to", "other")
    assert not can_share(other, prices) and prices in err


@pytest.mark.parametrize("by_group", [False, True])
def test_an_outbox_says_what_it_cannot_see(places, tmp_path, by_group):
    main, _ = places
    prices = page(main, "prices")
    pack = main.make_group("Pack", [prices])["id"]
    to = ("--target", str(tmp_path / "out"), "--base-url", "https://a.test/far")
    ok("configure", "--to", "far", *to, "--outbox")
    _, err = ok("copy", pack if by_group else prices, "--to", "far")
    assert "outbox" in err and "withdrawn or closed" in err


@pytest.mark.parametrize("to", ["other", "client"])
@pytest.mark.parametrize("how", ["tag", "replace", "both"])
@pytest.mark.parametrize("versions", ["as they are", None, 5])
def test_an_earlier_version_closed_as_it_travels_does_not_arrive_open(
    places, monkeypatch, to, how, versions
):
    main, other = places
    there = other if to == "other" else DocStore(main.target.root.parent / "room")
    pay, offer = page(main, "pay"), page(main, "offer")
    said = page(main, "said", source={"of": pay})
    main.publish(title="said", text="second", replace=said, source={})
    path = main.target.root / "docs" / said / "meta.json"
    meta = json.loads(path.read_text())
    meta.pop("carries", None)
    if versions is None:
        meta.pop("versions")
    elif versions == 5:
        meta["versions"] = 5
    path.write_text(json.dumps(meta))
    take_in, times = DocStore.take_in, []

    def meanwhile(self, folder, doc_id, **kw):
        if not times:
            times.append(1)
            if how != "replace":
                tag(main, pay if how == "tag" else offer, "private")
            if how != "tag":
                main.publish(title="pay", text="x", replace=pay, tags=["private"])
        return take_in(self, folder, doc_id, **kw)

    monkeypatch.setattr(DocStore, "take_in", meanwhile)
    ok("copy", said, "--to", to)
    past = there.target.root / "docs" / said / ".versions" / "1" / "meta.json"
    if to == "client":
        assert not past.exists()
    else:
        assert "private" in json.loads(past.read_text())["tags"]


def test_a_page_closed_there_by_the_owners_tag_on_its_source_stays_closed(places):
    main, other = places
    prices, secret = page(main, "prices"), page(other, "secret")
    ok("copy", prices, "--to", "other")
    other.publish(title="prices", text="x", replace=prices, source={"of": secret})
    tag(other, secret, "private")
    assert not can_share(other, prices)
    _, err = ok("copy", prices, "--to", "other")
    assert not can_share(other, prices) and prices in err


def test_the_owners_tag_there_on_the_page_itself_stays_the_owners(places):
    main, other = places
    prices = page(other, "prices")
    ok("configure", "--to", "home", "--target", str(main.target.root), "--base-url", "https://a.test/annals")  # fmt: skip
    ok("copy", prices, "--source", "other", "--to", "home")
    main.publish(title="prices", text="x", replace=prices)
    tag(main, prices, "private")
    ok("copy", prices, "--source", "other", "--to", "home")
    assert not can_share(main, prices)
    tag(main, prices)
    assert can_share(main, prices)


@pytest.mark.parametrize("to", ["other", "client"])
@pytest.mark.parametrize("record", ["[]", "null", "5", '{"tags": 5}', '{"tags": [5]}'])
def test_an_odd_record_of_an_earlier_version_stops_no_copy(places, to, record):
    main, _ = places
    there = DocStore(main.target.root.parent / ("room" if to == "client" else "other"))
    ref = page(main, "plan")
    main.publish(title="plan", text="second", replace=ref)
    past = main.target.root / "docs" / ref / ".versions"
    odd = json.loads(record)
    if isinstance(odd, dict):
        odd = {**json.loads((past / "1" / "meta.json").read_text()), **odd}
    (past / "1" / "meta.json").write_text(json.dumps(odd))
    (past / "stray.txt").write_text("x")
    ok("copy", ref, "--to", to)
    copied = there.target.root / "docs" / ref
    assert "second" in (copied / "document.md").read_text()
    if to == "client":
        assert not (copied / ".versions" / "1").exists()
        assert not (copied / ".versions" / "stray.txt").exists()
        return
    past = json.loads((copied / ".versions" / "1" / "meta.json").read_text())
    assert past == odd if not isinstance(odd, dict) else "private" in past["tags"]


def test_tags_there_that_cannot_be_read_close_only_what_they_could_be_about(places):
    main, other = places
    plain, made = page(main, "plain"), page(main, "made")
    ok("copy", plain, made, "--to", "other")
    other.publish(title="plain", text="x", replace=plain)
    other.publish(title="made", text="x", replace=made, source={"of": plain})
    (other.target.root / "tags").mkdir(exist_ok=True)
    (other.target.root / "tags" / "tags.json").write_text("{")
    ok("copy", plain, made, "--to", "other")
    (other.target.root / "tags" / "tags.json").unlink()
    assert can_share(other, plain) and not can_share(other, made)
