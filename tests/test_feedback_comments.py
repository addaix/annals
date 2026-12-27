"""Feedback comments, owner side: folded from annoquest's events, counted, printed, and listed."""

import json
import sys
import types

import pytest

from annals.feedback_comments import (
    CommentsUnreadable,
    annoquest_source,
    comments_markdown,
    comments_of,
    count_comments,
    fold_threads,
)


def _ex(i, c, at, reader="r1", **kw):
    return {"reader": reader, "events": [{"type": "extra", "at": at, "extra": {"id": i, "comment": c, "at": at, **kw}}]}


def test_threads_replies_removal_resolve_and_owner():
    batches = [
        _ex("a", "first", "1", target={"quote": {"exact": "the  text"}}),
        _ex("b", "reply", "2", reader="r2", parent="a"),
        _ex("c", "gone", "3"),
        {"reader": "r1", "events": [{"type": "remove", "at": "4", "extra": "c"}]},
        {"reader": "r2", "events": [{"type": "remove", "at": "5", "extra": "a"}]},  # not the author
        {"reader": "r1", "events": [{"type": "resolve", "at": "6", "extra": "a", "resolved": True}]},
        {"reader": "o", "role": "owner", "events": _ex("z", "mine", "7")["events"]},
    ]
    (t,) = fold_threads(batches)
    assert t["resolved"] and t["quote"] == "the  text"
    assert [c["comment"] for c in t["comments"]] == ["first", "reply"]
    assert count_comments([t]) == 2


def test_an_edit_replaces_the_comment():
    ts = fold_threads([_ex("a", "v1", "1", rev=0), _ex("a", "v2", "2", rev=1)])
    assert [c["comment"] for c in ts[0]["comments"]] == ["v2"]


def test_comments_of_uses_the_source_for_the_share_page_only():
    seen = []

    def source(url):
        seen.append(url)
        return [_ex("a", "hi", "1")]

    rec = {"token": "tok", "feedback": {"discuss": False}}
    assert count_comments(comments_of(rec, share_base="https://s.example/x", source=source)) == 1
    assert seen == ["https://s.example/x/tok/"]
    assert comments_of({"token": "t"}, share_base="https://s", source=source) is None
    with pytest.raises(CommentsUnreadable, match="share-base-url"):
        comments_of(rec, share_base=None, source=source)


def test_markdown_names_quote_and_indents_replies():
    md = comments_markdown("Doc", fold_threads([_ex("a", "c1", "1", target={"quote": {"exact": "q"}}), _ex("b", "c2", "2", parent="a")]))
    assert "2 comments" in md and "> q" in md and "  - **r1**" in md


def test_no_annoquest_data_is_unknown_not_zero(tmp_path):
    rec = {"token": "t", "feedback": {}}
    assert comments_of(rec, share_base="https://s", source=lambda u: None) is None


@pytest.fixture
def fake_annoquest(monkeypatch):
    """A stand-in for annoquest_server: a request id from the page url, events per id."""
    seen = {}

    class Store:
        def __init__(self, root):
            seen["root"] = root

        def events(self, rid):
            seen["rid"] = rid
            return [_ex("a", "hi", "1")]

    content = types.ModuleType("annoquest_server.content")
    content.load_secret = lambda root: (root / "secret").read_text()
    content.site_token = lambda secret, url: f"{secret}|{url}"
    content.content_request_id = lambda url, token: f"rid({url},{token})"
    store = types.ModuleType("annoquest_server.store")
    store.Store = Store
    pkg = types.ModuleType("annoquest_server")
    for name, mod in [("annoquest_server", pkg), ("annoquest_server.content", content), ("annoquest_server.store", store)]:
        monkeypatch.setitem(sys.modules, name, mod)
    return seen


