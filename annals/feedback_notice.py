"""A notice to the owner when readers comment through a feedback link.

A feedback share (:mod:`annals.feedback`) lets its readers comment; the owner sees the count
on the Shares page and the comments with ``annals feedback <id>``. :func:`check` adds the
push: for each live feedback share it counts the comments (:func:`annals.feedback_comments.comments_of`),
compares with the count already seen, and sends one notice when there are new ones, at most
one per share per ``min_interval_s`` (an hour). Comments that arrive within the hour are
told in the next notice, so none is lost, and a reader writing ten comments in a row makes
one notice.

The counts seen live beside the share records, in ``feedback-seen.json`` under the data
root (:class:`SeenComments`, one entry per share token), so a restart neither repeats a
notice nor loses one. A share made before notices were on (before the file's ``since``) is
counted from what it has the first time it is checked; one made after starts from zero, so
a comment made in the minutes before the first check is still told.

``notify`` is the seam: any ``(title, message, click) -> None`` that raises when it could
not deliver (the count is then kept, and the next check tries again). :func:`ntfy` posts to
an `ntfy <https://ntfy.sh>`_ topic URL with the standard library. A public relay reads what
it carries, so the notice says how many comments and where to read them (the owner's own
Shares page, behind the login), never a title or a comment.

:func:`notice_in_background` runs the check on a timer in the server process; :func:`annals.api.mk_api`
starts it when ``ANNALS_NOTIFY_URL`` names a topic (``ANNALS_NOTIFY_EVERY``: seconds between
checks).

>>> import tempfile, pathlib
>>> class Shares:
...     def list(self): return [{"token": "t1", "feedback": {}, "created": "2026-01-01T00:00:00+00:00"}]
>>> comments = {"n": 0}
>>> source = lambda url: [{"reader": "r", "events": [
...     {"type": "extra", "at": "2026-01-02", "extra": {"id": str(i), "comment": "hm", "at": "2026-01-02"}}
...     for i in range(comments["n"])]}]
>>> sent = []
>>> seen = SeenComments(pathlib.Path(tempfile.mkdtemp()) / "feedback-seen.json", since="2025-12-31T00:00:00+00:00")
>>> go = lambda now: check(Shares(), share_base="https://x/shared", seen=seen, source=source,
...     notify=lambda *a: sent.append(a), now=now)
>>> go("2026-01-02T00:00:00+00:00"), sent
([], [])
>>> comments["n"] = 2; [n["new"] for n in go("2026-01-02T00:05:00+00:00")], sent[-1][1]
([2], '2 new comments on a feedback share')
>>> comments["n"] = 3; go("2026-01-02T00:10:00+00:00")   # within the hour: told later
[]
>>> [n["new"] for n in go("2026-01-02T01:06:00+00:00")]
[1]
"""

from __future__ import annotations

import logging
import os
import threading
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from annals.feedback_comments import (
    CommentsUnreadable,
    Source,
    comments_of,
    count_comments,
)
from annals.jsonstore import JsonFileStore
from annals.share import feedback_of
from annals.store import now_iso

log: logging.Logger = logging.getLogger(__name__)

#: an ntfy topic URL (``https://ntfy.sh/<topic>``): set, the server tells the owner of new comments
ENV_NOTIFY_URL = "ANNALS_NOTIFY_URL"
#: seconds between two checks of the feedback shares in the server process
ENV_NOTIFY_EVERY = "ANNALS_NOTIFY_EVERY"
DFLT_CHECK_EVERY_S = 300
#: at most one notice per share in this many seconds
DFLT_MIN_INTERVAL_S = 3600
#: the file, under the data root, that keeps the counts seen
SEEN_FILE = "feedback-seen.json"
#: how long :func:`ntfy` waits for the relay
DFLT_NOTIFY_TIMEOUT_S = 10

Notify = Callable[[str, str, "str | None"], None]
_SINCE = "since"


class _Listing(Protocol):
    def list(self) -> Iterable[Mapping[str, Any]]: ...


class SeenComments(JsonFileStore):
    """``{token: {"seen": n, "noticed": iso | None}}`` plus ``since``: when notices began.

    ``since`` is written the first time the file is made (``since`` given, else now): shares
    made after it count from zero.
    """

    label = "feedback notices"

    def __init__(self, path: Path | str, *, since: str | None = None):
        """Keep the counts in ``path``; ``since`` stamps a new file (tests pin it)."""
        super().__init__(path)
        if self.get(_SINCE) is None:
            self.modify(_SINCE, lambda v: v or since or now_iso())

    def valid(self, value: Any) -> bool:
        """An entry is a count with the time of its last notice, or the ``since`` stamp."""
        return isinstance(value, str) or (
            isinstance(value, dict) and isinstance(value.get("seen"), int)
        )

    @property
    def since(self) -> str:
        """When notices began here (an ISO time)."""
        return self.get(_SINCE) or ""


