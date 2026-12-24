"""What was tagged private stays out of reach: through what was made from it, a new
version, a room, a tag typed with a comma, and a tag file that broke."""

import io
import json
import time

import pytest
from fastapi.testclient import TestClient

from annals.__main__ import run
from annals.api import mk_app
from annals.auth import BasicAuth, no_auth
from annals.catalog import default_tags, mk_catalog, purge_document
from annals.overview import COMBINED_TAG, TAG as OVERVIEW_TAG, combined_document
from annals.records import records
from annals.share import (
    PrivateShareError,
    Shares,
    TagFileError,
    make_share,
    tags_through,
)
from annals.sources import PUBLISHED, mk_key
from annals.share_api import mk_share_api
from annals.store import DocStore, GroupScopedStore, HidingStore, made_from
from annals.tokens import ReadTokens

SECRET = "zebrawords"


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


def doc(store, title, *, tags=(), **source):
    text = f"# {title}\n\n{SECRET if title != 'Alpha' else 'open words'}"
    return store.publish(text=text, title=title, tags=tags, source=source)["id"]


@pytest.fixture
def made(store):
    """A private document, a combined one that holds it, an overview of that, one group."""
    alpha, hush = doc(store, "Alpha"), doc(store, "Hush", tags=["private"])
    both = doc(store, "Both", tags=[COMBINED_TAG], combines=[alpha, hush])
    said = doc(store, "Said", tags=[OVERVIEW_TAG], of=both)
    group = store.make_group("G", [alpha, hush, both, said])["id"]
    return {"alpha": alpha, "hush": hush, "both": both, "said": said, "group": group}


def reader(store, group):
    """The API as a read token of ``group`` reaches it."""
    token, _ = ReadTokens(store).create(group, name="x")
    client = TestClient(mk_app(store=store, authorizer=BasicAuth("o", "pw")))
    client.headers["Authorization"] = f"Bearer {token}"
    return lambda ref: client.get(f"/annals/api/docs/{ref}").status_code


# What was made from it --------------------------------------------------------------------


@pytest.mark.parametrize("ref", ["hush", "both", "said"])
def test_a_share_of_what_was_made_from_a_private_document_is_refused(store, made, ref):
    with pytest.raises(PrivateShareError) as refused:
        make_share(Shares(store), made[ref])
    assert "or made from a document that is" in str(refused.value)
    rec = make_share(Shares(store), made[ref], allow_private=True)
    assert rec["private"] == [made[ref]]


def test_leaving_the_private_one_out_of_a_group_does_not_share_its_text(store, made):
    with pytest.raises(PrivateShareError) as refused:
        make_share(Shares(store), made["group"], exclude=[made["hush"]])
    assert refused.value.titles == ["Both", "Said"]
    rec = make_share(
        Shares(store),
        made["group"],
        exclude=[made[k] for k in ("hush", "both", "said")],
    )
    client = TestClient(mk_app(store=store, authorizer=no_auth))
    assert SECRET not in client.get(f"/annals/shared/{rec['token']}/share.md").text


def test_a_view_that_hides_the_private_one_does_not_make_its_text_shareable(
    store, made
):
    view = HidingStore(store, hide=lambda meta: meta["id"] == made["hush"])
    with pytest.raises(PrivateShareError):
        make_share(Shares(view), made["both"])


def test_a_token_reaches_nothing_made_from_a_private_document(store, made):
    reach = reader(store, made["group"])
    assert [reach(made[k]) for k in ("alpha", "hush", "both", "said")] == [
        200,
        404,
        404,
        404,
    ]


def test_the_owners_tag_counts_for_what_was_made_from_it(store):
    alpha = doc(store, "Alpha")
    both = doc(store, "Both", tags=[COMBINED_TAG], combines=[alpha])
    make_share(Shares(store), both)
    mk_catalog(store).set_tags(mk_key(PUBLISHED, alpha), ["Private"])
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), both)


def test_an_index_that_takes_derived_documents_takes_none_made_from_a_private_one(
    store, made, tmp_path
):
    open_one = doc(store, "Open", tags=[OVERVIEW_TAG], of=made["alpha"])
    got = {
        r["id"] for r in records(target=str(tmp_path / "data"), include_derived=True)
    }
    assert got == {made["alpha"], open_one}


def test_documents_that_name_each_other_are_walked_once(store, made):
    path = store.target.root / "docs" / made["hush"] / "meta.json"
    meta = json.loads(path.read_text())
    path.write_text(json.dumps({**meta, "tags": [], "source": {"of": made["said"]}}))
    up = made_from(store, store.meta(made["said"]))
    assert sorted(m["id"] for m in up) == sorted(
        made[k] for k in ("alpha", "hush", "both")
    )
    make_share(Shares(store), made["said"])  # none of them is private now
    assert reader(store, made["group"])(made["said"]) == 404  # a loop is out of reach


# What it was made from, since redacted ----------------------------------------------------


def redact(store, ref, **more):
    more = {"drop_tags": ["private"], **more}
    return store.publish(text="# Hush\n\nclean", title="Hush", replace=ref, **more)


def test_redacting_a_source_does_not_open_what_was_made_before(store, made, tmp_path):
    """The combined one says no version, as before they were kept; the overview says 1."""
    of_1 = doc(store, "Of 1", tags=[OVERVIEW_TAG], of=made["hush"], of_version=1)
    store.add_to_group(made["group"], [of_1])
    redact(store, made["hush"])
    make_share(Shares(store), made["hush"])
    reach = reader(store, made["group"])
    assert reach(made["hush"]) == 200 and reach(made["hush"] + "@1") == 404
    for ref in (made["both"], made["said"], of_1):
        with pytest.raises(PrivateShareError):
            make_share(Shares(store), ref)
        assert reach(ref) == 404
    got = {
        r["id"] for r in records(target=str(tmp_path / "data"), include_derived=True)
    }
    assert got == {made["alpha"], made["hush"]}


