"""Item sources: everything the page lists, wherever it lives, as rows of one shape.

A *source* is a named, read-mostly collection of items. Two kinds exist:

* :class:`PublishedSource`: the documents agents published (a :class:`annals.store.DocStore`).
* :class:`FolderSource`: a folder of files owned by someone else, read in place and never
  written (the crowsnest ledgers, and any other personal folder later). Its items are the
  folder's files, keyed by their path relative to the folder.

Every source yields the same row shape, which the page lists, searches and filters:

``key``      ``<source>:<id>``, unique across sources (the API's item id)
``source``   the source's name; ``id`` the item's id within it
``title``, ``kind`` (see :func:`annals.store.kind_of`), ``session`` (who wrote it)
``time``     ISO 8601, UTC: publication time, or a file's last modification
``size``, ``tags`` (the item's own; the catalog overlays the owner's), ``excerpt``

A *group of sources* is a source set that is not fixed: :class:`HostMirrors` turns each
``<root>/<machine>/`` folder into a source of its own, found again on every listing, so a
machine that starts pushing appears without a restart.

Sources are plain objects with a few methods (the :class:`Source` protocol), so a new kind
of folder is a new class or a new keyword argument, never a change to the API.
"""

from __future__ import annotations

import errno
import fnmatch
import hashlib
import json
import logging
import os
import re
import stat
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Protocol

from annals.config import DFLT_MAX_CACHED_TEXTS, MAX_INLINE_TEXT_BYTES
from annals.store import (
    DFLT_EXCLUDE,
    HEAD_CHARS,
    DOCS,
    ID_RE,
    TEXT_KINDS,
    TRASH,
    DocStore,
    kind_of,
    title_and_excerpt,
)
from annals.text import document_text

PUBLISHED = "published"
KEY_SEP = ":"
#: a source name is a url segment and part of every item key
SOURCE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
#: names the page uses for its own routes (``/all``, ``/trash``) or the published documents
RESERVED_SOURCE_NAMES = frozenset({PUBLISHED, "all", "trash"})


def check_source_name(name: str) -> str:
    """``name`` if it can name an extra source; ``ValueError`` saying why not otherwise."""
    if not SOURCE_NAME_RE.match(name):
        raise ValueError(
            f"a source name is lowercase letters, digits, - and _: {name!r}"
        )
    if name in RESERVED_SOURCE_NAMES:
        raise ValueError(f"{name!r} is reserved; pick another source name")
    return name


class Source(Protocol):
    """What the catalog needs from a source of items."""

    name: str
    title: str

    def rows(self, *, trash: bool = False) -> list[dict[str, Any]]:
        """Listing rows, newest first."""
        ...

    def item(self, item_id: str) -> dict[str, Any]:
        """One row plus what the page shows (``text`` for text kinds). ``KeyError`` if absent."""
        ...

    def text(self, item_id: str) -> str:
        """The item's full text for search (``""`` when it has none)."""
        ...


def mk_key(source: str, item_id: str) -> str:
    """The key of an item: its ``source`` name and ``item_id`` joined by the key separator (the inverse of :func:`split_key`)."""
    return f"{source}{KEY_SEP}{item_id}"


def split_key(key: str) -> tuple[str, str]:
    """``"ledgers:a/b.md"`` -> ``("ledgers", "a/b.md")``; ``KeyError`` when malformed."""
    source, sep, item_id = key.partition(KEY_SEP)
    if not sep or not source or not item_id:
        raise KeyError(key)
    return source, item_id


def iso_utc(ts: float) -> str:
    """``ts`` (seconds since the epoch) as an ISO 8601 UTC time to the second."""
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


# -- published documents ---------------------------------------------------------------


def with_thumb(meta: dict[str, Any]) -> dict[str, Any]:
    """Add ``thumb`` (the first image, main file first) and fix pre-media kinds.

    Documents published before media kinds existed say ``file`` for an image or a video;
    their kind is recomputed from the main file so they show inline too.
    """
    if meta.get("kind") == "file" and meta.get("main"):
        meta["kind"] = kind_of(meta["main"])
    files = (
        [meta["main"]] + meta.get("files", [])
        if meta.get("main")
        else meta.get("files", [])
    )
    meta["thumb"] = next((f for f in files if kind_of(f) == "image"), None)
    return meta


