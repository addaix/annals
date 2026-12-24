"""What another annals, or a room, shows and is withdrawn or closed here (``annals still-open``).

Pages are copied, then binned, deleted or made private where they came from, and the copy may
still be there. :func:`still_open` finds those: it takes what the other place serves from the
folders that are there, each earlier version too, and asks this annals about each, by the
rules a copy and a share go by (:func:`annals.records.closing_tags`,
:func:`annals.store.withdrawn_from`). Ids and states, no titles. It changes nothing.
"""

from __future__ import annotations

import json
import shlex
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from annals.records import closing_tags
from annals.share import PRIVATE_TAG, Shares, _heeds_private, tags_through
from annals.sources import PUBLISHED, mk_key
from annals.store import (
    COPIED,
    DOCS,
    LOCK_PREFIX,
    META,
    PENDING_SEP,
    VERSION_SEP,
    VERSIONS,
    DocStore,
    is_record,
    made_of,
    mark_of,
    meta_reader,
    split_version,
    withdrawn_from,
)
from annals.tags import reads_as, split_tags
from annals.target import SshTarget

IN_BIN_HERE = "it is in the bin here"
UNREADABLE_HERE = "its record cannot be read here"
UNREADABLE_THERE = "its record cannot be read there"
PRIVATE_HERE = "private here"
PRIVATE_SOON = "private here, in a version that is about to go live"
PRIVATE_THERE = "private there, which closes nothing in a room"


@dataclass
class _Side:
    """One of the two places, and what is asked of it more than once."""

    store: DocStore
    owners: dict[str, list[str]] = field(init=False)
    #: the record of every document that can be read, and of every pending replacement
    metas: dict[str, dict[str, Any]] = field(init=False)

    def __post_init__(self):
        if not self.store.target.exists(DOCS):
            raise ValueError(f"no documents in {self.store.target.describe()}")
        self.owners = tags_through(self.store.target)
        self.metas = {m["id"]: m for m in self.store.list() if is_record(m)}
        self.read = meta_reader(self.store)

    def is_private(self, meta: dict[str, Any]) -> bool:
        tags = {PRIVATE_TAG}
        return bool(
            closing_tags(self.store, meta, [self.owners], skip=tags, read=self.read)
        )

    def withdrawn_from(self, meta: dict[str, Any]) -> list[str]:
        return withdrawn_from(self.store, meta, read=self.read)

    def version(self, doc_id: str, n: Any) -> dict[str, Any] | None:
        """The record of version ``n`` of a document, the current one included."""
        now = self.read(doc_id)
        if now is not None and str(now.get("version", 1)) == str(n):
            return now
        return self.read(f"{doc_id}{VERSION_SEP}{n}")


def still_open(src: DocStore, dst: DocStore, *, room: bool) -> dict[str, Any]:
    """The pages of ``dst`` that its readers can open and that are withdrawn or closed in
    ``src``: ``{"looked_at", "pages": [{"id", "why"}], "only_there": [id]}``.

    ``room``: whether ``dst`` shows what it holds whatever its tags. ``only_there`` are open
    there and unknown here: published there, or copied by an earlier version of annals and
    deleted here since. Pass stores that do not settle, and nothing is written."""
    here, there = _Side(src), _Side(dst)
    by_link = set() if room else _opened_by_links(dst)
    pages: list[dict[str, Any]] = []
    only_there: list[str] = []

    def is_open(meta: dict[str, Any], doc_id: str) -> bool:
        if there.withdrawn_from(meta):
            return False
        return room or doc_id in by_link or not there.is_private(meta)

    def add(ref: str, why: list[str]) -> bool:
        if why:
            pages.append({"id": ref, "why": list(dict.fromkeys(why))})
        return bool(why)

    served = dict(_served(there))
    versions = _versions(dst, served)
    here.read.prime([*served, *_refs(versions)])
    there.read.prime([*served, *_refs(versions)])
    for shown, meta in served.items():
        doc_id = shown.rpartition(PENDING_SEP)[0] or shown
        if meta is None:
            add(shown, [UNREADABLE_THERE])
        if meta is None or not is_open(meta, doc_id):
            continue
        said = _said_there(there, doc_id, meta) if room else []
        if _is_unknown(here, doc_id) and COPIED not in meta:
            if not add(shown, [*_made_from_withdrawn(here, there, meta), *said]):
                only_there.append(shown)
            continue
        if add(shown, [*_closed_here(here, there, doc_id, meta), *said]):
            continue
        for n in versions.get(shown, ()):
            ref = f"{shown}{VERSION_SEP}{n}"
            past = there.read(ref)
            if past is None or not is_record(past):
                add(ref, [UNREADABLE_THERE])
            elif is_open(past, doc_id):
                why = _version_closed_here(here, doc_id, n, copied=COPIED in meta)
                add(ref, [*why, *(_said_there(there, doc_id, past) if room else [])])
    return {
        "looked_at": len(served),
        "pages": sorted(pages, key=lambda p: p["id"]),
        "only_there": sorted(only_there),
    }


