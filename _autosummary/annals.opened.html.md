# annals.opened

Which documents each reader has opened, and when: so the list can show what is unread.

The page records an open each time a reader’s document page loads. A record, per reader
and document:

```default
{"first": "2026-12-20T10:00:00+00:00", "last": "2026-12-21T08:30:00+00:00", "n": 3}
```

A document is **unread** for a reader ([`read_state()`](#annals.opened.read_state)) when they never opened it, or
when it changed (a new version) after they last did: by its `applied`, when it went live
on this machine, on the same clock as the opens; else by its `updated`, stamped where it
was published. A version published elsewhere arrives later than it was made (an outbox
pulled once a minute, a clock behind or ahead): its `updated` may be older than an open
of the version before it, or newer than every open to come. Documents published
before the reader’s first open anywhere count as read: before that, nothing was recorded,
and calling every older document unread would bury the new ones.

Records live under the data root, one JSON file per reader (`opened/<reader>.json`),
through [`annals.jsonstore.JsonFileStore`](annals.jsonstore.html.md#annals.jsonstore.JsonFileStore), as the listening records do.
[`for_reader()`](#annals.opened.for_reader) is the seam: any `(reader) -> store` callable whose stores are
[`annals.listening.Records`](annals.listening.html.md#annals.listening.Records) can replace it (`mk_api(opened=...)`).

```pycon
>>> rec = record_open(None, now="2026-12-20T10:00:00+00:00")
>>> rec = record_open(rec, now="2026-12-21T08:30:00+00:00")
>>> rec
{'first': '2026-12-20T10:00:00+00:00', 'last': '2026-12-21T08:30:00+00:00', 'n': 2}
>>> since = "2026-12-01T00:00:00+00:00"
>>> read_state({"created": "2026-12-19T00:00:00+00:00"}, rec, since=since)
'read'
>>> read_state({"created": "2026-12-19T00:00:00+00:00", "updated": "2026-12-22T00:00:00+00:00"}, rec, since=since)
'updated'
>>> late = {"created": "2026-12-19T00:00:00+00:00", "updated": "2026-12-21T08:00:00+00:00",
...         "applied": "2026-12-21T09:00:00+00:00"}  # made before the open, arrived after it
>>> read_state(late, rec, since=since)
'updated'
>>> read_state({"created": "2026-12-19T00:00:00+00:00"}, None, since=since)
'unread'
>>> read_state({"created": "2026-11-19T00:00:00+00:00"}, None, since=since)  # before tracking began
'read'
```

### Module Attributes

| [`STATES`](#annals.opened.STATES)   | what a document reads as, in the order the page offers them as filters   |
|-----------------------------------------------------------|--------------------------------------------------------------------------|

### Functions

| [`for_reader`](#annals.opened.for_reader)(root)                    | The default seam: each reader's records in `<root>/opened/<reader>.json`.                                                      |
|--------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------|
| [`read_state`](#annals.opened.read_state)(meta, record, \*, since) | `unread`, `updated` or `read` ([`STATES`](#annals.opened.STATES)) for a document's `meta`.               |
| [`record_open`](#annals.opened.record_open)(record, \*[, now])      | `record` with one more open, at `now` (default: this moment, in the format every meta.json uses, so times compare as strings). |
| [`since`](#annals.opened.since)(records)                      | When this reader's opens began to be recorded: their first open, or `None`.                                                    |

### Classes

| [`OpenedStore`](#annals.opened.OpenedStore)(path)   | One reader's open records: `{doc_id: {"first", "last", "n"}}` in one JSON file.   |
|----------------------------------------------------------------------|-----------------------------------------------------------------------------------|

### *class* annals.opened.OpenedStore(path)

Bases: [`JsonFileStore`](annals.jsonstore.html.md#annals.jsonstore.JsonFileStore)

One reader’s open records: `{doc_id: {"first", "last", "n"}}` in one JSON file.

#### valid(value)

An open record is a dict with a `last` time.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.opened.STATES *= ('unread', 'updated', 'read')*

what a document reads as, in the order the page offers them as filters

### annals.opened.for_reader(root)

The default seam: each reader’s records in `<root>/opened/<reader>.json`.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`Records`](annals.listening.html.md#annals.listening.Records)]

### annals.opened.read_state(meta, record, `*`, since)

`unread`, `updated` or `read` ([`STATES`](#annals.opened.STATES)) for a document’s `meta`.

`record` is the reader’s open record of it (or `None`), `since` when their opens
began to be recorded ([`since()`](#annals.opened.since); `None`: nothing recorded yet, so nothing is unread).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.opened.record_open(record, `*`, now=None)

`record` with one more open, at `now` (default: this moment, in the format every
meta.json uses, so times compare as strings).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.opened.since(records)

When this reader’s opens began to be recorded: their first open, or `None`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
