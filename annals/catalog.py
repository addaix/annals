"""The catalog: every source's items as one list, with search and the owner's tags.

:class:`Catalog` is the facade the HTTP API stands on. It combines named sources (see
:mod:`annals.sources`) and a tag store (see :mod:`annals.tags`):

* :meth:`Catalog.rows` lists items newest first, across sources or within one, each row
  with the owner's tags overlaid. With a query, the catalog's search strategy (its
  ``search`` keyword; see :mod:`annals.search`) picks the matching rows, best first, each
  with a ``snippet`` of the text around the match and, when it ranks, a ``score``.
* :meth:`Catalog.item` is one item, :meth:`Catalog.set_tags` replaces its tags (in the tag
  store, never in the item), :meth:`Catalog.tag_counts` lists every tag in use.

Facets (kind, session, date, tag) are not computed here: the page counts them over the rows
it received, so every toggle is instant and the counts are always the ones the current
query would give.
"""

from __future__ import annotations

from typing import Any
import shutil
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, MutableMapping

import logging
import os
import threading
import time
from concurrent.futures import Future
from pathlib import Path

from annals.config import ENV_SOURCES
from annals.sources import (
    KEY_SEP,
    SourceGroup,
    PUBLISHED,
    PublishedSource,
    Source,
    as_source,
    check_source_name,
    mk_key,
    parse_sources_spec,
    split_key,
)
from annals.search import SearchStrategy, default_search, query_words, scan_search
from annals.store import THUMB_CACHE, DocStore
from annals.tags import (
    MAX_TAGS_PER_ITEM,
    TAGS_DIR,
    TAGS_FILE,
    JsonTagStore,
    normalize_tags,
    reads_as,
)

#: a query slower than this is logged, with where its time went (listing or search)
SLOW_QUERY_S = 2.0
#: how long a search may reuse a source's listing made for an earlier search (seconds): while
#: someone types, every word asks for the whole listing again (~0.55 s on a store of ~3000
#: items), so the next words within this window read the same one. ``0`` lists every time.
DFLT_LISTING_TTL_S = 2.0

log: logging.Logger = logging.getLogger(__name__)


def _own(row: dict[str, Any]) -> dict[str, Any]:
    """A copy of ``row`` a caller may change (its tag list included)."""
    out = dict(row)
    if isinstance(out.get("tags"), list):
        out["tags"] = list(out["tags"])
    return out


