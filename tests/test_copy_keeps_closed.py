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


# The owner's tags -------------------------------------------------------------------------


@pytest.mark.parametrize("closes", ["private", "Private", "noindex"])
def test_the_owners_tag_goes_with_the_copy(places, closes):
    main, other = places
    pay = page(main, "pay", tags=["report"])
    tag(main, pay, closes, "mine")
    ok("copy", pay, "--to", "other")
    assert other.meta(pay)["tags"] == [closes.casefold(), "report"]
    assert can_share(other, pay) == (closes == "noindex")
    assert main.meta(pay)["tags"] == ["report"]  # the publisher's record here is as it was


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
    kept = json.loads((other.target.root / "docs" / pay / ".versions/1/meta.json").read_text())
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


def test_tags_nobody_can_read_stop_the_copy(places):
    main, other = places
    pay = page(main, "pay")
    tag(main, pay, "private")
    (main.target.root / "tags" / "tags.json").write_text("{")
    code, _, err = cli("copy", pay, "--to", "other")
    assert code != 0 and "cannot read the owner's tags" in err and not other.holds(pay)
