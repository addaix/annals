"""Feedback comments, owner side: folded from annoquest's events, counted, printed, and listed."""

from annals.feedback_comments import (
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
    assert comments_of(rec, share_base=None, source=source) is None


def test_markdown_names_quote_and_indents_replies():
    md = comments_markdown("Doc", fold_threads([_ex("a", "c1", "1", target={"quote": {"exact": "q"}}), _ex("b", "c2", "2", parent="a")]))
    assert "2 comments" in md and "> q" in md and "  - **r1**" in md


def test_no_annoquest_data_is_unknown_not_zero(tmp_path):
    from annals.feedback_comments import annoquest_source

    assert annoquest_source(tmp_path)("https://s/x/") is None
    rec = {"token": "t", "feedback": {}}
    assert comments_of(rec, share_base="https://s", source=lambda u: None) is None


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