def list_meta(meta: dict[str, Any]) -> dict[str, Any]:
    """A listing row: the meta without its per-file tables (a folder can hold thousands)."""
    row = with_thumb(dict(meta))
    row["n_files"] = len(row.pop("files", []) or [])
    row.pop("sizes", None)
    return row


class PublishedSource:
    """The documents agents published, as rows (a view over a :class:`DocStore`).

    Always named ``published``: the page links its items to ``/d/<id>``.
    """

    def __init__(
        self,
        store: DocStore,
        *,
        title: str = "Published",
        max_cached_texts: int = DFLT_MAX_CACHED_TEXTS,
    ):
        """View ``store``'s documents under the title ``title``; at most ``max_cached_texts`` texts are kept in memory."""
        self.store = store
        self.name = PUBLISHED
        self.title = title
        self.max_cached_texts = max_cached_texts
        # id -> (its ``updated`` stamp, text), least recently used first: a replace changes
        # the stamp, a purge calls :meth:`forget`, and the size is bounded
        self._texts: OrderedDict[str, tuple[str, str]] = OrderedDict()
        self._stamps: dict[str, str] = {}  # id -> its ``updated``, as last listed
        self._lock = threading.Lock()  # sync endpoints run in a thread pool

    def _row(self, meta: dict[str, Any]) -> dict[str, Any]:
        row = list_meta(meta)
        row.update(
            key=mk_key(self.name, meta["id"]),
            source=self.name,
            session=(meta.get("source") or {}).get("session", ""),
            host=(meta.get("source") or {}).get("host", ""),
            time=meta.get("updated") or meta.get("created", ""),
            tags=list(meta.get("tags") or []),
        )
        return row

    def rows(self, *, trash: bool = False) -> list[dict[str, Any]]:
        """One row per document (those in the bin with ``trash=True``); also notes which ids are live so the text cache forgets the rest."""
        metas = self.store.list(trash=trash)
        with self._lock:
            if (
                not trash
            ):  # a live listing is every id there is to cache; the rest are gone
                listed = {m["id"] for m in metas}
                for gone in set(self._stamps) - listed:
                    self._stamps.pop(gone, None)
                    self._texts.pop(gone, None)
            self._stamps.update((m["id"], m.get("updated", "")) for m in metas)
        return [self._row(m) for m in metas]

    def item(self, item_id: str) -> dict[str, Any]:
        """The row of document ``item_id`` with its files, bin state and, for a small text kind, its text; ``KeyError`` if there is none."""
        try:
            meta = self.store.meta(item_id)
        except ValueError:
            raise KeyError(item_id)
        row = self._row(meta)
        row["files"] = meta.get("files", [])
        row["in_trash"] = meta.get("in_trash", False)
        if row["kind"] in TEXT_KINDS and meta.get("size", 0) <= MAX_INLINE_TEXT_BYTES:
            row["text"] = self.store.read_text(item_id)
        return row

    def text(self, item_id: str) -> str:
        """The text of document ``item_id``, cached until its ``updated`` stamp changes."""
        with self._lock:
            cached = self._texts.get(item_id)
            if cached and cached[0] == self._stamps.get(item_id, ""):
                self._texts.move_to_end(item_id)
                return cached[1]
        try:
            meta = self.store.meta(item_id)
        except (KeyError, ValueError, OSError):
            return ""
        text = document_text(self.store, meta, max_bytes=MAX_INLINE_TEXT_BYTES)
        with self._lock:
            # a purge that ran while we read must not get its text cached again
            if item_id in self._stamps or not self._stamps:
                self._texts[item_id] = (meta.get("updated", ""), text)
                self._texts.move_to_end(item_id)
                while len(self._texts) > self.max_cached_texts:
                    self._texts.popitem(last=False)
        return text

    def forget(self, item_id: str) -> None:
        """Drop what is cached for a document that is gone for good (purged)."""
        with self._lock:
            self._texts.pop(item_id, None)
            self._stamps.pop(item_id, None)

    def _gone(self, ids: Iterable[str]) -> set[str]:
        """Those of ``ids`` that are neither live nor in the bin, as the data root says.

        The disk is asked, not a listing: a listing leaves out what its reader may not see
        (:class:`~annals.store.HidingStore`) and what is in the bin, and both are still
        here. A root that is not on this machine or cannot be read tells nothing: none.
        """
        root = self.store.target.local_path(".")
        if root is None:
            return set()
        try:
            folders = [DOCS] + [TRASH] * (TRASH in os.listdir(root))
            held = {name for f in folders for name in os.listdir(root / f)}
        except OSError:
            return set()

        def moving(i: str) -> bool:
            # a replacement going live, or a move to or from the bin, is in neither listing
            # for a moment; asked in this order, one that ends meanwhile is seen in its place
            try:
                return self.store._swapping(i) or self.store._root_of(i) is not None
            except (OSError, ValueError):
                return True

        # (no replacement is ever made for a name that is not a document id)
        return {
            i for i in ids if i not in held and not (ID_RE.fullmatch(i) and moving(i))
        }


