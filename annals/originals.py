"""Originals: a pick's files, exactly as published, as one streamed ``.zip``.

One file (:mod:`annals.combine`) cannot hold audio or video, so a pick of originals has its
own form: one folder per document, named after its title, holding the document's files with
their published names. The zip is **streamed** (members are stored, since audio, video, PDFs
and images are already compressed), so the server never holds it whole; the size is known
before it starts (:func:`plan`), and a pick over the cap is refused with the cap in the
message (:class:`TooBig`), never started and abandoned half way.

>>> import io, zipfile
>>> from pathlib import Path
>>> import tempfile
>>> d = Path(tempfile.mkdtemp()); (d / "a.txt").write_text("hi")
2
>>> docs = [{"id": "x", "title": "My / doc", "files": ["a.txt"]}]
>>> p = plan(docs, path_of=lambda i, rel: d / rel)
>>> [e.arcname for e in p.entries], p.bytes
(['My doc/a.txt'], 2)
>>> zipfile.ZipFile(io.BytesIO(b"".join(stream(p)))).read("My doc/a.txt")
b'hi'
"""

from __future__ import annotations

from typing import Any
import io
import re
import time
import unicodedata
import zipfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 512 * 2**20  # a pick over this is refused; the page says how big it was
MAX_DOCS = 100  # the ids travel in the address of the download (about 70 characters each at most)
CHUNK = 256 * 1024
_FOLDER_MAX = 80
_UNSAFE = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]+')


class TooBig(ValueError):
    """The pick is over a cap; the message names the cap."""


@dataclass(frozen=True)
class Entry:
    """One file: where it is, its name in the zip, its size and modification time."""

    path: Path
    arcname: str
    size: int
    mtime: float


@dataclass(frozen=True)
class Plan:
    """What a zip will hold: the entries, their total size, and the documents they came from."""

    entries: tuple[Entry, ...]
    bytes: int
    docs: int


def folder_name(title: str, fallback: str) -> str:
    """A title as a folder name: no separators or control characters, no leading dots, bounded.

    >>> folder_name("Q3: plans / draft", "id1")
    'Q3 plans draft'
    >>> folder_name("  ..  ", "id1")
    'id1'
    >>> folder_name("con", "id1")
    'con_'
    """
    name = "".join(
        c for c in (title or "") if unicodedata.category(c) != "Cf"
    )  # invisible
    name = _UNSAFE.sub(" ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")[:_FOLDER_MAX].strip(" .")
    if name.split(".")[0].upper() in _RESERVED:  # a Windows device name
        name += "_"
    return name or fallback


_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def _same_folder(name: str) -> str:
    """What two folder names must differ in to be two folders on any file system."""
    return unicodedata.normalize("NFC", name).casefold()


def plan(
    docs: Iterable[Mapping[str, Any]],
    *,
    path_of: Callable[[str, str], Path],
    max_bytes: int | None = None,
    max_docs: int | None = None,
) -> Plan:
    """The files of ``docs`` (metas with ``id``, ``title``, ``files``) and their total size.

    ``path_of(doc_id, rel)`` finds a file on disk (and refuses one that is not the
    document's). Two documents with one title get ``title``, ``title (2)``... A file that is
    gone from disk is skipped. Over ``max_docs`` documents or ``max_bytes`` bytes: :class:`TooBig`.
    """
    docs = list(docs)
    max_bytes = MAX_BYTES if max_bytes is None else max_bytes
    max_docs = MAX_DOCS if max_docs is None else max_docs
    if len(docs) > max_docs:
        raise TooBig(f"at most {max_docs} documents at a time; pick fewer")
    used: set[str] = set()
    entries: list[Entry] = []
    total = 0
    for meta in docs:
        base = folder_name(meta.get("title") or "", meta["id"])
        folder, n = base, 1
        while (
            _same_folder(folder) in used
        ):  # twin titles, a title that is another's "x (2)", case
            n += 1
            folder = f"{base} ({n})"
        used.add(_same_folder(folder))
        for rel in meta.get("files") or ():
            try:
                path = path_of(meta["id"], rel)
                st = path.stat()
            except (OSError, LookupError, ValueError):
                continue
            total += st.st_size
            if total > max_bytes:
                raise TooBig(
                    f"over the {size_text(max_bytes)} limit; pick fewer documents"
                )
            entries.append(Entry(path, f"{folder}/{rel}", st.st_size, st.st_mtime))
    return Plan(tuple(entries), total, len(docs))


def size_text(n: float) -> str:
    """Bytes as the page says them.

    >>> size_text(512 * 2**20), size_text(1536)
    ('512 MB', '1.5 KB')
    """
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if n == int(n) else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} GB"


class _Sink(io.RawIOBase):
    """A write-only, unseekable buffer: what the zip writer produced since the last drain."""

    def __init__(self) -> None:
        self._chunks: list[bytes] = []
        self._pos = 0

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self._chunks.append(bytes(data))
        self._pos += len(data)
        return len(data)

    def tell(self) -> int:
        return self._pos

    def drain(self) -> bytes:
        out, self._chunks = b"".join(self._chunks), []
        return out


def stream(the_plan: Plan, *, chunk: int = CHUNK) -> Iterator[bytes]:
    """The zip of ``the_plan``, in pieces, a file at a time (nothing is held whole)."""
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as zf:
        for entry in the_plan.entries:
            info = zipfile.ZipInfo(
                entry.arcname, time.localtime(max(entry.mtime, 315532800))[:6]
            )
            info.compress_type = zipfile.ZIP_STORED
            try:
                src = entry.path.open("rb")
            except OSError:
                continue
            left = (
                entry.size
            )  # what was planned and stated: a file that grew since is cut there
            with src, zf.open(info, "w", force_zip64=True) as dest:
                while left > 0 and (block := src.read(min(chunk, left))):
                    left -= len(block)
                    dest.write(block)
                    if data := sink.drain():
                        yield data
            if data := sink.drain():
                yield data
    if data := sink.drain():
        yield data
