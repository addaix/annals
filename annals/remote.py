"""Read a document or a group by its link over HTTPS, with a read token: for an agent that cannot reach the store.

A cloud session, a phone-only session or a chat has no ssh to the server and no annals config.
Given a read token for one group (``annals token new <group> --name <who>``, made where the
store is), it can still read that group by link::

    export ANNALS_TOKEN=annt_...            # never on the command line: it would sit in a history
    annals show https://host/annals/g/<group-id>
    annals aggregate https://host/annals/g/<group-id> > group.md

:func:`annals.tools.show` and :func:`annals.tools.aggregate` come here when the link is on a
host this machine has no annals configured for and ``ANNALS_TOKEN`` is set. Everything is
read through the server's own routes (``/docs/<id>``, ``/groups/<id>``, ``/aggregate``,
``/raw``), so what a token may read is decided there, once, and nothing here can widen it.

Where the API is, relative to a page's link, depends on the host: annals served alone has
it at ``<base>/api``, behind a platform that mounts apps under ``/api/<app>`` it is at
``<origin>/api<base>``. :func:`api_base` tries both (``/health`` answers a token) unless
``ANNALS_API`` names it.

>>> parse_link("https://apps.example.com/annals/g/20261119-075018-b?x=1")
('https://apps.example.com', '/annals', 'group', '20261119-075018-b')
>>> api_candidates("https://apps.example.com", "/annals")
['https://apps.example.com/api/annals', 'https://apps.example.com/annals/api']
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

#: the read token, from the environment only
ENV_TOKEN = "ANNALS_TOKEN"
#: the API's address, when it is neither of the layouts :func:`api_candidates` tries
ENV_API = "ANNALS_API"
#: seconds a request may take; an aggregate of a large group is made on the server
DFLT_TIMEOUT_S = 120
#: what the server lists in this header was left out of an aggregate, with why
SKIPPED_HEADER = "X-Annals-Skipped"
_LINK = re.compile(r"^(?P<base>.*?)/(?P<kind>d|g)/(?P<id>[^/?#]+)")
_KINDS = {"d": "doc", "g": "group"}

#: ``(url, headers) -> (status, body bytes, response headers)``; raises ``OSError`` when unreachable
Get = Callable[[str, Mapping[str, str]], tuple[int, bytes, Mapping[str, str]]]


def _urllib_get(
    url: str, headers: Mapping[str, str]
) -> tuple[int, bytes, Mapping[str, str]]:
    try:
        with urlopen(Request(url, headers=dict(headers)), timeout=DFLT_TIMEOUT_S) as r:
            return r.status, r.read(), dict(r.headers)
    except HTTPError as e:
        return e.code, e.read(), dict(e.headers or {})


def token_from_env(environ: Mapping[str, str] | None = None) -> str | None:
    """The read token in ``ANNALS_TOKEN``, or ``None``."""
    token = (os.environ if environ is None else environ).get(ENV_TOKEN, "").strip()
    return token or None


def is_link(ref: str) -> bool:
    """Whether ``ref`` is an http(s) link (not a bare id)."""
    return urlsplit(ref.strip()).scheme in ("http", "https")


def parse_link(link: str) -> tuple[str, str, str, str]:
    """``(origin, base path, "doc" | "group", id)`` of a document's or group's page link."""
    parts = urlsplit(link.strip())
    m = _LINK.match(parts.path.rstrip("/"))
    if parts.scheme not in ("http", "https") or not m:
        raise ValueError(f"not an annals document or group link: {link}")
    return (
        f"{parts.scheme}://{parts.netloc}",
        m["base"],
        _KINDS[m["kind"]],
        m["id"],
    )


def api_candidates(origin: str, base: str) -> list[str]:
    """Where the API may be for pages at ``origin + base``: behind a platform, then served alone."""
    return [f"{origin}/api{base}", f"{origin}{base}/api"]


class RemoteReader:
    """Reads one annals over HTTPS as a read token allows (``GET`` only)."""

    def __init__(self, api: str, token: str, *, get: Get = _urllib_get):
        """Read the API at ``api`` with ``token``; ``get`` makes the requests (tests pass a fake)."""
        self.api = api.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}", "Accept": "*/*"}
        self._get = get

    def fetch(
        self, path: str, params: Sequence[tuple[str, str]] = ()
    ) -> tuple[bytes, Mapping[str, str]]:
        """The body and headers of ``GET <api><path>``; a refusal raises with what it means."""
        url = self.api + path + (f"?{urlencode(list(params))}" if params else "")
        try:
            status, body, headers = self._get(url, self._headers)
        except (URLError, OSError) as e:
            raise ConnectionError(f"could not reach {self.api}: {e}") from None
        if status == 200:
            return body, headers
        detail = _detail(body)
        if status == 401:
            raise PermissionError(
                f"the read token was refused ({detail or 'invalid or expired'}): ask the owner for a new one"
            )
        if status in (403, 404):
            raise LookupError(
                f"not readable with this token ({detail or status}): a token reads one group's documents"
            )
        raise RuntimeError(f"the annals answered {status}: {detail}")

    def json(self, path: str, params: Sequence[tuple[str, str]] = ()) -> Any:
        """``GET <api><path>`` as JSON."""
        return json.loads(self.fetch(path, params)[0])

    def show(self, kind: str, ident: str) -> dict[str, Any]:
        """A document's meta (its groups, links) or a group with its documents, as the server gives them."""
        if kind == "group":
            return self.json(f"/groups/{quote(ident)}")
        return self.json(f"/docs/{quote(ident)}")

    def aggregate(
        self, kind: str, ident: str, *, format: str = "md", demote: int = 1
    ) -> tuple[bytes, list[str]]:
        """A group's (or one document's) files as one file, made by the server; and what it left out."""
        params = [("format", format), ("demote", str(demote))]
        if kind == "group":
            body, headers = self.fetch(f"/groups/{quote(ident)}/aggregate", params)
        else:
            body, headers = self.fetch("/aggregate", [("doc", ident), *params])
        return body, _skipped(_header(headers, SKIPPED_HEADER))

    def file(self, ident: str, rel: str) -> bytes:
        """One file of a document, as it was published."""
        return self.fetch(f"/raw/{quote(ident)}/{quote(rel)}")[0]


