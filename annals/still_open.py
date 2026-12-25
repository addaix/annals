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
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from annals.records import closing_tags, is_withheld
from annals.share import PRIVATE_TAG, Shares, _heeds_private, tags_through
from annals.store import (
    COPIED,
    DOCS,
    LOCK_PREFIX,
    META,
    PENDING_SEP,
    READ_BATCH,
    TRASH,
    VERSION_SEP,
    VERSIONS,
    DocStore,
    carried_by,
    is_record,
    made_of,
    mark_of,
    meta_reader,
    parents_of,
    split_version,
    withdrawn_from,
)
from annals.target import SshTarget

IN_BIN_HERE = "it is in the bin here"
UNREADABLE_HERE = "its record cannot be read here"
UNREADABLE_THERE = "its record cannot be read there"
PRIVATE_HERE = "private here"
PRIVATE_SOON = "private here, in a version that is about to go live"
PRIVATE_THERE = "private there, which closes nothing in a room"
ODD_RECORD = "one of its records cannot be read"

#: what a field that annals did not write that way raises where it is used
_ODD = (AttributeError, KeyError, OverflowError, TypeError, ValueError)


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
        #: the id of every document that is here, by its :func:`annals.store.mark_of`
        self.marks = {mark_of(i): i for i in self.store.target.list_dirs(DOCS)}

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


@dataclass
class _Page:
    """A page the other place serves: its id there, the folder it is in, and its record."""

    id: str
    folder: str
    meta: dict[str, Any] | None
    #: the records of its earlier versions, by number
    past: dict[int, dict[str, Any] | None] = field(default_factory=dict)

    @property
    def doc_id(self) -> str:
        return self.id.rpartition(PENDING_SEP)[0] or self.id


def still_open(src: DocStore, dst: DocStore, *, room: bool) -> dict[str, Any]:
    """The pages of ``dst`` that its readers can open and that are withdrawn or closed in
    ``src``: ``{"looked_at", "pages": [{"id", "why"}], "only_there": [id]}``.

    ``room``: whether ``dst`` shows what it holds whatever its tags. ``only_there`` are open
    there and unknown here: published there, or copied by an earlier version of annals and
    deleted here since. Pass stores that do not settle, and nothing is written."""
    here, there = _Side(src), _Side(dst)
    by_link = set() if room else _opened_by_links(dst)
    why: dict[str, list[str]] = {}
    only_there: list[str] = []

    def is_open(meta: dict[str, Any], doc_id: str) -> bool:
        if there.withdrawn_from(meta):
            return False
        return room or doc_id in by_link or not there.is_private(meta)

    def said_there(meta: dict[str, Any], doc_id: str) -> list[str]:
        named = {**meta, "id": doc_id}
        private = room and is_withheld(named, there.owners, (PRIVATE_TAG,))
        return [PRIVATE_THERE] if private else []

    def judge(page: _Page) -> None:
        meta, doc_id = page.meta, page.doc_id
        if meta is not None and not isinstance(meta.get("version", 1), int):
            raise TypeError("version")
        if meta is None:
            why[page.id] = [UNREADABLE_THERE]
        elif is_open(meta, doc_id):
            n, unknown = meta.get("version", 1), _is_unknown(here, doc_id)
            made = _made_from_closed(here, there, doc_id, n, meta)
            if unknown and COPIED not in meta:
                if not (found := [*made, *said_there(meta, doc_id)]):
                    only_there.append(page.id)
            else:
                found = _closed_here(here, doc_id, meta) or made
                found = [*found, *said_there(meta, doc_id)]
            if found:
                why[page.id] = found
        elif not room:
            return  # a link opens the versions of a page with the page
        if page.id in why:
            return
        for n, past in page.past.items():
            ref = f"{page.id}{VERSION_SEP}{n}"
            if past is None:
                why[ref] = [UNREADABLE_THERE]
            elif is_open(past, doc_id):
                copied = COPIED in past or COPIED in (meta or {})
                found = _version_closed_here(here, doc_id, n, copied=copied)
                found = found or _made_from_closed(here, there, doc_id, n, past)
                if found := [*found, *said_there(past, doc_id)]:
                    why[ref] = found

    pages = _served(there)
    refs = [f"{p.doc_id}{VERSION_SEP}{n}" for p in pages for n in p.past]
    for side in (here, there):
        side.read.prime([*(p.doc_id for p in pages), *refs])
    for page in pages:
        try:
            judge(page)
        except _ODD:  # a field is not what annals writes there: say so, and go on
            why[page.id] = [ODD_RECORD]
    found = ({"id": i, "why": list(dict.fromkeys(w))} for i, w in sorted(why.items()))
    return {
        "looked_at": len(pages),
        "pages": list(found),
        "only_there": sorted(i for i in only_there if i not in why),
    }


