"""A notice to the owner when readers comment through a feedback link (annals.feedback_notice).

One notice per share when comments arrive, at most one an hour, counted from what the
owner was already told; a share made before notices began is not told about its past.
"""

import http.server
import threading
import time

import pytest

from annals import feedback_comments, feedback_notice as fn
from annals.share import Shares, make_share
from annals.store import DocStore

SINCE = "2026-01-01T00:00:00+00:00"
BASE = "https://s.example/shared"


def _batches(n, reader="r1"):
    events = [
        {
            "type": "extra",
            "at": "2026-01-02",
            "extra": {"id": f"c{i}", "comment": "hm", "at": "2026-01-02"},
        }
        for i in range(n)
    ]
    return [{"reader": reader, "events": events}]


class _Shares:
    """Shares as check() reads them: live records with a token, feedback, created."""

    def __init__(self, *recs):
        self.recs = list(recs)

    def list(self):
        return self.recs


def _rec(token="t1", created="2026-01-02T00:00:00+00:00", feedback=True):
    rec = {"token": token, "created": created}
    if feedback:
        rec["feedback"] = {"discuss": False}
    return rec


@pytest.fixture
def world(tmp_path):
    counts, sent = {}, []

    def source(url):
        token = url.rstrip("/").rsplit("/", 1)[-1]
        return _batches(counts.get(token, 0))

    seen = fn.SeenComments(tmp_path / fn.SEEN_FILE, since=SINCE)

    def go(shares, now, *, notify=None):
        return fn.check(
            shares,
            share_base=BASE,
            seen=seen,
            source=source,
            now=now,
            notify=notify or (lambda *a: sent.append(a)),
            click="https://a.example/annals/shares",
        )

    return counts, sent, seen, go


def test_new_comments_make_one_notice_that_leads_to_the_shares_page(world):
    counts, sent, seen, go = world
    shares = _Shares(_rec())
    assert go(shares, "2026-01-02T00:01:00+00:00") == []
    counts["t1"] = 3
    out = go(shares, "2026-01-02T00:06:00+00:00")
    assert out == [{"token": "t1", "new": 3, "comments": 3}]
    assert sent == [
        (
            "annals feedback",
            "3 new comments on a feedback share",
            "https://a.example/annals/shares",
        )
    ]
    assert (
        go(shares, "2026-01-02T02:00:00+00:00") == []
    )  # nothing new: no second notice
    assert seen["t1"] == {"seen": 3, "noticed": "2026-01-02T00:06:00+00:00"}


def test_at_most_one_notice_an_hour_and_none_lost(world):
    counts, sent, _, go = world
    shares = _Shares(_rec())
    counts["t1"] = 1
    go(shares, "2026-01-02T00:00:00+00:00")
    for minute in (5, 10, 30, 59):
        counts["t1"] += 1
        assert go(shares, f"2026-01-02T00:{minute:02d}:00+00:00") == []
    out = go(shares, "2026-01-02T01:00:00+00:00")
    assert [o["new"] for o in out] == [4]  # the four held back, in one notice
    assert [s[1] for s in sent] == [
        "1 new comment on a feedback share",
        "4 new comments on a feedback share",
    ]


def test_a_share_from_before_notices_is_not_told_its_past(world):
    counts, sent, _, go = world
    old = _rec("old", created="2025-06-01T00:00:00+00:00")
    counts["old"] = 7
    assert go(_Shares(old), "2026-01-02T00:00:00+00:00") == []
    counts["old"] = 8
    assert [o["new"] for o in go(_Shares(old), "2026-01-02T00:05:00+00:00")] == [1]


def test_a_new_share_counts_from_zero_so_early_comments_are_told(world):
    counts, _, _, go = world
    counts["t1"] = 2  # commented before the first check saw the share
    assert [o["new"] for o in go(_Shares(_rec()), "2026-01-02T00:00:00+00:00")] == [2]


def test_a_plain_share_is_never_checked(world):
    counts, sent, seen, go = world
    counts["p"] = 5
    assert go(_Shares(_rec("p", feedback=False)), "2026-01-02T00:00:00+00:00") == []
    assert "p" not in seen and sent == []


