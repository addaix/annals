"""The published documents as records for a retrieval index, so an agent can find one by meaning.

annals keeps its own full-text index for the page's search box (:mod:`annals.search`).
Searching by meaning ("the report comparing local TTS engines") is ``ir``'s job, and ``ir``
takes any package's records through a named callable: register this one once (from Python;
``ir register`` on the command line has no records option) and ``ir`` rebuilds from it::

    import ir, annals.records
    ir.register("annals", "records", fetcher="annals.records:records",
                metadata_keys=list(annals.records.METADATA_KEYS))
    ir.build_corpus("annals")       # then: ir discover annals "the report comparing local TTS engines"

One record per current document (the bin and earlier versions are not indexed). A markdown,
text or html document brings its text (html without its markup); a folder or a document of
several markdown files brings them as one text, as ``annals aggregate`` makes it; any other
kind (an image, a PDF) brings its title and excerpt, so it can still be found. Overviews and
combined documents duplicate their sources, so they are left out unless asked for. A document
the owner or the publisher tagged ``noindex`` or ``private`` (any case) is never yielded, nor
is one made from it.

Run it where the documents are: it refuses an outbox and a remote target, because the
owner's tags (the privacy gate) live beside the documents, and an index built from a partial
view would drop the rest. Two things belong to the index, not to this function: ``ir`` decides
a record changed by hashing its ``text``, so a retag or retitle reaches the index's filters
only on a rebuild that is ``full`` (which also prunes a document trashed, purged or newly
tagged ``noindex``; register with full builds). ``url`` uses this machine's ``base_url``.

**Titles, from another machine.** :func:`title_records` yields each document's title, tags and
link and nothing of what it says. It works over ssh, where :func:`records` refuses, because it
reads both the publisher's and the owner's tags through the target, so a machine that only
publishes can still find a page by its title::

    ir.register("annals_titles", "records", fetcher="annals.records:title_records",
                metadata_keys=list(annals.records.METADATA_KEYS))

>>> import tempfile, pathlib
>>> from annals.store import DocStore
>>> root = pathlib.Path(tempfile.mkdtemp())
>>> store = DocStore(root)
>>> _ = store.publish(text="# Local TTS engines\\n\\nPiper and Kokoro compared.", title="TTS", tags=["research"])
>>> _ = store.publish(text="# Secret\\n\\nnot for an index", title="S", tags=["noindex"])
>>> [(r["title"], r["tags"], "Kokoro" in r["text"]) for r in records(target=str(root))]
[('TTS', 'research', True)]
>>> [r["text"].split() for r in title_records(target=str(root))]
[['TTS', 'research']]
"""

from __future__ import annotations

from typing import Any
from collections.abc import Iterable, Iterator, Mapping

from annals.config import MAX_INLINE_TEXT_BYTES, load_settings
from annals.overview import COMBINED_TAG, TAG as OVERVIEW_TAG
from annals.sources import PUBLISHED, mk_key
from annals.store import (
    DocStore,
    as_judged,
    is_record,
    made_from,
    meta_reader,
    withdrawn_from,
)
from annals.tags import WITHHOLD_TAGS, split_tags
from annals.target import LocalTarget, parse_target
from annals.text import document_text

#: a document with one of these tags (any case) is never indexed
DFLT_SKIP_TAGS = WITHHOLD_TAGS
#: the tags of documents made from other documents: overviews and combined files
DERIVED_TAGS = frozenset({OVERVIEW_TAG, COMBINED_TAG})
#: the record fields that are filters in the index (``ir``'s ``metadata_keys``)
METADATA_KEYS = ("title", "url", "kind", "session", "tags", "created", "updated")
#: a text is cut to this many characters, so one huge document cannot swamp an index
MAX_TEXT_CHARS = MAX_INLINE_TEXT_BYTES


def is_withheld(
    meta: dict[str, Any], owner: Mapping[str, Any], skip: Iterable[str] = DFLT_SKIP_TAGS
) -> bool:
    """Whether a document keeps out of an index or a token's reach: tagged with one of ``skip``
    (any case) by the owner or, still, by the publisher. ``owner`` is the owner's tag store."""
    own = owner.get(mk_key(PUBLISHED, meta["id"]))
    tags = list(own) if own is not None else list(meta.get("tags") or [])
    every = {t.casefold() for t in split_tags([*tags, *(meta.get("tags") or [])])}
    return bool({t.casefold() for t in skip} & every)


