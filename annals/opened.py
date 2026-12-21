"""Which documents each reader has opened, and when: so the list can show what is unread.

The page records an open each time a reader's document page loads. A record, per reader
and document::

    {"first": "2026-12-20T10:00:00+00:00", "last": "2026-12-21T08:30:00+00:00", "n": 3}

A document is **unread** for a reader (:func:`read_state`) when they never opened it, or
when it changed (a new version) after they last did: by its ``applied``, when it went live
on this machine, on the same clock as the opens; else by its ``updated``, stamped where it
was published. A version published elsewhere arrives later than it was made (an outbox
pulled once a minute, a clock behind or ahead): its ``updated`` may be older than an open
of the version before it, or newer than every open to come. Documents published
before the reader's first open anywhere count as read: before that, nothing was recorded,
and calling every older document unread would bury the new ones.

Records live under the data root, one JSON file per reader (``opened/<reader>.json``),
through :class:`annals.jsonstore.JsonFileStore`, as the listening records do.
:func:`for_reader` is the seam: any ``(reader) -> store`` callable whose stores are
:class:`annals.listening.Records` can replace it (``mk_api(opened=...)``).

>>> rec = record_open(None, now="2026-12-20T10:00:00+00:00")
>>> rec = record_open(rec, now="2026-12-21T08:30:00+00:00")
>>> rec
{'first': '2026-12-20T10:00:00+00:00', 'last': '2026-12-21T08:30:00+00:00', 'n': 2}
>>> since = "2026-12-01T00:00:00+00:00"
>>> read_state({"created": "2026-12-19T00:00:00+00:00"}, rec, since=since)
'read'
>>> read_state({"created": "2026-12-19T00:00:00+00:00", "updated": "2026-12-22T00:00:00+00:00"}, rec, since=since)
'updated'
>>> late = {"created": "2026-12-19T00:00:00+00:00", "updated": "2026-12-21T08:00:00+00:00",
...         "applied": "2026-12-21T09:00:00+00:00"}  # made before the open, arrived after it
>>> read_state(late, rec, since=since)
'updated'
>>> read_state({"created": "2026-12-19T00:00:00+00:00"}, None, since=since)
'unread'
>>> read_state({"created": "2026-11-19T00:00:00+00:00"}, None, since=since)  # before tracking began
'read'
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from annals.jsonstore import JsonFileStore
from annals.listening import Records, reader_file
from annals.store import now_iso

FOLDER = "opened"
UNREAD, UPDATED, READ = "unread", "updated", "read"
#: what a document reads as, in the order the page offers them as filters
STATES = (UNREAD, UPDATED, READ)


def record_open(
    record: dict[str, Any] | None, *, now: str | None = None
) -> dict[str, Any]:
    """``record`` with one more open, at ``now`` (default: this moment, in the format every
    meta.json uses, so times compare as strings)."""
    now = now or now_iso()
    rec = dict(record or {})
    rec.setdefault("first", now)
    rec["last"] = max(now, rec.get("last", now))
    rec["n"] = int(rec.get("n", 0)) + 1
    return rec


def since(records: dict[str, Any]) -> str | None:
    """When this reader's opens began to be recorded: their first open, or ``None``."""
    firsts = [r.get("first") for r in records.values() if isinstance(r, dict)]
    return min((f for f in firsts if isinstance(f, str)), default=None)


def read_state(
    meta: dict[str, Any], record: dict[str, Any] | None, *, since: str | None
) -> str:
    """``unread``, ``updated`` or ``read`` (:data:`STATES`) for a document's ``meta``.

    ``record`` is the reader's open record of it (or ``None``), ``since`` when their opens
    began to be recorded (:func:`since`; ``None``: nothing recorded yet, so nothing is unread).
    """
    if record:
        changed = meta.get("applied") or meta.get("updated") or ""
        return UPDATED if changed and changed > record.get("last", "") else READ
    created = meta.get("created") or ""
    return UNREAD if since and created and created >= since else READ


class OpenedStore(JsonFileStore):
    """One reader's open records: ``{doc_id: {"first", "last", "n"}}`` in one JSON file."""

    label = "annals opened"

    def valid(self, value: Any) -> bool:
        """An open record is a dict with a ``last`` time."""
        return isinstance(value, dict) and isinstance(value.get("last"), str)


ForReader = Callable[[str], Records]


def for_reader(root: Path | str) -> ForReader:
    """The default seam: each reader's records in ``<root>/opened/<reader>.json``."""
    folder = Path(root) / FOLDER
    cache: dict[str, OpenedStore] = {}

    def get(reader: str) -> OpenedStore:
        name = reader_file(reader)
        if name not in cache:
            cache[name] = OpenedStore(folder / name)
        return cache[name]

    return get
