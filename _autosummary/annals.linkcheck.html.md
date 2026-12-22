# annals.linkcheck

Find what a document mentions without linking to it: the owner reads on a phone and clicks through.

A published report says “Karl asked on 10-29 in #tech-app-test” or “see owner/repo#12”.
Without a link the reader has to go and find the message or the issue, often on a phone.
This module finds such mentions so `annals publish` can warn the author. It only warns
and never blocks: the author decides.

Two kinds, both in markdown or plain text (code spans and fenced blocks are ignored):

- `issue`: a GitHub-style reference, `owner/repo#12` or a bare `#12`, outside a link;
- `message`: a line that points at one message (a message, a thread, a DM, a reply, a
  post, someone who asked, said or wrote, or a `#channel`) tied to a date,
  and has no web address at all. A dated pointer to a conversation names one message, so it should be
  its permalink. Headings and date ranges (“2026-10-04 → 2026-11-07”) are periods, not
  messages, and are skipped.

```pycon
>>> doc = '''# Catch-up
... - Karl asked on 2026-10-29 in #tech-app-test what was missing.
... - Karl asked on [2026-10-29](https://x.slack.com/archives/C1/p1) in #tech-app-test.
... - Tracked in inoocq/meta#7 and #12.
... - Tracked in [inoocq/meta#7](https://github.com/inoocq/meta/issues/7).
... - Run `git log #3` here.
... ## Slack, 2026-10-04 → 2026-11-07
... - 574 messages from 2026-10-04 to 2026-11-07, Slack read by hand until 10-04.
... '''
>>> [(m.line, m.kind, m.ref) for m in unlinked_mentions(doc)]
[(2, 'message', 'Slack/chat message of 2026-10-29'), (4, 'issue', 'inoocq/meta#7'), (4, 'issue', '#12')]
```

Ordinary prose is not flagged: a colour, a date that is not tied to the conversation word, a
table row.

```pycon
>>> prose = '''A base surface of #121212 and #0b0b12.
... The composition review of 2026-11-12 [19] found that the owner's reply reaches an agent.
... | library | archived, last push 2026-09-18 | can post to a URL |
... Released 2026-05-01; its documentation said nothing about this.
... '''
>>> unlinked_mentions(prose)
[]
```

### Module Attributes

| [`URL`](#annals.linkcheck.URL)                 | a web address anywhere on a line                                                                                                                                              |
|----------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`MD_LINK`](#annals.linkcheck.MD_LINK)             | a markdown link or image `[text](url)`, or an autolink `<url>`                                                                                                                |
| [`CODE_SPAN`](#annals.linkcheck.CODE_SPAN)           | an inline code span                                                                                                                                                           |
| [`ISSUE_REF`](#annals.linkcheck.ISSUE_REF)           | a GitHub-style issue or PR reference, qualified or bare.                                                                                                                      |
| [`CONVERSATION`](#annals.linkcheck.CONVERSATION)        | words that point at one message, and a #channel (letters, not a number)                                                                                                       |
| [`DATE_RANGE`](#annals.linkcheck.DATE_RANGE)          | a period between two dates, which names no single message                                                                                                                     |
| [`MAX_LISTED`](#annals.linkcheck.MAX_LISTED)          | how many mentions a warning lists before it says "and N more"                                                                                                                 |
| [`MD_HREF`](#annals.linkcheck.MD_HREF)             | its text may hold brackets in pairs and run over a line's end, not over an empty line; a link inside it is the link, not what is around it                                    |
| [`PATH_LINK_MAX_FILES`](#annals.linkcheck.PATH_LINK_MAX_FILES) | at most this many markdown files of a document, and this many bytes of them, are read for links to other documents on each view (a 13 MB folder took half a second otherwise) |

### Functions

| [`link_paths`](#annals.linkcheck.link_paths)(texts, \*, folders[, own, skip])   | `{target: [absolute path, ...]}` for the relative links of a document's markdown files.                                                                                  |
|------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`link_targets`](#annals.linkcheck.link_targets)(text, \*, rel)                   | `(line, href, target)` for each relative link of the markdown file `rel`: `target` is the path it names, relative to the document's root (`..` kept where it leaves it). |
| [`path_links`](#annals.linkcheck.path_links)(store, meta, \*[, skip, ...])      | The documents the relative links of `meta`'s markdown name by where they were published.                                                                                 |
| [`relative_links`](#annals.linkcheck.relative_links)(text)                          | Every relative markdown link target in `text`, with its line: what needs a file beside it.                                                                               |
| [`unlinked_mentions`](#annals.linkcheck.unlinked_mentions)(text)                       | Every issue reference and dated conversation mention in `text` that has no link.                                                                                         |
| [`unlinked_warning`](#annals.linkcheck.unlinked_warning)(text, \*[, max_listed])      | A one-paragraph warning naming the unlinked mentions in `text`, or None if there are none.                                                                               |
| [`unresolved_links`](#annals.linkcheck.unresolved_links)(text, \*, rel, files[, ...]) | What is wrong with the relative links of the markdown file `rel`, one line each.                                                                                         |

### Classes

| [`Mention`](#annals.linkcheck.Mention)(line, kind, ref)   | One unlinked mention: the 1-based `line`, its `kind` and the `ref` it names.   |
|-----------------------------------------------------------------------------|--------------------------------------------------------------------------------|

### annals.linkcheck.CODE_SPAN *= re.compile('\`[^\`]\*\`')*

an inline code span

### annals.linkcheck.CONVERSATION *= re.compile('\\\\b(?:message|thread|DM|e-?mail|reply|replied|post|posted|asked|said|wrote)\\\\b|(?<![\\\\w&/])#[a-z][\\\\w-]\*[a-z]\\\\b', re.IGNORECASE)*

words that point at one message, and a #channel (letters, not a number)

### annals.linkcheck.DATE_RANGE *= re.compile('(?<![\\\\d-])\\\\b(?:\\\\d{4}-)?(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\\\\d|3[01])\\\\b\\\\s\*(?:→|->|–|—|to|-)\\\\s\*(?<![\\\\d-])\\\\b(?:\\\\d{4}-)?(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\\\\d|3[01])\\\\b')*

a period between two dates, which names no single message

### annals.linkcheck.ISSUE_REF *= re.compile('(?<![\\\\w/&#])(?:[A-Za-z0-9][\\\\w.-]\*/[\\\\w.-]+#\\\\d+|#(?!\\\\d{6}\\\\b|\\\\d{8}\\\\b)\\\\d+)\\\\b')*

a GitHub-style issue or PR reference, qualified or bare. A bare `#` and six or eight
digits (`#121212`, `#12121280`) is a colour far more often than an issue

### annals.linkcheck.MAX_LISTED *= 5*

how many mentions a warning lists before it says “and N more”

### annals.linkcheck.MD_HREF *= re.compile('(?<!!)\\\\[(?:[^\\\\[\\\\]\\\\n]|\\\\n(?![ \\\\t]\*\\\\n)|\\\\[[^\\\\[\\\\]\\\\n]{0,300}\\\\](?!\\\\([ \\\\t]\*(?:\\\\n[ \\\\t]\*)?(?:<[^<>\\\\n]\*>|(?!<)(?:[^\\\\s()]|\\\\([^\\\\s()]\*\\\\))+)(?:(?=\\\\s)[ \\\\t]\*(?:\\\\n[ \\\\t]\*)?(?:"[^"]{0,1000}"|\\'[)*

its text may hold brackets in pairs and run over a
line’s end, not over an empty line; a link inside it is the link, not what is around it

* **Type:**
  a markdown link `[text](target)`

### annals.linkcheck.MD_LINK *= re.compile('!?\\\\[[^\\\\]]\*\\\\]\\\\([^)]\*\\\\)|<https?://[^>]+>')*

a markdown link or image `[text](url)`, or an autolink `<url>`

### *class* annals.linkcheck.Mention(line, kind, ref)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One unlinked mention: the 1-based `line`, its `kind` and the `ref` it names.

### annals.linkcheck.PATH_LINK_MAX_FILES *= 20*

at most this many markdown files of a document, and this many bytes of them, are read
for links to other documents on each view (a 13 MB folder took half a second otherwise)

### annals.linkcheck.URL *= re.compile('https?://\\\\S+')*

a web address anywhere on a line

### annals.linkcheck.link_paths(texts, `*`, folders, own=(), skip=())

`{target: [absolute path, ...]}` for the relative links of a document’s markdown files.

`texts` maps each file (relative to the document’s root) to its text, `folders` are
the names of where that root was on the publishing machine
([`annals.store.source_dirs()`](annals.store.html.md#annals.store.source_dirs): one path for each). A target that is a file of the
document itself (`own`) or in `skip` is left out.

```pycon
>>> link_paths({"sub/a.md": "[b](b.md) [c](../../notes/c.md) [me](a.md)"},
...            folders=["/w"], own=["sub/a.md"])
{'sub/b.md': ['/w/sub/b.md'], '../notes/c.md': ['/notes/c.md']}
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.linkcheck.link_targets(text, `*`, rel)

`(line, href, target)` for each relative link of the markdown file `rel`: `target`
is the path it names, relative to the document’s root (`..` kept where it leaves it).

```pycon
>>> link_targets("[b](b.md#x) [c](../notes/c%20d.md) [top](#top)", rel="sub/a.md")
[(1, 'b.md#x', 'sub/b.md'), (1, '../notes/c%20d.md', 'notes/c d.md')]
>>> link_targets("[up](../../up.md)", rel="a.md")
[(1, '../../up.md', '../../up.md')]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.linkcheck.path_links(store, meta, `*`, skip=(), max_files=20, max_bytes=1000000)

The documents the relative links of `meta`’s markdown name by where they were published.

A link in `a.md` to `b.md` or `../notes/c.md` names a file beside it on the
publishing machine. When that file was published as a document of its own (another
call, no shared group), this maps the link’s target (relative to the document’s root,
`..` kept; [`link_targets()`](#annals.linkcheck.link_targets)) to `{"id", "file"?}`
([`annals.store.DocStore.published_from()`](annals.store.html.md#annals.store.DocStore.published_from), same host only), so the page can open
it. Targets that are the document’s own files or in `skip` (already resolved) are not
looked up, and the store is listed only when one is left. When a target has several
names (the folder by its link and by its real path), the newest document published from
any of them wins. At most `max_files` markdown files and `max_bytes` of them are read,
by the sizes `meta` records or, for a document that recorded none, the files’ own sizes;
a file whose size cannot be told is not read. `store` is a
[`DocStore`](annals.store.html.md#annals.store.DocStore) (any that hides documents never names one).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.linkcheck.relative_links(text)

Every relative markdown link target in `text`, with its line: what needs a file beside it.

Web, mail and in-page (`#`) links are not relative; code is skipped. The target of a
link by label (`[text][label]`) is on the line that defines the label.

```pycon
>>> relative_links('''See [inventory](01-inventory.md#top) and [site](https://x.y).
... [top](#top) [mail](mailto:a@b.c) [up](../notes/a.md) `[no](code.md)`''')
[(1, '01-inventory.md#top'), (2, '../notes/a.md')]
>>> relative_links('''[a [n] b](b_(1).md) [c](<c d.md> 'T') and [the
... plan][p]
...
... [p]: plan.md "The plan"
... [unused]: old.md''')
[(1, 'b_(1).md'), (1, 'c d.md'), (4, 'plan.md')]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.linkcheck.unlinked_mentions(text)

Every issue reference and dated conversation mention in `text` that has no link.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Mention`](#annals.linkcheck.Mention)]

### annals.linkcheck.unlinked_warning(text, `*`, max_listed=5)

A one-paragraph warning naming the unlinked mentions in `text`, or None if there are none.

```pycon
>>> print(unlinked_warning("Fixed in #4."))
1 mention without a link (the reader clicks through from a phone): line 1 #4. Link each one: an issue or PR to its GitHub URL, a Slack/email/chat message to its permalink.
>>> unlinked_warning("All linked: [#4](https://github.com/o/r/issues/4).") is None
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.linkcheck.unresolved_links(text, `*`, rel, files, siblings=(), grouped=True, elsewhere=(), is_dir=None)

What is wrong with the relative links of the markdown file `rel`, one line each.

`files` are the files of its own document, `siblings` the names of the files
published beside it as documents of their own. A link to a sibling opens it only when
they share a group, so without `grouped` it is reported too; a link to neither leads
nowhere, unless its target (as [`link_targets()`](#annals.linkcheck.link_targets) gives it) is in `elsewhere`: a
document published from that very file, which the page opens whatever the groups.
A link to a folder is said to be one: written as one (`sub/`, `..`), or, where
`is_dir` can tell (given the target, it says whether it is a folder on disk: the
publish step, which has the files), with no trailing slash (`[x](sub)`).

```pycon
>>> text = "[a](a.md) [img](fig.png) [gone](missing.md)"
>>> unresolved_links(text, rel="s.md", files=["s.md", "fig.png"], siblings=["a.md"])
['line 1 missing.md: no such file in this document or among those published with it (if missing.md is not published yet, publish it too)']
>>> unresolved_links("[a](a.md)", rel="s.md", files=["s.md"], siblings=["a.md"], grouped=False)
['line 1 a.md: a.md is published as its own document; publish them with --group (or --add-to) so the link opens it']
>>> unresolved_links("[x](sub)", rel="s.md", files=["s.md"], is_dir=lambda t: t == "sub")[0][:33]
'line 1 sub: a link to a folder; t'
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
