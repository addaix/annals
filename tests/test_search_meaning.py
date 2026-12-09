"""Search by meaning: words and an ir corpus fused, cut to the rows given, degrading to words."""

import time

from annals.search import IndexedSearch
from annals.search_meaning import IrSearch


def _row(i, title, text=""):
    return {"key": f"published:{i}", "id": i, "title": title, "tags": [], "time": "1", "excerpt": text, "text": text}


ROWS = [_row("bus", "Evening timetable for the harbour line", "ferry departures"), _row("tea", "Tea", "green tea")]


def _text(row):
    return row["text"]


class _Hit:
    def __init__(self, i, score=1.0):
        self.artifact_id, self.score = i, score


def test_a_meaning_hit_is_found_with_no_shared_word():
    s = IrSearch(fallback=IndexedSearch(), searcher=lambda q, k: [_Hit("bus")])
    assert s("when does the last bus leave", ROWS, _text)[0]["id"] == "bus"


def test_a_row_not_given_never_comes_back():
    s = IrSearch(fallback=IndexedSearch(), searcher=lambda q, k: [_Hit("binned"), _Hit("bus")])
    assert [r["id"] for r in s("last bus leave", ROWS, _text)] == ["bus"]


def test_words_and_meaning_fuse_and_a_one_word_query_is_words_only():
    calls = []

    def searcher(q, k):
        calls.append(q)
        return [_Hit("bus")]

    s = IrSearch(fallback=IndexedSearch(), searcher=searcher)
    assert [r["id"] for r in s("tea", ROWS, _text)] == ["tea"] and calls == []
    both = [r["id"] for r in s("green tea", ROWS, _text)]
    assert set(both) == {"bus", "tea"} and calls == ["green tea"]


def test_it_degrades_to_words_when_the_corpus_fails_or_is_slow():
    def broken(q, k):
        raise RuntimeError("no corpus")

    def slow(q, k):
        time.sleep(0.3)
        return [_Hit("bus")]

    for searcher in (broken, slow):
        s = IrSearch(fallback=IndexedSearch(), searcher=searcher, timeout=0.05)
        assert [r["id"] for r in s("green tea", ROWS, _text)] == ["tea"]


def test_ir_missing_is_not_an_error(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "ir", None)  # import ir -> ImportError
    s = IrSearch("annals", fallback=IndexedSearch())
    assert [r["id"] for r in s("green tea", ROWS, _text)] == ["tea"]


def test_the_env_var_turns_it_on_for_the_owners_index_only(tmp_path, monkeypatch):
    from annals.search import default_search

    monkeypatch.setenv("ANNALS_SEARCH_CORPUS", "annals")
    assert isinstance(default_search(tmp_path), IrSearch)
    assert isinstance(default_search(tmp_path, name="room"), IndexedSearch)
    monkeypatch.delenv("ANNALS_SEARCH_CORPUS")
    assert isinstance(default_search(tmp_path), IndexedSearch)


def test_a_weak_meaning_hit_is_dropped_so_a_nonsense_query_finds_nothing():
    s = IrSearch(fallback=IndexedSearch(), searcher=lambda q, k: [_Hit("bus", 0.1)])
    assert s("blorp zxq", ROWS, _text) == []


def test_one_meaning_search_at_a_time_and_a_cooloff_after_a_failure():
    import threading

    gate, started = threading.Event(), threading.Event()
    calls = []

    def blocked(q, k):
        calls.append(q)
        started.set()
        gate.wait(5)
        return [_Hit("bus")]

    s = IrSearch(fallback=IndexedSearch(), searcher=blocked, timeout=0.05)
    s("green tea", ROWS, _text)  # times out: still running
    started.wait(5)
    s("green tea x", ROWS, _text)  # busy: words only, nothing queued
    gate.set()
    assert calls == ["green tea"]

    def broken(q, k):
        calls.append("broken")
        raise RuntimeError("no model")

    t = IrSearch(fallback=IndexedSearch(), searcher=broken, cooloff=60)
    t("green tea", ROWS, _text)
    t("green tea", ROWS, _text)
    assert calls.count("broken") == 1  # the second query did not try again


def test_ir_searcher_calls_ir_as_ir_expects_and_reopens_it(monkeypatch):
    import sys
    import types

    from annals.search_meaning import ir_searcher

    log = []
    fake = types.ModuleType("ir")
    fake.open_corpus = lambda name: log.append(("open", name)) or f"corpus-{len(log)}"
    fake.search = lambda corpus, q, **kw: log.append(("search", corpus, q, kw)) or []
    monkeypatch.setitem(sys.modules, "ir", fake)
    search = ir_searcher("annals", reopen=0.0)
    search("a b", 7)
    search("a b", 7)
    assert [e[0] for e in log] == ["open", "search", "open", "search"]
    assert log[1] == ("search", "corpus-1", "a b", {"k": 7, "mode": "dense"})


def test_a_cancelled_queued_search_gives_its_lock_back():
    import threading

    gate = threading.Event()
    a = IrSearch(fallback=IndexedSearch(), searcher=lambda q, k: gate.wait(5) and [], timeout=5)
    b = IrSearch(fallback=IndexedSearch(), searcher=lambda q, k: [_Hit("bus")], timeout=0.05)
    fa = a._ask("green tea")  # holds the pool's one worker
    assert b("green tea", ROWS, _text)  # queued behind it, times out, is cancelled
    gate.set()
    fa.result(5)
    assert not b._one.locked() and not a._one.locked()
    assert [r["id"] for r in b("green tea", ROWS, _text)][0] in {"bus", "tea"}


def test_unreadable_hits_give_words_only():
    s = IrSearch(fallback=IndexedSearch(), searcher=lambda q, k: [object()])
    assert [r["id"] for r in s("green tea", ROWS, _text)] == ["tea"]
