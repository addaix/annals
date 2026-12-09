"""Search by meaning: the page's full-text search fused with an ``ir`` corpus of the documents.

``mk_api(search=IrSearch())`` (or ``ANNALS_SEARCH_CORPUS=annals`` for a served annals, see
:func:`annals.search.default_search`) answers "when does the last bus leave" with the page
titled "Evening timetable for the harbour line". The corpus is built offline, by ``ir`` from
:mod:`annals.records` (``ir maintain``), never in the web process; this strategy only asks it.

The answer is the full-text hits (:class:`annals.search.IndexedSearch`, so a word being typed
still matches by prefix) and the corpus' hits fused by reciprocal rank (``ir.fuse_hits``),
cut to the rows passed in (a strategy never answers with a row it was not given: the bin, a
room's hidden documents). It degrades to the full-text answer alone when ``ir`` is not
installed, the corpus is missing or fails, it takes longer than ``timeout`` seconds, or the
query is a single word (still being typed: ``min_words``). Documents newer than the last
build have no meaning hits yet, and are found by their words.

``ir`` is an optional dependency (``annals[meaning]``), imported only when a query asks it.
``searcher`` is the seam: any ``(query, k) -> [hit]``, a hit having ``artifact_id`` (a
document id) and ``score``.

>>> fts = lambda q, rows, text_of: [rows[0]]
>>> rows = [{"key": "published:a", "id": "a"}, {"key": "published:b", "id": "b"}]
>>> hit = lambda i: type("H", (), {"artifact_id": i, "score": 1.0, "text": "", "metadata": {}, "source": None})()
>>> s = IrSearch(fallback=fts, searcher=lambda q, k: [hit("b"), hit("zz")], min_words=1)
>>> [r["id"] for r in s("harbour line", rows, None)]
['a', 'b']
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any

from annals.search import (
    IndexedSearch,
    SearchStrategy,
    TextOf,
    query_words,
)
from annals.sources import PUBLISHED, mk_key

log: logging.Logger = logging.getLogger(__name__)

#: the ``ir`` corpus annals' records are registered as
DFLT_CORPUS = "annals"
#: how many hits to ask the corpus for
DFLT_K = 50
#: a query of fewer words than this is a word still being typed: full-text search only
DFLT_MIN_WORDS = 2
#: seconds the corpus may take (the first query loads the embedding model) before the
#: full-text answer is given alone
DFLT_TIMEOUT_S = 3.0

Searcher = Callable[[str, int], Sequence[Any]]

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="annals-meaning")


def ir_searcher(corpus: str = DFLT_CORPUS, *, mode: str = "dense") -> Searcher:
    """A :data:`Searcher` over the ``ir`` corpus ``corpus``, opened on the first query."""
    opened: list[Any] = []

    def search(query: str, k: int) -> Sequence[Any]:
        import ir  # optional: annals[meaning]

        if not opened:
            opened.append(ir.open_corpus(corpus))
        return ir.search(opened[0], query, k=k, mode=mode)

    return search


class IrSearch:
    """Full-text search plus the meaning corpus, fused by rank (see the module docstring)."""

    def __init__(
        self,
        corpus: str = DFLT_CORPUS,
        *,
        fallback: SearchStrategy | None = None,
        searcher: Searcher | None = None,
        k: int = DFLT_K,
        min_words: int = DFLT_MIN_WORDS,
        timeout: float = DFLT_TIMEOUT_S,
    ):
        """Ask the ``ir`` corpus ``corpus`` (or ``searcher``) beside ``fallback`` (default: a
        new in-memory :class:`~annals.search.IndexedSearch`; pass the served one)."""
        self.fallback = fallback if fallback is not None else IndexedSearch()
        self.searcher = searcher or ir_searcher(corpus)
        self.k, self.min_words, self.timeout = k, min_words, timeout

    def forget(self, key: str) -> None:
        """Pass an item's removal on to the full-text index."""
        forget = getattr(self.fallback, "forget", None)
        if forget:
            forget(key)

    def sync(self, rows: Sequence[dict[str, Any]], text_of: TextOf) -> int:
        """Bring the full-text index up to date (what ``Catalog.warm`` asks of a strategy)."""
        sync = getattr(self.fallback, "sync", None)
        return sync(rows, text_of) if sync else 0

    def __call__(
        self, query: str, rows: Sequence[dict[str, Any]], text_of: TextOf
    ) -> list[dict[str, Any]]:
        """The rows matching ``query`` by words and by meaning, best first."""
        words = self.fallback(query, rows, text_of)
        if len(query_words(query)) < self.min_words:
            return words
        by_key = {r["key"]: r for r in rows}
        meaning = [
            by_key[k]
            for k in (mk_key(PUBLISHED, i) for i in self._ids(query))
            if k in by_key
        ]
        if not meaning:
            return words
        return _fuse(words, meaning)

    def _ids(self, query: str) -> list[str]:
        """The document ids the corpus ranks for ``query``, best first; ``[]`` when it cannot."""
        try:
            hits = _pool.submit(self.searcher, query, self.k).result(self.timeout)
        except FutureTimeout:
            log.warning("search by meaning: no answer in %.1f s; words only", self.timeout)
            return []
        except Exception as e:  # no ir, no corpus, a broken model: words still answer
            log.warning("search by meaning unavailable (%s: %s); words only", type(e).__name__, e)
            return []
        seen: dict[str, None] = {}
        for h in sorted(hits, key=lambda h: -float(h.score)):
            seen.setdefault(str(h.artifact_id), None)
        return list(seen)


def _fuse(*rankings: Sequence[dict[str, Any]], rrf_k: int = 60) -> list[dict[str, Any]]:
    """Reciprocal-rank fusion of ranked row lists: a row's score is the sum of
    ``1 / (rrf_k + rank)`` over the lists holding it; rows keep the first list's fields."""
    score: dict[str, float] = {}
    row: dict[str, dict[str, Any]] = {}
    for ranking in rankings:
        for rank, r in enumerate(ranking, start=1):
            score[r["key"]] = score.get(r["key"], 0.0) + 1.0 / (rrf_k + rank)
            row.setdefault(r["key"], r)
    out = []
    for key in sorted(score, key=lambda k: -score[k]):
        row[key]["score"] = score[key]
        out.append(row[key])
    return out