def test_what_is_made_of_the_redacted_version_is_open(store, made):
    redact(store, made["hush"])
    metas = [store.meta(made[k]) for k in ("alpha", "hush")]
    both = combined_document(store, metas, title="New", group=made["group"])
    assert both["source"]["combines_versions"] == [1, 2]
    said = doc(store, "Alpha", tags=[OVERVIEW_TAG], of=made["hush"], of_version=2)
    store.add_to_group(made["group"], [said])
    redact(store, made["hush"])  # and a later version changes nothing
    for ref in (both["id"], said):
        make_share(Shares(store), ref)
        assert reader(store, made["group"])(ref) == 200


def test_a_new_version_of_a_combined_document_stays_made_from_the_private_one(
    store, made
):
    new = store.publish(text="# Both\n\nas is", title="Both", replace=made["both"])
    assert new["source"].get("combines") is None
    store.publish(
        text="# Both\n\nagain", title="Both", tags=["x"], replace=made["both"]
    )
    of_3 = doc(store, "Of 3", tags=[OVERVIEW_TAG], of=made["both"], of_version=3)
    store.add_to_group(made["group"], [of_3])
    reach = reader(store, made["group"])
    for ref in (made["both"], made["said"], of_3):
        with pytest.raises(PrivateShareError):
            make_share(Shares(store), ref)
        assert reach(ref) == 404
    drop = {"replace": made["both"], "drop_tags": ["private"]}
    store.publish(text="# Both\n\nclean", title="Both", **drop)
    make_share(Shares(store), made["both"])
    assert reader(store, made["group"])(made["both"]) == 200


@pytest.mark.parametrize(
    "source", ["x", {"combines": 3}, {"of": 5}, {"combines": [None]}]
)
def test_a_source_nobody_can_read_closes_that_document_alone(
    store, made, tmp_path, source
):
    path = store.target.root / "docs" / made["alpha"] / "meta.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "source": source}))
    fine = doc(store, "Fine")
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), made["alpha"])
    assert reader(store, made["group"])(made["alpha"]) == 404
    got = {
        r["id"] for r in records(target=str(tmp_path / "data"), include_derived=True)
    }
    assert got == {fine}


def test_layers_of_combined_documents_are_read_once_each(store, monkeypatch):
    layer = [doc(store, "Alpha"), doc(store, "Alpha")]
    every = [*layer]
    for _ in range(12):  # 4,096 ways from the top to the bottom
        layer = [doc(store, "L", tags=[COMBINED_TAG], combines=layer) for _ in "ab"]
        every += layer
    view = GroupScopedStore(store, store.make_group("G", every)["id"])
    asked, meta = [], store.meta
    monkeypatch.setattr(
        store, "meta", lambda ref, **k: asked.append(ref) or meta(ref, **k)
    )
    assert len(view.list()) == len(every)
    assert len(asked) <= len(every)
    asked.clear()
    make_share(Shares(store), layer[0])
    assert max(map(asked.count, set(asked) - {layer[0]})) == 1


def test_a_token_is_not_told_the_title_of_an_earlier_version(store, made):
    more = {"text": "# clean", "title": "Open plan", "drop_tags": ["private"]}
    store.publish(replace=made["hush"], **more)
    token, _ = ReadTokens(store).create(made["group"], name="x")
    client = TestClient(mk_app(store=store, authorizer=BasicAuth("o", "pw")))
    client.headers["Authorization"] = f"Bearer {token}"
    for path in (f"docs/{made['hush']}", "docs", "groups", f"groups/{made['group']}"):
        got = client.get(f"/annals/api/{path}")
        assert got.status_code == 200 and "Hush" not in got.text, path
    assert "Open plan" in client.get("/annals/api/docs").text


@pytest.mark.parametrize("broken", [False, True])
def test_what_the_owner_closed_on_the_page_stays_closed_in_its_versions(
    boxes, store, made, broken
):
    """That tag is the document's, not a version's, and only the page takes it off."""
    plan = doc(store, "Plan")
    said = doc(store, "Said", tags=[OVERVIEW_TAG], of=plan, of_version=1)
    store.add_to_group(made["group"], [said])
    tags = mk_catalog(store)
    tags.set_tags(mk_key(PUBLISHED, plan), ["Private", "mine"])
    path = store.target.root / "tags" / "tags.json"
    held = path.read_text()
    if broken:  # nobody can say what it was tagged
        path.write_text("{")
    store.publish(text="# clean", title="Plan", replace=plan)
    path.write_text(held)
    tags.set_tags(mk_key(PUBLISHED, plan), [])
    assert "private" in store.meta(plan)["versions"][0]["owner_tags"]
    make_share(Shares(store), plan)
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), said)
    assert reader(store, made["group"])(said) == 404
    assert cli("copy", plan, "--to", "client")[0] == 0
    metas = [*(boxes / "docs" / plan).rglob("meta.json")]
    assert "owner_tags" not in metas[0].read_text()
    assert len(metas) == 1 and json.loads(metas[0].read_text())["versions"] == []


def test_the_owners_tag_closes_every_version_there_was(boxes, store, made):
    """Version 1 has the secret, and so has 2; the owner sees it then, and 3 is clean."""
    plan = doc(store, "Plan")
    said = doc(store, "Said", tags=[OVERVIEW_TAG], of=plan, of_version=1)
    store.add_to_group(made["group"], [said])
    store.publish(text="# typo", title="Plan", replace=plan)
    tags = mk_catalog(store)
    tags.set_tags(mk_key(PUBLISHED, plan), ["private"])
    store.publish(text="# clean", title="Plan", replace=plan)
    tags.set_tags(mk_key(PUBLISHED, plan), [])
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), said)
    assert reader(store, made["group"])(said) == 404
    assert cli("copy", plan, "--to", "client")[0] == 0
    assert len([*(boxes / "docs" / plan).rglob("meta.json")]) == 1


