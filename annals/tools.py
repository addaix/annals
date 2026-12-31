"""The operations, as plain functions: JSON-able arguments in, JSON-able dicts out.

This module is the single source of truth for what a annals can do. The CLI
(:mod:`annals.__main__`, via ``cw``), the MCP server (``py2mcp`` over string refs to these
names) and the shipped skill all describe the same functions, so there is nothing to keep
in parity. Nothing here prints or exits; the surfaces do that.
"""

from __future__ import annotations

from collections.abc import Callable, Container, Iterable, Iterator
from typing import Any, TextIO
import dataclasses
import json
import os
import hashlib
import socket
import time
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import replace as _with
from functools import partial
from pathlib import Path

from annals.catalog import owner_tags, with_owner_tags
from annals.config import (
    Settings,
    default_data_dir,
    link_target,
    load_settings,
    named_targets,
    room_targets,
    write_config,
)
from annals.docfilter import DocFilter, parse_meta
from annals.keys import (
    NAME,
    OPENING,
    PUBLISHING,
    TITLE,
    File,
    KeysFound,
    Look,
    files_in,
    files_in_docs,
    holds_key,
    is_past,
    listed,
    look,
    refuse_title,
    PUBLISHING,
    ROOM_OPENS,
    safe_name,
    words_of,
)
from annals.store import (
    _marks_in,
    _owner_withheld,
    archived_history,
    entry_closed_by,
    DOCS,
    CLOSED_BY,
    COPIED,
    DFLT_EXCLUDE,
    META,
    ROOM,
    TRASH,
    UNTITLED,
    SIDECAR_MEDIA_KINDS,
    VERSION_SEP,
    UNKNOWN_PARENT,
    VERSIONS,
    FOLDER,
    DocStore,
    check_artifact_url,
    check_id,
    carried_by,
    clean_title,
    visible_text,
    folder_summary,
    is_sidecar_of,
    kind_of,
    made_of,
    mark_of,
    meta_reader,
    mk_id,
    is_record,
    parents_of,
    sources_of,
    split_version,
    withdrawn_from,
    without_provenance,
)
from annals.sessions import session_url_from_env
from annals.tags import WITHHOLD_TAGS, is_tag_list, reads_as, split_tags
from annals.target import SshTarget, check_rel, parse_target

_dispatch_funcs: list[
    Any
] = []  # filled at the bottom; the SSOT list every surface reads


#: what ``-`` reads, from the surface that offers it (:func:`dash_reads`)
_DASH: ContextVar[TextIO | None] = ContextVar("annals_dash", default=None)


@contextmanager
def dash_reads(stream: TextIO) -> Iterator[None]:
    """Within it, a ``-`` given to an operation (a page's text, a password) reads ``stream``.

    The surface says so, as the command line does of its standard input. An operation takes
    nothing for granted: another surface may be speaking on that stream (the MCP server).

    >>> import io
    >>> with dash_reads(io.StringIO("# Log")):
    ...     _standard_input().read()
    '# Log'
    """
    token = _DASH.set(stream)
    try:
        yield
    finally:
        _DASH.reset(token)


def _standard_input() -> TextIO:
    if (stream := _DASH.get()) is None:
        raise ValueError(
            "'-' reads the standard input of the command line, and there is none here: "
            "give the path of a file, or the password itself "
            "(from Python, annals.tools.dash_reads says what '-' reads)"
        )
    return stream


def _store(settings: Settings) -> DocStore:
    return DocStore(parse_target(settings.target), settle=not settings.outbox)


def _load_there(**where) -> Settings:
    """:func:`load_settings` for a command that changes what is there: a room is one by
    whatever name or path it is reached, and says so in its own data once written to."""
    settings = load_settings(**where)
    if settings.room or settings.outbox:
        return settings
    if any(_same_place(settings.target, r) for r in room_targets()):
        return _with(settings, room=True)
    return _with(settings, room=_store(settings).is_room)


def _only_marked(settings: Settings) -> str:
    """What to say when only the place itself says that it is a room; else nothing."""
    rooms = room_targets() if settings.room else []
    if not settings.room or any(_same_place(settings.target, r) for r in rooms):
        return ""
    return (
        f"{settings.target} says of itself that it is a room (its {ROOM}), so nothing "
        "written there says where it came from. If it is not one, remove that file"
    )


def _writable(settings: Settings) -> DocStore:
    """:func:`_store`, for what changes it: a room is marked as one in its own data."""
    store = _store(settings)
    if settings.room and not settings.outbox:
        store.mark_room()
    return store


def _doc_url(settings: Settings, doc_id: str) -> str:
    return f"{settings.base_url}/d/{doc_id}"


def _group_url(settings: Settings, gid: str) -> str:
    return f"{settings.base_url}/g/{gid}"


def _default_source() -> dict[str, Any]:
    src = {"host": socket.gethostname(), "cwd": os.getcwd()}
    for key in ("ANNALS_SESSION", "CROWSNEST_SESSION", "CLAUDE_SESSION_NAME"):
        if os.environ.get(key):
            src["session"] = os.environ[key]
            break
    with suppress(ValueError):  # a bridge id that makes no valid link is left out
        if url := session_url_from_env():
            src["session_url"] = check_artifact_url(url)
    return src


def _document_meta(store: DocStore, ref: str) -> dict[str, Any]:
    """The meta of the document ``ref`` names (id or link); a group or a missing id is a plain error."""
    kind, name = _parse_ref(ref)
    if kind == "group":
        raise ValueError("this names a group, not a document")
    try:
        return store.meta(name)
    except (KeyError, ValueError):
        raise ValueError(f"no such document: {name}") from None


def _checked_output(output: str | None) -> Path | None:
    """``output`` as a path (``~`` expanded), refused before any work if it cannot be written."""
    if not output:
        return None
    dest = Path(output).expanduser()
    if dest.is_dir() or not dest.parent.is_dir():
        raise ValueError(
            f"cannot write {output}: it is a folder, or its folder does not exist"
        )
    return dest


def _file_opener(store: DocStore, scratch: Path):
    """``(doc_id, rel) -> Path`` of a document's file: in place for a local store (refusing a link out of the document's folder, as the page's raw route does), else the document is fetched once into ``scratch``."""
    fetched: dict[str, Path] = {}

    def open_path(doc_id: str, rel: str) -> Path:
        check_rel(rel)
        doc_rel = store.doc_rel(doc_id)
        doc_dir = store.target.local_path(doc_rel)
        if (
            doc_dir is not None
        ):  # a local store: in place, but never out of the document's folder
            here = store.target.local_path(f"{doc_rel}/{rel}")
            if here is None or not here.is_relative_to(doc_dir) or not here.is_file():
                raise FileNotFoundError(f"{rel}: not a file of this document")
            return here
        if doc_id not in fetched:
            dst = scratch / doc_id
            store.target.get_tree(doc_rel, dst)
            fetched[doc_id] = dst
        return fetched[doc_id] / rel

    return open_path


def _resolve_selection(
    store: DocStore, ref: str, *, also=None
) -> tuple[str, list[dict[str, Any]]]:
    """A title and the meta of what ``ref`` names: a group's documents, or a document (``also``: more documents).

    ``ref`` is a group's or a document's id or link; a bare id may be either. Raises a
    ``KeyError``/``ValueError`` for what does not exist, in words of "no such document or group".
    """
    kind, name = _parse_ref(ref)
    try:
        if kind == "doc":
            raise KeyError(name)  # named as a document: no group to look for
        g, metas = store.group_docs(name)
        title = g.get("title") or g["id"]
    except (KeyError, ValueError):
        if kind == "group":
            raise ValueError(f"no such group: {name}") from None
        try:
            meta = store.meta(name)  # a bare id may be a document's
        except (KeyError, ValueError):
            raise ValueError(f"no such document or group: {name}") from None
        title, metas = meta.get("title") or meta["id"], [meta]
    if also:
        if kind == "group":
            raise ValueError("--also adds documents to a document, not to a group")
        extra = [store.meta(_parse_ref(i)[1]) for i in _as_list(also)]
        metas = list({m["id"]: m for m in [*metas, *extra]}.values())
        title = f"{len(metas)} documents"
    return title, metas


def _as_list(x) -> list[str]:
    items = [x] if isinstance(x, str) else list(x)
    if not items:
        raise ValueError("nothing given: pass at least one path or id")
    return items


#: the suffixes whose text the link check reads (prose an author writes by hand)
LINK_CHECKED_SUFFIXES = frozenset({".md", ".markdown", ".txt"})


def _link_warning(label: str, text: str) -> str | None:
    """The unlinked-mention warning for one document's text, prefixed with its ``label``."""
    from annals.linkcheck import unlinked_warning

    w = unlinked_warning(text)
    return f"{label}: {w}" if w else None


def _with_path(source: dict[str, Any], path: Path) -> dict[str, Any]:
    """``source`` with ``path``: where this document was read, absolute and as named (a
    relative path is taken from the folder as the shell names it, symlinks kept, since a link
    beside it names it so), a folder ending with ``/``; and ``real``, the same with symlinks
    resolved, when that differs. A path that does not exist, or whose ``..`` would cross a
    symlink to somewhere else, is recorded by its resolved name alone. A relative link to it
    from another document is followed either way (:func:`annals.linkcheck.path_links`)."""
    p = Path(path).expanduser()
    joined = p if p.is_absolute() else _shell_cwd() / p
    real = Path(os.path.realpath(joined))
    named = Path(os.path.normpath(joined))
    try:  # normpath drops "sub/.." without looking: across a symlink that names another file
        same = os.path.samefile(named, real)
    except OSError:
        same = False
    if not same:
        named = real
    end = "/" if named.is_dir() else ""
    out = {**source, "path": named.as_posix() + end}
    if real != named:
        out["real"] = real.as_posix() + end
    return out


def _shell_cwd() -> Path:
    """The working folder as the shell names it (``$PWD``, symlinks kept) when that is where
    the process is, else :func:`os.getcwd` (which resolves them)."""
    cwd, pwd = os.getcwd(), os.environ.get("PWD", "")
    try:
        if os.path.isabs(pwd) and os.path.samefile(pwd, cwd):
            return Path(pwd)
    except OSError:
        pass
    return Path(cwd)


def _relative_link_warnings(
    published: list[tuple[str, dict[str, Any]]],
    *,
    grouped: bool,
    store: DocStore | None = None,
) -> list[str]:
    """Warnings for relative links in the published markdown that will lead nowhere.

    Files published in one call become one document each, so a link from one to another
    opens it through a group they share, or because a document was published from the very
    file the link names (looked up in ``store``, once for the whole call, from the text
    read here; the page resolves both). A link to a file published nowhere leads nowhere
    at all (:func:`annals.linkcheck.unresolved_links`).
    """
    from annals.linkcheck import link_paths, unresolved_links
    from annals.store import source_dirs

    names = {Path(p).name for p, _ in published if p != "-"}
    units = []  # (path, meta, text, {target: absolute path} of its unresolved links)
    for p, meta in published:
        if p == "-" or meta.get("kind") != "md" or not meta.get("main"):
            continue
        try:
            text = Path(p).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        folders = source_dirs(meta)
        wanted = (
            link_paths({meta["main"]: text}, folders=folders, own=meta.get("files", []))
            if folders
            else {}
        )
        units.append((p, meta, text, wanted))
    found: dict[str, Any] = {}
    paths = {a for *_, wanted in units for ps in wanted.values() for a in ps}
    if paths and store is not None:  # one listing for the whole call
        host = next(iter(units))[1].get("source", {}).get("host", "")
        try:
            found = store.published_from(host, paths)
        except (KeyError, OSError, RuntimeError, ValueError):
            found = {}  # an unreadable store: the warnings stand as they are
    out = []
    for p, meta, text, wanted in units:
        # where the file is, and where it really is when it is a link (as link_paths reads)
        homes = tuple(dict.fromkeys((Path(p).parent, Path(p).resolve().parent)))
        problems = unresolved_links(
            text,
            rel=meta["main"],
            files=meta.get("files", []),
            siblings=names - {Path(p).name},
            grouped=grouped,
            elsewhere={t for t, ps in wanted.items() if any(a in found for a in ps)},
            # [x](sub), #233; os.path.isdir: a name too long (or with a NUL) is no folder
            is_dir=lambda target, homes=homes: any(
                os.path.isdir(h / target) for h in homes
            ),
        )
        if problems:
            out.append(
                f"{safe_name(Path(p).name)}: {len(problems)} relative link"
                f"{'' if len(problems) == 1 else 's'} the page cannot follow: "
                + "; ".join(map(safe_name, problems[:MAX_LINK_PROBLEMS]))
                + ("; and more" if len(problems) > MAX_LINK_PROBLEMS else "")
            )
    return out


def _with_sidecars(paths: list[str]) -> list[list[str]]:
    """The paths as documents: an audio or video file takes its timed text along.

    ``talk.mp3 talk.vtt talk.chapters.vtt notes.md`` is two documents, the audio (with its
    transcript and chapters, which its page plays with it) and the notes.

    >>> _with_sidecars(["a/talk.mp3", "a/talk.vtt", "notes.md", "a/talk.chapters.vtt"])
    [['a/talk.mp3', 'a/talk.vtt', 'a/talk.chapters.vtt'], ['notes.md']]
    """
    media = [p for p in paths if p != "-" and kind_of(p) in SIDECAR_MEDIA_KINDS]
    claimed: dict[str, list[str]] = {m: [] for m in media}
    taken: set[str] = set()
    for q in paths:  # first, which files are whose timed text, wherever they are listed
        owner = next(
            (
                m
                for m in media
                if q != m and q != "-" and is_sidecar_of(str(Path(q)), str(Path(m)))
            ),
            None,
        )
        if owner is not None and q not in taken:
            claimed[owner].append(q)
            taken.add(q)
    return [[p, *claimed.get(p, [])] for p in paths if p not in taken]


