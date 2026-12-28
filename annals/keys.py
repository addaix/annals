"""Does a page hold a key or a token? Said when it is published, asked before others can open it.

:func:`look` reads the text files of a document and gives, for each thing that looks like a
credential, the file, the line and the kind, and never the thing itself: no result, message
or error made here holds any of the text.

What a wrong answer costs is not the same in the two places it is used, so neither is what
counts (:data:`DOUBTFUL`, :class:`Within`):

==================  ==============================  =======================================
..                  a false alarm                   a miss
==================  ==============================  =======================================
publishing          one line, that is read less     small: only the owner reads the page,
                    each time it is wrong           and it is looked at again when shared
a share, a room, a  one question to answer          large: the key is out, and has to be
new version that a                                  replaced
live link opens
==================  ==============================  =======================================

The scanner is a function from a text to ``(kind, offset)`` pairs. By default it is
openloops' ``find_credentials`` (``pip install 'annals[scan]'``); without it nothing is
looked at, and a share says so.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import NamedTuple

from annals.store import META, VERSIONS, DocStore, kind_of, visible_text

#: finds what looks like a credential in a text: the kind of each, and where it begins
Scanner = Callable[[str], Iterable[tuple[str, int]]]

#: kinds that are as often an example, or no secret at all, as a key: asked about before a
#: page opens to others, not worth a line each time one is published. Any other kind, also
#: one of a scanner we do not know, is likely a key.
DOUBTFUL = frozenset({"secret_assignment", "url_inline_password", "json_web_token"})


class Within(NamedTuple):
    """How much of a document is looked at: the largest file, and the seconds for it all."""

    file_bytes: int
    seconds: float


#: nobody waits for this one: the time is the limit
PUBLISHING = Within(file_bytes=32_000_000, seconds=8)
#: a person, or an agent, is about to hand the page to others
OPENING = Within(file_bytes=32_000_000, seconds=30)

#: a text is read in pieces, so that the time can be watched. Each piece is read with some of
#: the text on either side, so that nothing is cut in two (in characters)
PIECE, BEFORE, AFTER = 200_000, 200, 8_000
#: files that hold no text, by :func:`annals.store.kind_of` (an svg is a text all the same)
_NO_TEXT = frozenset({"image", "video", "audio", "pdf"})
#: a picture, a sound or a font written in a page: long, on one line, and no text
_INLINE = re.compile(
    rb"data:(?:image|audio|video|font)/[\w.+-]+(?:;[\w=-]+)*;base64,[A-Za-z0-9+/=]{1000,}"
)
#: what a :class:`Key` says instead of a file, when it is not in a file's text
TITLE, NAME = "the title or a tag", "the name of a file"
#: how many places, or files, one message names
MAX_NAMED = 5


@dataclass(frozen=True)
class Key:
    """What looks like a key: where it is and of what kind, never what it says. ``line`` is 0
    when it is not in a file's text but in its name, or in the page's title."""

    file: str
    line: int
    kind: str
    doc: str = ""

    @property
    def likely(self) -> bool:
        """Whether it is a key more often than not."""
        return self.kind not in DOUBTFUL

    def __str__(self) -> str:
        where = f" of {self.doc}" if self.doc else ""
        line = f", line {self.line}" if self.line else ""
        return f"{self.file}{where}{line} ({self.kind})"


@dataclass(frozen=True)
class Look:
    """What was found, and which files were not read: ``too_much`` are those over a limit
    or that could not be read,
    ``no_text`` are pictures and the like. ``scanned`` is false when there is no scanner."""

    keys: tuple[Key, ...] = ()
    too_much: tuple[str, ...] = ()
    no_text: tuple[str, ...] = ()
    scanned: bool = True

    def __add__(self, other: Look) -> Look:
        def both(field: str) -> tuple:
            return tuple(dict.fromkeys(getattr(self, field) + getattr(other, field)))

        scanned = self.scanned and other.scanned
        return Look(both("keys"), both("too_much"), both("no_text"), scanned)

    @property
    def cut_short(self) -> str | None:
        """What to say of the files that a limit kept from being read; ``None`` for none."""
        if not self.too_much:
            return None
        return f"not checked for keys and tokens (too large, unreadable, or out of time): {listed(self.too_much)}"

    @property
    def unread(self) -> str | None:
        """What to say, to who opens it to others, of everything that was not read."""
        if not self.scanned:
            return "not checked for keys and tokens: that needs `pip install 'annals[scan]'`"
        said = [self.cut_short] if self.too_much else []
        if self.no_text:
            said.append(
                f"not checked for keys and tokens (not text): {listed(self.no_text)}"
            )
        return "; ".join(said) or None


class KeysFound(ValueError):
    """A page that others are about to be able to open looks like it holds a key.

    ``reason`` says where and of what kind; each surface words the way past it (the message
    adds the command line's and the API's).
    """

    def __init__(self, seen: Look, *, opened_by: str):
        self.seen = seen
        also = f" Also {seen.unread}." if seen.unread else ""
        if any(key.file == TITLE and key.doc for key in seen.keys):
            also = (
                " If it is in a page's title, rename the page; if it was in its first title, "
                f"publish it anew, since the link keeps those words.{also}"
            )
        self.reason = (
            f"refused: what looks like a key or a token is in {listed(seen.keys)}, and "
            f"{opened_by}. Take it out, and replace it if it was ever outside.{also}"
        )
        super().__init__(
            f"{self.reason} If it is no secret: --allow-keys (command line), "
            "allow_keys (API, MCP)."
        )


def listed(things: Iterable[object]) -> str:
    """``things`` in one line, the first :data:`MAX_NAMED` of them."""
    names = [str(x) for x in things]
    more = f" and {len(names) - MAX_NAMED} more" if len(names) > MAX_NAMED else ""
    return "; ".join(names[:MAX_NAMED]) + more


def default_scanner() -> Scanner | None:
    """openloops' scanner, or ``None`` where it is not installed."""
    try:
        from openloops.egress import find_credentials
    except ImportError:
        return None
    return find_credentials


