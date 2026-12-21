"""A notice to the owner when readers comment through a feedback link (annals.feedback_notice).

One notice per share when comments arrive, at most one an hour, told by identity from what
the owner was already told; a share made before notices began is not told about its past.
"""

import json
from datetime import datetime, timezone
import sys
import time
import types
from types import SimpleNamespace

import pytest

from annals import feedback_comments, feedback_notice as fn
from annals.share import Shares, make_share
from annals.store import DocStore

SINCE = "2026-01-01T00:00:00+00:00"
BASE = "https://s.example/shared"
SHARES_PAGE = "https://a.example/annals/shares"


def _batches(ids, reader="r1"):
    events = [
        {
            "type": "extra",
            "at": "2026-01-02",
            "extra": {"id": i, "comment": "hm", "at": "2026-01-02"},
        }
        for i in ids
    ]
    return [{"reader": reader, "events": events}]


class _Shares:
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
    comments, sent = {}, []

    def source(url):
        token = url.rstrip("/").rsplit("/", 1)[-1]
        return _batches(comments.get(token, []))

    seen = fn.SeenComments(tmp_path / fn.SEEN_FILE, since=SINCE)

    def go(shares, now, *, notify=None):
        out = fn.check(
            shares,
            share_base=BASE,
            seen=seen,
            source=source,
            now=now,
            notify=notify or (lambda *a: sent.append(a)),
            click=SHARES_PAGE,
        )
        return [o["new"] for o in out]

    return comments, sent, seen, go


def test_new_comments_make_one_notice_that_leads_to_the_shares_page(world):
    comments, sent, _, go = world
    shares = _Shares(_rec())
    assert go(shares, "2026-01-02T00:01:00+00:00") == []
    comments["t1"] = ["a", "b", "c"]
    assert go(shares, "2026-01-02T00:06:00+00:00") == [3]
    key, title, message, url = sent[0]
    assert (title, message, url) == (
        "annals feedback",
        "3 new comments on a feedback share",
        SHARES_PAGE,
    )
    assert "t1" not in key  # a hash: the link token never leaves
    assert (
        go(shares, "2026-01-02T02:00:00+00:00") == []
    )  # nothing new: no second notice


def test_at_most_one_notice_an_hour_and_none_lost(world):
    comments, sent, _, go = world
    shares = _Shares(_rec())
    comments["t1"] = ["c0"]
    go(shares, "2026-01-02T00:00:00+00:00")
    for minute in (5, 10, 30, 59):
        comments["t1"].append(f"c{minute}")
        assert go(shares, f"2026-01-02T00:{minute:02d}:00+00:00") == []
    assert go(shares, "2026-01-02T01:00:00+00:00") == [
        4
    ]  # the four held back, in one notice
    assert [s[2] for s in sent] == [
        "1 new comment on a feedback share",
        "4 new comments on a feedback share",
    ]


def test_a_deleted_comment_does_not_hide_a_new_one(world):
    comments, _, _, go = world
    shares = _Shares(_rec())
    comments["t1"] = ["a", "b"]
    assert go(shares, "2026-01-02T00:00:00+00:00") == [2]
    comments["t1"] = ["a", "c"]  # b deleted, c written: the count is the same
    assert go(shares, "2026-01-02T01:00:00+00:00") == [1]


def test_a_stale_reader_does_not_make_a_comment_told_twice(world):
    """A second server process with an older read never unlearns what the first told."""
    comments, _, seen, go = world
    shares = _Shares(_rec())
    comments["t1"] = ["a", "b", "c"]
    assert go(shares, "2026-01-02T00:00:00+00:00") == [3]
    comments["t1"] = ["a", "b"]  # as the slower process read it
    go(shares, "2026-01-02T00:30:00+00:00")
    comments["t1"] = ["a", "b", "c"]
    assert go(shares, "2026-01-02T02:00:00+00:00") == []


def test_a_share_from_before_notices_is_not_told_its_past(world):
    comments, _, _, go = world
    old = _Shares(_rec("old", created="2025-06-01T00:00:00+00:00"))
    comments["old"] = list("abcdefg")
    assert go(old, "2026-01-02T00:00:00+00:00") == []
    comments["old"].append("h")
    assert go(old, "2026-01-02T00:05:00+00:00") == [1]


def test_a_new_share_starts_from_nothing_so_early_comments_are_told(world):
    comments, _, _, go = world
    comments["t1"] = ["a", "b"]  # written before the first check saw the share
    assert go(_Shares(_rec()), "2026-01-02T00:00:00+00:00") == [2]


def test_a_plain_share_is_never_checked(world):
    comments, sent, seen, go = world
    comments["p"] = ["a"]
    assert go(_Shares(_rec("p", feedback=False)), "2026-01-02T00:00:00+00:00") == []
    assert "p" not in seen and sent == []


