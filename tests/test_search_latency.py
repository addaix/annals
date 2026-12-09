"""How long a search takes on a store of a long-running deployment: a bound, not a benchmark.

The regression this pins (2026-12-09): searches had become slow again (the first time is
the 2026-11-27 bug in ``test_search.py``). Each query lists every item before the index is
asked anything, and a store of ~2000 published documents and ~1800 folder files took
1-2 s per listing on a small server, ~80% of it in ``LocalTarget.read_metas`` (a
``pathlib`` glob, a ``realpath`` and a ``deepcopy`` per document). A warm query must stay
well under a second on a store this size, whatever grows it next.

The store is made on disk in the shapes the live one has (a ``meta.json`` of ~1 KB beside
a markdown body per document, a folder of markdown ledgers), so the test exercises the
real listing, the real index and the real catalog, not stand-ins.
"""

import json
import statistics
import time

import pytest

from annals.catalog import mk_catalog
from annals.search import IndexedSearch
from annals.sources import FolderSource
from annals.store import DocStore
from annals.target import LocalTarget

#: a store of a long-running deployment (2026-12-09: ~2000 documents, ~1800 ledgers)
N_DOCS = 2000
N_LEDGERS = 1800
#: a warm query (index built, listing caches filled) on that store, in seconds. Before the
#: fix it took ~1 s on the server and ~0.45 s on a laptop; after, ~0.1 s on a laptop.
WARM_QUERY_S = 0.3
#: the median of this many warm queries is what is bounded (one slow run is noise)
RUNS = 5


def _meta(i: int) -> dict:
    doc_id = f"20261201-{i:06d}-report-number-{i}-{i:04x}"
    body = f"report-{i}.md"
    return {
        "id": doc_id,
        "title": f"Report number {i} on the fleet" + (" oinq" if i % 97 == 0 else ""),
        "kind": "md",
        "main": body,
        "files": [body],
        "tags": ["fleet"] if i % 3 else [],
        "source": {
            "host": "a-host.local",
            "cwd": "/home/someone/proj",
            "session_url": f"https://example.com/session/{i}",
            "session": f"session-{i % 40}",
        },
        "created": f"2026-12-01T{i // 3600 % 24:02d}:{i // 60 % 60:02d}:{i % 60:02d}+00:00",
        "size": 5000,
        "sizes": {body: 5000},
        "excerpt": "Sources: session ledgers, issues and the roster. " * 4,
        "sessions": [{"name": f"session-{i % 40}", "url": f"https://example.com/s/{i}"}],
    }


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    root = tmp_path_factory.mktemp("store")
    for i in range(N_DOCS):
        meta = _meta(i)
        doc = root / "docs" / meta["id"]
        doc.mkdir(parents=True)
        (doc / "meta.json").write_text(json.dumps(meta, indent=1))
        (doc / meta["main"]).write_text(f"# {meta['title']}\n\n" + "Some words. " * 40)
    ledgers = root / "ledgers"
    for i in range(N_LEDGERS):
        folder = ledgers / ("mac" if i % 2 else "tw")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"session-{i}.md").write_text(
            f"# session-{i}\n\nWhat it did today, in a few lines.\n" * 20
        )
    cat = mk_catalog(
        DocStore(LocalTarget(root)),
        sources={"ledgers": FolderSource(ledgers, name="ledgers")},
        search=IndexedSearch(root / "index.sqlite"),
    )
    assert len(cat.rows("oinq")) == len(range(0, N_DOCS, 97))  # builds the index
    return cat


def _median_s(fn) -> float:
    times = []
    for _ in range(RUNS):
        t = time.perf_counter()
        fn()
        times.append(time.perf_counter() - t)
    return statistics.median(times)


def test_a_warm_query_on_a_store_the_owners_size_is_fast(catalog):
    took = _median_s(lambda: catalog.rows("oinq"))
    assert took < WARM_QUERY_S, f"a warm query took {took:.2f} s (bound {WARM_QUERY_S} s)"


def test_listing_every_item_is_most_of_a_query_and_is_fast(catalog):
    """The listing is the floor under every query: bound it on its own, so a slow
    listing is named as such rather than hidden in the search."""
    took = _median_s(lambda: catalog.rows(""))
    assert took < WARM_QUERY_S, f"listing took {took:.2f} s (bound {WARM_QUERY_S} s)"


def test_warming_fills_the_listing_and_the_index_before_the_first_query(tmp_path):
    """``mk_api(warm=True)``: the first search after a start costs what the next one does."""
    from annals.api import _warm_in_background

    root = tmp_path / "store"
    for i in range(50):
        meta = _meta(i)
        doc = root / "docs" / meta["id"]
        doc.mkdir(parents=True)
        (doc / "meta.json").write_text(json.dumps(meta))
        (doc / meta["main"]).write_text(f"# {meta['title']}\n\nbody words")
    search = IndexedSearch(root / "index.sqlite")
    cat = mk_catalog(DocStore(LocalTarget(root)), sources={}, search=search)
    _warm_in_background(cat).join(timeout=60)
    assert search.sync(cat.rows(), lambda row: "") == 0  # nothing left to index
    assert [r["id"] for r in cat.rows("oinq")] == [_meta(0)["id"]]