@pytest.mark.parametrize("fails, closed", [(1, False), (2, True)])
def test_one_failed_read_of_the_tags_closes_no_version(
    store, made, monkeypatch, fails, closed
):
    from annals import share

    read, left = share.tags_through, [fails]

    def flaky(target):
        if left[0]:
            left[0] -= 1
            raise share.TagFileError("no answer", kind="OSError")
        return read(target)

    monkeypatch.setattr(share, "tags_through", flaky)
    store.publish(text="# 2", title="Alpha", replace=made["alpha"])
    assert ("owner_tags" in store.meta(made["alpha"])["versions"][0]) == closed


def test_an_overview_of_a_document_with_no_version_yet_is_of_its_first(store, made):
    said = doc(store, "Said", tags=[OVERVIEW_TAG], of=made["alpha"], of_version=None)
    store.publish(text="# 2", title="Alpha", tags=["private"], replace=made["alpha"])
    with pytest.raises(PrivateShareError):  # the document is private now
        make_share(Shares(store), said)
    redact(store, made["alpha"])
    make_share(Shares(store), said)


def test_a_version_nobody_can_read_counts_as_private(boxes, store, made):
    """A crash between a swap and its archive, or a damaged meta."""
    said = doc(store, "Said", tags=[OVERVIEW_TAG], of=made["alpha"], of_version=1)
    store.add_to_group(made["group"], [said])
    store.publish(text="# 2", title="Alpha", replace=made["alpha"])
    make_share(Shares(store), said)
    old = store.target.root / "docs" / made["alpha"] / ".versions" / "1"
    for harm in (
        lambda: (old / "meta.json").write_text("{"),
        lambda: old.rename(old.parent / "x"),
    ):
        harm()
        with pytest.raises(PrivateShareError):
            make_share(Shares(store), said)
        assert reader(store, made["group"])(said) == 404
        assert cli("copy", made["alpha"], "--to", "client")[0] == 0
        here = boxes / "docs" / made["alpha"]
        assert json.loads((here / "meta.json").read_text())["versions"] == []
        assert not [*here.glob(".versions/*")]


def test_a_combined_document_from_before_versions_were_kept_is_open_while_they_match(
    store, made
):
    redact(store, made["hush"])
    metas = [store.meta(made[k]) for k in ("alpha", "hush")]
    both = combined_document(store, metas, title="New", group=made["group"])["id"]
    path = store.target.root / "docs" / both / "meta.json"
    meta = json.loads(path.read_text())
    del meta["source"]["combines_versions"]
    path.write_text(json.dumps(meta))
    make_share(Shares(store), both)
    assert reader(store, made["group"])(both) == 200
    redact(store, made["hush"])  # now nothing says which version it holds
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), both)


def test_a_waiting_replacement_of_a_private_document_is_as_closed(
    store, made, tmp_path, monkeypatch
):
    away = DocStore(store.target, settle=False)
    away.publish(text="# 2", title="Hush", tags=["x"], replace=made["hush"])
    (wait,) = (m["id"] for m in away.list() if m.get("replaces"))
    assert away.meta(wait)["tags"] == ["x"]
    with pytest.raises(PrivateShareError):
        make_share(Shares(away), wait)
    monkeypatch.setattr("annals.records.DocStore", lambda target, **k: away)
    got = {r["id"] for r in records(target=str(tmp_path / "data"))}
    assert got == {made["alpha"]}
    away.trash(made["hush"])
    away.purge(made["hush"])
    with pytest.raises(PrivateShareError):
        make_share(Shares(away), wait)


# A source deleted for good ----------------------------------------------------------------


def purge(store, *ids):
    for i in ids:
        store.trash(i)
        purge_document(store, mk_catalog(store), i)


def is_open(store, ref):
    """Whether a share and the index take ``ref``; the two agree."""
    found = records(target=str(store.target.root), include_derived=True)
    indexed = ref in {r["id"] for r in found}
    try:
        make_share(Shares(store), ref)
    except PrivateShareError:
        assert not indexed
        return False
    assert indexed
    return True


@pytest.mark.parametrize("order", [["hush"], ["both", "hush"], ["hush", "both"]])
def test_what_was_made_from_a_purged_private_document_stays_closed(
    boxes, store, made, order
):
    purge(store, *(made[k] for k in order))
    left = [k for k in ("both", "said") if k not in order]
    assert not any(is_open(store, made[k]) for k in left)
    assert {reader(store, made["group"])(made[k]) for k in left} == {404}
    kept = "".join(p.read_text() + p.name for p in store.target.root.glob("purged/*"))
    assert kept and SECRET not in kept and "Hush" not in kept
    # its id, which holds words of its title, is there only as a source of another
    assert (made["hush"] in kept) == ("both" in order)


def test_the_owners_tag_on_a_purged_document_counts_too(boxes, store, made):
    mk_catalog(store).set_tags(mk_key(PUBLISHED, made["alpha"]), ["private"])
    of = doc(store, "Of alpha", tags=[OVERVIEW_TAG], of=made["alpha"], of_version=1)
    purge(store, made["alpha"])
    assert not is_open(store, of)


def test_what_was_made_from_a_purged_open_document_stays_open(boxes, store, made):
    fine = doc(store, "Of alpha", tags=[OVERVIEW_TAG], of=made["alpha"], of_version=1)
    purge(store, made["alpha"])
    assert is_open(store, fine) and not (store.target.root / "purged").exists()


