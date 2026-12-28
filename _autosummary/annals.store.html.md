# annals.store

The document store: a flat set of documents, tags, groups and a recycle bin, as plain files.

Layout under the data root (local or remote, see [`annals.target`](annals.target.html.md#module-annals.target)):

```default
docs/<id>/meta.json         one document: metadata
docs/<id>/<main file>       its content (index.html, report.md, ...), plus any assets
docs/<id>/.versions/<n>/    an earlier version, whole (its own meta.json and files)
docs/<id>.r<stamp>-<hex>/   a replacement not applied yet (``publish(replace=<id>)``)
trash/<id>/...              the same shape; the recycle bin is a move
groups/<gid>.json           a named, ordered list of document ids with its own URL
```

Flat on purpose: agents from many corpora do not share a hierarchy, and every placement
decision costs tokens. Tags and groups carry the structure. Ids are time-sortable and
readable (`20261003-203301-starwars-theme-report-3f9a`), so a listing is already in
publication order and a URL says what it points to.

Plain files, written whole, because the same tree is written by rsync from another machine
and read by the server; there is no index to keep consistent.

Living documents (one link that stays current) are a replace: the new files are written as
a *pending* replacement next to the document, never over it, and whoever reads the store
applies it ([`DocStore.settle()`](#annals.store.DocStore.settle)): the current files move under `.versions/<n>/` and
the replacement takes the id. Writing beside rather than over is what lets a replace travel
through an outbox (a directory another machine pulls and empties): the pending directory is
just another new directory to pull, and the store on the reading side applies it. Applying
is a sequence of renames, each claimed atomically, so two readers never apply the same
replacement twice and nothing is ever deleted.

### Module Attributes

| [`PURGED`](#annals.store.PURGED)             | see `_marks_of()`                                                                                                                                                                                                                                                                                                                                                      |
|---------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`ROOM`](#annals.store.ROOM)               | marks a data root that an outside audience reads ([`DocStore.mark_room()`](#annals.store.DocStore.mark_room))                                                                                                                                                                                                                                               |
| [`READ_BATCH`](#annals.store.READ_BATCH)         | how many metas one ssh call reads ahead                                                                                                                                                                                                                                                                                                                                |
| [`HEAD_CHARS`](#annals.store.HEAD_CHARS)         | how much of a file is read to find its title and excerpt                                                                                                                                                                                                                                                                                                               |
| [`DFLT_EXCLUDE`](#annals.store.DFLT_EXCLUDE)       | hidden files, caches, compiled python                                                                                                                                                                                                                                                                                                                                  |
| [`VERSIONS`](#annals.store.VERSIONS)           | a published folder's own content skips hidden names, and a document that carries one anyway is refused)                                                                                                                                                                                                                                                                |
| [`VERSION_SEP`](#annals.store.VERSION_SEP)        | `<id>@<n>` names version `n` of a document; `@` is not an id character                                                                                                                                                                                                                                                                                                 |
| [`PENDING_SEP`](#annals.store.PENDING_SEP)        | `<id>.r<stamp>-<hex>` is a pending replacement of `<id>`                                                                                                                                                                                                                                                                                                               |
| [`LOCK_PREFIX`](#annals.store.LOCK_PREFIX)        | `<root>/.lock-<id>/` is held while a replacement of `<id>` is applied; it is also the working directory, holding `next` (the replacement) and `old` (the version being archived) between renames, and `lock.json` (what a recovery needs to know)                                                                                                                      |
| [`COPYING_PREFIX`](#annals.store.COPYING_PREFIX)     | `docs/.copying-<when>-<random>-<id>/` holds a copy while it arrives ([`DocStore.take_in()`](#annals.store.DocStore.take_in)); one older than this was left by a crash                                                                                                                                                                                     |
| [`COPYING_STALE_S`](#annals.store.COPYING_STALE_S)    | `docs/.copying-<when>-<random>-<id>/` holds a copy while it arrives ([`DocStore.take_in()`](#annals.store.DocStore.take_in)); one older than this was left by a crash                                                                                                                                                                                     |
| [`LOCK_STALE_S`](#annals.store.LOCK_STALE_S)       | its work is finished or undone                                                                                                                                                                                                                                                                                                                                         |
| [`ON_ITS_WAY_MIN`](#annals.store.ON_ITS_WAY_MIN)     | as long as a large one may take to arrive                                                                                                                                                                                                                                                                                                                              |
| [`GROUP_LOCK_WAIT_S`](#annals.store.GROUP_LOCK_WAIT_S)  | how long a group write waits for another writer of the same group, and how often it looks                                                                                                                                                                                                                                                                              |
| [`GROUP_LOCK_STALE_S`](#annals.store.GROUP_LOCK_STALE_S) | a group lock is held for milliseconds, so one older than this is a dead holder's (the lock's note carries it, so recovery on another machine knows)                                                                                                                                                                                                                    |
| [`MAX_GROUP_TITLE`](#annals.store.MAX_GROUP_TITLE)    | the longest title a group may have (a longer one is refused, not cut)                                                                                                                                                                                                                                                                                                  |
| [`SWAP_WAIT_S`](#annals.store.SWAP_WAIT_S)        | a reader that misses a document being swapped waits for it this long, in steps                                                                                                                                                                                                                                                                                         |
| [`SWAP_STEP_S`](#annals.store.SWAP_STEP_S)        | a reader that misses a document being swapped waits for it this long, in steps                                                                                                                                                                                                                                                                                         |
| [`INCOMING_PREFIX`](#annals.store.INCOMING_PREFIX)    | a replacement is written under this hidden name, then renamed into place whole                                                                                                                                                                                                                                                                                         |
| [`RESERVED`](#annals.store.RESERVED)           | the store's bookkeeping lives there                                                                                                                                                                                                                                                                                                                                    |
| [`ARTIFACT_HOSTS`](#annals.store.ARTIFACT_HOSTS)     | the interactive version of a page lives there, and the document's page links out to it                                                                                                                                                                                                                                                                                 |
| [`THUMB_CACHE`](#annals.store.THUMB_CACHE)        | where the page's thumbnails are cached, under the data root (beside the documents, never inside one)                                                                                                                                                                                                                                                                   |
| [`SIDECAR_SUFFIXES`](#annals.store.SIDECAR_SUFFIXES)   | timed text published beside an audio file, named `<stem><suffix>` in the same folder (the suffix in any case): a transcript (`.cues.json`, `.vtt` or `.srt`) and chapters (`.chapters.vtt`).                                                                                                                                                                           |
| [`ID_DRAWS`](#annals.store.ID_DRAWS)           | how many ids one title has in one second (the 4 hex of [`mk_id()`](#annals.store.mk_id))                                                                                                                                                                                                                                                       |
| [`JOINERS`](#annals.store.JOINERS)            | the zero-width non-joiner and joiner (Persian and Indic words, emoji sequences such as 👩‍💻)                                                                                                                                                                                                                                                                            |
| [`UNTITLED`](#annals.store.UNTITLED)           | a link has it in it                                                                                                                                                                                                                                                                                                                                                    |
| [`UNKNOWN_PARENT`](#annals.store.UNKNOWN_PARENT)     | nothing says it is open                                                                                                                                                                                                                                                                                                                                                |
| [`CLOSED_BY`](#annals.store.CLOSED_BY)          | what an earlier version was closed by where it was copied from, in its record                                                                                                                                                                                                                                                                                          |
| [`PROVENANCE_KEYS`](#annals.store.PROVENANCE_KEYS)    | `source` (the publisher's host, cwd, session and `--meta` keys), `artifact` (a claude.ai link only the owner can open) and `sessions` (the sessions that made it, with their claude.ai links: [`annals.sessions`](annals.sessions.html.md#module-annals.sessions)), and `carries` ([`carried_by()`](#annals.store.carried_by)). |
| [`COPIED`](#annals.store.COPIED)             | `{"tags": [...]}`, those that closed it where it came from.                                                                                                                                                                                                                                                                                                            |
| [`ROOM_META_KEYS`](#annals.store.ROOM_META_KEYS)     | everything a reader's page needs, and nothing else, so a field added later stays out until named here                                                                                                                                                                                                                                                                  |

### Functions

| [`archived_history`](#annals.store.archived_history)(prev, history, n, owner_tags)   | The `versions` of a document once its current version `n`, of the meta `prev`, is an earlier one after those of `history`.                                                                                                                       |
|---------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`as_judged`](#annals.store.as_judged)(read, meta)                            | The metas whose tags close `meta` itself: its own, and for a version or a waiting replacement those of the document it belongs to.                                                                                                               |
| [`base_of`](#annals.store.base_of)(meta)                                    | The id of the document of `meta`, which may be that of one of its versions.                                                                                                                                                                      |
| [`carried_by`](#annals.store.carried_by)(meta)                                 | What the earlier versions of a document were made from (`carries`, as [`parents_of()`](#annals.store.parents_of)): a new version may hold the same text and no longer say so.                                                 |
| [`check_artifact_url`](#annals.store.check_artifact_url)(url, \*[, hosts])             | `url` if it is an `https` link to one of `hosts` (or a subdomain), else raise.                                                                                                                                                                   |
| [`check_id`](#annals.store.check_id)(doc_id)                                 | Raise `ValueError` on an id that could not have come from [`mk_id()`](#annals.store.mk_id).                                                                                                                              |
| [`clean_title`](#annals.store.clean_title)(title)                               | A title as the page shows it ([`visible_text()`](#annals.store.visible_text)).                                                                                                                                                  |
| [`entry_closed_by`](#annals.store.entry_closed_by)(owner_tags, entry)               | A version's `entry`, with `owner_tags` added to those the owner closed it with.                                                                                                                                                                  |
| [`folder_summary`](#annals.store.folder_summary)(files)                            | `12 images, 3 audio, 1 md` for a folder document's excerpt.                                                                                                                                                                                      |
| [`is_record`](#annals.store.is_record)(meta)                                  | Whether `meta` is a record at all: one without its id, or whose tags are not tags, says nothing to go by.                                                                                                                                        |
| [`is_sidecar_of`](#annals.store.is_sidecar_of)(path, media)                       | True when `path` is timed text for `media`: `talk.vtt` or `talk.cues.json` for `talk.mp3`, in the same folder (paths compare whole), the suffix in any case.                                                                                     |
| [`kind_of`](#annals.store.kind_of)(filename)                                | The rendering kind of a file (a name or a path to one, not to a folder), from its extension.                                                                                                                                                     |
| [`made_from`](#annals.store.made_from)(store, meta, \*[, read])               | The metas of every document `meta`'s text was made from, all the way up (an overview of a combined document carries the text of each document in that one), without `meta` itself.                                                               |
| [`made_of`](#annals.store.made_of)(store, meta, \*[, read])                 | What a copy of `meta` in a room says of what it was made from: a hash for each document ([`mark_of()`](#annals.store.mark_of)), since the id of one holds words of its title.                                              |
| [`mark_of`](#annals.store.mark_of)(doc_id)                                  | Names a document without a word of its title.                                                                                                                                                                                                    |
| [`meta_reader`](#annals.store.meta_reader)(store)                               | A function giving the meta of a document or of a version of it (`<id>@<n>`), read once each; `None` for one that is not there.                                                                                                                   |
| [`mk_id`](#annals.store.mk_id)(title, \*[, when])                         | `YYYYMMDD-HHMMSS-<slug>-<4 hex>`: sortable by time, readable in a URL.                                                                                                                                                                           |
| [`mk_pending_id`](#annals.store.mk_pending_id)(doc_id, \*[, when])                | `<id>.r<YYYYMMDDHHMMSSffffff>-<hex>`: sorts in publication order.                                                                                                                                                                                |
| [`next_id`](#annals.store.next_id)(new_id)                                  | The id to try when another of the same second and title has `new_id`: the same one with the next hex, so that it always comes to one that is free.                                                                                               |
| [`now_iso`](#annals.store.now_iso)()                                        | UTC timestamp with second precision, the format every meta.json uses.                                                                                                                                                                            |
| [`parents_of`](#annals.store.parents_of)(meta)                                 | `(id, version)` of each document a document's text was made from, as its meta gives them: the documents a combined one joins, the one an overview is of.                                                                                         |
| [`room_meta`](#annals.store.room_meta)(meta, \*[, keys])                      | Only the fields of `meta` a room shows ([`ROOM_META_KEYS`](#annals.store.ROOM_META_KEYS)).                                                                                                                                        |
| [`slugify`](#annals.store.slugify)(text, \*[, max_len])                     | Lowercase ascii words joined by hyphens; empty input becomes `doc`.                                                                                                                                                                              |
| [`source_dir`](#annals.store.source_dir)(meta)                                 | The folder a document's files were in when published (`source.path`), or `None`.                                                                                                                                                                 |
| [`source_dirs`](#annals.store.source_dirs)(meta)                                | Every name of the folder a document was published from: [`source_dir()`](#annals.store.source_dir), then the same folder with its symlinks resolved (`source.real`) when that differs, so a link written either way finds it. |
| [`source_paths`](#annals.store.source_paths)(meta)                               | `(absolute path, file)` for each file of a document, under each name of where it was published from (`source.path`, then `source.real`; nothing when neither is recorded).                                                                       |
| [`sources_of`](#annals.store.sources_of)(store, meta, \*[, read])              | The id of every document `meta`'s text was made from, all the way up, whether it is here, was deleted, or never came ([`made_from()`](#annals.store.made_from) gives the metas of those known here).                         |
| [`split_version`](#annals.store.split_version)(doc_id)                            | `("<id>", n)` from `<id>@<n>` (version `n`), `("<id>", None)` from an id.                                                                                                                                                                        |
| [`title_and_excerpt`](#annals.store.title_and_excerpt)(head, kind)                    | A title (markdown `# h1` or html `<title>`) and a plain-text excerpt of `head`.                                                                                                                                                                  |
| [`visible_text`](#annals.store.visible_text)(text)                               | `text` with control and invisible format characters dropped, whitespace collapsed.                                                                                                                                                               |
| [`withdrawn_from`](#annals.store.withdrawn_from)(store, meta, \*[, read])          | The documents that `meta`'s text was made from and that were withdrawn since, all the way up: while there is one, a share, a room and a copy leave `meta` out, as a read token does.                                                             |
| [`without_provenance`](#annals.store.without_provenance)(meta, \*[, keys])             | `meta` without the keys that say where it came from.                                                                                                                                                                                             |

### Classes

| [`DocStore`](#annals.store.DocStore)(target, \*[, settle])                    | Publish, list, read, trash, restore and group documents on a `Target`.              |
|----------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------|
| [`GroupScopedStore`](#annals.store.GroupScopedStore)(store, gid, \*[, withheld, ...]) | What a read token for group `gid` may see: that group's documents, and no others.   |
| [`HidingStore`](#annals.store.HidingStore)(store, \*, hide)                      | The documents of `store` without those `hide(meta)` is true of, on the same target. |
| [`RoomStore`](#annals.store.RoomStore)(store, \*[, keys])                      | The documents of `store` as an outside audience reads them (a room).                |

### annals.store.ARTIFACT_HOSTS *= ('claude.ai',)*

the interactive
version of a page lives there, and the document’s page links out to it

* **Type:**
  hosts an artifact link (`publish(artifact=...)`) may point at

### annals.store.CLOSED_BY *= 'closed_by'*

what an earlier version was closed by where it was copied from, in its record

### annals.store.COPIED *= 'copied'*

`{"tags": [...]}`,
those that closed it where it came from. A new version published here does not have it

* **Type:**
  the field that says a document came by [`annals.tools.copy()`](annals.tools.html.md#annals.tools.copy)

### annals.store.COPYING_PREFIX *= '.copying-'*

`docs/.copying-<when>-<random>-<id>/` holds a copy while it arrives
([`DocStore.take_in()`](#annals.store.DocStore.take_in)); one older than this was left by a crash

### annals.store.COPYING_STALE_S *= 86400*

`docs/.copying-<when>-<random>-<id>/` holds a copy while it arrives
([`DocStore.take_in()`](#annals.store.DocStore.take_in)); one older than this was left by a crash

### annals.store.DFLT_EXCLUDE *= ('.\*', '_\_pycache_\_', '\*.pyc', '\*.pyo')*

hidden files, caches, compiled python

* **Type:**
  names never published from a directory

### *class* annals.store.DocStore(target, `*`, settle=True)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Publish, list, read, trash, restore and group documents on a `Target`.

#### add_to_group(gid, doc_ids)

Append documents to an existing group, keeping order and skipping ones it has.

Each document must exist and not be in the bin; `KeyError` for a group that is not
there.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### doc_rel(doc_id)

The directory of a document (or of a version, `<id>@<n>`) under the data root.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### file_sizes(doc_id, files)

The byte size of each of `files` of a document that it holds, read from the files
themselves (for a document that recorded none), in one call to the target.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

#### group(gid)

One group, by id.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### group_docs(gid)

A group and the meta of each of its documents, in its order (missing or binned ones left out).

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)], [`list`](#annals.store.DocStore.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]]

#### groups_of(doc_id)

The groups a document is in, newest first, each as `{"id", "title", "n"}`.

* **Return type:**
  [`list`](#annals.store.DocStore.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### holds(ref_id)

Whether a document (or a version of one) or a group with this id is here, in the bin or not.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### *property* is_room *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether this data root was marked as one that an outside audience reads.

#### list(`*`, trash=False)

Every document’s meta, last changed first (`updated`, else `created`).

Pending replacements are applied first (when this store settles). One whose
document is not here is listed under its own id, so it is never out of sight.

* **Return type:**
  [`list`](#annals.store.DocStore.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### list_groups()

Every group, newest first.

* **Return type:**
  [`list`](#annals.store.DocStore.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### make_group(title, doc_ids, `*`, gid=None, live_only=True)

Create (or overwrite) a group: a titled, ordered list of documents.

The title is cleaned (control characters dropped, whitespace collapsed, at most
`MAX_GROUP_TITLE` long, not blank); repeats are dropped, keeping the first; each
document must exist and not be in the bin unless `live_only=False` (a bundle that
keeps a document later binned). `ValueError` says which rule failed. An explicit
`gid` rewrites that group, under its lock.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### mark_room()

Say in the data root itself that an outside audience reads it, so that whatever
deletes a document from it, by any name, remembers that it was withdrawn.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### meta(doc_id, `*`, settle=True)

One document’s meta; `in_trash` says which side of the bin it is on.

`<id>@<n>` is version `n`: its own meta, with `version_of` naming the document.
A pending replacement, read by its own id, says `pending`. `settle=False`
skips applying pending replacements (for a hot path such as a raw file).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### pending(doc_id=None, `*`, names=None)

Pending replacements (directory names), oldest first; of one document if given.

`names`: the listing of `docs/` when the caller already has it.

* **Return type:**
  [`list`](#annals.store.DocStore.list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### publish(\*sources, title=None, tags=(), source=None, text=None, filename='document.md', exclude=('.\*', '_\_pycache_\_', '\*.pyc', '\*.pyo'), replace=None, artifact=None, pdf=True, pdf_renderer='default', drop_tags=(), check=None)

Publish files (or a directory, or `text`) as ONE document; return its meta.

One markdown or html file is the common case. A directory is published whole, with
`index.html` (or the first renderable file) as the page shown. `text` publishes a
string as `filename` instead of reading sources. `exclude` lists glob patterns
skipped inside a directory (hidden files and caches by default; `()` or `None`
keeps all). A page’s own file named `meta.json` in a sub-folder that is left out,
since it reads like the record of a document, since a room lists none or since
`exclude` has that very name, is named in `left_out` in what is returned (never in
the record).

`replace` (a document id) publishes a new version of that document instead of a
new document: same id, same link, the current files kept as a version. It is
written as a pending replacement and applied at once when this store settles
(otherwise where the store is read). The returned meta says `pending` until then.
A new version given no `tags` keeps the last one’s; given some, it still keeps
`private` and `noindex`, unless `drop_tags` names them.

`artifact` (a claude.ai artifact link, see [`check_artifact_url()`](#annals.store.check_artifact_url)) is the
interactive version of the page: the document’s page links out to it. A
replacement that names none keeps the document’s current one.

An html page gets its own Download PDF button, and `<stem>.pdf` printed beside
it by `pdf_renderer` unless it has one ([`annals.pagepdf`](annals.pagepdf.html.md#module-annals.pagepdf), which says how a
page declares or opts out). `pdf=False` leaves the page as it is.

`check` is given the folder of the files as they will be stored, and the record,
which it may change, before any of it is: what it raises stops the publish, and
nothing is written.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### published_from(host, paths)

For each of `paths` (absolute, on `host`), the newest live document one of whose
files was published from it: `{"id": ..., "file": ...}` (`file` only when it is
not the document’s main file); paths no document came from are left out. The answer
is in the order of its hits, newest document first, so among several names of one
file the first one answered is the newest ([`annals.linkcheck.path_links()`](annals.linkcheck.html.md#annals.linkcheck.path_links)).

Only documents whose `source` records `host` and their `path` take part (those
published before paths were recorded do not), so a path on another machine never
matches; a folder known by two names ([`source_dirs()`](#annals.store.source_dirs)) matches by either. A
pending replacement stands for the document it replaces. Reads through [`list()`](#annals.store.DocStore.list),
so a store that hides documents never names one.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

#### purge(doc_id)

Delete a document that is in the bin. Refuses one that is not. What was made from
it stays withheld if it was: `_marks_of()` says what is kept for that.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### read_text(doc_id, rel=None)

A document’s main file (or one of its files) as text.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### rename(doc_id, title)

Give a document a title of the owner’s choosing; a later version keeps it.

The title is cleaned as a group’s is ([`clean_title()`](#annals.store.clean_title)). A version or a pending
replacement is refused (rename the document). Works in the bin too. Only `title`
and `renamed` change in the stored meta, which is read again under the document’s
lock: a document that moved meanwhile (trashed, restored, purged) is a
`RuntimeError`, never a meta written where its files are not. Returns its meta.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### rename_group(gid, title)

Give a group a new title (cleaned as at creation); its documents stay as they are.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### restore(doc_id)

Move a document out of the bin (idempotent).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### search(query, `*`, trash=False)

Case-insensitive match of every query word against title, tags, excerpt, source.

* **Return type:**
  [`list`](#annals.store.DocStore.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### settle(doc_id=None)

Apply pending replacements (of one document, or all); return the ids replaced.

A replacement whose document is not here yet (it is still on its way, or the
document was purged) stays pending and is listed under its own id.

* **Return type:**
  [`list`](#annals.store.DocStore.list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### sibling_files(doc_id)

The documents that share a group with `doc_id`, by the file name a link would use.

Files published together (`annals publish a.md b.md --group T`) become separate
documents, so a relative link `[b](b.md)` in `a.md` names a sibling document,
not a file of its own. This maps each sibling’s files (its path, and its bare name)
to its id, so the page can send such a link to that document. A name two siblings
share is ambiguous and left out, as is anything of `doc_id` itself.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### take_in(folder, doc_id, \*, unless=<function DocStore.<lambda>>)

Put the document in `folder` here as `doc_id`, in place of the one that is.

It arrives beside it, however long that takes, and goes live by renames under the
document’s lock. `unless(doc_id)` is asked there, just before: true, and nothing
changes (`False` is returned). A new document that is taking this very id at the
same moment keeps it: `RuntimeError`. An outbox is pulled as it is, so nothing
waits beside a document there.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### taken_out()

The marks ([`mark_of()`](#annals.store.mark_of)) of every document that is [`withdrawn()`](#annals.store.DocStore.withdrawn), in a few
calls to the target: also of one that a group here names and that is not here.

* **Return type:**
  [`set`](https://docs.python.org/3/builtins/stdtypes.html#set)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### trash(doc_id)

Move a document into the bin (idempotent), in place of an earlier copy of it there.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### versions(doc_id)

Every version of a document, oldest first, the current one last.

* **Return type:**
  [`list`](#annals.store.DocStore.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### withdrawn(doc_id)

Whether a document was taken out of here and is not back: it is in the bin
(readable or not), or was deleted from it and a record of that is kept.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.store.GROUP_LOCK_STALE_S *= 30*

a group lock is held for milliseconds, so one older than this is a dead holder’s (the
lock’s note carries it, so recovery on another machine knows)

### annals.store.GROUP_LOCK_WAIT_S *= 10*

how long a group write waits for another writer of the same group, and how often it looks

### *class* annals.store.GroupScopedStore(store, gid, \*, withheld=<function GroupScopedStore.<lambda>>, ttl_s=2.0, clock=None)

Bases: [`RoomStore`](#annals.store.RoomStore)

What a read token for group `gid` may see: that group’s documents, and no others.

A room’s view (nothing in the bin, no provenance) narrowed to the members of one group,
minus whatever `withheld(meta)` is true of (documents tagged `private` or
`noindex`). Every other group is absent, its title included; so is a document that
is not a member, whichever route asks. Membership is read from the group itself, at
most once per `ttl_s` seconds, so a document added to or dropped from the group
changes what the token reaches within that time.

#### group(gid)

The group `gid` itself; `KeyError` for any other group.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### list_groups()

Only the scoped group.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### annals.store.HEAD_CHARS *= 4000*

how much of a file is read to find its title and excerpt

### *class* annals.store.HidingStore(store, `*`, hide)

Bases: [`DocStore`](#annals.store.DocStore)

The documents of `store` without those `hide(meta)` is true of, on the same target.

A hidden document is absent, not refused: it is not listed or found, [`meta()`](#annals.store.HidingStore.meta) raises
`KeyError` for it, its versions and its pending replacements (so whatever reads a
document through the store, its page, files, versions or a share, answers as for a
missing one), and groups read through this store leave it out. An API built over this
store therefore cannot show it anywhere, whichever route asks; [`hides()`](#annals.store.HidingStore.hides) lets what
keeps records of its own about documents (shares) hide those records too. Reads go
through `store`, so a subclass’s reading still applies; writes reach the same target,
and a group is always rewritten from its whole list, so hiding never deletes anything.

#### add_to_group(gid, doc_ids)

Append to the group’s whole list (the hidden ids stay in it); a hidden document
is refused as a missing one.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### group(gid)

The group `gid` without its hidden documents.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### hides(doc_id)

Whether `doc_id` is a document of the whole store that this one hides.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### list(`*`, trash=False)

The documents that are not hidden.

* **Return type:**
  [`list`](#annals.store.HidingStore.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### list_groups()

Every group, each without its hidden documents.

* **Return type:**
  [`list`](#annals.store.HidingStore.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### meta(doc_id, `*`, settle=True)

The meta of `doc_id`; `KeyError` if it is hidden.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.store.ID_DRAWS *= 65536*

how many ids one title has in one second (the 4 hex of [`mk_id()`](#annals.store.mk_id))

### annals.store.INCOMING_PREFIX *= '.incoming-'*

a replacement is written under this hidden name, then renamed into place whole

### annals.store.JOINERS *= frozenset({'\\u200c', '\\u200d'})*

the zero-width
non-joiner and joiner (Persian and Indic words, emoji sequences such as 👩‍💻)

* **Type:**
  format characters that shape the text around them and cannot reorder it

### annals.store.LOCK_PREFIX *= '.lock-'*

`<root>/.lock-<id>/` is held while a replacement of `<id>` is applied; it is also
the working directory, holding `next` (the replacement) and `old` (the version
being archived) between renames, and `lock.json` (what a recovery needs to know)

### annals.store.LOCK_STALE_S *= 600*

its work is finished or undone

* **Type:**
  a lock older than this was left by a crash

### annals.store.MAX_GROUP_TITLE *= 200*

the longest title a group may have (a longer one is refused, not cut)

### annals.store.ON_ITS_WAY_MIN *= 360*

as long as a large one may
take to arrive

* **Type:**
  how long the empty record of a new document holds its place

### annals.store.PENDING_SEP *= '.r'*

`<id>.r<stamp>-<hex>` is a pending replacement of `<id>`

### annals.store.PROVENANCE_KEYS *= ('source', 'artifact', 'sessions', 'carries', 'away', 'closed_by')*

`source` (the publisher’s host,
cwd, session and `--meta` keys), `artifact` (a claude.ai link only the owner can
open) and `sessions` (the sessions that made it, with their claude.ai links:
[`annals.sessions`](annals.sessions.html.md#module-annals.sessions)), and `carries` ([`carried_by()`](#annals.store.carried_by)). `copy` to a room drops
them from what it writes.

* **Type:**
  what a document’s meta says about where it came from

### annals.store.PURGED *= 'purged'*

see
`_marks_of()`

* **Type:**
  what is kept of a document deleted for good that was withheld, or made from others

### annals.store.READ_BATCH *= 200*

how many metas one ssh call reads ahead

### annals.store.RESERVED *= ('.versions',)*

the store’s bookkeeping lives there

* **Type:**
  names a document’s own files may not use

### annals.store.ROOM *= 'room.json'*

marks a data root that an outside audience reads ([`DocStore.mark_room()`](#annals.store.DocStore.mark_room))

### annals.store.ROOM_META_KEYS *= frozenset({'created', 'excerpt', 'files', 'id', 'in_trash', 'kind', 'main', 'pdf', 'size', 'sizes', 'tags', 'title', 'updated', 'version', 'version_of', 'versions'})*

everything a
reader’s page needs, and nothing else, so a field added later stays out until named here

* **Type:**
  the fields of a document’s meta an outside audience may see (a room)

### *class* annals.store.RoomStore(store, `*`, keys=frozenset({'created', 'excerpt', 'files', 'id', 'in_trash', 'kind', 'main', 'pdf', 'size', 'sizes', 'tags', 'title', 'updated', 'version', 'version_of', 'versions'}))

Bases: [`HidingStore`](#annals.store.HidingStore)

The documents of `store` as an outside audience reads them (a room).

Nothing in the bin: a binned document is absent, as in [`HidingStore`](#annals.store.HidingStore), so the
owner withdraws a document from a room by binning it, and with it whatever was made from
it ([`withdrawn_from()`](#annals.store.withdrawn_from)); a group left with no document to show is absent too (its
title included). And only the fields in [`ROOM_META_KEYS`](#annals.store.ROOM_META_KEYS): every meta read through this store (one, a listing, a search,
a group’s) comes without the rest, so whatever an API builds from it cannot show or
match them. Writes go to `store` unchanged. Reading may still settle a pending
replacement the publisher left, as the owner’s store does.

#### group(gid)

The group `gid`; `KeyError` if none of its documents is visible.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### list(`*`, trash=False)

The documents a room may see, reduced to the room’s meta fields; a room has no bin, so `trash=True` is empty.

* **Return type:**
  [`list`](#annals.store.RoomStore.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### list_groups()

The groups with at least one visible document.

* **Return type:**
  [`list`](#annals.store.RoomStore.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### meta(doc_id, `*`, settle=True)

The meta of `doc_id` reduced to the room’s fields.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.store.SIDECAR_SUFFIXES *= ('.cues.json', '.chapters.vtt', '.vtt', '.srt')*

timed text published beside an audio file, named `<stem><suffix>` in the same folder
(the suffix in any case): a transcript (`.cues.json`, `.vtt` or `.srt`) and chapters
(`.chapters.vtt`). The page plays the audio with them (`app.js`’s `SIDECARS`); a
document of one audio file and its sidecars is an audio document, not a folder. (Video
is left out until its page shows them.)

### annals.store.SWAP_STEP_S *= 0.02*

a reader that misses a document being swapped waits for it this long, in steps

### annals.store.SWAP_WAIT_S *= 2.0*

a reader that misses a document being swapped waits for it this long, in steps

### annals.store.THUMB_CACHE *= 'cache/thumbs'*

where the page’s thumbnails are cached, under the data root (beside the documents, never inside one)

### annals.store.UNKNOWN_PARENT *= {'id': '?', 'tags': ['noindex', 'private']}*

nothing says it is open

* **Type:**
  what a document whose sources nobody can read counts as made from

### annals.store.UNTITLED *= 'Untitled'*

a link has it in it

* **Type:**
  the title of a page that has none but one with what looks like a key

### annals.store.VERSIONS *= '.versions'*

a published folder’s own content
skips hidden names, and a document that carries one anyway is refused)

* **Type:**
  where a document keeps its earlier versions (hidden

### annals.store.VERSION_SEP *= '@'*

`<id>@<n>` names version `n` of a document; `@` is not an id character

### annals.store.archived_history(prev, history, n, owner_tags)

The `versions` of a document once its current version `n`, of the meta `prev`, is
an earlier one after those of `history`. The owner’s tags that withhold the document
(`owner_tags`) are the document’s: they closed every version it had, not the last alone.

```pycon
>>> archived_history({"title": "T", "size": 3, "created": "c"}, [{"n": 1}], 2, ["private"])
...
[{'n': 1, 'owner_tags': ['private']},
 {'n': 2, 'title': 'T', 'kind': '', 'size': 3, 'created': 'c', 'from_pending': None,
  'owner_tags': ['private']}]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### annals.store.as_judged(read, meta)

The metas whose tags close `meta` itself: its own, and for a version or a waiting
replacement those of the document it belongs to.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### annals.store.base_of(meta)

The id of the document of `meta`, which may be that of one of its versions.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.carried_by(meta)

What the earlier versions of a document were made from (`carries`, as
[`parents_of()`](#annals.store.parents_of)): a new version may hold the same text and no longer say so.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None), [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]]

### annals.store.check_artifact_url(url, `*`, hosts=('claude.ai',))

`url` if it is an `https` link to one of `hosts` (or a subdomain), else raise.

The link is shown on the document’s page as a button, so only a plain https URL to a
known artifact host is accepted: no other scheme, no credentials, no port, a host of
dns labels only, printable ascii without quotes, angle brackets or backslashes.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.check_id(doc_id)

Raise `ValueError` on an id that could not have come from [`mk_id()`](#annals.store.mk_id).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.clean_title(title)

A title as the page shows it ([`visible_text()`](#annals.store.visible_text)). `ValueError` when blank, when
longer than `MAX_GROUP_TITLE`, or when it looks like it holds a key: who reads the page
or its link reads its title.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.entry_closed_by(owner_tags, entry)

A version’s `entry`, with `owner_tags` added to those the owner closed it with.

```pycon
>>> entry_closed_by(["private"], {"n": 1, "owner_tags": ["noindex"]})
{'n': 1, 'owner_tags': ['noindex', 'private']}
>>> entry_closed_by([], {"n": 1})
{'n': 1}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.store.folder_summary(files)

`12 images, 3 audio, 1 md` for a folder document’s excerpt.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.is_record(meta)

Whether `meta` is a record at all: one without its id, or whose tags are not tags,
says nothing to go by.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.store.is_sidecar_of(path, media)

True when `path` is timed text for `media`: `talk.vtt` or `talk.cues.json` for
`talk.mp3`, in the same folder (paths compare whole), the suffix in any case.

```pycon
>>> is_sidecar_of("a/talk.CHAPTERS.vtt", "a/talk.mp3"), is_sidecar_of("b/talk.vtt", "a/talk.mp3")
(True, False)
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.store.kind_of(filename)

The rendering kind of a file (a name or a path to one, not to a folder), from its extension.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.made_from(store, meta, `*`, read=None)

The metas of every document `meta`’s text was made from, all the way up (an
overview of a combined document carries the text of each document in that one), without
`meta` itself. The version a text was taken from is there beside the document as it is
now: a page made from private text stays so when its source is redacted, or deleted for
good (what `_marks_of()` kept of it is there, and still counts when a document comes
back under its id). One that nothing is known of is left out. `read` is a [`meta_reader()`](#annals.store.meta_reader) to share between several calls.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### annals.store.made_of(store, meta, `*`, read=None)

What a copy of `meta` in a room says of what it was made from: a hash for each
document ([`mark_of()`](#annals.store.mark_of)), since the id of one holds words of its title.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### annals.store.mark_of(doc_id)

Names a document without a word of its title.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.meta_reader(store)

A function giving the meta of a document or of a version of it (`<id>@<n>`), read
once each; `None` for one that is not there. Of one deleted for good it gives what was
kept (`_marks_of()`), `purged`. It sees what a view hides: a view that
hides a document must not hide it from the question of what was made from it.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### annals.store.mk_id(title, `*`, when=None)

`YYYYMMDD-HHMMSS-<slug>-<4 hex>`: sortable by time, readable in a URL.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.mk_pending_id(doc_id, `*`, when=None)

`<id>.r<YYYYMMDDHHMMSSffffff>-<hex>`: sorts in publication order.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.next_id(new_id)

The id to try when another of the same second and title has `new_id`: the same one
with the next hex, so that it always comes to one that is free.

```pycon
>>> next_id("20260102-030405-notes-00ff"), next_id("20260102-030405-notes-ffff")
('20260102-030405-notes-0100', '20260102-030405-notes-0000')
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.now_iso()

UTC timestamp with second precision, the format every meta.json uses.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.parents_of(meta)

`(id, version)` of each document a document’s text was made from, as its meta gives
them: the documents a combined one joins, the one an overview is of. The version is
`None` where the meta does not say it, the id where nobody could read it.

```pycon
>>> parents_of({"source": {"of": "a", "of_version": 2}})
[('a', 2)]
>>> parents_of({"source": {"combines": ["a", "b@1"]}}), parents_of({"source": "x"})
([('a', None), ('b', 1)], [(None, None)])
```

An overview of a document that had no version yet says so with a null: its first.

```pycon
>>> parents_of({"source": {"of": "a", "of_version": None}})
[('a', 1)]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None), [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]]

### annals.store.room_meta(meta, `*`, keys=frozenset({'created', 'excerpt', 'files', 'id', 'in_trash', 'kind', 'main', 'pdf', 'size', 'sizes', 'tags', 'title', 'updated', 'version', 'version_of', 'versions'}))

Only the fields of `meta` a room shows ([`ROOM_META_KEYS`](#annals.store.ROOM_META_KEYS)).

```pycon
>>> room_meta({"id": "a", "source": {"host": "h"}, "from_pending": "p", "versions": [{"n": 1, "from_pending": "p"}]})
{'id': 'a', 'versions': [{'n': 1}]}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.store.slugify(text, `*`, max_len=48)

Lowercase ascii words joined by hyphens; empty input becomes `doc`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.source_dir(meta)

The folder a document’s files were in when published (`source.path`), or `None`.

`source.path` is where `annals publish` read the document: a folder ends with
`/`, a file does not (its folder holds it and its sidecars).

```pycon
>>> source_dir({"source": {"path": "/w/notes/a.md"}})
'/w/notes'
>>> source_dir({"source": {"path": "/w/site/"}})
'/w/site'
>>> source_dir({"source": {"cwd": "/w"}}) is None
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.store.source_dirs(meta)

Every name of the folder a document was published from: [`source_dir()`](#annals.store.source_dir), then the
same folder with its symlinks resolved (`source.real`) when that differs, so a link
written either way finds it.

```pycon
>>> source_dirs({"source": {"path": "/link/a.md", "real": "/real/a.md"}})
['/link', '/real']
>>> source_dirs({"source": {"cwd": "/w"}})
[]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### annals.store.source_paths(meta)

`(absolute path, file)` for each file of a document, under each name of where it was
published from (`source.path`, then `source.real`; nothing when neither is recorded).

A folder’s files sit at folder + file. A file is its own recorded path exactly: a symlink
`a.md -> real/b.md` was `real/b.md` under its real name, not `real/a.md`; the
document’s other files sit beside it.

```pycon
>>> source_paths({"source": {"path": "/l/a.md", "real": "/r/b.md"}, "main": "a.md",
...               "files": ["a.md", "fig.png"]})
[('/l/a.md', 'a.md'), ('/l/fig.png', 'fig.png'), ('/r/b.md', 'a.md'), ('/r/fig.png', 'fig.png')]
>>> source_paths({"source": {"path": "/w/site/"}, "main": "index.md", "files": ["index.md"]})
[('/w/site/index.md', 'index.md')]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.store.sources_of(store, meta, `*`, read=None)

The id of every document `meta`’s text was made from, all the way up, whether it is
here, was deleted, or never came ([`made_from()`](#annals.store.made_from) gives the metas of those known here).

* **Return type:**
  [`set`](https://docs.python.org/3/builtins/stdtypes.html#set)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### annals.store.split_version(doc_id)

`("<id>", n)` from `<id>@<n>` (version `n`), `("<id>", None)` from an id.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### annals.store.title_and_excerpt(head, kind)

A title (markdown `# h1` or html `<title>`) and a plain-text excerpt of `head`.

An html title is text with its character references decoded, as a browser shows it,
less what would not show ([`visible_text()`](#annals.store.visible_text)):

```pycon
>>> title_and_excerpt("<title>S&#x27;entra&icirc;ner &amp; co&#46;</title>", "html")[0]
"S'entraîner & co."
>>> title_and_excerpt("<title>&#8203;&#x202E;</title>", "html")[0]
''
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### annals.store.visible_text(text)

`text` with control and invisible format characters dropped, whitespace collapsed.

The joiners are kept inside a word, where they shape it, and dropped at its ends,
where they show nothing: text of only joiners and spaces is blank.

```pycon
>>> visible_text(" a" + chr(0x200B) + chr(0x202E) + " b" + chr(10) + " c ")
'a b c'
>>> visible_text(chr(0x1F469) + chr(0x200D) + chr(0x1F4BB)) == chr(0x1F469) + chr(0x200D) + chr(0x1F4BB)
True
>>> visible_text(chr(0x200D)), visible_text(chr(0x200D) + " " + chr(0x200C) + chr(10) + chr(0x200D))
('', '')
>>> visible_text(chr(0x200D) + "Hello")
'Hello'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.store.withdrawn_from(store, meta, `*`, read=None)

The documents that `meta`’s text was made from and that were withdrawn since, all
the way up: while there is one, a share, a room and a copy leave `meta` out, as a read
token does. An id each, or a hash where the id is not known (a room).

One in the bin counts, and one that is here with a record nobody can read: what that one
was made from may be in the bin. One that is not here any more counts for what holds its text (a
combined document, a new version of one), not for an overview of it, which has a text of
its own, nor for a copy that came here without it (`away`). What closed an earlier
version where it was copied from (`closed_by`) closes it here, until that is here.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### annals.store.without_provenance(meta, `*`, keys=('source', 'artifact', 'sessions', 'carries', 'away', 'closed_by'))

`meta` without the keys that say where it came from.

```pycon
>>> without_provenance({"id": "a", "source": {"host": "h"}, "artifact": "x"})
{'id': 'a'}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
