"""``annals still-open``: what another annals or a room shows and is withdrawn or closed here."""

import json
import os
import shutil
import subprocess

import pytest

from annals.catalog import mk_catalog, purge_document
from annals.share import Shares, make_share
from annals.sources import PUBLISHED, mk_key
from annals.store import DocStore
from test_made_from_withdrawn import cli, combined, ok, page, places  # noqa: F401


@pytest.fixture
def all_open(places):  # noqa: F811
    """Copies of several pages in the room and in the other annals, all open everywhere."""
    main, other, room = places
    ids = {n: page(main, f"secret-{n}") for n in ("fine", "bin", "gone", "tag", "old", "odd")}  # fmt: skip
    ids["both"] = combined(main, ids["fine"], ids["bin"])
    main.publish(title="old", text="second", replace=ids["old"])
    ids["pack"] = main.make_group("Pack", list(ids.values()))["id"]
    ok("copy", ids["pack"], "--to", "client")
    ok("copy", ids["pack"], "--to", "other")
    return main, other, room, ids


def close(main, ids):
    main.trash(ids["bin"])
    main.trash(ids["gone"])
    purge_document(main, mk_catalog(main), ids["gone"])
    mk_catalog(main).set_tags(mk_key(PUBLISHED, ids["tag"]), ["Private"])
    past = main.target.root / "docs" / ids["old"] / ".versions" / "1" / "meta.json"
    past.write_text(json.dumps({**json.loads(past.read_text()), "tags": ["private"]}))
    (main.target.root / "docs" / ids["odd"] / "meta.json").write_text("{")


def listing(to, *more):
    out, err = ok("still-open", "--to", to, *more)
    assert "secret" not in (out + err).replace(
        "-secret-", ""
    )  # ids and states, no titles
    return {p["id"]: p["why"] for p in json.loads(out)["pages"]}


def everything(store):
    root = store.target.root
    files = (p for p in root.rglob("*") if p.is_file())
    # the search index in ``cache`` is the catalog's of this test, closed when it likes
    return {
        str(p): p.read_bytes() for p in files if p.relative_to(root).parts[0] != "cache"
    }


@pytest.mark.parametrize("to", ["client", "other"])
def test_what_is_open_there_and_closed_here_is_listed_with_its_state(all_open, to):
    main, other, room, ids = all_open
    assert listing(to) == {}
    close(main, ids)
    before = [everything(s) for s in (main, other, room)]
    found = listing(to)
    assert found == {
        ids["bin"]: ["it is in the bin here"],
        ids["gone"]: ["deleted here"],
        ids["tag"]: ["private here"],
        f"{ids['old']}@1": ["private here"],
        ids["odd"]: ["its record cannot be read here"],
        ids["both"]: [f"made from {ids['bin']}"],
    }
    for store, was in zip((main, other, room), before):  # it changes nothing
        now = everything(store)
        assert sorted(now) == sorted(was) and now == was


def test_what_was_withdrawn_there_too_is_not_listed(all_open):
    main, other, room, ids = all_open
    close(main, ids)
    for name in ("bin", "gone", "tag", "old", "odd"):
        ok("trash", ids[name], "--to", "client")
    assert listing("client") == {}
    assert listing("other")


def test_a_page_of_a_room_tagged_private_there_is_listed(all_open):
    main, other, room, ids = all_open
    for store in (room, other):
        path = store.target.root / "docs" / ids["fine"] / "meta.json"
        path.write_text(
            json.dumps({**json.loads(path.read_text()), "tags": ["private"]})
        )
    assert listing("client") == {ids["fine"]: ["private there, which closes nothing in a room"]}  # fmt: skip
    assert listing("other") == {}  # there it is closed


def test_a_page_published_only_there_is_not_here(all_open):
    main, other, room, ids = all_open
    own = page(room, "own")
    assert listing("client") == {}
    assert json.loads(ok("still-open", "--to", "client")[0])["only_there"] == [own]


def test_tags_that_cannot_be_read_are_an_error_not_an_empty_list(all_open):
    main, other, room, ids = all_open
    (main.target.root / "tags").mkdir(exist_ok=True)
    (main.target.root / "tags" / "tags.json").write_text("{")
    code, out, err = cli("still-open", "--to", "client")
    assert code != 0 and not out and "tags" in err


def test_a_record_there_that_cannot_be_read_is_listed(all_open):
    main, other, room, ids = all_open
    (room.target.root / "docs" / ids["fine"] / "meta.json").write_text('{"title": "x"}')
    assert listing("client")[ids["fine"]] == ["its record cannot be read there"]