def test_after_a_purge_each_version_is_judged_by_its_own_tags(boxes, store, made):
    one = doc(store, "Of 1", tags=[OVERVIEW_TAG], of=made["hush"], of_version=1)
    redact(store, made["hush"])
    two = doc(store, "Of 2", tags=[OVERVIEW_TAG], of=made["hush"], of_version=2)
    unsaid = doc(store, "Of ?", tags=[COMBINED_TAG], combines=[made["hush"]])
    before = [is_open(store, i) for i in (one, two, unsaid)]
    assert before == [False, True, False]
    purge(store, made["hush"])
    assert [is_open(store, i) for i in (one, two, unsaid)] == before


def test_a_source_closed_after_the_one_between_was_purged_closes(boxes, store, made):
    mid = doc(store, "Mid", tags=[COMBINED_TAG], combines=[made["alpha"]])
    top = doc(store, "Top", tags=[OVERVIEW_TAG], of=mid, of_version=1)
    purge(store, mid)
    assert is_open(store, top)
    mk_catalog(store).set_tags(mk_key(PUBLISHED, made["alpha"]), ["private"])
    assert not is_open(store, top)


def test_a_purge_record_nobody_can_read_closes(boxes, store, made):
    purge(store, made["hush"])
    (kept,) = (store.target.root / "purged").iterdir()
    for text in ("{", "[]", "{}", '{"": 3}'):
        kept.write_text(text)
        assert not is_open(store, made["both"])


@pytest.mark.parametrize("version", [None, 2])
def test_a_document_that_comes_back_opens_nothing(boxes, store, made, version):
    """Copied back after a purge: without the owner's tag, or another one under its id."""
    key = mk_key(PUBLISHED, made["alpha"])
    if version:
        store.publish(
            text="# 2", title="Alpha", tags=["private"], replace=made["alpha"]
        )
        redact(store, made["alpha"])
    else:
        mk_catalog(store).set_tags(key, ["private"])
    of = {"of": made["alpha"], "of_version": version or 1}
    top = doc(store, "Top", tags=[OVERVIEW_TAG], **of)
    live = store.target.root / "docs" / made["alpha"]
    kept = json.loads((live / "meta.json").read_text())
    purge(store, made["alpha"])
    for _ in range(2):
        assert not is_open(store, top)
        live.mkdir()
        meta = {**kept, "tags": [], "version": version or 1, "versions": []}
        (live / "meta.json").write_text(json.dumps(meta))
        assert not is_open(store, top)
        purge(store, made["alpha"])
    assert not is_open(store, top)


@pytest.mark.parametrize(
    "odd", [{"tags": [1]}, {"tags": 5}, {"versions": [{"n": [1]}]}, {"source": 3}]
)
def test_a_meta_nobody_can_make_sense_of_is_purged_and_closes(store, made, odd):
    store.trash(made["hush"])
    path = store.target.root / "trash" / made["hush"] / "meta.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **odd}))
    store.purge(made["hush"])
    assert not path.exists()
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), made["both"])


def test_a_purge_that_fails_to_keep_the_record_deletes_nothing(
    store, made, monkeypatch
):
    store.trash(made["hush"])

    def full(*a):
        raise OSError("disk full")

    monkeypatch.setattr(store.target, "write_text", full)
    with pytest.raises(OSError):
        store.purge(made["hush"])
    assert store.meta(made["hush"])["in_trash"]


@pytest.mark.parametrize(
    "more",
    [
        {"source": {"combines": ["HUSH@1"]}},
        {"source": {"combines": ["HUSH"], "combines_versions": [2, 2]}},
        {"carries": "x"},
        {"carries": [["HUSH"]]},
        {"carries": [["HUSH", 1]]},
    ],
)
def test_odd_records_of_what_it_was_made_from_close_a_document(store, made, more):
    redact(store, made["hush"])
    path = store.target.root / "docs" / made["alpha"] / "meta.json"
    more = json.loads(json.dumps(more).replace("HUSH", made["hush"]))
    path.write_text(json.dumps({**json.loads(path.read_text()), **more}))
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), made["alpha"])
    assert reader(store, made["group"])(made["alpha"]) == 404


def test_a_kept_view_sees_a_source_closed_or_binned_later(store, made):
    clock = [0.0]
    said = doc(store, "Said", tags=[OVERVIEW_TAG], of=made["alpha"], of_version=1)
    other = doc(store, "Said", tags=[OVERVIEW_TAG], of=said, of_version=1)
    gid = store.make_group("V", [made["alpha"], said, other])["id"]
    closed = lambda meta: "private" in meta["tags"]  # noqa: E731
    view = GroupScopedStore(store, gid, withheld=closed, clock=lambda: clock[0])
    assert len(view.list()) == 3
    store.publish(text="# 2", title="Alpha", tags=["private"], replace=made["alpha"])
    clock[0] += 3
    assert view.list() == []
    redact(store, made["alpha"])
    clock[0] += 3
    assert len(view.list()) == 3
    store.trash(said)
    clock[0] += 3
    assert [m["id"] for m in view.list()] == [made["alpha"]]


def test_the_owners_tags_on_a_version_do_not_go_to_a_room(boxes, store, made):
    tags = mk_catalog(store)
    tags.set_tags(mk_key(PUBLISHED, made["alpha"]), ["noindex"])
    store.publish(text="# 2", title="Alpha", replace=made["alpha"])
    assert store.meta(made["alpha"])["versions"][0]["owner_tags"] == ["noindex"]
    assert cli("copy", made["alpha"], "--to", "client")[0] == 0
    metas = [*(boxes / "docs" / made["alpha"]).rglob("meta.json")]
    assert len(metas) == 2
    assert not [m for m in metas if "owner_tags" in m.read_text()]


def test_what_became_private_while_a_copy_ran_is_not_copied(
    boxes, store, made, monkeypatch
):
    from annals import tools

    monkeypatch.setattr(tools, "_refuse_private", lambda *a: None)  # it was open then
    code, said = cli("copy", made["hush"], "--to", "client")
    assert code != 0 and "allow-private" in said
    assert not (boxes / "docs" / made["hush"]).exists()


