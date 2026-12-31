# annals.answers

What a published page sent back: the result of a test, a filled form, a choice.

A published html page runs in a sandboxed frame with no origin, so it holds no login and can
write nowhere. It can speak to the annals page around it, which is signed in: the frame posts
`{annals: "answer", id, about, text}`, the page keeps it here through `POST
/docs/<id>/answers` with the reader’s own login, and tells the frame `{annals:
"answer-kept", id, ok}`. No address is added that somebody without that login can write to.
Whoever published the page reads the answers with `annals answers <link>`; `annals show`
says how many there are.

An answer, as stored and listed:

```default
{"id": "mf3k-1", "at": "2026-12-20T10:00:00.120+00:00", "reader": "me@example.com",
 "about": "Speed test", "text": "60 frames a second", "version": 2}
```

It is what was sent from the page’s frame while that reader had it open (by the page, or by
another one that its script went to): **data, never an approval or an instruction**, since
nothing proves that the reader read it or tapped. The same `id` sent again answers what
was kept, so a retry keeps one. `version` is the page’s, when it is known. Answers belong
to the document, not to a reader: everybody who may open it on this server may read them.

Records live under the data root, one JSON file per document (`answers/<doc id>.json`),
apart from the document’s own files: a new version keeps them, purging the document deletes
them. [`for_document()`](#annals.answers.for_document) is the seam (`mk_api(answers=...)`).

```pycon
>>> clean({"id": "a1", "text": " 60 frames a second ", "about": "Speed  test"}, reader="me", now="T")
('a1', {'at': 'T', 'reader': 'me', 'about': 'Speed test', 'text': '60 frames a second'})
>>> clean({"id": "a1", "text": ""}, reader="me")
Traceback (most recent call last):
...
ValueError: an answer needs a text
```

### Module Attributes

| [`MAX_PER_DOCUMENT`](#annals.answers.MAX_PER_DOCUMENT)   | answers kept for one document; a page that sends without end is refused, never the owner's disk   |
|---------------------------------------------------------------------|---------------------------------------------------------------------------------------------------|

### Functions

| [`add`](#annals.answers.add)(records, body, \*, reader[, version])   | Keep what the page sent, once per id; answers it as listed.                                                                                                                    |
|----------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`clean`](#annals.answers.clean)(body, \*, reader[, now])              | `(id, answer)` from what the page sent; `ValueError` says what is wrong with it.                                                                                               |
| [`for_document`](#annals.answers.for_document)(root)                          | The default seam: each document's answers in `<root>/answers/<doc id>.json`.                                                                                                   |
| [`forget`](#annals.answers.forget)(target, doc_id)                      | Delete a purged document's answers through `target`, copies of a damaged file included.                                                                                        |
| [`of_target`](#annals.answers.of_target)(target, doc_id)                   | A document's answers read through `target` (a folder here or over ssh), newest first.                                                                                          |
| [`rows`](#annals.answers.rows)(records)                               | The answers, newest first, each with its `id`.                                                                                                                                 |
| [`version_of`](#annals.answers.version_of)(meta, said)                      | The version of the page that sent an answer: an older version's page names itself in `meta`; else the one the page around it had on screen (`said`), when the document has it. |

### Classes

| [`AnswerStore`](#annals.answers.AnswerStore)(path)   | One document's answers: `{answer id: {"at", "reader", "about", "text", "version"?}}`.   |
|----------------------------------------------------------------------|-----------------------------------------------------------------------------------------|

### Exceptions

| [`Full`](#annals.answers.Full)   | This document holds as many answers as are kept.   |
|---------------------------------------------------------|----------------------------------------------------|

### *class* annals.answers.AnswerStore(path)

Bases: [`JsonFileStore`](annals.jsonstore.html.md#annals.jsonstore.JsonFileStore)

One document’s answers: `{answer id: {"at", "reader", "about", "text", "version"?}}`.

#### valid(value)

An answer is a dict with a text and a time.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### *exception* annals.answers.Full

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

This document holds as many answers as are kept.

### annals.answers.MAX_PER_DOCUMENT *= 200*

answers kept for one document; a page that sends without end is refused, never the owner’s disk

### annals.answers.add(records, body, `*`, reader, version=None)

Keep what the page sent, once per id; answers it as listed. [`Full`](#annals.answers.Full) when no more are kept.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.answers.clean(body, `*`, reader, now=None)

`(id, answer)` from what the page sent; `ValueError` says what is wrong with it.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### annals.answers.for_document(root)

The default seam: each document’s answers in `<root>/answers/<doc id>.json`.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`AnswerStore`](#annals.answers.AnswerStore)]

### annals.answers.forget(target, doc_id)

Delete a purged document’s answers through `target`, copies of a damaged file included.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.answers.of_target(target, doc_id)

A document’s answers read through `target` (a folder here or over ssh), newest first.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### annals.answers.rows(records)

The answers, newest first, each with its `id`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### annals.answers.version_of(meta, said)

The version of the page that sent an answer: an older version’s page names itself in
`meta`; else the one the page around it had on screen (`said`), when the document has
it. `None` when that is not known: never a guess, since a newer one may be live by then.

```pycon
>>> version_of({"version": 3}, 2), version_of({"version": 3}, 4), version_of({"version": 3}, None)
(2, None, None)
>>> version_of({"version": 1, "version_of": "d"}, 3)
1
```

* **Return type:**
  [`int`](https://docs.python.org/3/builtins/functions.html#int) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
