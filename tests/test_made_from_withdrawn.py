"""What was made from a page follows it into the bin: for a share, a room and a read token."""

import io
import json

import pytest
from fastapi.testclient import TestClient

from annals.__main__ import run
from annals.api import mk_api, mk_app
from annals.auth import BasicAuth
from annals.catalog import mk_catalog, purge_document
from annals.overview import combined_document
from annals.records import records, title_records
from annals.share import PrivateShareError, Shares, make_share, withdrawn_among
from annals.share_api import mk_share_api
from annals.sources import PUBLISHED, mk_key
from annals.store import DocStore, RoomStore
from annals.tokens import ReadTokens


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
    return tuple(DocStore(at[n]) for n in ("main", "other", "room"))


@pytest.fixture
def main(places):
    return places[0]


@pytest.fixture
def room(places):
    return places[2]


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    return run(list(argv), out=out, err=err), out.getvalue(), err.getvalue()


def ok(*argv):
    code, out, err = cli(*argv)
    assert code == 0, err
    return out, err


def page(store, word, **more):
    return store.publish(title=word, text=f"# {word}\n\ntext-{word}", **more)["id"]


def combined(store, *refs, title="Both"):
    return combined_document(store, [store.meta(i) for i in refs], title=title)["id"]


@pytest.fixture
def made(main):
    """Two open pages, one of both, an overview of one, and a group of them all."""
    offer, prices = page(main, "offer"), page(main, "prices")
    both = combined(main, offer, prices)
    said = page(main, "said", source={"of": prices, "of_version": 1})
    pack = main.make_group("Pack", [offer, prices, both, said])["id"]
    return {"offer": offer, "prices": prices, "both": both, "said": said, "pack": pack}


def visitor_reads(store, token, ref):
    client = TestClient(
        mk_share_api(shares=Shares(store, ttl_s=0)), base_url="https://s.test"
    )
    codes = {
        client.get(f"/{token}/{p}").status_code for p in (f"d/{ref}", f"docs/{ref}")
    }
    assert len(codes) == 1
    return codes == {200}


def room_shows(store, *refs):
    client = TestClient(mk_api(store=store, room=True))
    listed = {d["id"] for d in client.get("/docs").json()["docs"]}
    opened = {i for i in refs if client.get(f"/docs/{i}").status_code == 200}
    assert opened == listed & set(refs)
    return opened


def token_reads(store, group, ref):
    token, _ = ReadTokens(store).create(group, name="x")
    client = TestClient(mk_app(store=store, authorizer=BasicAuth("o", "pw")))
    client.headers["Authorization"] = f"Bearer {token}"
    return client.get(f"/annals/api/docs/{ref}").status_code == 200


# A share ----------------------------------------------------------------------------------


@pytest.mark.parametrize("ref", ["both", "said"])
@pytest.mark.parametrize("allow_private", [False, True])
def test_a_link_closes_when_a_source_is_binned_and_opens_when_it_is_back(
    main, made, ref, allow_private
):
    link = make_share(Shares(main), made[ref], allow_private=allow_private)["token"]
    whole = make_share(Shares(main), made["pack"], allow_private=allow_private)["token"]
    for token in (link, whole):
        assert visitor_reads(main, token, made[ref])
    main.trash(made["prices"])
    for token in (link, whole):
        assert not visitor_reads(main, token, made[ref])
    assert visitor_reads(main, whole, made["offer"])  # the rest of the group stays
    assert [
        r["token"]
        for r in Shares(main).with_closed(Shares(main).list())
        if r.get("closed")
    ] == [link]
    assert not token_reads(main, made["pack"], made[ref])  # one rule for the two
    main.restore(made["prices"])
    for token in (link, whole):
        assert visitor_reads(main, token, made[ref])


def test_a_link_made_before_links_recorded_who_shared_closes_too(main, made):
    token = make_share(Shares(main), made["both"])["token"]
    path = main.target.root / "shares" / f"{token}.json"
    record = json.loads(path.read_text())
    del record["allow_private"]
    path.write_text(json.dumps(record))
    assert visitor_reads(main, token, made["both"])
    main.trash(made["prices"])
    assert not visitor_reads(main, token, made["both"])


@pytest.mark.parametrize("ref", ["both", "said"])
def test_no_link_is_made_to_one_whose_source_is_in_the_bin(main, made, ref):
    main.trash(made["prices"])
    for more in ((), ("--allow-private",)):
        code, _, err = cli("share", made[ref], *more)
        assert code != 0 and "in the bin" in err and made["prices"] in err
    rec = make_share(Shares(main), made["pack"])  # a group goes without them
    assert set(rec["docs"]) == {made["offer"]}


def test_what_combines_a_page_that_was_deleted_stays_closed(main, made):
    token = make_share(Shares(main), made["both"])["token"]
    main.trash(made["prices"])
    purge_document(main, mk_catalog(main), made["prices"])
    assert not visitor_reads(main, token, made["both"])
    with pytest.raises(ValueError):
        make_share(Shares(main), made["both"])


def test_what_was_made_from_a_combined_page_follows_too(main, made):
    top = page(main, "top", source={"of": made["both"], "of_version": 1})
    token = make_share(Shares(main), top)["token"]
    assert visitor_reads(main, token, top)
    main.trash(made["prices"])
    assert not visitor_reads(main, token, top)