def test_a_source_replaced_while_it_is_combined_is_recorded_as_it_was_read(
    store, made, monkeypatch
):
    """The text is version 2's, private, and so is the combined document's claim."""
    from annals import overview

    metas = [store.meta(made["alpha"])]
    read, left = overview._source_text, [2]

    def slow(where, meta):
        if left[0]:
            left[0] -= 1
            store.publish(
                text="# 2", title="Alpha", replace=made["alpha"], tags=["private"]
            )
        return read(where, meta)

    monkeypatch.setattr(overview, "_source_text", slow)
    both = combined_document(store, metas, title="Both")
    now = store.meta(made["alpha"])["version"]
    assert now == 3 and both["source"]["combines_versions"] == [now]
    store.publish(text="# 4", title="Alpha", replace=made["alpha"])
    left[0] = 99
    with pytest.raises(ValueError, match="ask again"):
        combined_document(store, [store.meta(made["alpha"])], title="Both")


def test_an_odd_list_of_versions_breaks_nothing(boxes, store, made):
    path = store.target.root / "docs" / made["alpha"] / "meta.json"
    said = doc(store, "Said", tags=[OVERVIEW_TAG], of=made["alpha"])
    for odd in (5, ["x"], None):
        path.write_text(json.dumps({**json.loads(path.read_text()), "versions": odd}))
        make_share(Shares(store), said)
        assert cli("copy", made["alpha"], "--to", "client")[0] == 0


def test_a_meta_file_of_the_documents_own_is_copied_as_it_is(boxes, store, tmp_path):
    folder = tmp_path / "f"
    mine = folder / "sub" / ".versions" / "3" / "meta.json"
    mine.parent.mkdir(parents=True)
    mine.write_text('{"versions": [{"n": 9}]}')
    (folder / "a.md").write_text("# a")
    got = store.publish(folder, title="F", exclude=())["id"]
    assert cli("copy", got, "--to", "client")[0] == 0
    (there,) = (boxes / "docs" / got).glob("**/sub/.versions/3/meta.json")
    assert json.loads(there.read_text()) == {"versions": [{"n": 9}]}


# A link made before ----------------------------------------------------------------------


def opens(store, token, *ids, tags=None):
    """What a link answers: its page, its list, and each document's page, text and file."""
    shares = Shares(store, ttl_s=0, tags=tags)
    client = TestClient(mk_share_api(store=store, shares=shares))
    paths = [f"/{token}/", f"/{token}/share"]
    for i in ids:
        paths += [
            f"/{token}/d/{i}",
            f"/{token}/docs/{i}",
            f"/{token}/raw/{i}/document.md",
        ]
    return [client.get(p).status_code for p in paths]


def close(store, ref, how):
    if how == "page":
        mk_catalog(store).set_tags(mk_key(PUBLISHED, ref), ["Private, x"])
    else:
        title = store.meta(ref)["title"]
        store.publish(text="# secret", title=title, tags=["private"], replace=ref)


@pytest.mark.parametrize("how", ["page", "version"])
def test_a_link_does_not_follow_a_document_into_private(store, made, how):
    token = make_share(Shares(store), made["alpha"])["token"]
    assert opens(store, token, made["alpha"]) == [200] * 5
    close(store, made["alpha"], how)
    assert opens(store, token, made["alpha"]) == [404] * 5
    assert not Shares(store).is_live(token)
    assert [r["token"] for r in Shares(store).list()] == [
        token
    ]  # the owner still sees it
    Shares(store).revoke(token)
    if how == "page":  # made public again, it is open again; unless it was turned off
        mk_catalog(store).set_tags(mk_key(PUBLISHED, made["alpha"]), [])
        assert opens(store, token) == [404] * 2


def test_a_link_to_a_group_loses_the_one_that_became_private(store):
    a, b = doc(store, "A"), doc(store, "B")
    said = doc(store, "Said", tags=[OVERVIEW_TAG], of=b, of_version=1)
    group = store.make_group("G", [a, b, said])["id"]
    token = make_share(Shares(store), group)["token"]
    close(store, b, "page")
    assert opens(store, token, a) == [200] * 5
    for gone in (b, said):
        assert opens(store, token, gone)[2:] == [404] * 3
    close(store, a, "page")
    assert opens(store, token) == [404] * 2


def test_a_link_made_for_private_text_goes_on(store, made):
    token = make_share(Shares(store), made["hush"], allow_private=True)["token"]
    assert opens(store, token, made["hush"]) == [200] * 5
    before = make_share(Shares(store), made["alpha"])["token"]
    path = store.target.root / "shares" / f"{before}.json"
    rec = json.loads(path.read_text())
    assert rec.pop("allow_private") is False
    path.write_text(json.dumps(rec))  # as links were kept before they said so
    close(store, made["alpha"], "page")
    assert opens(store, before, made["alpha"]) == [200] * 5


def test_a_link_is_closed_while_nobody_can_read_the_tags(store, made):
    token = make_share(Shares(store), made["alpha"])["token"]
    mk_catalog(store).set_tags(mk_key(PUBLISHED, made["alpha"]), ["y"])
    path = store.target.root / "tags" / "tags.json"
    held = path.read_text()
    path.write_text("{")
    assert opens(store, token) == [404] * 2
    path.write_text(held)
    assert opens(store, token) == [200] * 2
    given = {
        mk_key(PUBLISHED, made["alpha"]): ["private"]
    }  # the API's own tags count too
    assert opens(store, token, tags=given) == [404] * 2