def _served(there: _Side) -> Iterator[tuple[str, dict[str, Any] | None]]:
    """``(id, record)`` of every page that the place serves now, or at its next reading: one
    between two renames, and a new version of a page that is gone, are there too."""
    target = there.store.target
    names = target.list_dirs(DOCS)
    live = {n for n in names if not n.startswith(".") and PENDING_SEP not in n}
    for name in sorted(live):
        yield name, there.metas.get(name)
    for name in names:
        if name.startswith(LOCK_PREFIX):
            doc_id, old = name.removeprefix(LOCK_PREFIX), f"{DOCS}/{name}/old/{META}"
            if doc_id not in live and target.exists(old):
                meta = None
                with suppress(OSError, RuntimeError, ValueError):
                    meta = json.loads(target.read_text(old))
                yield doc_id, meta if is_record(meta) else None
        elif not name.startswith(".") and PENDING_SEP in name:
            if name.rpartition(PENDING_SEP)[0] not in live:
                yield name, there.metas.get(name)


def _versions(store: DocStore, ids: Iterable[str]) -> dict[str, list[str]]:
    """The names of the earlier versions that are there, by document; one call over ssh."""
    if not isinstance(store.target, SshTarget):
        found = ((i, store.target.list_dirs(f"{DOCS}/{i}/{VERSIONS}")) for i in ids)
        return {i: ns for i, ns in found if ns}
    docs = shlex.quote(f"{store.target.root}/{DOCS}")
    out: dict[str, list[str]] = {}
    for line in store.target.run(
        f"cd {docs} && for d in */{VERSIONS}/*/; do "
        '[ -d "$d" ] && printf "%s\\n" "$d"; done; true'
    ).splitlines():
        doc_id, _, n = line.rstrip("/").partition(f"/{VERSIONS}/")
        out.setdefault(doc_id, []).append(n)
    return out


def _refs(versions: dict[str, list[str]]) -> list[str]:
    return [f"{i}{VERSION_SEP}{n}" for i, ns in versions.items() for n in ns]


def _opened_by_links(store: DocStore) -> set[str]:
    """The documents that a live share link there opens although they are private."""
    links = (r for r in Shares(store).list() if not _heeds_private(r))
    return {i for r in links for i in r["docs"]}


def _is_unknown(here: _Side, doc_id: str) -> bool:
    """Whether nothing here says that ``doc_id`` ever was."""
    return here.read(doc_id) is None and mark_of(doc_id) not in here.read.taken_out()


def _closed_here(
    here: _Side, there: _Side, doc_id: str, meta: dict[str, Any]
) -> list[str]:
    """Why the page that ``meta`` is the record of there is not open here."""
    own = here.read(doc_id)
    if own is None or own.get("purged"):
        return ["not here" if _is_unknown(here, doc_id) else "deleted here"]
    if own.get("unreadable"):
        return [UNREADABLE_HERE, *_made_from_withdrawn(here, there, meta)]
    why = [IN_BIN_HERE] if own.get("in_trash") else []
    if here.is_private(own):
        why.append(PRIVATE_HERE)
    elif any(
        m.get("replaces") == doc_id and here.is_private(m) for m in here.metas.values()
    ):
        why.append(PRIVATE_SOON)
    if found := here.withdrawn_from(own):
        why.append(f"made from {', '.join(found)}")
    n = meta.get("version", 1)
    if why or str(n) == str(own.get("version", 1)):
        return why
    past = _version_closed_here(here, doc_id, n, copied=COPIED in meta)
    return [f"it shows version {n}: {said}" for said in past]


def _version_closed_here(
    here: _Side, doc_id: str, n: Any, *, copied: bool
) -> list[str]:
    """Why version ``n`` of a page is not open here. One that is not here at all counts
    when it came from here (``copied``), not when it was published there."""
    own = here.version(doc_id, n)
    if own is None:
        ref = f"{here.store.doc_rel(split_version(doc_id)[0])}/{VERSIONS}/{n}"
        if here.store.target.exists(ref):
            return [UNREADABLE_HERE]
        return ["not here"] if copied else []
    why = [PRIVATE_HERE] if here.is_private(own) else []
    if found := here.withdrawn_from(own):
        why.append(f"made from {', '.join(found)}")
    return why


def _made_from_withdrawn(here: _Side, there: _Side, meta: dict[str, Any]) -> list[str]:
    """For a page that nothing readable here tells of: what its record there says."""
    marks = made_of(there.store, meta, read=there.read)
    gone = here.read.taken_out().intersection(marks)
    return ["made from a page withdrawn here"] if gone else []


def _said_there(there: _Side, doc_id: str, meta: dict[str, Any]) -> list[str]:
    owners = there.owners.get(mk_key(PUBLISHED, doc_id), ())
    tags = [*split_tags(meta.get("tags") or ()), *owners]
    return [PRIVATE_THERE] if any(reads_as(PRIVATE_TAG, t) for t in tags) else []