def test_a_new_version_of_a_combined_page_follows_what_it_was_made_from(main, made):
    main.publish(
        title="Both", text="# Both\n\nedited", tags=["report"], replace=made["both"]
    )
    token = make_share(Shares(main), made["both"])["token"]
    main.trash(made["prices"])
    assert not visitor_reads(main, token, made["both"])


def test_combining_again_leaves_the_binned_page_out(main, made):
    offer, more = made["offer"], page(main, "more")
    main.trash(made["prices"])
    again = combined(main, made["both"], more, title="Again")
    text = main.read_text(again)
    assert "text-offer" in text and "text-more" in text and "text-prices" not in text
    assert main.meta(again)["source"]["combines"] == [offer, more]
    assert make_share(Shares(main), again)


# A room -----------------------------------------------------------------------------------


@pytest.mark.parametrize("ref", ["both", "said"])
def test_a_room_closes_what_was_made_from_a_page_withdrawn_there(main, room, made, ref):
    ok("copy", made["pack"], "--to", "client")
    assert room_shows(room, *made.values()) == set(made.values()) - {made["pack"]}
    link = Shares(room).create(made[ref])["token"]
    ok("trash", made["prices"], "--to", "client")
    assert room_shows(room, *made.values()) == {made["offer"]}
    assert not visitor_reads(room, link, made[ref])
    ok("purge", made["prices"], "--to", "client")
    assert room_shows(room, *made.values()) == {made["offer"]}
    assert not visitor_reads(room, link, made[ref])


def test_a_room_is_not_told_what_a_page_was_made_from(main, room, made):
    ok("copy", made["both"], "--to", "client")
    text = "".join(p.read_text() for p in room.target.root.glob("docs/*/meta.json"))
    assert made["prices"] not in text and made["offer"] not in text
    client = TestClient(mk_api(store=room, room=True))
    assert "made_of" in text and "made_of" not in client.get("/docs").text


def test_a_group_copied_to_a_room_leaves_out_what_holds_a_withdrawn_page(
    main, room, made
):
    ok("copy", made["pack"], "--to", "client")
    ok("trash", made["prices"], "--to", "client")
    _, err = ok("copy", made["pack"], "--to", "client")
    assert room_shows(room, *made.values()) == {made["offer"]}
    assert all(made[k] in err for k in ("prices", "both", "said"))


@pytest.mark.parametrize("binned_at", ["here", "there"])
@pytest.mark.parametrize("ref", ["both", "said"])
@pytest.mark.parametrize("to", ["client", "other"])
def test_one_that_holds_a_binned_page_is_not_copied_by_itself(
    places, made, binned_at, ref, to
):
    main, other, room = places
    there = room if to == "client" else other
    ok("copy", made["pack"], "--to", to)
    ok("trash", made[ref], "--to", to)
    (main if binned_at == "here" else there).trash(made["prices"])
    code, _, err = cli("copy", made[ref], "--to", to)
    assert code != 0 and "in the bin" in err and made["prices"] in err
    assert there.meta(made[ref])["in_trash"]
    ok("restore", made["prices"], *([] if binned_at == "here" else ["--to", to]))
    ok("copy", made[ref], "--to", to)
    assert not there.meta(made[ref])["in_trash"]


@pytest.mark.parametrize("to", ["client", "other"])
def test_what_was_left_out_for_its_source_goes_once_that_is_back(main, made, to):
    main.trash(made["prices"])
    _, err = ok("copy", made["pack"], "--to", to)
    assert made["both"] in err and made["said"] in err
    main.restore(made["prices"])
    said = json.loads(ok("copy", made["pack"], "--to", to, "--json")[0])
    assert {d["id"] for d in said["docs"]} == {made[k] for k in ("offer", "prices", "both", "said")}  # fmt: skip
    assert "left_out" not in said


def test_an_earlier_version_in_a_room_follows_what_it_was_made_from(main, room, made):
    plan = page(main, "plan", source={"of": made["prices"], "of_version": 1})
    ok("copy", made["prices"], plan, "--to", "client")
    main.publish(title="plan", text="# plan", replace=plan, drop_tags=["private"])
    ok("copy", plan, "--to", "client")
    assert room_shows(room, plan)
    ok("trash", made["prices"], "--to", "client")
    client = TestClient(mk_api(store=room, room=True))
    assert client.get(f"/docs/{plan}@1").status_code == 404
    assert room_shows(room, plan) == {plan}


# A source nobody can read -----------------------------------------------------------------


@pytest.mark.parametrize("record", [None, "", "{", "null", "[]", b"\xff\xfe"])
def test_what_was_made_from_a_source_nobody_can_read_counts_as_private(main, record):
    offer, pay = page(main, "offer"), page(main, "pay", tags=["private"])
    both = combined(main, offer, pay)
    said = page(main, "said", source={"of": pay, "of_version": 1})
    path = main.target.root / "docs" / pay / "meta.json"
    good = path.read_bytes()
    if record is None:
        path.unlink()
    else:
        path.write_bytes(record if isinstance(record, bytes) else record.encode())
    for ref in (both, said):
        with pytest.raises(PrivateShareError):
            make_share(Shares(main), ref)
    path.write_bytes(good.replace(b'"private"', b""))
    assert make_share(Shares(main), said)


