"""How the catalog answers a query: the search strategies.

A strategy is a callable ``(query, rows, text_of) -> rows``: given every listed row (the
catalog has already listed them and overlaid the owner's tags) and a way to get an item's
full text, it returns the rows that match, best first, each with a ``snippet`` of the
text around the match and, when it ranks, a ``score`` (higher is better). The catalog
takes one as its ``search`` keyword (:class:`annals.catalog.Catalog`), so a smarter one
(semantic, hybrid, an agent that rewrites the query) plugs in at the same place.

Two ship here:

* :class:`IndexedSearch`, the default when the data root is on this machine: a SQLite
  FTS5 index kept on disk (``cache/search/index.sqlite`` under the data root). Each query
  brings it up to date first, re-reading only items whose stamp changed (their listed
  fields, and the ``stamp`` a source gives, else their time and size),
  so the first query after a restart costs one pass over the texts and every later one a
  few milliseconds. Matching is by word prefix with English stemming (``rate`` finds
  "rates" and "rated", not "separate"), every word required, ranked by BM25 with the
  title weighted most. When the words find nothing, a second index (the ``trigram``
  tokenizer) is asked for them as substrings: part of a word, a fragment of a dotted
  number (``1.2.3`` in ``v1.2.3``), CJK text inside a longer run.
* :func:`scan_search`, the index-free fallback (a remote data root, tests): every word
  must appear as a substring of the title, tags, session, excerpt, id or full text;
  newest first, as listed.
"""

from __future__ import annotations

import os
import hashlib
import logging
import re
import functools
import sqlite3
import threading
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Protocol

#: characters of context on each side of the first match, in a snippet
SNIPPET_CHARS = 90
#: tokens in an index snippet (FTS5's own window)
SNIPPET_TOKENS = 24
#: the best rows that get a snippet (each costs ~5 ms); the rest show their excerpt.
#: One page of the list (the page's ``LIST_PAGE``).
SNIPPET_ROWS = 60
#: the most rows a ranked query returns; the page shows a few dozen at a time
MAX_RESULTS = 500
#: column weights for BM25, in the order of :data:`_COLUMNS` (the title matters most)
DFLT_WEIGHTS = (10.0, 5.0, 2.0, 1.0, 1.0)
#: the index's columns: what a row is searched by
_COLUMNS = ("title", "tags", "meta", "excerpt", "body")
#: where index files live, under the data root (``<name>.sqlite``)
INDEX_DIR = "cache/search"
#: bumped when the schema or what is indexed changes: an old index is rebuilt
SCHEMA_VERSION = "4"
#: characters of the body kept around the match for rows past ``snippet_rows``
WINDOW_CHARS = 90
#: rows indexed per write transaction, so a first build never holds the lock for long
SYNC_BATCH = 200
#: the shortest word the trigram index can look up; a shorter one is a ``LIKE`` over it
TRIGRAM_MIN = 3
#: the oldest SQLite whose FTS5 has ``contentless_delete`` (what the trigram table needs)
SUBSTRINGS_MIN_SQLITE = (3, 43, 0)
#: bound variables per statement (SQLite's default limit is far above; this stays safe)
SQL_VARS = 500

TextOf = Callable[[dict[str, Any]], str]

log: logging.Logger = logging.getLogger(__name__)


class SearchStrategy(Protocol):
    """``(query, rows, text_of) -> matching rows, best first``.

    ``rows`` are what the reader may see (a strategy never answers with anything else);
    ``text_of(row)`` reads an item's full text. A strategy that keeps state about items
    may also have ``forget(key)``, which the catalog calls when an item is gone for good.
    """

    def __call__(
        self, query: str, rows: Sequence[dict[str, Any]], text_of: TextOf
    ) -> list[dict[str, Any]]:
        """The rows that match ``query``, best first; ``text_of(row)`` reads a row's full text."""


def query_words(q: str) -> list[str]:
    """The words of a query, lowercased: ``"Data  Rates"`` -> ``["data", "rates"]``."""
    return [w for w in q.lower().split() if w]


def snippet_around(
    text: str, words: Iterable[str], *, width: int = SNIPPET_CHARS
) -> str:
    """The text around the first occurrence of any of ``words``, on one line.

    >>> snippet_around("alpha beta gamma", ["beta"], width=6)
    'alpha beta g…'
    """
    low = text.lower()
    hits = [i for i in (low.find(w) for w in words) if i >= 0]
    if not hits:
        return ""
    i = min(hits)
    start, end = max(0, i - width), min(len(text), i + width)
    s = re.sub(r"\s+", " ", text[start:end]).strip()
    return ("…" if start else "") + s + ("…" if end < len(text) else "")