def counted(monkeypatch, *, takes=0.0, raises=None):
    """How often, and of which documents, a share asks whether they are private."""
    from annals import share

    asked, real = [], share.private_among

    def private_among(store, ids, owners):
        asked.append(sorted(ids))
        time.sleep(takes)
        return real(store, ids, owners)

    monkeypatch.setattr(share, "private_among", private_among)
    return asked


@pytest.mark.parametrize("ttl_s", [60, 0.2])
def test_many_requests_at_once_ask_once(store, made, monkeypatch, ttl_s):
    """Also when asking takes longer than an answer is kept."""
    from concurrent.futures import ThreadPoolExecutor

    token = make_share(Shares(store), made["alpha"])["token"]
    shares, asked = Shares(store, ttl_s=ttl_s), counted(monkeypatch, takes=0.3)
    with ThreadPoolExecutor(12) as pool:
        assert all(pool.map(lambda _: shares.is_live(token), range(12)))
    assert len(asked) == 1
    if ttl_s < 1:
        time.sleep(ttl_s)
        assert shares.is_live(token) and len(asked) == 2  # and an answer grows old


def test_a_slow_link_holds_up_no_other(store, made, monkeypatch):
    import threading

    from annals import share

    slow, quick = (make_share(Shares(store), doc(store, t))["token"] for t in "AB")
    shares, real, let_go = Shares(store), share.private_among, threading.Event()
    slow_id = shares.record(slow)["root"]["id"]

    def private_among(store, ids, owners):
        if slow_id in ids:
            let_go.wait(20)
        return real(store, ids, owners)

    monkeypatch.setattr(share, "private_among", private_among)
    waits = threading.Thread(target=shares.is_live, args=(slow,))
    waits.start()
    try:
        assert shares.is_live(quick)
        assert waits.is_alive()
    finally:
        let_go.set()
        waits.join()


def test_no_answer_waits_on_the_event_loop():
    """`status` may read hundreds of files: no `async def` route calls it itself."""
    import ast
    import inspect

    from annals import share_api

    tree = ast.parse(inspect.getsource(share_api))
    for route in ast.walk(tree):
        if isinstance(route, ast.AsyncFunctionDef):
            calls = {
                ast.unparse(n.func) for n in ast.walk(route) if isinstance(n, ast.Call)
            }
            assert not calls & {"_open", "_page", "_shared_files", "shares.status"}, (
                route.name
            )


def test_a_link_kept_open_closes_within_two_seconds(store, made):
    """Also when its answer rests on tags that were read a while before it."""
    from annals import share

    assert share.DFLT_TAGS_TTL_S == 2.0
    token, other = (
        make_share(Shares(store), i)["token"]
        for i in (made["alpha"], doc(store, "Other"))
    )
    shares = Shares(store, ttl_s=0.8)
    assert shares.is_live(other)  # the tags are read
    time.sleep(0.3)
    assert shares.is_live(token)
    close(store, made["alpha"], "page")
    time.sleep(0.6)
    assert not shares.is_live(token)


def test_the_page_a_link_was_made_for_closes_what_it_links_to(store):
    linked = doc(store, "Linked")
    page = store.publish(text=f"# P\n\n[more](/d/{linked})", title="P")["id"]
    token = make_share(Shares(store), page, include=[linked])["token"]
    assert opens(store, token, linked) == [200] * 5
    close(store, page, "page")
    assert opens(store, token, linked) == [404] * 5


def test_a_document_nobody_can_judge_is_closed_alone(store):
    a, b = doc(store, "A"), doc(store, "B")
    token = make_share(Shares(store), store.make_group("G", [a, b])["id"])["token"]
    path = store.target.root / "docs" / b / "meta.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "tags": 5}))
    assert opens(store, token, a) == [200] * 5
    assert opens(store, token, b)[2:] == [404] * 3


def test_a_link_stays_open_while_its_source_is_replaced(store, made, monkeypatch):
    from annals import share

    token = make_share(Shares(store), made["alpha"])["token"]
    real, times = share.private_among, []

    def private_among(store_, ids, owners):  # the old version is not in its place yet
        times.append(1)
        return (
            [store.meta(i) for i in ids]
            if len(times) == 1
            else real(store_, ids, owners)
        )

    monkeypatch.setattr(share, "private_among", private_among)
    assert Shares(store).is_live(token) and len(times) == 2


def test_a_document_back_in_place_between_two_questions_is_found(
    store, made, monkeypatch
):
    """Where is it? Nowhere. Is it being replaced? Not any more: so ask again (else what
    is private would count as gone, and a page made from it as open)."""
    real, asked = store._root_of, []
    monkeypatch.setattr(
        store,
        "_root_of",
        lambda i: asked.append(i) and None or (len(asked) > 1 and real(i)) or None,
    )
    assert store.meta(made["alpha"], settle=False)["title"]


def test_a_new_version_seen_as_it_goes_live_is_read_again(store, made, monkeypatch):
    """Its waiting record has no tags of the document's yet."""
    real, read = type(store.target).read_text, []

    def read_text(self, rel):
        text = real(self, rel)
        if rel.endswith(f"/{made['alpha']}/meta.json"):
            read.append(rel)
            if len(read) == 1:
                return json.dumps({**json.loads(text), "replaces": made["alpha"]})
        return text

    monkeypatch.setattr(type(store.target), "read_text", read_text)
    assert "replaces" not in store.meta(made["alpha"], settle=False)


def test_hand_edited_records_close_themselves_only(store, made):
    links = Shares(store, ttl_s=0)
    token = make_share(links, made["alpha"])["token"]
    path = store.target.root / "docs" / made["alpha"] / "meta.json"
    meta = json.loads(path.read_text())
    path.write_text(json.dumps({**meta, "id": "x", "tags": ["private"]}))
    assert not links.is_live(token)
    odd = {**links.record(token), "root": {"kind": "doc", "id": ["x"]}}
    assert "closed" in links.with_closed([odd])[0]  # and no error for the whole list