def test_the_same_place_or_an_outbox_is_refused(places, tmp_path):  # noqa: F811
    code, _, err = cli("still-open", "--to", "client", "--source", "client")
    assert code != 0 and "same place" in err
    ok("configure", "--to", "box", "--target", str(tmp_path / "box"), "--base-url", "https://a.test/box", "--outbox")  # fmt: skip
    code, _, err = cli("still-open", "--to", "box")
    assert code != 0 and "outbox" in err


def test_the_version_that_is_shown_there_is_the_one_judged(all_open):
    """Closed here, made again clean and opened: the room has the version that was closed."""
    main, other, room, ids = all_open
    main.publish(title="fine", text="x", replace=ids["fine"], tags=["private"])
    past = main.target.root / "docs" / ids["fine"] / ".versions" / "1" / "meta.json"
    past.write_text(json.dumps({**json.loads(past.read_text()), "tags": ["private"]}))
    main.publish(title="fine", text="clean", replace=ids["fine"], drop_tags=["private"])
    assert listing("client") == {
        ids["fine"]: ["it shows version 1: private here"],
        ids["both"]: ["private here"],  # it was made from that version
    }


@pytest.mark.parametrize("fields, ref, said", [
    ({"versions": None}, "@1", ""),
    ({"version": 1, "versions": []}, "", "it shows version 1: "),
])  # fmt: skip
def test_an_earlier_version_its_record_does_not_name_is_judged(
    all_open, fields, ref, said
):
    main, other, room, ids = all_open
    path = room.target.root / "docs" / ids["old"] / "meta.json"
    path.write_text(
        json.dumps({**json.loads(path.read_text()), "version": 2, **fields})
    )
    past = main.target.root / "docs" / ids["old"] / ".versions"
    (past / "1" / "meta.json").write_text("{")
    unreadable = [f"{said}its record cannot be read here"]
    assert listing("client") == {ids["old"] + ref: unreadable}
    (past / "1").rename(main.target.root / "elsewhere")
    assert listing("client") == {ids["old"] + ref: [f"{said}not here"]}


def test_what_the_room_serves_at_its_next_reading_is_judged(all_open):
    main, other, room, ids = all_open
    docs = room.target.root / "docs"
    (docs / f".lock-{ids['bin']}").mkdir()
    (docs / ids["bin"]).rename(docs / f".lock-{ids['bin']}" / "old")
    (docs / ".copying-1-x").mkdir()  # a copy on its way is nothing yet
    pending = docs / f"{ids['gone']}.r20260101-000000-abc123"
    (docs / ids["gone"]).rename(pending)
    meta = json.loads((pending / "meta.json").read_text())
    (pending / "meta.json").write_text(json.dumps({**meta, "replaces": ids["gone"], "pending_id": pending.name}))  # fmt: skip
    assert listing("client") == {}
    main.trash(ids["bin"])
    main.trash(ids["gone"])
    found = listing("client")
    assert found[ids["bin"]] == found[pending.name] == ["it is in the bin here"]


def test_a_new_version_here_that_is_about_to_close_it_counts(all_open):
    main, other, room, ids = all_open
    waits = DocStore(main.target.root, settle=False)
    waits.publish(title="fine", text="x", replace=ids["fine"], tags=["private"])
    assert listing("client") == {ids["fine"]: ["private here, in a version that is about to go live"]}  # fmt: skip


def test_a_link_there_that_opens_a_private_page_counts(all_open):
    main, other, room, ids = all_open
    main.trash(ids["fine"])
    path = other.target.root / "docs" / ids["fine"] / "meta.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "tags": ["private"]}))
    assert ids["fine"] not in listing("other")
    link = make_share(Shares(other), ids["fine"], allow_private=True)
    assert listing("other")[ids["fine"]] == ["it is in the bin here"]
    Shares(other).revoke(link["token"])
    assert ids["fine"] not in listing("other")


def test_an_overview_that_is_open_here_is_not_listed(all_open):
    main, other, room, ids = all_open
    said = page(main, "said", source={"of": ids["gone"], "of_version": 1})
    ok("copy", said, "--to", "client")
    for store in (main, room):
        store.trash(ids["gone"])
        purge_document(store, mk_catalog(store), ids["gone"])
    assert listing("client") == {}