def _header(headers: Mapping[str, str], name: str) -> str:
    for k, v in headers.items():
        if k.lower() == name.lower():
            return v
    return ""


def _skipped(header: str) -> list[str]:
    """``"<label>: <reason>"`` for each file the server left out (its header is percent-encoded JSON).

    >>> _skipped('%7B%22n%22%3A1%2C%22listed%22%3A%5B%7B%22label%22%3A%22a.mp3%22%2C%22reason%22%3A%22audio%22%7D%5D%7D')
    ['a.mp3: audio']
    """
    from urllib.parse import unquote

    if not header:
        return []
    try:
        d = json.loads(unquote(header))
    except ValueError:
        return [header]
    out = [f"{s.get('label')}: {s.get('reason')}" for s in d.get("listed", [])]
    if d.get("n", 0) > len(out):
        out.append(f"and {d['n'] - len(out)} more")
    return out


def _detail(body: bytes) -> str:
    try:
        d = json.loads(body).get("detail")
        return d if isinstance(d, str) else ""
    except (ValueError, AttributeError):
        return body[:200].decode("utf-8", "replace").strip()


def api_base(
    link: str,
    token: str,
    *,
    api: str | None = None,
    environ: Mapping[str, str] | None = None,
    get: Get = _urllib_get,
) -> str:
    """The API serving ``link``: ``api``, else ``ANNALS_API``, else the layout whose ``/health`` answers."""
    api = api or (os.environ if environ is None else environ).get(ENV_API, "").strip()
    if api:
        return api.rstrip("/")
    origin, base, _, _ = parse_link(link)
    tried = []
    for candidate in api_candidates(origin, base):
        try:
            status, body, _ = get(
                candidate + "/health", {"Authorization": f"Bearer {token}"}
            )
        except OSError as e:
            tried.append(f"{candidate} ({e})")
            continue
        if status == 200:
            return candidate
        if status == 401:  # the right place, the wrong token: say that, not "not found"
            raise PermissionError(
                f"the read token was refused at {candidate}: ask the owner for a new one"
            )
        tried.append(f"{candidate} ({status})")
    raise LookupError(
        f"no annals API found for {link}; tried {', '.join(tried)}. Set {ENV_API} to its address."
    )


def reader_for(
    link: str,
    *,
    environ: Mapping[str, str] | None = None,
    get: Get = _urllib_get,
) -> RemoteReader | None:
    """A reader for ``link`` when a read token is set (``ANNALS_TOKEN``); else ``None``."""
    token = token_from_env(environ)
    if token is None or not is_link(link):
        return None
    return RemoteReader(
        api_base(link, token, environ=environ, get=get), token, get=get
    )


def show(reader: RemoteReader, link: str, *, file: str | None = None, output: str | None = None) -> dict[str, Any]:
    """:func:`annals.tools.show` over HTTPS: the document or group, or one file saved to ``output``."""
    _, _, kind, ident = parse_link(link)
    if file is not None:
        if kind == "group":
            raise ValueError("--file names a file of a document, not of a group")
        if not output:
            raise ValueError("--file needs --output: the path to save the file to")
        data = reader.file(ident, file)
        Path(output).write_bytes(data)
        return {"saved": str(output), "bytes": len(data)}
    out = reader.show(kind, ident)
    out["url"] = link.split("?")[0]
    return out


def aggregate(
    reader: RemoteReader,
    link: str,
    *,
    format: str = "md",
    output: str | None = None,
    demote: int = 1,
    warn: Callable[[str], None] | None = None,
) -> str | dict[str, Any]:
    """:func:`annals.tools.aggregate` over HTTPS: the server makes the file, this saves or returns it."""
    _, _, kind, ident = parse_link(link)
    if format == "pdf" and not output:
        raise ValueError("a PDF is a binary file: name it with --output FILE")
    body, skipped = reader.aggregate(kind, ident, format=format, demote=demote)
    if warn is not None:
        for s in skipped:
            warn(f"left out {s}")
    if output:
        Path(output).write_bytes(body)
        return {"output": str(output), "bytes": len(body), "skipped": skipped}
    return body.decode("utf-8")