class File(NamedTuple):
    """A file to look at: its size is known before it is read. ``doc`` is the document it is
    of, to be named with it."""

    name: str
    size: int
    read: Callable[[], bytes]
    doc: str = ""


def files_in(folder: Path) -> Iterator[File]:
    """The files of the document in ``folder``, its earlier versions' too, without the
    records annals keeps of them."""
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if path.is_symlink() or not path.is_file():
            continue
        if path.name == META and (len(rel.parts) == 1 or is_past(rel, depth=3)):
            continue
        yield File(rel.as_posix(), path.stat().st_size, path.read_bytes)


def is_past(rel: str | Path, *, depth: int | None = None) -> bool:
    """Whether the file ``rel`` of a document is one of an earlier version's."""
    parts = Path(rel).parts
    return parts[0] == VERSIONS and depth in (None, len(parts))


def files_in_docs(store: DocStore, docs: Mapping[str, Iterable[str]]) -> Iterator[File]:
    """The files that ``docs`` names, by document, of those in ``store``."""
    for doc_id, files in docs.items():
        base = store.doc_rel(doc_id)
        for rel, size in store.target.file_sizes(base, list(files)).items():
            read = partial(store.target.read_bytes, f"{base}/{rel}")
            yield File(rel, size, read, doc_id)


def words_of(title: str, tags: Iterable[str] = (), *, doc: str = "") -> File:
    """A page's title and tags, which its readers see too, as a file to look at."""
    text = "\n".join([*_spellings(str(title or "")), *tags]).encode()
    return File(TITLE, len(text), lambda: text, doc)


#: the end of a key, as a word of a title: long, unbroken and with a digit
_LONG = r"(?=[^\W_]*\d)[^\W_]{20}"


def _spellings(title: str) -> list[str]:
    """``title``, what it was if it was made from a file's name, where a space stands for an
    underscore (only before a long word, as the end of a key is), and what it is with the
    words that an underscore glues to a key apart.

    >>> _spellings("API token: what changed")
    ['API token: what changed']
    >>> _spellings("the abc def " + "x1" * 10)[1:]
    ['the abc def_x1x1x1x1x1x1x1x1x1x1', 'the abc_def_x1x1x1x1x1x1x1x1x1x1']
    """
    apart = title.replace("_", " ")
    one = re.sub(rf"(?<=\w) (?={_LONG})", "_", apart)
    two = re.sub(rf"(?<=\w) (?=[^\W_]+_{_LONG})", "_", one)
    return list(dict.fromkeys([title, apart, one, two]))