def test_a_place_without_documents_is_an_error_not_an_empty_list(places, tmp_path):  # noqa: F811
    code, out, err = cli("still-open", "--to", "client", "--target", str(tmp_path / "typo"))  # fmt: skip
    assert code != 0 and not out and "no documents" in err


def test_a_record_that_is_no_record_stops_no_listing(all_open):
    main, other, room, ids = all_open
    (room.target.root / "docs" / ids["fine"] / "meta.json").write_text("[]")
    assert listing("client") == {ids["fine"]: ["its record cannot be read there"]}


@pytest.fixture(params=["sh", "zsh", "bash"])
def far(request, tmp_path, monkeypatch):
    """Targets as over ssh, by a shell on this machine whose home is ``tmp_path``; what is
    asked of it is in ``far.asked``."""
    from annals.target import SshTarget

    shell = shutil.which(request.param)
    if shell is None:
        pytest.skip(f"no {request.param}")

    def run_here(self, script, *, stdin=None):
        store.asked.append(script)
        done = subprocess.run([shell, "-c", script], input=stdin, capture_output=True, text=True, env={**os.environ, "HOME": str(tmp_path)})  # fmt: skip
        if done.returncode:
            raise RuntimeError(done.stderr)
        return done.stdout

    monkeypatch.setattr(SshTarget, "_ssh", run_here)

    def store(root):
        return DocStore(SshTarget("host", str(root)), settle=False)

    store.asked = []
    return store


@pytest.mark.parametrize("from_home", [False, True])
def test_over_ssh_the_answer_is_the_same_and_more_pages_take_no_more_calls(all_open, far, tmp_path, from_home):  # fmt: skip
    from annals.still_open import still_open

    main, other, room, ids = all_open
    past = main.target.root / "docs" / ids["old"] / ".versions" / "1" / "meta.json"
    past.write_text(json.dumps({**json.loads(past.read_text()), "tags": ["private"]}))
    close(main, ids)
    root = room.target.root
    there = far(f"~/{root.relative_to(tmp_path)}" if from_home else root)
    src, near = DocStore(main.target.root, settle=False), DocStore(root, settle=False)
    said = still_open(src, there, room=True)
    assert said == still_open(src, near, room=True)
    assert f"{ids['old']}@1" in {p["id"] for p in said["pages"]}
    calls = len(far.asked)
    more = [page(main, f"more {n}") for n in range(6)]
    for i in more:
        main.publish(title="more", text="two", replace=i)
    ok("copy", *more, "--to", "client")
    far.asked.clear()
    assert still_open(src, there, room=True)["looked_at"] == said["looked_at"] + 6
    assert len(far.asked) == calls


def test_a_place_that_cannot_be_read_over_ssh_is_an_error(far, tmp_path):
    with pytest.raises(RuntimeError):
        far(tmp_path / "nowhere").target.folders_in("docs", "*")


@pytest.mark.parametrize("mode", [0o000, 0o311, 0o600])
def test_versions_that_cannot_be_listed_are_an_error_not_a_gap(all_open, far, mode):
    main, other, room, ids = all_open
    folder = room.target.root / "docs" / ids["old"] / ".versions"
    folder.chmod(mode)
    try:
        if os.access(folder, os.R_OK | os.X_OK):
            pytest.skip("this user may read everything")
        for store in (far(room.target.root), room):
            if mode == 0o600 and store is room:
                continue  # its names can be read here, and what is in it then cannot
            with pytest.raises((PermissionError, RuntimeError)):
                store.target.folders_in("docs", "*/.versions")
    finally:
        folder.chmod(0o755)


def test_an_answer_that_is_not_whole_is_an_error(far, monkeypatch):
    from annals.target import SshTarget

    monkeypatch.setattr(SshTarget, "_ssh", lambda self, script, *, stdin=None: "")
    with pytest.raises(RuntimeError, match="no whole answer"):
        SshTarget("host", "/x").folders_in("docs", "*")


def test_it_says_whether_the_other_place_was_read_as_a_room(all_open):
    for name, room in (("client", True), ("other", False)):
        assert json.loads(ok("still-open", "--to", name)[0])["room"] is room