# -- a folder read in place ------------------------------------------------------------


def file_stamp(st: os.stat_result) -> tuple[int, int, int, int]:
    """What says a file changed: its inode, mtime and ctime (nanoseconds) and size.

    The mtime alone is not enough: a rewrite of the same size within one timestamp tick,
    or a sync that keeps mtimes, would look unchanged.
    """
    return (st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)


def top_level_name(rel: str) -> str:
    """Who wrote a file in a folder of per-session files: ``a.md`` -> ``a``, ``b/c.md`` -> ``b``."""
    parts = PurePosixPath(rel).parts
    return parts[0] if len(parts) > 1 else PurePosixPath(parts[0]).stem


class FolderSource(Mapping[str, Any]):
    """A folder of files, read in place and never written, as a ``Mapping`` of rows.

    Keys are paths relative to ``root`` (``"annals.md"``, ``"cw-liaise/design.md"``), values
    listing rows. The folder is walked on every listing (a stat per file, cheap for
    hundreds), and a file is re-read only when its size or mtime changed. Hidden files and
    caches are skipped (``exclude``, the same patterns a directory publish skips), and so
    is anything that resolves outside ``root``.

    ``session_of(rel)`` names who wrote a file; the default suits a folder of per-session
    files and sub-folders (:func:`top_level_name`).
    """

    def __init__(
        self,
        root: Path | str,
        *,
        name: str,
        title: str | None = None,
        exclude: Iterable[str] = DFLT_EXCLUDE,
        session_of: Callable[[str], str] = top_level_name,
    ):
        """Expose the files under ``root`` as source ``name`` (titled ``title``), leaving out names in ``exclude``; ``session_of`` maps a path to the session it belongs to."""
        check_source_name(name)
        self.root = Path(root).expanduser()
        self.name = name
        self.title = title or name.replace("-", " ").replace("_", " ").capitalize()
        self.exclude = tuple(exclude)
        self.session_of = session_of
        self._rows: dict[str, tuple[tuple[Any, ...], dict[str, Any]]] = {}
        self._texts: dict[str, tuple[tuple[Any, ...], str]] = {}
        self._lock = threading.Lock()

    # -- the Mapping ---------------------------------------------------------------

    def _skip(self, name: str) -> bool:
        return any(fnmatch.fnmatch(name, pat) for pat in self.exclude)

    def _walk(self, rel_dir: str = "") -> Iterator[tuple[str, os.DirEntry]]:
        """``(rel, entry)`` for every file kept, sorted.

        Sub-folders are walked, but a symlinked folder never is (a link to ``.`` would
        loop); a symlinked file is kept only when its target is itself a file :meth:`file_path`
        would serve (inside the root, not hidden).
        """
        try:
            with os.scandir(os.path.join(self.root, rel_dir)) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            return
        for e in entries:
            if self._skip(e.name):
                continue
            rel = f"{rel_dir}/{e.name}" if rel_dir else e.name
            try:
                if e.is_symlink():
                    self.file_path(rel)  # KeyError unless the target is servable
                    yield rel, e
                elif e.is_dir():
                    yield from self._walk(rel)
                elif e.is_file():
                    yield rel, e
            except (KeyError, OSError):
                continue

    def _inside(self, path: Path) -> bool:
        """Inside the root, and not hidden there (the resolved path, so a link cannot dodge)."""
        root = self.root.resolve()
        if not path.is_relative_to(root):
            return False
        return not any(self._skip(part) for part in path.relative_to(root).parts)

    def __iter__(self) -> Iterator[str]:
        """The relative paths of the files, in walk order."""
        return (rel for rel, _ in self._walk())

    def __len__(self) -> int:
        """The number of files."""
        return sum(1 for _ in self._walk())

    def __getitem__(self, rel: str) -> dict[str, Any]:
        """The row of the file ``rel``; ``KeyError`` if it is absent, hidden or outside the root."""
        path = self.file_path(rel)
        return self._row(rel, str(path), path.stat())

    def _row(self, rel: str, path: str, st: os.stat_result) -> dict[str, Any]:
        """The row for a file, re-read only when it changed (:func:`file_stamp`)."""
        stamp = file_stamp(st)
        cached = self._rows.get(rel)
        if cached and cached[0] == stamp:
            return cached[1]
        kind = kind_of(rel)
        head = ""
        if kind in TEXT_KINDS or kind == "html":
            with open(path, encoding="utf-8", errors="replace") as f:
                head = f.read(HEAD_CHARS)
        title, excerpt = title_and_excerpt(head, kind)
        row = {
            "key": mk_key(self.name, rel),
            "source": self.name,
            "id": rel,
            "title": title or PurePosixPath(rel).stem.replace("_", " "),
            "kind": kind,
            "session": self.session_of(rel),
            "time": iso_utc(st.st_mtime),
            "size": st.st_size,
            "tags": [],
            "excerpt": excerpt,
            # what tells a search index the body changed: finer than ``time`` (a second)
            "stamp": ":".join(map(str, stamp)),
        }
        with self._lock:
            self._rows[rel] = (stamp, row)
        return row

    def __contains__(self, rel: object) -> bool:
        """Whether ``rel`` names a file under the root."""
        try:
            self.file_path(str(rel))
            return True
        except KeyError:
            return False

    # -- the Source protocol -------------------------------------------------------

    def file_path(self, rel: str) -> Path:
        """The file on disk; ``KeyError`` if it is absent, hidden, or escapes the root.

        Only the canonical spelling of a path is accepted (``a/b.md``, not ``./a/b.md``,
        ``a//b.md`` or ``a/b.md/``), so one file has one key.
        """
        p = PurePosixPath(rel)
        if (
            not rel
            or "\x00" in rel
            or str(p) != rel
            or p.is_absolute()
            or ".." in p.parts
            or any(self._skip(s) for s in p.parts)
        ):
            raise KeyError(rel)
        try:
            path = (self.root / rel).resolve()
            if not self._inside(path) or not path.is_file():
                raise KeyError(rel)
        except (OSError, ValueError, RuntimeError):  # RuntimeError: a link to itself
            raise KeyError(rel)
        return path

    def rows(self, *, trash: bool = False) -> list[dict[str, Any]]:
        """One row per file, newest first; the bin is always empty because annals does not own these files."""
        if trash:
            return []  # nothing here is ever binned: annals does not own these files
        out = []
        for rel, entry in self._walk():
            try:
                out.append(dict(self._row(rel, entry.path, entry.stat())))
            except OSError:
                continue  # vanished between the walk and the stat
        return sorted(out, key=lambda r: r["time"], reverse=True)

    def item(self, rel: str) -> dict[str, Any]:
        """The row of the file ``rel``, with its text when it is a small text kind."""
        row = dict(self[rel])
        if row["kind"] in TEXT_KINDS and row["size"] <= MAX_INLINE_TEXT_BYTES:
            row["text"] = self.text(rel)
        return row

    def text(self, rel: str) -> str:
        """The file's text (cached until it changes); ``""`` for binaries and huge files."""
        cached = self._texts.get(rel)
        row = self._rows.get(rel)
        if cached and row and cached[0] == row[0]:
            # a listing just stat'ed it: the cached text is current for that listing
            return cached[1]
        try:
            path = self.file_path(rel)
            st = path.stat()
        except (KeyError, OSError):
            return ""
        if (
            kind_of(rel) not in TEXT_KINDS | {"html"}
            or st.st_size > MAX_INLINE_TEXT_BYTES
        ):
            return ""
        stamp = file_stamp(st)
        if cached and cached[0] == stamp:
            return cached[1]
        text = path.read_text(encoding="utf-8", errors="replace")
        with self._lock:
            self._texts[rel] = (stamp, text)
        return text

    def _gone(self, ids: Iterable[str]) -> set[str]:
        """Those of ``ids`` with no file of that name any more; none when the folder cannot
        be read, nor what is in a sub-folder that cannot.

        The names are looked for in the folders' listings: a file system that ignores case
        still answers for the old name of a renamed file. These hold no text either, as the
        walk does not list them: a folder, a link to nothing, one that leads out of the root
        or to a hidden name, and what is behind a linked folder. (A file that is there and
        that the walk leaves out for another reason, such as ``exclude``, is not gone.)
        """
        listings: dict[str, set[str] | None] = {}

        def names(folder: str) -> set[str] | None:
            """The names in a folder: empty when it is gone, ``None`` when it cannot be read."""
            if folder not in listings:
                parent, _, name = folder.rpartition("/")
                above = names(parent) if folder else None
                if folder and (
                    (above is not None and name not in above)
                    or os.path.islink(self.root / folder)
                ):
                    listings[folder] = set()
                else:
                    try:
                        listings[folder] = set(os.listdir(self.root / folder))
                    except (FileNotFoundError, NotADirectoryError):
                        listings[folder] = set() if folder else None
                    except (OSError, ValueError):
                        listings[folder] = None
            return listings[folder]

        def absent(rel: str) -> bool:
            folder, _, name = rel.rpartition("/")
            if (there := names(folder)) is None:
                return False
            if name not in there:
                return True
            path = self.root / rel
            try:
                if os.path.islink(path) and not self._inside(
                    Path(os.path.realpath(path))
                ):
                    return True
                return stat.S_ISDIR(os.stat(path).st_mode)
            except (FileNotFoundError, NotADirectoryError):
                return True
            except (OSError, ValueError) as e:  # not allowed to look: it may be there
                return getattr(e, "errno", None) == errno.ELOOP  # (a link to itself)

        return set() if names("") is None else {rel for rel in ids if absent(rel)}