def look(
    files: Iterable[File],
    *,
    within: Within | None = None,
    scan: Scanner | None = None,
) -> Look:
    """Look for keys in ``files``, the smallest first, for as long as ``within`` allows
    (:data:`OPENING` unless given).

    ``scan`` is the scanner (:func:`default_scanner` unless given).

    >>> page = File("a.md", 11, lambda: b"one\\ntwo KEY")
    >>> def scan(text):
    ...     return [("some_key", text.index("KEY"))] if "KEY" in text else []
    >>> look([page], scan=scan).keys
    (Key(file='a.md', line=2, kind='some_key', doc=''),)
    """
    scan = scan or default_scanner()
    if scan is None:
        return Look(scanned=False)
    within = within or OPENING
    until = time.monotonic() + within.seconds
    keys: dict[Key, None] = {}
    unchecked, no_text = [], []
    for name, size, read, doc in sorted(files, key=lambda f: f.size):
        shown = name
        try:
            in_name = [k for spelled in _spellings(name) for k, _ in scan(spelled)]
        except Exception:  # noqa: BLE001 - it will fail on the text too, and that is told
            in_name = []
        if in_name:  # so its name is told nowhere
            shown = "a file with such a name"
            keys.update((Key(NAME, 0, kind, doc), None) for kind in in_name)
        where = f"{shown} of {doc}" if doc else shown
        if kind_of(name) in _NO_TEXT and not name.lower().endswith(".svg"):
            no_text.append(where)
            continue
        if size > within.file_bytes or time.monotonic() >= until:
            unchecked.append(where)
            continue
        try:
            text = _text_of(read())
            found, whole = _scan_in_pieces(text or "", scan, until=until)
        except Exception:  # noqa: BLE001 - whatever failed, this file was not checked
            unchecked.append(where)
            continue
        if text is None:
            no_text.append(where)
            continue
        for line, kinds in _by_line(text, found).items():
            line = 0 if name == TITLE else line
            keys.update((Key(shown, line, kind, doc), None) for kind in kinds)
        if not whole:
            unchecked.append(where)
    return Look(tuple(keys), tuple(unchecked), tuple(no_text))


def holds_key(title: str) -> bool:
    """Whether ``title`` holds what is likely a key: it is then told and linked nowhere."""
    return any(key.likely for key in look([words_of(title)]).keys)


#: why a key in a room matters, as :class:`KeysFound` says it
ROOM_OPENS = "a room shows what it holds to people outside"


def refuse_title(title: str, *, opened_by: str) -> str | None:
    """``ValueError`` for a ``title`` that others are about to read (``opened_by`` says why)
    and that may hold a key, also a doubtful one: another title is easily given. It is looked
    at as it will be shown. Returns what to say when it could not be looked at."""
    seen = look([words_of(visible_text(str(title or "")))])
    if seen.keys:
        kinds = listed(dict.fromkeys(key.kind for key in seen.keys))
        raise ValueError(
            f"the title may hold a key or a token ({kinds}), and {opened_by}: give another"
        )
    return f"the title was {seen.unread}" if seen.unread else None


def safe_name(name: str) -> str:
    """``name``, a title or the name of a file, as a message may say it.

    >>> safe_name("a.md")
    'a.md'
    """
    return "(a name that looks like a key)" if look([words_of(name)]).keys else name


def _text_of(raw: bytes) -> str | None:
    """``raw`` as text, whatever a stray byte says, without the pictures written in it;
    ``None`` when it is none."""
    raw = _INLINE.sub(b"", raw)
    if raw.startswith((b"\xff\xfe\0\0", b"\0\0\xfe\xff")):
        return raw.decode("utf-32", errors="replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    return None if b"\0" in raw[:8192] else raw.decode("utf-8", errors="replace")


def _by_line(text: str, found: list[tuple[str, int]]) -> dict[int, list[str]]:
    """The kinds ``found``, by the number of their line. What a line holds for sure stands
    for what else it may be. The text is gone through once, however many there are."""
    lines: dict[int, list[str]] = {}
    line, done = 1, 0
    for kind, at in sorted(found, key=lambda hit: hit[1]):
        line, done = line + text.count("\n", done, at), at
        lines.setdefault(line, []).append(kind)
    return {n: [k for k in ks if k not in DOUBTFUL] or ks for n, ks in lines.items()}


def _scan_in_pieces(
    text: str, scan: Scanner, *, until: float
) -> tuple[list[tuple[str, int]], bool]:
    """The hits of ``scan``, by their place in ``text``, and whether it was all read."""
    found = []
    for at in range(0, len(text), PIECE):
        if at and time.monotonic() >= until:
            return found, False
        start = max(0, at - BEFORE)
        piece = text[start : at + PIECE + AFTER]
        found += [
            (kind, start + i) for kind, i in scan(piece) if at <= start + i < at + PIECE
        ]
    return found, True
