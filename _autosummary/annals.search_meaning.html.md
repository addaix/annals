# annals.search_meaning

Search by meaning: the page’s full-text search fused with an `ir` corpus of the documents.

`mk_api(search=IrSearch())` (or `ANNALS_SEARCH_CORPUS=annals` for a served annals, see
[`annals.search.default_search()`](annals.search.html.md#annals.search.default_search)) answers “when does the last bus leave” with the page
titled “Evening timetable for the harbour line”. The corpus is built offline, by `ir` from
[`annals.records`](annals.records.html.md#module-annals.records) (`ir maintain`), never in the web process; this strategy only asks it.

The answer is the full-text hits ([`annals.search.IndexedSearch`](annals.search.html.md#annals.search.IndexedSearch), so a word being typed
still matches by prefix) and the corpus’ hits fused by reciprocal rank (as `ir.fuse_hits`
does, in a few lines here, since the rows are annals rows),
cut to the rows passed in (a strategy never answers with a row it was not given: the bin, a
room’s hidden documents). It degrades to the full-text answer alone when `ir` is not
installed, the corpus is missing or fails (then for a minute: `cooloff`), it takes longer
than `timeout` seconds, another meaning search is still running (one at a time: typing
never queues work), or the query is a single word (still being typed: `min_words`). Only
hits with similarity of at least `min_score` count (so a nonsense query does not return its
nearest strangers). The corpus is reopened every `reopen` seconds, to see `ir maintain`’s
rebuilds. Documents newer than the last build have no meaning hits yet, and are found by
their words.

`ir` is an optional dependency (`annals[meaning]`), imported only when a query asks it.
`searcher` is the seam: any `(query, k) -> [hit]`, a hit having `artifact_id` (a
document id) and `score`.

```pycon
>>> fts = lambda q, rows, text_of: [rows[0]]
>>> rows = [{"key": "published:a", "id": "a"}, {"key": "published:b", "id": "b"}]
>>> hit = lambda i: type("H", (), {"artifact_id": i, "score": 1.0, "text": "", "metadata": {}, "source": None})()
>>> s = IrSearch(fallback=fts, searcher=lambda q, k: [hit("b"), hit("zz")], min_words=1)
>>> [r["id"] for r in s("harbour line", rows, None)]
['a', 'b']
```

### Module Attributes

| [`DFLT_CORPUS`](#annals.search_meaning.DFLT_CORPUS)    | the `ir` corpus annals' records are registered as                                                                                        |
|-----------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------|
| [`DFLT_K`](#annals.search_meaning.DFLT_K)         | how many hits to ask the corpus for                                                                                                      |
| [`DFLT_MIN_WORDS`](#annals.search_meaning.DFLT_MIN_WORDS) | full-text search only                                                                                                                    |
| [`DFLT_MIN_SCORE`](#annals.search_meaning.DFLT_MIN_SCORE) | the least similarity a meaning hit needs (cosine; a starting guess to calibrate on the owner's documents, with `min_score=` as the dial) |
| [`DFLT_REOPEN_S`](#annals.search_meaning.DFLT_REOPEN_S)  | seconds before the corpus is opened again, to see what `ir maintain` rebuilt                                                             |
| [`DFLT_COOLOFF_S`](#annals.search_meaning.DFLT_COOLOFF_S) | seconds of words-only after the corpus failed (no model, no corpus, a crash)                                                             |
| [`DFLT_TIMEOUT_S`](#annals.search_meaning.DFLT_TIMEOUT_S) | seconds the corpus may take (the first query loads the embedding model) before the full-text answer is given alone                       |

### Functions

| [`ir_searcher`](#annals.search_meaning.ir_searcher)([corpus, mode, reopen])   | A `Searcher` over the `ir` corpus `corpus`, opened on the first query and again every `reopen` seconds.   |
|----------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------|

### Classes

| [`IrSearch`](#annals.search_meaning.IrSearch)([corpus, fallback, searcher, k, ...])   | Full-text search plus the meaning corpus, fused by rank (see the module docstring).   |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------|

### annals.search_meaning.DFLT_COOLOFF_S *= 60.0*

seconds of words-only after the corpus failed (no model, no corpus, a crash)

### annals.search_meaning.DFLT_CORPUS *= 'annals'*

the `ir` corpus annals’ records are registered as

### annals.search_meaning.DFLT_K *= 10*

how many hits to ask the corpus for

### annals.search_meaning.DFLT_MIN_SCORE *= 0.25*

the least similarity a meaning hit needs (cosine; a starting guess to calibrate on the
owner’s documents, with `min_score=` as the dial)

### annals.search_meaning.DFLT_MIN_WORDS *= 2*

full-text search only

* **Type:**
  a query of fewer words than this is a word still being typed

### annals.search_meaning.DFLT_REOPEN_S *= 300.0*

seconds before the corpus is opened again, to see what `ir maintain` rebuilt

### annals.search_meaning.DFLT_TIMEOUT_S *= 3.0*

seconds the corpus may take (the first query loads the embedding model) before the
full-text answer is given alone

### *class* annals.search_meaning.IrSearch(corpus='annals', `*`, fallback=None, searcher=None, k=10, min_words=2, min_score=0.25, timeout=3.0, cooloff=60.0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Full-text search plus the meaning corpus, fused by rank (see the module docstring).

#### forget(key)

Pass an item’s removal on to the full-text index.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### sync(rows, text_of)

Bring the full-text index up to date (what `Catalog.warm` asks of a strategy).

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### annals.search_meaning.ir_searcher(corpus='annals', `*`, mode='dense', reopen=300.0)

A `Searcher` over the `ir` corpus `corpus`, opened on the first query and
again every `reopen` seconds. [`IrSearch`](#annals.search_meaning.IrSearch) calls it one query at a time.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)], [`Sequence`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Sequence)[[`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]