@pytest.mark.parametrize("ref", ["both", "said"])
@pytest.mark.parametrize("record", [None, "", "{", "null", "[]"])
def test_one_in_the_bin_is_there_whatever_its_record_says(main, made, ref, record):
    main.trash(made["prices"])
    path = main.target.root / "trash" / made["prices"] / "meta.json"
    path.unlink() if record is None else path.write_text(record)
    with pytest.raises(ValueError, match="in the bin"):
        make_share(Shares(main), made[ref], allow_private=True)
    client = TestClient(mk_api(store=main, room=True))
    assert client.get(f"/docs/{made[ref]}").status_code == 404
    assert client.get(f"/docs/{made['offer']}").status_code == 200


# Deleted, and copied back -----------------------------------------------------------------


def test_a_page_deleted_and_copied_back_has_no_open_link(places):
    main, other, _ = places
    offer, pay = page(main, "offer"), page(main, "pay")
    pack = main.make_group("Pack", [offer, pay])["id"]
    ok("copy", pay, "--to", "other")
    own = make_share(Shares(main), pay)["token"]
    ofall = make_share(Shares(main), pack, password="a long password")["token"]
    kept = make_share(Shares(main), offer)["token"]
    main.trash(pay)
    ok("purge", pay)
    here = ("--target", str(main.target.root), "--base-url", "https://a.test/annals")
    ok("configure", "--to", "home", *here)
    ok("copy", pay, "--to", "home", "--source", "other")
    assert not main.meta(pay)["in_trash"]
    assert Shares(main).status(own)[0] == "missing"
    state, record = Shares(main).status(ofall)
    assert state == "ok" and set(record["docs"]) == {offer} and record.get("password")
    assert visitor_reads(main, kept, offer)
    assert make_share(Shares(main), pay)  # a new one can be made


# The index --------------------------------------------------------------------------------


def test_the_index_follows_what_a_page_was_made_from_whatever_its_tags(main):
    offer, pay = page(main, "offer"), page(main, "pay", tags=["private"])
    both = combined(main, offer, pay)
    text = "# Both\n\ntext-offer text-pay"
    main.publish(title="Both", text=text, tags=["report"], replace=both)
    root = str(main.target.root)
    for made in (records(target=root), title_records(target=root)):
        assert {r["id"] for r in made} == {offer}


def test_the_index_takes_an_open_page_made_from_open_ones(main):
    offer = page(main, "offer")
    plan = page(main, "plan", source={"of": offer, "of_version": 1})
    found = {r["id"] for r in records(target=str(main.target.root))}
    assert found == {offer, plan}


# The owner's tag, for the record of the copy ----------------------------------------------


def test_a_private_page_in_a_room_by_the_owners_word_is_shown(main, room):
    pay = page(main, "pay")
    mk_catalog(main).set_tags(mk_key(PUBLISHED, pay), ["private"])
    both = combined(main, page(main, "offer"), pay)
    ok("copy", both, "--to", "client", "--allow-private")
    assert room_shows(room, both) == {both}


@pytest.mark.parametrize("record", [None, "{", "null", "[]", '{"title": "\xff"}'])
def test_read_ahead_a_source_nobody_can_read_counts_as_private_too(main, record):
    from annals.store import UNKNOWN_PARENT, meta_reader

    offer, pay = page(main, "offer"), page(main, "pay")
    path = main.target.root / "docs" / pay / "meta.json"
    path.unlink() if record is None else path.write_bytes(record.encode("latin-1"))
    read = meta_reader(main)
    read.prime([offer, pay, "20260101-000000-nope-ab12"])
    assert read(offer)["id"] == offer and read("20260101-000000-nope-ab12") is None
    assert read(pay)["tags"] == UNKNOWN_PARENT["tags"]


# Copies that travel on, chains and damaged records ----------------------------------------


@pytest.mark.parametrize("by_group", [False, True])
def test_a_copy_that_comes_home_does_not_open_what_was_closed_there(
    places, made, by_group
):
    main, other, _ = places
    token = make_share(Shares(main), made["both"])["token"]
    ok("copy", made["both"], "--to", "other")
    main.trash(made["prices"])
    purge_document(main, mk_catalog(main), made["prices"])
    assert visitor_reads(main, token, made["both"]) is False
    ref = other.make_group("Back", [made["both"]])["id"] if by_group else made["both"]
    ok("configure", "--to", "home", "--target", str(main.target.root), "--base-url", "https://a.test/annals")  # fmt: skip
    code, _, err = cli("copy", ref, "--source", "other", "--to", "home")
    assert code == (0 if by_group else 1) and made["prices"] in err
    assert visitor_reads(main, token, made["both"]) is False


@pytest.mark.parametrize("ref", ["both", "said"])
def test_a_room_knows_a_source_the_copy_came_without(places, made, ref):
    main, other, room = places
    ok("copy", made["prices"], "--to", "client")
    ok("copy", made[ref], "--to", "other")
    ok("copy", made[ref], "--source", "other", "--to", "client")
    client = TestClient(mk_api(store=room, room=True))
    assert client.get(f"/docs/{made[ref]}").status_code == 200
    room.trash(made["prices"])
    assert client.get(f"/docs/{made[ref]}").status_code == 404
    code, _, err = cli("copy", made[ref], "--source", "other", "--to", "client")
    assert code != 0 and made["prices"] in err
    room.restore(made["prices"])
    assert client.get(f"/docs/{made[ref]}").status_code == 200


