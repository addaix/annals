"""Read a document or a group by its link over HTTPS, with a read token: for an agent that cannot reach the store.

A cloud session, a phone-only session or a chat has no ssh to the server and no annals config.
Given a read token for one group (``annals token new <group> --name <who>``, made where the
store is, which also prints the origin the token is for), it can still read that group by
link::

    export ANNALS_TOKEN=annt_...                         # never on the command line
    export ANNALS_TOKEN_ORIGIN=https://apps.example.com  # the one host the token is sent to
    annals show https://apps.example.com/annals/g/<group-id>
    annals aggregate https://apps.example.com/annals/g/<group-id> > group.md

:func:`annals.tools.show` and :func:`annals.tools.aggregate` come here for a link on the
token's origin that this machine has no annals configured for. Everything is read through
the server's own routes (``/docs/<id>``, ``/groups/<id>``, ``/aggregate``, ``/raw``), so what
a token may read is decided there, once, and nothing here can widen it.

The token goes to one place only. It is sent to the origin named in ``ANNALS_TOKEN_ORIGIN``
(or that of ``ANNALS_API``) and to no other: a link elsewhere, a link a document contains, is
read the ordinary way or not at all. It is sent over ``https`` only (``http`` to this machine,
for tests), and a redirect is never followed, since following one would carry the token to
wherever it points.

Where the API is, relative to a page's link, depends on the host: annals served alone has
it at ``<base>/api``, behind a platform that mounts apps under ``/api/<app>`` it is at
``<origin>/api<base>``. :func:`api_base` tries both, taking only an answer that says it is
annals, unless ``ANNALS_API`` names it.

>>> parse_link("https://apps.example.com/annals/g/20261119-075018-b?x=1")
('https://apps.example.com', '/annals', 'group', '20261119-075018-b')
>>> parse_link("https://h.example/x/g/evil/annals/d/20261119-075018-a-4a58")
('https://h.example', '/x/g/evil/annals', 'doc', '20261119-075018-a-4a58')
>>> api_candidates("https://apps.example.com", "/annals")
['https://apps.example.com/api/annals', 'https://apps.example.com/annals/api']
>>> api_candidates("https://h.example", "")
['https://h.example/api']
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

#: the read token, from the environment only
ENV_TOKEN = "ANNALS_TOKEN"
#: the origin (``https://host``) the token is for: it is never sent anywhere else
ENV_ORIGIN = "ANNALS_TOKEN_ORIGIN"
#: the API's address, when it is neither of the layouts :func:`api_candidates` tries
ENV_API = "ANNALS_API"
#: seconds a request may take; an aggregate of a large group is made on the server
DFLT_TIMEOUT_S = 120
#: seconds a probe for the API may take, so a silent first guess does not hold up the second
PROBE_TIMEOUT_S = 10
#: the most bytes one answer may bring (a group's PDF is the largest thing read)
MAX_BYTES = 200 * 1024 * 1024
#: what the server lists in this header was left out of an aggregate, with why
SKIPPED_HEADER = "X-Annals-Skipped"
#: hosts a token may be sent to over plain http: this machine only
LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
#: the last ``/d/<id>`` or ``/g/<id>`` of a link's path, after which nothing may follow
_LINK = re.compile(r"^(?P<base>.*)/(?P<kind>d|g)/(?P<id>[^/]+)/?$")
_KINDS = {"d": "doc", "g": "group"}

#: ``(url, headers, timeout) -> (status, body bytes, response headers)``; raises ``OSError`` when unreachable
Get = Callable[[str, Mapping[str, str], float], tuple[int, bytes, Mapping[str, str]]]


class _NoRedirects(HTTPRedirectHandler):
    """A redirect is answered as it is (a 3xx), never followed: following carries the token."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = build_opener(_NoRedirects)