class Catalog:
    """Named sources plus the owner's tags, listed, searched and tagged as one collection."""

    def __init__(
        self,
        sources: Mapping[str, Source],
        *,
        tags: MutableMapping[str, list[str]],
        search: SearchStrategy = scan_search,
        listing_ttl: float = 0.0,
    ):
        """Combine the named ``sources`` with the owner's ``tags`` store; ``search`` is the strategy that answers queries (default: a plain scan); ``listing_ttl`` is how many seconds a search may reuse a listing an earlier search made (an item published or binned in that moment shows in a search a moment late; plain listings are never reused; the default ``0`` lists every time; the owner's own API serves with :data:`DFLT_LISTING_TTL_S`, never a room or a reader with hidden items)."""
        # a group (HostMirrors) is a set of sources found again at every look
        self._fixed = {
            n: x for n, x in sources.items() if not isinstance(x, SourceGroup)
        }
        self._groups = [x for x in sources.values() if isinstance(x, SourceGroup)]
        self.tags = tags
        self.search = search
        self._flights: dict[tuple[str, bool], Future] = {}
        self._flights_lock = threading.Lock()
        self.listing_ttl = listing_ttl
        self._generation = 0  # bumped by refresh: a listing begun before it is not kept
        self._recent: dict[tuple[str, bool], tuple[float, list[dict[str, Any]]]] = {}

    @property
    def sources(self) -> dict[str, Source]:
        """Every source now: the fixed ones in the order given, then each group's, by machine."""
        out = dict(self._fixed)
        for group in self._groups:
            for name, src in group.sources().items():
                out.setdefault(name, src)  # a fixed source's name is never taken over
        return out

    def _source(self, name: str) -> Source:
        try:
            return self.sources[name]
        except KeyError:
            raise KeyError(f"no source named {name!r}")

    def _overlay(
        self, row: dict[str, Any], tags: Mapping[str, list[str]]
    ) -> dict[str, Any]:
        own = tags.get(row["key"])
        if own is not None:
            row["tags"] = list(own)
        return row

    def _tag_snapshot(self) -> dict[str, list[str]]:
        snap = getattr(self.tags, "snapshot", None)
        return snap() if snap else dict(self.tags)

    def sources_info(self) -> list[dict[str, Any]]:
        """Each source's name and title, in the order given; a mirror also says its ``machine``
        and when it was last pushed (``pushed_at``)."""
        return [
            {"name": n, "title": s.title, **(s.info() if hasattr(s, "info") else {})}
            for n, s in self.sources.items()
        ]

    def rows(
        self,
        q: str = "",
        *,
        source: str | None = None,
        trash: bool = False,
        superseded: Callable[[], bool] | None = None,
    ) -> list[dict[str, Any]]:
        """Items from one source or all: newest first, or, with a query ``q``, the ones
        the search strategy matched, best first.

        ``superseded()`` is asked once the listing is made, before the search runs: when it
        answers true (the asker has gone, typing on), the search is skipped and ``[]`` comes back.
        """
        started = time.monotonic()
        now = self.sources  # one look at the groups for the whole listing
        names = [source] if source else list(now)
        tags = self._tag_snapshot()
        rows = [
            self._overlay(_own(row), tags)  # a copy: the listing may be shared
            for name in names
            for row in self._listing(
                name,
                now[name] if name in now else self._source(name),
                trash,
                reuse=bool(query_words(q)),
            )
        ]
        rows.sort(key=lambda r: r.get("time", ""), reverse=True)
        if not query_words(q):
            return rows
        if superseded is not None and superseded():
            return []
        listed = time.monotonic()
        # taken now: a strategy may change the rows it is given
        keys = {row["key"] for row in rows}
        found = self.search(q, rows, lambda row: now[row["source"]].text(row["id"]))
        if not trash:
            self._forget_gone({n: now[n] for n in names if n in now}, listed=keys)
        if (done := time.monotonic()) - started > SLOW_QUERY_S:
            log.warning(
                "slow search %r: %.1f s (listing %d items %.1f s, search %.1f s)",
                q,
                done - started,
                len(rows),
                listed - started,
                done - listed,
            )
        return found

    def warm(self) -> int:
        """List every item and bring the search index up to date with them, so the first
        query after a start pays neither; returns how many items are listed.

        A service calls it once, in the background, when it starts (``mk_api(warm=True)``):
        a cold listing fills the per-file caches (seconds on a big store), and the index
        catches up with what changed while the service was down.
        """
        now = self.sources
        rows = self.rows()
        sync = getattr(self.search, "sync", None)
        if sync is not None:
            sync(rows, lambda row: now[row["source"]].text(row["id"]))
            self._forget_gone(now, listed={row["key"] for row in rows})
        return len(rows)

    def _forget_gone(self, sources: Mapping[str, Source], *, listed: set[str]) -> None:
        """Drop from the search index what ``sources`` no longer have.

        :meth:`forget` does that for what is purged through this catalog; an item can also
        go without it (a purge from another machine, a deleted file), and its text must
        not stay indexed. Only an item that was not ``listed`` is asked about, and its
        source answers (``_gone``): one that cannot tell, cannot be read or is not among
        ``sources`` keeps its items. (An empty folder reads as one whose files were deleted;
        should they come back, the next search indexes them again.)
        """
        indexed = getattr(self.search, "_keys", None)
        forget_all = getattr(self.search, "_forget_all", None)
        if not (callable(indexed) and callable(forget_all)):
            return
        try:
            unlisted: dict[str, list[str]] = {}
            for key in indexed() - listed:
                source, _, item_id = key.partition(KEY_SEP)
                unlisted.setdefault(source, []).append(item_id)
            keys = [
                mk_key(name, item_id)
                for name in unlisted.keys() & sources.keys()
                for item_id in self._gone_from(sources[name], unlisted[name])
            ]
            if keys:
                forget_all(keys)
        except Exception:  # noqa: BLE001 - the search has its answer: tried again next time
            log.warning("search: could not drop what is gone", exc_info=True)

    @staticmethod
    def _gone_from(source: Source, ids: list[str]) -> Iterable[str]:
        """Those of ``ids`` that ``source`` says it has no more: none when it cannot tell."""
        gone = getattr(source, "_gone", None)
        try:
            return list(gone(ids)) if callable(gone) else ()
        except Exception:  # noqa: BLE001 - its own trouble, not the other sources'
            log.warning("search: could not drop what is gone", exc_info=True)
            return ()

    def refresh(self) -> None:
        """Forget the listings kept for searches: call it after changing a source (publish, bin,
        restore, purge) so the next search lists afresh."""
        with self._flights_lock:
            self._generation += 1
            self._recent.clear()

    def _listing(
        self, name: str, source: Source, trash: bool, *, reuse: bool = False
    ) -> list[dict[str, Any]]:
        """``source.rows(trash=...)``, shared by the requests that overlap.

        With ``reuse`` (a search), a listing made less than ``listing_ttl`` seconds ago is
        read again instead of made again (the rows are copied by the caller).

        While someone types, each word asks for the whole listing again beside the last.
        A request that arrives while a listing of the same source is being made waits for
        that one instead of starting its own (single flight: nothing is kept afterwards, so
        a later request always sees the source as it is then).
        """
        key = (name, trash)
        if reuse and self.listing_ttl > 0:
            made = self._recent.get(key)
            if made and time.monotonic() - made[0] < self.listing_ttl:
                return made[1]
            self._recent.pop(key, None)  # expired: do not keep a stale listing around
        with self._flights_lock:
            flight = self._flights.get(key)
            leader = flight is None
            if leader:
                flight = self._flights[key] = Future()
                generation, began = self._generation, time.monotonic()
        if not leader:
            return flight.result()
        try:
            listed = list(source.rows(trash=trash))
            with self._flights_lock:
                if self.listing_ttl > 0 and generation == self._generation:
                    self._recent[key] = (began, listed)  # unless a write came meanwhile
            flight.set_result(listed)
        except BaseException as e:
            flight.set_exception(e)
            raise
        finally:
            with self._flights_lock:
                self._flights.pop(key, None)
        return flight.result()

    def item(self, key: str) -> dict[str, Any]:
        """One item, with what the page shows; ``KeyError`` if there is none."""
        source, item_id = split_key(key)
        return self._overlay(self._source(source).item(item_id), self._tag_snapshot())

    def set_tags(self, key: str, tags: list[str]) -> dict[str, Any]:
        """Replace an item's tags (in the tag store); the item's row, with them."""
        source, item_id = split_key(key)
        self._source(source).item(item_id)  # KeyError for an item that does not exist
        tags = normalize_tags(tags)
        self._refuse_in_room(source, item_id, tags)
        self.tags[mk_key(source, item_id)] = tags
        return self.item(key)

    def _refuse_in_room(self, source: str, item_id: str, tags: list[str]) -> None:
        """``ValueError`` when one of ``tags`` is new and would read as closing a document of
        a room, which shows what it holds whatever its tags."""
        from annals.share import PRIVATE_TAG

        if source != PUBLISHED or not any(reads_as(PRIVATE_TAG, t) for t in tags):
            return
        store = getattr(self._source(source), "store", None)
        if store is None or not store.is_room:
            return
        have = {_fold(t) for t in self.item(mk_key(source, item_id))["tags"]}
        if any(reads_as(PRIVATE_TAG, t) and _fold(t) not in have for t in tags):
            raise ValueError(
                "a room shows what it holds to people outside, whatever its tags. "
                f"To withdraw the document from it, its links too: annals trash {item_id}, "
                "with the --to of that room"
            )

    def edit_tags(
        self, key: str, *, add: Iterable[str] = (), remove: Iterable[str] = ()
    ) -> dict[str, Any]:
        """Add and remove tags on one item; :meth:`edit_tags_many` with one op.

        Raises what that op was refused for (``KeyError``: no such item; ``ValueError``).

        >>> cat = Catalog({}, tags={})
        >>> cat._source = lambda name: type("S", (), {"item": lambda self, i: {"key": "s:" + i, "tags": ["Old"]}})()
        >>> out = cat.edit_tags("s:a", add=["new", "old"], remove=["missing"])
        >>> out["added"], out["removed"], out["tags"]
        (['new'], [], ['new', 'Old'])
        >>> cat.edit_tags("s:a", remove=["new"])["tags"], "s:a" in cat.tags  # back to the publisher's: no entry
        (['Old'], False)
        """
        out = self.edit_tags_many([{"key": key, "add": add, "remove": remove}])[0]
        if "error" in out:
            raise out["error"]
        return out

    def edit_tags_many(self, ops: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Add and remove tags on many items, in one atomic step on the tag store.

        Unlike :meth:`set_tags`, it never writes a list the caller read earlier, so a tag
        added meanwhile stays. Case is ignored when matching. Only ``add`` is validated:
        an existing tag the publisher gave (which may break today's rules) can always be
        removed. When an item's tags come back to the publisher's, the owner's entry is
        dropped, so the item follows its publisher again (an Undo restores that too).
        Answers, per op, ``{"key", "added", "removed", "tags"}`` or ``{"key", "error"}``.
        """
        plans, out = {}, []
        for op in ops:
            key = op.get("key")
            try:
                add, remove = _tag_list(op.get("add")), _tag_list(op.get("remove"))
                source, item_id = split_key(key)
                base = _publisher_tags(self._source(source), item_id)
                adding = normalize_tags(add)
                self._refuse_in_room(source, item_id, adding)
            except (KeyError, ValueError, TypeError) as e:
                out.append(
                    {
                        "key": key,
                        "error": e
                        if isinstance(e, (KeyError, ValueError))
                        else ValueError(str(e)),
                    }
                )
                continue
            k = mk_key(source, item_id)
            result: dict[str, Any] = {"key": key}
            out.append(result)
            plans[k] = (base, adding, {_fold(t) for t in remove}, result)

        def change_for(base, adding, dropping, result):
            def change(current):
                before = list(base) if current is None else list(current)
                kept = [t for t in before if _fold(t) not in dropping]
                have = {_fold(t) for t in kept}
                added = [t for t in adding if _fold(t) not in have]
                result["added"] = added
                result["removed"] = [t for t in before if _fold(t) in dropping]
                if not added and not result["removed"]:
                    return current  # nothing to do: no entry made, none changed
                after = kept + added
                if len(after) > MAX_TAGS_PER_ITEM and added:
                    raise ValueError(f"at most {MAX_TAGS_PER_ITEM} tags per item")
                after = sorted(after, key=str.lower)
                result["tags"] = after
                return (
                    None
                    if [_fold(t) for t in after] == sorted(_fold(t) for t in base)
                    else after
                )

            return change

        changes = {k: change_for(*plan) for k, plan in plans.items()}
        modify_many = getattr(self.tags, "modify_many", None)
        if modify_many is not None:
            stored = modify_many(changes)
        else:  # a plain mapping (tests, a remote data root): no other writer to race
            stored = {}
            for k, change in changes.items():
                try:
                    new = change(self.tags.get(k))
                except ValueError as e:
                    stored[k] = e
                    continue
                if new is None:
                    self.tags.pop(k, None)
                else:
                    self.tags[k] = new
                stored[k] = new
        for k, (base, _, _, result) in plans.items():
            value = stored.get(k)
            if isinstance(value, Exception):
                for f in ("added", "removed", "tags"):
                    result.pop(f, None)
                result["error"] = (
                    value if isinstance(value, ValueError) else ValueError(str(value))
                )
            elif "tags" not in result:
                result["tags"] = list(value) if value is not None else base
        return out

    def forget(self, key: str) -> None:
        """Drop an item's tags, its search entry and any cached text (when the item itself
        is gone for good)."""
        self.tags.pop(key, None)
        drop_indexed = getattr(self.search, "forget", None)
        if drop_indexed:
            drop_indexed(key)
        try:
            source, item_id = split_key(key)
        except KeyError:
            return
        drop = getattr(self.sources.get(source), "forget", None)
        if drop:
            drop(item_id)

    def tag_counts(self) -> dict[str, int]:
        """Every tag in use on a listed item, with how many items carry it."""
        counts = Counter(t for r in self.rows() for t in r.get("tags", []))
        return dict(sorted(counts.items(), key=lambda kv: kv[0].lower()))


def _publisher_tags(src, item_id: str) -> list[str]:
    """An item's tags as its source gives them (before the owner's), without reading its
    text when the source keeps a meta (the published documents): a batch of a thousand
    tags reads a thousand small files, not a thousand documents. ``KeyError`` if absent."""
    store = getattr(src, "store", None)
    if store is not None and hasattr(store, "meta"):
        try:
            return list(store.meta(item_id, settle=False).get("tags") or [])
        except (ValueError, FileNotFoundError):
            raise KeyError(item_id)
    return list(src.item(item_id).get("tags") or [])


def _fold(tag: str) -> str:
    """How two tags are compared: single-spaced, trimmed, case ignored."""
    return " ".join(tag.split()).lower()


def _tag_list(value) -> list[str]:
    """``add``/``remove`` as a list of strings (absent: empty); a bare string is refused,
    not read as its characters."""
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ValueError("tags to add or remove are a list of strings")
    if not all(isinstance(t, str) for t in value):
        raise ValueError("a tag is a string")
    return list(value)


def purge_document(store: DocStore, catalog: Catalog, doc_id: str) -> dict[str, Any]:
    """Delete a document that is in the bin for good: its files, its tags, its cached thumbnails,
    what its page sent back.
    What was made from it stays withheld if it was (:meth:`annals.store.DocStore.purge`).

    No link opens it any more, also if a document comes back under its id.

    ``PermissionError`` for one that is not in the bin. Every surface purges through here.
    """
    from annals.answers import forget as forget_answers
    from annals.share import Shares

    key = mk_key(PUBLISHED, doc_id)
    if store.meta(doc_id).get("in_trash"):  # else the purge refuses
        Shares(store).forget(doc_id)
    store._purge(doc_id, owner_tags=catalog.tags.get(key) or ())
    catalog.forget(key)
    catalog.refresh()
    forget_answers(store.target, doc_id)
    root = store.target.local_path(".")
    if root is not None:
        shutil.rmtree(root / THUMB_CACHE / doc_id, ignore_errors=True)
    return {"ok": True, "id": doc_id}


def owner_tags(store: DocStore) -> dict[str, list[str]]:
    """The owner's tags (set by ``annals tag`` or the page), keyed by item key, as one snapshot."""
    tags = default_tags(store)
    snap = getattr(tags, "snapshot", None)
    return snap() if snap else dict(tags)


