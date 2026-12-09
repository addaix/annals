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
        time.sleep(0.5)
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