def _meta_text(row: dict[str, Any]) -> str:
    return " ".join([row.get("session", ""), row.get("id", ""), row.get("source", "")])


def scan_search(
    query: str, rows: Sequence[dict[str, Any]], text_of: TextOf
) -> list[dict[str, Any]]:
    """Every word a substring of the row's fields or full text; rows kept in their order.

    The full text is read only for rows whose fields lack a word.
    """
    words = query_words(query)
    if not words:
        return list(rows)
    out = []
    for row in rows:
        fields = " ".join(
            [
                row.get("title", ""),
                " ".join(row.get("tags", [])),
                row.get("session", ""),
                row.get("excerpt", ""),
                row.get("id", ""),
            ]
        ).lower()
        missing = [w for w in words if w not in fields]
        text = text_of(row) if missing else ""
        low = text.lower()
        if all(w in low for w in missing):
            row["snippet"] = snippet_around(text, words) if text else ""
            out.append(row)
    return out


def fts_query(q: str) -> str:
    """A user's words as an FTS5 query: every word required, each a prefix.

    Each word is quoted, so FTS5 syntax typed by the user (``AND``, ``-``, ``:``, quotes)
    is searched for as text, never run as an operator. Control characters are dropped,
    and so is a word with no letter or digit (the tokenizer would drop it anyway, and an
    empty phrase matches nothing), so a query of only punctuation is no query.

    >>> fts_query('data rates')
    '"data"* "rates"*'
    >>> fts_query('a"b NOT')
    '"a""b"* "not"*'
    >>> fts_query('  ... - *')
    ''
    """
    clean = "".join(ch for ch in q if ch.isprintable() or ch.isspace())
    words = [w for w in query_words(clean) if any(ch.isalnum() for ch in w)]
    return " ".join('"' + w.replace('"', '""') + '"*' for w in words)


def _indexed(row: dict[str, Any]) -> tuple[str, str, str, str]:
    """The listed fields the index holds besides the body: title, tags, meta, excerpt."""
    return (
        row.get("title", ""),
        " ".join(row.get("tags", [])),
        _meta_text(row),
        row.get("excerpt", ""),
    )


@functools.lru_cache(maxsize=1)
def _warn_no_substrings() -> None:
    """Say once that this SQLite is too old for the substring index (the word index still works)."""
    log.warning(
        "search: SQLite %s is older than %s: substring matching is off, words still work",
        sqlite3.sqlite_version,
        ".".join(map(str, SUBSTRINGS_MIN_SQLITE)),
    )


def _stamp(row: dict[str, Any]) -> str:
    """What changes when what is indexed does: every listed field the index holds (so two
    views of one item that show different fields never share an entry), and the source's
    own ``stamp`` for the body, else its time and size.

    The owner's tags are overlaid after listing and the title can be renamed, so neither
    changes a file: both are in the hash.
    """
    body = row.get("stamp") or f"{row.get('time', '')}|{row.get('size', '')}"
    fields = hashlib.sha1("\x1f".join(_indexed(row)).encode()).hexdigest()[:16]
    # the schema is in the stamp: a worker still running older code (a deploy in flight)
    # writes rows that lack a table the new code reads, and they must be redone
    return f"{SCHEMA_VERSION}|{body}|{row.get('updated', '')}|{fields}"


#: prefixed to a stamp whose text could not be read, so the next query tries again
_RETRY = "!"


def _window(text: str) -> str:
    s = re.sub(r"\s+", " ", text).strip()
    return f"…{s}…" if s else ""


