"""The document store: a flat set of documents, tags, groups and a recycle bin, as plain files.

Layout under the data root (local or remote, see :mod:`annals.target`)::

    docs/<id>/meta.json         one document: metadata
    docs/<id>/<main file>       its content (index.html, report.md, ...), plus any assets
    docs/<id>/.versions/<n>/    an earlier version, whole (its own meta.json and files)
    docs/<id>.r<stamp>-<hex>/   a replacement not applied yet (``publish(replace=<id>)``)
    trash/<id>/...              the same shape; the recycle bin is a move
    groups/<gid>.json           a named, ordered list of document ids with its own URL

Flat on purpose: agents from many corpora do not share a hierarchy, and every placement
decision costs tokens. Tags and groups carry the structure. Ids are time-sortable and
readable (``20261003-203301-starwars-theme-report-3f9a``), so a listing is already in
publication order and a URL says what it points to.

Plain files, written whole, because the same tree is written by rsync from another machine
and read by the server; there is no index to keep consistent.

Living documents (one link that stays current) are a replace: the new files are written as
a *pending* replacement next to the document, never over it, and whoever reads the store
applies it (:meth:`DocStore.settle`): the current files move under ``.versions/<n>/`` and
the replacement takes the id. Writing beside rather than over is what lets a replace travel
through an outbox (a directory another machine pulls and empties): the pending directory is
just another new directory to pull, and the store on the reading side applies it. Applying
is a sequence of renames, each claimed atomically, so two readers never apply the same
replacement twice and nothing is ever deleted.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import posixpath
import re
import secrets
import socket
import shutil
import tempfile
import threading
import time
import unicodedata
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from collections.abc import Mapping
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit

from annals.pagepdf import DFLT as DFLT_RENDERER
from annals.pagepdf import PdfRenderer, attach_pdf
from annals.sessions import merged_sessions, sessions_of
from annals.tags import WITHHOLD_TAGS, is_tag_list, split_tags
from annals.titles import is_generic, title_beside
from annals.target import LOCK_NOTE, RECORD, LocalTarget, SshTarget, Target

DOCS = "docs"
TRASH = "trash"
GROUPS = "groups"
#: what is kept of a document deleted for good that was withheld, or made from others: see
#: :func:`_marks_of`
PURGED = "purged"
#: marks a data root that an outside audience reads (:meth:`DocStore.mark_room`)
ROOM = "room.json"
META = RECORD
#: how many metas one ssh call reads ahead
READ_BATCH = 200
MAX_SLUG_LEN = 48
EXCERPT_CHARS = 280
#: how much of a file is read to find its title and excerpt
HEAD_CHARS = 4000
#: names never published from a directory: hidden files, caches, compiled python
DFLT_EXCLUDE = (".*", "__pycache__", "*.pyc", "*.pyo")
ID_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_.-]{0,199}"
)  # used with fullmatch: ``$`` lets a final newline in
#: where a document keeps its earlier versions (hidden: a published folder's own content
#: skips hidden names, and a document that carries one anyway is refused)
VERSIONS = ".versions"
#: ``<id>@<n>`` names version ``n`` of a document; ``@`` is not an id character
VERSION_SEP = "@"
#: ``<id>.r<stamp>-<hex>`` is a pending replacement of ``<id>``
PENDING_SEP = ".r"
#: ``<root>/.lock-<id>/`` is held while a replacement of ``<id>`` is applied; it is also
#: the working directory, holding ``next`` (the replacement) and ``old`` (the version
#: being archived) between renames, and ``lock.json`` (what a recovery needs to know)
LOCK_PREFIX = ".lock-"
#: ``docs/.copying-<when>-<random>-<id>/`` holds a copy while it arrives
#: (:meth:`DocStore.take_in`); one older than this was left by a crash
COPYING_PREFIX, COPYING_STALE_S = ".copying-", 24 * 3600
LOCK_INFO = LOCK_NOTE
#: a lock older than this was left by a crash: its work is finished or undone
LOCK_STALE_S = 600
#: how long the empty record of a new document holds its place: as long as a large one may
#: take to arrive
ON_ITS_WAY_MIN = 6 * 60
#: how long a group write waits for another writer of the same group, and how often it looks
GROUP_LOCK_WAIT_S = 10
#: a group lock is held for milliseconds, so one older than this is a dead holder's (the
#: lock's note carries it, so recovery on another machine knows)
GROUP_LOCK_STALE_S = 30
GROUP_LOCK_POLL_S = 0.02
#: the longest title a group may have (a longer one is refused, not cut)
MAX_GROUP_TITLE = 200
#: a reader that misses a document being swapped waits for it this long, in steps
SWAP_WAIT_S, SWAP_STEP_S = 2.0, 0.02
#: a replacement is written under this hidden name, then renamed into place whole
INCOMING_PREFIX = ".incoming-"
#: names a document's own files may not use: the store's bookkeeping lives there
RESERVED = (VERSIONS,)
#: hosts an artifact link (``publish(artifact=...)``) may point at: the interactive
#: version of a page lives there, and the document's page links out to it
ARTIFACT_HOSTS = ("claude.ai",)
#: extension -> kind. ``html`` renders in a frame, ``md`` as markdown, ``text`` as
#: preformatted text, ``image``/``video``/``audio``/``pdf`` inline in the page; anything
#: else is a download. A document of several files with no single page to show is a
#: ``folder``, shown as a gallery and file list.
_EXTS = {
    "md": ".md .markdown",
    "html": ".html .htm",
    "text": ".txt .log .json .jsonl .csv .tsv .toml .yaml .yml .py .js .ts .sh .srt .vtt .xml",
    "image": ".png .jpg .jpeg .gif .webp .avif .svg .bmp",
    "video": ".mp4 .webm .mov .m4v .ogv",
    "audio": ".mp3 .wav .ogg .oga .m4a .aac .flac .opus",
    "pdf": ".pdf",
}
KINDS = {ext: kind for kind, exts in _EXTS.items() for ext in exts.split()}
#: where the page's thumbnails are cached, under the data root (beside the documents, never inside one)
THUMB_CACHE = "cache/thumbs"
TEXT_KINDS = frozenset({"md", "text"})
MEDIA_KINDS = frozenset({"image", "video", "audio", "pdf"})
PAGE_KINDS = frozenset({"md", "html"})
FOLDER = "folder"
#: timed text published beside an audio file, named ``<stem><suffix>`` in the same folder
#: (the suffix in any case): a transcript (``.cues.json``, ``.vtt`` or ``.srt``) and chapters
#: (``.chapters.vtt``). The page plays the audio with them (``app.js``'s ``SIDECARS``); a
#: document of one audio file and its sidecars is an audio document, not a folder. (Video
#: is left out until its page shows them.)
SIDECAR_SUFFIXES = (".cues.json", ".chapters.vtt", ".vtt", ".srt")
SIDECAR_MEDIA_KINDS = frozenset({"audio"})


def now_iso() -> str:
    """UTC timestamp with second precision, the format every meta.json uses."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def slugify(text: str, *, max_len: int = MAX_SLUG_LEN) -> str:
    """Lowercase ascii words joined by hyphens; empty input becomes ``doc``."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z0-9]+", text.lower())
    slug = "-".join(words)
    if len(slug) > max_len:  # cut at a word boundary, never mid-word
        slug = (
            slug[:max_len].rsplit("-", 1)[0]
            if "-" in slug[:max_len]
            else slug[:max_len]
        )
    return slug.strip("-") or "doc"


#: how many ids one title has in one second (the 4 hex of :func:`mk_id`)
ID_DRAWS = 16**4


def mk_id(title: str, *, when: datetime | None = None) -> str:
    """``YYYYMMDD-HHMMSS-<slug>-<4 hex>``: sortable by time, readable in a URL."""
    when = when or datetime.now(timezone.utc)
    return f"{when.strftime('%Y%m%d-%H%M%S')}-{slugify(title)}-{secrets.token_hex(2)}"


def next_id(new_id: str) -> str:
    """The id to try when another of the same second and title has ``new_id``: the same one
    with the next hex, so that it always comes to one that is free.

    >>> next_id("20260102-030405-notes-00ff"), next_id("20260102-030405-notes-ffff")
    ('20260102-030405-notes-0100', '20260102-030405-notes-0000')
    """
    stem, _, drawn = new_id.rpartition("-")
    return f"{stem}-{(int(drawn, 16) + 1) % ID_DRAWS:04x}"


def _put_new(record: dict[str, Any], put: Callable[[dict[str, Any]], None]) -> None:
    """``put`` the new ``record`` under its id or, while that is taken (``FileExistsError``),
    the next one, which it then says. (Two of one id that leave an outbox one after the
    other cannot be told apart there.)"""
    for _ in range(ID_DRAWS):
        with suppress(FileExistsError):
            put(record)
            return
        record["id"] = next_id(record["id"])
    raise RuntimeError(f"no free id for {record['title']!r}; try again")


#: format characters that shape the text around them and cannot reorder it: the zero-width
#: non-joiner and joiner (Persian and Indic words, emoji sequences such as 👩‍💻)
JOINERS = frozenset("\u200c\u200d")


def visible_text(text: str) -> str:
    """``text`` with control and invisible format characters dropped, whitespace collapsed.

    The joiners are kept inside a word, where they shape it, and dropped at its ends,
    where they show nothing: text of only joiners and spaces is blank.

    >>> visible_text(" a" + chr(0x200B) + chr(0x202E) + " b" + chr(10) + " c ")
    'a b c'
    >>> visible_text(chr(0x1F469) + chr(0x200D) + chr(0x1F4BB)) == chr(0x1F469) + chr(0x200D) + chr(0x1F4BB)
    True
    >>> visible_text(chr(0x200D)), visible_text(chr(0x200D) + " " + chr(0x200C) + chr(10) + chr(0x200D))
    ('', '')
    >>> visible_text(chr(0x200D) + "Hello")
    'Hello'
    """
    kept = "".join(
        " " if c.isspace() else c
        for c in text
        if c.isspace() or c in JOINERS or unicodedata.category(c) not in ("Cc", "Cf")
    )
    words = (w.strip("".join(JOINERS)) for w in kept.split())
    return " ".join(w for w in words if w)


#: the title of a page that has none but one with what looks like a key: a link has it in it
UNTITLED = "Untitled"


def clean_title(title: str) -> str:
    """A title as the page shows it (:func:`visible_text`). ``ValueError`` when blank, when
    longer than ``MAX_GROUP_TITLE``, or when it looks like it holds a key: who reads the page
    or its link reads its title."""
    from annals.keys import holds_key

    if not isinstance(title, str):
        raise ValueError("the title must be text")
    kept = visible_text(title)
    if not kept:
        raise ValueError("the title is blank")
    if len(kept) > MAX_GROUP_TITLE:
        raise ValueError(f"the title is longer than {MAX_GROUP_TITLE} characters")
    if holds_key(kept):
        raise ValueError("the title looks like it holds a key or a token: give another")
    return kept


def source_dir(meta: dict[str, Any]) -> str | None:
    """The folder a document's files were in when published (``source.path``), or ``None``.

    ``source.path`` is where ``annals publish`` read the document: a folder ends with
    ``/``, a file does not (its folder holds it and its sidecars).

    >>> source_dir({"source": {"path": "/w/notes/a.md"}})
    '/w/notes'
    >>> source_dir({"source": {"path": "/w/site/"}})
    '/w/site'
    >>> source_dir({"source": {"cwd": "/w"}}) is None
    True
    """
    return _folder_of((meta.get("source") or {}).get("path"))


def _folder_of(path: Any) -> str | None:
    if not isinstance(path, str) or not path.startswith("/") and ":/" not in path[:3]:
        return None
    return path.rstrip("/") if path.endswith("/") else posixpath.dirname(path)


def source_dirs(meta: dict[str, Any]) -> list[str]:
    """Every name of the folder a document was published from: :func:`source_dir`, then the
    same folder with its symlinks resolved (``source.real``) when that differs, so a link
    written either way finds it.

    >>> source_dirs({"source": {"path": "/link/a.md", "real": "/real/a.md"}})
    ['/link', '/real']
    >>> source_dirs({"source": {"cwd": "/w"}})
    []
    """
    source = meta.get("source") or {}
    out = [f for f in map(_folder_of, (source.get("path"), source.get("real"))) if f]
    return list(dict.fromkeys(out))


def source_paths(meta: dict[str, Any]) -> list[tuple[str, str]]:
    """``(absolute path, file)`` for each file of a document, under each name of where it was
    published from (``source.path``, then ``source.real``; nothing when neither is recorded).

    A folder's files sit at folder + file. A file is its own recorded path exactly: a symlink
    ``a.md -> real/b.md`` was ``real/b.md`` under its real name, not ``real/a.md``; the
    document's other files sit beside it.

    >>> source_paths({"source": {"path": "/l/a.md", "real": "/r/b.md"}, "main": "a.md",
    ...               "files": ["a.md", "fig.png"]})
    [('/l/a.md', 'a.md'), ('/l/fig.png', 'fig.png'), ('/r/b.md', 'a.md'), ('/r/fig.png', 'fig.png')]
    >>> source_paths({"source": {"path": "/w/site/"}, "main": "index.md", "files": ["index.md"]})
    [('/w/site/index.md', 'index.md')]
    """
    source, out = meta.get("source") or {}, []
    for named in dict.fromkeys((source.get("path"), source.get("real"))):
        folder = _folder_of(named)
        if not folder:
            continue
        for rel in meta.get("files", []):
            own = rel == meta.get("main") and not named.endswith("/")
            out.append((named if own else posixpath.join(folder, rel), rel))
    return out


def check_id(doc_id: str) -> str:
    """Raise ``ValueError`` on an id that could not have come from :func:`mk_id`."""
    if not isinstance(doc_id, str) or not ID_RE.fullmatch(doc_id):
        raise ValueError(f"not a document id: {doc_id!r}")
    return doc_id


#: a host name an artifact link may carry: lower-case dns labels, nothing else (a
#: backslash or a ``;`` in it would make a browser go somewhere else than it reads)
_DNS_HOST_RE = re.compile(
    r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+"
)
#: the characters an artifact link may contain: printable ascii, minus space, quotes,
#: angle brackets and backslash
_URL_CHARS_RE = re.compile(r"[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]+")


def check_artifact_url(url: str, *, hosts: Iterable[str] = ARTIFACT_HOSTS) -> str:
    """``url`` if it is an ``https`` link to one of ``hosts`` (or a subdomain), else raise.

    The link is shown on the document's page as a button, so only a plain https URL to a
    known artifact host is accepted: no other scheme, no credentials, no port, a host of
    dns labels only, printable ascii without quotes, angle brackets or backslashes.
    """
    url = url.strip()
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError(f"not an artifact link: {url!r}") from None
    host = parts.hostname or ""
    known = _DNS_HOST_RE.fullmatch(host) and any(
        host == h or host.endswith("." + h) for h in hosts
    )
    if (
        parts.scheme != "https"
        or not known
        or parts.netloc != host  # no userinfo, no port, no upper case or odd characters
        or port is not None
        or not _URL_CHARS_RE.fullmatch(url)
    ):
        raise ValueError(
            f"not an artifact link: {url!r} (expected https://{'|'.join(hosts)}/...)"
        )
    return url


#: what a document whose sources nobody can read counts as made from: nothing says it is open
UNKNOWN_PARENT = {"id": "?", "tags": sorted(WITHHOLD_TAGS)}


def parents_of(meta: Mapping[str, Any]) -> list[tuple[str | None, int | None]]:
    """``(id, version)`` of each document a document's text was made from, as its meta gives
    them: the documents a combined one joins, the one an overview is of. The version is
    ``None`` where the meta does not say it, the id where nobody could read it.

    >>> parents_of({"source": {"of": "a", "of_version": 2}})
    [('a', 2)]
    >>> parents_of({"source": {"combines": ["a", "b@1"]}}), parents_of({"source": "x"})
    ([('a', None), ('b', 1)], [(None, None)])

    An overview of a document that had no version yet says so with a null: its first.

    >>> parents_of({"source": {"of": "a", "of_version": None}})
    [('a', 1)]
    """
    src = meta.get("source") or {}
    ids = (src.get("combines") or []) if isinstance(src, dict) else None
    if not isinstance(ids, list):
        return [(None, None)]
    ns = src.get("combines_versions")
    if not isinstance(ns, list) or len(ns) != len(ids):
        ns = [None] * len(ids)
    of = [(src["of"], src.get("of_version", "?") or 1)] if src.get("of") else []
    return [_as_parent(i, n) for i, n in [*zip(ids, ns), *of]]


def carried_by(meta: Mapping[str, Any]) -> list[tuple[str | None, int | None]]:
    """What the earlier versions of a document were made from (``carries``, as
    :func:`parents_of`): a new version may hold the same text and no longer say so."""
    found = meta.get("carries") or []
    if not isinstance(found, list) or not all(
        isinstance(p, list) and len(p) == 2 for p in found
    ):
        return [(None, None)]
    return [_as_parent(i, n) for i, n in found]


def _as_parent(doc_id: Any, n: Any) -> tuple[str | None, int | None]:
    if not isinstance(doc_id, str):
        return None, None
    with suppress(ValueError):
        base, at = split_version(doc_id)
        if at is not None:
            return base, at
    return doc_id, n if isinstance(n, int) else None


def meta_reader(store: DocStore) -> Callable[[str], dict[str, Any] | None]:
    """A function giving the meta of a document or of a version of it (``<id>@<n>``), read
    once each; ``None`` for one that is not there. Of one deleted for good it gives what was
    kept (:func:`_marks_of`), ``purged``. It sees what a view hides: a view that
    hides a document must not hide it from the question of what was made from it."""
    whole = getattr(store, "whole", store)
    seen: dict[str, dict[str, Any] | None] = {}
    records: dict[str, dict[str, Any] | None] = {}  # what a purge kept, by document
    names: list[str] = []

    def kept(doc_id: str, *, gone: bool) -> dict[str, Any] | None:
        if doc_id not in records:
            if not records:
                names.extend(whole.target.list_files(PURGED))
            rel = _purged_rel(doc_id)
            # one that is gone may have been purged since the names were read
            there = rel.rpartition("/")[2] in names or (
                gone and whole.target.exists(rel)
            )
            records[doc_id] = whole._purge_record(rel) if there else None
        return records[doc_id]

    def known(ref: str, live: dict[str, Any] | None) -> dict[str, Any] | None:
        """``live``, the meta that is there (or ``None``), with what a purge kept."""
        try:
            doc_id, n = split_version(ref)
        except ValueError:
            return live
        record = kept(doc_id, gone=live is None)
        if record is None:
            return live
        if live is not None:  # it came back, or another did: what either says counts
            return _with_marks(live, record.values())
        gone = {"id": ref, "in_trash": True, "purged": True}
        if n is not None:
            gone |= {"version": n, "version_of": doc_id}
        return {**(record.get(str(n or "")) or UNKNOWN_PARENT), **gone}

    def read(ref: str) -> dict[str, Any] | None:
        if ref not in seen:
            try:
                live = whole.meta(ref, settle=False)
                if not is_record(live):
                    raise ValueError(ref)
            except (AttributeError, KeyError, TypeError, ValueError):
                live = damaged(ref)
            seen[ref] = known(ref, live)
        return seen[ref]

    def damaged(ref: str) -> dict[str, Any] | None:
        """What stands for ``ref`` when it is there with a record that nobody can read: it
        may say anything, so it closes, and it is in the bin if that is where it is."""
        try:
            doc_id, n = split_version(ref)
        except ValueError:
            return None
        # a version nobody can read is judged where it is asked for (:func:`_as_used`)
        root = None
        if n is None:
            there = (r for r in (DOCS, TRASH) if whole.target.exists(f"{r}/{doc_id}"))
            root = next(there, None)
        if root is None:
            return None
        stand_in = {**UNKNOWN_PARENT, "id": ref, "unreadable": True}
        if root == TRASH:
            stand_in["in_trash"] = True
        try:  # readable here: it is ``whole`` that does not show it
            text = whole.target.read_text(f"{root}/{doc_id}/{META}")
            return None if is_record(json.loads(text)) else stand_in
        except (OSError, RuntimeError, ValueError):
            return stand_in

    def prime(refs: Iterable[str]) -> None:
        """Read ahead, in one go where that saves round trips; :func:`read` is the same."""
        at_once = getattr(whole, "_metas_at_once", None)
        wanted = [
            r for r in dict.fromkeys(refs) if isinstance(r, str) and r not in seen
        ]
        # a view reads through its own ``meta``, which hides and strips: ask it one by one
        if at_once is not None and wanted and type(whole).meta is DocStore.meta:
            # a record that cannot be decoded spoils the whole answer: each is then read alone
            with suppress(ValueError):
                found = at_once(wanted).items()
                # one that is not found is asked for alone: it may be there, unreadable
                seen.update({r: known(r, m) for r, m in found if is_record(m)})

    gone: list[set[str]] = []

    def taken_out() -> set[str]:
        """:meth:`DocStore.taken_out`, asked once."""
        if not gone:
            gone.append(whole.taken_out())
        return gone[0]

    read.prime, read.taken_out = prime, taken_out
    return read


def is_record(meta: Any) -> bool:
    """Whether ``meta`` is a record at all: one without its id, or whose tags are not tags,
    says nothing to go by."""
    if not isinstance(meta, dict) or not isinstance(meta.get("id"), str):
        return False
    return meta.get("tags") is None or is_tag_list(meta["tags"])


def _with_marks(
    meta: dict[str, Any], marks: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    """``meta`` with the tags and the sources of ``marks`` added to its own."""
    tags, carries = split_tags(meta.get("tags") or ()), meta.get("carries") or []
    for m in marks:
        tags = [*tags, *m["tags"]]
        carries = [*carries, *m["carries"]] if isinstance(carries, list) else carries
    return {**meta, "tags": tags, "carries": carries}


def _prime_parents(read, parents: list[tuple[str | None, int | None]]) -> None:
    """Read ahead what :func:`_as_used` will ask about ``parents``: each document, then
    each version a text was taken from."""
    prime = getattr(read, "prime", None)
    if prime is None:
        return
    prime(i for i, _ in parents)
    versions = []
    for doc_id, n in parents:
        now = read(doc_id) if isinstance(doc_id, str) else None
        if now is None:
            continue
        past = now.get("versions")
        if n is None:
            ns = (
                [v.get("n") for v in past if isinstance(v, dict)]
                if isinstance(past, list)
                else []
            )
        else:
            ns = [n] if n != now.get("version", 1) else []
        versions += [f"{doc_id}{VERSION_SEP}{k}" for k in ns]
    prime(versions)


def _as_used(
    read: Callable[[str], dict[str, Any] | None], doc_id: str, n: int | None
) -> list[dict[str, Any]]:
    """The metas that say how the text taken from ``doc_id`` was tagged: the document's now,
    and that of the version it was taken from (``n``; not known, every earlier one), with
    the tags of the owner's that withheld it then. A version nobody can read is unknown."""
    now = read(doc_id)
    if now is None:
        return []
    past = now.get("versions")
    past = [v for v in past if isinstance(v, dict)] if isinstance(past, list) else []
    owned = {v.get("n"): v.get("owner_tags") or [] for v in past}
    if n is None:
        ns = list(owned)
    else:
        ns = [n] if n != now.get("version", 1) else []
    then = []
    for k in ns:
        m = read(f"{doc_id}{VERSION_SEP}{k}") or UNKNOWN_PARENT
        then.append({**m, "tags": [*(m.get("tags") or ()), *owned.get(k, ())]})
    return [now, *then]


