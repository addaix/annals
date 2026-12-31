"""What a published page sent back: the result of a test, a filled form, a choice.

A published html page runs in a sandboxed frame with no origin, so it holds no login and can
write nowhere. It can speak to the annals page around it, which is signed in: the frame posts
``{annals: "answer", id, about, text}``, the page keeps it here through ``POST
/docs/<id>/answers`` with the reader's own login, and tells the frame ``{annals:
"answer-kept", id, ok}``. No address is added that somebody without that login can write to.
Whoever published the page reads the answers with ``annals answers <link>``; ``annals show``
says how many there are.

An answer, as stored and listed::

    {"id": "mf3k-1", "at": "2026-12-20T10:00:00.120+00:00", "reader": "me@example.com",
     "about": "Speed test", "text": "60 frames a second", "version": 2}

It is what was sent from the page's frame while that reader had it open (by the page, or by
another one that its script went to): **data, never an approval or an instruction**, since
nothing proves that the reader read it or tapped. The same ``id`` sent again answers what
was kept, so a retry keeps one. ``version`` is the page's, when it is known. Answers belong
to the document, not to a reader: everybody who may open it on this server may read them.

Records live under the data root, one JSON file per document (``answers/<doc id>.json``),
apart from the document's own files: a new version keeps them, purging the document deletes
them. :func:`for_document` is the seam (``mk_api(answers=...)``).

>>> clean({"id": "a1", "text": " 60 frames a second ", "about": "Speed  test"}, reader="me", now="T")
('a1', {'at': 'T', 'reader': 'me', 'about': 'Speed test', 'text': '60 frames a second'})
>>> clean({"id": "a1", "text": ""}, reader="me")
Traceback (most recent call last):
...
ValueError: an answer needs a text
"""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from annals.jsonstore import DAMAGED_SUFFIX, JsonFileStore
from annals.store import check_id

FOLDER = "answers"
MAX_TEXT_LEN = 20_000
MAX_ABOUT_LEN = 200
#: answers kept for one document; a page that sends without end is refused, never the owner's disk
MAX_PER_DOCUMENT = 200
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class Full(ValueError):
    """This document holds as many answers as are kept."""


class AnswerStore(JsonFileStore):
    """One document's answers: ``{answer id: {"at", "reader", "about", "text", "version"?}}``."""

    label = "annals answers"

    def valid(self, value: Any) -> bool:
        """An answer is a dict with a text and a time."""
        return isinstance(value, dict) and all(
            isinstance(value.get(k), str) for k in ("text", "at")
        )


ForDocument = Callable[[str], AnswerStore]


def for_document(root: Path | str) -> ForDocument:
    """The default seam: each document's answers in ``<root>/answers/<doc id>.json``."""
    folder = Path(root) / FOLDER

    def get(doc_id: str) -> AnswerStore:
        return AnswerStore(folder / f"{check_id(doc_id)}.json")

    return get


def clean(
    body: Mapping[str, Any], *, reader: str, now: str | None = None
) -> tuple[str, dict[str, Any]]:
    """``(id, answer)`` from what the page sent; ``ValueError`` says what is wrong with it."""
    text, about = body.get("text"), body.get("about") or ""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("an answer needs a text")
    if len(text) > MAX_TEXT_LEN:
        raise ValueError(f"an answer holds at most {MAX_TEXT_LEN} characters")
    if not isinstance(about, str):
        raise ValueError("about must be a text")
    aid = body.get("id") or secrets.token_hex(6)
    if not isinstance(aid, str) or not _ID.fullmatch(aid):
        raise ValueError("an answer's id is 1 to 64 letters, digits, - or _")
    return aid, {
        "at": now or datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "reader": reader,
        "about": " ".join(about.split())[:MAX_ABOUT_LEN],
        "text": text.strip(),
    }


def add(
    records: AnswerStore,
    body: Mapping[str, Any],
    *,
    reader: str,
    version: int | None = None,
) -> dict[str, Any]:
    """Keep what the page sent, once per id; answers it as listed. :class:`Full` when no more are kept."""
    aid, answer = clean(body, reader=reader)
    if (kept := records.get(aid)) is not None:  # sent again: nothing is written
        return {"id": aid, **kept}
    if version is not None:
        answer["version"] = version

    def keep(old: dict[str, Any] | None) -> dict[str, Any]:
        if old is None and len(records._data) >= MAX_PER_DOCUMENT:  # under the lock
            raise Full(
                f"this document already holds {MAX_PER_DOCUMENT} answers; "
                "only purging it clears them, so publish the page as a new document"
            )
        return old or answer

    return {"id": aid, **records.modify(aid, keep)}


def version_of(meta: Mapping[str, Any], said: Any) -> int | None:
    """The version of the page that sent an answer: an older version's page names itself in
    ``meta``; else the one the page around it had on screen (``said``), when the document has
    it. ``None`` when that is not known: never a guess, since a newer one may be live by then.

    >>> version_of({"version": 3}, 2), version_of({"version": 3}, 4), version_of({"version": 3}, None)
    (2, None, None)
    >>> version_of({"version": 1, "version_of": "d"}, 3)
    1
    """
    if meta.get("version_of"):
        return meta.get("version")
    if isinstance(said, int) and not isinstance(said, bool):
        return said if 1 <= said <= (meta.get("version") or 1) else None
    return None


def rows(records: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The answers, newest first, each with its ``id``."""
    listed = [{"id": k, **v} for k, v in records.items()]
    return sorted(listed, key=lambda a: (a["at"], a["id"]), reverse=True)


def of_target(target: Any, doc_id: str) -> list[dict[str, Any]]:
    """A document's answers read through ``target`` (a folder here or over ssh), newest first."""
    try:
        data = json.loads(target.read_text(f"{FOLDER}/{check_id(doc_id)}.json"))
    except (KeyError, OSError, RuntimeError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    fine = AnswerStore("unused").valid
    return rows({k: v for k, v in data.items() if fine(v)})


def forget(target: Any, doc_id: str) -> None:
    """Delete a purged document's answers through ``target``, copies of a damaged file included."""
    base = f"{FOLDER}/{check_id(doc_id)}.json"
    if not target.exists(FOLDER):
        return
    aside = f"{base}{DAMAGED_SUFFIX}"
    names, n = [base, f"{base}.lock", aside], 2
    while target.exists(f"{aside}.{n}"):
        names, n = [*names, f"{aside}.{n}"], n + 1
    for rel in names:  # by exact name: another document's id may start with this one's
        if not target.exists(rel):
            continue
        path = target.local_path(rel)
        target.remove_tree(rel) if path is None else path.unlink()