@pytest.mark.parametrize("tags", [(), ("report",)])
def test_the_index_leaves_out_what_was_made_from_a_binned_page(main, made, tags):
    if tags:
        both = main.meta(made["both"])
        main.publish(title="Both", text="b", replace=made["both"], tags=list(tags), source=both["source"])  # fmt: skip
    root = str(main.target.root)

    def indexed():
        return {r["id"] for r in records(target=root, include_derived=True)}

    assert {made["both"], made["said"]} <= indexed()
    main.trash(made["prices"])
    assert indexed() == {made["offer"]}
    assert {r["id"] for r in title_records(target=root)} == {made["offer"]}


@pytest.mark.parametrize("record", ["{}", '{"title": "x"}'])
@pytest.mark.parametrize("ref", ["both", "said"])
def test_a_record_without_an_id_is_one_nobody_can_read(main, made, ref, record):
    token = make_share(Shares(main), made[ref], allow_private=True)["token"]
    main.trash(made["prices"])
    (main.target.root / "trash" / made["prices"] / "meta.json").write_text(record)
    assert visitor_reads(main, token, made[ref]) is False
    assert room_shows(main, made["offer"], made[ref]) == {made["offer"]}
    root = str(main.target.root)
    assert made[ref] not in {
        r["id"] for r in records(target=root, include_derived=True)
    }


def test_a_room_copy_passed_on_is_followed_down_the_chain(places, made):
    main, other, room = places
    ok("copy", made["both"], made["prices"], "--to", "client")
    ok("configure", "--to", "from-room", "--target", str(room.target.root), "--base-url", "https://a.test/client")  # fmt: skip
    ok("copy", made["both"], made["prices"], "--source", "from-room", "--to", "other")
    top = combined(other, made["both"], page(other, "more"), title="Top")
    said = page(other, "heard", source={"of": made["both"], "of_version": 1})
    assert make_share(Shares(other), top) and make_share(Shares(other), said)
    other.trash(made["prices"])
    for ref in (made["both"], top, said):
        with pytest.raises(ValueError, match="in the bin"):
            make_share(Shares(other), ref)
    other.restore(made["prices"])
    assert make_share(Shares(other), top)


def test_a_page_between_that_nobody_can_read_closes_what_came_of_it(main, made):
    top = combined(main, made["both"], page(main, "more"), title="Top")
    token = make_share(Shares(main), top, allow_private=True)["token"]
    path = main.target.root / "docs" / made["both"] / "meta.json"
    good = path.read_text()
    main.trash(made["prices"])
    path.write_text("{")
    assert visitor_reads(main, token, top) is False
    path.write_text(good)
    main.restore(made["prices"])
    assert visitor_reads(main, token, top) is True


def test_a_room_looks_at_its_bin_once_for_a_whole_listing(
    main, room, made, monkeypatch
):
    ok("copy", made["pack"], "--to", "client")
    asked, taken_out = [], DocStore.taken_out
    monkeypatch.setattr(
        DocStore, "taken_out", lambda self: asked.append(1) or taken_out(self)
    )
    view = RoomStore(DocStore(room.target.root))
    assert len(view.list()) == 4 and len(asked) == 1
    assert len(view.list_groups()[0]["docs"]) == 4 and len(asked) == 2
    room.trash(made["prices"])  # the next look sees it
    assert [m["id"] for m in view.list()] == [made["offer"]]


def test_restoring_in_a_room_says_what_is_still_closed(main, room, made):
    ok("copy", made["pack"], "--to", "client")
    ok("trash", made["both"], made["prices"], "--to", "client")
    out, err = ok("restore", made["both"], "--to", "client")
    assert "not open yet" in out + err and "can open" not in out + err
    assert room_shows(room, made["both"]) == set()
    out, err = ok("restore", made["prices"], "--to", "client")
    assert "can open" in out + err and room_shows(room, made["both"]) == {made["both"]}


@pytest.mark.parametrize("to", ["other", "client"])
def test_a_page_made_again_here_replaces_its_closed_copy(places, made, to):
    """What the refusals say to do is done, and works."""
    main, other, room = places
    ok("copy", made["pack"], "--to", to)
    there = DocStore((other if to == "other" else room).target.root)
    there.trash(made["prices"])
    code, _, err = cli("copy", made["pack"], "--to", to)
    assert code == 0 and made["both"] in err and "still open there" not in err
    main.trash(made["prices"])
    code, _, err = cli("copy", made["both"], "--to", to)
    assert code != 0 and made["prices"] in err
    main.publish(title="Both", text="only the offer", replace=made["both"], source={"of": made["offer"]}, drop_tags=["private"])  # fmt: skip
    ok("copy", made["both"], "--to", to)
    assert there.meta(made["both"])["version"] == main.meta(made["both"])["version"]
    if to == "client":
        assert room_shows(there, made["both"]) == {made["both"]}


def test_a_copy_an_earlier_version_made_opens_once_copied_again(places, made):
    main, other, _ = places
    ok("copy", made["both"], "--to", "other")
    path = other.target.root / "docs" / made["both"] / "meta.json"
    meta = json.loads(path.read_text())
    for field in ("away", "copied"):
        meta.pop(field, None)
    path.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="copy it here again"):
        make_share(Shares(other), made["both"])
    ok("copy", made["both"], "--to", "other")
    assert make_share(Shares(other), made["both"])