def closing_tags(
    store: DocStore,
    meta: dict[str, Any],
    owners: Iterable[Mapping[str, Any]],
    *,
    skip: Iterable[str] = DFLT_SKIP_TAGS,
    read=None,
) -> set[str]:
    """Those of ``skip`` that close the document of ``meta``: its own tags, given by its
    publisher or by the owner (``owners``: each place those may be), and the tags of every
    document it was made from."""
    read, owners = read or meta_reader(store), list(owners)
    every = [*as_judged(read, meta), *made_from(store, meta, read=read)]
    return {
        tag
        for tag in skip
        if any(is_withheld(m, owner, (tag,)) for m in every for owner in owners)
    }


def _text_of(store: DocStore, meta: dict[str, Any]) -> str:
    """What a document says, else its title and excerpt."""
    text = document_text(store, meta, max_chars=MAX_TEXT_CHARS)
    return (text or f"{meta['title']}\n\n{meta.get('excerpt', '')}")[:MAX_TEXT_CHARS]


def records(
    *,
    target: str | None = None,
    to: str | None = None,
    skip_tags: Iterable[str] = DFLT_SKIP_TAGS,
    include_derived: bool = False,
) -> Iterator[dict[str, Any]]:
    """One dict per indexable document: ``id``, ``text`` and the :data:`METADATA_KEYS`.

    ``target`` / ``to`` choose the store as ``annals ls`` does (default: the configured one).
    ``tags`` is one comma-separated string, since an index filters on scalars.
    """
    settings = load_settings(target=target, to=to)
    store = DocStore(parse_target(settings.target), settle=not settings.outbox)
    if settings.outbox or not isinstance(store.target, LocalTarget):
        raise ValueError(
            "index the documents where they are: this target is remote or an outbox, "
            "so the owner's tags (what keeps a document out) and some documents are not here"
        )
    for meta, tags in _indexable(store, skip_tags, include_derived=include_derived):
        yield _record(meta, _text_of(store, meta), tags, base_url=settings.base_url)


def title_records(
    *,
    target: str | None = None,
    to: str | None = None,
    skip_tags: Iterable[str] = DFLT_SKIP_TAGS,
) -> Iterator[dict[str, Any]]:
    """One dict per indexable document, as :func:`records` gives, whose ``text`` is only its
    title and tags: no document is read, so the target may be on another machine.

    The same documents are left out. An outbox is refused: it holds none of the others.
    """
    settings = load_settings(target=target, to=to)
    if settings.outbox:
        raise ValueError("this target is an outbox: it does not have the documents")
    store = DocStore(parse_target(settings.target))
    for meta, tags in _indexable(store, skip_tags):
        text = "\n\n".join(x for x in (meta["title"], " ".join(tags)) if x)
        yield _record(meta, text, tags, base_url=settings.base_url)


def _indexable(
    store: DocStore, skip_tags: Iterable[str], *, include_derived: bool = False
) -> Iterator[tuple[dict[str, Any], list[str]]]:
    """The meta and the tags of each current document that an index may hold."""
    # it imports this module when it judges a share
    from annals.share import tags_through

    # a tag file that cannot be read is an error here, not a file without tags
    owner = tags_through(store.target)
    gate = {t.casefold() for t in skip_tags}
    skip = gate | (set() if include_derived else {t.casefold() for t in DERIVED_TAGS})
    read = meta_reader(store)
    for meta in store.list():
        if not is_record(meta):
            continue
        # the publisher's tag counts after a retag
        if any(is_withheld(m, owner, skip) for m in as_judged(read, meta)):
            continue
        if withdrawn_from(store, meta, read=read):
            continue
        # it carries the text of what it was made from, whatever its own tags say
        if any(is_withheld(m, owner, gate) for m in made_from(store, meta, read=read)):
            continue
        own = owner.get(mk_key(PUBLISHED, meta["id"]))
        yield meta, list(own) if own is not None else list(meta.get("tags") or [])


def _record(
    meta: dict[str, Any], text: str, tags: list[str], *, base_url: str
) -> dict[str, Any]:
    return {
        "id": meta["id"],
        "text": text,
        "title": meta["title"],
        "url": f"{base_url}/d/{meta['id']}",
        "kind": meta["kind"],
        "session": (meta.get("source") or {}).get("session", ""),
        "tags": ",".join(tags),
        "created": meta.get("created", ""),
        "updated": meta.get("updated") or meta.get("created", ""),
    }
