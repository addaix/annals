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


def test_no_annoquest_data_is_no_comments(tmp_path):
    from annals.feedback_comments import annoquest_source

    assert annoquest_source(tmp_path)("https://s/x/") == []
