"""The files an html page loads from beside it, which Chrome refuses behind a login (#267).

A published html page runs in a sandboxed frame with an origin of its own. Chromium sends no
``SameSite`` login cookie with what such a frame asks for, so an annals behind a login answers
401 to the page's own script, style, image or sound: the page is empty or silent in Chrome and
on Android. WebKit (every browser on an iPhone) sends the cookie, so the same page looks right
there. :func:`beside_warning` says so when the page is published; it never refuses one.

It reads the tags of the page only: a file that a script asks for later is not seen.
"""

from __future__ import annotations

import posixpath
from collections.abc import Collection
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

#: the attributes through which a tag loads a file by itself
_LOADS = {
    "script": ("src",),
    "img": ("src",),
    "audio": ("src",),
    "video": ("src", "poster"),
    "source": ("src",),
    "track": ("src",),
    "iframe": ("src",),
    "embed": ("src",),
    "object": ("data",),
}
#: how many names a warning gives
MAX_NAMED = 3


class _Loaded(HTMLParser):
    """Collects the addresses a page's tags load."""

    def __init__(self) -> None:
        super().__init__()
        self.addresses: list[str] = []

    def handle_starttag(self, tag, attrs):
        got = dict(attrs)
        names = _LOADS.get(tag, ())
        if tag == "link" and "stylesheet" in (got.get("rel") or "").lower().split():
            names = ("href",)
        self.addresses += [got[n] for n in names if got.get(n)]


def files_beside(html: str, files: Collection[str], *, page: str = "index.html") -> list[str]:  # fmt: skip
    """Which of ``files`` (names in the document's folder) the page ``page`` loads by a tag.

    >>> files_beside('<script src="app.js?v=2"></script><img src="https://x.org/a.png">', {"app.js", "a.png"})
    ['app.js']
    """
    reader = _Loaded()
    reader.feed(html)
    found: dict[str, None] = {}
    for address in reader.addresses:
        try:
            url = urlsplit(address.strip())
        except ValueError:
            continue
        if url.scheme or url.netloc or not url.path or url.path.startswith("/"):
            continue
        name = posixpath.normpath(
            posixpath.join(posixpath.dirname(page), unquote(url.path))
        )
        if name in files:
            found[name] = None
    return list(found)


def beside_warning(html: str, files: Collection[str], *, page: str = "index.html") -> str | None:  # fmt: skip
    """What Chrome will refuse of a page behind a login, in one line, or ``None``.

    >>> beside_warning('<p>All in one file</p>', {"index.html"}) is None
    True
    """
    names = files_beside(html, files, page=page)
    if not names:
        return None
    said = ", ".join(names[:MAX_NAMED])
    if len(names) > MAX_NAMED:
        said += f" and {len(names) - MAX_NAMED} more"
    return (
        f"loads {said} from beside it: behind a login, Chrome (Android too) refuses such files "
        f"in a published page, though an iPhone shows them. Put them inside the page "
        f"(`annals bundle-html` for scripts and styles, data: addresses for the rest)"
    )
