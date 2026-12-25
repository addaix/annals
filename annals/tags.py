"""The owner's tags: a ``MutableMapping`` from item key to tag list, kept apart from the items.

Tags the owner adds on the page are stored here, never in the items themselves: a folder
source belongs to whoever writes it (a crowsnest ledger belongs to its session), so annals
must not edit it, and a published document's ``meta.json`` is the publisher's record.
An entry, once present, is the item's whole tag list (it replaces the item's own tags, so
removing a tag the publisher set works too); deleting the entry falls back to them.

:class:`JsonTagStore`, the default, is one JSON file under the data root
(``<data root>/tags/tags.json``), written atomically. Any ``MutableMapping[str, list[str]]``
can replace it (``mk_api(tags=...)``), e.g. a table in a database.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from annals.jsonstore import JsonFileStore

TAGS_DIR = "tags"
TAGS_FILE = "tags.json"
MAX_TAG_LEN = 64
MAX_TAGS_PER_ITEM = 50
#: a document with one of these tags (any case) is kept from an index and from a read token,
#: and a new version of it keeps the tag unless it is dropped by name
WITHHOLD_TAGS = frozenset({"noindex", "private"})


def split_tags(tags: Iterable[str]) -> list[str]:
    """Each tag of ``tags``, where one text may hold several between commas.

    A tag never holds a comma: the command line reads ``private, report`` as two, so the
    page, the API and a guard asked about a stored tag must too, or a document that looks
    private is not.

    >>> split_tags(["private, report", "x"])
    ['private', 'report', 'x']
    """
    return [part.strip() for t in tags for part in t.split(",") if part.strip()]


def normalize_tags(tags: Iterable[str]) -> list[str]:
    """Trimmed, single-spaced, de-duplicated (ignoring case), sorted; refuses junk.
    A comma separates two tags (:func:`split_tags`).

    Raises ``ValueError`` for a tag that is not a string, is longer than ``MAX_TAG_LEN``,
    holds control characters, or for more than ``MAX_TAGS_PER_ITEM`` tags.
    """
    out: dict[str, str] = {}
    given = list(tags)
    for t in given:
        if not isinstance(t, str):
            raise ValueError(f"a tag is a string, not {type(t).__name__}")
    for t in split_tags(given):
        t = re.sub(r"\s+", " ", t).strip()
        if not t:
            continue
        if len(t) > MAX_TAG_LEN:
            raise ValueError(f"tag longer than {MAX_TAG_LEN} characters: {t[:20]!r}…")
        if any(ord(c) < 32 for c in t):
            raise ValueError(f"tag holds a control character: {t!r}")
        out.setdefault(t.lower(), t)
    if len(out) > MAX_TAGS_PER_ITEM:
        raise ValueError(f"at most {MAX_TAGS_PER_ITEM} tags per item")
    return sorted(out.values(), key=str.lower)


def reads_as(tag: str, given: str) -> bool:
    """Whether a person who wrote ``given`` meant ``tag``: other punctuation, letters of
    another width or a space nobody sees make another tag of it, not another meaning.

    >>> reads_as("private", "Private."), reads_as("private", "privately")
    (True, False)
    """
    text = unicodedata.normalize("NFKC", given).casefold()
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    return tag in (w.strip("-_") for w in re.split(r"[^\w-]+", text))


def is_tag_list(value: Any) -> bool:
    """Whether ``value`` is a tag record: a list of text tags.

    >>> is_tag_list(["a", "b"]), is_tag_list("private"), is_tag_list([1])
    (True, False, False)
    """
    return isinstance(value, list) and all(isinstance(t, str) for t in value)


class JsonTagStore(JsonFileStore):
    """``{item key: [tags]}`` in one JSON file (see :class:`annals.jsonstore.JsonFileStore`).

    Safe with several server processes on one machine; a damaged file reads as empty and is
    kept aside (``tags.json.damaged``) at the next write. While that copy is there, whatever
    guards a private document (:func:`annals.share.tags_through`) refuses: its tags are gone
    from the file that replaced it.
    """

    label = "annals tags"

    def valid(self, value: Any) -> bool:
        """A tag record is a list of text tags (:func:`is_tag_list`)."""
        return is_tag_list(value)

    def clean(self, value: Iterable[str]) -> list[str]:
        """``value`` normalised as tags."""
        return normalize_tags(value)