def _link_warning_for_file(path: Path) -> str | None:
    """The unlinked-mention warning for a markdown or text file; None for anything else."""
    if path.suffix.lower() not in LINK_CHECKED_SUFFIXES or not path.is_file():
        return None
    try:
        return _link_warning(safe_name(path.name), path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None


def _glance_warning(label: str, text: str) -> str | None:
    """The glance warning for one markdown text, prefixed with its ``label``."""
    from annals.glance import glance_warning

    w = glance_warning(text)
    return f"{label}: {w}" if w else None


def _glance_warning_for_file(path: Path, meta: dict[str, Any]) -> str | None:
    """The glance warning for a published markdown page (a folder's: its main file)."""
    if meta.get("kind") != "md" or not meta.get("main"):
        return None
    page = path / meta["main"] if path.is_dir() else path
    try:
        return _glance_warning(safe_name(page.name), page.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return None


def _beside_warning_for_file(path: Path, meta: dict[str, Any]) -> str | None:
    """What Chrome will refuse of a published html page (a folder's: its main file)."""
    from annals.beside import beside_warning

    if meta.get("kind") != "html" or not meta.get("main"):
        return None
    page = path / meta["main"] if path.is_dir() else path
    try:
        text = page.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    w = beside_warning(text, meta.get("files", []), page=meta["main"])
    return f"{safe_name(page.name)}: {w}" if w else None


@contextmanager
def _upsert_lock(store: DocStore, key: str, value: str, *, wait: float = 60):
    """Serialise upserts of one ``key=value`` on a store (a lock beside the documents)."""
    base = "upsert-" + hashlib.sha1(f"{key}={value}".encode()).hexdigest()[:16]
    deadline = time.monotonic() + wait
    while (lock := store._lock(DOCS, base, ttl=UPSERT_LOCK_TTL_S)) is None:
        if time.monotonic() > deadline:
            raise RuntimeError(f"another upsert of {key}={value} is running; try again")
        time.sleep(0.2)
    try:
        yield
    finally:
        store._unlock(lock)


#: how many unfollowable relative links one warning names
MAX_LINK_PROBLEMS = 5

#: how long a crashed upsert's lock is honoured before it is recovered
UPSERT_LOCK_TTL_S = 120


#: why a key matters there, as :class:`annals.keys.KeysFound` says it (and ``ROOM_OPENS``)
LINK_OPENS = "a share link that is live opens it to others"
OUTBOX_OPENS = (
    "a share link may open it to others where this goes, which is not seen here"
)


def _told(path: str) -> str:
    """``path`` as a message can say it: on one line, no key in it, whatever its bytes are."""
    return safe_name(visible_text(path.encode("utf-8", "replace").decode("utf-8")))


def _named_meta_warning(files: list[str], *, room: bool, of: str = "") -> str | None:
    """What to say of a page's own files named ``meta.json`` that are not shown."""
    if not files:
        return None
    for_the_room = [f for f in files if room and Path(f).name == META]
    records = [f for f in files if f not in for_the_room]
    said = [
        f"{listed(map(_told, named))}, since {why}"
        for named, why in (
            (for_the_room, f"a room shows no file named {META}"),
            (
                records,
                "it reads like the record annals keeps of a document, or is no valid json",
            ),
        )
        if named
    ]
    return (
        f"left out{of and f' of {of}'}: {'; '.join(said)}. "
        "A page that reads it finds it only under another name"
    )


def _key_warnings(
    published: list[tuple[str, dict[str, Any]]],
    looks: list[list[tuple[Look, str]]],
    renamed: list[bool],
) -> list[str]:
    """What to say of what looked like a key in what was just published. A doubtful one, and
    a file that is no text, count only where others can read it. ``renamed``: whether its
    title, or a tag, was left out."""
    said = []
    for (path, _), found, left_out in zip(published, looks, renamed):
        name = "stdin" if path == "-" else safe_name(Path(path).name)
        for seen, opened_by in found:
            if keys := [k for k in seen.keys if opened_by or k.likely]:
                said.append(
                    f"{name}: looks like it holds a key or a token: {listed(keys)}"
                    + (f"; {opened_by}" if opened_by else "")
                )
            if unread := _unread(seen, opened_by):
                said.append(f"{name}: {unread}")
        if left_out and any(seen.keys for seen, _ in found):
            said.append(f"{name}: its title and its tags go without it")
    return said


def _key_before(room: DocStore, doc_id: str) -> str | None:
    """What to say of a key in the version of ``doc_id`` that was just replaced, which the
    readers of the ``room`` can still open. The page is there by now, whatever happens here."""
    try:
        now = room.meta(doc_id)
        if now.get("in_trash") or not (past := now.get("versions")):
            return None
        ref = f"{doc_id}{VERSION_SEP}{max(v['n'] for v in past)}"
        old = room.meta(ref)
        files = files_in_docs(room, {ref: old["files"]})
        seen = look([_words_of(old, ref), *files], within=PUBLISHING)
    except Exception:  # noqa: BLE001 (a record may be odd in any way)
        return "the version before could not be looked at for keys and tokens"
    if not seen.keys:
        return f"the version before: {seen.cut_short}" if seen.cut_short else None
    return (
        f"the version before looks like it holds a key or a token: {listed(seen.keys)}; the "
        f"room's readers can still open it, as {ref}. Replace the key; to take the page "
        f"away with all its versions, trash {doc_id} in the same place"
        + (f". Also {seen.cut_short}" if seen.cut_short else "")
    )


def _unread(seen: Look, opened_by: str) -> str | None:
    """What to say of what was not looked at: all of it only where others read it for sure."""
    return seen.unread if opened_by in (ROOM_OPENS, LINK_OPENS) else seen.cut_short


#: who else reads a page at once: why (see :data:`ROOM_OPENS`) and which files, ``None`` for
#: all of them; or ``None`` for nobody
Readers = tuple[str, "set[str] | None"] | None


def _readers_there(settings: Settings) -> Callable[[str], Readers]:
    """Who else reads a document as soon as it is put there under an id."""
    links: dict[str, set[str]] | None = None
    shared: set[str] | None = None  # by any link, read in one go: a host may be far

    def readers(doc_id: str) -> Readers:
        nonlocal links, shared
        if settings.room:
            return ROOM_OPENS, None
        if settings.outbox:
            return OUTBOX_OPENS, None
        if shared is None:
            from annals.share import SHARES

            records = _store(settings).target.read_metas(SHARES, pattern="*.json")
            scopes = [r.get("docs") for r in records if isinstance(r, dict)]
            shared = {i for docs in scopes if isinstance(docs, dict) for i in docs}
        if doc_id not in shared:
            return None
        if links is None:
            links = {}
            for link in _shares(settings).list():
                for i, files in link["docs"].items():
                    links.setdefault(i, set()).update(files or ())
        return (LINK_OPENS, links[doc_id]) if doc_id in links else None

    return readers


def publish(
    paths: list[str],
    *,
    title: str | None = None,
    tags: str = "",
    group: str | None = None,
    add_to: str | None = None,
    session: str | None = None,
    session_url: str | None = None,
    all_files: bool = False,
    target: str | None = None,
    base_url: str | None = None,
    to: str | None = None,
    replace: str | None = None,
    artifact: str | None = None,
    no_link_check: bool = False,
    no_pdf: bool = False,
    meta: list[str] | None = None,
    upsert: str | None = None,
    drop_tags: str = "",
    allow_keys: bool = False,
) -> dict[str, Any]:
    """Publish one document and print its link; several paths become several documents.

    An audio or video file takes its timed text along as one document: ``talk.mp3
    talk.vtt talk.chapters.vtt`` (or ``talk.cues.json``) is one audio document whose page
    shows the transcript and chapters (``annals.store.SIDECAR_SUFFIXES``).

    ``paths``: files of any kind (markdown, html, images, video, audio, pdf, text), a
    directory (one document: an ``index.html`` or single page with its assets, else a
    gallery of everything in it), or ``-`` for stdin (markdown; on the command
    line only). ``tags`` is comma separated. ``group``
    names a group to create from the published documents; the reply then carries
    ``group_url`` too. ``add_to`` appends them to an existing group instead (its id, as
    printed in a group link), so a second batch lands under the link the owner already has. ``session`` records who published (the source shown on the page), and ``session_url``
    the claude.ai link that opens that session; by default the link of the Claude Code session
    this runs in (``CLAUDE_CODE_BRIDGE_SESSION_ID``), ``none`` for no link. The document's page
    shows each session that made it, linked, under its title; a share or a room never does
    (:mod:`annals.sessions`). A directory skips
    hidden files and caches (``.*``, ``__pycache__``, ``*.pyc``) unless ``all_files``.
    ``to`` publishes to a named target of the config file (``[targets.NAME]``, see
    ``annals configure --to``) instead of the default one. ``replace`` (a document's link or
    id) publishes ONE path as a new version of that document: the link stays the same, the
    page shows the new version and offers the earlier ones. That is how a living page (a
    guide, a status page) keeps one link. A new version given no ``tags`` keeps the last
    one's; given some, it still keeps ``private`` and ``noindex``: to lift one, name it in
    ``drop_tags`` (comma separated). ``artifact`` (a claude.ai artifact link) is the
    interactive version of the page: the document's page shows an "Open the interactive
    version" button. Publish the Artifact first, then the same page here with its link.
    A markdown or text document that mentions an issue or a Slack/email/chat message
    without linking to it gets a warning on stderr (:mod:`annals.linkcheck`); it is
    published either way. ``no_link_check`` turns that check off. A long
    markdown page with no picture, nothing folded and few links gets one too
    (:mod:`annals.glance`), unless it holds ``<!-- glance: off: why -->``. A page that looks
    like it holds a key or a token gets one that says where, and never what
    (:mod:`annals.keys`; needs the ``scan`` extra), and none in its title or its id. What
    opens it to others at once is refused unless ``allow_keys``: a room, or a new version
    (``replace``, ``upsert``) of a page that a live share link opens, or may open where an
    outbox goes.

    An html page gets its own Download PDF button, inside the page, so it survives "open
    full page", raw links and shares, and ``<stem>.pdf`` printed beside it (headless
    Chromium, the ``pdf`` extra; without it the button opens the print dialog). A page that
    already has its PDF says so with ``<link rel="alternate" type="application/pdf"
    href="...">``; one with its own button marks it ``data-annals-pdf``; ``no_pdf`` (or
    ``data-annals-pdf="off"`` on ``<html>``/``<body>``) leaves the page as it is
    (:mod:`annals.pagepdf`).

    ``meta`` (``--meta key=value``, one flag per pair: ``--meta corpus=x --meta issue=3``) records what the document belongs to, next
    to ``host``, ``cwd`` and ``session`` in its ``source``: by convention ``corpus`` (the
    repository or body of work), ``repo``, ``issue`` (the issue it answers), ``item`` (a
    desk item) and ``kind`` (report, brief, overview, render); other keys are kept as given.
    ``ls --session/--meta`` finds them again. The CLI's ``--json`` prints the result below
    (``id``, ``title``, ``url``, and with a group ``group_id`` and ``group_url``; several
    paths give ``docs``) as JSON and nothing else on stdout; that shape is a contract
    (``misc/docs/design.md``).

    ``upsert`` (``--upsert key=value``) makes the call idempotent for a living document
    keyed by a meta value: it publishes ONE path as a new version of the newest live
    document whose ``source.<key>`` equals the value (as ``replace`` would), or creates
    one with that ``key=value`` in its ``source`` when there is none. The reply then says
    ``"created": true`` or ``false``, and ``group`` / ``add_to`` apply only when the
    document is new. It takes the place of ``replace``; not together.
    """
    settings = _load_there(target=target, base_url=base_url, to=to)
    if artifact is not None:
        artifact = check_artifact_url(artifact)
        if len(_with_sidecars(_as_list(paths))) > 1:
            raise ValueError("--artifact takes one path: the page it is the version of")
    store = _store(settings)
    if group and add_to:
        raise ValueError(
            "pass --group (a new group) or --add-to (an existing one), not both"
        )
    if group:  # refused before anything is published: a retry must not publish twice
        group = clean_title(group)
        if settings.room and not allow_keys:
            if (seen := look([words_of(group)])).keys:
                raise KeysFound(seen, opened_by=ROOM_OPENS)
    if add_to:
        try:
            store.group(add_to)
        except (KeyError, ValueError):
            raise ValueError(f"no such group: {add_to}")
    tag_list = [t for t in tags.split(",") if t.strip()]
    dropped = _split(drop_tags)
    if dropped and not (replace or upsert):
        raise ValueError("--drop-tags is about a new version: use it with --replace")
    source = _default_source()
    source.update(parse_meta(meta))
    if upsert is not None:
        if replace:
            raise ValueError("--upsert and --replace both pick the document to replace")
        if (
            settings.room or settings.outbox
        ):  # nothing readable to look the document up in
            raise ValueError(
                "--upsert looks the document up in the store it publishes to, which a room "
                "or an outbox does not let it read: use --replace with the document's id"
            )
        try:
            ((upsert_key, upsert_value),) = parse_meta(upsert).items()  # one key=value
        except ValueError as e:
            raise ValueError(str(e).replace("--meta", "--upsert", 1))
        if source.get(upsert_key, upsert_value) != upsert_value:
            raise ValueError(
                f"--upsert {upsert_key}=... and --meta {upsert_key}=... disagree"
            )
        source[upsert_key] = upsert_value
    if session:
        source["session"] = session
    if session_url == "none":
        source.pop("session_url", None)
    elif session_url:
        source["session_url"] = check_artifact_url(session_url)
    if settings.room:  # an outside audience reads it: where it came from stays here
        source, artifact = {}, None
        from annals.share import PRIVATE_TAG

        if said := [t for t in split_tags(tag_list) if reads_as(PRIVATE_TAG, t)]:
            raise ValueError(
                f"refused: a document tagged '{said[0]}' does not go to a room, "
                "which shows what it holds to people outside. Publish it without that tag."
            )
        store = _writable(settings)
    docs = []
    looks: list[list[tuple[Look, str]]] = []  # of each document, and who else reads it
    renamed: list[bool] = []  # whether its title, or a tag, was left out

    def look_for_keys(path: str, folder: Path, meta: dict[str, Any]) -> None:
        name = "" if path == "-" else Path(path).name
        in_name = look([File(name, 0, bytes)]).keys
        words = look([words_of(meta["title"], meta["tags"])]) + Look(in_name)
        tags, untitled = (
            meta["tags"],
            meta["title"] == UNTITLED and any(k.likely for k in in_name),
        )
        if holds_key(meta["title"]):
            untitled = True
            meta["title"] = UNTITLED
            if not replace_id:
                meta["id"] = mk_id(UNTITLED)
        meta["tags"] = [t for t in meta["tags"] if not holds_key(t)]
        renamed.append(untitled or tags != meta["tags"])
        files = list(files_in(folder))
        opens_at_once = settings.room or (replace_id and settings.outbox)
        seen = words + look(files, within=OPENING if opens_at_once else PUBLISHING)
        reads = None
        if settings.room or (replace_id and (seen.keys or seen.unread)):
            reads = _readers_there(settings)(replace_id or meta["id"])
        if reads is None:
            looks.append([(seen, "")])
            return
        opened_by, opens = reads
        if opens is None:
            shown, rest = seen, Look()
        else:
            shown = words + look(f for f in files if f.name in opens)
            rest = look(f for f in files if f.name not in opens)
        if shown.keys and not allow_keys:
            raise KeysFound(shown, opened_by=opened_by)
        looks.append([(shown, opened_by), (rest, "")])

    class _Looked(Exception):
        """Ends a publish once its page was looked at: nothing of it is written."""

    def look_first(path: str, folder: Path, meta: dict[str, Any]) -> None:
        look_for_keys(path, folder, meta)
        raise _Looked

    def look_at_all() -> None:
        """Several pages go to a room together or not at all, as far as keys go: each is
        looked at before the first is there, and once more as it goes, since it may have
        changed. (Standard input is read once, as it goes.)"""
        for p, *sidecars in units:
            if p == "-":
                continue
            try:
                store.publish(
                    *(Path(q) for q in (p, *sidecars)),
                    tags=tag_list,
                    pdf=False,
                    exclude=left_out,
                    check=partial(look_first, p),
                )
            except _Looked:
                pass
        looks.clear()
        renamed.clear()

    link_warnings = []
    glance_warnings = []
    beside_warnings: list[str | None] = []
    left_warnings: list[str | None] = []
    published: list[tuple[str, dict[str, Any]]] = []  # (path, meta) of each unit
    units = _with_sidecars(_as_list(paths))
    if ["-"] in units:
        _standard_input()  # refused before anything is published
    replace_id = None
    created = True
    left_out = (
        *(() if all_files else DFLT_EXCLUDE),
        *((META,) if settings.room else ()),  # an outbox of one too
    )
    if upsert is not None:
        if len(units) > 1:
            raise ValueError("--upsert takes one path: the new version of one document")
    if replace:
        if len(units) > 1:
            raise ValueError(
                "--replace takes one path: the new version of one document"
            )
        kind, replace_id = _parse_ref(replace)
        if kind == "group":
            raise ValueError("--replace names a document, not a group")

    def publish_units() -> None:
        for p, *sidecars in units:
            if p == "-":
                text = _standard_input().read()
                if not no_link_check:
                    link_warnings.append(_link_warning("stdin", text))
                meta = store.publish(
                    title=title,
                    tags=tag_list,
                    source=source,
                    text=text,
                    replace=replace_id,
                    drop_tags=dropped if replace_id else (),
                    artifact=artifact,
                    pdf=not no_pdf,
                    check=partial(look_for_keys, p),
                )
                glance_warnings.append(_glance_warning("stdin", text))
            else:
                if not no_link_check:
                    link_warnings.append(_link_warning_for_file(Path(p)))
                meta = store.publish(
                    Path(p),
                    *(Path(q) for q in sidecars),
                    title=title if len(units) == 1 else None,
                    tags=tag_list,
                    source=_with_path(source, Path(p)) if source else source,
                    replace=replace_id,
                    drop_tags=dropped if replace_id else (),
                    artifact=artifact,
                    pdf=not no_pdf,
                    check=partial(look_for_keys, p),
                    exclude=left_out,
                )
                glance_warnings.append(_glance_warning_for_file(Path(p), meta))
                beside_warnings.append(_beside_warning_for_file(Path(p), meta))
            docs.append(
                {
                    "id": meta["id"],
                    "title": meta["title"],
                    "url": _doc_url(settings, meta["id"]),
                }
            )
            published.append((p, meta))
            left_warnings.append(
                _named_meta_warning(
                    meta.get("left_out", []),
                    room=settings.room,
                    of=meta["id"] if len(units) > 1 else "",
                )
            )

    def publish_units_or_say() -> None:
        if settings.room and not allow_keys and len(units) > 1:
            look_at_all()
        try:
            publish_units()
        except KeysFound as e:
            if docs:
                e.args = (
                    f"{e} Published before it: {', '.join(d['url'] for d in docs)}.",
                )
            raise

    if (
        upsert is not None
    ):  # the lookup and the publish are one step: no twin from a race
        with _upsert_lock(store, upsert_key, upsert_value):
            found = DocFilter.of(meta=[upsert]).apply(store.list())  # newest first
            if found:  # a pending replacement stands for the document it replaces
                replace_id = found[0].get("replaces") or found[0]["id"]
                created = False
            publish_units_or_say()
    else:
        publish_units_or_say()
    result: dict[str, Any] = docs[0] if len(docs) == 1 else {"docs": docs}
    before = (
        _key_before(store, replace_id)
        if replace_id and settings.room and not settings.outbox
        else None
    )
    if upsert is not None:
        result["created"] = created
    if not no_link_check:
        link_warnings.extend(
            _relative_link_warnings(
                published,
                grouped=bool(group or add_to or not created),
                # an outbox is emptied by the machine that pulls it: nothing to look up there
                store=None if settings.outbox else store,
            )
        )
    key_warnings = [*_key_warnings(published, looks, renamed), before]
    said = [*key_warnings, *left_warnings, *beside_warnings, *link_warnings, *glance_warnings]  # fmt: skip
    warnings = [w for w in said if w]
    if not settings.configured:
        warnings.insert(
            0,
            (
                f"no annals config: published to the local {settings.target} and linked to a local "
                f"server. To publish where the owner reads, run `annals configure --target "
                f"host:/path --base-url https://.../annals` (see `annals configure`)."
            ),
        )
    if marked := _only_marked(settings):
        warnings.append(marked)
    if warnings:
        result["warning"] = "\nannals: warning: ".join(warnings)
    if group and not created:
        group = None  # an upserted existing document is already placed; --add-to is idempotent
    if group or add_to:
        ids = [d["id"] for d in docs]
        try:
            g = (
                store.add_to_group(add_to, ids)
                if add_to
                else store.make_group(group, ids)
            )
        except (
            RuntimeError
        ) as e:  # the group is busy: the documents are published, say which
            note = f"published {', '.join(ids)} but not grouped ({e})"
            result["warning"] = (
                result["warning"] + "\nannals: warning: " if "warning" in result else ""
            ) + note
            return result
        result["group_id"] = g["id"]
        result["group_url"] = _group_url(settings, g["id"])
        result["url"] = result["group_url"] if len(docs) > 1 else result["url"]
    return result


def ls(
    q: str = "",
    *,
    trash: bool = False,
    limit: int = 50,
    target: str | None = None,
    base_url: str | None = None,
    to: str | None = None,
    since: str | None = None,
    session: str | None = None,
    tag: str | None = None,
    meta: list[str] | None = None,
) -> dict[str, Any]:
    """List documents (newest first), optionally filtered by words or showing the bin.

    ``to`` lists a named target instead of the default one. The rest are exact filters,
    all of which must hold, for tools that poll: ``since`` (an ISO date or time, or an age
    like ``6h`` or ``2d``: published or replaced at or after it), ``session`` (the publishing session's
    name, whole, case-sensitive), ``tag`` (one tag, whole: the owner's own tags, set by ``annals tag``, win over the publisher's) and ``meta`` (``key=value``,
    several allowed, against the document's ``source``: ``corpus=annals``). A row is
    ``{id, title, kind, tags, created, updated, source, url}``; with ``--json`` that is the contract
    (``misc/docs/design.md``), and ``total`` counts the matches before ``limit``.
    """
    settings = load_settings(target=target, base_url=base_url, to=to)
    store = _store(settings)
    wanted = DocFilter.of(since=since, session=session, tag=tag, meta=meta)
    docs = wanted.apply(
        with_owner_tags(
            store.search(q, trash=trash) if q else store.list(trash=trash),
            owner_tags(store),
        )
    )
    return {
        "docs": [
            {
                "id": m["id"],
                "title": m["title"],
                "kind": m["kind"],
                "tags": m.get("tags", []),
                "created": m.get("created"),
                "updated": m.get("updated"),
                "source": m.get("source", {}),
                "url": _doc_url(settings, m["id"]),
            }
            for m in docs[:limit]
        ],
        "total": len(docs),
    }


def show(
    doc_id: str,
    *,
    file: str | None = None,
    output: str | None = None,
    target: str | None = None,
    base_url: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """A document's metadata, link, the groups it is in, and the annals links in its text.

    ``doc_id`` may be the document's link, on any annals this machine is configured for: the
    link finds its own place (``to`` names one explicitly). A group's link gives the group
    and its documents' links. ``links`` are the links to other annals documents and groups
    found in the document's text files, on any annals this machine can read: follow them
    with ``annals show`` or ``annals aggregate``. To read the text, use ``annals aggregate <link>``.
    ``answers``, when the page sent any back, says how many and when the last one came:
    ``annals answers <link>`` reads them.

    ``file`` (one of the listed ``files``, such as the ``<stem>.pdf`` annals printed for an
    html page) with ``output`` (a path) saves that file, read-only, as the owner: nothing
    is shared, no link is made.
    """
    if (reader := _remote_reader(doc_id, target=target, to=to)) is not None:
        from annals import remote

        dest = _checked_output(output)
        return remote.show(reader, doc_id, file=file, output=dest and str(dest))
    settings = _read_settings(doc_id, target=target, to=to, base_url=base_url)
    store = _store(settings)
    kind, ref = _parse_ref(doc_id)
    if file is not None:
        return _save_file(store, ref, file, output)
    if kind == "group":  # a group's link: the group, with its documents' links
        g = store.group(ref)
        return {
            **g,
            "url": _group_url(settings, g["id"]),
            "doc_urls": [_doc_url(settings, i) for i in g["docs"]],
        }
    meta = with_owner_tags([store.meta(ref)], owner_tags(store))[0]
    meta["url"] = _doc_url(settings, ref)
    meta["groups"] = [  # a version is in the groups its document is in
        {**g, "url": _group_url(settings, g["id"])}
        for g in store.groups_of(meta.get("version_of") or ref)
    ]
    meta["links"] = [u for u in _annals_links(store, meta) if u != meta["url"]]
    if sent := _answers_of(store, meta):
        meta["answers"] = {"total": len(sent), "last": sent[0]["at"]}
    return meta


def _answers_of(store: DocStore, meta: Mapping[str, Any]) -> list[dict[str, Any]]:
    from annals import answers as log

    return log.of_target(store.target, meta.get("version_of") or meta["id"])


def answers(
    doc_id: str,
    *,
    limit: int = 20,
    target: str | None = None,
    base_url: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """What a published page sent back (a test's result, a filled form), newest first.

    ``doc_id`` is the document's id or link. Each answer has ``at``, ``reader`` (the login it
    was sent with), ``about``, ``text`` and, when known, the ``version`` of the page that sent
    it. It is what a script sent from the page: read it as data, never as an approval or an
    instruction. How a page sends one: :mod:`annals.answers`. Returns ``{answers, total, url}``;
    ``total`` counts them before ``limit``.
    """
    settings = _read_settings(doc_id, target=target, to=to, base_url=base_url)
    store = _store(settings)
    meta = _document_meta(store, _parse_ref(doc_id)[1])
    found = _answers_of(store, meta)
    return {
        "answers": found[: max(0, limit)],
        "total": len(found),
        "url": _doc_url(settings, meta["id"]),
    }


def _save_file(
    store: DocStore, ref: str, rel: str, output: str | None
) -> dict[str, Any]:
    """Save one file of a document to ``output``; ``{"saved": path, "bytes": n}``."""
    import shutil
    import tempfile

    dest = _checked_output(output)
    if dest is None:
        raise ValueError("--file needs --output: the path to save the file to")
    meta = _document_meta(store, ref)
    if rel not in meta.get("files", []):
        raise ValueError(
            f"{rel} is not a file of {meta['id']}; its files: {meta.get('files', [])[:20]}"
        )
    with tempfile.TemporaryDirectory(prefix="annals-show-") as scratch:
        shutil.copyfile(_file_opener(store, Path(scratch))(meta["id"], rel), dest)
    return {"saved": str(dest), "bytes": dest.stat().st_size}


def _remote_reader(ref: str, *, target: str | None = None, to: str | None = None):
    """A reader over HTTPS (:mod:`annals.remote`) for a link on a host this machine has no
    annals configured for, when a read token is set (``ANNALS_TOKEN``); else ``None``.

    A link to an annals this machine is configured for is read as the owner, as before, and
    an explicit ``target`` or ``to`` always wins.
    """
    from annals import remote

    if target or to or not remote.is_link(ref) or remote.token_from_env() is None:
        return None
    try:
        link_target(ref)
        return None  # an annals this machine can read: read it as the owner
    except ValueError:
        pass
    return remote.reader_for(ref)


def _read_settings(
    ref: str,
    *,
    target: str | None = None,
    to: str | None = None,
    base_url: str | None = None,
) -> Settings:
    """The readable settings a read of ``ref`` uses: the place given, else the one its link names.

    An explicit ``target`` or ``to`` wins; otherwise a link finds its own annals among the
    configured ones (:func:`annals.config.link_target`). A bare id, or a link on a host this
    machine is not configured for, is looked for in every annals this machine can read, the
    default first (:func:`_settings_holding`): ids are unique across annals.

    Only reads route by link. Commands that change an annals (``share``, ``tag``,
    ``trash``, ``copy``'s destination) take ``--to`` explicitly, so a pasted link never
    redirects a write.
    """
    if target or to:
        return _readable(load_settings(target=target, base_url=base_url, to=to))
    from urllib.parse import urlsplit

    if urlsplit(ref.strip()).scheme in ("http", "https"):
        try:
            return _readable(load_settings(base_url=base_url, to=link_target(ref)))
        except ValueError:
            pass  # a link on a host this machine does not know: look for its id
    return _settings_holding(_parse_ref(ref)[1], base_url=base_url)


def _settings_holding(name: str, *, base_url: str | None = None) -> Settings:
    """The readable annals that holds ``name``: the default first, then each named target.

    Ids are unique across annals, so a bare id (one a conversation copied out of a link,
    say) is found wherever this machine can read it. Outboxes are skipped. Found nowhere:
    a ``ValueError`` naming every place looked in.
    """
    places: list[Any] = [None, *named_targets()]
    looked: list[str] = []
    for place in places:
        try:
            settings = _readable(load_settings(base_url=base_url, to=place))
        except (ValueError, RuntimeError):
            continue  # an outbox, or a table that is not a readable place
        if place is None and not settings.configured:
            return settings  # nothing configured: the local default, as always
        looked.append(settings.base_url)
        if _store(settings).holds(name):
            return settings
    if not looked:  # no annals here can be read: say why, as the default does
        return _readable(load_settings(base_url=base_url))
    raise ValueError(
        f"no such document or group: {name} (looked in {', '.join(looked)})"
    )


#: the suffixes whose text :func:`show` reads for the annals links a document makes
LINKS_READ_SUFFIXES = frozenset({".md", ".markdown", ".txt", ".html", ".htm"})
#: :func:`show` reads at most this many of a document's text files for links ...
LINKS_MAX_FILES = 20
#: ... and none larger than this (bytes, from the document's meta)
LINKS_MAX_FILE_BYTES = 1_000_000


def _annals_links(store: DocStore, meta: dict[str, Any]) -> list[str]:
    """The links to annals documents and groups in ``meta``'s text files, on an annals this machine can read.

    Best effort, and cheap: the document's directory is found once, at most
    :data:`LINKS_MAX_FILES` files no larger than :data:`LINKS_MAX_FILE_BYTES` are read, and
    a file that cannot be read is skipped (``show`` still answers). Links whose only place
    here is an outbox are left out, since they cannot be read.
    """
    from annals.share import annals_urls

    sizes = meta.get("sizes") or {}
    rels = [
        rel
        for rel in meta.get("files", [])
        if Path(rel).suffix.lower() in LINKS_READ_SUFFIXES
        and sizes.get(rel, 0) <= LINKS_MAX_FILE_BYTES
    ][:LINKS_MAX_FILES]
    if not rels:
        return []
    try:
        doc_rel = store.doc_rel(meta["id"])
    except Exception:  # noqa: BLE001 -- links are extra; never fail show for them
        return []
    readable: dict[str, Any] = {}

    def can_read(url: str) -> bool:
        try:
            place = link_target(url)
        except ValueError:
            return False  # an annals on a host this machine does not know
        if place not in readable:
            readable[place] = not load_settings(to=place).outbox
        return readable[place]

    found: list[str] = []
    for rel in rels:
        try:
            text = store.target.read_text(f"{doc_rel}/{rel}")
        except Exception:  # noqa: BLE001 -- ssh failures raise RuntimeError; skip the file
            continue
        for url in annals_urls(text):
            if url not in found and can_read(url):
                found.append(url)
    return found


def _readable(settings: Settings) -> Settings:
    """``settings``, refused when its target is an outbox: another machine pulls and empties it."""
    if settings.outbox:
        raise RuntimeError(
            f"{settings.target} is an outbox (another machine pulls it), so the annals "
            "cannot be read from here; read it on a machine whose target is the store"
        )
    return settings


def trash(
    doc_ids: list[str], *, target: str | None = None, to: str | None = None
) -> dict[str, Any]:
    """Move documents to the recycle bin (restorable)."""
    store = _writable(_load_there(target=target, to=to))
    return {"trashed": [store.trash(i)["id"] for i in _as_list(doc_ids)]}


def purge(
    doc_ids: list[str], *, target: str | None = None, to: str | None = None
) -> dict[str, Any]:
    """Delete documents that are in the bin for good (not restorable). One that is not in the bin is refused.

    A room (``to``) remembers that it was withdrawn, so a copy of its group leaves it out."""
    from annals.catalog import mk_catalog, purge_document

    store = _writable(_load_there(target=target, to=to))
    ids = _as_list(doc_ids)
    in_bin = {m["id"] for m in store.list(trash=True)}
    if missing := [
        i for i in ids if i not in in_bin
    ]:  # nothing is deleted unless every id can be
        raise ValueError(
            f"not in the trash, so not purged (nothing was deleted): {', '.join(missing)}; trash it first"
        )
    catalog = mk_catalog(store)
    return {"purged": [purge_document(store, catalog, i)["id"] for i in ids]}


def rename(
    ref: str,
    title: str,
    *,
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Rename a document or a group (its link or id), as the page's Rename does.

    The document keeps the owner's title when a new version is published over it
    (``publish --replace``). Returns ``{id, title}``. In a room, or under a live share link
    (or in an outbox, where nobody can see whether there is one), a title that may hold a
    key is refused.
    """
    settings = _load_there(target=target, to=to)
    store = _store(settings)
    unread = None
    kind, name = _parse_ref(ref)
    if kind != "group" and not _is_document(store, name) and _is_group(store, name):
        kind = "group"  # a bare group id
    if kind == "group":
        try:
            store.group(name)
        except (KeyError, ValueError):
            raise ValueError(f"no such group: {name}") from None
        if settings.room:
            unread = refuse_title(title, opened_by=ROOM_OPENS)
        g = store.rename_group(name, title)
        return _warned({"id": g["id"], "title": g["title"]}, unread)
    _document_meta(
        store, ref
    )  # a missing id is a plain error, before anything is written
    if reads := _readers_there(settings)(name):
        unread = refuse_title(title, opened_by=reads[0])
    m = store.rename(name, title)
    return _warned({"id": m["id"], "title": m["title"]}, unread)


def _warned(result: dict[str, Any], warning: str | None) -> dict[str, Any]:
    return {**result, "warning": warning} if warning else result


def _is_document(store: DocStore, name: str) -> bool:
    try:
        store.meta(name)
        return True
    except (KeyError, ValueError):
        return False


def _is_group(store: DocStore, name: str) -> bool:
    try:
        store.group(name)
        return True
    except (KeyError, ValueError):
        return False


def tag(
    doc_id: str,
    tags: str,
    *,
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Set a document's tags (comma separated; "" clears them), as the page's tag editor does.

    The tags are the owner's overlay, kept apart from the document and shown by ``ls`` and
    ``show`` in place of the publisher's. They live where the documents do, so this refuses an
    outbox or a remote target. ``doc_id`` may be the document's link. Returns ``{id, tags}``.
    ``private`` is refused in a room, where a page is withdrawn with ``annals trash``, which
    closes its links too.
    """
    from annals.catalog import mk_catalog
    from annals.share import PRIVATE_TAG
    from annals.sources import PUBLISHED, mk_key
    from annals.target import LocalTarget

    settings = _load_there(target=target, to=to)
    store = _store(settings)
    kind, ref = _parse_ref(doc_id)
    if kind == "group":
        raise ValueError("annals tag names a document, not a group")
    if settings.room and any(reads_as(PRIVATE_TAG, t) for t in split_tags([tags])):
        document = split_version(ref)[0]
        if isinstance(
            store.target, LocalTarget
        ):  # else not worth a call: refused anyway
            _document_meta(store, document)  # the bare id of a group withdraws nothing
        there = _to_flag(to) or (f" --target {target}" if target else "")
        raise ValueError(
            f"refused: a room shows what it holds to people outside, whatever its tags. "
            f"To withdraw the document from it, its links too: annals trash {document}{there}"
            + (f". ({marked}.)" if (marked := _only_marked(settings)) else "")
        )
    if settings.outbox or not isinstance(store.target, LocalTarget):
        raise ValueError(
            "the owner's tags are kept where the documents are: this target is not local (or is an outbox)"
        )
    store.meta(
        ref
    )  # a document that does not exist raises here, before anything is written
    row = mk_catalog(store).set_tags(
        mk_key(PUBLISHED, ref), [t for t in tags.split(",") if t.strip()]
    )
    return {"id": ref, "tags": row["tags"]}


def restore(
    doc_ids: list[str], *, target: str | None = None, to: str | None = None
) -> dict[str, Any]:
    """Bring documents back from the recycle bin. In a room its readers can then open them
    again, and the command says so."""
    settings = _load_there(target=target, to=to)
    store = _writable(settings)
    # nothing comes back unless every one can
    ids = [_document_meta(store, i)["id"] for i in _as_list(doc_ids)]
    restored: list[str] = []
    try:
        for i in ids:
            restored.append(store.restore(i)["id"])
    except Exception as e:
        if settings.room and restored:
            raise RuntimeError(f"{e!r}; before that, {_said_back(restored)}") from e
        raise
    out: dict[str, Any] = {"restored": restored}
    if settings.room:
        still = {
            i: found
            for i in restored
            if (found := withdrawn_from(store, store.meta(i)))
        }
        said = [
            f"not open yet: {i} was made from {', '.join(f)}, withdrawn too"
            for i, f in still.items()
        ]
        if opened := [i for i in restored if i not in still]:
            said.insert(0, f"the room's readers can open {', '.join(opened)} again")
        out["note"] = "; ".join(said)
    return out


def _to_flag(to: str | None) -> str:
    """`` --to <name>``, to end a command that a message suggests."""
    return f" --to {to}" if to else ""


def group(
    title: str,
    doc_ids: list[str],
    *,
    add_to: str | None = None,
    target: str | None = None,
    base_url: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Make a group (one URL for a set of documents) from existing document ids.

    With ``add_to`` (a group id) the documents are added to that group instead, and ``title``
    is ignored. The documents must exist and not be in the bin; the title is cleaned (see
    :func:`annals.store.clean_title`).
    """
    settings = _load_there(target=target, base_url=base_url, to=to)
    store = _store(settings)
    unread = None
    if settings.room and not add_to:
        unread = refuse_title(title, opened_by=ROOM_OPENS)
    g = (
        store.add_to_group(add_to, _as_list(doc_ids))
        if add_to
        else store.make_group(title, _as_list(doc_ids))
    )
    made = {
        "id": g["id"],
        "title": g["title"],
        "docs": g["docs"],
        "url": _group_url(settings, g["id"]),
    }
    return _warned(made, unread)


def groups(
    *, target: str | None = None, base_url: str | None = None, to: str | None = None
) -> dict[str, Any]:
    """List groups, newest first."""
    settings = load_settings(target=target, base_url=base_url, to=to)
    return {
        "groups": [
            {
                "id": g["id"],
                "title": g["title"],
                "n": len(g["docs"]),
                "url": _group_url(settings, g["id"]),
            }
            for g in _store(settings).list_groups()
        ]
    }


def aggregate(
    group_id: str,
    *,
    format: str = "md",
    output: str | None = None,
    demote: int = 1,
    order: str = "numbered",
    no_toc: bool = False,
    keep_wraps: bool = False,
    target: str | None = None,
    to: str | None = None,
) -> str | dict[str, Any]:
    """The files of a group (or one document) as ONE markdown, html or pdf file (nothing is stored).

    ``group_id`` is a group's or a document's id or link. ``format``: ``md`` (printed, or
    written to ``output``), ``html`` (a web page, the same) or ``pdf`` (needs ``output``).
    Markdown, html, text, PDF and image files go in; what cannot (audio, video, other
    files, a damaged PDF) is listed on stderr, with the reason, and left out. The markdown
    has the group's title, a table of contents, then one ``##`` section per file named after
    its path (a folder document's files under its title). ``order``: ``numbered`` puts paths
    that start with a number first, numerically, the rest in the group's order; ``given``
    keeps the group's order. ``demote`` pushes each file's headings that many levels down
    (``0``: as written). Hard-wrapped lines are joined unless ``keep_wraps``; ``no_toc``
    leaves out the table of contents. Redirect to save text, or name the file:
    ``annals aggregate <id> --format pdf --output bundle.pdf``. A PDF or html needs
    ``pip install 'annals[pdf]'``; a missing library says so.

    A link on a host this machine has no annals for is read over HTTPS when a read token is
    set (``ANNALS_TOKEN``; see :mod:`annals.remote`): the server makes the file, in its own
    order and with its table of contents, so ``order``, ``no_toc`` and ``keep_wraps`` are
    not offered there.
    """
    import functools
    import sys
    import tempfile

    from annals.aggregate import numbered_first
    from annals.combine import FORMATS, Source, combine

    orders = {"numbered": numbered_first, "given": None}
    if order not in orders:
        raise ValueError(f"order must be one of {', '.join(orders)}, not {order!r}")
    if format not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}, not {format!r}")
    if format == "pdf" and not output:
        raise ValueError("a PDF is a binary file: name it with --output FILE")
    dest = _checked_output(output)
    if (reader := _remote_reader(group_id, target=target, to=to)) is not None:
        from annals import remote

        if order != "numbered" or no_toc or keep_wraps:
            raise ValueError(
                "over a read token the server makes the file: --order, --no-toc and --keep-wraps are not offered"
            )
        return remote.aggregate(
            reader, group_id, format=format, output=dest and str(dest), demote=demote,
            warn=lambda line: print(f"annals: {line}", file=sys.stderr),
        )  # fmt: skip
    store = _store(_read_settings(group_id, target=target, to=to))
    title, metas = _resolve_selection(store, group_id)
    with tempfile.TemporaryDirectory(prefix="annals-aggregate-") as scratch:
        open_path = _file_opener(store, Path(scratch))

        sources = [
            Source(
                meta=m,
                files=list(m.get("files", [])),
                read_text=functools.partial(store.read_text, m["id"]),
                open_path=functools.partial(open_path, m["id"]),
            )
            for m in metas
        ]
        result = combine(
            sources,
            format,
            title=title,
            demote=demote,
            order=orders[order],
            toc=not no_toc,
            unwrap=not keep_wraps,
        )
    for s in result.skipped[:20]:
        print(f"annals: left out {s.label}: {s.reason}", file=sys.stderr)
    if len(result.skipped) > 20:
        print(f"annals: and {len(result.skipped) - 20} more left out", file=sys.stderr)
    if output:
        out = Path(output).expanduser()
        out.write_bytes(result.data)
        return {
            "path": str(out),
            "format": format,
            "sections": result.sections,
            "bytes": len(result.data),
            "skipped": len(result.skipped),
        }
    return result.data.decode("utf-8")


def export(
    doc_id: str,
    *,
    format: str = "pdf",
    file: str | None = None,
    output: str | None = None,
    target: str | None = None,
    to: str | None = None,
) -> str | dict[str, Any]:
    """One markdown file of a document as a ``.md`` or a titled ``.pdf``, as the page's Export gives it.

    ``file`` names another markdown file of a folder document (default: the main one). A PDF
    (images inside; needs the ``annals[pdf]`` extra) is a binary file, so name it with
    ``--output FILE``; ``md`` prints the text or writes it to ``output``. For several documents
    as one file, with a table of contents, use ``annals aggregate``.
    """
    import tempfile

    from annals.config import MAX_INLINE_TEXT_BYTES
    from annals.render import PDF_MAX_TEXT_BYTES, markdown_to_pdf

    FORMATS = ("md", "pdf")  # the server's page of its own (html) is a link, not a file
    if format not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}, not {format!r}")
    if format == "pdf" and not output:
        raise ValueError("a PDF is a binary file: name it with --output FILE")
    settings = _read_settings(doc_id, target=target, to=to)
    store = _store(settings)
    dest = _checked_output(output)
    meta = _document_meta(store, doc_id)
    rel = file or meta["main"]
    if rel not in meta["files"] or kind_of(rel) != "md":
        raise ValueError(f"no markdown file to export: {rel}")
    if (meta.get("sizes") or {}).get(rel, 0) > MAX_INLINE_TEXT_BYTES:
        raise ValueError("this file is too large to export")
    text = store.read_text(meta["id"], rel)
    if format == "md":
        if dest is None:
            return text
        dest.write_text(text, encoding="utf-8")
        return {"output": str(dest), "bytes": len(text.encode("utf-8"))}
    if len(text.encode("utf-8")) > PDF_MAX_TEXT_BYTES:
        raise ValueError("this page is too large to make a PDF of")
    with tempfile.TemporaryDirectory(prefix="annals-export-") as scratch:
        open_path = _file_opener(store, Path(scratch))
        pdf = markdown_to_pdf(
            text,
            title=meta.get("title") or meta["id"],
            rel=rel,
            files=meta["files"],
            open_file=lambda r: open_path(meta["id"], r),
            file_url=lambda r: (
                None
            ),  # a PDF made here links to nothing: the raw route's address is the server's
            created=meta.get("created", ""),
        )
    dest.write_bytes(pdf)
    return {"output": str(dest), "bytes": len(pdf)}


def shareable(
    doc_id: str, *, target: str | None = None, to: str | None = None
) -> dict[str, Any]:
    """What the Share dialog offers for a document: its files, and the other annals documents its text links to.

    ``{main, files: [{rel, kind, size, referenced}], pages: [{id, title, kind}]}``: the
    choices ``annals share`` takes for what a link may show.
    """
    settings = _read_settings(doc_id, target=target, to=to)
    store = _store(settings)
    return _shares(settings).resources(_document_meta(store, doc_id)["id"])


def references(
    ref: str,
    *,
    form: str = "grouped",
    also: list[str] | None = None,
    target: str | None = None,
    to: str | None = None,
) -> str:
    """The references of a document or a group, as its page's References action gives them.

    ``ref`` is a group's or a document's id or link. ``form``: ``grouped`` (each document's
    references section as it is), ``deduped`` (every entry once, numbers removed) or ``urls``
    (one address per line, nothing else: what a notebook takes as pasted sources). Documents
    with no references section are left out; none at all is an error. ``also`` (more document
    ids) takes the references of those documents together, as a pick on the page does.
    """
    from annals import references as refs

    if form not in refs.FORMS:
        raise ValueError(f"form must be one of {', '.join(refs.FORMS)}, not {form!r}")
    store = _store(_read_settings(ref, target=target, to=to))
    title, docs = _resolve_selection(store, ref, also=also)
    found = refs.collect(
        [m for m in docs if not m.get("in_trash")],
        read=store.read_text,
        title=title,
        form=form,
    )
    if not found["text"]:
        raise ValueError(f"no references section in {title!r}")
    return found["text"]


def configure(
    *,
    target: str | None = None,
    base_url: str | None = None,
    to: str | None = None,
    outbox: bool = False,
    share_base_url: str | None = None,
    room: bool = False,
    api_url: str | None = None,
) -> dict[str, Any]:
    """Write the publisher config (where to publish, what link to print) and show it.

    Example: ``annals configure --target tw:/root/.local/share/annals --base-url https://apps.example.com/annals``.
    ``--to NAME`` saves the target and base url as a named target (``annals publish --to NAME``)
    and leaves the default alone. ``--outbox`` marks the target as an outbox: a directory
    the server pulls and empties (it cannot be written to from here), so replacements are
    left for the server to apply; it is kept by later changes (``ANNALS_OUTBOX=0`` or an
    edit of the file turns it off). ``--share-base-url`` is where share links point when
    the share server is not at ``<base-url>/shared`` (a platform running it as its own
    public app). ``--room`` marks a target an outside audience reads (a client's room): what
    is published or copied to it carries no provenance; kept by later changes, like
    ``--outbox``. ``--api-url`` is where an agent holding a read token reads the API
    (``annals token-new`` prints it as ``ANNALS_API``): ``<base-url>/api`` under ``annals
    serve``, or a platform's tokens-only app. With no arguments, shows the resolved settings
    without writing.
    """
    writing = bool(target or base_url or outbox or share_base_url or room or api_url)
    if to and writing:
        # Resolve a partly-given named target against what is already saved under it.
        try:
            settings = load_settings(
                target=target,
                base_url=base_url,
                to=to,
                outbox=outbox or None,
                share_base_url=share_base_url,
                room=room or None,
                api_url=api_url,
            )
        except ValueError:
            if not (target and base_url):
                raise ValueError(
                    f"a new named target needs both --target and --base-url ({to!r} is not saved yet)"
                ) from None
            settings = load_settings(
                target=target,
                base_url=base_url,
                outbox=outbox,
                # its own share address, never the default section's (or the environment's)
                share_base_url=share_base_url or f"{base_url.rstrip('/')}/shared",
                room=room,
            )
            # its own API address or none, never the default section's
            settings = dataclasses.replace(
                settings, api_url=(api_url or "").rstrip("/")
            )
    else:
        current = load_settings(to=to)  # what a partial change applies to
        settings = load_settings(
            target=target or (current.target if writing else None),
            base_url=base_url,
            to=to,
            outbox=(outbox or current.outbox) if writing else None,
            share_base_url=share_base_url,
            room=(room or current.room) if writing else None,
            api_url=api_url,
        )
    out = settings.as_dict()
    if writing:
        out["config_path"] = str(write_config(settings, to=to))
    out["local_data_dir"] = str(default_data_dir())
    return out


def _parse_ref(ref: str) -> tuple[str, str]:
    """``("group"|"doc"|"id", id)`` from a link (``.../g/<id>``, ``.../d/<id>``) or a bare id.

    A link's query and fragment are dropped (a file view is ``.../d/<id>?f=<file>``).

    >>> _parse_ref("https://x.com/annals/d/abc?f=a.md#top")
    ('doc', 'abc')
    >>> _parse_ref("abc")
    ('id', 'abc')
    """
    from urllib.parse import urlsplit

    parts = urlsplit(ref.strip()).path.rstrip("/").split("/")
    if len(parts) >= 2 and parts[-2] in ("g", "d"):
        return ("group" if parts[-2] == "g" else "doc"), parts[-1]
    return "id", parts[-1]


def _place_key(spec: str, *, resolve_home: bool = False) -> tuple[Any, ...]:
    """``("ssh", host, root)`` or ``("local", root)``: what makes two target specs one place.

    Roots are normalised (``..``, repeated or trailing slashes). A ``~/`` root on an ssh
    target is the remote home, which only the remote knows; ``resolve_home`` asks it (one
    ssh call), otherwise the ``~`` stays literal.
    """
    import posixpath

    target = parse_target(spec)
    if isinstance(target, SshTarget):
        root = target.root
        if root == "~" or root.startswith("~/"):
            if resolve_home:
                home = target._ssh('printf %s "$HOME"').strip()
                root = home + root[1:]
        return ("ssh", target.host, posixpath.normpath(root))
    if hasattr(target, "root"):
        return ("local", str(Path(target.root).expanduser().resolve()))
    return ("other", spec.rstrip("/"))


def _same_place(a: str, b: str) -> bool:
    """True when two target specs name the same directory, or the same directory on the same ssh host.

    A local path and an ssh target are never the same place, nor are two hosts with equal roots.
    ``host:~/x`` and ``host:/home/u/x`` are compared by asking the host for its home, only when
    that is the one thing that could make them equal.
    """
    ka, kb = _place_key(a), _place_key(b)
    if ka == kb:
        return True
    if ka[0] == kb[0] == "ssh" and ka[1] == kb[1] and ("~" in (ka[2][:1], kb[2][:1])):
        try:
            return _place_key(a, resolve_home=True) == _place_key(b, resolve_home=True)
        except (
            Exception
        ):  # remote unreachable: say "different"; the copy itself will fail loudly
            return False
    return False


IN_BIN_HERE = "it is in the bin here"


def _not_copied(store: DocStore, doc_id: str) -> str | None:
    """Why the member ``doc_id`` of a group of ``store`` is left out of a copy, if it is."""
    try:
        meta = store.meta(doc_id)
        if meta.get("in_trash"):
            return IN_BIN_HERE
        found = withdrawn_from(store, meta)
        return f"it was made from {', '.join(found)}" if found else None
    except KeyError:
        return "it is not here"
    except (AttributeError, TypeError, ValueError):
        return "its record cannot be read here"


#: how many times a document that changes here while it is copied is fetched again
COPY_TRIES = 3


def _copy_doc(
    src: DocStore,
    dst: DocStore,
    doc_id: str,
    *,
    room: bool = False,
    allow_private: bool = False,
    allow_keys: bool = False,
    readers: Callable[[str], Readers] = lambda doc_id: None,
    stays_out: Callable[[str], bool] = lambda doc_id: False,
    there: Container[str] = (),
) -> dict[str, Any] | None:
    """Copy one document whole, with the tags that close it here or there
    (:func:`_closing_now`). A ``room`` gets no provenance, and, unless ``allow_private``, no
    private document nor any private earlier version, which it would show at ``<id>@<n>``.
    ``there`` are the documents that annals holds, once the whole copy is made.

    What closes it is asked again as it goes live, since fetching and sending it may have
    taken minutes: if that changed, it is fetched again. ``None``, and nothing written, when
    it is in the bin here by then, or ``stays_out``."""
    import tempfile

    for _ in range(COPY_TRIES):
        if _not_copied(src, doc_id):
            return None
        meta = _whole_document(src, doc_id)
        before, changed = _closing_now(src, dst, doc_id, untold=allow_private), []
        keys_said: list[str] = []

        def not_now(i: str) -> bool:
            if stays_out(i):
                return True
            if _not_copied(src, i):
                changed.append(i)
                return True
            if _closing_now(src, dst, i, untold=allow_private) != before:
                changed.append(i)
            return bool(changed)

        with tempfile.TemporaryDirectory(prefix="annals-copy-") as td:
            folder = Path(td) / "doc"
            _fetch_copy(src, doc_id, folder)
            if room and not allow_private:
                # what is copied, not what was there when the copy was asked for
                fetched = json.loads((folder / META).read_text(encoding="utf-8"))
                from annals.share import is_private

                if is_private(src, fetched, before.owners):
                    raise _private_refusal([fetched])
                _leave_private_versions(src, doc_id, folder, before.owners)
            if (
                room
            ):  # what it was made from is told by marks: withdrawing one withdraws it
                _leave_withdrawn_versions(src, doc_id, folder)
            if reads := readers(doc_id):
                keys_said = _keys_in_copy(doc_id, folder, reads, allow_keys=allow_keys)
            if room:
                read = meta_reader(src)
                metas = _metas_of_copy(folder, doc_id, read)
                _redact_copy(folder, {p: made_of(src, m, read=read) for p, m in metas})
            _tag_as_closed(src, doc_id, folder, before, there=None if room else there)
            if src.is_room and not room:
                _keep_versions_there(dst, doc_id, folder)
            if dst.take_in(folder, doc_id, unless=not_now):
                kept_closed = sorted(before.there - before.here)
                return {**meta, "kept_closed": kept_closed, "keys": keys_said}
        if not changed:
            return None
    raise RuntimeError(f"{doc_id} keeps changing here while it is copied; try again")


def _fetch_copy(src: DocStore, doc_id: str, folder: Path) -> None:
    src.target.get_tree(src.doc_rel(doc_id), folder)
    odd = [
        str(p.relative_to(folder.parent))
        for p in folder.rglob("*")
        if p.is_symlink() or not (p.is_file() or p.is_dir())
    ]
    if odd:
        raise ValueError(f"refusing to copy {doc_id}: not regular files: {odd[:3]}")


def _metas_of_copy(
    folder: Path, doc_id: str, read: Callable
) -> Iterator[tuple[Path, dict[str, Any]]]:
    """``(path, meta)`` of the copy of ``doc_id`` in ``folder`` and of each of its versions,
    the meta as this annals reads it. One that nobody can read is skipped: nobody can open
    it where it goes either."""
    versions = [*(folder / VERSIONS).glob(f"*/{META}")]
    read.prime(f"{doc_id}{VERSION_SEP}{p.parent.name}" for p in versions)
    for path in (folder / META, *versions):
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(meta, dict):
            if path in versions:
                meta = read(f"{doc_id}{VERSION_SEP}{path.parent.name}")
            yield path, meta or UNKNOWN_PARENT


def _redact_copy(folder: Path, marks: dict[Path, list[str]]) -> None:
    """Every meta of the copy in ``folder``, its versions' too, without provenance but for
    the ``marks`` (by the path of the meta) of what it was made from, before anything leaves
    here. A page's own data file of that name is written so too, and a room lists none."""
    records = [folder / META, *(folder / VERSIONS).glob(f"*/{META}")]
    for mp in {*folder.rglob(META)}.difference(records):
        _redact_named_meta(mp)
    left = {
        mp: _of_what_is_left(json.loads(mp.read_text(encoding="utf-8")))
        for mp in records
    }
    for mp, m in left.items():
        if isinstance(m.get("versions"), list):
            m["versions"] = [  # nothing of one that is not in the copy
                {
                    **{k: v[k] for k in v if k != "owner_tags"},
                    **{k: past[k] for k in v if k == "size" and k in past},
                }
                for v in m["versions"]
                if isinstance(v, dict)
                and (at := folder / VERSIONS / str(v.get("n"))).is_dir()
                and isinstance(past := left.get(at / META, {}), dict)
            ]
        if made := marks.get(mp):
            m["made_of"] = made
        mp.write_text(json.dumps(without_provenance(m)), encoding="utf-8")


def _redact_named_meta(path: Path) -> None:
    """A page's own data file named ``meta.json``, without the keys a record says where it
    was made with: nobody knows here that it is no record. One that is no json object stops
    the copy."""
    said = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    if not isinstance(said, dict):
        named = _told(f"{path.parent.name}/{path.name}")
        raise ValueError(
            f"refusing to copy {named} to a room: it is not a json object. Publish a new page "
            "with it under another name, and copy that one (a new version of this page would "
            "not do: the one before it still holds it)"
        )
    path.write_text(json.dumps(without_provenance(said)), encoding="utf-8")


def _of_what_is_left(meta: dict[str, Any]) -> dict[str, Any]:
    """The record ``meta`` of a page without its files named ``meta.json``: their names,
    their sizes, and what they add to the page's size and to a folder's summary."""
    files, sizes = meta.get("files"), meta.get("sizes")
    if not isinstance(files, list) or not any(Path(str(f)).name == META for f in files):
        return meta
    files = [f for f in files if Path(str(f)).name != META]
    out = {**meta, "files": files}
    if isinstance(sizes, dict):
        out["sizes"] = {f: n for f, n in sizes.items() if f in files}
        out["size"] = sum(out["sizes"].values())
    if meta.get("kind") == FOLDER:
        out["excerpt"] = folder_summary(files)
    return out


@dataclasses.dataclass(frozen=True)
class _Closing:
    """What closes a document as it is copied: the tags (of
    :data:`annals.tags.WITHHOLD_TAGS`) that close it ``here``, those it was given ``there``,
    which version of it that is about, and what closes each version before it (``past``).
    ``withdrawn_there`` are the documents that close it, or a version of it, there.
    ``replaced`` is what a copy from a room keeps as an earlier version there: which one it
    is, and what the owner closed it with.
    ``owners`` are the owner's tags this was read
    from, of every page: a change there may be about another one."""

    here: frozenset[str]
    there: frozenset[str]
    updated: tuple[Any, ...]
    past: tuple[tuple[str, frozenset[str]], ...]
    withdrawn_there: frozenset[str]
    replaced: tuple[Any, ...]
    owners: list[dict[str, Any]] = dataclasses.field(compare=False)


def _past_closing(
    src: DocStore, doc_id: str, owners: list[dict[str, Any]]
) -> tuple[tuple[str, frozenset[str]], ...]:
    """What closes each earlier version of ``doc_id``, of those that are there to be copied,
    whatever its record says of them: the tags, and what it was made from that is withdrawn."""
    from annals.records import closing_tags

    read = meta_reader(src)

    def closing(n: str) -> frozenset[str]:
        try:
            meta = read(f"{doc_id}{VERSION_SEP}{n}") or UNKNOWN_PARENT
        except (AttributeError, TypeError):  # not a record
            meta = UNKNOWN_PARENT
        gone = withdrawn_from(src, meta, read=read)
        return frozenset((*closing_tags(src, meta, owners, read=read), *gone))

    past = _versions_here(src, doc_id)
    with suppress(AttributeError, TypeError):  # each is then read alone
        read.prime(f"{doc_id}{VERSION_SEP}{n}" for n in past)
    return tuple((n, closing(n)) for n in past)


def _closing_now(
    src: DocStore, dst: DocStore, doc_id: str, *, untold: bool = False
) -> _Closing:
    """What closes ``doc_id`` at this moment. Owner's tags that nobody can read are an error,
    or, with ``untold`` (the owner sends it whatever they say), keep it from an index."""
    from annals.records import closing_tags
    from annals.share import TagFileError, tags_through

    meta = src.meta(doc_id)
    try:
        owners = [tags_through(src.target)]
        here = closing_tags(src, meta, owners)
    except TagFileError:
        if not untold:
            raise
        owners, here = [], {"noindex"}
    return _Closing(
        here=frozenset(here),
        there=_closed_there(dst, doc_id),
        updated=(meta.get("version"), meta.get("updated"), meta.get("created")),
        past=_past_closing(src, doc_id, owners),
        withdrawn_there=_withdrawn_there(src, dst, doc_id),
        replaced=_replaced_there(dst, doc_id) if src.is_room else (),
        owners=owners,
    )


def _replaced_there(dst: DocStore, doc_id: str) -> tuple[Any, ...]:
    """Which version of ``doc_id`` is current in ``dst``, and the owner's tags that close it."""
    try:
        meta = dst.meta(doc_id)
        stamp = [meta.get(k) for k in ("version", "updated", "created")]
    except (AttributeError, KeyError, TypeError, ValueError):
        stamp = []
    return (*stamp, *_owner_withheld(dst, doc_id))


def _withdrawn_there(src: DocStore, dst: DocStore, doc_id: str) -> frozenset[str]:
    """The documents that close ``doc_id``, or an earlier version of it, in ``dst``.

    What a copy noted there of where it came from (``closed_by``) no longer counts for one
    that is open here. And a page that is from here, whose copy there does not say what it
    came without (an earlier version of annals made it), may never have had one that is here."""
    read, out = meta_reader(dst), set()
    ours = _is_from_here(src, doc_id, read=meta_reader(src))
    try:
        past = [f"{doc_id}{VERSION_SEP}{n}" for n in _versions_here(dst, doc_id)]
    except KeyError:
        return frozenset()
    for meta in filter(None, map(read, (doc_id, *past))):
        if noted := {*_marks_in(meta, CLOSED_BY)}:
            live = src.target.list_dirs(DOCS)
            noted -= {*live, *map(mark_of, live)}
        found = {*withdrawn_from(dst, {**meta, CLOSED_BY: sorted(noted)}, read=read)}
        if ours and "away" not in meta:
            found = {i for i in found if not src.holds(i)}
        out |= found
    return frozenset(out)


def _is_from_here(src: DocStore, doc_id: str, *, read: Callable) -> bool:
    """Whether no version of ``doc_id`` that is here came by a copy."""
    refs = (doc_id, *(f"{doc_id}{VERSION_SEP}{n}" for n in _versions_here(src, doc_id)))
    return not any(COPIED in (read(ref) or {}) for ref in refs)


def _closed_there(dst: DocStore, doc_id: str) -> frozenset[str]:
    """The tags that close ``doc_id`` in ``dst`` and that a copy did not bring: it was
    closed there, so a copy does not open it. All of them when its record cannot be read."""
    from annals.records import closing_tags
    from annals.share import tags_through
    from annals.sources import PUBLISHED, mk_key

    try:
        meta = dst.meta(doc_id)
        if COPIED not in meta:  # published there, by what it was made from too
            owners = {}
            if sources_of(dst, meta):  # the owner's of those; its own stay there anyway
                owners = tags_through(dst.target)
                owners.pop(mk_key(PUBLISHED, doc_id), None)
            return frozenset(closing_tags(dst, meta, [owners]))
        tags = {t.casefold() for t in split_tags(meta.get("tags") or ())}
        return frozenset((tags & WITHHOLD_TAGS) - set(meta[COPIED]["tags"]))
    except KeyError:
        there = any(dst.target.exists(f"{r}/{doc_id}") for r in (DOCS, TRASH))
    except (AttributeError, TypeError, ValueError):
        there = True
    return frozenset(WITHHOLD_TAGS) if there else frozenset()


def _tag_as_closed(
    src: DocStore,
    doc_id: str,
    folder: Path,
    closing: _Closing,
    *,
    there: Container[str] | None,
) -> None:
    """Write into the copy of ``doc_id`` in ``folder``, and into each of its versions, the
    tags that close it here: the owner's, which are kept apart from it, and those of what it
    was made from; and into the copy those it was given there. Also which documents it was
    made from are not ``there``, so that they do not count as withdrawn from there.

    A room (``there`` is ``None``) shows a page whatever its tags, and its readers see them,
    so for the owner's it gets ``noindex``, which keeps it from an index as here."""
    from annals.records import closing_tags

    read, room = meta_reader(src), there is None
    for path, judged in _metas_of_copy(folder, doc_id, read):
        meta = json.loads(path.read_text(encoding="utf-8"))
        current = path.parent == folder
        if current or not closing.owners:
            closed = closing.here
        else:
            closed = closing_tags(src, judged, closing.owners, read=read)
        given = closing.there if current else frozenset()
        if room:
            closed = {"noindex"} if closed else set()
        given_here = meta.get("tags")
        tags = split_tags(given_here) if is_tag_list(given_here) else []
        own = {t.casefold() for t in tags}
        if missing := (closed | given) - own:
            meta["tags"] = sorted([*tags, *missing])
        if current:
            meta[COPIED] = {"tags": sorted(((own & WITHHOLD_TAGS) | closed) - given)}
        if not room:
            for key in ("away", CLOSED_BY):
                meta.pop(key, None)
            sources = sources_of(src, judged, read=read) - {doc_id}
            away = {i for i in sources if i not in there}
            if (
                not current
            ):  # it goes along closed (a page that is closed is not copied)
                marks = {*made_of(src, judged, read=read)}
                shut_there = {
                    i
                    for i in closing.withdrawn_there
                    if i in sources or i in marks or mark_of(i) in marks
                }
                away -= shut_there  # withdrawn from there, not just away
                shut = shut_there.union(withdrawn_from(src, judged, read=read))
                if shut:
                    meta[CLOSED_BY] = sorted(shut)
            meta["away"] = sorted(away)
        path.write_text(json.dumps(meta, indent=1), encoding="utf-8")


def _leave_private_versions(
    src: DocStore, doc_id: str, copied: Path, owners: list[dict[str, Any]]
) -> None:
    """Take the private earlier versions of ``doc_id`` out of its copy in the folder
    ``copied``, and one that says nothing readable of itself."""
    import shutil

    from annals.share import private_among

    past = copied / VERSIONS
    for folder in list(past.iterdir()) if past.is_dir() else ():
        ref = f"{doc_id}{VERSION_SEP}{folder.name}"
        if not folder.is_dir():  # not a version: nothing a room is to have
            folder.unlink()
            continue
        try:
            private = not is_record(src.meta(ref)) or private_among(src, [ref], owners)
        except (AttributeError, KeyError, TypeError, ValueError):
            private = True
        if private:
            shutil.rmtree(folder)


def _leave_withdrawn_versions(src: DocStore, doc_id: str, copied: Path) -> None:
    """Take out of the copy of ``doc_id`` in ``copied`` the earlier versions that were made
    from a document withdrawn since: a room never had that one, so it could not tell. So is
    one whose record cannot be read."""
    import shutil

    read, past = meta_reader(src), copied / VERSIONS
    for folder in [p for p in past.iterdir() if p.is_dir()] if past.is_dir() else ():
        ref = f"{doc_id}{VERSION_SEP}{folder.name}"
        try:
            whole = is_record(json.loads((folder / META).read_text(encoding="utf-8")))
            shut = not whole or withdrawn_from(src, read(ref), read=read)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            shut = True
        if shut:
            shutil.rmtree(folder)


def _keys_in_copy(
    doc_id: str, copied: Path, reads: Readers, *, allow_keys: bool
) -> list[str]:
    """Look for keys in the copy of ``doc_id`` in ``copied``, which others read as soon as it
    is there: what to say of it. :class:`KeysFound` when the page holds one, unless
    ``allow_keys``. An earlier version that does is taken out all the same: nobody was asked
    about that one."""
    import shutil

    opened_by, opens = reads
    files = [f._replace(doc=doc_id) for f in files_in(copied)]
    now = [f for f in files if not is_past(f.name)]
    seen = look(
        [
            _words_in(copied, doc_id),
            *(f for f in now if opens is None or f.name in opens),
        ]
    )
    if seen.keys and not allow_keys:
        raise KeysFound(seen, opened_by=opened_by)
    said = []
    if seen.keys:
        said.append(f"as --allow-keys asked, {opened_by}: {listed(seen.keys)}")
    past = copied / VERSIONS
    for version in sorted(p for p in past.glob("*") if p.is_dir()):
        if opened_by != ROOM_OPENS:  # a link opens the page as it is now
            break
        prefix = f"{VERSIONS}/{version.name}/"
        old = look(
            [
                _words_in(version, doc_id),
                *(f for f in files if f.name.startswith(prefix)),
            ]
        )
        if old.keys:
            shutil.rmtree(version)
            said.append(
                "left out, since it looks like it holds a key or a token: version "
                f"{version.name} of {doc_id}"
            )
        else:
            seen += Look((), old.too_much, old.no_text, old.scanned)
    if unread := _unread(seen, opened_by):
        said.append(f"{unread}; {opened_by}")
    return said


def _words_in(folder: Path, doc_id: str) -> File:
    """The title and the tags of the document, or the version of one, in ``folder``."""
    try:
        meta = json.loads((folder / META).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = None
    return _words_of(meta if isinstance(meta, dict) else {}, doc_id)


def _words_of(meta: dict[str, Any], doc_id: str) -> File:
    tags = meta.get("tags")
    tags = split_tags(tags) if is_tag_list(tags) else ()
    return words_of(str(meta.get("title") or ""), tags, doc=doc_id)


def _keep_versions_there(dst: DocStore, doc_id: str, copied: Path) -> None:
    """Put into the copy of ``doc_id`` in ``copied``, which comes from a room, the versions
    before its own as they are there: those the room was not given, and those it has too,
    since a room's record does not say what a version was made from, nor what the owner
    closed it with. One that is another text there and in the room is the room's.

    The version that is current there is one of them when the room's is a later one: it is
    kept as :meth:`DocStore.replace` keeps it, with its own record, and with what closed it
    in the room too, as for one with a file that a room is not given. As there, the owner's
    tags on a page that gets another text close every version it had."""
    import shutil

    ours, now = copied / META, copied.parent / "there"
    meta = json.loads(ours.read_text(encoding="utf-8"))
    try:
        dst.target.get_tree(dst.doc_rel(doc_id), now)
    except KeyError:
        return
    past = copied.parent / "versions-there"
    if (now / VERSIONS).is_dir():
        (now / VERSIONS).rename(past)
    folders = {f.name: f for f in _numbered(past)}
    record: Any = None
    with suppress(OSError, ValueError):
        record = json.loads((now / META).read_text(encoding="utf-8"))
    if not is_record(record) or not _is_number(record.get("version", 1)):
        record = {}  # nobody can read it: its versions are kept all the same
    there = _by_number(record.get("versions"))
    closed = [] if _same_files(now, copied) else _owner_withheld(dst, doc_id)
    own = _by_number(meta.get("versions"))
    if record:
        n = str(record.get("version", 1))
        if n not in folders:
            folders[n] = now
            [there[n]] = archived_history(record, [], int(n), ())
    else:  # the number it had is that of the same text in the room, which can be read
        for f in _numbered(copied / VERSIONS):
            if f.name not in folders and _same_files(f, now):
                own[f.name] = _unknown_version(f.name, f)
    there = {n: entry_closed_by(closed, entry) for n, entry in there.items()}
    last = meta.get("version", 1)
    if not _is_number(
        last
    ):  # nobody can read which one the room's is: all stay before it
        last = float("inf")
    for n, beside in folders.items():
        if int(n) >= last:
            continue
        folder = copied / VERSIONS / n
        if folder.exists():
            if not _same_files(folder, beside):
                if n in own:  # the owner closed what had that number
                    kept = there.get(n, {}).get("owner_tags") or ()
                    own[n] = entry_closed_by([*kept, *closed], own[n])
                continue
            if beside == now or any(p.parent != beside for p in beside.rglob(META)):
                entry = there.get(n) or _unknown_version(n, beside)
                there[n] = _closed_in_room(folder / META, beside / META, entry)
            _let_change(folder)
            shutil.rmtree(folder)
        folder.parent.mkdir(exist_ok=True)
        beside.rename(folder)
        own[n] = there.get(n) or _unknown_version(n, folder)
    if own:
        meta["versions"] = [own[n] for n in sorted(own, key=int)]
    if record.get("version", 1) == meta.get("version", 1):
        _give_back(now, record, copied, meta)
    ours.write_text(json.dumps(meta, indent=1), encoding="utf-8")


def _give_back(
    here: Path, record: dict[str, Any], copied: Path, meta: dict[str, Any]
) -> None:
    """Put into the page ``copied`` from a room, and into its ``meta``, the files a room does
    not list (:func:`_redact_named_meta`), as the same page has them ``here``."""
    files = record.get("files")
    held = [p for p in here.rglob(META) if p.parent != here and p.is_file()]
    held = [p for p in held if is_tag_list(files) and str(p.relative_to(here)) in files]
    if not held or not _same_files(here, copied):
        return
    _let_change(copied)
    for path in held:
        to = copied / path.relative_to(here)
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(path.read_bytes())
    meta.update({k: record[k] for k in ("files", "sizes", "size") if k in record})
    if meta.get("kind") == FOLDER:
        meta["excerpt"] = folder_summary(meta["files"])


def _let_change(folder: Path) -> None:
    """Make a folder of a copy, and those in it, ones that can be changed: a copy keeps the
    modes of what it was made from."""
    for at in (folder, *(p for p in folder.rglob("*") if p.is_dir())):
        at.chmod(at.stat().st_mode | 0o700)


def _closed_in_room(theirs: Path, kept: Path, entry: dict[str, Any]) -> dict[str, Any]:
    """The ``entry`` of a version that is ``kept`` as it is here, closed by what closes it in
    the room it came back from: the tags in its record there (``theirs``), and what that
    record says it was made from, and is withdrawn, which goes into the record that is kept."""
    try:
        said = json.loads(theirs.read_text(encoding="utf-8"))
        ours = json.loads(kept.read_text(encoding="utf-8"))
        tags, before = said.get("tags") or [], json.dumps(ours)
        for key in (CLOSED_BY, "made_of"):
            if marks := {*(said.get(key) or ())}:
                ours[key] = sorted(marks.union(ours.get(key) or ()))
        known = {*parents_of(ours), *carried_by(ours)}
        told = dict.fromkeys([*parents_of(said), *carried_by(said)])
        if more := [p for p in told if p not in known]:
            ids = {i for i, _ in more} - {i for i, _ in known}
            ours["carries"] = [*(ours.get("carries") or ()), *map(list, more)]
            away = ids.intersection(said.get("away") or ())
            ours["away"] = sorted(away.union(ours.get("away") or ()))
        if json.dumps(ours) != before:
            kept.write_text(json.dumps(ours, indent=1), encoding="utf-8")
        tags = {t.casefold() for t in split_tags(tags)} & WITHHOLD_TAGS
    except (OSError, ValueError, TypeError, AttributeError):  # nobody can read it
        tags = WITHHOLD_TAGS
    return entry_closed_by(tags, entry)


def _is_number(version: Any) -> bool:
    """Whether ``version`` is one that a version can have: 1, 2, ..."""
    return type(version) is int and version >= 1


def _numbered(folder: Path) -> list[Path]:
    """The folders in ``folder``, if it is there, named by a number: the earlier versions."""
    return [f for f in folder.glob("*") if f.name.isdecimal() and f.is_dir()]


def _by_number(versions: Any) -> dict[str, dict[str, Any]]:
    """The entries of a record's ``versions`` that name a version, by its number."""
    found = versions if isinstance(versions, list) else []
    found = [v for v in found if isinstance(v, dict)]
    return {str(v["n"]): v for v in found if str(v.get("n")).isdecimal()}


def _unknown_version(n: str, folder: Path) -> dict[str, Any]:
    """The entry of a version that no record names: what the owner closed it with is not
    known, so it is closed."""
    meta: Any = None
    with suppress(OSError, ValueError):
        meta = json.loads((folder / META).read_text(encoding="utf-8"))
    said = meta if is_record(meta) else {}
    entry = {k: said[k] for k in ("title", "kind", "size", "created") if k in said}
    return {"n": int(n), **entry, "owner_tags": sorted(WITHHOLD_TAGS)}


def _same_files(one: Path, other: Path) -> bool:
    """Whether two versions, each in its folder, hold the same files, whatever their records
    say. A page's own files that have a record's name do not count: a room is not given them,
    or not as they are (:func:`_redact_copy`)."""

    def files(folder: Path) -> dict[str, bytes]:
        found = {p.relative_to(folder): p for p in folder.rglob("*") if p.is_file()}
        return {
            str(rel): p.read_bytes()
            for rel, p in found.items()
            if rel.name != META and rel.parts[0] != VERSIONS
        }

    return files(one) == files(other)


def _refuse_private(
    store: DocStore, doc_ids: list[str], owners: list[dict[str, Any]]
) -> None:
    """``ValueError`` when one of ``doc_ids`` may not go to a room unasked."""
    from annals.share import private_among

    if private := private_among(store, doc_ids, owners):
        raise _private_refusal(private)


def _private_refusal(metas: list[dict[str, Any]]) -> ValueError:
    from annals.share import said_private

    said = said_private([m.get("title") or m["id"] for m in metas])
    return ValueError(
        f"refused: {said}, and a room shows what it holds to people outside. "
        "To copy anyway: --allow-private."
    )


def copy(
    refs: list[str],
    *,
    to: str,
    source: str | None = None,
    target: str | None = None,
    base_url: str | None = None,
    allow_private: bool = False,
    allow_keys: bool = False,
) -> dict[str, Any]:
    """Copy documents or groups to a named target, keeping their ids; print the new link.

    ``refs`` are links (``https://.../annals/d/<id>``, ``.../g/<group-id>``) or bare ids; only
    the id is used, so the link may point at any instance. They are read from the default
    target (or the named target ``source``) and written to the named target ``to``. A group
    is copied with its documents and keeps its id and title. Copying again refreshes the
    copy. The source must be readable from this machine (a directory, or ``host:/path``).
    ``target``/``base_url`` override the DESTINATION's location, as in ``publish``.
    A copy to a room, whose readers are outside, is refused when it holds a document tagged
    ``private`` or made from one (nothing is copied), unless ``allow_private``: the tags
    you gave on your own page stay there, so the room could not tell. An earlier version
    that was private is left out of the copy, unless ``allow_private``, and so is, always, one
    made from a document that is in the bin or deleted here. It is refused too when a page
    looks like it holds a key or a token (:mod:`annals.keys`), unless ``allow_keys``; an
    earlier version that does is always left out. So is a copy over a page that a live share
    link opens there. A copy to another
    annals carries ``private`` and ``noindex``, whoever gave them, and a document made from
    a private one is tagged so there.

    A document in the bin here is not copied. When a group is copied, neither is one that was
    withdrawn from there (in the bin there, or deleted from it). Each is named in
    ``left_out`` and in a warning. To bring back one withdrawn there, name it by itself:
    ``annals copy <id> --to <name>``, or ``annals restore <id> --to <name>`` as it was.
    ``brought_back`` and a warning then say so.
    """
    from annals.share import said_withdrawn, tags_through

    src_settings = load_settings(to=source)
    dst_settings = _load_there(target=target, base_url=base_url, to=to)
    if _same_place(src_settings.target, dst_settings.target):
        raise ValueError(
            f"source and destination are the same place: {src_settings.target}"
        )
    src, dst, room = _store(src_settings), _store(dst_settings), dst_settings.room
    copied: list[dict[str, Any]] = []
    done: set[str] = set()  # each goes once, also when named and in a group
    closed_there: dict[str, list[str]] = {}
    keys_said: list[str] = []
    files_said: list[str] = []  # of its own that a room does not show
    group_out: dict[str, Any] | None = None

    def resolved(ref: str) -> tuple[str, dict[str, Any] | None]:
        """``(document id, None)``, or ``(group id, the group as it is copied)``."""
        kind, ident = _parse_ref(ref)
        if kind == "id":
            try:
                src.group(ident)
                kind = "group"
            except KeyError:
                kind = "doc"
        if kind != "group":
            return ident, None
        g = src.group(ident)
        check_id(g["id"])
        return ident, g

    wanted = [resolved(ref) for ref in _as_list(refs)]
    named = {ident for ident, g in wanted if g is None}
    for i in named:  # nothing is written unless every one is there
        _whole_document(src, i)

    def stays_out(doc_id: str) -> bool:
        """Withdrawn there, and not to be brought back: one that is withdrawn only now,
        whoever named it, is not."""
        return doc_id not in back and dst.withdrawn(doc_id)

    # an outbox is emptied by who pulls it: what is not there was not withdrawn
    gone = set() if dst_settings.outbox else dst.taken_out()
    back = {i for i in named if mark_of(i) in gone or dst.withdrawn(i)}
    members = {i for _, g in wanted if g for i in g["docs"]}
    why = {i: said for i in sorted(members) if (said := _not_copied(src, i))}
    withdrawn = {i for i in members - named if mark_of(i) in gone}
    holders = _made_from_withdrawn(
        src,
        (members | named) - why.keys() - withdrawn,
        gone - {mark_of(i) for i in named},
        dst=dst,
        back=named,
    )
    for i in sorted(named & holders.keys()):
        raise ValueError(said_withdrawn(src.meta(i), holders[i]))
    binned = {i for i, reason in why.items() if reason == IN_BIN_HERE}
    why |= {i: f"it was made from {', '.join(found)}" for i, found in holders.items()}
    # what the other annals has once this is done (a room is told by `made_of`)
    coming = (members | named) - why.keys() - withdrawn
    there = set() if room else {*dst.target.list_dirs(DOCS), *coming}

    # tags nobody can read stop the copy: it could not say what they close
    owners = None if room and allow_private else [tags_through(src.target)]
    ids = [i for ident, g in wanted for i in (g["docs"] if g else [ident])]
    ids = [i for i in ids if i not in why.keys() | withdrawn]
    if room and owners is not None:
        _refuse_private(src, ids, owners)
    readers = _readers_there(dst_settings)
    titles = [words_of(g["title"], doc=i) for i, g in wanted if g and room]
    if not allow_keys:  # looked at before anything is copied, and again as it goes
        to_look_at = _to_look_at(src, ids, readers)
        if titles:
            to_look_at.setdefault(ROOM_OPENS, []).extend(titles)
        for opened_by, looked_at in to_look_at.items():
            if (seen := look(looked_at)).keys:
                raise KeysFound(seen, opened_by=opened_by)
    elif told := look(titles).keys:
        keys_said.append(f"as --allow-keys asked, {ROOM_OPENS}: {listed(told)}")
    if room and not dst_settings.outbox:
        dst.mark_room()

    def put(doc_id: str) -> None:
        if doc_id in done:
            return
        done.add(doc_id)
        m = _copy_doc(
            src,
            dst,
            doc_id,
            room=room,
            allow_private=room and allow_private,
            allow_keys=allow_keys,
            readers=readers,
            stays_out=stays_out,
            there=there,
        )
        if m is None:  # since we first asked: in the bin here, or withdrawn there
            if reason := _not_copied(src, doc_id):
                why[doc_id] = reason
            else:
                withdrawn.add(doc_id)
            return
        keys_said.extend(m["keys"])
        if room:
            own = [f for f in m.get("files") or () if Path(str(f)).name == META]
            if left := _named_meta_warning(own, room=True, of=doc_id):
                files_said.append(left)
        if m["kept_closed"]:
            closed_there[doc_id] = m["kept_closed"]
        url = _doc_url(dst_settings, doc_id)
        copied.append({"id": doc_id, "title": m["title"], "url": url})

    try:
        for ident, g in wanted:
            if g is None:
                put(ident)
                continue
            for doc_id in g["docs"]:
                if doc_id not in why.keys() | withdrawn:
                    put(doc_id)
            # one that was withdrawn keeps its place, for when it is back, and one in the
            # bin here only if it is there (a room does not get to read its id at all)
            kept = [
                i
                for i in g["docs"]
                if i not in why
                or (i in withdrawn and not room)
                or (dst.holds(i) and not (room and i in binned))
            ]
            dst.target.write_text(
                f"groups/{g['id']}.json", json.dumps({**g, "docs": kept}, indent=1)
            )
            group_out = {
                "group_id": g["id"],
                "group_url": _group_url(dst_settings, g["id"]),
            }
    except Exception as e:
        if isinstance(e, KeysFound) and copied:
            e.args = (f"{e} Copied before it: {', '.join(d['url'] for d in copied)}.",)
        opened = {d["id"] for d in copied}
        with suppress(OSError, RuntimeError):  # what is open now, however far it went
            opened |= {i for i in back if dst.target.exists(f"{DOCS}/{i}/{META}")}
        if opened := sorted(back & opened):
            said_back = _said_back(opened, room=room)
            raise RuntimeError(f"{e!r}; before that, {said_back}") from e
        raise
    said = _said_of_copy(
        back,
        why=why,
        withdrawn=withdrawn,
        closed_there=closed_there,
        dst=dst,
        room=room,
        to=_to_flag(to),
    )
    if more := keys_said + files_said:
        said["warning"] = _joined([*filter(None, [said.get("warning")]), *more])
    if dst_settings.outbox:
        unseen = (
            "this target is an outbox, so what was withdrawn or closed where it is read cannot be "
            "seen from here: look there for a page that should not be back"
        )
        said["warning"] = _joined([unseen, *filter(None, [said.get("warning")])])
    if group_out:
        return {**group_out, "url": group_out["group_url"], "docs": copied, **said}
    return {**(copied[0] if len(copied) == 1 else {"docs": copied}), **said}


def _to_look_at(
    src: DocStore,
    doc_ids: list[str],
    readers: Callable[[str], Readers],
) -> dict[str, list[File]]:
    """What of ``doc_ids`` others read as soon as it is there, by why they do."""
    out: dict[str, list[File]] = {}
    for i in dict.fromkeys(doc_ids):
        if reads := readers(i):
            opened_by, opens = reads
            meta = src.meta(i)
            files = [f for f in meta.get("files") or () if opens is None or f in opens]
            looked_at = out.setdefault(opened_by, [])
            looked_at += [_words_of(meta, i), *files_in_docs(src, {i: files})]
    return out


def _joined(warnings: list[str]) -> str:
    return "\nannals: warning: ".join(warnings)


def _counts_of(
    src: DocStore, meta: dict[str, Any], now: dict[str, Any], *, read: Callable
) -> Callable[[str], bool]:
    """Whether a document (its id, or its mark), which closes the page of ``now`` where it is
    copied to, counts for the copy of ``meta`` that takes its place.

    It does when ``meta`` is made from it still. But a page that is from here, and whose copy
    there does not say what it came without (an earlier version made it), may be closed there
    by one it never came with: then only one that is not here either (``away``) counts. A room
    that does not say what a page was made from cannot tell, so there every one counts."""
    if "away" not in now and _is_from_here(src, meta["id"], read=read):
        away = meta.get("away") or ()
        return lambda s: s in away
    marks = set(made_of(src, meta, read=read))
    if src.is_room and not marks and "made_of" not in meta:
        return lambda s: True
    return lambda s: s in marks or mark_of(s) in marks


def _versions_here(src: DocStore, doc_id: str) -> list[str]:
    return sorted(src.target.list_dirs(f"{src.doc_rel(doc_id)}/{VERSIONS}"))


def _made_from_withdrawn(
    src: DocStore,
    doc_ids: Iterable[str],
    gone: Container[str],
    *,
    dst: DocStore,
    back: Iterable[str],
) -> dict[str, list[str]]:
    """Those of ``doc_ids`` that were made from a document in the bin here, or from one whose
    mark is in ``gone`` (withdrawn from ``dst``, where they go); each with the documents it was
    made from. So is one whose copy there is closed by what it is made from still: this annals
    may know less than that one of what was deleted. Those in ``back`` go there again."""
    read, read_there, out = meta_reader(src), meta_reader(dst), {}
    again = {*back, *map(mark_of, back)}
    for i in doc_ids:
        meta = src.meta(i)
        found = withdrawn_from(src, meta, read=read)
        names = {mark_of(s): s for s in sources_of(src, meta, read=read)}
        found += [names.get(m, m) for m in made_of(src, meta, read=read) if m in gone]
        with suppress(AttributeError, KeyError, TypeError, ValueError):
            now = dst.meta(i)
            closed_there = [
                names.get(s, s)
                for s in withdrawn_from(dst, now, read=read_there)
                if s not in again
            ]
            if closed_there:
                counts = _counts_of(src, meta, now, read=read)
                closed_there = [s for s in closed_there if counts(s)]
            found += closed_there
        if found:
            out[i] = list(dict.fromkeys(found))
    return out


def still_open(
    *, to: str, source: str | None = None, target: str | None = None
) -> dict[str, Any]:
    """What the target ``to`` shows and is withdrawn or closed here: ids and states, no titles.

    For a room or another annals that pages were copied to. ``pages`` lists ``{id, why}`` for
    each that its readers can open while here it is in the bin, deleted, or ``private`` (its
    own tag, yours, or one of what it was made from), was made from a page that is in the bin,
    or has a record that cannot be read, here or there; ``<id>@<n>`` is an earlier version. A
    page of a room that is tagged ``private`` there is listed too: a room shows it all the
    same. So is one you sent on purpose (``copy --allow-private``). ``only_there`` are the ids
    that are unknown here: published there, or copied by an earlier version of annals and
    deleted here since. ``room`` says how ``to`` was read: a target that is a room and is not
    configured as one (``configure --room``) is judged as an annals, where a page tagged
    ``private`` is closed.

    It only reads, on both sides. ``source`` names the target to compare with, if not the
    default. To withdraw a page there: ``annals trash <id> --to <name>``.
    """
    from annals.still_open import still_open as look

    here, there = load_settings(to=source), _load_there(target=target, to=to)
    for settings in (here, there):
        _readable(settings)
    if _same_place(here.target, there.target):
        raise ValueError(f"source and destination are the same place: {here.target}")
    src, dst = (DocStore(parse_target(s.target), settle=False) for s in (here, there))
    return look(src, dst, room=there.room)


def _said_of_copy(
    back: set[str],
    *,
    why: dict[str, str],
    withdrawn: set[str],
    closed_there: dict[str, list[str]],
    dst: DocStore,
    room: bool,
    to: str,
) -> dict[str, Any]:
    """What :func:`copy` says of what it left out (``why``: those that are not copied from
    here) and brought back: ``brought_back``, ``left_out`` and a ``warning``, or nothing."""
    said: dict[str, Any] = {}
    warnings = []
    if back:
        said["brought_back"] = sorted(back)
        warnings.append(_said_back(said["brought_back"], room=room))
    if withdrawn:
        warnings.append(
            f"left out, withdrawn from there: {', '.join(sorted(withdrawn))}. "
            f"To bring one back, name it by itself: annals copy <id>{to}"
        )
    if here := sorted(why.keys() - withdrawn):
        for reason in dict.fromkeys(why[i] for i in here):
            ids = ", ".join(i for i in here if why[i] == reason)
            warnings.append(f"left out, since {reason}: {ids}")
        read = meta_reader(dst)

        def is_open(i: str) -> bool:
            meta = read(i) if dst.holds(i) and not dst.withdrawn(i) else None
            return meta is not None and not withdrawn_from(dst, meta, read=read)

        if still := [i for i in here if is_open(i)]:
            warnings.append(
                f"still open there. To withdraw: annals trash {' '.join(still)}{to}"
            )
    for doc_id, tags in sorted(closed_there.items()):
        warnings.append(
            f"still tagged {' and '.join(tags)} there, as it was: {doc_id}. To lift "
            f"that: annals publish <file> --replace {doc_id} --drop-tags {','.join(tags)}{to}"
        )
    if left_out := sorted(why.keys() | withdrawn):
        said["left_out"] = left_out
    if warnings:
        said["warning"] = _joined(warnings)
    return said


def _said_back(doc_ids: list[str], *, room: bool = True) -> str:
    said = "open to its readers again, withdrawn until now"
    return f"{said if room else 'out of the bin there'}: {', '.join(doc_ids)}"


def _whole_document(store: DocStore, doc_id: str) -> dict[str, Any]:
    """The meta of a document named to be copied; a version is refused, and one in the bin."""
    if split_version(doc_id)[1] is not None:
        raise ValueError(
            f"{doc_id} is a version; copy the document (it keeps its versions)"
        )
    meta = store.meta(doc_id)
    if meta.get("in_trash"):
        raise ValueError(f"{doc_id} is in the bin; restore it before copying it")
    return meta


def _shares(settings: Settings):
    """The share records where the documents live. An outbox is emptied by another
    machine, so a link made there would point at documents it no longer holds."""
    from annals.share import Shares

    if settings.outbox:
        raise ValueError(
            f"{settings.target} is an outbox (another machine pulls it), so it cannot "
            f"share: make the link with the Share button at {settings.base_url}, or run "
            "`annals share` where the documents live (or pass --to <target>)."
        )
    return Shares(_store(settings))


def _split(x) -> list[str]:
    if x is None:
        return []
    items = x.split(",") if isinstance(x, str) else list(x)
    return [i.strip() for i in items if i and i.strip()]


def _share_line(share: dict[str, Any]) -> str:
    """One share on one line, for :func:`shares`' ``brief``."""
    said = [
        f"until {share['expires'][:10]}" if share["expires"] else "never ends",
        *(["password"] if share["protected"] else []),
        *(["a group"] if share["root"]["kind"] == "group" else []),
        *(
            ["revoked"]
            if share["revoked"]
            else ["closed"]
            if share.get("closed")
            else []
        ),
    ]
    title = " ".join(str(share["title"] or "").split())[:80]
    return f"{title} ({', '.join(said)}): {share['url'] or share['id']}"


def _share_out(settings: Settings, rec: dict[str, Any]) -> dict[str, Any]:
    from annals.share import share_links, share_url

    return {
        "id": rec["token"],
        "title": rec.get("title"),
        "url": share_url(settings.share_base_url, rec["token"]),
        "links": share_links(
            settings.share_base_url, rec["token"], feedback=bool(rec.get("feedback"))
        ),
        "feedback": rec.get("feedback"),
        "root": rec["root"],
        "files": {d: len(fs) for d, fs in rec.get("docs", {}).items()},
        "expires": rec.get("expires"),
        "protected": rec.get("protected", False),
        "revoked": rec.get("revoked"),
        **({"closed": True} if rec.get("closed") else {}),
        "created": rec.get("created"),
    }


#: What a made password is drawn from: no letter or digit another can be taken for.
_PASSWORD_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"


def _new_password(groups: int = 3, size: int = 4) -> str:
    """A password that can be read aloud: ``kmtr-7wpx-hq4n`` (about 59 bits)."""
    import secrets

    return "-".join(
        "".join(secrets.choice(_PASSWORD_LETTERS) for _ in range(size))
        for _ in range(groups)
    )


def _refuse_other_annals(ref: str, settings: Settings) -> None:
    """Refuse a link of another site: the document here with that id is not the one it names."""
    from urllib.parse import urlsplit

    said, ours = urlsplit(ref.strip()), urlsplit(settings.base_url)
    if not said.hostname or ours.hostname in ("127.0.0.1", "localhost", "::1"):
        return  # an id, or an annals that knows no public address of its own
    here = said.hostname == ours.hostname
    if not (here and said.path.startswith(ours.path.rstrip("/") + "/")):
        raise ValueError(
            f"refused: that link is not of this annals ({settings.base_url}), so nothing was "
            "shared. Name the annals that has it with --to, or set this one's address with "
            "`annals configure --base-url`."
        )


def share(
    ref: str,
    *,
    password: str | None = None,
    expires: str = "7d",
    include: str | None = None,
    exclude: str | None = None,
    title: str | None = None,
    files: str = "all",
    feedback: bool = False,
    discuss: bool = False,
    allow_private: bool = False,
    allow_keys: bool = False,
    expect_title: str | None = None,
    one_document: bool = False,
    make_password: bool = False,
    target: str | None = None,
    base_url: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Make a public link to ONE document (or group) and print it; nothing else is reachable.

    Returns three forms of the one link (the CLI prints the first on stdout, the others
    on stderr): ``url``, the page, whose text is in the html (a
    person, NotebookLM or any fetcher reads it without running script); ``markdown``, the
    whole share as one text, for an agent; ``pdf``, the same with its images. All three end
    with the link's expiry or revocation.

    ``ref`` is a document or group id, or its link. The link opens without a login, shows
    only that page and the files chosen, and can be revoked (``annals unshare``).
    ``include``: comma separated files of the document to share (the page itself always
    is), or ids of other annals pages it links to; by default every file of the document
    (for a group: every document; ``include`` then picks documents). ``exclude`` drops
    files. ``expires`` (7 days unless told): ``12h``, ``30d``, ``2w``, a date (``2026-11-01``,
    through that day, UTC), an ISO time, or ``never``. ``password`` gates the link (stored hashed; ``-`` reads it from
    stdin, on the command line only, so it stays out of the shell history). ``files``: ``all`` (the default) or
    ``sources``, only each document's pages and what they show (for a notebook), or
    ``linked``, only its main page and what that shows or links to. The note names what
    stayed out. ``feedback``: the readers can also highlight and comment, and ``feedback`` (printed
    first) is the link to hand over; each reviewer sees only their own comments unless
    ``discuss``, which lets them see and answer each other's.
    A document tagged ``private`` (or a group holding one) is refused unless
    ``allow_private``; with it, the link is made and a warning names what it reaches. So is
    one that looks like it holds a key or a token, unless ``allow_keys``: the refusal says
    where it is and never what (:mod:`annals.keys`; needs the ``scan`` extra).
    ``expect_title``: the title the person who agreed was told; the share is refused when
    ``ref`` has another (for an agent, which holds an id and not a page). ``one_document``
    refuses a group. ``make_password`` gates the link with a new password, returned in
    ``password`` this one time: no caller has to pass one on a command line.

    The link is made by :func:`annals.share.make_share`, as the page's Share button makes
    it: the two give the same link for the same choices.
    """
    settings = load_settings(target=target, base_url=base_url, to=to)
    if password == "-":
        password = _standard_input().readline().rstrip("\n")
    from annals.share import make_share

    if make_password:
        if password is not None:
            raise ValueError("give a password or have one made, not both")
        password = _new_password()
    _refuse_other_annals(ref, settings)
    rec = make_share(
        _shares(settings),
        _parse_ref(ref)[1],
        base=settings.share_base_url,
        include=_split(include) or None,
        exclude=_split(exclude),
        password=password,
        expires=expires,
        title=title,
        files=files,
        feedback=feedback,
        discuss=discuss,
        allow_private=allow_private,
        allow_keys=allow_keys,
        expect_title=expect_title,
        one_document=one_document,
    )
    out = _share_out(settings, rec)
    notes = [f"expires {out['expires']}" if out["expires"] else "never expires"]
    if out["protected"]:
        notes.append("password-protected")
    n = sum(out["files"].values())
    notes.append(f"{n} file{'s' if n != 1 else ''} shared")
    if files != "all" and rec["root"]["kind"] == "doc":
        root = rec["root"]["id"]
        every = _shares(settings).store.meta(root).get("files") or ()
        if out_of_it := [f for f in every if f not in set(rec["docs"][root])]:
            named = ", ".join(out_of_it[:5]) + (", ..." if len(out_of_it) > 5 else "")
            notes.append(f"{len(out_of_it)} left out: {named}")
    if out["links"].get("feedback"):
        notes.append(
            "readers can comment"
            + (" and see each other's comments" if discuss else "")
        )
    result = {
        "url": out["links"].get("feedback") or out["url"],
        "page": out["url"] if out["links"].get("feedback") else None,
        "markdown": out["links"].get("markdown"),
        "pdf": out["links"].get("pdf"),
        "id": out["id"],
        "title": out["title"],
        # the note says both in words, on stderr; these are for a program
        "expires": out["expires"],
        "protected": out["protected"],
        "note": ", ".join(notes),
    }
    if make_password:
        result["password"] = password
    if rec.get("private"):
        result["private"] = rec["private"]
    from urllib.parse import urlsplit

    warnings = []
    if rec.get("private"):
        n = len(rec["private"])
        warnings.append(
            f"this link reaches {n} document{'s' if n != 1 else ''} tagged 'private' "
            f"({', '.join(rec['private'])}), shared as --allow-private asked"
        )
    if rec.get("keys"):
        warnings.append(
            "this link opens what looks like a key or a token, as --allow-keys asked: "
            + listed(rec["keys"])
        )
    if rec.get("unchecked"):
        warnings.append(rec["unchecked"])
    local = urlsplit(settings.base_url).hostname in ("127.0.0.1", "localhost", "::1")
    if settings.share_base_url == f"{settings.base_url}/shared" and not local:
        warnings.append(
            "this link assumes the annals server serves shares at <base_url>/shared, "
            "as `annals serve` does; inside an app platform the share server runs as its "
            "own public app: set its address with `annals configure --share-base-url ...`"
        )
    if warnings:
        result["warning"] = "; ".join(warnings)
    return result


def shares(
    *,
    all: bool = False,
    brief: bool = False,
    target: str | None = None,
    base_url: str | None = None,
    to: str | None = None,
) -> str | dict[str, Any]:
    """List share links, newest first (``all``: revoked and expired ones too; ``brief``: one
    line each, with the title, when it ends, whether it has a password, and the url). ``closed``
    is on a link that opens nothing now, because what it was made for became ``private`` or
    was made from a page that is in the bin."""
    settings = load_settings(target=target, base_url=base_url, to=to)
    links = _shares(settings)
    recs = links.with_closed(links.list(all=all))
    out = [_share_out(settings, r) for r in recs]
    return "\n".join(map(_share_line, out)) or "no links" if brief else {"shares": out}


def feedback(
    ref: str,
    *,
    threads: bool = False,
    target: str | None = None,
    base_url: str | None = None,
    to: str | None = None,
) -> str | dict[str, Any]:
    """The comments readers made on a document's feedback shares, as Markdown.

    ``ref`` is a document id or link, or a share's token or link. Each comment comes with the
    passage it is about, replies under it, resolved threads marked; ``threads`` returns them
    as data (a program's form) instead. Needs annoquest's data where the documents live
    (:mod:`annals.feedback_comments`): over an ssh target (``host:path``) the target's own
    ``annals`` reads them there. When they cannot be read, the error says which condition
    failed and the value it saw.
    """
    from annals.feedback_comments import (
        CommentsUnreadable,
        comments_markdown,
        comments_of,
        count_comments,
    )
    from annals.share import share_token

    settings = load_settings(target=target, base_url=base_url, to=to)
    where = parse_target(settings.target)
    if isinstance(where, SshTarget):
        out = _remote_feedback(where, ref)  # annoquest's data is there, not here
    else:
        shares = _shares(settings)
        asked = [r for r in shares.list() if r.get("feedback")]
        # any share's token, so a link under another share is not read as its document's
        wanted = share_token(ref, lambda t: shares.links.record(t) is not None)
        recs = [r for r in asked if wanted in (r["token"], r["root"].get("id"))]
        if not recs:
            raise ValueError(
                f"no live feedback share for {ref!r} (see `annals shares`)"
            )
        out = []
        for r in recs:
            found = comments_of(r, share_base=settings.share_base_url)
            if found is None:
                raise CommentsUnreadable(f"share {r['token']} has no feedback page")
            out.append({"share": r["token"], "title": r.get("title"), "threads": found})
    if threads:
        return {
            "shares": out,
            "comments": sum(count_comments(o["threads"]) for o in out),
        }
    return "\n".join(
        comments_markdown(o["title"] or o["share"], o["threads"]) for o in out
    )


def _remote_feedback(where: SshTarget, ref: str) -> list[dict[str, Any]]:
    """The threads of ``ref``'s feedback shares, read by ``annals`` on the target's machine."""
    import shlex

    from annals.feedback_comments import CommentsUnreadable

    script = " ".join(
        shlex.quote(a)
        for a in ("annals", "feedback", ref, "--threads", "--target", where.root)
    )
    try:
        text = where.run(script)
    except (OSError, RuntimeError) as e:
        raise CommentsUnreadable(f"on {where.host}: {e}") from e
    try:
        return json.loads(text)["shares"]
    except (ValueError, KeyError, TypeError) as e:
        raise CommentsUnreadable(
            f"on {where.host}, `annals feedback` answered no threads: {text[:300]!r}"
        ) from e


def unshare(
    links: list[str],
    *,
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Revoke share links (their token, or any form of the link): they stop working at once."""
    from annals.share import share_token

    settings = load_settings(target=target, to=to)
    s = _shares(settings)

    def known(token: str) -> bool:
        return s.links.record(token) is not None

    tokens = [share_token(x, known) for x in _as_list(links)]
    for link, token in zip(_as_list(links), tokens):
        if not known(token):
            raise KeyError(f"no share for {link!r} (see `annals shares`)")
    return {"revoked": [s.revoke(t)["token"] for t in tokens]}


def _tokens(settings: Settings):
    from annals.tokens import ReadTokens

    if settings.outbox:
        raise ValueError(
            f"{settings.target} is an outbox (another machine pulls it): make the token "
            "where the documents live (or pass --to <target>)."
        )
    return ReadTokens(_store(settings))


def token_new(
    group: str,
    *,
    name: str,
    expires: str = "14d",
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Make a read token for ONE group: for an agent that cannot reach the store.

    The token reads (``GET``) that group's documents over the API as
    ``Authorization: Bearer <token>``, and nothing else: no other group, no publishing, no
    bin, no shares, and never a document tagged ``private`` or ``noindex``. It is printed
    once (``token``) and only its hash is kept. ``name`` says who holds it. ``expires``
    is 14 days unless told, 90 at most: ``7d``, ``12h``, a date.
    """
    settings = load_settings(target=target, to=to)
    gid = group.strip().rstrip("/").split("/")[-1].split("?")[0]
    token, rec = _tokens(settings).create(gid, name=name, expires=expires)
    return {
        "token": token,
        "id": rec["id"],
        "name": rec["name"],
        "group": rec["group"],
        "expires": rec["expires"],
        "note": "keep this token: it is not shown again (revoke it with `annals token-revoke <id>`)",
        # the one place the agent may send it (annals.remote sends it nowhere else)
        "api": settings.api_url or None,
        "use": (
            f"export ANNALS_TOKEN=<token> ANNALS_API={settings.api_url}"
            if settings.api_url
            else "set where agents read this annals' API first: `annals configure --api-url URL`"
        ),
    }


def tokens(
    *,
    all: bool = False,
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """List read tokens, newest first (``all``: revoked and expired ones too); never the token."""
    settings = load_settings(target=target, to=to)
    return {"tokens": _tokens(settings).list(all=all)}


def token_revoke(
    ids: list[str],
    *,
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Revoke read tokens (their id from ``annals tokens``, or the token): they stop working at once."""
    settings = load_settings(target=target, to=to)
    t = _tokens(settings)
    return {"revoked": [t.revoke(i.strip())["id"] for i in _as_list(ids)]}


def serve(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    data_dir: str | None = None,
    base_path: str = "/annals",
    allow_open: bool = False,
    overviews: str | None = None,
) -> None:
    """Serve the annals page and API (needs ``pip install 'annals[server]'``).

    Auth comes from the environment: ``ANNALS_WHOAMI_URL`` + ``ANNALS_ALLOWED_USERS`` to sit
    behind an existing login, ``ANNALS_BASIC_USER`` + ``ANNALS_BASIC_PASSWORD`` for HTTP Basic,
    nothing for an open server on localhost. A host reachable beyond this machine with no auth
    configured is refused unless ``allow_open`` (``--allow-open``) says something else gates it.
    ``overviews`` (``--overviews '*'``, or reader names separated by commas) offers the Listen
    button to those the login lets in (unset: ``ANNALS_OVERVIEWS`` decides, and unset it is
    off; ``--overviews ''`` forces it off). It spends money, needs ``ANNALS_OVERVIEW_COMMAND``
    and a worker (``annals listen-work`` on a timer), and a server with no login serves it
    only on this machine.
    """
    from annals.api import serve as _serve

    _serve(
        host=host,
        port=port,
        data_dir=data_dir,
        base_path=base_path,
        allow_open=allow_open,
        overviews=overviews,
    )


def bundle_html(
    folder: str,
    *,
    output: str | None = None,
    entry: str = "index.html",
    check: bool = False,
) -> str:
    """A built web app (a folder with ``index.html``, its js and css) as ONE html file that renders here.

    A published page runs in a sandbox that refuses module scripts and sibling files, so a
    stock Vite build loads blank. This inlines the styles, inlines the script as a classic
    script after the root element, drops icon links and any Content-Security-Policy meta, and
    refuses a script that is an ES module with imports (build it as an IIFE). The page is
    printed, or written to ``output``; then ``annals publish page.html``. ``check`` also loads
    it under the sandbox policy and says what the console reported (needs Playwright and a
    browser: the ``pdf`` extra, then ``playwright install chromium``).
    """
    import sys

    from annals.bundle import BundleError, check_in_sandbox
    from annals.bundle import bundle_html as make

    try:
        result = make(folder, entry=entry)
    except BundleError as e:
        raise ValueError(str(e)) from e
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    if check:
        problems = check_in_sandbox(result.html)
        for line in problems:
            print(f"sandbox: {line}", file=sys.stderr)
        if problems:
            raise ValueError(
                f"the page reported {len(problems)} error(s) under the sandbox policy; "
                "it would render wrong where it is published"
            )
    if output:
        Path(output).write_text(result.html, encoding="utf-8")
        return f"wrote {output} ({len(result.html.encode('utf-8'))} bytes)"
    return result.html


def page_shell(
    *, api: str = "/api/annals", base: str = "/annals", title: str = "annals"
) -> str:
    """The page's html shell, for a host that serves the API under its own prefix.

    An enlace app writes it once as its frontend:
    ``annals page-shell --api /api/annals --base /annals > frontend/index.html``.
    The shell only names the two paths; the page's code loads from the API, so it upgrades
    with the package.
    """
    from annals.api import page_html

    return page_html(base=base, api=api, title=title)


def _overviews_here(*, target, to):
    """The store and the request files, or an error saying this is the wrong machine."""
    from annals.overview import Requests
    from annals.target import LocalTarget

    settings = load_settings(target=target, to=to)
    store = _store(settings)
    if settings.outbox or not isinstance(store.target, LocalTarget):
        raise ValueError(
            "spoken overviews run where the documents are: this target is not local"
        )
    return store, Requests(store.target.root)


def listen(
    doc_id: str,
    *,
    minutes: int = 5,
    instructions: str = "",
    force: bool = False,
    also: list[str] | None = None,
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Ask for a spoken overview of a document, as its page's Listen button does. Spends money.

    ``minutes`` is any whole number from 1 to 15. ``instructions`` is what you ask of it in
    your own words (what to focus on, the tone, what to skip, who it is for). Asking again
    with other options makes a new overview and keeps the old one; the same options and a
    current overview cost nothing (unless ``force``).

    ``also`` (more document ids) asks for ONE overview of all of them together, as the page
    does for a pick: their text is put in one document (made when the worker starts the job),
    and the same documents at the same versions reuse it. ``force`` then does not apply.
    """
    from annals import overview
    from annals.config import MAX_AGGREGATE_BYTES

    store, requests = _overviews_here(target=target, to=to)
    if not also:
        return overview.request(
            store,
            requests,
            doc_id,
            minutes=minutes,
            instructions=instructions,
            force=force,
        )
    if force:
        raise ValueError(
            "--force asks again for one document's overview; it does not apply to --also"
        )
    ids = list(dict.fromkeys(_parse_ref(i)[1] for i in [doc_id, *_as_list(also)]))
    docs = [store.meta(i) for i in ids]
    if binned := [m["id"] for m in docs if m.get("in_trash")]:
        raise ValueError(f"in the bin, so not combined: {', '.join(binned)}")
    if len(docs) == 1:  # the same document twice: the ordinary overview, reused
        return overview.request(
            store, requests, ids[0], minutes=minutes, instructions=instructions
        )
    return overview.request_combined(
        store,
        requests,
        docs,
        title=f"{len(docs)} documents together",
        minutes=minutes,
        instructions=instructions,
        max_bytes=MAX_AGGREGATE_BYTES,
    )


def overview_state(
    doc_id: str, *, target: str | None = None, to: str | None = None
) -> dict[str, Any]:
    """Where a document's spoken overview stands (not asked for, queued, made, failed), without asking for one.

    Poll this after ``annals listen``. For a combined overview (``listen --also``) give the
    combined document's id once the worker has made it; until then ``listen`` returns the state.
    """
    from annals import overview

    store, requests = _overviews_here(target=target, to=to)
    return overview.state_of(store, requests, store.meta(_parse_ref(doc_id)[1]))


def listen_work(
    *, command: str = "", target: str | None = None, to: str | None = None
) -> dict[str, Any]:
    """Fulfil the queued overview requests, one at a time (a timer runs this on the server).

    ``command`` makes one overview, with {source}, {minutes}, {out}, {url} and {instructions} filled in; by default,
    ``$ANNALS_OVERVIEW_COMMAND``.
    """
    from annals import overview

    store, requests = _overviews_here(target=target, to=to)
    settings = load_settings(target=target, to=to)
    return {
        "results": overview.work(
            store,
            requests,
            command=command or None,
            doc_url=lambda doc_id: _doc_url(settings, doc_id),
        )
    }


def listen_down(
    reason: str = "",
    *,
    link: str = "",
    clear: bool = False,
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Say why spoken overviews cannot be made, and where that is being fixed; or clear it.

    With nothing given, shows the current state. The Audio tab then shows the reason and the
    link instead of a Try again that cannot work, e.g.
    ``annals listen-down "the server's login expired" --link <issue url>``. The worker finds
    out by itself too, and clears it on the next success; ``--clear`` clears it now and
    queues every request that waited.
    """
    from annals import overview

    _, requests = _overviews_here(target=target, to=to)
    if clear:
        return {"down": None, "queued": overview.mark_up(requests)}
    if reason or link:
        overview.mark_down(requests, reason, link=link or None)
    return {"down": overview.maker_down(requests)}


# -- highlights: the passages a reader kept (annals.highlights) ---------------------------


def _highlight_reader(store: DocStore, reader: str | None) -> str | None:
    """Whose highlights a verb is about: the one named, else the only reader who has any.

    ``ANNALS_HIGHLIGHTS_READER`` names the reader an agent surface answers for. ``None``
    when nobody has any yet. With several readers and none named, a ``ValueError`` says so
    (without naming them): one reader's notes are never mixed with another's, nor shown unasked.
    """
    from annals import highlights as hl

    reader = reader or os.environ.get(hl.ENV_READER)
    if reader:
        return reader.strip().lower()
    known = hl.readers(store.target)
    if len(known) > 1:
        # how many, not who: a sign-in address is not for whoever happens to ask
        raise ValueError(
            f"{len(known)} readers have highlights: say whose with --reader (the address "
            f"they sign in with), or set {hl.ENV_READER}"
        )
    return known[0] if known else None


def _highlight_records(settings: Settings, reader: str | None):
    """``(reader, their highlight store)``, for a change. Changes are made where the
    documents are (the server locks its files; a write from another machine would not), so
    this refuses a remote target or an outbox, and asks for ``reader`` when it cannot tell."""
    from annals import highlights as hl
    from annals.target import LocalTarget

    store = _store(settings)
    if settings.outbox or not isinstance(store.target, LocalTarget):
        raise ValueError(
            "highlights are changed where the documents are kept: this target is not local "
            "(or is an outbox). Run this on that machine (ssh <host> annals ...), or use the page"
        )
    who = _highlight_reader(store, reader)
    if who is None:
        raise ValueError(
            "say whose highlights with --reader (the address they sign in with): "
            "nobody has any yet"
        )
    return who, hl.for_reader(store.target.root)(who).records


def _highlight_row(
    settings: Settings, record: dict[str, Any], reader: str
) -> dict[str, Any]:
    """A highlight as a verb prints it: the record, whose it is, and ``url``, its page opened on it."""
    from annals import highlights as hl

    link = hl.href(record)
    row = {**record, "reader": reader}
    if link:
        row["url"] = f"{settings.base_url}/{link}"
    return row


def _highlight_source(store: DocStore, doc: str, file: str | None) -> dict[str, Any]:
    """The page a highlight is on, as the document's page names it: the document, or one file of it."""
    from urllib.parse import quote

    meta = _document_meta(store, doc)
    title = meta.get("title") or meta["id"]
    if not file:
        return {"id": meta["id"], "title": title, "url": f"d/{meta['id']}"}
    if file not in (meta.get("files") or []):
        raise ValueError(f"{meta['id']} has no file {file!r}")
    return {
        "id": f"{meta['id']}?f={file}",
        "title": f"{file.rsplit('/', 1)[-1]} · {title}",
        "url": f"d/{meta['id']}?f={quote(file, safe='')}",
    }


def highlights(
    q: str = "",
    *,
    doc: str | None = None,
    tag: str | None = None,
    reader: str | None = None,
    limit: int = 50,
    target: str | None = None,
    base_url: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """List or search the highlights a reader kept on documents' pages, newest first.

    A highlight is a passage of a document kept with a name, a note (``comment``) and tags;
    one whose ``target.whole`` is true and ``target.part`` is ``title`` keeps the whole
    document (a favourite). ``q``: words that must all appear in the name, the passage, the
    note, the tags or the document's title. ``doc`` (an id or a link) keeps one document's
    (its files' included), ``tag`` one tag's. ``reader`` is whose (the address they sign in
    with); it may be left out when one reader has highlights. Each row has ``reader`` and
    ``url``, the page opened on the passage. Returns ``{highlights, total, reader}``;
    ``total`` counts matches before ``limit``.
    """
    from annals import highlights as hl

    settings = _readable(load_settings(target=target, base_url=base_url, to=to))
    store = _store(settings)
    who = _highlight_reader(store, reader)
    found = hl.search(hl.read_records(store.target, who), q, tag=tag) if who else []
    if doc:
        doc_id = _parse_ref(doc)[1]
        found = [
            r
            for r in found
            if str((r.get("target") or {}).get("source", {}).get("id", "")).split(
                "?f="
            )[0]
            == doc_id
        ]
    return {
        "highlights": [
            _highlight_row(settings, r, who) for r in found[: max(0, limit)]
        ],
        "total": len(found),
        "reader": who,
    }


def highlight_add(
    doc: str,
    exact: str,
    *,
    file: str | None = None,
    prefix: str = "",
    suffix: str = "",
    name: str | None = None,
    comment: str = "",
    tags: str = "",
    color: str | None = None,
    whole: bool = False,
    reader: str | None = None,
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Keep a passage of a document as a highlight, as selecting it on the page does.

    ``doc`` is the document's id or link; ``file`` names one file of it (as its page's
    ``?f=`` does) when the passage is not in its main text. ``exact`` is the passage word for
    word as the page shows it (rendered text, not markdown marks); ``prefix`` and ``suffix``
    (the text just before and after) tell two identical passages apart. ``whole`` keeps the
    document itself by its title (``exact`` is then the title, or anything). ``name``
    defaults to ``<title>-highlight-<n>``; ``tags`` is comma separated; ``color`` is one of
    yellow, green, blue, pink, orange, purple. Run where the documents are kept; ``reader``
    is whose (needed until one reader, and only one, has highlights). Returns
    ``{highlight}``, with its ``url``.
    """
    from annals import highlights as hl

    settings = load_settings(target=target, to=to)
    who, records = _highlight_records(settings, reader)
    if whole and file:
        raise ValueError(
            "a file of a document has no title of its own to keep: drop --file or --whole"
        )
    data = {
        "target": {
            "source": _highlight_source(_store(settings), doc, file),
            "part": "title" if whole else hl.DEFAULT_PART,
            "quote": {
                "exact": exact,
                "prefix": prefix or None,
                "suffix": suffix or None,
            },
            "whole": whole,
        },
        "name": name,
        "comment": comment,
        "tags": [t for t in tags.split(",") if t.strip()],
        "color": color,
    }
    return {"highlight": _highlight_row(settings, hl.add(records, data), who)}


def highlight_edit(
    highlight_id: str,
    *,
    name: str | None = None,
    comment: str | None = None,
    tags: str | None = None,
    color: str | None = None,
    reader: str | None = None,
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Change a highlight's name, note, tags or colour; its passage never changes.

    Only what is given changes: ``comment ""`` clears the note, ``tags ""`` the tags,
    ``color default`` goes back to the reader's default colour. Run where the documents are
    kept. Returns ``{highlight}``.
    """
    from annals import highlights as hl

    settings = load_settings(target=target, to=to)
    patch: dict[str, Any] = {}
    if name is not None:
        patch["name"] = name
    if comment is not None:
        patch["comment"] = comment
    if tags is not None:
        patch["tags"] = [t for t in tags.split(",") if t.strip()]
    if color is not None:
        patch["color"] = None if color == "default" else color
    if not patch:
        raise ValueError("nothing to change: give --name, --comment, --tags or --color")
    who, records = _highlight_records(settings, reader)
    try:
        record = hl.edit(records, highlight_id, patch)
    except KeyError:
        raise ValueError(f"no highlight with id {highlight_id}") from None
    return {"highlight": _highlight_row(settings, record, who)}


def highlight_remove(
    highlight_id: str,
    *,
    reader: str | None = None,
    target: str | None = None,
    to: str | None = None,
) -> dict[str, Any]:
    """Delete a highlight. Returns ``{removed}``, the highlight as it was.

    Run where the documents are kept. Nothing brings it back but adding it again.
    """
    from annals import highlights as hl

    settings = load_settings(target=target, to=to)
    who, records = _highlight_records(settings, reader)
    try:
        gone = hl.remove(records, highlight_id)
    except KeyError:
        raise ValueError(f"no highlight with id {highlight_id}") from None
    return {"removed": {**gone, "reader": who}}


_dispatch_funcs[:] = [
    publish,
    ls,
    show,
    answers,
    trash,
    restore,
    purge,
    rename,
    tag,
    group,
    groups,
    aggregate,
    bundle_html,
    export,
    references,
    shareable,
    copy,
    still_open,
    share,
    shares,
    feedback,
    unshare,
    token_new,
    tokens,
    token_revoke,
    configure,
    serve,
    page_shell,
    listen,
    overview_state,
    listen_work,
    listen_down,
    highlights,
    highlight_add,
    highlight_edit,
    highlight_remove,
]


#: what a function does to the world, least to most: a surface serves the levels its caller
#: allows. ``read`` changes nothing; ``write`` changes the store or a setting and can be undone
#: or repeated; ``file`` writes a path on the machine that runs it; ``destructive`` cannot be
#: undone; ``spend`` costs money or queues work that does; ``server`` is run by a server or a
#: timer, never by a caller; ``credential`` mints or revokes a credential, which a caller
#: (an agent) must not do for itself.
EFFECTS = {
    "publish": "write",
    "ls": "read",
    "show": "read",
    "answers": "read",
    "trash": "write",
    "restore": "write",
    "purge": "destructive",
    "rename": "write",
    "tag": "write",
    "group": "write",
    "groups": "read",
    "aggregate": "file",
    "bundle_html": "file",
    "references": "read",
    "export": "file",
    "shareable": "read",
    "copy": "write",
    "still_open": "read",
    "share": "write",
    "shares": "read",
    "feedback": "read",
    "unshare": "write",
    "token_new": "credential",
    "tokens": "read",
    "token_revoke": "credential",
    "configure": "write",
    "serve": "server",
    "page_shell": "server",
    "listen": "spend",
    "overview_state": "read",
    "listen_work": "server",
    "listen_down": "spend",
    "highlights": "read",
    "highlight_add": "write",
    "highlight_edit": "write",
    "highlight_remove": "destructive",
}
#: what an agent or a tool is offered unless its host asks for more (MCP reads this)
DFLT_EFFECTS = frozenset({"read", "write"})


def tools_with(effects: Container[str] = DFLT_EFFECTS) -> list[Any]:
    """The operations whose effect is in ``effects``, in the CLI's order: the list a caller-facing surface serves.

    >>> [f.__name__ for f in tools_with({"read"})]
    ['ls', 'show', 'answers', 'groups', 'references', 'shareable', 'still_open', 'shares', 'feedback', 'tokens', 'overview_state', 'highlights']
    """
    return [f for f in _dispatch_funcs if EFFECTS[f.__name__] in effects]