def test_an_undelivered_notice_is_tried_again(world):
    comments, _, seen, go = world
    shares = _Shares(_rec())
    comments["t1"] = ["a", "b"]

    def down(*a):
        raise OSError("relay down")

    assert go(shares, "2026-01-02T00:00:00+00:00", notify=down) == []
    assert "t1" not in seen
    assert go(shares, "2026-01-02T00:05:00+00:00") == [2]


def test_a_notice_sent_but_not_written_is_not_sent_again(world, monkeypatch):
    comments, sent, seen, go = world
    shares = _Shares(_rec())
    comments["t1"] = ["a"]
    monkeypatch.setattr(
        seen, "_save", lambda data: (_ for _ in ()).throw(OSError("disk full"))
    )
    assert go(shares, "2026-01-02T00:00:00+00:00") == [1]
    assert go(shares, "2026-01-02T00:05:00+00:00") == []
    assert go(shares, "2026-01-02T02:00:00+00:00") == []
    assert len(sent) == 1


def test_one_unreadable_share_neither_stops_the_others_nor_logs_its_token(
    tmp_path, caplog
):
    def source(url):
        if "secret-tok" in url:
            raise feedback_comments.CommentsUnreadable(f"cannot read {url}")
        return _batches(["a"])

    seen = fn.SeenComments(tmp_path / fn.SEEN_FILE, since=SINCE)
    out = fn.check(
        _Shares(_rec("secret-tok"), _rec("t2")),
        share_base=BASE,
        seen=seen,
        source=source,
        notify=lambda *a: None,
        now="2026-01-02T00:00:00+00:00",
    )
    assert [o["token"] for o in out] == ["t2"]
    assert "not readable" in caplog.text and "secret-tok" not in caplog.text


def test_since_survives_restarts_and_a_damaged_entry(tmp_path):
    path = tmp_path / fn.SEEN_FILE
    fn.SeenComments(path, since=SINCE)
    assert fn.SeenComments(path, since="2030-01-01T00:00:00+00:00").since == SINCE
    data = json.loads(path.read_text())
    data["t1"] = "oops"
    path.write_text(json.dumps(data))
    assert "t1" not in fn.SeenComments(
        path
    )  # skipped, never a TypeError at every check


def test_the_check_interval_is_bounded(monkeypatch):
    for value, want in (
        ("inf", 86400.0),
        ("1e12", 86400.0),
        ("1", 30.0),
        ("nan", 300.0),
        ("x", 300.0),
        ("600", 600.0),
    ):
        monkeypatch.setenv(fn.ENV_NOTIFY_EVERY, value)
        assert fn.check_every_from_env() == want


@pytest.fixture(params=["installed", "stand-in"])
def notices_pkg(request, monkeypatch):
    """The real ``notices`` where it is installed, else a stand-in with its ``Notice``."""
    if request.param == "installed":
        pytest.importorskip("notices")
        return
    mod = types.ModuleType("notices")
    mod.Notice = lambda **kw: SimpleNamespace(**kw)
    mod.send = lambda n: []
    monkeypatch.setitem(sys.modules, "notices", mod)


def test_notices_carries_the_line_and_refuses_when_no_channel_took_it(notices_pkg):
    got = []
    ok = fn.notices_notifier(
        send=lambda n: got.append(n) or [SimpleNamespace(live=True)]
    )
    ok("k1", "annals feedback", "2 new comments on a feedback share", SHARES_PAGE)
    notice = got[0]
    assert notice.id.startswith("annals-feedback-k1-")
    assert (notice.description, notice.url) == (
        "2 new comments on a feedback share",
        SHARES_PAGE,
    )
    down = fn.notices_notifier(
        send=lambda n: [
            SimpleNamespace(live=False, error="relay down", status="failed")
        ]
    )
    with pytest.raises(RuntimeError, match="relay down"):
        down("k1", "t", "m", None)


def test_the_same_line_twice_reaches_the_channel_twice():
    """notices keeps a notice it already sent (same id, same text) as delivered: each of
    annals' notices is a new one, so a second "1 new comment" is not lost."""
    pytest.importorskip("notices")
    from notices.base import Notifier
    from notices.channels.recording import RecordingChannel

    rec = RecordingChannel("rec")
    notifier = Notifier({}, ledger={}, channels={"rec": rec})
    times = iter(
        [
            datetime(2026, 1, 2, 0, 0, tzinfo=timezone.utc),
            datetime(2026, 1, 2, 1, 0, tzinfo=timezone.utc),
        ]
    )
    notify = fn.notices_notifier(
        send=lambda n: notifier.send(n, channels=["rec"]), clock=lambda: next(times)
    )
    notify("k1", "annals feedback", "1 new comment on a feedback share", None)
    notify("k1", "annals feedback", "1 new comment on a feedback share", None)
    assert [m["notice"].description for m in rec.outbox if m["op"] == "send"] == [
        "1 new comment on a feedback share"
    ] * 2