MIRROR_INFO = "_mirror.json"
#: the spelling of a group of host mirrors in ``ANNALS_SOURCES``: ``ledger-hosts=hosts:/srv/ledger-hosts``
HOSTS_PREFIX = "hosts:"


def _slug(text: str) -> str:
    """A machine name as part of a source name: lowercase letters, digits, - and _.

    A name that is already one stays as it is; any other gets a short hash of the real name,
    so two folders ("Mac Mini", "mac-mini") can never share a source name, and a machine's
    name does not change when another one appears.

    >>> _slug("twb"), _slug("Mac Mini")[:8]
    ('twb', 'mac-mini')
    """
    plain = re.sub(r"[^a-z0-9_-]+", "-", text.lower()).strip("-_") or "host"
    if plain == text:
        return plain
    return f"{plain}-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:6]}"


MAX_MIRROR_INFO_BYTES = 4096
MAX_PUSH_SKEW_S = (
    300  # a push time further ahead than this is a clock error, not a push
)


def _valid_push_time(value: object) -> str:
    """``value`` when it is an ISO time that is not in the future, else ``""``.

    >>> _valid_push_time("2020-01-02T03:04:05Z"), _valid_push_time("soon"), _valid_push_time("2999-01-01T00:00:00Z")
    ('2020-01-02T03:04:05Z', '', '')
    """
    if not isinstance(value, str):
        return ""
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    ahead = (when - datetime.now(timezone.utc)).total_seconds()
    return value if ahead <= MAX_PUSH_SKEW_S else ""