def test_an_undelivered_notice_is_tried_again(world):
    counts, sent, seen, go = world
    shares = _Shares(_rec())
    counts["t1"] = 2

    def down(*a):
        raise OSError("relay down")

    assert go(shares, "2026-01-02T00:00:00+00:00", notify=down) == []
    assert "t1" not in seen  # nothing recorded: the next check tells it
    assert [o["new"] for o in go(shares, "2026-01-02T00:05:00+00:00")] == [2]


def test_comments_not_readable_here_send_nothing(tmp_path, caplog):
    def unreadable(url):
        raise feedback_comments.CommentsUnreadable("no secret here")

    seen = fn.SeenComments(tmp_path / fn.SEEN_FILE, since=SINCE)
    out = fn.check(
        _Shares(_rec(), _rec("t2")),
        share_base=BASE,
        seen=seen,
        source=unreadable,
        notify=lambda *a: 1 / 0,
    )
    assert out == []
    assert "no secret here" in caplog.text and caplog.text.count("not readable") == 1


def test_since_is_kept_across_restarts(tmp_path):
    first = fn.SeenComments(tmp_path / fn.SEEN_FILE, since=SINCE)
    again = fn.SeenComments(tmp_path / fn.SEEN_FILE, since="2030-01-01T00:00:00+00:00")
    assert first.since == again.since == SINCE


class _Relay(http.server.BaseHTTPRequestHandler):
    got: list = []

    def do_POST(self):  # noqa: N802 (http.server's name)
        body = self.rfile.read(int(self.headers["Content-Length"]))
        _Relay.got.append((dict(self.headers), body.decode()))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


@pytest.fixture
def relay():
    _Relay.got = []
    server = http.server.HTTPServer(("127.0.0.1", 0), _Relay)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/topic", _Relay.got
    server.shutdown()


def test_ntfy_posts_the_line_with_its_title_and_link(relay):
    url, got = relay
    fn.ntfy(url)(
        "annals feedback",
        "2 new comments on a feedback share",
        "https://a.example/annals/shares",
    )
    headers, body = got[0]
    assert body == "2 new comments on a feedback share"
    assert (
        headers["Title"] == "annals feedback"
        and headers["Click"] == "https://a.example/annals/shares"
    )


def test_the_server_checks_on_its_own_when_a_topic_is_set(tmp_path, relay, monkeypatch):
    """mk_api with ANNALS_NOTIFY_URL: a comment on a feedback share reaches the topic."""
    from annals.api import mk_api

    url, got = relay
    store = DocStore(tmp_path)
    doc = store.publish(text="# A", title="A", filename="a.md")
    counts = {"n": 0}
    monkeypatch.setattr(
        feedback_comments,
        "annoquest_source",
        lambda *a: lambda u: _batches(counts["n"]),
    )
    monkeypatch.setenv(fn.ENV_NOTIFY_URL, url)
    monkeypatch.setenv(fn.ENV_NOTIFY_EVERY, "30")
    monkeypatch.setenv("ANNALS_BASE_URL", "https://a.example/annals")
    monkeypatch.setattr(fn, "check_every_from_env", lambda: 0.05)  # quick, for the test
    api = mk_api(store=store, share_base_url=BASE, thumbnailer=None)
    try:
        make_share(
            Shares(store), doc["id"], base=BASE, feedback=True
        )  # made after notices began
        counts["n"] = 1
        deadline = time.monotonic() + 5
        while not got and time.monotonic() < deadline:
            time.sleep(0.02)
        headers, body = got[0]
        assert body == "1 new comment on a feedback share"
        assert headers["Click"] == "https://a.example/annals/shares"
    finally:
        api.state.feedback_notice[1].set()


def test_no_topic_no_thread_and_a_room_refuses_one(tmp_path, monkeypatch):
    from annals.api import mk_api

    monkeypatch.delenv(fn.ENV_NOTIFY_URL, raising=False)
    api = mk_api(store=DocStore(tmp_path), thumbnailer=None)
    assert not hasattr(api.state, "feedback_notice")
    with pytest.raises(ValueError, match="notify"):
        mk_api(store=DocStore(tmp_path), room=True, notify=lambda *a: None)