def test_an_unknown_notifier_is_refused(monkeypatch):
    monkeypatch.setenv(fn.ENV_NOTIFY, "carrier-pigeon")
    with pytest.raises(ValueError, match="notices"):
        fn.notifier_from_env()


def _wait_for(got, seconds=5):
    deadline = time.monotonic() + seconds
    while not got and time.monotonic() < deadline:
        time.sleep(0.02)


@pytest.fixture
def server_world(tmp_path, monkeypatch):
    store = DocStore(tmp_path / "data")
    doc = store.publish(text="# A", title="A", filename="a.md")
    seen_urls, ids, got = [], [], []

    def source(url):
        seen_urls.append(url)
        return _batches(ids)

    monkeypatch.setattr(feedback_comments, "annoquest_source", lambda *a: source)
    monkeypatch.setattr(fn, "check_every_from_env", lambda: 0.05)
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.setenv("ANNALS_BASE_URL", "https://a.example/annals")
    monkeypatch.setenv("ANNALS_SHARE_BASE_URL", BASE)
    return SimpleNamespace(
        store=store,
        doc=doc,
        urls=seen_urls,
        ids=ids,
        got=got,
        notify=lambda *a: got.append(a),
    )


@pytest.mark.parametrize("factory", ["mk_api", "mk_app"])
def test_the_server_checks_on_its_own_at_the_public_share_address(
    server_world, factory
):
    """``mk_app`` gives its API a relative share path; the comments are under the public one."""
    from annals import api as annals_api

    w = server_world
    app = getattr(annals_api, factory)(
        store=w.store,
        notify=w.notify,
        **({"thumbnailer": None} if factory == "mk_api" else {}),
    )
    owner = (
        app
        if factory == "mk_api"
        else next(r.app for r in app.routes if getattr(r, "path", "") == "/annals/api")
    )
    try:
        token = make_share(Shares(w.store), w.doc["id"], base=BASE, feedback=True)[
            "token"
        ]
        w.ids.append("a")
        _wait_for(w.got)
        assert w.got and w.got[0][1:] == (
            "annals feedback",
            "1 new comment on a feedback share",
            SHARES_PAGE,
        )
        assert f"{BASE}/{token}/" in w.urls
    finally:
        owner.state.feedback_notice[1].set()