def _urllib_get(
    url: str, headers: Mapping[str, str], timeout: float = DFLT_TIMEOUT_S
) -> tuple[int, bytes, Mapping[str, str]]:
    try:
        with _opener.open(Request(url, headers=dict(headers)), timeout=timeout) as r:
            return r.status, _read_capped(r), dict(r.headers)
    except HTTPError as e:
        return e.code, _read_capped(e), dict(e.headers or {})


def _read_capped(r) -> bytes:
    data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise RuntimeError(f"the answer is larger than {MAX_BYTES} bytes")
    return data


def token_from_env(environ: Mapping[str, str] | None = None) -> str | None:
    """The read token in ``ANNALS_TOKEN``, or ``None``."""
    token = (os.environ if environ is None else environ).get(ENV_TOKEN, "").strip()
    return token or None


def is_link(ref: str) -> bool:
    """Whether ``ref`` is an http(s) link (not a bare id)."""
    return urlsplit(ref.strip()).scheme in ("http", "https")


def origin_of(url: str) -> str:
    """``scheme://host[:port]`` of ``url``, lower-cased, as a browser compares origins."""
    parts = urlsplit(url.strip())
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


def parse_link(link: str) -> tuple[str, str, str, str]:
    """``(origin, base path, "doc" | "group", id)`` of a document's or group's page link."""
    from annals.store import check_id

    parts = urlsplit(link.strip())
    m = _LINK.match(parts.path)
    if parts.scheme not in ("http", "https") or not m:
        raise ValueError(f"not an annals document or group link: {link}")
    ident = unquote(m["id"])
    try:
        check_id(ident)
    except ValueError:
        raise ValueError(f"not an annals document or group link: {link}") from None
    return origin_of(link), m["base"], _KINDS[m["kind"]], ident


def api_candidates(origin: str, base: str) -> list[str]:
    """Where the API may be for pages at ``origin + base``: behind a platform, then served alone."""
    return list(dict.fromkeys([f"{origin}/api{base}", f"{origin}{base}/api"]))


def token_origin(environ: Mapping[str, str] | None = None) -> str | None:
    """The one origin the token may be sent to: ``ANNALS_TOKEN_ORIGIN``, else ``ANNALS_API``'s."""
    env = os.environ if environ is None else environ
    named = env.get(ENV_ORIGIN, "").strip() or env.get(ENV_API, "").strip()
    return origin_of(named) if named else None


def _check_transport(url: str) -> None:
    """Refuse to send a token in clear: ``https``, or ``http`` to this machine only."""
    parts = urlsplit(url)
    if parts.scheme == "https":
        return
    if parts.scheme == "http" and (parts.hostname or "") in LOOPBACK:
        return
    raise PermissionError(
        f"a read token is sent over https only, not to {origin_of(url)}"
    )