def _served(there: _Side) -> list[_Page]:
    """Every page that the place serves now, or at its next reading: one between two
    renames, and a new version of a page that is gone, are there too."""
    target = there.store.target
    names = target.list_dirs(DOCS)
    live = {n for n in names if not n.startswith(".") and PENDING_SEP not in n}
    versions = _versions(there.store)
    pages = []
    for name in names:
        folder = f"{DOCS}/{name}"
        if name in live:
            meta = there.metas.get(name)
            if meta is None and name not in versions:
                if not target.exists(f"{folder}/{META}"):
                    continue  # a folder, no page
            pages.append(_Page(name, folder, meta))
        elif name.startswith(LOCK_PREFIX):
            doc_id, folder = name.removeprefix(LOCK_PREFIX), f"{folder}/old"
            if doc_id not in live and target.exists(f"{folder}/{META}"):
                meta = _records(target, [folder])[folder]
                pages.append(_Page(doc_id, folder, meta))
        elif not name.startswith(".") and PENDING_SEP in name:
            doc_id = name.rpartition(PENDING_SEP)[0]
            if doc_id not in live and not target.exists(f"{TRASH}/{doc_id}"):
                pages.append(_Page(name, folder, there.metas.get(name)))
    at = {
        f"{p.folder}/{VERSIONS}/{n}": (p, n)
        for p in pages
        for n in versions.get(p.folder.removeprefix(f"{DOCS}/"), ())
    }
    for folder, meta in _records(target, at).items():
        page, n = at[folder]
        if meta is not None:
            ref = f"{page.doc_id}{VERSION_SEP}{n}"
            meta = {**meta, "id": ref, "version_of": page.doc_id, "version": n}
        page.past[n] = meta
    return pages


def _versions(store: DocStore) -> dict[str, list[int]]:
    """The numbers of the earlier versions that are there, by the folder (in ``docs/``) of
    the document; one call over ssh."""
    out: dict[str, list[int]] = {}

    def add(folder: str, name: str) -> None:
        if name.isdecimal() and str(int(name)) == name:  # what ``<id>@<n>`` can name
            out.setdefault(folder, []).append(int(name))

    target = store.target
    if not isinstance(target, SshTarget):
        for name in target.list_dirs(DOCS):
            folder = f"{name}/old" if name.startswith(LOCK_PREFIX) else name
            for n in target.list_dirs(f"{DOCS}/{folder}/{VERSIONS}"):
                add(folder, n)
        return out
    listed = target.run(
        f"cd {shlex.quote(f'{target.root}/{DOCS}')} && "
        f"for d in */{VERSIONS}/*/ {LOCK_PREFIX}*/old/{VERSIONS}/*/; do "
        '[ -d "$d" ] && printf "%s\\n" "$d"; done; true'
    )
    for line in listed.splitlines():
        folder, _, n = line.rstrip("/").partition(f"/{VERSIONS}/")
        add(folder, n)
    return out


