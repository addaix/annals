# annals.share

Share links: one document (or a group) behind a public, unguessable, revocable link.

A share is a record under the data root, `shares/<token>.json`, written through the
same [`annals.target.Target`](annals.target.html.md#annals.target.Target) as the documents, so `annals share` works over ssh
exactly like `annals publish`. The record is the whole contract; the owner’s API, the
page’s Share button, the CLI and the public share server (`annals.share_api`) are
surfaces over it:

```default
{
 "token": "<22 url-safe chars, 128 random bits>",
 "title": "...", "created": "<iso>",
 "root": {"kind": "doc" | "group", "id": "<id>"},
 "docs": {"<doc id>": ["<file>", ...], ...},   # what the link may reach, and only that
 "expires": "<iso>" | null,
 "password": "scrypt$..." | null,               # a hash; the password is never stored
 "revoked": "<iso>" | null                       # a tombstone: a revoked link is a 404
}
```

`docs` is the scope. Every request of the public server is checked against it, never
against what the link was made from: a file not listed is a 404 even when it sits beside
the shared page, and a page or a link of the shared text that points outside the scope is
removed before the text leaves the server ([`filter_refs()`](#annals.share.filter_refs)), so the recipient sees
neither private ids nor private paths.

A document tagged `private` ([`PRIVATE_TAG`](#annals.share.PRIVATE_TAG), by the owner or by its publisher) is
refused unless the share is made with `allow_private`: a share hands out everything it
reaches, so sharing such a document takes a deliberate step ([`PrivateShareError`](#annals.share.PrivateShareError)).

The link itself (the token, the password gate, expiry, revocation) is a
`caplinks.CapabilityLinks` over these records; what is annals’ own is the scope
and the filtering. The password is a gate on the link, not an account: anyone who knows
both may read. It is hashed (stdlib `scrypt` by default, the `hasher` seam takes
argon2), and a correct one earns an HMAC cookie keyed by that hash, so changing the
password or revoking the link ends every open session.

### Module Attributes

| [`ANNALS_ID`](#annals.share.ANNALS_ID)        | an annals id (doc or group) as [`annals.store.mk_id()`](annals.store.html.md#annals.store.mk_id) makes them                                           |
|-------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`RAW_TEXT_TAGS`](#annals.share.RAW_TEXT_TAGS)    | elements whose content a browser reads as raw text (scripting on, as on a shared page): their content is still filtered as markup, and a `<script>` inside one opens nothing |
| [`FOREIGN_TAGS`](#annals.share.FOREIGN_TAGS)     | a `<script>` in it is markup to a browser, and `<script/>` is closed                                                                                                         |
| [`SVG_HTML_TAGS`](#annals.share.SVG_HTML_TAGS)    | its scripts are html scripts again                                                                                                                                           |
| [`XML_KINDS`](#annals.share.XML_KINDS)        | no raw text, no script exemption                                                                                                                                             |
| [`MARKUP_KINDS`](#annals.share.MARKUP_KINDS)     | a `<script>`'s text is code                                                                                                                                                  |
| [`CODE_KINDS`](#annals.share.CODE_KINDS)       | no markup, no css in them                                                                                                                                                    |
| [`SHARE_ALTERNATES`](#annals.share.SHARE_ALTERNATES) | the files every share answers under its link, which a page may name relatively                                                                                               |
| [`FEEDBACK_PATH`](#annals.share.FEEDBACK_PATH)    | the path, under a share's link, of its feedback form ([`annals.feedback`](annals.feedback.html.md#module-annals.feedback))                               |
| [`SHARE_FILES`](#annals.share.SHARE_FILES)      | every file, or only its pages and what they show                                                                                                                             |
| [`PRIVATE_TAG`](#annals.share.PRIVATE_TAG)      | the tag that keeps a document out of a share unless the share is made with `allow_private`                                                                                   |
| [`LOG_AGAIN_S`](#annals.share.LOG_AGAIN_S)      | A guard says a cause of refusing again only after this long.                                                                                                                 |
| [`SWAP_TRIES`](#annals.share.SWAP_TRIES)       | How often a document that reads as private for the first time is asked about again.                                                                                          |

### Functions

| [`annals_urls`](#annals.share.annals_urls)(text)                                 | The absolute links to annals document and group pages in `text`, once each, in order.                                                                                                                                                                                                                                                                                  |
|----------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`bare_annals_urls`](#annals.share.bare_annals_urls)(text)                            | `(start, end)` of each bare url in `text` that names an annals page, in order.                                                                                                                                                                                                                                                                                         |
| [`dir_of`](#annals.share.dir_of)(rel)                                       | The directory part of a relative path, with its trailing slash (`""` at the top).                                                                                                                                                                                                                                                                                      |
| [`feedback_of`](#annals.share.feedback_of)(record)                               | A share's feedback options (`{"discuss": bool}`), or `None` for a plain share.                                                                                                                                                                                                                                                                                         |
| [`filter_refs`](#annals.share.filter_refs)(text, kind, \*, files, shared[, ...]) | `text` with every reference outside the share removed (or rewritten).                                                                                                                                                                                                                                                                                                  |
| [`is_private`](#annals.share.is_private)(store, meta, owners, \*[, read])       | Whether the document of `meta` is private, as [`private_among()`](#annals.share.private_among) says it.                                                                                                                                                                                                                                                |
| [`line_starts`](#annals.share.line_starts)(text)                                 | Where each line of `text` starts, as `HTMLParser.getpos` counts lines: a newline ends one, and nothing else does (`str.splitlines` knows ten more ends).                                                                                                                                                                                                               |
| [`linked_scope`](#annals.share.linked_scope)(read_text)                           | `meta -> files`: a document's page and what it shows or links to, page after page.                                                                                                                                                                                                                                                                                     |
| [`make_share`](#annals.share.make_share)(shares, ref, \*[, base, include, ...]) | Make a share link: the one function behind the page's Share button and `annals share`.                                                                                                                                                                                                                                                                                 |
| [`private_among`](#annals.share.private_among)(store, doc_ids, owners, \*[, read]) | The metas of those of `doc_ids` that are tagged [`PRIVATE_TAG`](#annals.share.PRIVATE_TAG) by the owner (`owners`: each place the owner's tags may be) or the publisher, or that carry the text of one that is: a combined document, an overview ([`annals.store.made_from()`](annals.store.html.md#annals.store.made_from)). |
| [`ref_decider`](#annals.share.ref_decider)(\*, from_dir, files, shared[, ...])   | `url -> new url` (often the same) or `None` (remove it).                                                                                                                                                                                                                                                                                                               |
| [`references`](#annals.share.references)(text, kind, \*[, from_dir])            | What a page points at: files of its document, and annals pages (by id).                                                                                                                                                                                                                                                                                                |
| [`refuse_withdrawn`](#annals.share.refuse_withdrawn)(store, meta, \*[, read])         | `ValueError` when `meta` was made from a document withdrawn since.                                                                                                                                                                                                                                                                                                     |
| [`remove_unshared_ids`](#annals.share.remove_unshared_ids)(text, shared, \*[, files])    | `text` with every annals id that `shared` does not map replaced by a marker, also one that is percent-encoded.                                                                                                                                                                                                                                                         |
| [`resolve_rel`](#annals.share.resolve_rel)(url[, from_dir])                      | A relative url as a file path inside the document, or `None` if it is not one.                                                                                                                                                                                                                                                                                         |
| [`said_private`](#annals.share.said_private)(titles)                              | Which documents were refused, and why, for every surface that hands documents out.                                                                                                                                                                                                                                                                                     |
| [`said_withdrawn`](#annals.share.said_withdrawn)(meta, gone)                        | Why a document made from `gone` is not handed out, and the way on.                                                                                                                                                                                                                                                                                                     |
| [`script_bodies`](#annals.share.script_bodies)(text, \*[, xml])                    | `(start, end)` of the text of each `<script>` element of an html page.                                                                                                                                                                                                                                                                                                 |
| [`share_links`](#annals.share.share_links)(base, token, \*[, feedback])          | The forms of one share link: `page` (people, and fetchers that run no script), `markdown` (agents: the whole share as one text) and `pdf` (images inside, or for an upload), and with `feedback` the link where readers highlight and comment; empty when no share server is configured.                                                                               |
| [`share_token`](#annals.share.share_token)(ref, known)                           | The share token in `ref`: a token, or any link under a share's ([`share_links()`](#annals.share.share_links), one of its documents or files), with whatever punctuation a sentence left at its ends.                                                                                                                                                 |
| [`share_url`](#annals.share.share_url)(base, token)                            | The link a recipient opens, or `None` when no share server is configured.                                                                                                                                                                                                                                                                                              |
| [`tags_reader`](#annals.share.tags_reader)(target, \*[, ttl_s, clock])           | A function giving [`tags_through()`](#annals.share.tags_through) `target`, read at most once per `ttl_s` seconds.                                                                                                                                                                                                                                     |
| [`tags_through`](#annals.share.tags_through)(target)                              | The owner's tags under `target`'s root, read once through the target (over ssh too).                                                                                                                                                                                                                                                                                   |
| [`text_kind`](#annals.share.text_kind)(rel)                                    | How [`filter_refs()`](#annals.share.filter_refs) reads a file: `md`, `html`, `svg`, `script` or another kind of [`annals.store.kind_of()`](annals.store.html.md#annals.store.kind_of).                                                                                                                                        |
| [`withdrawn_among`](#annals.share.withdrawn_among)(store, doc_ids)                   | Those of `doc_ids` that were made from a document withdrawn since ([`annals.store.withdrawn_from()`](annals.store.html.md#annals.store.withdrawn_from)).                                                                                                                                                                                        |

### Classes

| [`SaidLately`](#annals.share.SaidLately)(\*[, again_s, clock])              | Which causes were logged lately, so that one that comes and goes is said once in a while.   |
|------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------|
| [`ShareRefs`](#annals.share.ShareRefs)(root, link, live)                   | The share links a shared text may keep although they are on the owner's host.               |
| [`Shares`](#annals.share.Shares)(store, \*[, hasher, clock, tags, ...]) | Create, read, list and revoke shares of a `DocStore`'s documents.                           |

### Exceptions

| [`GroupShareError`](#annals.share.GroupShareError)                 | A group was given where one document was to be shared.                                                                                   |
|----------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------|
| [`OtherTitleError`](#annals.share.OtherTitleError)                 | The document (or group) to share does not have the title that was expected.                                                              |
| [`PrivateShareError`](#annals.share.PrivateShareError)(titles)       | A share would reach documents tagged [`PRIVATE_TAG`](#annals.share.PRIVATE_TAG) and was not made with `allow_private`. |
| [`TagFileError`](#annals.share.TagFileError)(message, \*, kind) | The owner's tag file could not be read.                                                                                                  |

### annals.share.ANNALS_ID *= '\\\\d{8}-\\\\d{6}-[a-z0-9]+(?:-[a-z0-9]+)\*'*

an annals id (doc or group) as [`annals.store.mk_id()`](annals.store.html.md#annals.store.mk_id) makes them

### annals.share.CODE_KINDS *= frozenset({'script'})*

no markup, no css in them

* **Type:**
  kinds of text that are code (or data) through and through

### annals.share.FEEDBACK_PATH *= 'feedback'*

the path, under a share’s link, of its feedback form ([`annals.feedback`](annals.feedback.html.md#module-annals.feedback))

### annals.share.FOREIGN_TAGS *= frozenset({'math', 'svg'})*

a `<script>` in it is markup to a browser, and `<script/>` is closed

* **Type:**
  foreign content

### *exception* annals.share.GroupShareError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A group was given where one document was to be shared.

### annals.share.LOG_AGAIN_S *= 3600.0*

A guard says a cause of refusing again only after this long.

### annals.share.MARKUP_KINDS *= frozenset({'html', 'svg', 'xhtml'})*

a `<script>`’s text is code

* **Type:**
  kinds of text that are markup a browser runs scripts in

### *exception* annals.share.OtherTitleError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The document (or group) to share does not have the title that was expected.

### annals.share.PRIVATE_TAG *= 'private'*

the tag that keeps a document out of a share unless the share is made with `allow_private`

### *exception* annals.share.PrivateShareError(titles)

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A share would reach documents tagged [`PRIVATE_TAG`](#annals.share.PRIVATE_TAG) and was not made with `allow_private`.

`reason` says what was refused and why; each surface words the way past it (the
message adds the command line’s and the API’s).

### annals.share.RAW_TEXT_TAGS *= frozenset({'iframe', 'noembed', 'noframes', 'noscript', 'xmp'})*

elements whose content a browser reads as raw text (scripting on, as on a shared page):
their content is still filtered as markup, and a `<script>` inside one opens nothing

### annals.share.SHARE_ALTERNATES *= ('share.md', 'share.pdf')*

the files every share answers under its link, which a page may name relatively

### annals.share.SHARE_FILES *= ('all', 'sources', 'linked')*

every file, or only its pages and what they show

* **Type:**
  what of each document a share reaches

### annals.share.SVG_HTML_TAGS *= frozenset({'desc', 'foreignobject', 'title'})*

its scripts are html scripts again

* **Type:**
  html inside svg (an “integration point”)

### annals.share.SWAP_TRIES *= 3*

How often a document that reads as private for the first time is asked about again.

### *class* annals.share.SaidLately(\*, again_s=3600.0, clock=<built-in function monotonic>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Which causes were logged lately, so that one that comes and goes is said once in a while.

```pycon
>>> now = [0.0]
>>> said = SaidLately(again_s=10, clock=lambda: now[0])
>>> said.due("a"), said.due("b"), said.due("a")
(True, True, False)
>>> now[0] = 10.0
>>> said.due("a")
True
```

### *class* annals.share.ShareRefs(root, link, live)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The share links a shared text may keep although they are on the owner’s host.

A share link is public by construction (its token is the access), so a link to a live
share stays, whichever share it is: the page’s own `share.md` for agents, another
share’s page. `root` is the share server’s path (`"/api/annals_share"`; `""` when
it answers at the root), `link` this share’s address (`"<root>/<token>"`) and
`live(token)` whether a share is live (not revoked, not expired). A relative
`share.md` or `share.pdf` names this share’s own, wherever the page is.

```pycon
>>> refs = ShareRefs(root="/s", link="/s/OWN", live={"OWN", "OTHER"}.__contains__)
>>> refs("https://host.example/s/OTHER/#A10"), refs("share.md"), refs("./share.pdf")
('https://host.example/s/OTHER/#A10', '/s/OWN/share.md', '/s/OWN/share.pdf')
>>> refs("/s/GONE/"), refs("/s/OWN/../../annals/d/x"), refs("/annals/")
(None, None, None)
```

### *class* annals.share.Shares(store, \*, hasher=None, clock=<function now_utc>, tags=None, ttl_s=2.0, scan=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Create, read, list and revoke shares of a `DocStore`’s documents.

What a share reaches (its scope) is decided here; the link itself is `links`, a
`caplinks.CapabilityLinks` over the records under `shares/`. `hasher`
hashes link passwords (stdlib scrypt by default); `clock` returns the current UTC
`datetime` (tests pin it). To find documents tagged [`PRIVATE_TAG`](#annals.share.PRIVATE_TAG), each share
reads the owner’s tag file through the target ([`tags_through()`](#annals.share.tags_through): here or over ssh,
and a damaged file refuses the share), and `tags` as well when given (the API’s own
store, which may hold tags not written to that file).

#### check_password(record, password)

Whether `password` opens `record`.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### create(ref, `*`, include=None, exclude=(), password=None, expires='7d', title=None, files_of=None, feedback=None, allow_private=False, allow_keys=False)

Share a document or a group (`ref` is its id); return the record (no hash).

A document is shared with all its files unless `include` names some (the page
itself always goes); `include` may also name annals pages the document links
to, which then open inside the share. A group is shared with all its documents
unless `include` names some. `exclude` removes files (or a group’s documents).
A linked page goes with the files it shows. `expires` is anything
`parse_expires()` reads, 7 days by default (`"never"` for none); `password`
gates the link (at least `caplinks.MIN_PASSWORD_LEN` characters).
`files_of(meta)` narrows which files of each of a group’s documents go (all of
them by default; [`annals.notebook.source_scope()`](annals.notebook.html.md#annals.notebook.source_scope) keeps only the pages and
what they show). `feedback` (`{"discuss": bool}`) makes it a feedback share
([`annals.feedback`](annals.feedback.html.md#module-annals.feedback)). A share reaching any document tagged [`PRIVATE_TAG`](#annals.share.PRIVATE_TAG)
is refused ([`PrivateShareError`](#annals.share.PrivateShareError), before anything is written) unless
`allow_private`; the record returned then lists their ids in `private` (it is
not stored). So is one that opens what looks like a key or a token
([`annals.keys`](annals.keys.html.md#module-annals.keys)), unless `allow_keys`; the record returned says where in
`keys` and, in `unchecked`, what was not looked at (neither is stored).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### forget(doc_id)

No link opens `doc_id` any more: one made for it is revoked, and one that
reaches others too goes on without it.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### included(record)

`(meta, files)` for each document of a share still there, in the share’s order.

`files` are the document’s files the share includes; a document deleted or in
the bin since the link was made is left out.

* **Return type:**
  [`list`](#annals.share.Shares.list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)], [`list`](#annals.share.Shares.list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]]

#### is_live(token)

Whether `token` opens a share now (not revoked, not expired, in sight).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### list(`*`, all=False)

Every share, newest first, without hashes; `all` adds revoked and expired.

* **Return type:**
  [`list`](#annals.share.Shares.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### private(doc_ids, `*`, read=None)

The metas of `doc_ids` a share may not reach unasked ([`private_among()`](#annals.share.private_among)).

* **Return type:**
  [`list`](#annals.share.Shares.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### record(token)

The stored record (hash included), revoked or not; `None` if there is none.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### resources(doc_id)

What the Share dialog offers for a document: its files, and the pages it links.

`{"main", "files": [{"rel", "kind", "size", "referenced"}], "pages": [{"id",
"title", "kind"}]}`. `referenced` marks the files the page itself shows or
links; `pages` are the other annals documents its text links to.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### revoke(token)

End a link now (idempotent). The record stays, as a tombstone, for the list.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### state_of(doc_ids)

What each document says of itself now: another value, another version.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### status(token, `*`, at=None)

`("ok" | "expired" | "missing", record)`; a revoked link is `missing`.

The record of a live link holds the documents it reaches now: those that became
[`PRIVATE_TAG`](#annals.share.PRIVATE_TAG) since it was made are left out (by the owner, by a new version,
or because they were made from one), and with none left, or without the document it
was made for, the link is `missing`. A link made with `allow_private`, and one
from before links recorded that, reaches them still. No link reaches what was made
from a document that is in the bin ([`annals.store.withdrawn_from()`](annals.store.html.md#annals.store.withdrawn_from)).

`at` ([`state_of()`](#annals.share.Shares.state_of)) are the versions the caller is about to read: an answer
kept from before one of them does not count.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

#### unlock_value(record)

The cookie value a correct password earns.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### unlocked(record, value, `*`, max_age_s)

Whether a cookie value is a live unlock of this record (no password: always).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### with_closed(records)

`records` for the owner’s list, with `closed: True` on each link that opens
nothing now, because what it was made for became private, or was made from a
document that is in the bin ([`status()`](#annals.share.Shares.status)).

* **Return type:**
  [`list`](#annals.share.Shares.list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### *exception* annals.share.TagFileError(message, `*`, kind)

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The owner’s tag file could not be read. `kind` names the cause by its type, not
its text (ssh’s stderr differs between attempts), so a caller that logs once per
cause logs once for one failing file (#228).

### annals.share.XML_KINDS *= frozenset({'svg', 'xhtml'})*

no raw text, no script exemption

* **Type:**
  kinds read as xml (by extension, never by sniffing)

### annals.share.annals_urls(text)

The absolute links to annals document and group pages in `text`, once each, in order.

Any host: which annals a link belongs to is the reader’s config to decide
([`annals.config.link_target()`](annals.config.html.md#annals.config.link_target)). Relative links (`../d/<id>`) are not found:
a document’s own links to its annals are absolute, as `annals publish` prints them.

```pycon
>>> annals_urls("see **[map](https://a.example.io/annals/d/20261119-075018-the-map-4a58)**, "
...             "<https://b.example.com/annals/g/20261117-163049-set?f=x> and "
...             "https://a.example.io/annals/d/20261119-075018-the-map-4a58 again")
['https://a.example.io/annals/d/20261119-075018-the-map-4a58', 'https://b.example.com/annals/g/20261117-163049-set']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### annals.share.bare_annals_urls(text)

`(start, end)` of each bare url in `text` that names an annals page, in order.

A url is a run of url characters from its first `http(s)://` or `/` up to the end of
the run, holding `/d/<id>` (or `/g/`, `/raw/`, …). Found from the anchor
outwards, so the time is linear in the text: a lazy regex scanning from every `/`
of a long base64 run (an inline `data:` image) took minutes (#171, #172).

```pycon
>>> t = "see https://x.org/annals/d/20261119-075018-the-map-4a58?f=a and /a/g/20261117-163049-set."
>>> [t[s:e] for s, e in bare_annals_urls(t)]
['https://x.org/annals/d/20261119-075018-the-map-4a58?f=a', '/a/g/20261117-163049-set.']
```

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int)]]

### annals.share.dir_of(rel)

The directory part of a relative path, with its trailing slash (`""` at the top).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.share.feedback_of(record)

A share’s feedback options (`{"discuss": bool}`), or `None` for a plain share.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.share.filter_refs(text, kind, `*`, files, shared, from_dir='', private_hosts=(), share_refs=None)

`text` with every reference outside the share removed (or rewritten).

`files` are the document’s files the share includes; `shared(id)` maps an annals
id to where the recipient opens it (in scope) or `None` (not shared). A markdown
image out of scope disappears, a link keeps its words; an html attribute goes; a bare
annals url becomes “(link not shared)” and a bare annals id “(not shared)”. The text
of the page itself is the owner’s: only references are touched. An absolute url on
one of `private_hosts` (the owner’s own) goes too, whatever its path, unless
`share_refs` ([`ShareRefs`](#annals.share.ShareRefs)) keeps it as a live share’s link. Every kind of
text is filtered (markdown, html, plain text, svg): only markdown syntax is markdown’s.

Code is the owner’s too, and runs as written (#172): the text of an html or svg page’s
`<script>` elements, and a `script` file ([`text_kind()`](#annals.share.text_kind): `.js`, `.json`, …),
lose only their annals urls and ids and the absolute urls the share may not reach (the
owner’s hosts), each replaced by a marker. Nothing reads them as
markup or css, where `a.data={}` looked like an attribute and broke the page.
`kind` is [`text_kind()`](#annals.share.text_kind) of the file. Best effort by design, and the second line of defence: the share server answers 404
for anything outside the share however the text names it.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.share.is_private(store, meta, owners, `*`, read=None)

Whether the document of `meta` is private, as [`private_among()`](#annals.share.private_among) says it.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.share.line_starts(text)

Where each line of `text` starts, as `HTMLParser.getpos` counts lines: a newline
ends one, and nothing else does (`str.splitlines` knows ten more ends).

```pycon
>>> line_starts("a\r\nb\x0cc\u2028d\n")
[0, 3, 9]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`int`](https://docs.python.org/3/builtins/functions.html#int)]

### annals.share.linked_scope(read_text)

`meta -> files`: a document’s page and what it shows or links to, page after page.

A file nothing points at stays out. A document that is not a page goes whole: a folder
(which shows the list of its files), a gallery, a recording and its transcript, a pdf.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.share.make_share(shares, ref, `*`, base=None, include=None, exclude=(), password=None, expires='7d', title=None, files='all', feedback=False, discuss=False, allow_private=False, allow_keys=False, expect_title=None, one_document=False)

Make a share link: the one function behind the page’s Share button and `annals share`.

Returns the record (no password hash) with `url`, the page a recipient opens, and
`links`, its forms ([`share_links()`](#annals.share.share_links)), both `None`/empty when `base`, the share
server’s address, is not known. `files="sources"` shares only each document’s pages
and what they show ([`annals.notebook.source_scope()`](annals.notebook.html.md#annals.notebook.source_scope)), for a notebook. `feedback`
lets the link’s readers highlight and comment ([`annals.feedback`](annals.feedback.html.md#module-annals.feedback); `links` then has
`feedback`, the link to hand over); with `discuss` they also see and answer each
other’s comments. A share reaching a document tagged [`PRIVATE_TAG`](#annals.share.PRIVATE_TAG) is refused
([`PrivateShareError`](#annals.share.PrivateShareError)) unless `allow_private`; `private` in the result lists
the ids of those it reached anyway. One that opens what looks like a key or a token is
refused too ([`annals.keys.KeysFound`](annals.keys.html.md#annals.keys.KeysFound)) unless `allow_keys`; `keys` then says
where, and `unchecked` what was not looked at. `expect_title` is the
title the person who agreed was told: a reference to anything else is refused
([`OtherTitleError`](#annals.share.OtherTitleError)). `one_document` refuses a group, which opens every document in
it under one title ([`GroupShareError`](#annals.share.GroupShareError)). The other arguments are [`Shares.create()`](#annals.share.Shares.create)’s.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.share.private_among(store, doc_ids, owners, `*`, read=None)

The metas of those of `doc_ids` that are tagged [`PRIVATE_TAG`](#annals.share.PRIVATE_TAG) by the owner
(`owners`: each place the owner’s tags may be) or the publisher, or that carry the
text of one that is: a combined document, an overview
([`annals.store.made_from()`](annals.store.html.md#annals.store.made_from)). `read` is a [`annals.store.meta_reader()`](annals.store.html.md#annals.store.meta_reader) to
share between calls.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### annals.share.ref_decider(`*`, from_dir, files, shared, private_hosts=(), share_refs=None)

`url -> new url` (often the same) or `None` (remove it).

The one rule of what a shared text may point at; [`filter_refs()`](#annals.share.filter_refs) applies it to
the references it finds in text, [`annals.notebook`](annals.notebook.html.md#module-annals.notebook) to a rendered page’s links.
`share_refs` (a [`ShareRefs`](#annals.share.ShareRefs)) keeps links to live shares, which the owner’s
host would otherwise remove; without it every link to the owner’s host goes.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### annals.share.references(text, kind, `*`, from_dir='')

What a page points at: files of its document, and annals pages (by id).

`{"files": [rel, ...], "ids": [annals id, ...]}`, each in first-seen order; it
feeds the Share dialog, which offers them to the owner.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.share.refuse_withdrawn(store, meta, `*`, read=None)

`ValueError` when `meta` was made from a document withdrawn since.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.share.remove_unshared_ids(text, shared, `*`, files=())

`text` with every annals id that `shared` does not map replaced by a marker, also
one that is percent-encoded. What looks like an id in the name of one of `files`, which
the share includes, stays where that name is written: a photo may be named by its date.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.share.resolve_rel(url, from_dir='')

A relative url as a file path inside the document, or `None` if it is not one.

```pycon
>>> resolve_rel("img/a.png?x=1#y", "notes/")
'notes/img/a.png'
>>> resolve_rel("../../etc/passwd") is None, resolve_rel("https://x.org/a") is None
(True, True)
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.share.said_private(titles)

Which documents were refused, and why, for every surface that hands documents out.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.share.said_withdrawn(meta, gone)

Why a document made from `gone` is not handed out, and the way on.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.share.script_bodies(text, `*`, xml=False)

`(start, end)` of the text of each `<script>` element of an html page.

The start tags are those an html parser finds (so not one inside a comment or an
attribute value), and a script’s text runs to the first `</script`, as in a browser.

```pycon
>>> t = '<p title="<script>"><!-- <script>x --><script type="module">a.data={}</script><b>'
>>> [t[s:e] for s, e in script_bodies(t)]
['a.data={}']
```

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`int`](https://docs.python.org/3/builtins/functions.html#int)]]

### annals.share.share_links(base, token, `*`, feedback=False)

The forms of one share link: `page` (people, and fetchers that run no script),
`markdown` (agents: the whole share as one text) and `pdf` (images inside, or for an
upload), and with `feedback` the link where readers highlight and comment; empty when
no share server is configured. [`annals.share_page`](annals.share_page.html.md#module-annals.share_page), [`annals.feedback`](annals.feedback.html.md#module-annals.feedback).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### annals.share.share_token(ref, known)

The share token in `ref`: a token, or any link under a share’s ([`share_links()`](#annals.share.share_links),
one of its documents or files), with whatever punctuation a sentence left at its ends.
`known` says whether a path segment is a token; when none is, the last segment is
returned, for the caller to look up as something else.

```pycon
>>> share_token("https://x.com/shared/tok/feedback?a=1", {"tok"}.__contains__)
'tok'
>>> share_token("(https://x.com/shared/tok).", {"tok"}.__contains__)
'tok'
>>> share_token("https://x.com/annals/d/some-page", {"tok"}.__contains__)
'some-page'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.share.share_url(base, token)

The link a recipient opens, or `None` when no share server is configured.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.share.tags_reader(target, `*`, ttl_s=2.0, clock=None)

A function giving [`tags_through()`](#annals.share.tags_through) `target`, read at most once per `ttl_s` seconds.

For a guard asked about many documents per request (a read token’s listing): one read
of the tag file, here or over ssh, serves them all, and a retag made on another machine
counts within `ttl_s`. A file that cannot be read is the same `ValueError` on every
call until it is read again, so the guard refuses for that long rather than passes.
`read(fresh=True)` reads it now, whenever it was read last.
`clock` gives monotonic seconds (tests pin it). The mapping is read-only and so is
each tag list in it (a tuple), since one read serves every caller.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis), [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]]]

### annals.share.tags_through(target)

The owner’s tags under `target`’s root, read once through the target (over ssh too).

No tag file is no tags; a file that cannot be read or is not a JSON object is a
`ValueError`, so a guard that needs the tags refuses rather than passes (the tag
store itself reads a damaged file as empty). So is a damaged file that was set aside:
the tag store does that when a tag is next written, and the file that takes its place
holds none of the tags that kept documents private. An entry that is not a list of text
tags is skipped, as the tag store skips it.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.share.text_kind(rel)

How [`filter_refs()`](#annals.share.filter_refs) reads a file: `md`, `html`, `svg`, `script` or another
kind of [`annals.store.kind_of()`](annals.store.html.md#annals.store.kind_of).

```pycon
>>> [text_kind(f) for f in ("a.md", "b.htm", "c.svg", "app.js", "d.json", "e.txt", "f.xhtml")]
['md', 'html', 'svg', 'script', 'script', 'text', 'xhtml']
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.share.withdrawn_among(store, doc_ids)

Those of `doc_ids` that were made from a document withdrawn since
([`annals.store.withdrawn_from()`](annals.store.html.md#annals.store.withdrawn_from)).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