class RemoteReader:
    """Reads one annals over HTTPS as a read token allows (``GET`` only)."""

    def __init__(self, api: str, token: str, *, get: Get = _urllib_get):
        """Read the API at ``api`` with ``token``; ``get`` makes the requests (tests pass a fake)."""
        _check_transport(api)
        self.api = api.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}", "Accept": "*/*"}
        self._get = get

    def fetch(
        self, path: str, params: Sequence[tuple[str, str]] = ()
    ) -> tuple[bytes, Mapping[str, str]]:
        """The body and headers of ``GET <api><path>``; a refusal raises with what it means."""
        url = self.api + path + (f"?{urlencode(list(params))}" if params else "")
        try:
            status, body, headers = self._get(url, self._headers, DFLT_TIMEOUT_S)
        except (URLError, OSError, HTTPException) as e:
            raise ConnectionError(f"could not read {self.api}: {e}") from None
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
        if 300 <= status < 400:
            raise RuntimeError(
                f"{self.api} answered with a redirect ({status}), not followed"
            )
        raise RuntimeError(f"the annals answered {status}: {detail}")

    def json(self, path: str, params: Sequence[tuple[str, str]] = ()) -> Any:
        """``GET <api><path>`` as JSON; an answer that is not JSON says so."""
        body = self.fetch(path, params)[0]
        try:
            return json.loads(body)
        except ValueError:
            raise RuntimeError(
                f"{self.api} did not answer as annals does (no JSON)"
            ) from None

    def show(self, kind: str, ident: str) -> dict[str, Any]:
        """A document's meta (its groups, links) or a group with its documents, as the server gives them."""
        if kind == "group":
            return self.json(f"/groups/{quote(ident, safe='')}")
        return self.json(f"/docs/{quote(ident, safe='')}")

    def aggregate(
        self, kind: str, ident: str, *, format: str = "md", demote: int = 1
    ) -> tuple[bytes, list[str]]:
        """A group's (or one document's) files as one file, made by the server; and what it left out."""
        params = [("format", format), ("demote", str(demote))]
        if kind == "group":
            body, headers = self.fetch(
                f"/groups/{quote(ident, safe='')}/aggregate", params
            )
        else:
            body, headers = self.fetch("/aggregate", [("doc", ident), *params])
        return body, _skipped(_header(headers, SKIPPED_HEADER))

    def file(self, ident: str, rel: str) -> bytes:
        """One file of a document, as it was published."""
        from annals.target import check_rel

        return self.fetch(
            f"/raw/{quote(ident, safe='')}/{quote(check_rel(rel), safe='/')}"
        )[0]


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


def _is_annals_health(body: bytes) -> bool:
    try:
        d = json.loads(body)
    except ValueError:
        return False
    return isinstance(d, dict) and d.get("ok") is True and d.get("app") == "annals"


def api_base(
    link: str,
    token: str,
    *,
    api: str | None = None,
    environ: Mapping[str, str] | None = None,
    get: Get = _urllib_get,
) -> str:
    """The API serving ``link``: ``api``, else ``ANNALS_API``, else the layout whose ``/health`` says annals."""
    api = api or (os.environ if environ is None else environ).get(ENV_API, "").strip()
    if api:
        _check_transport(api)
        return api.rstrip("/")
    origin, base, _, _ = parse_link(link)
    tried = []
    for candidate in api_candidates(origin, base):
        _check_transport(candidate)
        try:
            status, body, _ = get(
                candidate + "/health",
                {"Authorization": f"Bearer {token}"},
                PROBE_TIMEOUT_S,
            )
        except (OSError, HTTPException, RuntimeError) as e:
            tried.append(f"{candidate} ({e})")
            continue
        if status == 200 and _is_annals_health(body):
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
    """A reader for ``link`` when a read token is set and ``link`` is on the token's origin; else ``None``.

    With a token but no origin named, nothing is sent and the answer says how to name it.
    """
    token = token_from_env(environ)
    if token is None or not is_link(link):
        return None
    allowed = token_origin(environ)
    if allowed is None:
        raise PermissionError(
            f"{ENV_TOKEN} is set but not the host it is for: set {ENV_ORIGIN}=https://<host> "
            "(as `annals token new` printed it), so the token is never sent anywhere else"
        )
    if origin_of(link) != allowed:
        return None  # not the token's host: never sent there
    return RemoteReader(api_base(link, token, environ=environ, get=get), token, get=get)


def show(
    reader: RemoteReader,
    link: str,
    *,
    file: str | None = None,
    output: str | None = None,
) -> dict[str, Any]:
    """:func:`annals.tools.show` over HTTPS: the document or group, or one file saved to ``output``."""
    _, _, kind, ident = parse_link(link)
    if file is None:
        if output:
            raise ValueError("--output saves a file: name it with --file")
        out = reader.show(kind, ident)
        out["url"] = link.split("?")[0]
        return out
    if kind == "group":
        raise ValueError("--file names a file of a document, not of a group")
    if not output:
        raise ValueError("--file needs --output: the path to save the file to")
    data = reader.file(ident, file)
    Path(output).write_bytes(data)
    return {"saved": str(output), "bytes": len(data)}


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
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        raise RuntimeError(
            f"{reader.api} did not answer with text: save it with --output"
        ) from None