def as_judged(
    read: Callable[[str], dict[str, Any] | None], meta: dict[str, Any]
) -> list[dict[str, Any]]:
    """The metas whose tags close ``meta`` itself: its own, and for a version or a waiting
    replacement those of the document it belongs to."""
    n, of = meta.get("version"), meta.get("version_of")
    if isinstance(of, str) and isinstance(n, int):
        return _as_used(read, of, n) or [meta]
    if isinstance(of := meta.get("replaces"), str):
        prev = read(of)
        gone = prev is None or prev.get("purged")
        return [meta, UNKNOWN_PARENT if gone else prev]
    return [meta]


def _sources_of(
    read: Callable[[str], dict[str, Any] | None], meta: Mapping[str, Any]
) -> list[tuple[str | None, int | None]]:
    """:func:`parents_of` and :func:`carried_by`. A combined document made before versions
    were recorded kept a key of them: while its sources are at those versions, they are
    the ones it was made from."""
    own = parents_of(meta)
    if own and all(i is not None and n is None for i, n in own):
        if prime := getattr(read, "prime", None):
            prime(i for i, _ in own)
        from annals.overview import combined_key

        now = [{"id": i, "version": (read(i) or {}).get("version")} for i, _ in own]
        if meta["source"].get("combines_key") == combined_key(now):
            own = [(m["id"], m["version"] or 1) for m in now]
    return [*own, *carried_by(meta)]


def made_from(
    store: DocStore,
    meta: dict[str, Any],
    *,
    read: Callable[[str], dict[str, Any] | None] | None = None,
) -> list[dict[str, Any]]:
    """The metas of every document ``meta``'s text was made from, all the way up (an
    overview of a combined document carries the text of each document in that one), without
    ``meta`` itself. The version a text was taken from is there beside the document as it is
    now: a page made from private text stays so when its source is redacted, or deleted for
    good (what :func:`_marks_of` kept of it is there, and still counts when a document comes
    back under its id). One that nothing is known of is left out. ``read`` is a :func:`meta_reader` to share between several calls."""
    read = read or meta_reader(store)
    out: dict[str, dict[str, Any]] = {}
    seen, todo = set(), _sources_of(read, meta)
    _prime_parents(read, todo)
    while todo:
        parent = todo.pop()
        if parent in seen:
            continue
        seen.add(parent)
        found = [UNKNOWN_PARENT] if parent[0] is None else _as_used(read, *parent)
        for m in found:
            if m["id"] not in out:
                out[m["id"]] = m
                more = _sources_of(read, m)
                _prime_parents(read, more)
                todo += more
    out.pop(meta.get("id"), None)
    return list(out.values())


def base_of(meta: Mapping[str, Any]) -> str:
    """The id of the document of ``meta``, which may be that of one of its versions."""
    return meta.get("version_of") or meta["id"]


def sources_of(
    store: DocStore, meta: dict[str, Any], *, read: Callable | None = None
) -> set[str]:
    """The id of every document ``meta``'s text was made from, all the way up, whether it is
    here, was deleted, or never came (:func:`made_from` gives the metas of those known here)."""
    metas = made_from(store, meta, read=read)
    ids = {base_of(m) for m in metas if m["id"] != UNKNOWN_PARENT["id"]}
    for m in (meta, *metas):
        ids.update(i for i, _ in (*parents_of(m), *carried_by(m)) if i is not None)
        ids.update(_away(m))
    return ids - {base_of(meta)}