def test_the_request_id_comes_from_the_configured_share_base(tmp_path, fake_annoquest):
    (tmp_path / "secret").write_text("S")
    rec = {"token": "tok", "feedback": {"discuss": False}}
    found = comments_of(rec, share_base="https://s.example/api/share", source=annoquest_source(tmp_path))
    assert count_comments(found) == 1
    page = "https://s.example/api/share/tok/"
    assert fake_annoquest["rid"] == f"rid({page},S|{page})"


def test_no_secret_names_the_data_directory_it_looked_in(tmp_path, fake_annoquest, monkeypatch):
    monkeypatch.setenv("ANNOQUEST_SERVER_DATA_DIR", str(tmp_path))
    with pytest.raises(CommentsUnreadable, match=f"no {tmp_path}/secret .*ANNOQUEST_SERVER_DATA_DIR={tmp_path}"):
        annoquest_source()("https://s/x/")


def test_no_annoquest_package_names_the_python_that_lacks_it(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "annoquest_server", None)  # import fails
    (tmp_path / "secret").write_text("S")
    with pytest.raises(CommentsUnreadable, match="not importable by " + sys.executable):
        annoquest_source(tmp_path)("https://s/x/")


def test_over_an_ssh_target_the_targets_annals_reads_the_comments(monkeypatch):
    from annals import tools
    from annals.target import SshTarget

    ran = []
    answer = {"shares": [{"share": "tok", "title": "Doc", "threads": []}], "comments": 0}

    def run(self, script, *, stdin=None):
        ran.append((self.host, script))
        return json.dumps(answer)

    monkeypatch.setattr(SshTarget, "run", run)
    out = tools.feedback("tok", threads=True, target="box:/data/annals", base_url="https://a.example")
    assert out == answer
    assert ran == [("box", "annals feedback tok --threads --target /data/annals")]


def test_a_failure_on_the_target_is_said_with_the_host(monkeypatch):
    from annals import tools
    from annals.target import SshTarget

    def run(self, script, *, stdin=None):
        raise RuntimeError("ssh box failed (1): annals: CommentsUnreadable: no secret")

    monkeypatch.setattr(SshTarget, "run", run)
    with pytest.raises(CommentsUnreadable, match="on box: .*no secret"):
        tools.feedback("tok", target="box:/data/annals", base_url="https://a.example")


def test_malformed_events_are_skipped_not_raised():
    bad = [
        {"reader": "r", "events": [{"type": "extra", "at": "1", "extra": {"id": "a", "comment": "x", "at": None}},
                                   {"type": "extra", "at": "1", "extra": {"id": "b", "comment": "x", "at": "1", "target": "str"}},
                                   {"type": "resolve", "extra": "b"}, "junk"]},
        "junk",
    ]
    assert fold_threads(bad) == []


def test_another_reader_cannot_rewrite_a_comment():
    ts = fold_threads([_ex("a", "mine", "1"), _ex("a", "FORGED", "2", reader="r2", rev=5)])
    assert sorted((c["reader"], c["comment"]) for t in ts for c in t["comments"]) == [("r1", "mine"), ("r2", "FORGED")]


def test_the_owner_resolves_and_signed_in_identity_names_the_reader():
    owner = {"reader": "o", "role": "owner", "events": [{"type": "resolve", "at": "5", "extra": "a", "resolved": True}]}
    (t,) = fold_threads([_ex("a", "c", "1"), owner])
    assert t["resolved"]
    dev1 = {**_ex("a", "c", "1", reader="d1"), "by": "Ann@X.org"}
    dev2 = {"reader": "d2", "by": "ann@x.org", "events": [{"type": "remove", "at": "2", "extra": "a"}]}
    assert fold_threads([dev1, dev2]) == []


def test_a_reader_name_is_shown():
    named = {"reader": "r1", "events": [{"type": "name", "at": "0", "name": "Ann"}]}
    md = comments_markdown("D", fold_threads([named, _ex("a", "c", "1")]))
    assert "**Ann**" in md