def test_a_page_named_with_what_it_was_made_from_goes_back_from_room_to_room(
    places, made
):
    main, other, room = places
    ok("copy", made["both"], made["prices"], "--to", "client")
    second = DocStore(room.target.root.parent / "second")
    ok("configure", "--to", "second", "--target", str(second.target.root), "--base-url", "https://a.test/second", "--room")  # fmt: skip
    ok("copy", made["both"], made["prices"], "--source", "client", "--to", "second")
    second.trash(made["prices"])
    code, _, _ = cli("copy", made["both"], "--source", "client", "--to", "second")
    assert code != 0
    ok("copy", made["both"], made["prices"], "--source", "client", "--to", "second")
    assert room_shows(second, made["both"], made["prices"]) == {made["both"], made["prices"]}  # fmt: skip


def test_a_live_record_without_an_id_stops_no_index(main, made):
    (main.target.root / "docs" / made["said"] / "meta.json").write_text(
        '{"title": "x"}'
    )
    found = {r["id"] for r in records(target=str(main.target.root))}
    assert made["offer"] in found and made["said"] not in found


def home(main):
    ok("configure", "--to", "home", "--target", str(main.target.root), "--base-url", "https://a.test/annals")  # fmt: skip


@pytest.mark.parametrize("by_group", [False, True])
def test_a_copy_edited_elsewhere_comes_home_no_more_open_than_it_was(places, by_group):
    main, other, _ = places
    prices = page(main, "prices")
    both = combined(main, page(main, "offer"), prices)
    token = make_share(Shares(main), both)["token"]
    ok("copy", both, "--to", "other")
    main.trash(prices)
    purge_document(main, mk_catalog(main), prices)
    text = other.read_text(both) + "\nedited"
    other.publish(title="Both", text=text, replace=both, tags=["report"])
    ref = other.make_group("Back", [both])["id"] if by_group else both
    home(main)
    code, _, err = cli("copy", ref, "--source", "other", "--to", "home")
    assert code == (0 if by_group else 1) and prices in err
    assert visitor_reads(main, token, both) is False


@pytest.mark.parametrize("by_group", [False, True])
def test_a_copy_stays_closed_where_the_page_it_was_made_from_was_deleted(
    places, by_group
):
    main, other, _ = places
    home(main)
    prices = page(other, "prices")
    ok("copy", prices, "--source", "other", "--to", "home")
    both = combined(main, page(main, "offer"), prices)
    ok("copy", both, "--to", "other")
    token = make_share(Shares(other), both)["token"]
    other.trash(prices)
    purge_document(other, mk_catalog(other), prices)
    ref = main.make_group("G", [both])["id"] if by_group else both
    code, _, err = cli("copy", ref, "--to", "other")
    assert code == (0 if by_group else 1) and prices in err
    assert visitor_reads(other, token, both) is False
    ok("copy", both, prices, "--to", "other")  # with it, both are there again
    assert visitor_reads(other, token, both) is True


def purge(store, ref):
    store.trash(ref)
    purge_document(store, mk_catalog(store), ref)


@pytest.mark.parametrize("by_group", [False, True])
def test_a_copy_that_does_not_say_what_it_came_without_is_made_again(
    places, made, by_group
):
    main, other, _ = places
    ok("copy", made["both"], "--to", "other")
    path = other.target.root / "docs" / made["both"] / "meta.json"
    meta = json.loads(path.read_text())
    assert "copied" in meta and meta.pop("away")
    path.write_text(json.dumps(meta))
    ref = main.make_group("G", [made["both"]])["id"] if by_group else made["both"]
    ok("copy", ref, "--to", "other")
    assert make_share(Shares(other), made["both"])


def test_every_copy_says_what_it_came_without(places, made):
    main, other, _ = places
    ok("copy", made["pack"], "--to", "other")
    assert {i: other.meta(made[i])["away"] for i in ("offer", "both")} == {
        "offer": [],
        "both": [],
    }


@pytest.mark.parametrize("by_group", [False, True])
@pytest.mark.parametrize("via", ["other", "client"])
def test_a_page_edited_where_it_was_copied_with_its_source_comes_home_closed(
    places, via, by_group
):
    main, other, room = places
    there = other if via == "other" else room
    prices = page(main, "prices")
    both = combined(main, page(main, "offer"), prices)
    token = make_share(Shares(main), both)["token"]
    ok("copy", both, prices, "--to", via)
    purge(main, prices)
    text = there.read_text(both) + "\nedited"
    there.publish(title="Both", text=text, replace=both, tags=["report"])
    home(main)
    ref = there.make_group("Back", [both])["id"] if by_group else both
    code, _, err = cli("copy", ref, "--source", via, "--to", "home")
    assert code == (0 if by_group else 1) and prices in err
    assert visitor_reads(main, token, both) is False


def test_a_page_made_again_without_the_source_goes_through_another_annals(places, made):
    main, other, room = places
    third = DocStore(main.target.root.parent / "third")
    ok("configure", "--to", "third", "--target", str(third.target.root), "--base-url", "https://a.test/third")  # fmt: skip
    ok("copy", made["pack"], "--to", "third")
    third.trash(made["prices"])
    main.publish(title="Both", text="only the offer", replace=made["both"], source={"of": made["offer"]}, drop_tags=["private"])  # fmt: skip
    ok("copy", made["both"], made["offer"], "--to", "other")
    ok("copy", made["both"], "--source", "other", "--to", "third")
    assert "only the offer" in third.read_text(made["both"])