def _records(target: Any, folders: Iterable[str]) -> dict[str, dict[str, Any] | None]:
    """The record in each of ``folders`` as it is written there, ``None`` for one that
    cannot be read; in batches over ssh."""
    folders, texts = list(folders), {}
    if isinstance(target, SshTarget):
        for start in range(0, len(folders), READ_BATCH):
            batch = folders[start : start + READ_BATCH]
            with suppress(ValueError):  # not text: each is then read alone
                got = target.read_first([([f"{f}/{META}"], "") for f in batch])
                texts |= {f: g[1] for f, g in zip(batch, got) if g is not None}
    out = {}
    for folder in folders:
        meta = None
        with suppress(OSError, RuntimeError, ValueError):
            text = texts.get(folder)
            if text is None:
                text = target.read_text(f"{folder}/{META}")
            meta = json.loads(text)
        out[folder] = {**meta, "in_trash": False} if is_record(meta) else None
    return out


def _opened_by_links(store: DocStore) -> set[str]:
    """The documents that a live share link there opens although they are private."""
    links = (r for r in Shares(store).list() if not _heeds_private(r))
    return {i for r in links for i in r["docs"]}


def _is_unknown(here: _Side, doc_id: str) -> bool:
    """Whether nothing here says that ``doc_id`` ever was."""
    return here.read(doc_id) is None and mark_of(doc_id) not in here.read.taken_out()


def _closed_here(here: _Side, doc_id: str, meta: dict[str, Any]) -> list[str]:
    """Why the page that ``meta`` is the record of there is not open here."""
    own = here.read(doc_id)
    if own is None or own.get("purged"):
        return ["not here" if _is_unknown(here, doc_id) else "deleted here"]
    if own.get("unreadable"):
        return [UNREADABLE_HERE]
    why = [IN_BIN_HERE] if own.get("in_trash") else []
    if here.is_private(own):
        why.append(PRIVATE_HERE)
    elif any(
        m.get("replaces") == doc_id and here.is_private(m) for m in here.metas.values()
    ):
        why.append(PRIVATE_SOON)
    why += _made_from(here.withdrawn_from(own))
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
        if _has_version(here.store, doc_id, n):
            return [UNREADABLE_HERE]
        return ["not here"] if copied else []
    if own.get("purged"):
        return ["deleted here"]
    why = [PRIVATE_HERE] if here.is_private(own) else []
    return [*why, *_made_from(here.withdrawn_from(own))]


def _has_version(store: DocStore, doc_id: str, n: Any) -> bool:
    """Whether there is a folder for that version, whatever is in it."""
    try:
        folder = store.doc_rel(split_version(doc_id)[0])
    except KeyError:
        return False
    return store.target.exists(f"{folder}/{VERSIONS}/{n}")


def _made_from_closed(
    here: _Side, there: _Side, doc_id: str, n: Any, meta: dict[str, Any]
) -> list[str]:
    """Why what version ``n`` was made from there is not open here, for the documents that
    this annals does not know it was made from: a version may have been published there. Of
    one whose version is not known, each version counts, as for any source."""
    own = here.version(doc_id, n)
    known = made_of(here.store, own, read=here.read) if own is not None else ()
    marks = {*made_of(there.store, meta, read=there.read)}.difference(known)
    if marks & here.read.taken_out():
        return ["made there from a page withdrawn here"]
    ids = {here.marks[m] for m in marks if m in here.marks}
    said = [(i, v) for i, v in (*parents_of(meta), *carried_by(meta)) if i in ids]
    said += [(i, None) for i in ids.difference(i for i, _ in said)]
    as_here = {"id": doc_id, "tags": [], "carries": [list(pair) for pair in said]}
    if said and (here.is_private(as_here) or here.withdrawn_from(as_here)):
        return ["made there from a page closed here"]
    return []


def _made_from(ids: list[str]) -> list[str]:
    return [f"made from {', '.join(ids)}"] if ids else []