def made_of(
    store: DocStore, meta: dict[str, Any], *, read: Callable | None = None
) -> list[str]:
    """What a copy of ``meta`` in a room says of what it was made from: a hash for each
    document (:func:`mark_of`), since the id of one holds words of its title."""
    read = read or meta_reader(store)
    marks = {mark_of(i) for i in sources_of(store, meta, read=read)}
    return sorted(marks | _marks_on(meta, made_from(store, meta, read=read)))


def _marks_on(meta: Mapping[str, Any], above: Iterable[Mapping[str, Any]]) -> set[str]:
    """The :func:`made_of` marks that ``meta`` came with, and those ``above`` it did."""
    return {x for m in (meta, *above) for x in _marks_in(m)}


#: what an earlier version was closed by where it was copied from, in its record
CLOSED_BY = "closed_by"


def _marks_in(meta: Mapping[str, Any], key: str = "made_of") -> list[str]:
    found = meta.get(key)
    return [x for x in found if isinstance(x, str)] if isinstance(found, list) else []


def _away(meta: Mapping[str, Any]) -> list[str]:
    """What a copy was made from that did not come with it: not here, and not withdrawn."""
    return _marks_in(meta, "away")


def withdrawn_from(
    store: DocStore, meta: dict[str, Any], *, read: Callable | None = None
) -> list[str]:
    """The documents that ``meta``'s text was made from and that were withdrawn since, all
    the way up: while there is one, a share, a room and a copy leave ``meta`` out, as a read
    token does. An id each, or a hash where the id is not known (a room).

    One in the bin counts, and one that is here with a record nobody can read: what that one
    was made from may be in the bin. One that is not here any more counts for what holds its text (a
    combined document, a new version of one), not for an overview of it, which has a text of
    its own, nor for a copy that came here without it (``away``). What closed an earlier
    version where it was copied from (``closed_by``) closes it here, until that is here."""
    read = read or meta_reader(store)
    above = made_from(store, meta, read=read)
    found = [
        base_of(m)
        for m in above
        if (m.get("in_trash") and not m.get("purged")) or m.get("unreadable")
    ]
    todo, seen, missing, away = _texts_in(read, meta), set(), [], set(_away(meta))
    while todo:
        parent = todo.pop()
        if parent in seen:
            continue
        seen.add(parent)
        source = read(parent[0])
        if source is None:
            missing.append(parent[0])
        elif source.get("purged"):
            found.append(parent[0])
        else:
            for used in _as_used(
                read, *parent
            ):  # the version the text was taken from too
                todo += _texts_in(read, used)
                away.update(_away(used))
    found += [i for i in missing if i not in away]
    found += _still_closed_by(read, (meta, *above))
    if marks := _marks_on(meta, above):
        found += sorted(read.taken_out() & marks)
    return list(dict.fromkeys(found))


def _still_closed_by(read, metas: Iterable[Mapping[str, Any]]) -> list[str]:
    """What closed ``metas`` where they were copied from, and is not here to say otherwise:
    an id each, or a hash (:func:`mark_of`) from a room."""
    out = []
    for i in dict.fromkeys(i for m in metas for i in _marks_in(m, CLOSED_BY)):
        now = read(i)
        if now is None or now.get("in_trash") or now.get("unreadable"):
            out.append(i)
    return out


def _texts_in(read, meta: Mapping[str, Any]) -> list[tuple[str, int | None]]:
    """The documents whose own text is in ``meta``'s, and the version it was taken from:
    those it combines, and those an earlier version of it was made from."""
    src = meta.get("source")
    if isinstance(src, dict):
        src = {k: v for k, v in src.items() if k != "of"}
    held = _sources_of(read, {**meta, "source": src})
    return [(i, n) for i, n in held if i is not None]


def _next_carries(new: Mapping[str, Any], prev: Mapping[str, Any]) -> list[list[Any]]:
    """What the version before ``new`` was made from (:func:`carried_by`), until a version
    drops ``private`` by name: as with its tags, silence does not open it."""
    if _drops_private(new):
        return []
    own = set(parents_of(new))
    before = dict.fromkeys([*parents_of(prev), *carried_by(prev)])
    return [list(p) for p in before if p not in own]


def _drops_private(new: Mapping[str, Any]) -> bool:
    return "private" in {t.casefold() for t in new.get("drop_tags") or ()}


def _owner_withheld(store: DocStore, doc_id: str) -> list[str]:
    """The owner's tags that withhold ``doc_id`` now. They are kept by document, so a
    version that is archived takes them along (``owner_tags``): the owner may take them off
    once the document is redacted. A tag file nobody can read, twice, withholds."""
    from annals.share import TagFileError, tags_through
    from annals.sources import PUBLISHED, mk_key

    for last in (False, True):
        try:
            tags = tags_through(store.target).get(mk_key(PUBLISHED, doc_id)) or ()
            break
        except TagFileError:
            if last:
                return sorted(WITHHOLD_TAGS)
            time.sleep(SWAP_STEP_S)
    return sorted({t.casefold() for t in split_tags(tags)} & WITHHOLD_TAGS)


def entry_closed_by(
    owner_tags: Iterable[str], entry: Mapping[str, Any]
) -> dict[str, Any]:
    """A version's ``entry``, with ``owner_tags`` added to those the owner closed it with.

    >>> entry_closed_by(["private"], {"n": 1, "owner_tags": ["noindex"]})
    {'n': 1, 'owner_tags': ['noindex', 'private']}
    >>> entry_closed_by([], {"n": 1})
    {'n': 1}
    """
    given, had = [*owner_tags], entry.get("owner_tags") or []
    if not given:
        return {**entry}
    if not is_tag_list(had):  # nobody can say what closed it
        had = WITHHOLD_TAGS
    return {**entry, "owner_tags": sorted({*had, *given})}


def archived_history(
    prev: Mapping[str, Any],
    history: Iterable[Mapping[str, Any]],
    n: int,
    owner_tags: Iterable[str],
) -> list[dict[str, Any]]:
    """The ``versions`` of a document once its current version ``n``, of the meta ``prev``, is
    an earlier one after those of ``history``. The owner's tags that withhold the document
    (``owner_tags``) are the document's: they closed every version it had, not the last alone.

    >>> archived_history({"title": "T", "size": 3, "created": "c"}, [{"n": 1}], 2, ["private"])
    ... # doctest: +NORMALIZE_WHITESPACE
    [{'n': 1, 'owner_tags': ['private']},
     {'n': 2, 'title': 'T', 'kind': '', 'size': 3, 'created': 'c', 'from_pending': None,
      'owner_tags': ['private']}]
    """
    entry = {
        "n": n,
        "title": prev.get("title", ""),
        "kind": prev.get("kind", ""),
        "size": prev.get("size", 0),
        "created": prev.get("updated") or prev.get("created", ""),
        "from_pending": prev.get("from_pending"),
    }
    return [entry_closed_by(owner_tags, v) for v in (*history, entry)]


#: the :func:`_marks_of` of a document nobody can judge
_UNKNOWN_MARKS = {"": {"tags": UNKNOWN_PARENT["tags"], "carries": []}}


def _marks_of(
    read: Callable[[str], dict[str, Any] | None],
    doc_id: str,
    owner_tags: Iterable[str],
    *,
    always: bool = False,
) -> dict[str, dict[str, Any]]:
    """What a purge keeps of ``doc_id``: for it (``""``) and each of its versions (``"<n>"``),
    the tags that withheld it and what it was made from, in the fields a meta has them in.
    No title and no text. Empty when no version was withheld or made from anything, unless
    ``always``, or it was copied from another annals.
    ``owner_tags`` are the owner's; they closed every version there was."""
    now = read(doc_id) or {}
    past = now.get("versions")
    past = [v for v in past if isinstance(v, dict)] if isinstance(past, list) else []
    owned = {v.get("n"): v.get("owner_tags") or () for v in past}
    found = {}
    for n in ("", *owned):
        m = read(f"{doc_id}{VERSION_SEP}{n}" if n else doc_id) or UNKNOWN_PARENT
        tags = [*split_tags(m.get("tags") or ()), *owned.get(n, ()), *owner_tags]
        found[str(n)] = {
            "tags": sorted({t.casefold() for t in tags} & WITHHOLD_TAGS),
            "carries": [list(p) for p in dict.fromkeys(_sources_of(read, m))],
        }
    # a copy may be sent here again: it stays known that it was taken out
    copied = any(COPIED in (read(r) or {}) for r in (doc_id, *(f"{doc_id}{VERSION_SEP}{n}" for n in owned)))  # fmt: skip
    if not (always or copied) and not any(
        m["tags"] or m["carries"] for m in found.values()
    ):
        return {}
    found[""]["versions"] = [{"n": n} for n in owned]
    if "version" in now:
        found[""]["version"] = now["version"]
    return found


def _version_stamps(meta: Mapping[str, Any]) -> set[tuple[int, str, int]]:
    """``(number, when it was made, size)`` of every version of a document, the current one too.

    >>> meta = {"version": 2, "updated": "b", "size": 7, "versions": [{"n": 1, "created": "a"}]}
    >>> sorted(_version_stamps(meta))
    [(1, 'a', 0), (2, 'b', 7)]
    """
    made = meta.get("updated") or meta.get("created", "")
    return {
        (meta.get("version", 1), made, meta.get("size", 0)),
        *(
            (v["n"], v.get("created", ""), v.get("size", 0))
            for v in meta.get("versions") or []
        ),
    }


def _next_tags(new: Mapping[str, Any], prev: Mapping[str, Any]) -> list[str]:
    """The tags of a new version: its own, else the last one's; and what kept the last one
    from an index or a token (:data:`annals.tags.WITHHOLD_TAGS`), unless ``new`` drops it
    by name (``drop_tags``): a publisher who says ``report`` this time did not say that the
    page may now be read by everyone."""
    gone = {t.casefold() for t in new.get("drop_tags") or ()}
    before = [t for t in split_tags(prev.get("tags") or ()) if t.casefold() not in gone]
    own = list(new.get("tags") or before)
    have = {t.casefold() for t in own}
    kept = [t for t in before if t.casefold() in WITHHOLD_TAGS - have]
    return sorted([*own, *kept]) if kept else own


def _purged_rel(doc_id: str) -> str:
    """Where a purge keeps its record of ``doc_id``: an id holds words of the title, which
    was deleted too, so the name does not say it. (The record of a document made from others
    names those by id, as the documents made from it do.)"""
    return f"{PURGED}/{mark_of(doc_id)}.json"


def mark_of(doc_id: str) -> str:
    """Names a document without a word of its title."""
    return hashlib.sha256(doc_id.encode()).hexdigest()[:32]


def split_version(doc_id: str) -> tuple[str, int | None]:
    """``("<id>", n)`` from ``<id>@<n>`` (version ``n``), ``("<id>", None)`` from an id."""
    base, sep, n = doc_id.partition(VERSION_SEP)
    if sep and not (n.isdigit() and int(n) > 0):
        raise ValueError(f"not a document version: {doc_id!r}")
    return check_id(base), int(n) if sep else None


def mk_pending_id(doc_id: str, *, when: datetime | None = None) -> str:
    """``<id>.r<YYYYMMDDHHMMSSffffff>-<hex>``: sorts in publication order."""
    when = when or datetime.now(timezone.utc)
    stamp = when.strftime("%Y%m%d%H%M%S%f")
    return check_id(f"{doc_id}{PENDING_SEP}{stamp}-{secrets.token_hex(3)}")


def _is_pending_of(name, doc_id) -> bool:
    """True when ``name`` is a well-formed pending replacement of ``doc_id``."""
    return (
        isinstance(name, str)
        and bool(ID_RE.fullmatch(name))
        and name.rpartition(PENDING_SEP)[0] == doc_id
    )


def kind_of(filename: str) -> str:
    """The rendering kind of a file (a name or a path to one, not to a folder), from its extension."""
    # ``Path(name).suffix``'s answer, without a Path: every listing asks for every file
    name = filename.rsplit("/", 1)[-1]
    dot = name.rfind(".")
    return KINDS.get(name[dot:].lower() if 0 < dot < len(name) - 1 else "", "file")