@pytest.mark.parametrize("via", ["other", "client"])
def test_a_copy_redacted_where_it_was_copied_comes_home(places, via):
    """The version made there says by name that it holds nothing of what was private."""
    main, other, room = places
    there = other if via == "other" else room
    prices = page(main, "prices")
    both = combined(main, page(main, "offer"), prices)
    ok("copy", both, "--to", via)
    purge(main, prices)
    there.publish(title="Both", text="nothing of it", replace=both, drop_tags=["private"])  # fmt: skip
    home(main)
    ok("copy", both, "--source", via, "--to", "home")
    assert "nothing of it" in main.read_text(both)
    assert make_share(Shares(main), both)


def test_a_copy_edited_there_still_says_that_it_came_whole(places):
    main, other, _ = places
    prices = page(main, "prices")
    offer = page(main, "offer")
    both = combined(main, offer, prices)
    ok("copy", both, prices, offer, "--to", "other")  # fmt: skip
    other.publish(title="Both", text=other.read_text(both) + "\nedited", replace=both)
    token = make_share(Shares(other), both)["token"]
    purge(other, prices)
    assert visitor_reads(other, token, both) is False
    code, _, err = cli("copy", both, "--to", "other")
    assert code == 1 and prices in err
    assert visitor_reads(other, token, both) is False


@pytest.fixture(params=["bin", "deleted", "one above"])
def redacted(request, places):
    """A page made again without a source that is withdrawn since: its first version holds it."""
    main, *_ = places
    offer, prices = page(main, "offer"), page(main, "prices")
    below = combined(main, offer, prices, title="Below")
    both = combined(main, *((below,) if request.param == "one above" else (offer, prices)))  # fmt: skip
    main.trash(prices)
    if request.param == "deleted":
        purge_document(main, mk_catalog(main), prices)
    main.publish(title="Both", text="clean", replace=both, drop_tags=["private"])
    return {"offer": offer, "prices": prices, "below": below, "both": both}


@pytest.mark.parametrize("flags", [[], ["--allow-private"]])
def test_a_room_gets_no_version_made_from_a_withdrawn_page(places, redacted, flags):
    main, _, room = places
    ok("copy", redacted["both"], "--to", "client", *flags)
    client = TestClient(mk_api(store=room, room=True))
    assert client.get(f"/docs/{redacted['both']}").status_code == 200
    assert client.get(f"/docs/{redacted['both']}@1").status_code == 404
    assert "prices" not in "".join(
        p.read_text() for p in room.target.root.rglob("*.md")
    )


def test_a_version_made_from_a_withdrawn_page_stays_closed_there_and_back(
    places, redacted
):
    main, other, _ = places
    home(main)
    past = f"{redacted['both']}@1"
    assert withdrawn_among(main, [past])
    ok("copy", redacted["both"], redacted["offer"], "--to", "other")
    assert withdrawn_among(other, [past]) and not withdrawn_among(other, [redacted["both"]])  # fmt: skip
    ok("copy", redacted["both"], "--source", "other", "--to", "home")
    assert withdrawn_among(main, [past]) and not withdrawn_among(main, [redacted["both"]])  # fmt: skip


def test_a_version_comes_along_again_once_its_source_is_back(places):
    main, other, room = places
    offer, prices = page(main, "offer"), page(main, "prices")
    both = combined(main, offer, prices)
    main.publish(title="Both", text="clean", replace=both, drop_tags=["private"])
    main.trash(prices)
    main.restore(prices)
    ok("copy", both, "--to", "other")
    ok("copy", both, "--to", "client")
    assert not withdrawn_among(other, [f"{both}@1"])  # it did not come: it is away
    client = TestClient(mk_api(store=room, room=True))
    assert client.get(f"/docs/{both}@1").status_code == 200


def test_a_source_binned_while_the_copy_is_made_closes_the_version(places, monkeypatch):
    from annals import tools

    main, _, room = places
    offer, prices = page(main, "offer"), page(main, "prices")
    both = combined(main, offer, prices)
    main.publish(title="Both", text="clean", replace=both, drop_tags=["private"])
    fetch, tries = tools._fetch_copy, []

    def slow(src, doc_id, folder):
        fetch(src, doc_id, folder)
        tries.append(doc_id)

    tag = tools._tag_as_closed

    def tag_then_bin(*args, **kwargs):
        tag(*args, **kwargs)
        if len(tries) == 1:
            main.trash(prices)

    monkeypatch.setattr(tools, "_fetch_copy", slow)
    monkeypatch.setattr(tools, "_tag_as_closed", tag_then_bin)
    ok("copy", both, "--to", "client")
    assert len(tries) == 2
    client = TestClient(mk_api(store=room, room=True))
    assert client.get(f"/docs/{both}@1").status_code == 404


@pytest.mark.parametrize("by_group", [False, True])
def test_a_version_closed_at_home_stays_so_when_a_copy_that_never_had_its_source_returns(places, by_group):  # fmt: skip
    main, other, _ = places
    home(main)
    offer, prices = page(main, "offer"), page(main, "prices")
    both = combined(main, offer, prices)
    ok("copy", both, "--to", "other")
    purge(main, prices)
    for store in (main, other):
        store.publish(title="Both", text="clean", replace=both, drop_tags=["private"])
    assert withdrawn_among(main, [f"{both}@1"])
    assert not withdrawn_among(other, [f"{both}@1"])
    ref = other.make_group("Back", [both])["id"] if by_group else both
    ok("copy", ref, "--source", "other", "--to", "home")
    assert withdrawn_among(main, [f"{both}@1"]) and not withdrawn_among(main, [both])