class SourceGroup:
    """A set of sources that is looked at again each time: ``sources()`` -> ``{name: Source}``."""

    def sources(self) -> dict[str, "Source"]:
        """The sources of the group as ``{name: Source}``, found again at each call; a subclass supplies them."""
        raise NotImplementedError


class MirrorSource(FolderSource):
    """One machine's mirror of a folder (``<root>/<machine>/``), with who and when.

    The folder name is the machine. ``_mirror.json`` (``{"machine", "pushed_at", "files"}``,
    written by whoever pushes) says when it was last pushed; each row carries ``machine`` and
    ``pushed_at`` (read at every listing), so a ledger is never read as current on a machine
    that stopped pushing. Items are keyed inside this source, so two machines holding the
    same session name stay two items.
    """

    def __init__(
        self, root: Path | str, *, name: str, machine: str, base_title: str, **kw
    ):
        """Mirror of ``machine``'s copy of a folder: source ``name`` titled ``<base_title>: <machine>``, the mirror info file left out of the rows."""
        kw.setdefault("exclude", (*DFLT_EXCLUDE, MIRROR_INFO))
        super().__init__(root, name=name, title=f"{base_title}: {machine}", **kw)
        self.machine = machine

    def pushed_at(self) -> str:
        """The mirror's last push as ``_mirror.json`` says it (``""`` when it does not, when
        the file is not a small regular file, or when the time is not valid or is in the future)."""
        path = self.root / MIRROR_INFO
        try:
            st = path.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_MIRROR_INFO_BYTES:
                return ""
            info = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        return _valid_push_time(info.get("pushed_at")) if isinstance(info, dict) else ""

    def _tag(self, row: dict[str, Any], pushed: str) -> dict[str, Any]:
        return {**row, "machine": self.machine, "pushed_at": pushed}

    def rows(self, *, trash: bool = False) -> list[dict[str, Any]]:
        """The rows of the mirror, each tagged with the machine and its last push time."""
        pushed = self.pushed_at()
        return [self._tag(r, pushed) for r in super().rows(trash=trash)]

    def item(self, rel: str) -> dict[str, Any]:
        """The row of the file ``rel``, tagged with the machine and its last push time."""
        return self._tag(super().item(rel), self.pushed_at())

    def info(self) -> dict[str, Any]:
        """What the page shows about the mirror: ``{machine, pushed_at}``."""
        return {"machine": self.machine, "pushed_at": self.pushed_at()}


