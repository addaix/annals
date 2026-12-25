# annals.tags

The owner’s tags: a `MutableMapping` from item key to tag list, kept apart from the items.

Tags the owner adds on the page are stored here, never in the items themselves: a folder
source belongs to whoever writes it (a crowsnest ledger belongs to its session), so annals
must not edit it, and a published document’s `meta.json` is the publisher’s record.
An entry, once present, is the item’s whole tag list (it replaces the item’s own tags, so
removing a tag the publisher set works too); deleting the entry falls back to them.

[`JsonTagStore`](#annals.tags.JsonTagStore), the default, is one JSON file under the data root
(`<data root>/tags/tags.json`), written atomically. Any `MutableMapping[str, list[str]]`
can replace it (`mk_api(tags=...)`), e.g. a table in a database.

### Module Attributes

| [`WITHHOLD_TAGS`](#annals.tags.WITHHOLD_TAGS)   | a document with one of these tags (any case) is kept from an index and from a read token, and a new version of it keeps the tag unless it is dropped by name   |
|------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------------------------------------------------------------|

### Functions

| [`is_tag_list`](#annals.tags.is_tag_list)(value)   | Whether `value` is a tag record: a list of text tags.                                                                                                           |
|-----------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`normalize_tags`](#annals.tags.normalize_tags)(tags) | Trimmed, single-spaced, de-duplicated (ignoring case), sorted; refuses junk.                                                                                    |
| [`reads_as`](#annals.tags.reads_as)(tag, given) | Whether a person who wrote `given` meant `tag`: other punctuation, letters of another width or a space nobody sees make another tag of it, not another meaning. |
| [`split_tags`](#annals.tags.split_tags)(tags)     | Each tag of `tags`, where one text may hold several between commas.                                                                                             |

### Classes

| [`JsonTagStore`](#annals.tags.JsonTagStore)(path)   | `{item key: [tags]}` in one JSON file (see [`annals.jsonstore.JsonFileStore`](annals.jsonstore.html.md#annals.jsonstore.JsonFileStore)).   |
|-----------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------|

### *class* annals.tags.JsonTagStore(path)

Bases: [`JsonFileStore`](annals.jsonstore.html.md#annals.jsonstore.JsonFileStore)

`{item key: [tags]}` in one JSON file (see [`annals.jsonstore.JsonFileStore`](annals.jsonstore.html.md#annals.jsonstore.JsonFileStore)).

Safe with several server processes on one machine; a damaged file reads as empty and is
kept aside (`tags.json.damaged`) at the next write. While that copy is there, whatever
guards a private document ([`annals.share.tags_through()`](annals.share.html.md#annals.share.tags_through)) refuses: its tags are gone
from the file that replaced it.

#### clean(value)

`value` normalised as tags.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### valid(value)

A tag record is a list of text tags ([`is_tag_list()`](#annals.tags.is_tag_list)).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.tags.WITHHOLD_TAGS *= frozenset({'noindex', 'private'})*

a document with one of these tags (any case) is kept from an index and from a read token,
and a new version of it keeps the tag unless it is dropped by name

### annals.tags.is_tag_list(value)

Whether `value` is a tag record: a list of text tags.

```pycon
>>> is_tag_list(["a", "b"]), is_tag_list("private"), is_tag_list([1])
(True, False, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.tags.normalize_tags(tags)

Trimmed, single-spaced, de-duplicated (ignoring case), sorted; refuses junk.
A comma separates two tags ([`split_tags()`](#annals.tags.split_tags)).

Raises `ValueError` for a tag that is not a string, is longer than `MAX_TAG_LEN`,
holds control characters, or for more than `MAX_TAGS_PER_ITEM` tags.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### annals.tags.reads_as(tag, given)

Whether a person who wrote `given` meant `tag`: other punctuation, letters of
another width or a space nobody sees make another tag of it, not another meaning.

```pycon
>>> reads_as("private", "Private."), reads_as("private", "privately")
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.tags.split_tags(tags)

Each tag of `tags`, where one text may hold several between commas.

A tag never holds a comma: the command line reads `private, report` as two, so the
page, the API and a guard asked about a stored tag must too, or a document that looks
private is not.

```pycon
>>> split_tags(["private, report", "x"])
['private', 'report', 'x']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