def title_and_excerpt(head: str, kind: str) -> tuple[str | None, str]:
    """A title (markdown ``# h1`` or html ``<title>``) and a plain-text excerpt of ``head``.

    An html title is text with its character references decoded, as a browser shows it,
    less what would not show (:func:`visible_text`):

    >>> title_and_excerpt("<title>S&#x27;entra&icirc;ner &amp; co&#46;</title>", "html")[0]
    "S'entraîner & co."
    >>> title_and_excerpt("<title>&#8203;&#x202E;</title>", "html")[0]
    ''
    """
    title = None
    if kind == "md":
        m = re.search(r"^#\s+(.+?)\s*$", head, re.M)
        title = m.group(1).strip() if m else None
    elif kind == "html":
        m = re.search(r"<title[^>]*>(.*?)</title>", head, re.I | re.S)
        title = visible_text(html.unescape(m.group(1))) if m else None
    if kind not in TEXT_KINDS:
        return title, ""
    text = re.sub(r"^#+\s.*$", "", head, flags=re.M)  # drop headings
    text = re.sub(r"[`*_>\[\]()#|]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return title, text[:EXCERPT_CHARS]


def _head(path: Path) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(HEAD_CHARS)
    except OSError:
        return ""


def _title_from_content(path: Path, kind: str) -> str | None:
    return title_and_excerpt(_head(path), kind)[0] if kind in ("md", "html") else None


def _excerpt(path: Path, kind: str) -> str:
    return title_and_excerpt(_head(path), kind)[1] if kind in TEXT_KINDS else ""


def _pick_main(files: list[Path]) -> tuple[Path, str]:
    """The file a viewer opens first, and the document's kind.

    the shallowest ``index.html`` wins (a site's home page, not ``about/index.html``); else the only page (markdown or html) among the files, with the
    rest as its assets; else the file itself when there is one; else one audio or video
    file with only its timed text beside it (``SIDECAR_SUFFIXES``). Anything else (a folder of
    renders, several pages, mixed media) is a ``folder``: shown as a gallery and file list,
    with the first file as ``main``.
    """
    indexes = [f for f in files if f.name.lower() in ("index.html", "index.htm")]
    if indexes:  # the shallowest is the folder's own home page, not a nested section's
        return min(indexes, key=lambda f: (len(f.parts), str(f))), "html"
    pages = [f for f in files if kind_of(f.name) in PAGE_KINDS]
    if len(pages) == 1:
        return pages[0], kind_of(pages[0].name)
    if len(files) == 1:
        return files[0], kind_of(files[0].name)
    media = [f for f in files if kind_of(f.name) in SIDECAR_MEDIA_KINDS]
    if len(media) == 1 and all(
        f == media[0] or is_sidecar_of(str(f), str(media[0])) for f in files
    ):
        return media[0], kind_of(media[0].name)
    return files[0], FOLDER


def is_sidecar_of(path: str, media: str) -> bool:
    """True when ``path`` is timed text for ``media``: ``talk.vtt`` or ``talk.cues.json`` for
    ``talk.mp3``, in the same folder (paths compare whole), the suffix in any case.

    >>> is_sidecar_of("a/talk.CHAPTERS.vtt", "a/talk.mp3"), is_sidecar_of("b/talk.vtt", "a/talk.mp3")
    (True, False)
    """
    stem = media[: -len(Path(media).suffix)] if Path(media).suffix else media
    return any(path.lower() == (stem + suffix).lower() for suffix in SIDECAR_SUFFIXES)


def folder_summary(files: list[str]) -> str:
    """``12 images, 3 audio, 1 md`` for a folder document's excerpt."""
    counts: dict[str, int] = {}
    for f in files:
        counts[kind_of(f)] = counts.get(kind_of(f), 0) + 1
    plural = {"image": "images", "video": "videos", "file": "files", "pdf": "pdfs"}
    order = ["image", "video", "audio", "pdf", "html", "md", "text", "file"]
    return ", ".join(
        f"{counts[k]} {plural.get(k, k) if counts[k] > 1 else k}"
        for k in order
        if k in counts
    )


def _may_be_record(path: Path) -> bool:
    """Whether the ``meta.json`` at ``path`` may be the record annals keeps of a document,
    which says where it was made and is no page's content: one that says so, and one that
    is no valid json. One that cannot be read is an ``OSError``, as any other file is."""
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        return True
    if not isinstance(meta, dict):
        return False
    source, keys = meta.get("source"), meta.keys()
    return (
        {"main", "kind"} <= keys
        or ("id" in keys and bool(_ONLY_IN_RECORDS & keys))
        or (isinstance(source, dict) and bool(_MADE_WHERE & source.keys()))
    )


#: fields that, beside an ``id``, make a ``meta.json`` a document's record, even a damaged one
_ONLY_IN_RECORDS = frozenset({"files", "sessions", "carries", "away", "closed_by"})
#: what a record's ``source`` says of where a document was made
_MADE_WHERE = frozenset({"host", "cwd", "session", "session_url", "path", "real"})


def _stage(
    sources: list[Path], tmp: Path, *, exclude: Iterable[str] = DFLT_EXCLUDE
) -> tuple[Path, str, list[str], list[str]]:
    """Copy the sources into ``tmp`` and return (main file, kind, relative file list, files
    left out for their name).

    Inside a directory, names matching ``exclude`` (glob patterns) are skipped; a file
    named explicitly is always published. A ``meta.json`` at the top is left out, since the
    document's own record is kept there. One in a sub-folder is a file like any other, though
    never the main one, unless it may be a document's record (:func:`_may_be_record`): that
    is left out wherever it is, and named in the last list, as a file is that only
    ``exclude``'s own ``meta.json`` leaves out; the one at the top is not named. Nothing is
    deleted: a file left out is never copied.
    """
    exclude = tuple(exclude)
    excluded = shutil.ignore_patterns(*exclude)
    but_for_its_name = shutil.ignore_patterns(*(p for p in exclude if p != META))
    left: list[str] = []
    taken = False  # whether a file was left out for having the place of the record

    def ignore(source: Path, folder: str, names: list[str]) -> set[str]:
        nonlocal taken
        out, at = set(excluded(folder, names)), Path(folder)
        top = len(sources) == 1 and at == source
        if top and META in names and META not in out:
            taken = True
            out.add(META)
        named = [n for n in names if n.lower() == META and (at / n).is_file()]
        records = {n for n in named if n not in out and _may_be_record(at / n)}
        if META in named and not top and META in exclude:
            records |= {META} - but_for_its_name(folder, names)
        inside = at.relative_to(source if len(sources) == 1 else source.parent)
        left.extend(str(inside / n) for n in records)
        return out | records

    if len(sources) == 1 and sources[0].is_dir():
        shutil.copytree(
            sources[0], tmp, dirs_exist_ok=True, ignore=partial(ignore, sources[0])
        )
    else:
        for src in sources:
            if src.is_dir():
                shutil.copytree(
                    src, tmp / src.name, dirs_exist_ok=True, ignore=partial(ignore, src)
                )
            elif src.name == META:
                taken = True
            else:
                shutil.copy2(src, tmp / src.name)
    if (tmp / META).is_file():  # a disk that ignores case: META.JSON is that file too
        (tmp / META).unlink()
        taken = True
    files = sorted(p for p in tmp.rglob("*") if p.is_file())
    pages = [p for p in files if p.name != META]
    if taken and not pages:
        raise ValueError(
            f"nothing to publish: annals keeps its own record of a document in {META}, so a "
            f"file of that name cannot be at the top of one. Publish it under another name"
        )
    if not pages:
        raise ValueError("nothing to publish: no files found")
    reserved = [p for p in tmp.iterdir() if p.name in RESERVED]
    if reserved:
        raise ValueError(
            f"a document may not contain {reserved[0].name!r}: annals keeps versions there"
        )
    main, kind = _pick_main(pages)
    kept = [str(p.relative_to(tmp)) for p in files]
    return main, kind, kept, sorted(set(left) - set(kept))


class DocStore:
    """Publish, list, read, trash, restore and group documents on a :class:`Target`."""

    def __init__(self, target: Target | Path | str, *, settle: bool = True):
        """``settle``: apply pending replacements when reading (see :meth:`settle`).

        False for an outbox, a directory another machine pulls and empties: the
        replacements must travel as they are and be applied where they land.
        """
        self.target: Target = (
            target if hasattr(target, "put_tree") else LocalTarget(target)  # type: ignore[arg-type]
        )
        self.auto_settle = settle

    # -- publishing -------------------------------------------------------------------

    def publish(
        self,
        *sources: Path | str,
        title: str | None = None,
        tags: Iterable[str] = (),
        source: dict[str, Any] | None = None,
        text: str | None = None,
        filename: str = "document.md",
        exclude: Iterable[str] | None = DFLT_EXCLUDE,
        replace: str | None = None,
        artifact: str | None = None,
        pdf: bool = True,
        pdf_renderer: PdfRenderer | None | str = DFLT_RENDERER,
        drop_tags: Iterable[str] = (),
        check: Callable[[Path, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Publish files (or a directory, or ``text``) as ONE document; return its meta.

        One markdown or html file is the common case. A directory is published whole, with
        ``index.html`` (or the first renderable file) as the page shown. ``text`` publishes a
        string as ``filename`` instead of reading sources. ``exclude`` lists glob patterns
        skipped inside a directory (hidden files and caches by default; ``()`` or ``None``
        keeps all). A page's own file named ``meta.json`` in a sub-folder that is left out,
        since it reads like the record of a document, since a room lists none or since
        ``exclude`` has that very name, is named in ``left_out`` in what is returned (never in
        the record).

        ``replace`` (a document id) publishes a new version of that document instead of a
        new document: same id, same link, the current files kept as a version. It is
        written as a pending replacement and applied at once when this store settles
        (otherwise where the store is read). The returned meta says ``pending`` until then.
        A new version given no ``tags`` keeps the last one's; given some, it still keeps
        ``private`` and ``noindex``, unless ``drop_tags`` names them.

        ``artifact`` (a claude.ai artifact link, see :func:`check_artifact_url`) is the
        interactive version of the page: the document's page links out to it. A
        replacement that names none keeps the document's current one.

        An html page gets its own Download PDF button, and ``<stem>.pdf`` printed beside
        it by ``pdf_renderer`` unless it has one (:mod:`annals.pagepdf`, which says how a
        page declares or opts out). ``pdf=False`` leaves the page as it is.

        ``check`` is given the folder of the files as they will be stored, and the record,
        which it may change, before any of it is: what it raises stops the publish, and
        nothing is written.
        """
        from annals.keys import holds_key

        exclude, left_out = tuple(exclude or ()), []
        if artifact is not None:
            artifact = check_artifact_url(artifact)
        drop_tags = split_tags(drop_tags)
        if drop_tags and replace is None:
            raise ValueError(
                "drop_tags is about a new version of a document: pass replace"
            )
        if replace is not None:
            check_id(replace)
            if PENDING_SEP in replace and self._root_of(replace) is None:
                raise ValueError(f"{replace} is a pending replacement, not a document")
            if self.auto_settle and self._root_of(replace) is None:
                self.settle(replace)  # a crash may have left it in its lock
                try:  # one that is being replaced is out of its place for a moment
                    self._where(replace)
                except KeyError:
                    raise KeyError(f"no document {replace} to replace") from None
        with tempfile.TemporaryDirectory(prefix="annals-") as td:
            tmp = Path(td) / "doc"
            tmp.mkdir()
            if text is not None:
                (tmp / filename).write_text(text, encoding="utf-8")
                main, files = tmp / filename, [filename]
                kind = kind_of(filename)
            else:
                paths = [Path(s).expanduser() for s in sources]
                missing = [str(p) for p in paths if not p.exists()]
                if missing:
                    raise FileNotFoundError(", ".join(missing))
                if self.is_room:  # it lists no file of the record's name
                    exclude = (*exclude, META)
                main, kind, files, left_out = _stage(paths, tmp, exclude=exclude)
            page_pdf = None
            if pdf and kind == "html":
                files, page_pdf = attach_pdf(
                    tmp, str(main.relative_to(tmp)), files, pdf_renderer=pdf_renderer
                )
            named = paths[0].name if kind == FOLDER and text is None else main.name
            default_title = named if kind == FOLDER and text is None else main.stem
            if not title and text is None and kind != FOLDER and is_generic(main.stem):
                # overview.mp3, output.html: what is beside the file names it, not its name
                origin = next((p for p in paths if p.name == main.name), None)
                if (
                    origin is None and paths[0].is_dir()
                ):  # a folder's page: the folder names it
                    origin = paths[0] / main.name
                title = _title_from_content(main, kind) or (
                    title_beside(origin) if origin is not None else None
                )
            title = (
                title
                or _title_from_content(main, kind)
                # the name as it is: spelled as a title, a key in it is not known any more
                or (UNTITLED if holds_key(named) else default_title.replace("_", " "))
            )
            sizes = {f: (tmp / f).stat().st_size for f in files}
            meta = {
                "id": replace or mk_id(title),
                "title": title,
                "kind": kind,
                "main": str(main.relative_to(tmp)),
                "files": files,
                "tags": sorted(set(split_tags(t for t in tags if t))),
                "source": source or {},
                "created": now_iso(),
                "size": sum(sizes.values()),
                "sizes": sizes,
                "excerpt": folder_summary(files)
                if kind == FOLDER
                else _excerpt(main, kind),
            }
            if artifact:
                meta["artifact"] = artifact
            made_by = sessions_of(meta)
            if made_by:  # who made it: provenance, never in the document's own content
                meta["sessions"] = made_by
            if (
                page_pdf
            ):  # the page's PDF: a file of the document, or the url it declared
                meta["pdf"] = page_pdf
            if replace is not None:
                meta.update(replaces=replace, pending_id=mk_pending_id(replace))
                if drop_tags:
                    meta["drop_tags"] = drop_tags
            if check is not None:
                check(tmp, meta)
            if replace is None:
                _put_new(meta, lambda m: self._put_new_doc(tmp, m))
            else:  # appears whole, meta last, so no reader takes a half-written one
                incoming = f"{DOCS}/{INCOMING_PREFIX}{meta['pending_id']}"
                meta_text = json.dumps(meta, indent=1)
                self.target.put_tree(tmp, incoming)
                self.target.write_text(f"{incoming}/{META}", meta_text)
                self.target.move(incoming, f"{DOCS}/{meta['pending_id']}")
        said = {"left_out": left_out} if left_out else {}  # told, and not in the record
        if replace is None:
            return {**meta, **said}
        if self.auto_settle:
            self.settle(replace)
            current = self.meta(replace)
            if current.get("updated") == meta["created"]:
                return {**current, **said}
        return {**meta, "pending": True, **said}

    def _put_new_doc(self, folder: Path, meta: dict[str, Any]) -> None:
        """Put the new document in ``folder`` here, with its ``meta``, in a place that no
        document has: not here, not in the bin, not out of its place between two renames."""
        doc_id = meta["id"]
        (folder / META).write_text(json.dumps(meta, indent=1), encoding="utf-8")
        moving = [f"{root}/{LOCK_PREFIX}{doc_id}" for root in (DOCS, TRASH)]
        self.target.put_new_tree(
            folder, f"{DOCS}/{doc_id}", unless=[*moving, f"{TRASH}/{doc_id}"]
        )

    # -- versions: replacements and their application ---------------------------------

    def holds(self, ref_id: str) -> bool:
        """Whether a document (or a version of one) or a group with this id is here, in the bin or not."""
        try:
            base = check_id(split_version(ref_id)[0])
        except ValueError:
            return False
        return self._root_of(base) is not None or self.target.exists(
            f"{GROUPS}/{base}.json"
        )

    def take_in(
        self,
        folder: Path,
        doc_id: str,
        *,
        unless: Callable[[str], bool] = lambda doc_id: False,
    ) -> bool:
        """Put the document in ``folder`` here as ``doc_id``, in place of the one that is.

        It arrives beside it, however long that takes, and goes live by renames under the
        document's lock. ``unless(doc_id)`` is asked there, just before: true, and nothing
        changes (``False`` is returned). A new document that is taking this very id at the
        same moment keeps it: ``RuntimeError``. An outbox is pulled as it is, so nothing
        waits beside a document there."""
        live = f"{DOCS}/{check_id(doc_id)}"
        if not self.auto_settle:
            if unless(doc_id):
                return False
            if self._is_there(live):  # none of its files left behind
                self.target.remove_tree(live)
            try:
                self.target.put_tree(folder, live)
            except BaseException:  # half a page is none: the next copy starts afresh
                with suppress(OSError, RuntimeError):
                    self.target.remove_tree(live)
                raise
            return True
        self._sweep_copies(doc_id, older_than_s=COPYING_STALE_S)
        # one level down, as in a lock: nothing lists what is not a folder's own meta
        when = f"{int(time.time()):x}-{secrets.token_hex(4)}"
        beside = f"{DOCS}/{COPYING_PREFIX}{when}-{doc_id}"
        try:
            self.target.put_tree(folder, f"{beside}/next")
            with self._locked(DOCS, doc_id) as lock:
                if unless(doc_id):
                    return False
                there = self._is_there(live)
                self._lock_note(lock, {"copied": True})
                try:
                    if there:
                        self.target.move(live, f"{lock}/old")
                    self.target.move(f"{beside}/next", live)
                finally:  # what fails here too is left in the lock, for its recovery
                    with suppress(OSError, RuntimeError):
                        self._settle_copy(lock, live)
            return True
        finally:
            with suppress(OSError, RuntimeError):
                if self.target.exists(beside):
                    self.target.remove_tree(beside)

    def _is_there(self, live: str) -> bool:
        """Whether a document is at ``live``. An empty record is the place of a new one that
        is still on its way (:meth:`Target.put_new_tree`): ``RuntimeError``, to try again.
        One that stays empty was cut short, and is replaced as any other."""
        size = self.target.file_sizes(live, [META]).get(META)
        if size == 0 and not self.target.is_older(
            f"{live}/{META}", minutes=ON_ITS_WAY_MIN
        ):
            raise RuntimeError(
                f"{live} is being published right now; try again. (If that was cut short, "
                f"it is replaced once it is {ON_ITS_WAY_MIN // 60} hours old.)"
            )
        return size is not None or self.target.exists(live)

    def _settle_copy(self, lock: str, live: str) -> None:
        """After the renames of :meth:`take_in`, wherever they stopped: one document is
        live, the new one if it got there, else the one before it."""
        old = f"{lock}/old"
        if not self.target.exists(old):
            return
        if self.target.exists(f"{live}/{META}"):
            self.target.remove_tree(old)
        else:
            self.target.move(old, live)

    def _sweep_copies(self, doc_id: str, *, older_than_s: float) -> None:
        """Delete what copies of ``doc_id`` that stopped half way left beside it."""
        for name in self.target.list_dirs(DOCS):
            when, _, rest = name.removeprefix(COPYING_PREFIX).partition("-")
            if name.startswith(COPYING_PREFIX) and rest.partition("-")[2] == doc_id:
                with suppress(OSError, RuntimeError, ValueError):
                    if time.time() - int(when, 16) >= older_than_s:
                        self.target.remove_tree(f"{DOCS}/{name}")

    def withdrawn(self, doc_id: str) -> bool:
        """Whether a document was taken out of here and is not back: it is in the bin
        (readable or not), or was deleted from it and a record of that is kept."""
        if self._is_live(check_id(doc_id)):
            return False
        return (
            self.target.exists(f"{TRASH}/{doc_id}")
            or self.target.exists(f"{TRASH}/{LOCK_PREFIX}{doc_id}/old")
            or self.target.exists(_purged_rel(doc_id))
        )

    def _is_live(self, doc_id: str) -> bool:
        """In the documents, or out of its place there between two renames."""
        live = f"{DOCS}/{doc_id}/{META}"
        return (
            self.target.exists(live)
            or self.target.exists(f"{DOCS}/{LOCK_PREFIX}{doc_id}/old")
            or self.target.exists(live)  # it arrived between the two questions
        )

    def taken_out(self) -> set[str]:
        """The marks (:func:`mark_of`) of every document that is :meth:`withdrawn`, in a few
        calls to the target: also of one that a group here names and that is not here."""
        here = {mark_of(i): i for i in self.target.list_dirs(DOCS)}
        for name in list(here.values()):  # one that is between two renames is here too
            base = name.removeprefix(LOCK_PREFIX)
            if base != name and self._is_live(base):
                here[mark_of(base)] = base
        gone = {
            mark_of(n.removeprefix(LOCK_PREFIX)) for n in self.target.list_dirs(TRASH)
        }
        gone |= {n.removesuffix(".json") for n in self.target.list_files(PURGED)}
        gone = {m for m in gone if m not in here or self.withdrawn(here[m])}
        named = {i for g in self.list_groups() for i in g["docs"] if isinstance(i, str)}
        return gone | (({mark_of(i) for i in named} - here.keys()) if named else set())

    @property
    def is_room(self) -> bool:
        """Whether this data root was marked as one that an outside audience reads."""
        return self.target.exists(ROOM)

    def mark_room(self) -> None:
        """Say in the data root itself that an outside audience reads it, so that whatever
        deletes a document from it, by any name, remembers that it was withdrawn."""
        if not self.is_room:
            self.target.write_text(ROOM, json.dumps({"room": True}))

    def _root_of(self, doc_id: str) -> str | None:
        """``docs`` or ``trash``: where a document (not a version) lives, if anywhere. One
        that is out of its place between two renames is not the earlier copy of it that may
        be in the bin."""
        live = f"{DOCS}/{doc_id}/{META}"
        if self.target.exists(live):
            return DOCS
        if not self.target.exists(f"{TRASH}/{doc_id}/{META}"):
            return None
        if self.target.exists(f"{DOCS}/{LOCK_PREFIX}{doc_id}/old"):
            return None
        # it may have arrived between the two questions
        return DOCS if self.target.exists(live) else TRASH

    def pending(
        self, doc_id: str | None = None, *, names: list[str] | None = None
    ) -> list[str]:
        """Pending replacements (directory names), oldest first; of one document if given.

        ``names``: the listing of ``docs/`` when the caller already has it.
        """
        names = [
            n
            for n in (self.target.list_dirs(DOCS) if names is None else names)
            if PENDING_SEP in n and not n.startswith(".")
        ]
        if doc_id is not None:
            names = [n for n in names if n.rpartition(PENDING_SEP)[0] == doc_id]
        return sorted(names, key=lambda n: n.rpartition(PENDING_SEP)[2])

    def settle(self, doc_id: str | None = None) -> list[str]:
        """Apply pending replacements (of one document, or all); return the ids replaced.

        A replacement whose document is not here yet (it is still on its way, or the
        document was purged) stays pending and is listed under its own id.
        """
        listing = {root: self.target.list_dirs(root) for root in (DOCS, TRASH)}
        recovered = False
        for root, names in listing.items():  # first, what a crash left half done
            for n in names:
                base = n[len(LOCK_PREFIX) :]
                if n.startswith(LOCK_PREFIX) and doc_id in (None, base):
                    recovered |= self._recover(f"{root}/{n}", root, base)
        pending = self.pending(doc_id, names=None if recovered else listing[DOCS])
        bases = {n.rpartition(PENDING_SEP)[0] for n in pending}
        return sorted(b for b in bases if self._apply(b))

    def _apply(self, base: str) -> bool:
        """Apply the pending replacements of ``base``, oldest first, under its lock.

        Stops at the first one that is not ready (still arriving, or unreadable): order
        matters, and the next pull or read retries it.
        """
        root = self._root_of(base)
        names = self.pending(base)
        if root is None or not names:
            return False
        lock = self._lock(root, base)
        if lock is None:
            return False  # another reader is applying them
        applied = False
        try:
            for name in names:
                if not self._swap_in(root, base, name, lock):
                    break
                applied = True
        finally:
            self._unlock(lock)
        return applied

    def _lock(self, root: str, base: str, *, ttl: int | None = None) -> str | None:
        """Take ``<root>/.lock-<base>`` (created with its note in one step); recover a
        stale one first. ``None`` when another reader holds it."""
        lock = f"{root}/{LOCK_PREFIX}{base}"
        for _ in range(2):
            try:
                self.target.make_lock(
                    lock, json.dumps(self._holder(**({"ttl": ttl} if ttl else {})))
                )
            except OSError:  # it exists (an ssh failure of another kind is not "held")
                if not self._recover(lock, root, base):
                    return None
                continue
            return lock
        return None

    @contextmanager
    def _locked(self, root: str, base: str):
        """Hold the document's lock for a move of the whole document (trash, restore)."""
        lock = self._lock(root, base)
        if lock is None:
            raise RuntimeError(f"{base} is being replaced right now; try again")
        try:
            yield lock
        finally:
            self._unlock(lock)

    @staticmethod
    def _holder(**info) -> dict[str, Any]:
        return {
            "since": time.time(),
            "host": socket.gethostname(),
            "pid": os.getpid(),
            **info,
        }

    def _lock_note(self, lock: str, info: dict[str, Any]) -> None:
        self.target.write_text(f"{lock}/{LOCK_INFO}", json.dumps(self._holder(**info)))

    @staticmethod
    def _stale(info: dict[str, Any]) -> bool:
        """Old, or held by a process of this host that is gone."""
        if time.time() - float(info.get("since", 0)) >= float(
            info.get("ttl", LOCK_STALE_S)
        ):
            return True
        if info.get("host") == socket.gethostname() and info.get("pid"):
            try:
                os.kill(int(info["pid"]), 0)
            except ProcessLookupError:
                return True
            except (PermissionError, ValueError, OverflowError):
                return False
        return False

    def _unlock(self, lock: str) -> None:
        """Release the lock, unless a failed step left files in it (recovery's job)."""
        if any(self.target.exists(f"{lock}/{d}") for d in ("next", "old")):
            return
        self._drop_lock(lock)

    def _drop_lock(self, lock: str) -> None:
        """Remove a lock holding only its note: renamed away first, so no reader ever
        sees it half removed (and takes it for one left without a note)."""
        root, _, name = lock.rpartition("/")
        tomb = f"{root}/.unlock-{secrets.token_hex(4)}-{name}"
        with suppress(OSError, RuntimeError):
            self.target.move(lock, tomb)
            self.target.remove_tree(tomb)

    def _recover(self, lock: str, root: str, base: str) -> bool:
        """Finish or undo the work of a lock left by a crash; True when it is released.

        A lock is stale when its note is older than ``LOCK_STALE_S`` (or it has none, a
        moment after it was taken). Whatever step the crash interrupted, the files are in
        one of three places (the document, the lock's ``next`` or its ``old``), and each
        state has one way forward or back. Nothing is deleted but the emptied lock.
        """
        try:
            info = json.loads(self.target.read_text(f"{lock}/{LOCK_INFO}"))
            if not isinstance(info, dict):
                info = {"since": 0}
        except (OSError, RuntimeError, ValueError):
            # a lock is created with its note and renamed away before removal, so no
            # note means it is gone already: the next take settles it
            return False
        if not self._stale(info):
            return False
        live = f"{root}/{base}"
        nxt, old = f"{lock}/next", f"{lock}/old"
        try:
            if info.get("copied"):
                self._settle_copy(lock, live)
                self._drop_lock(lock)
                return True
            pend = f"{DOCS}/{info['pending']}" if "pending" in info else None
            if self.target.exists(nxt):  # interrupted before the new version went live
                if not self.target.exists(f"{live}/{META}") and self.target.exists(old):
                    self.target.move(old, live)
                self.target.move(nxt, pend)
            elif self.target.exists(old):
                if "replaces" in json.loads(self.target.read_text(f"{live}/{META}")):
                    self._roll_back(live, old, pend)  # live, but its meta never written
                else:  # done but for archiving the old version
                    self._archive(old, live, int(info["n"]))
            self._drop_lock(lock)
        except (OSError, RuntimeError, KeyError, ValueError):
            return False  # leave it as it is: nothing is lost, it stays retryable
        return True

    def _ready(self, pend: str, base: str) -> dict[str, Any] | None:
        """The pending replacement's meta when it is complete and well formed, else None.

        Complete means every file its meta lists is there at the size it records, so a
        replacement still arriving (a pull in progress) is never applied.
        """
        try:
            meta = json.loads(self.target.read_text(f"{pend}/{META}"))
        except (OSError, RuntimeError, ValueError):
            return None
        if not isinstance(meta, dict):
            return None
        files, sizes = meta.get("files"), meta.get("sizes")
        if (
            meta.get("replaces") != base
            or not isinstance(files, list)
            or not isinstance(sizes, dict)
            or not all(isinstance(f, str) for f in files)
            or any(f.split("/", 1)[0] in RESERVED for f in files)
            or self.target.exists(f"{pend}/{VERSIONS}")
        ):
            return None
        try:
            on_disk = self.target.file_sizes(pend, files)
        except (OSError, RuntimeError, ValueError):
            return None
        return meta if all(on_disk.get(f) == sizes.get(f) for f in files) else None

    def _roll_back(self, live: str, old: str, pend: str) -> None:
        """Undo a swap whose new version went live without its final meta."""
        nxt = f"{old.rpartition('/')[0]}/next"
        self.target.move(live, nxt)
        self.target.move(old, live)
        self.target.move(nxt, pend)

    def _swap_in(self, root: str, base: str, name: str, lock: str) -> bool:
        """Make the pending replacement ``name`` the current version of ``base``.

        Everything that can fail is checked first. Then, renames only: the replacement
        into the lock (with its final meta), the document out of its place and the new
        version into it (the only moment the id has nothing behind it, and readers wait
        through it), the final meta written over the replacement's own, then the old
        version, whole, under ``.versions/<n>/``. Until that meta is written, every step
        is undone by renames alone, so a failing disk never strands a replacement.
        """
        live, pend = f"{root}/{base}", f"{DOCS}/{name}"
        new = self._ready(pend, base)
        if new is None:
            return False
        try:
            prev = json.loads(self.target.read_text(f"{live}/{META}"))
            history = prev.get("versions", [])
            if not isinstance(history, list) or not all(
                isinstance(v, dict) for v in history
            ):
                return False
            n = int(prev.get("version", 1))
        except (OSError, RuntimeError, ValueError, AttributeError, TypeError):
            return False
        applied = {v.get("from_pending") for v in history} | {prev.get("from_pending")}
        if name in applied:  # pulled twice: already in the history; to the bin with it
            dup = f"{name}-{secrets.token_hex(2)}"
            try:
                self.target.move(pend, f"{TRASH}/{dup}")
                self.target.write_text(
                    f"{TRASH}/{dup}/{META}", json.dumps({**new, "pending_id": dup})
                )  # listed in the bin under its own name, so it can be purged
            except (OSError, RuntimeError):
                return False
            return True
        if self.target.exists(f"{live}/{VERSIONS}/{n}"):
            return False
        history = archived_history(prev, history, n, _owner_withheld(self, base))
        tags, carries = _next_tags(new, prev), _next_carries(new, prev)
        redacted = _drops_private(new)
        for key in ("replaces", "pending_id", "drop_tags"):
            new.pop(key, None)
        meta = {
            **new,
            "id": base,
            "tags": tags,
            "created": prev.get("created", new.get("created")),
            "updated": new.get("created"),
            # when it went live, by the clock that dates the opens (annals.opened):
            # `updated` is stamped where it was published, and a version pulled from an
            # outbox, or from a machine whose clock is behind, arrives after a reader may
            # have opened the old one
            "applied": self._now(),
            "version": n + 1,
            "versions": history,
            "from_pending": name,
        }
        if carries:
            meta["carries"] = carries
        for key, found in (("made_of", _marks_in(prev)), ("away", _away(prev))):
            if key in prev:  # an empty one says that there is none
                meta[key] = [] if redacted else found
        if not meta.get("artifact") and prev.get("artifact"):
            meta["artifact"] = prev["artifact"]  # kept when the replacement names none
        made_by = merged_sessions(sessions_of(prev), sessions_of(new))
        if made_by:  # every session that made a version, the first publisher first
            meta["sessions"] = made_by
        if prev.get("renamed"):  # the owner named it: a new version keeps that name
            meta["title"], meta["renamed"] = (
                prev.get("title", meta.get("title")),
                prev["renamed"],
            )
        if "trashed" in prev:
            meta["trashed"] = prev["trashed"]
        nxt, old = f"{lock}/next", f"{lock}/old"
        try:
            self._lock_note(lock, {"pending": name, "n": n})
            self.target.move(pend, nxt)
        except (OSError, RuntimeError):
            return False
        try:
            self.target.move(live, old)
        except (OSError, RuntimeError):
            self.target.move(nxt, pend)  # nothing changed: put it back
            return False
        try:
            self.target.move(nxt, live)
        except (OSError, RuntimeError):
            self.target.move(old, live)
            self.target.move(nxt, pend)
            return False
        try:
            self.target.write_text(f"{live}/{META}", json.dumps(meta, indent=1))
        except (OSError, RuntimeError):
            self._roll_back(live, old, pend)
            return False
        for _ in range(2):  # live already; a failure here leaves `old` to recovery
            try:
                self._archive(old, live, n)
                break
            except (OSError, RuntimeError):
                time.sleep(SWAP_STEP_S)
        return True

    def _archive(self, old: str, live: str, n: int) -> None:
        """Move the old version (with the history it carried) under the live document."""
        if self.target.exists(f"{old}/{VERSIONS}") and not self.target.exists(
            f"{live}/{VERSIONS}"
        ):
            self.target.move(f"{old}/{VERSIONS}", f"{live}/{VERSIONS}")
        self.target.move(old, f"{live}/{VERSIONS}/{n}")

    def doc_rel(self, doc_id: str) -> str:
        """The directory of a document (or of a version, ``<id>@<n>``) under the data root."""
        base, n = split_version(doc_id)
        root = self._where(base)
        return f"{root}/{base}" + (f"/{VERSIONS}/{n}" if n else "")

    def file_sizes(self, doc_id: str, files: Iterable[str]) -> dict[str, int]:
        """The byte size of each of ``files`` of a document that it holds, read from the files
        themselves (for a document that recorded none), in one call to the target."""
        held = set(self.meta(doc_id)["files"])
        return self.target.file_sizes(
            self.doc_rel(doc_id), [f for f in files if f in held]
        )

    def versions(self, doc_id: str) -> list[dict[str, Any]]:
        """Every version of a document, oldest first, the current one last."""
        meta = self.meta(doc_id)
        current = {
            "n": meta.get("version", 1),
            "title": meta.get("title", ""),
            "kind": meta.get("kind", ""),
            "size": meta.get("size", 0),
            "created": meta.get("updated") or meta.get("created", ""),
            "current": True,
        }
        return [*meta.get("versions", []), current]

    # -- reading ----------------------------------------------------------------------

    def list(self, *, trash: bool = False) -> list[dict[str, Any]]:
        """Every document's meta, last changed first (``updated``, else ``created``).

        Pending replacements are applied first (when this store settles). One whose
        document is not here is listed under its own id, so it is never out of sight.
        """

        def read() -> list[dict[str, Any]]:
            found = self.target.read_metas(TRASH if trash else DOCS)
            return [m for m in found if isinstance(m, dict)]

        metas = read()
        if self.auto_settle and any("replaces" in m for m in metas):
            if self.settle():
                metas = read()
        metas = [
            {**m, "id": m["pending_id"], "pending": True} if "replaces" in m else m
            for m in metas
            if "replaces" not in m or _is_pending_of(m.get("pending_id"), m["replaces"])
        ]
        return sorted(
            metas,
            key=lambda m: (
                str(m.get("updated") or m.get("created", "")),
                str(m.get("id", "")),
            ),
            reverse=True,
        )

    def _where(self, doc_id: str) -> str:
        root = self._root_of(check_id(doc_id))
        deadline = time.monotonic() + SWAP_WAIT_S
        while root is None and time.monotonic() < deadline and self._swapping(doc_id):
            time.sleep(SWAP_STEP_S)  # a replacement is going live: wait out the rename
            root = self._root_of(doc_id)
        if root is None:  # it may have come back between the two questions
            root = self._root_of(doc_id)
        if root is None:
            raise KeyError(doc_id)
        return root

    def _swapping(self, doc_id: str) -> bool:
        return any(
            self.target.exists(f"{r}/{LOCK_PREFIX}{doc_id}/old") for r in (DOCS, TRASH)
        )

    def _metas_at_once(self, refs: list[str]) -> dict[str, dict[str, Any]]:
        """The metas of those of ``refs`` that one call to an ssh target can read plainly,
        as :meth:`meta` (``settle=False``) would give them. One that is missing, pending or
        going live is left out, for :meth:`meta` to read; so is everything on another
        target, where a read costs no round trip."""
        if not isinstance(self.target, SshTarget):
            return {}
        asked = []
        for ref in refs:
            with suppress(ValueError, TypeError, AttributeError):
                base, n = split_version(ref)
                if PENDING_SEP not in base:
                    asked.append((ref, check_id(base), n))
        found: dict[str, dict[str, Any]] = {}
        for start in range(0, len(asked), READ_BATCH):
            batch = asked[start : start + READ_BATCH]
            out = self.target.read_first(
                [
                    (
                        [f"{r}/{base}/{META}" for r in (DOCS, TRASH)],
                        f"/{VERSIONS}/{n}" if n else "",
                    )
                    for _, base, n in batch
                ]
            )
            for (ref, base, n), got in zip(batch, out):
                if got is None:
                    continue
                which, text = got
                try:
                    meta = json.loads(text)
                except ValueError:
                    continue
                if not isinstance(meta, dict) or "replaces" in meta:
                    continue
                meta["in_trash"] = (DOCS, TRASH)[which] == TRASH
                if n is not None:
                    meta.update(id=ref, version_of=base, version=n)
                found[ref] = meta
        return found

    def meta(self, doc_id: str, *, settle: bool = True) -> dict[str, Any]:
        """One document's meta; ``in_trash`` says which side of the bin it is on.

        ``<id>@<n>`` is version ``n``: its own meta, with ``version_of`` naming the document.
        A pending replacement, read by its own id, says ``pending``. ``settle=False``
        skips applying pending replacements (for a hot path such as a raw file).
        """
        base, n = split_version(doc_id)
        if settle and n is None and self.auto_settle and PENDING_SEP not in base:
            self.settle(base)
        deadline = time.monotonic() + SWAP_WAIT_S
        for attempt in range(2):
            rel = self.doc_rel(doc_id)
            try:
                if not (text := self.target.read_text(f"{rel}/{META}")):
                    raise FileNotFoundError(doc_id)  # only its place is taken yet
                meta = json.loads(text)
            except (OSError, RuntimeError):
                if (
                    attempt
                ):  # a swap landed between finding it and reading it: once more
                    raise KeyError(doc_id) from None
                continue
            # a new version that went live a moment ago, its final meta not yet written
            while (
                "replaces" in meta
                and n is None
                and PENDING_SEP not in base
                and time.monotonic() < deadline
                and self._swapping(base)
            ):
                time.sleep(SWAP_STEP_S)
                with suppress(OSError, RuntimeError, ValueError):
                    meta = json.loads(self.target.read_text(f"{rel}/{META}"))
            if "replaces" in meta and n is None and PENDING_SEP not in base:
                with suppress(OSError, RuntimeError, ValueError):
                    meta = json.loads(self.target.read_text(f"{rel}/{META}"))
            break
        meta["in_trash"] = rel.startswith(TRASH + "/")
        if n is not None:
            meta.update(id=doc_id, version_of=base, version=n)
        elif "replaces" in meta:
            meta.update(id=base, pending=True)
        return meta

    def read_text(self, doc_id: str, rel: str | None = None) -> str:
        """A document's main file (or one of its files) as text."""
        meta = self.meta(doc_id)
        rel = rel or meta["main"]
        if rel not in meta["files"]:
            raise KeyError(rel)
        return self.target.read_text(f"{self.doc_rel(doc_id)}/{rel}")

    def search(self, query: str, *, trash: bool = False) -> list[dict[str, Any]]:
        """Case-insensitive match of every query word against title, tags, excerpt, source."""
        words = [w for w in query.lower().split() if w]
        if not words:
            return self.list(trash=trash)

        def haystack(m: dict[str, Any]) -> str:
            return " ".join(
                [
                    m.get("title", ""),
                    " ".join(m.get("tags", [])),
                    m.get("excerpt", ""),
                    # where it was read is not what it is about: no path in the match
                    json.dumps(
                        {
                            k: v
                            for k, v in m.get("source", {}).items()
                            if k not in ("path", "real")
                        }
                    ),
                ]
            ).lower()

        return [
            m for m in self.list(trash=trash) if all(w in haystack(m) for w in words)
        ]

    # -- the recycle bin --------------------------------------------------------------

    def trash(self, doc_id: str) -> dict[str, Any]:
        """Move a document into the bin (idempotent), in place of an earlier copy of it there."""
        meta = self._whole(doc_id)
        if not meta["in_trash"]:
            with self._locked(DOCS, doc_id):  # read and write the meta under the lock
                meta = self.meta(doc_id, settle=False)
                self._make_way_in_bin(doc_id, meta)
                self.target.move(f"{DOCS}/{doc_id}", f"{TRASH}/{doc_id}")
                meta["trashed"] = now_iso()
                meta.pop("in_trash", None)
                self.target.write_text(
                    f"{TRASH}/{doc_id}/{META}", json.dumps(meta, indent=1)
                )
        meta["in_trash"] = True
        return meta

    def _make_way_in_bin(self, doc_id: str, meta: Mapping[str, Any]) -> None:
        """Free ``trash/<id>`` for the live document (``meta``), whose lock the caller holds.

        A document copied here again after it was binned is in both places, and the live one
        takes the binned one's place. When that would lose something (the binned copy has a
        version the live one lacks, or a file of the live one is missing), the binned copy
        stays in the bin under an id of its own instead, with the owner's withholding tags.
        A binned copy that cannot be read now stops the call; one whose meta is missing or
        damaged is set aside as it is.
        """
        live, binned = f"{DOCS}/{doc_id}", f"{TRASH}/{doc_id}"
        if not self.target.exists(binned):
            return
        old = None
        if self.target.exists(f"{binned}/{META}"):
            try:  # not text, not json, or no history to read: damaged; any other error stops
                old = json.loads(self.target.read_text(f"{binned}/{META}"))
                old_versions = _version_stamps(old)
            except (ValueError, TypeError, AttributeError, KeyError):
                old = None
        if old is None:
            self.target.move(binned, f"{TRASH}/{mk_id(doc_id)}")
            return
        files, sizes = meta.get("files") or [], meta.get("sizes") or {}
        there = self.target.file_sizes(live, files)
        whole = all(f in there and sizes.get(f, there[f]) == there[f] for f in files)
        archived = set(self.target.list_dirs(f"{live}/{VERSIONS}"))
        try:
            live_versions = _version_stamps(meta)
        except (TypeError, AttributeError, KeyError):
            live_versions = set()  # a history nobody can read vouches for nothing
        # the live one's versions, less any whose folder is not there
        kept = {
            stamp
            for stamp in live_versions
            if stamp[0] == meta.get("version", 1) or str(stamp[0]) in archived
        }
        binned_dirs = set(self.target.list_dirs(f"{binned}/{VERSIONS}"))
        if whole and old_versions <= kept and binned_dirs <= archived:
            self.target.remove_tree(binned)
            return
        withheld = _owner_withheld(self, doc_id)
        aside = mk_id(old.get("title") or doc_id)
        old.update(
            id=aside, tags=sorted({*split_tags(old.get("tags") or ()), *withheld})
        )
        if withheld:
            past = old.get("versions") or []
            old["versions"] = [entry_closed_by(withheld, v) for v in past]
        # the note first: cut short here, the copy is already withheld, and the next call
        # moves it (until then the bin lists it under an id that is not its folder's)
        self.target.write_text(f"{binned}/{META}", json.dumps(old, indent=1))
        self.target.move(binned, f"{TRASH}/{aside}")

    def restore(self, doc_id: str) -> dict[str, Any]:
        """Move a document out of the bin (idempotent)."""
        meta = self._whole(doc_id)
        if meta["in_trash"]:
            # both: nothing may take its place in the documents before its meta is written
            with self._locked(DOCS, doc_id), self._locked(TRASH, doc_id):
                meta = self.meta(doc_id, settle=False)
                self.target.move(f"{TRASH}/{doc_id}", f"{DOCS}/{doc_id}")
                meta.pop("trashed", None)
                meta.pop("in_trash", None)
                self.target.write_text(
                    f"{DOCS}/{doc_id}/{META}", json.dumps(meta, indent=1)
                )
        meta["in_trash"] = False
        return meta

    def rename(self, doc_id: str, title: str) -> dict[str, Any]:
        """Give a document a title of the owner's choosing; a later version keeps it.

        The title is cleaned as a group's is (:func:`clean_title`). A version or a pending
        replacement is refused (rename the document). Works in the bin too. Only ``title``
        and ``renamed`` change in the stored meta, which is read again under the document's
        lock: a document that moved meanwhile (trashed, restored, purged) is a
        ``RuntimeError``, never a meta written where its files are not. Returns its meta."""
        title = clean_title(title)
        if PENDING_SEP in doc_id:
            raise ValueError(f"{doc_id} is a pending replacement; rename the document")
        meta = self._whole(doc_id)
        root = TRASH if meta["in_trash"] else DOCS
        path = f"{root}/{doc_id}/{META}"
        with self._locked(root, doc_id):
            if not self.target.exists(path):
                raise RuntimeError(f"{doc_id} moved while being renamed; try again")
            stored = json.loads(self.target.read_text(path))
            stored["title"], stored["renamed"] = title, now_iso()
            self.target.write_text(path, json.dumps(stored, indent=1))
        return {**meta, "title": title, "renamed": stored["renamed"]}

    def rename_group(self, gid: str, title: str) -> dict[str, Any]:
        """Give a group a new title (cleaned as at creation); its documents stay as they are."""
        title = clean_title(title)
        with self._group_locked(check_id(gid)):
            group = DocStore.group(self, gid)  # the whole record, hidden members kept
            group["title"] = title
            self.target.write_text(f"{GROUPS}/{gid}.json", json.dumps(group, indent=1))
        return self.group(
            gid
        )  # as this store shows it: a hiding store hides members here too

    def _whole(self, doc_id: str) -> dict[str, Any]:
        """The meta of a whole document; a version is not trashed, restored or renamed on its own."""
        if split_version(doc_id)[1] is not None:
            raise ValueError(f"{doc_id} is a version; act on the document itself")
        return self.meta(doc_id)

    def purge(self, doc_id: str) -> None:
        """Delete a document that is in the bin. Refuses one that is not. What was made from
        it stays withheld if it was: :func:`_marks_of` says what is kept for that."""
        self._purge(doc_id)

    def _purge(self, doc_id: str, *, owner_tags: Iterable[str] = ()) -> None:
        """:meth:`purge`, with the owner's tags of the document where they are not kept
        under the data root. A room keeps a record of any document, and any annals of one
        that was copied there, so that :meth:`withdrawn` still knows it."""
        meta = self._whole(doc_id)
        if not meta["in_trash"]:
            raise PermissionError(f"{doc_id} is not in the trash; trash it first")
        owner_tags = [*split_tags(owner_tags), *_owner_withheld(self, doc_id)]
        read = meta_reader(self)
        try:
            _prime_parents(read, [(doc_id, None)])
            marks = _marks_of(read, doc_id, owner_tags, always=self.is_room)
        except (AttributeError, KeyError, TypeError, ValueError):
            marks = _UNKNOWN_MARKS  # a meta nobody can make sense of can be deleted too
        if marks:  # before what it is read from goes
            self.target.write_text(_purged_rel(doc_id), json.dumps(marks))
        self.target.remove_tree(f"{TRASH}/{doc_id}")
        self._sweep_copies(doc_id, older_than_s=0)

    def _purge_record(self, rel: str) -> dict[str, dict[str, Any]]:
        """The :func:`_marks_of` that :meth:`purge` wrote at ``rel``; one that nobody can read
        says that everything was withheld."""
        try:
            record = json.loads(self.target.read_text(rel))
            fine = "" in record and all(
                isinstance(m["tags"], list) and isinstance(m["carries"], list)
                for m in record.values()
            )
        except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
            fine = False
        return record if fine else _UNKNOWN_MARKS

    def _now(self) -> str:
        """:func:`now_iso` by the clock of the machine the documents are on, which dates what
        the server records there; by this one's when that cannot be asked."""
        if isinstance(self.target, SshTarget):
            with suppress(OSError, RuntimeError, ValueError):
                said = self.target.run("date -u +%Y-%m-%dT%H:%M:%S+00:00").strip()
                return datetime.fromisoformat(said).isoformat()
        return now_iso()

    # -- groups -----------------------------------------------------------------------

    def make_group(
        self,
        title: str,
        doc_ids: Iterable[str],
        *,
        gid: str | None = None,
        live_only: bool = True,
    ) -> dict[str, Any]:
        """Create (or overwrite) a group: a titled, ordered list of documents.

        The title is cleaned (control characters dropped, whitespace collapsed, at most
        ``MAX_GROUP_TITLE`` long, not blank); repeats are dropped, keeping the first; each
        document must exist and not be in the bin unless ``live_only=False`` (a bundle that
        keeps a document later binned). ``ValueError`` says which rule failed. An explicit
        ``gid`` rewrites that group, under its lock.
        """
        title = clean_title(title)
        ids = self._group_docs_checked(doc_ids, live_only=live_only)
        group = {
            "id": check_id(gid) if gid else mk_id(title),
            "title": title,
            "docs": ids,
            "created": now_iso(),
        }

        def put(group: dict[str, Any], *, write=self.target.write_new_text) -> None:
            write(f"{GROUPS}/{group['id']}.json", json.dumps(group, indent=1))

        if gid:
            with self._group_locked(gid):
                put(group, write=self.target.write_text)
        else:
            _put_new(group, put)
        return group

    def add_to_group(self, gid: str, doc_ids: Iterable[str]) -> dict[str, Any]:
        """Append documents to an existing group, keeping order and skipping ones it has.

        Each document must exist and not be in the bin; ``KeyError`` for a group that is not
        there.
        """
        return self._append_to_group(gid, self._group_docs_checked(doc_ids))

    def _group_docs_checked(
        self, doc_ids: Iterable[str], *, live_only: bool = True
    ) -> list[str]:
        """The ids, well formed and de-duplicated in order; with ``live_only``, each also a
        document that exists and is not in the bin."""
        ids = list(dict.fromkeys(check_id(i) for i in doc_ids))
        if not ids:
            raise ValueError("no documents given")
        if not live_only:
            return ids
        for i in ids:
            try:
                meta = self.meta(i, settle=False)
            except (KeyError, ValueError):
                raise ValueError(f"no such document: {i}")
            if meta.get("in_trash"):
                raise ValueError(f"{i} is in the bin")
        return ids

    def _append_to_group(self, gid: str, ids: list[str]) -> dict[str, Any]:
        """Read, extend and write a group's file under its lock: concurrent adds all land."""
        check_id(gid)
        with self._group_locked(gid):
            group = self.group(gid)
            group["docs"] = list(dict.fromkeys([*group["docs"], *ids]))
            group["updated"] = now_iso()
            self.target.write_text(f"{GROUPS}/{gid}.json", json.dumps(group, indent=1))
        return group

    @contextmanager
    def _group_locked(self, gid: str):
        """:meth:`_locked` for a group, waiting (up to ``GROUP_LOCK_WAIT_S``) for the holder."""
        deadline = time.monotonic() + GROUP_LOCK_WAIT_S
        lock = self._lock(GROUPS, gid, ttl=GROUP_LOCK_STALE_S)
        while lock is None:
            if time.monotonic() >= deadline:
                raise RuntimeError(f"group {gid} is being changed right now; try again")
            time.sleep(GROUP_LOCK_POLL_S)
            lock = self._lock(GROUPS, gid, ttl=GROUP_LOCK_STALE_S)
        try:
            yield
        finally:
            self._unlock(lock)

    def group(self, gid: str) -> dict[str, Any]:
        """One group, by id."""
        check_id(gid)
        if not self.target.exists(f"{GROUPS}/{gid}.json"):
            raise KeyError(gid)
        return json.loads(self.target.read_text(f"{GROUPS}/{gid}.json"))

    def group_docs(self, gid: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """A group and the meta of each of its documents, in its order (missing or binned ones left out)."""
        group = self.group(gid)
        metas = []
        for i in group["docs"]:
            try:
                meta = self.meta(i)
            except (KeyError, ValueError):
                continue
            if not meta.get("in_trash"):
                metas.append(meta)
        return group, metas

    def list_groups(self) -> list[dict[str, Any]]:
        """Every group, newest first."""
        groups = [  # one read for all of them: over ssh, one call rather than one per group
            g
            for g in self.target.read_metas(GROUPS, pattern="*.json")
            if isinstance(g, dict) and "id" in g and isinstance(g.get("docs"), list)
        ]
        return sorted(groups, key=lambda g: g.get("created", ""), reverse=True)

    def sibling_files(self, doc_id: str) -> dict[str, str]:
        """The documents that share a group with ``doc_id``, by the file name a link would use.

        Files published together (``annals publish a.md b.md --group T``) become separate
        documents, so a relative link ``[b](b.md)`` in ``a.md`` names a sibling document,
        not a file of its own. This maps each sibling's files (its path, and its bare name)
        to its id, so the page can send such a link to that document. A name two siblings
        share is ambiguous and left out, as is anything of ``doc_id`` itself.
        """
        found: dict[str, set[str]] = {}
        for g in self.list_groups():
            if doc_id not in g.get("docs", []):
                continue
            for other in g["docs"]:
                if other == doc_id:
                    continue
                try:
                    meta = self.meta(other, settle=False)
                except (KeyError, ValueError):
                    continue
                if meta.get("in_trash"):
                    continue
                for rel in meta.get("files", []):
                    for name in {rel, posixpath.basename(rel)}:
                        found.setdefault(name, set()).add(other)
        return {name: ids.pop() for name, ids in found.items() if len(ids) == 1}

    def published_from(
        self, host: str, paths: Iterable[str]
    ) -> dict[str, dict[str, str]]:
        """For each of ``paths`` (absolute, on ``host``), the newest live document one of whose
        files was published from it: ``{"id": ..., "file": ...}`` (``file`` only when it is
        not the document's main file); paths no document came from are left out. The answer
        is in the order of its hits, newest document first, so among several names of one
        file the first one answered is the newest (:func:`annals.linkcheck.path_links`).

        Only documents whose ``source`` records ``host`` and their ``path`` take part (those
        published before paths were recorded do not), so a path on another machine never
        matches; a folder known by two names (:func:`source_dirs`) matches by either. A
        pending replacement stands for the document it replaces. Reads through :meth:`list`,
        so a store that hides documents never names one.
        """
        wanted, found = set(paths), {}
        if not wanted or not host:
            return found
        for meta in self.list():  # newest first: the first match wins
            if (meta.get("source") or {}).get("host") != host:
                continue
            doc_id = meta.get("replaces") or meta["id"]
            for path, rel in source_paths(meta):
                if path in wanted and path not in found:
                    found[path] = {"id": doc_id}
                    if rel != meta.get("main"):
                        found[path]["file"] = rel
            if len(found) == len(wanted):
                break
        return found

    def groups_of(self, doc_id: str) -> list[dict[str, Any]]:
        """The groups a document is in, newest first, each as ``{"id", "title", "n"}``."""
        return [
            {"id": g["id"], "title": g.get("title") or g["id"], "n": len(g["docs"])}
            for g in self.list_groups()
            if doc_id in g.get("docs", [])
        ]


class HidingStore(DocStore):
    """The documents of ``store`` without those ``hide(meta)`` is true of, on the same target.

    A hidden document is absent, not refused: it is not listed or found, :meth:`meta` raises
    ``KeyError`` for it, its versions and its pending replacements (so whatever reads a
    document through the store, its page, files, versions or a share, answers as for a
    missing one), and groups read through this store leave it out. An API built over this
    store therefore cannot show it anywhere, whichever route asks; :meth:`hides` lets what
    keeps records of its own about documents (shares) hide those records too. Reads go
    through ``store``, so a subclass's reading still applies; writes reach the same target,
    and a group is always rewritten from its whole list, so hiding never deletes anything.
    """

    def __init__(self, store: DocStore, *, hide: Callable[[dict[str, Any]], bool]):
        """View ``store`` without the documents for which ``hide(meta)`` is true; writes still reach the same target."""
        super().__init__(store.target, settle=store.auto_settle)
        self.whole, self.hide = store, hide

    def _hidden(self, meta: dict[str, Any]) -> bool:
        """Hidden itself, or a version or pending replacement of a hidden document."""
        if self.hide(meta):
            return True
        parent = meta.get("version_of") or meta.get("replaces")
        if not isinstance(parent, str) or parent == meta.get("id"):
            return False
        try:
            return self.hide(self.whole.meta(parent, settle=False))
        except (KeyError, ValueError):
            return False

    def hides(self, doc_id: str) -> bool:
        """Whether ``doc_id`` is a document of the whole store that this one hides."""
        try:
            meta = self.whole.meta(doc_id, settle=False)
        except (KeyError, ValueError):
            return False
        return self._hidden(meta)

    def list(self, *, trash: bool = False) -> list[dict[str, Any]]:
        """The documents that are not hidden."""
        return [m for m in self.whole.list(trash=trash) if not self._hidden(m)]

    def meta(self, doc_id: str, *, settle: bool = True) -> dict[str, Any]:
        """The meta of ``doc_id``; ``KeyError`` if it is hidden."""
        meta = self.whole.meta(doc_id, settle=settle)
        if self._hidden(meta):
            raise KeyError(doc_id)
        return meta

    def _unlisted(self, doc_id: str) -> bool:
        """Whether a group leaves ``doc_id`` out."""
        return self.hides(doc_id)

    def _without_hidden(self, groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The groups with their hidden ids left out; each id is looked at once."""
        seen: dict[str, bool] = {}

        def hidden(i: str) -> bool:
            if i not in seen:
                seen[i] = self._unlisted(i)
            return seen[i]

        return [{**g, "docs": [i for i in g["docs"] if not hidden(i)]} for g in groups]

    def group(self, gid: str) -> dict[str, Any]:
        """The group ``gid`` without its hidden documents."""
        return self._without_hidden([self.whole.group(gid)])[0]

    def list_groups(self) -> list[dict[str, Any]]:
        """Every group, each without its hidden documents."""
        return self._without_hidden(self.whole.list_groups())

    def add_to_group(self, gid: str, doc_ids: Iterable[str]) -> dict[str, Any]:
        """Append to the group's whole list (the hidden ids stay in it); a hidden document
        is refused as a missing one."""
        ids = self._group_docs_checked(doc_ids)
        return self._without_hidden([self.whole._append_to_group(gid, ids)])[0]


#: what a document's meta says about where it came from: ``source`` (the publisher's host,
#: cwd, session and ``--meta`` keys), ``artifact`` (a claude.ai link only the owner can
#: open) and ``sessions`` (the sessions that made it, with their claude.ai links:
#: :mod:`annals.sessions`), and ``carries`` (:func:`carried_by`). ``copy`` to a room drops
#: them from what it writes.
PROVENANCE_KEYS = ("source", "artifact", "sessions", "carries", "away", "closed_by")
#: the field that says a document came by :func:`annals.tools.copy`: ``{"tags": [...]}``,
#: those that closed it where it came from. A new version published here does not have it
COPIED = "copied"
#: the fields of a document's meta an outside audience may see (a room): everything a
#: reader's page needs, and nothing else, so a field added later stays out until named here
ROOM_META_KEYS = frozenset(
    {
        "id",
        "title",
        "kind",
        "main",
        "files",
        "sizes",
        "size",
        "tags",
        "excerpt",
        "created",
        "updated",
        "version",
        "versions",
        "version_of",
        "in_trash",
        "pdf",
    }
)
#: the fields of a version entry (``meta["versions"]``) a room shows
_ROOM_VERSION_KEYS = ("n", "title", "kind", "size", "created")


def without_provenance(
    meta: dict[str, Any], *, keys: Iterable[str] = PROVENANCE_KEYS
) -> dict[str, Any]:
    """``meta`` without the keys that say where it came from.

    >>> without_provenance({"id": "a", "source": {"host": "h"}, "artifact": "x"})
    {'id': 'a'}
    """
    keys = frozenset(keys)
    return {k: v for k, v in meta.items() if k not in keys}


def room_meta(
    meta: dict[str, Any], *, keys: Iterable[str] = ROOM_META_KEYS
) -> dict[str, Any]:
    """Only the fields of ``meta`` a room shows (:data:`ROOM_META_KEYS`).

    >>> room_meta({"id": "a", "source": {"host": "h"}, "from_pending": "p", "versions": [{"n": 1, "from_pending": "p"}]})
    {'id': 'a', 'versions': [{'n': 1}]}
    """
    keys = frozenset(keys)
    out = {k: v for k, v in meta.items() if k in keys}
    # a page may have come by a way that did not know it was to a room
    if is_tag_list(files := out.get("files")):
        out["files"] = [f for f in files if Path(f).name != META]
    if isinstance(sizes := out.get("sizes"), dict):
        out["sizes"] = {f: n for f, n in sizes.items() if Path(f).name != META}
    if isinstance(out.get("versions"), list):
        out["versions"] = [
            {k: v[k] for k in _ROOM_VERSION_KEYS if k in v}
            for v in out["versions"]
            if isinstance(v, dict)
        ]
    return out


class RoomStore(HidingStore):
    """The documents of ``store`` as an outside audience reads them (a room).

    Nothing in the bin: a binned document is absent, as in :class:`HidingStore`, so the
    owner withdraws a document from a room by binning it, and with it whatever was made from
    it (:func:`withdrawn_from`); a group left with no document to show is absent too (its
    title included). And only the fields in :data:`ROOM_META_KEYS`: every meta read through this store (one, a listing, a search,
    a group's) comes without the rest, so whatever an API builds from it cannot show or
    match them. Writes go to ``store`` unchanged. Reading may still settle a pending
    replacement the publisher left, as the owner's store does.
    """

    def __init__(self, store: DocStore, *, keys: Iterable[str] = ROOM_META_KEYS):
        """View ``store`` as a room sees it: nothing in the bin, and only the meta fields in ``keys``."""
        super().__init__(
            store,
            hide=lambda meta: bool(meta.get("in_trash") or self._withdrawn(meta)),
        )
        self.keys = frozenset(keys)
        self._listing = threading.local()

    def _reader(self) -> Callable[[str], dict[str, Any] | None]:
        """What reads the documents a text was made from: one for a whole listing."""
        return getattr(self._listing, "read", None) or meta_reader(self.whole)

    @contextmanager
    def _one_reader(self):
        """Many documents are looked at in here: what several ask about is read once."""
        before = getattr(self._listing, "read", None)
        self._listing.read = before or meta_reader(self.whole)
        try:
            yield
        finally:
            self._listing.read = before

    def _withdrawn(self, meta: dict[str, Any]) -> list[str]:
        return withdrawn_from(self.whole, meta, read=self._reader())

    def list(self, *, trash: bool = False) -> list[dict[str, Any]]:
        """The documents a room may see, reduced to the room's meta fields; a room has no bin, so ``trash=True`` is empty."""
        if trash:  # a room has no bin
            return []
        with self._one_reader():
            return [room_meta(m, keys=self.keys) for m in super().list()]

    def _without_hidden(self, groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
        with self._one_reader():
            return super()._without_hidden(groups)

    def meta(self, doc_id: str, *, settle: bool = True) -> dict[str, Any]:
        """The meta of ``doc_id`` reduced to the room's fields."""
        return room_meta(super().meta(doc_id, settle=settle), keys=self.keys)

    def _unlisted(self, doc_id: str) -> bool:
        """Also one that is not there or cannot be read: its id holds words of its title."""
        try:
            return self._hidden(self.whole.meta(doc_id, settle=False))
        except (AttributeError, KeyError, TypeError, ValueError):
            return True

    def group(self, gid: str) -> dict[str, Any]:
        """The group ``gid``; ``KeyError`` if none of its documents is visible."""
        g = super().group(gid)
        if not g["docs"]:
            raise KeyError(gid)
        return g

    def list_groups(self) -> list[dict[str, Any]]:
        """The groups with at least one visible document."""
        return [g for g in super().list_groups() if g["docs"]]


class GroupScopedStore(RoomStore):
    """What a read token for group ``gid`` may see: that group's documents, and no others.

    A room's view (nothing in the bin, no provenance) narrowed to the members of one group,
    minus whatever ``withheld(meta)`` is true of (documents tagged ``private`` or
    ``noindex``). Every other group is absent, its title included; so is a document that
    is not a member, whichever route asks. Membership is read from the group itself, at
    most once per ``ttl_s`` seconds, so a document added to or dropped from the group
    changes what the token reaches within that time.
    """

    def __init__(
        self,
        store: DocStore,
        gid: str,
        *,
        withheld: Callable[[dict[str, Any]], bool] = lambda meta: False,
        ttl_s: float = 2.0,
        clock: Callable[[], float] = None,
    ):
        """Scope the room view to the members of group ``gid``, less those for which ``withheld(meta)`` is true; membership is re-read at most every ``ttl_s`` seconds (``clock`` gives the time, for tests)."""
        import time

        self.gid, self._ttl, self._clock = gid, ttl_s, clock or time.monotonic
        self._members_at: tuple[float, frozenset[str]] | None = None
        self._read_at: tuple[float, Callable[[str], Any]] | None = None
        # a token opens no ``<id>@<n>``, and the title of one may be what was redacted
        super().__init__(store, keys=ROOM_META_KEYS - {"versions"})
        outer = self.hide
        self._withheld = withheld

        def hidden(meta: dict[str, Any]) -> bool:
            return (
                outer(meta)
                or meta["id"] not in self._members()
                or bool(withheld(meta))
                or self._derived_hidden(meta)
            )

        self.hide = hidden

    def _derived_hidden(self, meta: dict[str, Any]) -> bool:
        """A combined document or an overview carries the text of the documents it was made
        from, and of what those were made from: it is out of reach unless every one of them
        is in reach too (one made from itself, in a meta somebody wrote by hand, is not),
        and unless none of the texts it was made from was withheld when it was made."""
        members, seen = self._members(), set()
        todo = [i for i, _ in parents_of(meta)]
        while todo:
            parent = todo.pop()
            if parent in seen:
                continue
            seen.add(parent)
            if parent == meta.get("id") or parent not in members:
                return True
            pmeta = self._read(parent)
            if pmeta is None or pmeta.get("in_trash"):
                return True
            todo += [i for i, _ in parents_of(pmeta)]
        return any(map(self._withheld, made_from(self, meta, read=self._read)))

    def _reader(self) -> Callable[[str], dict[str, Any] | None]:
        """Reads a document something was made from at most once per ``ttl_s``."""
        now = self._clock()
        if self._read_at is None or now - self._read_at[0] > self._ttl:
            self._read_at = (now, meta_reader(self.whole))
        return self._read_at[1]

    def _read(self, ref: str) -> dict[str, Any] | None:
        return self._reader()(ref)

    def _members(self) -> frozenset[str]:
        now = self._clock()
        if self._members_at is None or now - self._members_at[0] > self._ttl:
            try:
                ids = frozenset(self.whole.group(self.gid)["docs"])
            except (KeyError, ValueError):
                ids = frozenset()
            self._members_at = (now, ids)
        return self._members_at[1]

    def group(self, gid: str) -> dict[str, Any]:
        """The group ``gid`` itself; ``KeyError`` for any other group."""
        if gid != self.gid:
            raise KeyError(gid)
        return super().group(gid)

    def list_groups(self) -> list[dict[str, Any]]:
        """Only the scoped group."""
        return [g for g in super().list_groups() if g["id"] == self.gid]
