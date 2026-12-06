"""What a published document says, as plain text: one function the search index and ``ir`` share.

A markdown or text document is its own text; an html document is its text without markup
(:func:`annals.overview.html_to_text`); a folder, or a document of several markdown files, is
those files joined as ``annals aggregate`` makes it. Any other kind (an image, a PDF, a video)
says nothing here, so the answer is ``""`` and the caller falls back on the title and excerpt it
already holds. This module imports neither ``catalog`` nor ``records``, so ``sources`` (the
search index's reader) and ``records`` (``ir``'s fetcher) can both use it.

>>> import tempfile, pathlib
>>> from annals.store import DocStore
>>> store = DocStore(pathlib.Path(tempfile.mkdtemp()))
>>> meta = store.publish(text="<html><body><p>Needle in a page</p></body></html>", title="P", filename="p.html")
>>> document_text(store, meta)
'Needle in a page'
"""

from __future__ import annotations

from typing import Any
from annals.aggregate import aggregate_markdown, doc_markdown_files
from annals.overview import html_to_text
from annals.store import TEXT_KINDS, DocStore

#: kinds whose text is read straight from the document
READ_KINDS = TEXT_KINDS | {"html"}


def document_text(
    store: DocStore,
    meta: dict[str, Any],
    *,
    max_bytes: int | None = None,
    max_chars: int | None = None,
) -> str:
    """The text of a document, or ``""`` when it has none (or cannot be read).

    ``max_bytes`` skips a document whose text is larger than that: the size of the file read for a page or a
    text document, of its markdown files for a folder (a photo beside them does not count)
    (``None``: no limit);
    ``max_chars`` cuts the text.
    """
    if max_bytes is not None and meta["kind"] in READ_KINDS:
        # the file that is read, not the folder around it (a photo beside it does not count)
        read_size = (meta.get("sizes") or {}).get(meta.get("main"), meta.get("size", 0))
        if read_size > max_bytes:
            return ""
    try:
        if meta["kind"] in READ_KINDS:
            text = store.read_text(meta["id"])
            if meta["kind"] == "html":
                text = html_to_text(text)
        else:
            pairs = list(
                doc_markdown_files(
                    [(meta, meta.get("files", []))],
                    read=store.read_text,
                    max_bytes=max_bytes,  # only the markdown that will be read counts
                )
            )
            text = (
                aggregate_markdown(dict(pairs), title=meta["title"], toc=False)
                if pairs
                else ""
            )
    except (KeyError, ValueError, OSError):
        return ""
    return text[:max_chars] if max_chars is not None else text