def redact(store, ref):
    store.publish(title="Clean", text="clean", replace=ref, drop_tags=["private"])


def withdraw(store, ref, how):
    store.trash(ref)
    if how == "deleted":
        purge_document(store, mk_catalog(store), ref)


def _overview(main, prices):
    return page(main, "said", source={"of": prices, "of_version": 1})


def _nested(main, prices):
    """Made from a combined page that was edited since, and does not come along."""
    below = combined(main, page(main, "offer"), prices, title="Below")
    main.publish(title="Below", text="edited text-prices", replace=below)
    return combined(main, below, page(main, "more"))


def _twice(main, prices):
    """Made from it, and from a page whose copy there came without it."""
    below = combined(main, page(main, "offer"), prices, title="Below")
    main.publish(title="Below", text="edited", replace=below)
    ok("copy", below, "--to", "other")
    return combined(main, below, prices)


@pytest.mark.parametrize(
    "make, how",
    [
        (_overview, "bin"),
        *((m, h) for m in (_nested, _twice) for h in ("bin", "deleted")),
    ],
)
def test_a_version_closed_here_is_closed_wherever_the_copy_goes_on_to(
    places, make, how
):
    main, other, room = places
    third = DocStore(main.target.root.parent / "third")
    ok("configure", "--to", "third", "--target", str(third.target.root), "--base-url", "https://a.test/third")  # fmt: skip
    prices = page(main, "prices")
    ref = make(main, prices)
    redact(main, ref)
    withdraw(main, prices, how)
    past = f"{ref}@1"
    assert withdrawn_among(main, [past])
    ok("copy", ref, "--to", "other")
    ok("copy", ref, "--source", "other", "--to", "third")
    ok("copy", ref, "--source", "other", "--to", "client", "--allow-private")
    assert withdrawn_among(other, [past]) and withdrawn_among(third, [past])
    client = TestClient(mk_api(store=room, room=True))
    assert client.get(f"/docs/{ref}").status_code == 200
    assert client.get(f"/docs/{past}").status_code == 404
    kept = (room.target.root / "docs" / ref / "meta.json").read_text()
    assert "closed_by" not in kept and "prices" not in kept
    if how == "bin":  # it is back: a new copy says so
        main.restore(prices)
        ok("copy", ref, "--to", "other")
        assert not withdrawn_among(other, [past])


@pytest.mark.parametrize("how", ["bin", "deleted"])
def test_a_version_closed_in_a_room_is_closed_where_it_is_copied_to(places, how):
    main, other, room = places
    prices = page(main, "prices")
    both = combined(main, page(main, "offer"), prices)
    redact(main, both)
    ok("copy", both, prices, "--to", "client")
    withdraw(room, prices, how)
    ok("copy", both, "--source", "client", "--to", "other")
    assert withdrawn_among(other, [f"{both}@1"]) and not withdrawn_among(other, [both])


@pytest.mark.parametrize("how", ["bin", "deleted"])
def test_a_page_follows_the_version_its_text_was_taken_from(places, how):
    """The page it combines was made again without the withdrawn one: its own text was not."""
    main, *_ = places
    prices = page(main, "prices")
    below = combined(main, page(main, "offer"), prices, title="Below")
    both = combined(main, below, page(main, "more"))
    redact(main, below)
    withdraw(main, prices, how)
    assert withdrawn_among(main, [both, below]) == [both]


def test_a_copy_from_a_room_leaves_the_versions_it_never_had(places):
    main, _, room = places
    home(main)
    prices = page(main, "prices")
    both = combined(main, page(main, "offer"), prices)
    redact(main, both)
    main.trash(prices)
    ok("copy", both, "--to", "client")
    ok("copy", both, "--source", "client", "--to", "home")
    assert withdrawn_among(main, [f"{both}@1"])
    main.restore(prices)
    assert "text-prices" in main.read_text(f"{both}@1")
    assert not withdrawn_among(main, [f"{both}@1"])
    assert [v["n"] for v in main.meta(both)["versions"]] == [1]
    ok("copy", both, "--to", "client")
    assert "text-prices" in room.read_text(f"{both}@1")


@pytest.mark.parametrize("text", ["{", "[]", '{"id": 1}', '{"id": "x", "tags": {"a": 1}}'])  # fmt: skip
def test_a_room_gets_no_version_whose_record_cannot_be_read(places, text):
    main, _, room = places
    own = page(main, "own")
    main.publish(title="own", text="second", replace=own)
    past = main.target.root / "docs" / own / ".versions" / "1" / "meta.json"
    past.write_text(text)
    ok("copy", own, "--to", "client", "--allow-private")
    client = TestClient(mk_api(store=room, room=True))
    assert client.get(f"/docs/{own}").status_code == 200
    assert client.get(f"/docs/{own}@1").status_code == 404


