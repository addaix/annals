# annals.catalog

The catalog: every source’s items as one list, with search and the owner’s tags.

[`Catalog`](#annals.catalog.Catalog) is the facade the HTTP API stands on. It combines named sources (see
[`annals.sources`](annals.sources.html.md#module-annals.sources)) and a tag store (see [`annals.tags`](annals.tags.html.md#module-annals.tags)):

* [`Catalog.rows()`](#annals.catalog.Catalog.rows) lists items newest first, across sources or within one, each row
  with the owner’s tags overlaid. With a query, the catalog’s search strategy (its
  `search` keyword; see [`annals.search`](annals.search.html.md#module-annals.search)) picks the matching rows, best first, each
  with a `snippet` of the text around the match and, when it ranks, a `score`.
* [`Catalog.item()`](#annals.catalog.Catalog.item) is one item, [`Catalog.set_tags()`](#annals.catalog.Catalog.set_tags) replaces its tags (in the tag
  store, never in the item), [`Catalog.tag_counts()`](#annals.catalog.Catalog.tag_counts) lists every tag in use.

Facets (kind, session, date, tag) are not computed here: the page counts them over the rows
it received, so every toggle is instant and the counts are always the ones the current
query would give.

### Module Attributes

| [`SLOW_QUERY_S`](#annals.catalog.SLOW_QUERY_S)       | a query slower than this is logged, with where its time went (listing or search)                                                                              |
|---------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`DFLT_LISTING_TTL_S`](#annals.catalog.DFLT_LISTING_TTL_S) | while someone types, every word asks for the whole listing again (~0.55 s on a store of ~3000 items), so the next words within this window read the same one. |

### Functions

| [`default_tags`](#annals.catalog.default_tags)(store)                         | Where the owner's tags live by default: one JSON file under the data root (`tags/tags.json`), or a dict when the data root is not on this machine.   |
|----------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`mk_catalog`](#annals.catalog.mk_catalog)(store, \*[, sources, tags, ...]) | The published documents first, then the extra sources; the owner's tags beside them.                                                                 |
| [`owner_tags`](#annals.catalog.owner_tags)(store)                           | The owner's tags (set by `annals tag` or the page), keyed by item key, as one snapshot.                                                              |
| [`purge_document`](#annals.catalog.purge_document)(store, catalog, doc_id)      | Delete a document that is in the bin for good: its files, its tags, its cached thumbnails, what its page sent back.                                  |
| [`with_owner_tags`](#annals.catalog.with_owner_tags)(metas, tags)                | `metas` (documents' meta) with each one's tags replaced by the owner's, where the owner set them.                                                    |

### Classes

| [`Catalog`](#annals.catalog.Catalog)(sources, \*, tags[, search, listing_ttl])   | Named sources plus the owner's tags, listed, searched and tagged as one collection.   |
|------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------|

### *class* annals.catalog.Catalog(sources, \*, tags, search=<function scan_search>, listing_ttl=0.0)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Named sources plus the owner’s tags, listed, searched and tagged as one collection.

#### edit_tags(key, `*`, add=(), remove=())

Add and remove tags on one item; [`edit_tags_many()`](#annals.catalog.Catalog.edit_tags_many) with one op.

Raises what that op was refused for (`KeyError`: no such item; `ValueError`).

```pycon
>>> cat = Catalog({}, tags={})
>>> cat._source = lambda name: type("S", (), {"item": lambda self, i: {"key": "s:" + i, "tags": ["Old"]}})()
>>> out = cat.edit_tags("s:a", add=["new", "old"], remove=["missing"])
>>> out["added"], out["removed"], out["tags"]
(['new'], [], ['new', 'Old'])
>>> cat.edit_tags("s:a", remove=["new"])["tags"], "s:a" in cat.tags  # back to the publisher's: no entry
(['Old'], False)
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### edit_tags_many(ops)

Add and remove tags on many items, in one atomic step on the tag store.

Unlike [`set_tags()`](#annals.catalog.Catalog.set_tags), it never writes a list the caller read earlier, so a tag
added meanwhile stays. Case is ignored when matching. Only `add` is validated:
an existing tag the publisher gave (which may break today’s rules) can always be
removed. When an item’s tags come back to the publisher’s, the owner’s entry is
dropped, so the item follows its publisher again (an Undo restores that too).
Answers, per op, `{"key", "added", "removed", "tags"}` or `{"key", "error"}`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### forget(key)

Drop an item’s tags, its search entry and any cached text (when the item itself
is gone for good).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### item(key)

One item, with what the page shows; `KeyError` if there is none.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### refresh()

Forget the listings kept for searches: call it after changing a source (publish, bin,
restore, purge) so the next search lists afresh.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### rows(q='', `*`, source=None, trash=False, superseded=None)

Items from one source or all: newest first, or, with a query `q`, the ones
the search strategy matched, best first.

`superseded()` is asked once the listing is made, before the search runs: when it
answers true (the asker has gone, typing on), the search is skipped and `[]` comes back.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### set_tags(key, tags)

Replace an item’s tags (in the tag store); the item’s row, with them.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### *property* sources *: [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), [Source](annals.sources.html.md#annals.sources.Source)]*

the fixed ones in the order given, then each group’s, by machine.

* **Type:**
  Every source now

#### sources_info()

Each source’s name and title, in the order given; a mirror also says its `machine`
and when it was last pushed (`pushed_at`).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### tag_counts()

Every tag in use on a listed item, with how many items carry it.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

#### warm()

List every item and bring the search index up to date with them, so the first
query after a start pays neither; returns how many items are listed.

A service calls it once, in the background, when it starts (`mk_api(warm=True)`):
a cold listing fills the per-file caches (seconds on a big store), and the index
catches up with what changed while the service was down.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### annals.catalog.DFLT_LISTING_TTL_S *= 2.0*

while
someone types, every word asks for the whole listing again (~0.55 s on a store of ~3000
items), so the next words within this window read the same one. `0` lists every time.

* **Type:**
  how long a search may reuse a source’s listing made for an earlier search ([*seconds*](annals.keys.html.md#annals.keys.Within.seconds))

### annals.catalog.SLOW_QUERY_S *= 2.0*

a query slower than this is logged, with where its time went (listing or search)

### annals.catalog.default_tags(store)

Where the owner’s tags live by default: one JSON file under the data root
(`tags/tags.json`), or a dict when the data root is not on this machine.

* **Return type:**
  [`MutableMapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.MutableMapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.catalog.mk_catalog(store, `*`, sources=None, tags=None, search=None, listing_ttl=0.0)

The published documents first, then the extra sources; the owner’s tags beside them.

`sources` maps a name to a folder path (read in place) or a `Source`; by
default the folders named in `ANNALS_SOURCES`. `tags` defaults to one JSON file
under the data root (`tags/tags.json`), or a dict when the data root is remote.
`search` answers queries (see [`annals.search`](annals.search.html.md#module-annals.search)); by default a full-text index
kept under the data root, or a plain scan when the data root is remote.
`listing_ttl` is [`Catalog`](#annals.catalog.Catalog)’s.
The API, and any CLI or agent tool that tags items, build their catalog here.

* **Return type:**
  [`Catalog`](#annals.catalog.Catalog)

### annals.catalog.owner_tags(store)

The owner’s tags (set by `annals tag` or the page), keyed by item key, as one snapshot.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.catalog.purge_document(store, catalog, doc_id)

Delete a document that is in the bin for good: its files, its tags, its cached thumbnails,
what its page sent back.
What was made from it stays withheld if it was ([`annals.store.DocStore.purge()`](annals.store.html.md#annals.store.DocStore.purge)).

No link opens it any more, also if a document comes back under its id.

`PermissionError` for one that is not in the bin. Every surface purges through here.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.catalog.with_owner_tags(metas, tags)

`metas` (documents’ meta) with each one’s tags replaced by the owner’s, where the owner set them.

```pycon
>>> with_owner_tags([{"id": "a", "tags": ["x"]}, {"id": "b", "tags": ["y"]}], {"published:a": ["z"]})
[{'id': 'a', 'tags': ['z']}, {'id': 'b', 'tags': ['y']}]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]