def with_owner_tags(
    metas: list[dict[str, Any]], tags: Mapping[str, list[str]]
) -> list[dict[str, Any]]:
    """``metas`` (documents' meta) with each one's tags replaced by the owner's, where the owner set them.

    >>> with_owner_tags([{"id": "a", "tags": ["x"]}, {"id": "b", "tags": ["y"]}], {"published:a": ["z"]})
    [{'id': 'a', 'tags': ['z']}, {'id': 'b', 'tags': ['y']}]
    """
    return [
        {**m, "tags": list(tags.get(mk_key(PUBLISHED, m["id"]), m.get("tags", [])))}
        for m in metas
    ]


def default_tags(store: DocStore) -> MutableMapping[str, list[str]]:
    """Where the owner's tags live by default: one JSON file under the data root
    (``tags/tags.json``), or a dict when the data root is not on this machine."""
    root = store.target.local_path(".")
    return JsonTagStore(root / TAGS_DIR / TAGS_FILE) if root is not None else {}


def mk_catalog(
    store: DocStore,
    *,
    sources: Mapping[str, Source | Path | str] | None = None,
    tags: MutableMapping[str, list[str]] | None = None,
    search: SearchStrategy | None = None,
    listing_ttl: float = 0.0,
) -> Catalog:
    """The published documents first, then the extra sources; the owner's tags beside them.

    ``sources`` maps a name to a folder path (read in place) or a :class:`Source`; by
    default the folders named in ``ANNALS_SOURCES``. ``tags`` defaults to one JSON file
    under the data root (``tags/tags.json``), or a dict when the data root is remote.
    ``search`` answers queries (see :mod:`annals.search`); by default a full-text index
    kept under the data root, or a plain scan when the data root is remote.
    ``listing_ttl`` is :class:`Catalog`'s.
    The API, and any CLI or agent tool that tags items, build their catalog here.
    """
    if sources is None:
        sources = parse_sources_spec(os.environ.get(ENV_SOURCES, ""))
    if tags is None:
        tags = default_tags(store)
    if search is None:
        search = default_search(store.target.local_path("."))
    named: dict[str, Source] = {PUBLISHED: PublishedSource(store)}
    for name, spec in sources.items():
        named[check_source_name(name)] = as_source(name, spec)
    return Catalog(
        named,
        tags=tags,
        search=search,
        listing_ttl=listing_ttl,
    )
