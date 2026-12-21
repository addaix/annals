"""A notice to the owner when readers comment through a feedback link.

A feedback share (:mod:`annals.feedback`) lets its readers comment; the owner sees the count
on the Shares page and the comments with ``annals feedback <id>``. :func:`check` adds the
push: for each live feedback share it reads the comments (:func:`annals.feedback_comments.comments_of`),
compares them with the ones already told, and sends one notice when there are new ones, at
most one per share per ``min_interval_s`` (an hour). Comments that arrive within the hour are
told in the next notice, so none is lost, and a reader writing ten comments in a row makes
one notice. Comments are told by identity, not by count: a comment deleted while another is
written still leaves the new one to tell.

What was told lives beside the share records, in ``feedback-seen.json`` under the data root
(:class:`SeenComments`, one entry per share token, comments kept as short hashes), so a
restart neither repeats a notice nor loses one. A share made before notices began here is
counted from what it has the first time it is checked; one made after starts from nothing,
so a comment made in the minutes before the first check is still told.

``notify`` is the seam: any ``(key, title, message, url) -> id | None`` that raises when it
could not deliver (nothing is then recorded, and the next check tries again). ``key`` is
stable per share (a hash, never its token), so a channel that can update a notice in place
does. When it answers the notice's id and has a ``retract(id)`` (as :func:`notices_notifier`
does), a share's previous notice is withdrawn once the next one is out, so one notice per
share stays: a channel that keeps items (a reminders list, a calendar) and the ``notices``
ledger do not fill up with spent counts.
:func:`notices_notifier` sends through the `notices <https://github.com/thorwhalen/notices>`_
package (its channels, routing and secrets: an ntfy topic, macOS, ...). A notice says how many
comments and where to read them (the owner's Shares page, behind the login), never a title,
a comment or a link token.

:func:`notice_in_background` runs the check on a timer in the server process;
:func:`annals.api.mk_api` starts it when ``ANNALS_NOTIFY=notices`` (``ANNALS_NOTIFY_EVERY``:
seconds between checks).

>>> import tempfile, pathlib
>>> class Shares:
...     def list(self): return [{"token": "t1", "feedback": {}, "created": "2026-01-02T00:00:00+00:00"}]
>>> ids = []
>>> extra = lambda i: {"type": "extra", "at": "2026-01-02", "extra": {"id": i, "comment": "hm", "at": "2026-01-02"}}
>>> source = lambda url: [{"reader": "r", "events": [extra(i) for i in ids]}]
>>> sent = []
>>> seen = SeenComments(pathlib.Path(tempfile.mkdtemp()) / "feedback-seen.json", since="2026-01-01T00:00:00+00:00")
>>> go = lambda now: [n["new"] for n in check(Shares(), share_base="https://x/shared", seen=seen,
...     source=source, notify=lambda *a: sent.append(a), now=now)]
>>> go("2026-01-02T00:00:00+00:00"), sent
([], [])
>>> ids[:] = ["a", "b"]; go("2026-01-02T00:05:00+00:00"), sent[-1][2]
([2], '2 new comments on a feedback share')
>>> ids[:] = ["a", "c"]; go("2026-01-02T00:10:00+00:00")   # b deleted, c new: told after the hour
[]
>>> go("2026-01-02T01:06:00+00:00")
[1]
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol

from annals.feedback_comments import (
    CommentsUnreadable,
    Source,
    comments_of,
)
from annals.jsonstore import JsonFileStore
from annals.share import feedback_of
from annals.store import now_iso

log: logging.Logger = logging.getLogger(__name__)

#: ``notices``: the server tells the owner of new feedback comments through that package
ENV_NOTIFY = "ANNALS_NOTIFY"
#: seconds between two checks of the feedback shares in the server process
ENV_NOTIFY_EVERY = "ANNALS_NOTIFY_EVERY"
DFLT_CHECK_EVERY_S = 300
#: the bounds of ``ANNALS_NOTIFY_EVERY``: a check a minute at most, a day at least
CHECK_EVERY_BOUNDS_S = (30.0, 86400.0)
#: at most one notice per share in this many seconds
DFLT_MIN_INTERVAL_S = 3600
#: the file, under the data root, that keeps what was told
SEEN_FILE = "feedback-seen.json"
NOTICE_TITLE = "annals feedback"

Notify = Callable[[str, str, str, "str | None"], "str | None"]
#: the entry holding when notices began here
_SINCE = "_since"


class _Listing(Protocol):
    def list(self) -> Iterable[Mapping[str, Any]]: ...


def _short(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class SeenComments(JsonFileStore):
    """``{token: {"told": [comment hash, ...], "noticed": iso | None, "notice": id}}`` (the
    last notice's id, when the notifier gave one), plus ``_since``:
    ``{"at": iso}``, when notices began here (shares made after it start from nothing).

    ``_since`` is written the first time the file is made (``since`` given, else now). What
    was told but could not be written (a full disk) is kept in memory too, so a notice is
    not sent again at every check.
    """

    label = "feedback notices"

    def __init__(self, path: Path | str, *, since: str | None = None):
        """Keep what was told in ``path``; ``since`` stamps a new file (tests pin it)."""
        super().__init__(path)
        self.unsaved: dict[str, dict[str, Any]] = {}
        if not isinstance(self.get(_SINCE), dict):
            self.modify(
                _SINCE,
                lambda v: v if isinstance(v, dict) else {"at": since or now_iso()},
            )

    def valid(self, value: Any) -> bool:
        """An entry is the hashes told with the time of the last notice, or the ``_since`` stamp."""
        return isinstance(value, dict) and (
            isinstance(value.get("told"), list) or isinstance(value.get("at"), str)
        )

    @property
    def since(self) -> str:
        """When notices began here (an ISO time)."""
        v = self.get(_SINCE)
        return v.get("at", "") if isinstance(v, dict) else ""


def seen_at(root: Path | str) -> SeenComments:
    """What was told, for the data root ``root``."""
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


def _merged(disk: Any, held: dict[str, Any] | None) -> Any:
    """What was told, from the record on disk and the one held in memory (sent, not yet
    written): the comments either told, and the later notice with its id. Neither replaces
    the other, since another server process may have written the disk meanwhile.

    >>> _merged({"told": ["a"], "noticed": "2026-01-02", "notice": "n1"},
    ...         {"told": ["b"], "noticed": "2026-01-01", "notice": "n0"})
    {'told': ['a', 'b'], 'noticed': '2026-01-02', 'notice': 'n1'}
    """
    if not held:
        return disk
    if not isinstance(disk, dict) or not isinstance(disk.get("told"), list):
        return held
    later = max((disk, held), key=lambda r: str(r.get("noticed") or ""))
    out = {"told": sorted(set(disk["told"]) | set(held.get("told") or []))}
    out["noticed"] = later.get("noticed")
    ids = (r.get("notice") for r in (later, disk, held))
    if notice := next((i for i in ids if isinstance(i, str) and i), None):
        out["notice"] = notice  # the last id there is, so it can still be withdrawn
    return out


def _comment_hashes(threads: list[dict[str, Any]]) -> set[str]:
    return {
        _short(f"{c.get('reader', '')}\x1f{c.get('id', '')}")
        for t in threads
        for c in t.get("comments", [])
    }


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
    retract: Callable[[str], Any] | None = None,
) -> list[dict[str, Any]]:
    """Tell the owner of new comments on live feedback shares; answers the notices sent.

    Each notice is ``{"token", "new", "comments"}``. A share whose comments cannot be read
    here is skipped, with one log line per reason and check (the link token left out); a
    notice that ``notify`` could not deliver is logged and tried again at the next check.
    ``click`` is where the notice leads (the owner's Shares page). ``retract`` (default:
    ``notify``'s own ``retract``, if it has one) withdraws a share's previous notice once
    the next one is out; a failure there is logged, never raised. A notice sent but not
    recorded (a full disk) still withdraws the one before; should this process then stop
    before the record is written, that newer notice is not withdrawn later: one stays.
    """
    if retract is None:
        retract = getattr(notify, "retract", None)
    now = now or now_iso()
    since = seen.since
    sent: list[dict[str, Any]] = []
    reasons: set[str] = set()
    for rec in shares.list():
        token = rec.get("token")
        if not token or feedback_of(dict(rec)) is None:
            continue
        try:
            threads = comments_of(dict(rec), share_base=share_base, source=source)
        except CommentsUnreadable as e:
            reasons.add(str(e).replace(str(token), "<token>"))
            continue
        except Exception as e:
            reasons.add(f"{type(e).__name__} reading a share's comments")
            continue
        if threads is None:
            continue
        now_told = _comment_hashes(threads)
        prev = seen.unsaved.get(token) or seen.get(token)
        if (
            prev
            and token not in seen.unsaved
            and now_told <= set(prev.get("told") or [])
        ):
            continue  # nothing new, nothing held in memory: no write
        delivered: dict[str, Any] = {}
        retired: list[str] = []

        def decide(
            prev: Any, now_told=now_told, rec=rec, token=token, retired=retired
        ) -> Any:
            prev = _merged(prev, seen.unsaved.get(token))
            if not isinstance(prev, dict) or not isinstance(prev.get("told"), list):
                if prev is None and str(rec.get("created") or "") < since:
                    # made before notices began here: what it has is not news
                    return {"told": sorted(now_told), "noticed": None}
                prev = {"told": [], "noticed": None}
            told = set(prev["told"])
            new = now_told - told
            if not new:
                return prev
            if not _older(prev.get("noticed"), now, min_interval_s):
                return prev  # told within the hour: these wait for the next notice
            notice = notify(
                _short(token),
                NOTICE_TITLE,
                f"{_plural(len(new))} on a feedback share",
                click,
            )
            out = {"told": sorted(told | now_told), "noticed": now}
            if isinstance(notice, str) and notice:
                out["notice"] = notice
            elif isinstance(prev.get("notice"), str) and prev["notice"]:
                # no id this time: the last one is still the one to withdraw
                out["notice"] = prev["notice"]
            if prev.get("notice") and prev["notice"] != out.get("notice"):
                retired.append(prev["notice"])
            delivered.update(out)
            sent.append({"token": token, "new": len(new), "comments": len(now_told)})
            return out

        try:  # under the file's lock: two server processes never both notify
            seen.modify(token, decide)
            seen.unsaved.pop(token, None)
        except Exception:
            if (
                delivered
            ):  # sent, but not written: remember it here so it is not sent again
                seen.unsaved[token] = delivered
                log.warning(
                    "feedback notices: a notice was sent but could not be recorded",
                    exc_info=True,
                )
            else:
                log.warning(
                    "feedback notices: a notice was not delivered", exc_info=True
                )
        for old in retired if delivered and retract else ():
            try:  # the newer one is out: the spent count goes
                retract(old)
            except Exception:
                log.warning(
                    "feedback notices: a previous notice could not be withdrawn",
                    exc_info=True,
                )
    for reason in sorted(reasons):
        log.warning("feedback notices: comments not readable here: %s", reason)
    return sent


def notices_notifier(
    *,
    send: Callable[[Any], Any] | None = None,
    retract: Callable[[str], Any] | None = None,
    clock: Callable[[], datetime] | None = None,
) -> Notify:
    """A notifier that sends through the ``notices`` package (``pip install notices``): its
    routing picks the channels (an ntfy topic, a macOS banner, ...) and holds their secrets.
    It keeps its record of what it sent under the server user's home and reads its channel
    settings (``NTFY_TOPIC``, ...) from the server's environment.

    Each notice is a new one (its id carries the time): ``notices`` treats a notice it has
    already sent, same id and same text, as delivered, and "1 new comment" is often said
    twice. The notifier answers the notice's id, and its ``retract(id)`` withdraws one
    (``notices.retract``): :func:`check` withdraws a share's previous notice so. Raises
    ``ImportError`` when the package is not installed, and the returned notifier raises
    ``RuntimeError`` when no channel took the notice. ``send`` and ``retract`` replace
    ``notices.send`` and ``notices.retract``, ``clock`` the current time (tests).
    """
    from notices import Notice

    if send is None:
        from notices import send
    if retract is None:  # an older notices has none: nothing is withdrawn then
        import notices

        retract = getattr(notices, "retract", None)

    def notify(key: str, title: str, message: str, url: str | None = None) -> str:
        stamp = (clock() if clock else datetime.now(timezone.utc)).strftime(
            "%Y%m%dT%H%M%S%f"
        )
        notice = Notice(
            id=f"annals-feedback-{key}-{stamp}",
            title=title,
            description=message,
            url=url,
            kind="feedback",
            project="annals",
            redacted_title=message,  # a count: nothing to hide from a public relay
        )
        receipts = send(notice) or []
        if not any(getattr(r, "live", False) for r in receipts):
            errors = "; ".join(
                str(getattr(r, "error", None) or getattr(r, "status", r))
                for r in receipts
            )
            raise RuntimeError(
                f"no channel took the notice ({errors or 'no channel routed'})"
            )
        return notice.id

    notify.retract = retract  # type: ignore[attr-defined]
    return notify


def notifier_from_env() -> Notify | None:
    """The notifier ``ANNALS_NOTIFY`` names (``notices``), or ``None`` when it is not set.
    Raises ``ValueError`` for another value and ``ImportError`` when its package is missing."""
    name = os.environ.get(ENV_NOTIFY, "").strip().lower()
    if not name:
        return None
    if name != "notices":
        raise ValueError(
            f"{ENV_NOTIFY}={name!r}: the one notifier offered is 'notices'"
        )
    return notices_notifier()


def check_every_from_env() -> float:
    """``ANNALS_NOTIFY_EVERY`` seconds, within :data:`CHECK_EVERY_BOUNDS_S`, else
    :data:`DFLT_CHECK_EVERY_S`."""
    lo, hi = CHECK_EVERY_BOUNDS_S
    try:
        value = float(os.environ.get(ENV_NOTIFY_EVERY, ""))
    except ValueError:
        return float(DFLT_CHECK_EVERY_S)
    return min(hi, max(lo, value)) if value == value else float(DFLT_CHECK_EVERY_S)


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