def seen_at(root: Path | str) -> SeenComments:
    """The counts seen for the data root ``root``."""
    return SeenComments(Path(root) / SEEN_FILE)


def _plural(n: int) -> str:
    return f"{n} new comment" + ("" if n == 1 else "s")


def _older(at: str | None, now: str, seconds: float) -> bool:
    """Whether ``at`` is at least ``seconds`` before ``now`` (no ``at``: yes)."""
    if not at:
        return True
    try:
        return datetime.fromisoformat(now) - datetime.fromisoformat(at) >= timedelta(
            seconds=seconds
        )
    except ValueError:
        return True


def check(
    shares: _Listing,
    *,
    share_base: str | None,
    seen: SeenComments,
    notify: Notify,
    source: Source | None = None,
    click: str | None = None,
    now: str | None = None,
    min_interval_s: float = DFLT_MIN_INTERVAL_S,
) -> list[dict[str, Any]]:
    """Tell the owner of new comments on live feedback shares; answers the notices sent.

    Each notice is ``{"token", "new", "comments"}``. A share whose comments cannot be read
    here is skipped (logged once per check); a notice that ``notify`` could not deliver is
    logged and tried again at the next check. ``click`` is where the notice leads (the
    owner's Shares page).
    """
    now = now or now_iso()
    since = seen.since
    sent: list[dict[str, Any]] = []
    for rec in shares.list():
        if feedback_of(dict(rec)) is None or not rec.get("token"):
            continue
        token = rec["token"]
        try:
            threads = comments_of(dict(rec), share_base=share_base, source=source)
        except CommentsUnreadable as e:
            log.warning("feedback notices: comments not readable here: %s", e)
            return sent  # the same reason for every share: say it once
        except Exception:
            log.exception("feedback notices: reading the comments of a share failed")
            continue
        if threads is None:
            continue
        count = count_comments(threads)

        def decide(prev: Any, count: int = count, rec: Mapping = rec) -> Any:
            if prev is None:  # first sight: made before notices began, or from zero
                if str(rec.get("created") or "") < since:
                    return {"seen": count, "noticed": None}
                prev = {"seen": 0, "noticed": None}
            new = count - prev["seen"]
            if new <= 0:  # nothing new (or some removed): the count follows
                return {**prev, "seen": count}
            if not _older(prev.get("noticed"), now, min_interval_s):
                return prev  # told within the hour: these wait for the next notice
            notify("annals feedback", f"{_plural(new)} on a feedback share", click)
            sent.append({"token": token, "new": new, "comments": count})
            return {"seen": count, "noticed": now}

        try:  # under the file's lock: two server processes never both notify
            seen.modify(token, decide)
        except Exception:
            log.warning("feedback notices: a notice was not delivered", exc_info=True)
    return sent


def ntfy(url: str, *, timeout: float = DFLT_NOTIFY_TIMEOUT_S) -> Notify:
    """A notifier that posts to the ntfy topic ``url``; raises when the relay refuses."""

    def send(title: str, message: str, click: str | None = None) -> None:
        headers = {"Title": title, "Tags": "speech_balloon"}
        if click:
            headers["Click"] = click
        req = urllib.request.Request(
            url, data=message.encode("utf-8"), headers=headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (the owner's URL)
            resp.read()

    return send


def notifier_from_env() -> Notify | None:
    """:func:`ntfy` over ``ANNALS_NOTIFY_URL``, or ``None`` when it is not set."""
    url = os.environ.get(ENV_NOTIFY_URL, "").strip()
    return ntfy(url) if url else None


def check_every_from_env() -> float:
    """``ANNALS_NOTIFY_EVERY`` seconds (at least 30), else :data:`DFLT_CHECK_EVERY_S`."""
    try:
        return max(30.0, float(os.environ.get(ENV_NOTIFY_EVERY, "")))
    except ValueError:
        return float(DFLT_CHECK_EVERY_S)


def notice_in_background(
    run: Callable[[], Any], *, every_s: float = DFLT_CHECK_EVERY_S
) -> tuple[threading.Thread, threading.Event]:
    """Call ``run`` now and then every ``every_s`` seconds on a daemon thread, until the
    returned event is set. A failure is logged, never raised."""
    stop = threading.Event()

    def loop() -> None:
        while not stop.is_set():
            try:
                run()
            except Exception:
                log.warning("feedback notices: the check failed", exc_info=True)
            stop.wait(every_s)

    thread = threading.Thread(target=loop, name="annals-feedback-notice", daemon=True)
    thread.start()
    return thread, stop