class HostMirrors(SourceGroup):
    """A folder of per-machine mirrors (``ledger-hosts/<machine>/``) as one source each.

    ``name`` prefixes the source names (``<name>-<machine>``, the machine slugged); each
    machine's source is a :class:`MirrorSource`, kept between listings so its caches last.
    A hidden folder, a plain file, or a symlink out of ``root`` is not a machine.
    """

    def __init__(self, root: Path | str, *, name: str, title: str | None = None):
        """Look for mirrors under ``root``; each becomes a source named from ``name`` (titled ``title``, default: ``name`` in words)."""
        check_source_name(name)
        self.root = Path(root).expanduser()
        self.name = name
        self.title = title or name.replace("-", " ").replace("_", " ").capitalize()
        self._made: dict[str, MirrorSource] = {}
        self._warned: set[str] = set()
        self._lock = threading.Lock()

    def _warn(self, folder: str, why: str) -> None:
        if folder not in self._warned:  # once, not at every listing
            self._warned.add(folder)
            logging.getLogger("annals").warning(
                "mirror folder %r is not listed: %s", folder, why
            )

    def sources(self) -> dict[str, Source]:
        """``{source name: MirrorSource}`` for each machine folder there now, by machine."""
        try:
            folders = sorted(
                (
                    e
                    for e in os.scandir(self.root)
                    if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")
                ),
                key=lambda e: e.name,
            )
        except OSError:
            return {}
        out: dict[str, Source] = {}
        with self._lock:
            for e in folders:
                name = f"{self.name}-{_slug(e.name)}"
                if not SOURCE_NAME_RE.match(name):
                    self._warn(
                        e.name,
                        f"its source name {name!r} is not a valid one (too long?)",
                    )
                    continue
                made = self._made.get(e.name)
                if made is None or made.name != name:
                    made = self._made[e.name] = MirrorSource(
                        e.path, name=name, machine=e.name, base_title=self.title
                    )
                out[name] = made
        return out


def as_source(
    name: str, spec: Source | HostMirrors | Path | str
) -> Source | HostMirrors:
    """A source from a source, or from a folder path (read in place as a :class:`FolderSource`);
    ``hosts:<path>`` is a :class:`HostMirrors` (one source per machine folder in it)."""
    if isinstance(spec, str) and spec.startswith(HOSTS_PREFIX):
        return HostMirrors(spec[len(HOSTS_PREFIX) :].strip(), name=name)
    if isinstance(spec, (str, Path)):
        return FolderSource(spec, name=name)
    return spec


def parse_sources_spec(spec: str) -> dict[str, str]:
    """``"ledgers=~/x, notes=/y"`` -> ``{"ledgers": "~/x", "notes": "/y"}`` (the env form)."""
    out = {}
    for part in spec.split(","):
        name, sep, path = part.strip().partition("=")
        if part.strip() and (not sep or not name.strip() or not path.strip()):
            raise ValueError(f"expected name=path, got {part.strip()!r}")
        if sep:
            out[name.strip()] = path.strip()
    return out
