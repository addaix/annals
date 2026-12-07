"""Each reader's page preferences: a few named sections of JSON, kept on the server.

The page's settings (the order of a document's actions, first) follow the reader from the
phone to the tablet to the desktop, and from Safari to the home-screen app, which on an
iPhone keep separate browser storage. So they live here, one JSON file per reader beside the
listening records (``<root>/prefs/<reader>.json``), and the page keeps a copy in the browser
only to draw its first screen.

The page owns what a section means: its schema, defaults and the merge of a saved value with
a newer default are in ``app.js`` (``SETTINGS``). The server keeps each section as the
reader left it, refusing only what no section could be: a name that is not a short slug, a
value that is not a JSON object, a section over :data:`MAX_SECTION_BYTES`, or more than
:data:`MAX_SECTIONS` sections. That keeps a new setting a page-only change.

>>> clean_section("bar", {"order": ["links", "listen"]})
{'order': ['links', 'listen']}
>>> clean_section("Bar!", {})
Traceback (most recent call last):
...
ValueError: a section name is a lower-case slug of at most 32 characters
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from annals.jsonstore import JsonFileStore
from annals.listening import Records, reader_file

FOLDER = "prefs"
MAX_SECTION_BYTES = 4096
MAX_SECTIONS = 32
_NAME_RE = re.compile(r"[a-z][a-z0-9-]{0,31}")


def clean_section(name: str, value: Any) -> dict[str, Any]:
    """``value`` as kept under ``name``, or ``ValueError`` saying why it cannot be."""
    if not _NAME_RE.fullmatch(name or ""):
        raise ValueError("a section name is a lower-case slug of at most 32 characters")
    if not isinstance(value, dict):
        raise ValueError("a section is a JSON object")
    if len(json.dumps(value, separators=(",", ":"))) > MAX_SECTION_BYTES:
        raise ValueError(f"a section is at most {MAX_SECTION_BYTES} bytes of JSON")
    return value


class PrefsStore(JsonFileStore):
    """One reader's preferences: ``{section: object}`` in one JSON file."""

    label = "annals prefs"

    def valid(self, value: Any) -> bool:
        """A preference record is a dict."""
        return isinstance(value, dict)


ForReader = Callable[[str], Records]


def for_reader(root: Path | str) -> ForReader:
    """The default seam: each reader's preferences in ``<root>/prefs/<reader>.json``."""
    folder = Path(root) / FOLDER
    cache: dict[str, PrefsStore] = {}

    def get(reader: str) -> PrefsStore:
        name = reader_file(reader)
        if name not in cache:
            cache[name] = PrefsStore(folder / name)
        return cache[name]

    return get


def put_section(records: Records, name: str, value: Any) -> dict[str, Any]:
    """Keep ``value`` as the reader's ``name`` section; the sections as they now stand."""
    value = clean_section(name, value)

    def change(current):
        return value

    if records.get(name) is None and len(records.snapshot()) >= MAX_SECTIONS:
        raise ValueError(f"at most {MAX_SECTIONS} sections")
    records.modify(name, change)
    return records.snapshot()