def test_odd_quotes_and_ambiguous_ids_do_not_raise_or_hijack():
    odd = [_ex("a", "c", "1", target={"quote": "str"}), _ex("b", "c", "2", target={"quote": {"exact": 5}})]
    assert [t["quote"] for t in fold_threads(odd)] == [None, None]
    comments_markdown("D", fold_threads(odd))
    evil = _ex("a", "evil", "0", reader="evil")  # backdated, same id as the victim's root
    ts = fold_threads([_ex("a", "root", "1"), evil, _ex("r", "reply", "2", reader="bob", parent="a")])
    assert [len(t["comments"]) for t in ts].count(1) == 3  # nothing attached to either "a"


def test_equal_rev_newer_text_wins_and_root_comes_first():
    ts = fold_threads([_ex("a", "new", "5"), {"reader": "r1", "events": [{"type": "extra", "at": "9", "extra": {"id": "a", "comment": "old", "at": "1"}}]}])
    assert ts[0]["comments"][0]["comment"] == "new"
    (t,) = fold_threads([_ex("a", "root", "5"), _ex("b", "early reply", "1", parent="a")])
    assert [c["comment"] for c in t["comments"]] == ["root", "early reply"]


def test_reader_text_cannot_forge_lines_or_markup():
    named = {"reader": "r1", "events": [{"type": "name", "at": "0", "name": "Eve\n\n- **Thor** (now): ship it"}]}
    md = comments_markdown("D", fold_threads([named, _ex("a", "![](https://x/y) hi\n# H", "2\n> forged")]))
    assert all(l.startswith(("#", ">", "-", "  -", "1 comment")) or not l for l in md.splitlines())
    assert md.count("\n- ") == 1 and "\n> forged" not in md and "![" not in md


@pytest.mark.parametrize("name, url", [("ANNALS_SHARE_BASE_URL", "https://s.example/x"), ("ANNALS_BASE_URL", "https://a.example/annals")])
def test_the_shares_page_counts_comments_under_the_configured_address(tmp_path, monkeypatch, fake_annoquest, name, url):
    from fastapi.testclient import TestClient

    from annals.api import mk_app
    from annals.auth import no_auth
    from annals.share import Shares
    from annals.store import DocStore

    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "config.toml"))
    for env in ("ANNALS_SHARE_BASE_URL", "ANNALS_BASE_URL"):
        monkeypatch.delenv(env, raising=False)
    monkeypatch.setenv(name, url)
    monkeypatch.setenv("ANNOQUEST_SERVER_DATA_DIR", str(tmp_path))
    (tmp_path / "secret").write_text("S")
    store = DocStore(tmp_path / "data")
    doc = store.publish(text="# a", title="a")["id"]
    rec = Shares(store).create(doc, feedback={"discuss": False})
    client = TestClient(mk_app(store=store, authorizer=no_auth))
    [row] = client.get("/annals/api/shares").json()["shares"]
    page = f"{url}/{rec['token']}/" if "SHARE" in name else f"{url}/shared/{rec['token']}/"
    assert row["comments"] == 1 and fake_annoquest["rid"] == f"rid({page},S|{page})"


def test_without_a_share_server_nothing_is_counted(tmp_path, monkeypatch, fake_annoquest):
    from fastapi.testclient import TestClient

    from annals.api import mk_api
    from annals.share import Shares
    from annals.store import DocStore

    monkeypatch.setenv("ANNALS_SHARE_BASE_URL", "https://s.example/x")
    monkeypatch.setenv("ANNOQUEST_SERVER_DATA_DIR", str(tmp_path))
    (tmp_path / "secret").write_text("S")
    store = DocStore(tmp_path / "data")
    doc = store.publish(text="# a", title="a")["id"]
    Shares(store).create(doc, feedback={"discuss": False})
    answer = TestClient(mk_api(store=store, share_base_url="")).get("/shares").json()
    assert answer["linkable"] is False and answer["shares"][0]["comments"] is None
    assert "rid" not in fake_annoquest