def test_with_only_this_machines_address_notices_stay_off(
    server_world, monkeypatch, caplog
):
    from annals.api import mk_app

    w = server_world
    monkeypatch.delenv("ANNALS_SHARE_BASE_URL")
    monkeypatch.setenv("ANNALS_BASE_URL", "http://127.0.0.1:8765/annals")
    app = mk_app(store=w.store, notify=w.notify)
    owner = next(r.app for r in app.routes if getattr(r, "path", "") == "/annals/api")
    try:
        deadline = time.monotonic() + 5
        while (
            "no public share address" not in caplog.text and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        assert "no public share address" in caplog.text and w.urls == []
    finally:
        owner.state.feedback_notice[1].set()


def test_a_record_held_in_memory_is_written_once_the_disk_takes_it(world, monkeypatch):
    comments, sent, seen, go = world
    shares = _Shares(_rec())
    comments["t1"] = ["a"]
    real = seen._save
    monkeypatch.setattr(
        seen, "_save", lambda data: (_ for _ in ()).throw(OSError("disk full"))
    )
    assert go(shares, "2026-01-02T00:00:00+00:00") == [1]
    monkeypatch.setattr(seen, "_save", real)
    assert go(shares, "2026-01-02T00:05:00+00:00") == []
    assert "t1" in seen and not seen.unsaved


def test_the_next_notice_withdraws_the_one_before(world):
    """#223: each notice has its own id, so a sent one stayed live for ever; a channel that
    keeps items filled up. Once the next is out, the previous one is withdrawn."""
    comments, sent, seen, go = world
    shares = _Shares(_rec())
    ids, withdrawn = iter(["n1", "n2", "n3"]), []

    def notify(*a):
        sent.append(a)
        return next(ids)

    notify.retract = withdrawn.append
    comments["t1"] = ["a"]
    assert go(shares, "2026-01-02T00:00:00+00:00", notify=notify) == [1]
    assert withdrawn == [] and seen.get("t1")["notice"] == "n1"
    comments["t1"] = ["a", "b"]
    assert go(shares, "2026-01-02T01:00:00+00:00", notify=notify) == [1]
    assert withdrawn == ["n1"] and seen.get("t1")["notice"] == "n2"


def test_a_notice_that_cannot_be_withdrawn_is_logged_and_the_next_goes(world, caplog):
    comments, sent, seen, go = world
    shares = _Shares(_rec())
    ids = iter(["n1", "n2", "n3"])

    def notify(*a):
        sent.append(a)
        return next(ids)

    def refuse(notice_id):
        raise RuntimeError("the channel keeps it")

    notify.retract = refuse
    comments["t1"] = ["a"]
    go(shares, "2026-01-02T00:00:00+00:00", notify=notify)
    comments["t1"] = ["a", "b"]
    assert go(shares, "2026-01-02T01:00:00+00:00", notify=notify) == [1]
    assert "could not be withdrawn" in caplog.text
    assert seen.get("t1")["notice"] == "n2"
    # a notifier that gives no id withdraws nothing, and keeps the last id it was told
    comments["t1"] = ["a", "b", "c"]
    assert go(shares, "2026-01-02T02:00:00+00:00") == [1]
    assert seen.get("t1")["notice"] == "n2"  # still the one to withdraw next


def test_the_notices_notifier_answers_the_id_and_withdraws_through_notices(notices_pkg):
    gone = []
    notify = fn.notices_notifier(
        send=lambda n: [SimpleNamespace(live=True)], retract=gone.append
    )
    nid = notify("k1", "annals feedback", "1 new comment on a feedback share", None)
    assert nid.startswith("annals-feedback-k1-")
    notify.retract(nid)
    assert gone == [nid]


def test_a_record_held_in_memory_merges_with_a_newer_one_on_disk(world, monkeypatch):
    """#223: a notice sent but not written was held in memory, then replaced what another
    process wrote meanwhile; the comments that one told were told again."""
    comments, sent, seen, go = world
    shares = _Shares(_rec())
    comments["t1"] = ["a"]
    real = seen._save
    monkeypatch.setattr(
        seen, "_save", lambda data: (_ for _ in ()).throw(OSError("disk full"))
    )
    assert go(shares, "2026-01-02T00:00:00+00:00") == [1]
    monkeypatch.setattr(seen, "_save", real)
    # another server process told "b" since, and wrote it
    told_b = sorted(
        fn._comment_hashes([{"comments": [{"reader": "r1", "id": i} for i in "ab"]}])
    )
    seen.modify(
        "t1", lambda v: {"told": told_b, "noticed": "2026-01-02T00:30:00+00:00"}
    )
    comments["t1"] = ["a", "b"]
    assert go(shares, "2026-01-02T02:00:00+00:00") == []  # nothing new to either
    got = seen.get("t1")
    assert (
        sorted(got["told"]) == told_b and got["noticed"] == "2026-01-02T00:30:00+00:00"
    )
    assert len(sent) == 1 and not seen.unsaved


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost./x",
        "http://foo.localhost/x",
        "http://0.0.0.0:8765/x",
        "http://127.1/x",
        "http://2130706433/x",
        "http://0x7f000001/x",
        "http://[::]/x",
        "http://[::1]/x",
        "http://127.0.0.1/x",
    ],
)
def test_every_form_of_this_machine_is_not_a_public_address(url):
    """#223: comments were looked up at such an address, and no notice came."""
    from annals.api import _is_public

    assert not _is_public(url)


@pytest.mark.parametrize(
    "url", ["https://s.example/shared", "http://10.0.0.5/x", "https://1.2.3.4/x"]
)
def test_an_address_beyond_this_machine_is_public(url):
    from annals.api import _is_public

    assert _is_public(url)


def test_serving_on_every_interface_still_counts_as_open():
    """0.0.0.0 is local as an address to look comments up at, but binding it serves every
    interface: the serve check that asks for a login there is unchanged."""
    from annals.api import _is_loopback

    assert not _is_loopback("0.0.0.0") and not _is_loopback("::")


def test_no_notifier_no_thread_and_a_room_refuses_one(tmp_path):
    from annals.api import mk_api

    api = mk_api(store=DocStore(tmp_path), thumbnailer=None)
    assert not hasattr(api.state, "feedback_notice")
    with pytest.raises(ValueError, match="notify"):
        mk_api(store=DocStore(tmp_path), room=True, notify=lambda *a: None)


def test_a_stored_id_that_is_not_a_string_is_neither_withdrawn_nor_kept(world):
    comments, sent, seen, go = world
    shares = _Shares(_rec())
    withdrawn = []

    def notify(*a):
        sent.append(a)

    notify.retract = withdrawn.append
    comments["t1"] = ["a"]
    go(shares, "2026-01-02T00:00:00+00:00", notify=notify)
    seen["t1"] = {**seen.get("t1"), "notice": 5}  # a damaged record
    comments["t1"] = ["a", "b"]
    assert go(shares, "2026-01-02T01:00:00+00:00", notify=notify) == [1]
    assert withdrawn == [] and "notice" not in seen.get("t1")