def test_a_version_made_there_from_a_page_closed_here_is_listed(all_open):
    """The room got it from another annals, under the number of a clean version here."""
    main, other, room, ids = all_open
    prices, own = page(main, "prices"), page(main, "own")
    ok("copy", prices, own, "--to", "other")
    main.publish(title="own", text="clean", replace=own)
    other.publish(title="own", text="text-prices", replace=own, source={"combines": [prices], "combines_versions": [1]})  # fmt: skip
    ok("copy", own, "--source", "other", "--to", "client")
    assert own not in listing("client")
    mk_catalog(main).set_tags(mk_key(PUBLISHED, prices), ["private"])
    assert listing("client")[own] == ["made there from a page closed here"]
    assert listing("other")[own] == ["made there from a page closed here"]
    main.trash(prices)
    assert listing("client")[own] == ["made there from a page withdrawn here"]


def test_an_earlier_version_of_a_page_deleted_here_is_listed(all_open):
    """What is shown there was published there; the version before it came from here."""
    main, other, room, ids = all_open
    own = page(main, "own")
    ok("copy", own, "--to", "client")
    room.publish(title="own", text="made there", replace=own)
    main.trash(own)
    purge_document(main, mk_catalog(main), own)
    assert listing("client") == {f"{own}@1": ["not here"]}


def test_a_page_between_two_renames_there_has_its_versions_judged(all_open):
    main, other, room, ids = all_open
    past = main.target.root / "docs" / ids["old"] / ".versions" / "1" / "meta.json"
    past.write_text(json.dumps({**json.loads(past.read_text()), "tags": ["private"]}))
    found = listing("client")
    assert found[f"{ids['old']}@1"] == ["private here"]
    docs = room.target.root / "docs"
    (docs / f".lock-{ids['old']}").mkdir()
    (docs / ids["old"]).rename(docs / f".lock-{ids['old']}" / "old")
    assert listing("client") == found


@pytest.mark.parametrize("fields", [{"updated": 5}, {"versions": [{"n": []}]}, {"version": "../.."}, {"source": {"of": 5}}, {"carries": [[[]]]}, {"made_of": 5}])  # fmt: skip
@pytest.mark.parametrize("side", [0, 2])
def test_an_odd_record_does_not_hide_another_page(all_open, fields, side):
    *_, ids = all_open
    path = all_open[side].target.root / "docs" / ids["fine"] / "meta.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **fields}))
    all_open[0].trash(ids["bin"])
    assert listing("client")[ids["bin"]] == ["it is in the bin here"]


def test_what_no_reader_can_open_there_is_not_listed(all_open):
    main, other, room, ids = all_open
    (room.target.root / "docs" / "a folder").mkdir()
    room.trash(ids["fine"])
    main.trash(ids["fine"])
    waits = DocStore(room.target.root, settle=False)
    waits.publish(title="fine", text="x", replace=ids["fine"])
    assert not [i for i in listing("client") if ids["fine"] in i or "folder" in i]


def test_nothing_of_an_odd_record_is_repeated(all_open):
    main, other, room, ids = all_open
    path = room.target.root / "docs" / ids["fine"] / "meta.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "version": "a word"}))
    assert listing("client") == {ids["fine"]: ["one of its records cannot be read"]}


@pytest.mark.parametrize("folder, mode", [("docs", 0o311), ("docs/{old}", 0o600), ("docs/{old}", 0o000)])  # fmt: skip
def test_a_folder_on_the_way_that_cannot_be_read_is_an_error(all_open, far, folder, mode):  # fmt: skip
    main, other, room, ids = all_open
    path = room.target.root / folder.format(**ids)
    path.chmod(mode)
    try:
        if os.access(path, os.R_OK | os.X_OK):
            pytest.skip("this user may read everything")
        for store in (far(room.target.root), room):
            with pytest.raises((PermissionError, RuntimeError)):
                store.target.folders_in("docs", "*/.versions")
    finally:
        path.chmod(0o755)


@pytest.mark.parametrize("lines", [1, 2, 5, 9])
def test_a_login_that_reads_some_of_the_script_is_an_error(tmp_path, monkeypatch, lines):  # fmt: skip
    from annals.target import SshTarget

    (tmp_path / "docs" / "a" / ".versions" / "1").mkdir(parents=True)

    def run_here(self, script, *, stdin=None):
        eats = "read x; " * lines
        done = subprocess.run(["sh", "-c", eats + script], input=stdin, capture_output=True, text=True)  # fmt: skip
        if done.returncode:
            raise RuntimeError(done.stderr)
        return done.stdout

    monkeypatch.setattr(SshTarget, "_ssh", run_here)
    with pytest.raises(RuntimeError):
        SshTarget("host", str(tmp_path)).folders_in("docs", "*/.versions")