def test_a_source_deleted_at_home_closes_the_version_also_when_the_other_annals_has_it(places):  # fmt: skip
    main, other, _ = places
    home(main)
    prices = page(main, "prices")
    both = combined(main, page(main, "offer"), prices)
    ok("copy", both, prices, "--to", "other")
    purge(main, prices)
    redact(main, both)
    redact(other, both)
    ok("copy", both, "--source", "other", "--to", "home")
    assert withdrawn_among(main, [f"{both}@1"])
    for source, to in (("home", "other"), ("other", "home")):  # and once more round
        ok("copy", both, "--source", source, "--to", to)
    assert withdrawn_among(main, [f"{both}@1"])
    ok("copy", prices, "--source", "other", "--to", "home")  # it is back
    ok("copy", both, "--source", "other", "--to", "home")
    assert not withdrawn_among(main, [f"{both}@1"])


@pytest.fixture
def cleaned(places):
    """A page made again without one of its sources, which is open still."""
    main, *_ = places
    home(main)
    prices = page(main, "prices")
    both = combined(main, page(main, "offer"), prices)
    redact(main, both)
    return both, prices


@pytest.mark.parametrize("via", ["client", "other"])
def test_a_version_closed_at_home_stays_so_when_the_copy_returns(places, cleaned, via):
    main, other, room = places
    both, prices = cleaned
    ok("copy", both, "--to", via)
    purge(main, prices)
    for _ in range(2):
        ok("copy", both, "--source", via, "--to", "home")
        assert withdrawn_among(main, [f"{both}@1"])
    ok("configure", "--to", "second", "--target", str(main.target.root.parent / "second"), "--base-url", "https://a.test/second", "--room")  # fmt: skip
    ok("copy", both, "--to", "second")
    assert not list((main.target.root.parent / "second").rglob("combined.md"))


def test_a_version_open_at_home_stays_so_when_a_room_closed_it(places, cleaned):
    main, _, room = places
    both, prices = cleaned
    ok("copy", both, prices, "--to", "client")
    room.trash(prices)
    ok("copy", both, "--source", "client", "--to", "home")
    assert not withdrawn_among(main, [f"{both}@1"])
    main.trash(prices)
    assert withdrawn_among(main, [f"{both}@1"])


@pytest.mark.parametrize("text", ["{", "[]", '{"id": "x", "versions": [{"n": "1"}, {"n": []}, 5]}'])  # fmt: skip
def test_a_copy_from_a_room_repairs_a_page_whose_record_is_damaged(
    places, cleaned, text
):
    main, _, room = places
    both, _ = cleaned
    ok("copy", both, "--to", "client")
    (main.target.root / "docs" / both / "meta.json").write_text(text)
    ok("copy", both, "--source", "client", "--to", "home")
    assert main.read_text(both) == "clean" and main.meta(both)["id"] == both


def test_a_copy_from_a_room_keeps_what_the_owner_closed_a_version_with(places):
    main, _, room = places
    home(main)
    own = page(main, "own")
    ok("copy", own, "--to", "client")
    tags, key = mk_catalog(main).tags, mk_key(PUBLISHED, own)
    tags[key] = ["private"]
    main.publish(title="own", text="second", replace=own)
    tags[key] = []
    ok("copy", own, "--to", "client", "--allow-private")
    ok("copy", own, "--source", "client", "--to", "home")
    [first] = main.meta(own)["versions"]
    assert first["owner_tags"] == ["private"]


def test_a_version_of_a_private_page_stays_closed_when_the_copy_returns_from_a_room(places, cleaned):  # fmt: skip
    main, _, room = places
    both, prices = cleaned
    ok("copy", both, prices, "--to", "client")
    mk_catalog(main).set_tags(mk_key(PUBLISHED, prices), ["private"])
    room.trash(prices)
    ok("copy", both, "--source", "client", "--to", "home")
    ok("configure", "--to", "second", "--target", str(main.target.root.parent / "second"), "--base-url", "https://a.test/second", "--room")  # fmt: skip
    ok("copy", both, "--to", "second")
    assert not list((main.target.root.parent / "second").rglob("combined.md"))


def test_a_damaged_record_loses_no_version_and_opens_none(places):
    main, _, room = places
    home(main)
    own = page(main, "own")
    tags, key = mk_catalog(main).tags, mk_key(PUBLISHED, own)
    tags[key] = ["private"]
    main.publish(title="own", text="second", replace=own)
    tags[key] = []
    ok("copy", own, "--to", "client")
    assert not room.target.exists(f"docs/{own}/.versions/1")
    (main.target.root / "docs" / own / "meta.json").write_text("{")
    ok("copy", own, "--source", "client", "--to", "home")
    assert "text-own" in main.read_text(f"{own}@1")
    main.publish(title="own", text="third", replace=own, drop_tags=["private", "noindex"])  # fmt: skip
    ok("copy", own, "--to", "client")
    assert room.read_text(own) == "third"
    assert not room.target.exists(f"docs/{own}/.versions/1")


def test_another_text_under_the_same_number_is_the_one_of_the_copy(places):
    main, _, room = places
    home(main)
    own = page(main, "own")
    ok("copy", own, "--to", "client")
    for store, words in ((main, "from home"), (room, "from the room")):
        store.publish(title="own", text=words, replace=own)
        store.publish(title="own", text=f"{words}, again", replace=own)
    ok("copy", own, "--source", "client", "--to", "home")
    assert main.read_text(own) == "from the room, again"
    assert main.read_text(f"{own}@2") == "from the room"
    assert "text-own" in main.read_text(f"{own}@1")
