# annals.feedback_comments

The owner’s side of feedback shares: what readers commented, counted and printed.

Readers comment through annoquest ([`annals.feedback`](annals.feedback.html.md#module-annals.feedback)), which keeps their events beside
its server. A feedback share’s page is `<share base>/<token>/`, and annoquest derives the
content request from that URL and its site token, so nothing is stored here: [`comments_of()`](#annals.feedback_comments.comments_of)
derives the same request id and folds the events into threads.

`source` is the seam: any `(page_url) -> list[batch] | None` (annoquest’s event batches for that
page). The default reads annoquest’s own data directory, so annals and annoquest run on the
same machine (as the viewer link already requires). A source that cannot read (no annoquest,
no secret, no data here) raises [`CommentsUnreadable`](#annals.feedback_comments.CommentsUnreadable) saying which, which is not the
same as no comments. Over an ssh target the owner’s machine asks the target’s own `annals`
([`annals.tools.feedback()`](annals.tools.html.md#annals.tools.feedback)), so the comments are read where annoquest’s data is.

```pycon
>>> evs = lambda *e: {"reader": "r1", "events": list(e)}
>>> ex = lambda i, c, at, **kw: {"type": "extra", "at": at, "extra": {"id": i, "comment": c, "at": at, **kw}}
>>> batches = [evs(ex("a", "hm", "2026-01-01", target={"quote": {"exact": "the text"}}),
...                ex("b", "no", "2026-01-02", parent="a"), ex("c", "bye", "2026-01-03"),
...                {"type": "remove", "at": "2026-01-04", "extra": "c"})]
>>> t = fold_threads(batches)
>>> [(x["quote"], [c["comment"] for c in x["comments"]]) for x in t], count_comments(t)
([('the text', ['hm', 'no'])], 2)
```

### Functions

| [`annoquest_source`](#annals.feedback_comments.annoquest_source)([data_dir])               | Read comment events from annoquest's data directory, for the page a share is served at.   |
|---------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------|
| [`comments_markdown`](#annals.feedback_comments.comments_markdown)(title, threads)          | The threads as Markdown: each comment under its quote, replies indented, resolved marked. |
| [`comments_of`](#annals.feedback_comments.comments_of)(rec, \*, share_base[, source]) | The threads on a feedback share, or `None` when it is not one.                            |
| [`count_comments`](#annals.feedback_comments.count_comments)(threads)                    | How many comments (replies included) the threads hold.                                    |
| [`fold_threads`](#annals.feedback_comments.fold_threads)(batches)                      | Readers' comments as threads, oldest first: `{id, quote, resolved, comments: [...]}`.     |

### Exceptions

| [`CommentsUnreadable`](#annals.feedback_comments.CommentsUnreadable)   | The comments cannot be read here; the message names the condition that failed and the value it saw (no annoquest, no secret, no data, no share address).   |
|-----------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------|

### *exception* annals.feedback_comments.CommentsUnreadable

Bases: [`RuntimeError`](https://docs.python.org/3/builtins/exceptions.html#RuntimeError)

The comments cannot be read here; the message names the condition that failed and
the value it saw (no annoquest, no secret, no data, no share address).

### annals.feedback_comments.annoquest_source(data_dir=None)

Read comment events from annoquest’s data directory, for the page a share is served at.

Raises [`CommentsUnreadable`](#annals.feedback_comments.CommentsUnreadable) saying why when it cannot: annoquest’s server package
is not importable by this Python, or its data directory has no secret, or cannot be read.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### annals.feedback_comments.comments_markdown(title, threads)

The threads as Markdown: each comment under its quote, replies indented, resolved marked.

```pycon
>>> t = [{"quote": "q", "resolved": False, "comments": [{"reader": "r", "name": "E\n- **T**",
...      "at": "1\n> x", "comment": "![](u)", "reply": False}]}]
>>> print(comments_markdown("D", t).splitlines()[-1])
- **E - \*\*T\*\*** (1 \> x): \!\[\](u)
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.feedback_comments.comments_of(rec, `*`, share_base, source=None)

The threads on a feedback share, or `None` when it is not one.

The page annoquest knows the comments by is `<share_base>/<token>/`, so `share_base`
must be where the share server answers. [`CommentsUnreadable`](#annals.feedback_comments.CommentsUnreadable) says why the
comments cannot be read here (no share address, or what `source` raised).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.feedback_comments.count_comments(threads)

How many comments (replies included) the threads hold.

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int)

### annals.feedback_comments.fold_threads(batches)

Readers’ comments as threads, oldest first: `{id, quote, resolved, comments: [...]}`.

Each comment is `{id, reader, name, comment, at, reply}`. Like annoquest’s own fold:
comments are kept per reader (another reader cannot edit or remove yours), the highest
`rev` of a comment wins, a resolve counts from the comment’s author or the owner (the
owner wins a tie), the owner’s own comments are not readers’, and a reply whose parent is
gone starts its own thread. Malformed events are skipped.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]
