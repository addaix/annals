# annals.text

What a published document says, as plain text: one function the search index and `ir` share.

A markdown or text document is its own text; an html document is its text without markup
([`annals.overview.html_to_text()`](annals.overview.html.md#annals.overview.html_to_text)); a folder, or a document of several markdown files, is
those files joined as `annals aggregate` makes it. Any other kind (an image, a PDF, a video)
says nothing here, so the answer is `""` and the caller falls back on the title and excerpt it
already holds. This module imports neither `catalog` nor `records`, so `sources` (the
search index’s reader) and `records` (`ir`’s fetcher) can both use it.

```pycon
>>> import tempfile, pathlib
>>> from annals.store import DocStore
>>> store = DocStore(pathlib.Path(tempfile.mkdtemp()))
>>> meta = store.publish(text="<html><body><p>Needle in a page</p></body></html>", title="P", filename="p.html")
>>> document_text(store, meta)
'Needle in a page'
```

### Module Attributes

| [`READ_KINDS`](#annals.text.READ_KINDS)   | kinds whose text is read straight from the document   |
|---------------------------------------------------------------|-------------------------------------------------------|

### Functions

| [`document_text`](#annals.text.document_text)(store, meta, \*[, max_bytes, ...])   | The text of a document, or `""` when it has none (or cannot be read).   |
|-----------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------|

### annals.text.READ_KINDS *= frozenset({'html', 'md', 'text'})*

kinds whose text is read straight from the document

### annals.text.document_text(store, meta, `*`, max_bytes=None, max_chars=None)

The text of a document, or `""` when it has none (or cannot be read).

`max_bytes` skips a document whose text is larger than that: the size of the file read for a page or a
text document, of its markdown files for a folder (a photo beside them does not count)
(`None`: no limit);
`max_chars` cuts the text.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