class IndexedSearch:
    """A SQLite FTS5 index of every row's fields and text, synced per query by stamp.

    ``path`` is the index file (made on first use; ``":memory:"`` keeps it in memory).
    ``weights`` are BM25's per-column weights (title, tags, session/id/source, excerpt,
    text). ``max_results`` caps a ranked answer; the best ``snippet_rows`` carry FTS5's
    snippet, the rest a cheaper window of text around the query's longest word. Safe
    across threads (one sync at a time: queries that arrive during a sync wait for it
    rather than redo it) and across processes sharing the file (two web workers): every
    write is one short ``BEGIN IMMEDIATE`` transaction. If the index fails (a locked or
    damaged file), a query falls back to :func:`scan_search` rather than fail.
    ``substrings`` keeps a second, trigram index (text kept once, not twice: it is
    contentless) that finds a word's middle, ``1.2.3`` in ``v1.2.3``, CJK in a longer run,
    when no word matches; ``False`` skips it (a smaller, faster-to-build index).
    """

    def __init__(
        self,
        path: Path | str = ":memory:",
        *,
        weights: Sequence[float] = DFLT_WEIGHTS,
        max_results: int = MAX_RESULTS,
        snippet_tokens: int = SNIPPET_TOKENS,
        snippet_rows: int = SNIPPET_ROWS,
        substrings: bool = True,
    ):
        """Index in the SQLite file ``path`` (default: in memory); ``weights`` rank the fields, ``max_results`` caps the answer, ``snippet_tokens`` and ``snippet_rows`` size the snippets, and ``substrings`` also matches inside words."""
        if len(weights) != len(_COLUMNS):
            raise ValueError(f"weights: one per column {_COLUMNS}, got {len(weights)}")
        self.path: str = str(path)
        self.weights: tuple[float, ...] = tuple(float(w) for w in weights)
        self.max_results = max_results
        self.snippet_tokens = snippet_tokens
        self.snippet_rows = snippet_rows
        if substrings and sqlite3.sqlite_version_info < SUBSTRINGS_MIN_SQLITE:
            _warn_no_substrings()
            substrings = False
        self.substrings = substrings
        self._lock = threading.Lock()  # the connection
        self._syncing = threading.Lock()  # one sync at a time
        self._db: sqlite3.Connection | None = None

    @property
    def _tables(self) -> tuple[str, ...]:
        """The FTS5 tables an item is written to: by word, then (if kept) by substring."""
        return ("fts", "fts_sub") if self.substrings else ("fts",)

    # -- the connection ------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        if self._db is not None:
            return self._db
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        # autocommit mode: every write below opens its own BEGIN IMMEDIATE
        db = sqlite3.connect(
            self.path, check_same_thread=False, timeout=30, isolation_level=None
        )
        db.execute("PRAGMA busy_timeout=30000")
        if self.path != ":memory:":
            db.execute("PRAGMA journal_mode=WAL")
        with _write(
            db
        ):  # check and (re)create under the write lock: two workers race here
            version = None
            try:
                version = db.execute("SELECT v FROM info WHERE k='schema'").fetchone()
            except sqlite3.OperationalError:
                pass
            kept = None
            try:  # whether the substring table was made, written with the schema
                kept = db.execute("SELECT v FROM info WHERE k='substrings'").fetchone()
            except sqlite3.OperationalError:
                pass
            if (
                not version
                or version[0] != SCHEMA_VERSION
                or not kept
                or kept[0] != str(int(self.substrings))
            ):  # another setting made it: its tables are not these
                for table in ("fts", "fts_sub", "stamps", "info"):
                    db.execute(f"DROP TABLE IF EXISTS {table}")
                db.execute("CREATE TABLE info (k TEXT PRIMARY KEY, v TEXT)")
                db.execute("INSERT INTO info VALUES ('schema', ?)", (SCHEMA_VERSION,))
                db.execute(
                    "INSERT INTO info VALUES ('substrings', ?)",
                    (str(int(self.substrings)),),
                )
                # an item's id in ``stamps`` is its rowid in ``fts``
                db.execute(
                    "CREATE TABLE stamps "
                    "(id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, stamp TEXT)"
                )
                db.execute(
                    "CREATE VIRTUAL TABLE fts USING fts5("
                    + ", ".join(_COLUMNS)
                    + ", tokenize='porter unicode61 remove_diacritics 2')"
                )
                # the same text again, for substrings (consulted only when words fail)
                if self.substrings:
                    db.execute(
                        "CREATE VIRTUAL TABLE fts_sub USING fts5("
                        + ", ".join(_COLUMNS)
                        + ", content='', contentless_delete=1, tokenize='trigram')"
                    )
        self._db = db
        return db

    # -- keeping it current --------------------------------------------------------

    def sync(self, rows: Sequence[dict[str, Any]], text_of: TextOf) -> int:
        """(Re)index the rows whose stamp changed; returns how many.

        Nothing is dropped here: a query only ever answers with the rows it was given, so
        an item listed elsewhere (in the bin, behind a hiding store, or gone) simply does
        not come back. :meth:`forget` drops an item for good; the catalog calls it for
        each indexed item its source no longer has.
        """
        with self._syncing:
            with self._lock:
                have = dict(self._connect().execute("SELECT key, stamp FROM stamps"))
            changed = [r for r in rows if have.get(r["key"]) != _stamp(r)]
            for at in range(0, len(changed), SYNC_BATCH):
                self._index(changed[at : at + SYNC_BATCH], text_of)
            return len(changed)

    def _index(self, rows: Sequence[dict[str, Any]], text_of: TextOf) -> None:
        def read(row: dict[str, Any]) -> tuple[str, str]:
            try:
                return _stamp(row), text_of(row)
            except Exception:  # one unreadable item must not fail every search
                log.warning("search: could not read %s", row.get("key"), exc_info=True)
                return _RETRY + _stamp(row), ""

        # texts are read before the write transaction, so a slow read never holds it
        docs = [(r["key"], *read(r), *_indexed(r)) for r in rows]
        with self._lock:
            db = self._connect()
            with _write(db):
                for key, stamp, body, *fields in docs:
                    # an upsert: another worker may have indexed this key a moment ago
                    (rowid,) = db.execute(
                        "INSERT INTO stamps (key, stamp) VALUES (?, ?) ON CONFLICT(key) "
                        "DO UPDATE SET stamp=excluded.stamp RETURNING id",
                        (key, stamp),
                    ).fetchone()
                    for table in self._tables:
                        db.execute(f"DELETE FROM {table} WHERE rowid=?", (rowid,))
                        db.execute(
                            f"INSERT INTO {table} (rowid, " + ", ".join(_COLUMNS) + ") "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (rowid, *fields, body),
                        )

    def _keys(self) -> set[str]:
        """The key of every indexed item, listed now or not."""
        with self._lock:
            return {k for (k,) in self._connect().execute("SELECT key FROM stamps")}

    def forget(self, key: str) -> None:
        """Drop an item from the index (it is gone for good)."""
        self._forget_all([key])

    def _forget_all(self, keys: Iterable[str]) -> None:
        """:meth:`forget` for each of ``keys``, in one write."""
        with self._lock:
            db = self._connect()
            with _write(db):
                for key in keys:
                    found = db.execute(
                        "SELECT id FROM stamps WHERE key=?", (key,)
                    ).fetchone()
                    if found:
                        for table in self._tables:
                            db.execute(f"DELETE FROM {table} WHERE rowid=?", found)
                        db.execute("DELETE FROM stamps WHERE id=?", found)

    # -- the strategy --------------------------------------------------------------

    def __call__(
        self, query: str, rows: Sequence[dict[str, Any]], text_of: TextOf
    ) -> list[dict[str, Any]]:
        """The rows matching ``query`` according to the index, which is first brought up to date with ``rows``."""
        match = fts_query(query)
        if not match:
            return list(rows)
        try:
            self.sync(rows, text_of)
            return self._ranked(match, query, rows)
        except sqlite3.Error:
            log.exception("search: the index failed; scanning instead")
            return scan_search(query, rows, text_of)

    def _ranked(
        self, match: str, query: str, rows: Sequence[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        by_key = {r["key"]: r for r in rows}
        weights = ", ".join(map(str, self.weights))
        body = _COLUMNS.index("body")
        with self._lock:
            db = self._connect()
            ranked = db.execute(
                f"SELECT s.id, s.key, bm25(fts, {weights}) AS rank FROM fts "
                "JOIN stamps s ON s.id = fts.rowid WHERE fts MATCH ? ORDER BY rank",
                (match,),
            ).fetchall()
            # only the rows asked about (not the bin's, not another store's), capped
            kept = [(i, k, rank) for i, k, rank in ranked if k in by_key]
            by_word = bool(kept)
            if (
                not by_word and self.substrings
            ):  # no word matches: try them as substrings
                kept = self._substrings(db, query, weights, by_key)
            kept = kept[: self.max_results]
            # FTS5's snippet needs a word match; a substring hit gets the plain window
            cut = self.snippet_rows if by_word else 0
            best, rest = kept[:cut], kept[cut:]
            snips = dict(
                self._in(
                    db,
                    f"SELECT rowid, snippet(fts, {body}, '', '', '…', "
                    f"{int(self.snippet_tokens)}) FROM fts WHERE fts MATCH ? AND",
                    (match,),
                    [i for i, _, _ in best],
                )
            )
            # the rest: a plain window around the longest word (no tokenizing, cheap)
            word = max(query_words(query), key=len)
            snips.update(
                (i, _window(w))
                for i, w in self._in(
                    db,
                    f"SELECT rowid, substr({_COLUMNS[body]}, "
                    f"max(1, instr(lower({_COLUMNS[body]}), ?) - {WINDOW_CHARS}), "
                    f"{2 * WINDOW_CHARS}) FROM fts WHERE instr(lower({_COLUMNS[body]}), ?) AND",
                    (word, word),
                    [i for i, _, _ in rest],
                )
            )
        out = []
        for rowid, key, rank in kept:
            row = by_key[key]
            if rank is not None:
                row["score"] = -rank  # bm25 is lower-is-better; a score is not
            snip = snips.get(rowid)
            if snip:
                row["snippet"] = re.sub(r"\s+", " ", snip).strip()
            out.append(row)
        return out

    def _substrings(
        self, db, query: str, weights: str, by_key: dict[str, Any]
    ) -> list[tuple[Any, ...]]:
        """``(rowid, key, rank)`` of the rows holding every query word as a substring.

        A word of :data:`TRIGRAM_MIN` characters or more is asked of the trigram index; a
        shorter one is a ``LIKE`` over the word index's text. Only short words: no ranking
        (``rank`` is ``None``) and the rows come back in the order they were listed.
        """
        words = [w for w in query_words(query) if any(c.isalnum() for c in w)]
        long = [w for w in words if len(w) >= TRIGRAM_MIN]
        short = [w for w in words if len(w) < TRIGRAM_MIN]
        if not words:
            return []
        every = " || ' ' || ".join(_COLUMNS)
        like = [  # too short for a trigram: a scan of the word index's text
            "%" + re.sub(r"([%_\\])", r"\\\1", w) + "%" for w in short
        ]
        cond = " AND ".join(f"({every}) LIKE ? ESCAPE '\\'" for _ in like)
        if long:
            sql = (
                f"SELECT s.id, s.key, bm25(fts_sub, {weights}) FROM fts_sub "
                "JOIN stamps s ON s.id = fts_sub.rowid WHERE fts_sub MATCH ?"
            )
            args = [" ".join('"' + w.replace('"', '""') + '"' for w in long)]
            if like:
                sql += f" AND s.id IN (SELECT rowid FROM fts WHERE {cond})"
                args += like
            found = db.execute(sql + " ORDER BY 3", args).fetchall()
            return [(i, k, r) for i, k, r in found if k in by_key]
        found = db.execute(
            "SELECT s.id, s.key FROM fts JOIN stamps s ON s.id = fts.rowid WHERE "
            + cond,
            like,
        ).fetchall()
        order = {k: n for n, k in enumerate(by_key)}
        found = sorted((f for f in found if f[1] in by_key), key=lambda f: order[f[1]])
        return [(i, k, None) for i, k in found]

    @staticmethod
    def _in(
        db, sql: str, args: tuple[Any, ...], ids: list[int]
    ) -> list[tuple[Any, ...]]:
        """``sql`` (ending in ``AND``) restricted to ``rowid IN ids``, in chunks."""
        out = []
        for at in range(0, len(ids), SQL_VARS):
            chunk = ids[at : at + SQL_VARS]
            out += db.execute(
                f"{sql} rowid IN ({', '.join('?' * len(chunk))})", (*args, *chunk)
            ).fetchall()
        return out


class _write:
    """``with _write(db):`` one ``BEGIN IMMEDIATE`` transaction (the write lock taken up
    front, so a read-then-write never meets another process's write in between)."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, exc_type, *_):
        self.db.execute("ROLLBACK" if exc_type else "COMMIT")


#: a served annals that sets this to an ``ir`` corpus name (``annals``) also searches by meaning
ENV_MEANING_CORPUS = "ANNALS_SEARCH_CORPUS"


def default_search(data_root: Path | None, *, name: str = "index") -> SearchStrategy:
    """The index ``<data root>/cache/search/<name>.sqlite`` when the data root is on this
    machine, else the scan.

    The owner's index (``name="index"``) also searches by meaning when ``ANNALS_SEARCH_CORPUS``
    names the ``ir`` corpus built from :mod:`annals.records` (:mod:`annals.search_meaning`).
    """
    if data_root is None:
        return scan_search
    words = IndexedSearch(Path(data_root) / INDEX_DIR / f"{name}.sqlite")
    corpus = os.environ.get(ENV_MEANING_CORPUS, "").strip()
    if corpus and name == "index":
        from annals.search_meaning import IrSearch

        return IrSearch(corpus, fallback=words)
    return words