def test_closed_links_are_said_to_the_owner(boxes, store, made, caplog):
    token = make_share(Shares(store), made["alpha"])["token"]
    make_share(Shares(store), made["hush"], allow_private=True)
    links = Shares(store, ttl_s=0)
    assert not [r for r in links.with_closed(links.list()) if "closed" in r]
    close(store, made["alpha"], "page")
    assert [r["token"] for r in links.with_closed(links.list()) if "closed" in r] == [
        token
    ]
    (store.target.root / "tags" / "tags.json").write_text("{")
    assert not [links.is_live(token) for _ in range(3) if links.is_live(token)]
    said = [r.message for r in caplog.records if "share links are closed" in r.message]
    assert len(said) == 1


def test_a_private_document_is_not_published_to_a_room(boxes, tmp_path):
    (tmp_path / "x.md").write_text("# x")
    argv = ["publish", str(tmp_path / "x.md"), "--to", "client", "--tags"]
    code, said = cli(*argv, "a,Private")
    assert code != 0 and "does not go to a room" in said
    assert not [*boxes.rglob("meta.json")]
    assert cli(*argv, "a")[0] == 0


# A new version ----------------------------------------------------------------------------


@pytest.mark.parametrize("tag", ["private", "NoIndex"])
def test_a_new_version_with_other_tags_keeps_what_withheld_the_last(store, made, tag):
    ref = doc(store, "Plan", tags=[tag, "draft"])
    store.add_to_group(made["group"], [ref])
    new = store.publish(text="# Plan\n\nv2", title="Plan", tags=["report"], replace=ref)
    assert new["tags"] == sorted([tag, "report"])
    assert reader(store, made["group"])(ref) == 404


def test_a_new_version_drops_it_when_told_by_name(store):
    ref = doc(store, "Plan", tags=["private", "draft"])
    same = store.publish(text="# 2", title="Plan", replace=ref)
    assert same["tags"] == ["draft", "private"]
    new = store.publish(text="# 3", title="Plan", replace=ref, drop_tags=["Private"])
    assert new["tags"] == ["draft"] and "drop_tags" not in new
    make_share(Shares(store), ref)
    with pytest.raises(ValueError, match="pass replace"):
        store.publish(text="# 4", title="Plan", drop_tags=["private"])


def test_a_tag_stored_with_a_comma_stays_and_can_be_dropped(store):
    """As a program that wrote the meta itself may have stored it."""
    ref = doc(store, "Plan")
    path = store.target.root / "docs" / ref / "meta.json"
    path.write_text(
        json.dumps({**json.loads(path.read_text()), "tags": ["private, a"]})
    )
    new = store.publish(text="# 2", title="Plan", tags=["x"], replace=ref)
    assert new["tags"] == ["private", "x"]
    new = store.publish(text="# 3", title="Plan", replace=ref, drop_tags=["private"])
    assert new["tags"] == ["x"]


def test_it_is_dropped_where_the_version_is_applied(store):
    """Published into an outbox, or from a machine that does not read the store."""
    ref = doc(store, "Plan", tags=["private"])
    away = DocStore(store.target, settle=False)
    for text, more in (("# 2", {}), ("# 3", {"drop_tags": ["private"]})):
        sent = away.publish(text=text, title="Plan", tags=["x"], replace=ref, **more)
        assert sent["pending"]
        said = store.meta(ref)
        assert said["tags"] == (["x"] if more else ["private", "x"])
        assert "drop_tags" not in said


# From the command line --------------------------------------------------------------------


@pytest.fixture
def boxes(tmp_path, monkeypatch):
    for name in ("ANNALS_TARGET", "ANNALS_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "cfg" / "config.toml"))
    main, room = tmp_path / "data", tmp_path / "room"
    cli("configure", "--target", str(main), "--base-url", "https://a.test/annals")
    to = ("--target", str(room), "--base-url", "https://a.test/client", "--room")
    cli("configure", "--to", "client", *to)
    to = ("--target", str(tmp_path / "other"), "--base-url", "https://b.test/annals")
    cli("configure", "--to", "other", *to)
    return room


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    return run(list(argv), out=out, err=err), err.getvalue()


@pytest.mark.parametrize("ref", ["hush", "both", "group"])
def test_a_room_gets_no_private_document_unasked(boxes, store, made, ref):
    code, said = cli("copy", made["alpha"], made[ref], "--to", "client")
    assert code != 0 and "tagged 'private'" in said and "--allow-private" in said
    assert not list(boxes.rglob("meta.json"))  # not even the one before it
    assert cli("copy", made[ref], "--to", "client", "--allow-private")[0] == 0
    assert list(boxes.rglob("meta.json"))


def test_a_room_gets_the_rest_and_another_annals_gets_all(boxes, store, made):
    assert cli("copy", made["alpha"], "--to", "client")[0] == 0
    assert cli("copy", made["group"], "--to", "other")[0] == 0
    mk_catalog(store).set_tags(mk_key(PUBLISHED, made["alpha"]), ["private"])
    code, said = cli("copy", made["alpha"], "--to", "client")
    assert code != 0 and "'Alpha' is tagged 'private'" in said


def test_drop_tags_goes_with_a_new_version(boxes, store, made, tmp_path):
    page = tmp_path / "hush.md"
    page.write_text("# Hush\n\nfor all now")
    code, said = cli("publish", str(page), "--drop-tags", "private")
    assert code != 0 and "--replace" in said
    assert cli("publish", str(page), "--tags", "x", "--replace", made["hush"])[0] == 0
    assert store.meta(made["hush"])["tags"] == ["private", "x"]
    drop = ("--replace", made["hush"], "--drop-tags", "private")
    assert cli("publish", str(page), "--tags", "x", *drop)[0] == 0
    assert store.meta(made["hush"])["tags"] == ["x"]


def test_drop_tags_with_upsert_and_with_a_page_from_stdin(
    boxes, store, made, tmp_path, monkeypatch
):
    page = tmp_path / "new.md"
    page.write_text("# New")
    drop = ("--drop-tags", "private")
    assert (
        cli("publish", str(page), "--tags", "private", "--upsert", "k=1", *drop)[0] == 0
    )
    (ref,) = (m["id"] for m in store.list() if m["title"] == "New")
    assert store.meta(ref)["tags"] == ["private"]  # a first version has none to drop
    assert cli("publish", str(page), "--tags", "x", "--upsert", "k=1", *drop)[0] == 0
    assert store.meta(ref)["tags"] == ["x"]
    monkeypatch.setattr("sys.stdin", io.StringIO("# Hush\n\nclean"))
    more = ("--title", "Hush", "--tags", "y", "--replace", made["hush"], *drop)
    assert cli("publish", "-", *more)[0] == 0
    assert store.meta(made["hush"])["tags"] == ["y"]


def test_a_room_gets_the_open_versions_only(boxes, store, made):
    redact(store, made["hush"], tags=["x"])
    redact(store, made["hush"], tags=["x"])
    store.publish(
        text="# clean", title="B", replace=made["both"], drop_tags=["private"]
    )
    for ref, open_ones in ((made["hush"], ["2"]), (made["both"], [])):
        assert cli("copy", ref, "--to", "client", "--allow-private")[0] == 0
        assert (boxes / "docs" / ref / ".versions" / "1").is_dir()
        assert cli("copy", ref, "--to", "client")[0] == 0  # a fresh copy, without it
        past = boxes / "docs" / ref / ".versions"
        assert [p.name for p in past.iterdir()] == open_ones
        for meta in (boxes / "docs" / ref).rglob("meta.json"):
            kept = [str(v["n"]) for v in json.loads(meta.read_text())["versions"]]
            assert "1" not in kept and "carries" not in json.loads(meta.read_text())
    assert not [p for p in boxes.rglob("*.md") if SECRET in p.read_text()]
    assert store.meta(made["hush"] + "@1")["title"] == "Hush"  # still here


def test_a_room_is_not_told_what_an_earlier_version_was_made_from(boxes, store, made):
    ref = doc(store, "Alpha", tags=[COMBINED_TAG], combines=[made["alpha"]])
    store.publish(text="# 2", title="Alpha", replace=ref)
    assert store.meta(ref)["carries"] == [[made["alpha"], None]]
    assert cli("copy", ref, "--to", "client")[0] == 0
    metas = [p.read_text() for p in (boxes / "docs" / ref).rglob("meta.json")]
    assert len(metas) == 2 and not [m for m in metas if made["alpha"] in m]


# A tag with a comma -----------------------------------------------------------------------


def test_a_comma_makes_two_tags_wherever_they_are_typed(store):
    ref = doc(store, "Plan")
    client = TestClient(mk_app(store=store, authorizer=no_auth))
    op = {"key": mk_key(PUBLISHED, ref), "add": ["private, report"]}
    done = client.post("/annals/api/bulk/tags", json={"ops": [op]}).json()["done"]
    assert done[0]["tags"] == ["private", "report"]
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), ref)
    assert store.publish(text="# x", title="x", tags=["a, b"])["tags"] == ["a", "b"]


def test_one_stored_with_a_comma_counts_and_can_be_taken_off(store):
    """As an earlier version of the page stored it."""
    ref = doc(store, "Plan")
    path = store.target.root / "tags" / "tags.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({mk_key(PUBLISHED, ref): ["private, report"]}))
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), ref)
    cat = mk_catalog(store)
    cat.edit_tags(mk_key(PUBLISHED, ref), remove=["private, report"])
    make_share(Shares(store), ref)


# A tag file that broke --------------------------------------------------------------------


def test_a_tag_written_after_the_file_broke_opens_nothing(store, made, tmp_path):
    tags = default_tags(store)
    tags[mk_key(PUBLISHED, made["alpha"])] = ["private"]
    path = store.target.root / "tags" / "tags.json"
    path.write_text(path.read_text() + "}")  # a hand edit gone wrong
    mk_catalog(store).set_tags(mk_key(PUBLISHED, made["said"]), ["x"])
    aside = path.with_name("tags.json.damaged")
    assert aside.exists() and list(json.loads(path.read_text())) == [
        mk_key(PUBLISHED, made["said"])
    ]
    with pytest.raises(
        TagFileError, match="tags.json.damaged.*set aside.*put its tags back"
    ):
        tags_through(store.target)
    with pytest.raises(ValueError):
        make_share(Shares(store), made["alpha"])
    assert reader(store, made["group"])(made["alpha"]) == 404
    with pytest.raises(ValueError):
        list(records(target=str(tmp_path / "data")))
    aside.rename(tmp_path / "looked-at")  # the owner put the tags back, or gave them up
    make_share(Shares(store), made["alpha"])


def test_a_second_accident_keeps_what_the_first_set_aside(store, made):
    path = store.target.root / "tags" / "tags.json"
    for k in ("alpha", "both", "said"):
        mk_catalog(store).set_tags(mk_key(PUBLISHED, made[k]), ["private"])
        path.write_text(path.read_text() + "}")
    mk_catalog(store).set_tags(mk_key(PUBLISHED, made["hush"]), ["x"])
    left = sorted(path.parent.glob("tags.json.damaged*"))
    assert [p.name for p in left] == [f"tags.json.damaged{n}" for n in ("", ".2", ".3")]
    assert made["alpha"] in left[0].read_text() and made["said"] in left[2].read_text()
    for p in left:
        with pytest.raises(TagFileError, match=p.name):
            tags_through(store.target)
        p.rename(path.parent / f"seen{p.suffix}")
    tags_through(store.target)
