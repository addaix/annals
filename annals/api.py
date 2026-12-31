"""The HTTP surface: a JSON API over a :class:`annals.store.DocStore` and other sources, plus the page.

Two factories, one implementation:

* :func:`mk_api` is the API alone, rooted at ``/``: list, search, read, trash, restore,
  purge, groups, raw files (``/raw/{id}/{path}``, with byte ranges so video seeks) and the
  page's assets (``/ui/...``). Beside the documents, ``/items`` lists every source's items
  as one collection (published documents plus folders read in place, such as the crowsnest
  ledgers; see :mod:`annals.sources`) with full-text search, and ``PATCH /items/{key}``
  sets the owner's tags, which live apart from the items (see :mod:`annals.tags`).
  ``/audio`` lists the spoken overviews with what the reader has heard of each, and
  ``/listening/{id}`` records it (see :mod:`annals.listening`). A host platform mounts it under its own prefix and gates it
  with its own login; that is how annals runs as an enlace app (``/api/annals``), with
  the page shell from :func:`page_html` as the app's frontend.
* :func:`mk_app` is the standalone server ``annals serve`` runs: the API at
  ``{base}/api``, the page at ``{base}/``, ``{base}/d/{id}``, ``{base}/g/{gid}``,
  ``{base}/trash``, ``{base}/audio``, ``{base}/settings``, ``{base}/all``, ``{base}/s/{source}``, ``{base}/i/{source}/{id}`` (one
  html shell; the browser routes), and an auth gate around it all
  (see :mod:`annals.auth`).

The reader's actions are the three the recycle bin needs, plus tagging and making groups by
hand (``POST /groups``, ``POST /groups/{gid}/docs``: the owner's, same-origin guarded). Publishing is not an HTTP
operation here: it is a file write (see :mod:`annals.target`), which keeps this surface
small and the documents' lifecycle independent of whatever serves them.
"""

from __future__ import annotations

import functools
import hashlib
import mimetypes
import ipaddress
import logging
import os
import re
import tempfile
import threading
import time
import warnings
from pathlib import Path
import asyncio
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from html.parser import HTMLParser
from typing import Any, Callable

from starlette.concurrency import run_in_threadpool
from urllib.parse import quote, urlsplit

import anyio
import anyio.to_thread
from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles

from annals import highlights as hl_log, listening as listen_log, overview
from annals import bulk, originals, prefs as prefs_log
from annals import answers as answers_log, opened as opened_log
from annals.highlights_api import mk_router as mk_highlights_router
from annals.keys import ROOM_OPENS, KeysFound, refuse_title
from annals.linkcheck import path_links
from annals.auth import Authorizer, TrustedHeader, authorizer_from_env, no_auth
from annals.media import add_media_relay, media_version
from annals.pagepdf import refresh_button
from annals.overview import Requests
from annals.target import LocalTarget
from annals.config import (
    APP_NAME,
    DFLT_SERVE_PORT,
    ENV_DATA_DIR,
    ENV_SHARE_BASE_URL,
    ENV_SOURCES,
    MAX_AGGREGATE_BYTES,
    MAX_INLINE_TEXT_BYTES,
    default_data_dir,
    load_settings,
    page_links,
    safe_page_links,
)
from annals.catalog import (
    Catalog,
    default_tags,
    DFLT_LISTING_TTL_S,
    mk_catalog,
    purge_document,
    with_owner_tags,
)
from annals.docfilter import DocFilter
from annals.export import (
    aggregate_response,
    attachment_header,
    markdown_response,
    file_url_builder,
    combine_is_heavy,
    run_export,
    run_limited,
    trusted_base,
)
from annals.combine import supported
from annals.search import SearchStrategy, default_search, scan_search
from annals.sources import (
    PublishedSource,
    Source,
    as_source,
    list_meta,
    parse_sources_spec,
    with_thumb,
)
from annals.notebook import notebook_sources
from annals.references import (
    DFLT_FORM as DFLT_REFERENCE_FORM,
    FORMS as REFERENCE_FORMS,
    collect as collect_references,
)
from annals.sessions import checked_sessions, merged_sessions, sessions_of
from annals import feedback_notice
from annals.feedback_comments import CommentsUnreadable, comments_of, count_comments
from annals.share import (
    DFLT_EXPIRES,
    DFLT_TAGS_TTL_S,
    PrivateShareError,
    Shares,
    feedback_of,
    line_starts,
    make_share,
    share_links,
    share_url,
    tags_reader,
    SaidLately,
)
from annals.store import (
    DocStore,
    THUMB_CACHE,
    HidingStore,
    RoomStore,
    TEXT_KINDS,
    check_artifact_url,
    kind_of,
    split_version,
)
from annals.tags import TAGS_DIR, TAGS_FILE, JsonTagStore
from annals.tables import add_table_tools, tables_version
from annals.target import check_rel
from starlette.routing import Match

UI_DIR = Path(__file__).parent / "data" / "ui"
DFLT_BASE_PATH = f"/{APP_NAME}"
#: what every answer of the owner's API and app carries unless it says otherwise: nothing a
#: browser keeps on disk (another app may share the origin; crowsnest serve mounts this one)
NO_STORE = {"Cache-Control": "no-store"}
#: What the owner's page may load itself, whatever a document asks of it: pictures, media,
#: fonts, styles and data from its own origin (or made in the page), and none from another
#: site. It is written in the shell (:func:`page_html`), so it holds behind any host. A
#: framed html document is not the page: it has its own policy (:data:`RAW_SANDBOX_CSP`).
PAGE_CSP = (
    "img-src 'self' data: blob:; media-src 'self' data: blob:; font-src 'self' data:; "
    "connect-src 'self'; style-src 'self' 'unsafe-inline'"
)
#: the page shell: never stored, and framed by nothing but its own origin (it frames its
#: documents, so ``'self'``). Raw files keep their own sandbox policy, never this one.
SHELL_HEADERS = {
    **NO_STORE,
    "Content-Security-Policy": f"{PAGE_CSP}; frame-ancestors 'self'",
    "X-Frame-Options": "SAMEORIGIN",
}
# A version of a document never changes once written, so its files can be cached by the
# reader's browser; "private" keeps shared caches out of it. The current version's files
# change when the document is replaced, so those are revalidated (cheap: a 304).
RAW_CACHE = "private, max-age=86400"
CURRENT_CACHE = "private, no-cache"
#: the doctype guard: a page without a doctype would render in quirks mode, so it is
#: served after this skeleton (the parts the page lacks), as an artifact host does
DOCTYPE = "<!doctype html>"
CHARSET_META = '<meta charset="utf-8">'
VIEWPORT_META = '<meta name="viewport" content="width=device-width, initial-scale=1">'
#: how much of an html file is searched for a doctype, a charset and a viewport
HTML_HEAD_BYTES = 4096
_DOCTYPE_RE = re.compile(rb"^(\xef\xbb\xbf)?\s*(<!--.*?-->\s*)*<!doctype", re.I | re.S)
# Every raw file is served under a sandbox policy, so a file that a browser renders as a
# document (html, svg, any +xml, whatever the host's mime table says) cannot read the
# platform's cookies or call any app's API on this shared origin. Harmless for media used
# by <img>/<video>. PDF alone is exempt: its built-in viewer refuses a sandboxed document.
NO_SANDBOX_TYPES = frozenset({"application/pdf"})
#: What a sandboxed document may still do; the page's frame (``app.js``) uses the same list.
#: ``allow-popups-to-escape-sandbox``: a tab a link opens is an ordinary page. Without it the
#: tab inherits this sandbox, and a site sending ``Cross-Origin-Opener-Policy`` (claude.ai,
#: most sign-in pages) is refused in it (Chrome: ERR_BLOCKED_BY_RESPONSE). The tab is never
#: the document's own origin, so it gains nothing over the person following the link.
#: ``allow-top-navigation-by-user-activation``: a tapped ``target="_top"`` link leaves the frame.
RAW_SANDBOX_FLAGS = (
    "allow-scripts",
    "allow-popups",
    "allow-popups-to-escape-sandbox",
    "allow-top-navigation-by-user-activation",
    "allow-forms",
    "allow-modals",
    "allow-downloads",
)
RAW_SANDBOX_CSP = "sandbox " + " ".join(RAW_SANDBOX_FLAGS)
#: Bumped whenever what an html file is served with changes (its ETag carries it), so a
#: browser holding the old body and headers does not get a 304 for them.
HTML_SERVING_VERSION = (
    "4"  # 4: a link's place is counted in newlines (links_open_apart)
)
#: Above this an html file is served without its links rewritten (it is parsed to find them).
LINK_REWRITE_MAX_BYTES = 5_000_000
# Types a browser would otherwise download or mis-render; served as text so a viewer can
# show them (markdown and friends are text to a reader).
#: thumbnail widths served; a request snaps up to the nearest, so the cache stays bounded
THUMB_WIDTHS = (160, 320, 640)
#: rasters Pillow can shrink; anything else (svg) is served as itself
THUMBNAILABLE = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".avif"})
TEXT_TYPE_OVERRIDES = {
    ".md": "text/markdown; charset=utf-8",
    ".markdown": "text/markdown; charset=utf-8",
}


class _DefaultHeaders:
    """Pure ASGI middleware: each of ``headers`` is added to an answer that does not set it.

    An answer that names its own (a raw file's cache and sandbox, a page asset's
    ``no-cache``) keeps it; every other answer gets these.
    """

    def __init__(self, app, *, headers: Mapping[str, str] = NO_STORE) -> None:
        self.app = app
        self.headers = [
            (k.lower().encode("latin-1"), v.encode("latin-1"))
            for k, v in headers.items()
        ]

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def defaulting(message) -> None:
            if message["type"] == "http.response.start":
                have = {k.lower() for k, _ in message.get("headers", [])}
                missing = [(k, v) for k, v in self.headers if k not in have]
                if missing:
                    message = {
                        **message,
                        "headers": [*message.get("headers", []), *missing],
                    }
            await send(message)

        await self.app(scope, receive, defaulting)


def _no_store_by_default(app: FastAPI) -> FastAPI:
    """``app`` with :data:`NO_STORE` on every answer that sets no ``Cache-Control``.

    The last step of each factory here, once every gate is in place, so the gates' own
    refusals and redirects are covered too. Not covered: Starlette's bare 500 ("Internal
    Server Error", nothing in it), which its server-error handler sends outside every
    middleware an app adds.
    """
    app.add_middleware(_DefaultHeaders, headers=NO_STORE)
    return app


class _RevalidatingStatic(StaticFiles):
    """The page's assets: always revalidated, so a package upgrade reaches the browser."""

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


Thumbnailer = Callable[[Path, Path, int], bool]


#: at most this many thumbnails are made at once: the worker threads are the platform's
THUMB_CONCURRENCY = 2
#: refuse to decode images larger than this (pixels, after a JPEG's reduced-size draft)
THUMB_MAX_PIXELS = 60_000_000
#: when a thumbnail cannot be made, the original is sent only if it is at most this big
THUMB_FALLBACK_MAX_BYTES = 5_000_000
_TOO_BIG_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 160"><rect width="160" height="160" fill="#888" '
    'opacity=".25"/><text x="80" y="76" text-anchor="middle" font-family="sans-serif" '
    'font-size="14" fill="#666">large image</text><text x="80" y="96" text-anchor="middle" font-family="sans-serif" '
    'font-size="12" fill="#666">tap to open</text></svg>'
)


def pillow_thumbnailer(src: Path, dst: Path, width: int) -> bool:
    """Shrink ``src`` to ``width`` pixels wide as webp at ``dst``; ``False`` if it cannot.

    Bounded, because it runs on threads every app shares: a JPEG is decoded at reduced
    size (``draft``) before anything else, nothing over ``THUMB_MAX_PIXELS`` is decoded
    after that, and it shrinks before rotating so the full-size image is never copied.
    The caller bounds how many run at once (see ``mk_api``).
    """
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return False
    if dst.is_file():  # made by another request while this one waited
        return True
    try:
        with warnings.catch_warnings():
            warnings.simplefilter(
                "ignore", Image.DecompressionBombWarning
            )  # the cap below decides
            with Image.open(src) as im:
                im.draft("RGB", (width, width * 4))  # JPEG: decode at 1/2..1/8 scale
                if im.width * im.height > THUMB_MAX_PIXELS:
                    return False
                im.thumbnail((width, width * 4))
                im = ImageOps.exif_transpose(im)
                if im.mode not in ("RGB", "RGBA"):
                    im = im.convert("RGBA")
                dst.parent.mkdir(parents=True, exist_ok=True)
                fd, tmp = tempfile.mkstemp(dir=dst.parent, suffix=".tmp")
                try:
                    with os.fdopen(fd, "wb") as f:
                        im.save(f, "WEBP", quality=80, method=4)
                    os.replace(tmp, dst)
                finally:
                    if os.path.exists(tmp):
                        os.unlink(tmp)
        return True
    except (OSError, ValueError, Image.DecompressionBombError):
        return False


def default_thumbnailer() -> Thumbnailer | None:
    """Pillow's thumbnailer when Pillow is installed, else ``None`` (originals are served)."""
    try:
        import PIL  # noqa: F401
    except ImportError:
        return None
    return pillow_thumbnailer


def _require_same_origin(request: Request) -> None:
    """Refuse a state-changing request a browser sent from another site (CSRF).

    Browsers label every fetch with ``Sec-Fetch-Site`` and, on cross-origin posts, an
    ``Origin``; a page on another site cannot forge or drop either. Requests carrying
    neither (curl, the CLI, tests) are not browser-driven and pass.
    """
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        if site not in ("same-origin", "none"):
            raise HTTPException(403, "cross-site request refused")
        return
    origin = request.headers.get("origin")
    if origin is None:
        return
    forwarded = request.headers.get("x-forwarded-host", "").split(",")[0]
    hosts = {
        h.strip().lower()
        for h in (request.headers.get("host", ""), forwarded)
        if h.strip()
    }
    if origin == "null" or urlsplit(origin).netloc.lower() not in hosts:
        raise HTTPException(403, "cross-origin request refused")


def media_type_of(rel: str) -> str:
    """The media type a file is served as (markdown as text, unknown as octet-stream)."""
    override = TEXT_TYPE_OVERRIDES.get(Path(rel).suffix.lower())
    return override or mimetypes.guess_type(rel)[0] or "application/octet-stream"


def _modified(records, key: str, change: Callable[[Any], Any]) -> Any:
    """``records.modify(key, change)``; a 422 that says why when they cannot be written."""
    try:
        return records.modify(key, change)
    except ValueError as e:
        raise HTTPException(422, str(e))


def mk_api(
    *,
    data_dir: Path | str | None = None,
    store: DocStore | None = None,
    thumbnailer: Thumbnailer | None | bool = True,
    sources: Mapping[str, Source | Path | str] | None = None,
    tags: MutableMapping[str, list[str]] | None = None,
    search: SearchStrategy | None = None,
    share_base_url: str | None = None,
    overviews: bool | Iterable[str] | Callable[[str], bool] | str = False,
    listening: listen_log.ForReader | bool | None = True,
    highlights: hl_log.ForReader | bool | None = True,
    prefs: prefs_log.ForReader | bool | None = True,
    opened: opened_log.ForReader | bool | None = True,
    answers: answers_log.ForDocument | bool | None = True,
    reader: Callable[[Request], str] | None = None,
    title: str = APP_NAME,
    room: bool = False,
    links: Sequence[Mapping[str, str]] | None = None,
    read_tokens: bool = False,
    warm: bool = False,
    notify: feedback_notice.Notify | bool | None = None,
) -> FastAPI:
    """The JSON API, raw files and page assets, rooted at ``/``, with no auth of its own.

    Mount it behind a login (enlace_auth does this for an enlace app), or use
    :func:`mk_app`, which adds the gate. Every argument has a working default.
    ``thumbnailer`` shrinks gallery images: Pillow when it is installed (``True``), any
    ``(src, dst, width) -> bool`` callable, or ``None`` to always serve the original.
    ``sources`` adds named sources listed beside the published documents: a folder path
    (read in place, never written) or any :class:`annals.sources.Source`; by default, the
    folders named in ``ANNALS_SOURCES``. ``tags`` is where the owner's tags live, any
    ``MutableMapping`` from item key to tag list; by default one JSON file under the data
    root (``tags/tags.json``), or a dict when the data root is not on this machine.
    ``search`` answers ``GET /items?q=`` (a strategy from :mod:`annals.search`); by default
    a full-text index kept under the data root, ranked, or a plain scan when the data root
    is remote.
    ``links`` are the owner's other pages, shown as a row of links on the page: ``{"label",
    "href"}`` pairs, by default the config file's ``[links]`` table (:func:`annals.config.page_links`);
    none, no row. A room shows none.
    ``share_base_url`` is where the public share server (:mod:`annals.share_api`) answers,
    so a new share comes back with its link (by default ``ANNALS_SHARE_BASE_URL``; with
    neither, shares are made but carry no link, since nothing public serves them here).
    ``overviews`` offers a spoken overview of a document on its page (off by default, since
    making one spends money); it needs a local data root and a worker, see
    :mod:`annals.overview`. ``True`` offers it to every reader; reader names (or a predicate
    on the name, or ``"a@x, b@y"``; see :func:`annals.overview.readers_offered`) offer it to
    those readers only. Every other reader is served the same API over the documents minus
    the ones overviews made (:func:`annals.overview.made_here`), with overviews off: no
    Listen button, a 404 from the overview routes, and those documents in no list, search,
    group, Audio tab or link.
    ``listening`` is where each reader's listening progress lives (:mod:`annals.listening`):
    ``True`` for one JSON file per reader under a local data root, any ``(reader) -> store``
    callable, or ``None`` to keep none. ``highlights`` is where each reader's highlights live
    (:mod:`annals.highlights`: passages of documents kept with a name, tags and a note), with
    the same three choices, and so is ``prefs``, each reader's page preferences
    (:mod:`annals.prefs`: the order of a document's actions, kept for every device the reader
    uses), and ``opened``, which documents each reader has opened (:mod:`annals.opened`: the
    list marks the unread ones). ``reader`` names the caller of a request; by default
    :func:`reader_of` (the login's email, else ``"owner"``).
    ``room`` serves the documents to an outside audience (a client, a team) rather than to
    the owner: read only (the routes in :data:`ROOM_ROUTES`, ``GET`` alone), nothing in the
    bin, and only the meta fields a reader needs, so no provenance (see
    :class:`annals.store.RoomStore`); who may read is the host's login. No sources beside the
    documents, no overviews, no listening, no highlights, no shares. Asking for any of those with it is an
    error. The documents still arrive as files (``annals publish/copy --to <room target>``).
    ``read_tokens`` honours read tokens (``Authorization: Bearer annt_...``, see
    :mod:`annals.tokens`) as :func:`mk_app` does: such a request is answered by a read-only
    API over the token's group, and a bad token is a 401 saying so. Off by default, since a
    host must also let those requests through its own login to reach this check.
    ``warm`` lists every item and brings the search index up to date in the background as
    soon as the API is made, so the first search after a (re)start is as fast as the next
    (a service wants it; tests and one-off uses do not). A room is not warmed.
    ``notify`` tells the owner when readers comment through a feedback link
    (:mod:`annals.feedback_notice`): any ``(key, title, message, url)`` callable, ``False``
    for none, or ``None`` (the default) for the ``notices`` package when ``ANNALS_NOTIFY=notices``.
    The shares are then checked every ``ANNALS_NOTIFY_EVERY`` seconds on a background
    thread, with at most one notice per share an hour. It needs a local data root.
    """
    store = store or DocStore(Path(data_dir) if data_dir else default_data_dir())
    if room and read_tokens:
        raise ValueError(
            "a room takes no read tokens: its readers are the host's login"
        )
    if room:
        asked = {
            "sources": bool(sources),
            "overviews": bool(overviews),
            "share_base_url": bool(share_base_url),
            "listening": callable(listening),
            "highlights": callable(highlights),
            "prefs": callable(prefs),
            "opened": callable(opened),
            "answers": callable(answers),
            "reader": reader is not None,
            "notify": callable(notify),
        }
        # ``search`` is the one thing a room may be given: it answers the room's search box
        if any(asked.values()):
            raise ValueError(
                "a room serves documents only; it takes none of: "
                + ", ".join(k for k, v in asked.items() if v)
            )
        return _mk_room(
            store, thumbnailer=thumbnailer, tags=tags, search=search, title=title
        )
    page_link_rows = safe_page_links(page_links() if links is None else links)
    offered = overview.readers_offered(overviews)
    local = isinstance(store.target, LocalTarget)
    if offered and not local:
        raise ValueError("overviews need a data root on this machine")
    if thumbnailer is True:
        thumbnailer = default_thumbnailer()
    if listening is True:
        listening = listen_log.for_reader(store.target.root) if local else None
    if highlights is True:
        highlights = hl_log.for_reader(store.target.root) if local else None
    if prefs is True:
        prefs = prefs_log.for_reader(store.target.root) if local else None
    if opened is True:
        opened = opened_log.for_reader(store.target.root) if local else None
    if answers is True:
        answers = answers_log.for_document(store.target.root) if local else None
    if tags is None:  # one tag store, whichever API below answers
        tags = default_tags(store)
    if sources is None:
        sources = parse_sources_spec(os.environ.get(ENV_SOURCES, ""))
    if search is None:  # one index, whichever API below answers
        search = default_search(store.target.local_path("."))
    share_base = (
        share_base_url
        if share_base_url is not None
        else os.environ.get(ENV_SHARE_BASE_URL)
    )
    build = functools.partial(
        _mk_api,
        thumbnailer=thumbnailer,
        sources=sources,
        tags=tags,
        search=search,
        share_base=share_base,
        listening=listening or None,
        highlights=highlights or None,
        prefs=prefs or None,
        opened=opened or None,
        answers=answers or None,
        reader=reader or reader_of,
        title=title,
        links=page_link_rows,
    )
    requests = Requests(store.target.root) if offered else None
    api = build(store, requests=requests, listing_ttl=DFLT_LISTING_TTL_S)
    if offered and offered is not True:
        others = build(HidingStore(store, hide=overview.made_here), requests=None)
        who = reader or reader_of
        api.add_middleware(
            _ByReader, others=others, admits=lambda request: offered(who(request))
        )  # pure ASGI, never BaseHTTPMiddleware
        api.state.others = others
        # outside _ByReader: a write answered by `others` also ends the owner's reused listings
        api.add_middleware(_RefreshAfterWrites, catalog=api.state.catalog)
    if read_tokens:  # outermost: a read token is judged before anything else
        api.add_middleware(
            _BearerGate, store=store, api_prefix="", tags=tags, title=title
        )
    if warm:
        _warm_in_background(api.state.catalog)
    if notify is None:
        try:
            notify = feedback_notice.notifier_from_env()
        except (
            ImportError,
            ValueError,
        ) as e:  # an optional feature never stops the API
            logging.getLogger(__name__).warning("feedback notices are off: %s", e)
    if notify and local:
        api.state.feedback_notice = _notice_in_background(
            api.state.shares, share_base=share_base, store=store, notify=notify
        )
    elif notify:
        logging.getLogger(__name__).warning(
            "feedback notices need a data root on this machine: none will be sent"
        )
    return _no_store_by_default(api)


def _notice_in_background(shares, *, share_base, store, notify):
    """Check the feedback shares on a timer (:func:`annals.feedback_notice.check`); answers
    ``(thread, stop)``. Comments are kept under the share page's public address, so the
    check needs it absolute and beyond this machine: ``share_base`` when it is (``mk_app``
    passes its own path), else the configured one (:func:`annals.config.load_settings`, which also gives the
    owner's Shares page the notice leads to). Everything that reads or writes happens on
    the thread, so nothing here can stop the API from starting."""
    state: dict[str, Any] = {}

    def run() -> None:
        if "seen" not in state:
            settings = load_settings()
            base = share_base if _is_public(share_base) else settings.share_base_url
            if not _is_public(base):
                logging.getLogger(__name__).warning(
                    "feedback notices are off: no public share address "
                    "(ANNALS_SHARE_BASE_URL or `annals configure --share-base-url`)"
                )
                state["seen"] = None
                return
            state.update(
                seen=feedback_notice.seen_at(store.target.root),
                base=base,
                click=(
                    settings.base_url.rstrip("/") + "/shares"
                    if _is_public(settings.base_url)
                    else None
                ),
            )
        if state["seen"] is None:
            return
        feedback_notice.check(
            shares,
            share_base=state["base"],
            seen=state["seen"],
            notify=notify,
            click=state["click"],
        )

    return feedback_notice.notice_in_background(
        run, every_s=feedback_notice.check_every_from_env()
    )


def _comments_base(share_base: str | None) -> str | None:
    """The share address that readers' comments are kept under, which names a host:
    ``share_base`` when it does, else (:func:`mk_app` passes its own path) the configured one.
    Without a ``share_base`` there is no share server, and none."""
    if not share_base or urlsplit(share_base).netloc:
        return share_base
    return load_settings().share_base_url


def _is_public(url: str | None) -> bool:
    """Whether ``url`` is an absolute http(s) address beyond this machine (:func:`_is_local`)."""
    if not url:
        return False
    parts = urlsplit(url)
    return (
        parts.scheme in ("http", "https")
        and bool(parts.hostname)
        and not _is_local(parts.hostname)
    )


def _is_local(host: str) -> bool:
    """Whether an address's host names this machine, in any of its forms: ``localhost``
    and its subdomains, with or without the trailing dot; a loopback or unspecified
    address (``0.0.0.0``, ``[::]``), in shorthand IPv4 too (``127.1``, ``2130706433``,
    ``0x7f000001``, as a browser or ``inet_aton`` reads them).

    >>> [_is_local(h) for h in ("localhost.", "a.localhost", "127.1", "2130706433",
    ...  "0x7f000001", "0.0.0.0", "[::]", "::ffff:127.0.0.1")]
    [True, True, True, True, True, True, True, True]
    >>> [_is_local(h) for h in ("example.com", "10.0.0.1", "1.2.3.4", "localhost.example")]
    [False, False, False, False]
    """
    import socket

    name = host.strip("[]").partition("%")[0].rstrip(".").lower()
    if name == "localhost" or name.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        if not name or not all(c in "0123456789abcdefx." for c in name):
            return False  # a name: not a shorthand address
        try:
            ip = ipaddress.IPv4Address(socket.inet_aton(name))
        except OSError:
            return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or ip.is_unspecified


def _warm_in_background(catalog) -> threading.Thread:
    """Run :meth:`annals.catalog.Catalog.warm` on a daemon thread: the service answers
    from its first moment, and the first search after a start no longer pays a cold
    listing (or a catch-up of the index). A failure is logged, never raised."""

    def run() -> None:
        started = time.monotonic()
        try:
            n = catalog.warm()
        except Exception:
            logging.getLogger(__name__).warning(
                "warming the listing failed", exc_info=True
            )
            return
        logging.getLogger(__name__).info(
            "warmed the listing: %d items in %.1f s", n, time.monotonic() - started
        )

    thread = threading.Thread(target=run, name="annals-warm", daemon=True)
    thread.start()
    return thread


#: the routes a room answers (all ``GET``): reading, finding and downloading documents and
#: groups. Everything else (writes, shares, overviews, listening, folder sources) is a 404,
#: or a 405 for any other method, so a route added later is out of a room until named here.
ROOM_ROUTES = frozenset(
    {
        "/health",
        "/docs",
        "/docs/{doc_id}",
        "/groups",
        "/groups/{gid}",
        "/groups/{gid}/aggregate",
        "/aggregate",
        "/combine/formats",
        "/references",
        "/sources",
        "/items",
        "/items/{key:path}",
        "/tags",
        "/raw/{doc_id}/{rel:path}",
        "/export/{doc_id}",
        "/thumb/{doc_id}/{rel:path}",
        "/ui",
    }
)


#: what annals answers (401) to a read token it does not know: a client tells it from a host's login
TOKEN_REFUSED = "invalid or expired token"

#: the routes a read token answers: a room's reading routes, less what lists or searches
#: beyond the token's group (the tag list, other sources, items, references)
TOKEN_ROUTES = ROOM_ROUTES - {
    "/sources",
    "/items",
    "/items/{key:path}",
    "/tags",
    "/references",
}


def _mk_room(
    store: DocStore,
    *,
    thumbnailer: Thumbnailer | None | bool,
    tags: MutableMapping[str, list[str]] | None,
    search: SearchStrategy | None,
    title: str,
    allowed: frozenset[str] = ROOM_ROUTES,
) -> FastAPI:
    """:func:`mk_api` with ``room=True``: the API over a :class:`RoomStore`, gated by route.

    Its search index is its own (``room.sqlite``): a room shows fewer fields than the owner's
    page, so sharing one index file would have each re-index what the other just did."""
    room_store = RoomStore(store)
    if search is None:
        search = default_search(store.target.local_path("."), name="room")
    api = _mk_api(
        room_store,
        requests=None,
        thumbnailer=default_thumbnailer() if thumbnailer is True else thumbnailer,
        sources={},
        tags=default_tags(store) if tags is None else tags,
        search=search,
        share_base=None,
        listening=None,
        highlights=None,
        prefs=None,
        opened=None,
        answers=None,
        reader=reader_of,
        title=title,
        room=True,
    )
    api.add_middleware(_RoomGate, routes=api.router.routes, allowed=allowed)
    return _no_store_by_default(api)


def _mk_api(
    store: DocStore,
    *,
    requests: Requests | None,
    thumbnailer: Thumbnailer | None,
    sources: Mapping[str, Source | Path | str],
    tags: MutableMapping[str, list[str]],
    search: SearchStrategy,
    share_base: str | None,
    listening: listen_log.ForReader | None,
    highlights: hl_log.ForReader | None,
    prefs: prefs_log.ForReader | None,
    opened: opened_log.ForReader | None,
    answers: answers_log.ForDocument | None,
    reader: Callable[[Request], str],
    title: str,
    room: bool = False,
    links: Sequence[Mapping[str, str]] = (),
    listing_ttl: float = 0.0,
) -> FastAPI:
    """The API of :func:`mk_api` over ``store``, every default already resolved.

    ``listing_ttl`` lets its searches reuse a listing that long (:class:`annals.catalog.Catalog`);
    only the owner's own API asks for it: a room, or a reader with hidden items, would show
    a just-removed item's title for that long."""
    shares = Shares(store, tags=tags)
    catalog = mk_catalog(
        store, sources=sources, tags=tags, search=search, listing_ttl=listing_ttl
    )
    api = FastAPI(title=f"{title} api", docs_url=None, redoc_url=None, openapi_url=None)

    if listing_ttl > 0:
        api.add_middleware(_RefreshAfterWrites, catalog=catalog)
    # No swagger: its /docs route would shadow ours.

    def _owner_tags(meta: dict[str, Any]) -> dict[str, Any]:
        """A document's tags as the owner left them (the publisher's until the owner edits)."""
        return with_owner_tags([meta], catalog.tags)[0]

    @api.get("/health")
    def health() -> dict[str, Any]:
        """Cheap liveness probe (also says which data dir is served, except in a room).

        ``app`` says this is annals, so a client looking for the API (:mod:`annals.remote`)
        never takes another app's health route on the same host for it.
        """
        if room:
            return {"ok": True, "app": "annals", "room": True}
        return {"ok": True, "app": "annals", "target": store.target.describe()}

    @api.get("/docs")
    def list_docs(
        q: str = "",
        trash: bool = False,
        since: str = "",
        session: str = "",
        tag: str = "",
        meta: list[str] = Query(default=[]),
    ) -> dict[str, Any]:
        """All documents (or the bin), newest first; ``q`` filters by words.

        ``since`` (an ISO date or time, or an age such as ``6h``), ``session``, ``tag`` and
        ``meta`` (``key=value``, repeatable, against the document's source) are the exact
        filters of ``annals ls`` (:mod:`annals.docfilter`), tags as the owner left them. A time
        without an offset is the server's local time, so send ``Z`` or an offset (``%2B`` for
        ``+`` in a query string). A bad value is a 422.
        """
        try:
            wanted = DocFilter.of(since=since, session=session, tag=tag, meta=meta)
        except ValueError as e:
            raise HTTPException(422, str(e))
        docs = store.search(q, trash=trash) if q else store.list(trash=trash)
        rows = [_owner_tags(list_meta(m)) for m in docs]
        for row in rows:  # a meta written by another publisher is checked again
            if "sessions" in row:
                row["sessions"] = checked_sessions(sessions_of(row), check_artifact_url)
        return {"docs": wanted.apply(rows)}

    @api.get("/docs/{doc_id}")
    def get_doc(doc_id: str) -> dict[str, Any]:
        """One document's meta, each file's kind, and its text inline when markdown or text."""
        meta = _owner_tags(with_thumb(_meta_or_404(store, doc_id)))
        meta["listenable"] = listening is not None and is_listenable(meta)
        if "version_of" in meta:  # a version's page lists its siblings
            try:
                current = store.meta(meta["version_of"])
                meta["versions"] = current.get("versions", [])
                meta["current_version"] = current.get("version")
            except (KeyError, ValueError):
                pass
        if "artifact" in meta:  # a meta written by another publisher is checked again
            try:
                check_artifact_url(str(meta["artifact"]))
            except ValueError:
                del meta["artifact"]
        meta["sessions"] = checked_sessions(sessions_of(meta), check_artifact_url)
        meta["file_kinds"] = {f: kind_of(f) for f in meta.get("files", [])}
        meta["groups"] = store.groups_of(meta.get("version_of") or doc_id)
        # a relative link to a file published beside it opens that document: a group
        # sibling (by path or bare name), else the document published from the very file
        # it names (exact target only: a bare name is no evidence of the same file)
        siblings = (
            store.sibling_files(meta.get("version_of") or doc_id)
            if meta["groups"]
            else {}
        )
        if siblings:
            meta["siblings"] = siblings
        if by_path := path_links(store, meta, skip=siblings):
            meta["path_links"] = by_path
        if requests and overview.eligible(meta):
            meta["listen"] = overview.state_of(store, requests, meta)
        if meta["kind"] in TEXT_KINDS and meta.get("size", 0) <= MAX_INLINE_TEXT_BYTES:
            try:
                meta["text"] = store.read_text(doc_id)
            except (
                KeyError,
                OSError,
                ValueError,
            ):  # missing, unreadable or outside the root
                raise HTTPException(404, "no readable text for this document")
        return meta

    def _spoken(doc_id: str) -> dict[str, Any]:
        if not requests:
            raise HTTPException(404, "overviews are not offered here")
        return _meta_or_404(store, doc_id)

    @api.get("/docs/{doc_id}/overview")
    def get_overview(doc_id: str) -> dict[str, Any]:
        """The state of a document's spoken overview; a page polls this while one is made."""
        return overview.state_of(store, requests, _spoken(doc_id))

    @api.post("/docs/{doc_id}/overview", dependencies=[Depends(_require_same_origin)])
    def request_overview(
        doc_id: str, body: dict[str, Any] = Body(default={})
    ) -> dict[str, Any]:
        """Ask for a spoken overview ``{"minutes"?: 1..15, "instructions"?: "...", "force"?: true}``.

        This spends money. A current overview made with the same length and instructions is
        returned as it is, unless ``force``; other options make a new one, and the old one stays.
        """
        _spoken(doc_id)
        try:
            return overview.request(
                store, requests, doc_id,
                minutes=body.get("minutes", overview.DFLT_MINUTES),
                instructions=body.get("instructions"), force=body.get("force") is True,
            )  # fmt: skip
        except ValueError as e:
            raise HTTPException(400, str(e))

    # -- audio: every spoken overview, and what this reader has heard of each ---------
    def _records(request: Request):
        if listening is None:
            raise HTTPException(404, "listening progress is not kept here")
        try:
            return listening(reader(request))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @api.get("/audio")
    def list_audio(request: Request, q: str = "") -> dict[str, Any]:
        """Every audio overview, newest first, each with this reader's ``listening`` summary.

        ``q`` filters by words, as ``/docs`` does. ``statuses`` lists the filter values in order.
        ``unmade`` lists the overviews asked for and not made: being made, waiting, or failed
        (with why), so one asked for never just fails to appear (``[]`` where overviews are
        off). ``down`` says why none can be made until someone acts, and where that is being
        fixed (``None`` while the maker works; see :func:`annals.overview.maker_down`).
        """
        docs = store.search(q) if q else store.list()
        rows = [_owner_tags(list_meta(m)) for m in docs]
        rows = [r for r in rows if is_listenable(r)]
        heard = _records(request).snapshot() if listening is not None else {}
        for r in rows:
            r["listening"] = listen_log.summary(heard.get(r["id"]))
        return {
            "docs": rows,
            "statuses": list(listen_log.STATUSES),
            "tracked": listening is not None,
            "unmade": overview.unmade(store, requests) if requests else [],
            "down": overview.maker_down(requests) if requests else None,
        }

    @api.get("/listening/{doc_id}")
    def get_listening(doc_id: str, request: Request) -> dict[str, Any]:
        """What this reader has heard of a document."""
        records = _records(request)
        _meta_or_404(store, doc_id, settle=False)
        return listen_log.summary(records.get(doc_id))

    @api.post("/listening/{doc_id}", dependencies=[Depends(_require_same_origin)])
    def report_listening(
        doc_id: str, request: Request, body: dict[str, Any] = Body(...)
    ) -> dict[str, Any]:
        """Fold in what was just played: ``{"spans": [[a, b]], "duration", "position", "ended"?}``."""
        records = _records(request)
        _meta_or_404(store, doc_id, settle=False)
        try:
            listen_log.apply_report(
                None, body
            )  # refuse a bad report before taking the lock
            rec = records.modify(doc_id, lambda r: listen_log.apply_report(r, body))
        except ValueError as e:
            raise HTTPException(422, str(e))
        return listen_log.summary(rec)

    @api.patch("/listening/{doc_id}", dependencies=[Depends(_require_same_origin)])
    def mark_listening(
        doc_id: str, request: Request, body: dict[str, Any] = Body(...)
    ) -> dict[str, Any]:
        """The reader's own mark: ``{"done": true}``, ``{"done": false}`` or ``{"done": null}``."""
        records = _records(request)
        _meta_or_404(store, doc_id, settle=False)
        if set(body) != {"done"}:
            raise HTTPException(422, 'send {"done": true | false | null}')
        try:
            rec = records.modify(
                doc_id, lambda r: listen_log.apply_mark(r, body["done"])
            )
        except ValueError as e:
            raise HTTPException(422, str(e))
        return listen_log.summary(rec)

    @api.delete("/listening/{doc_id}", dependencies=[Depends(_require_same_origin)])
    def forget_listening(doc_id: str, request: Request) -> dict[str, Any]:
        """Forget what this reader heard of a document: it reads as not started again."""
        _modified(_records(request), doc_id, lambda r: None)
        return listen_log.summary(None)

    # -- what each reader opened: the list marks the unread documents -----------------
    def _opened(request: Request):
        if opened is None:
            raise HTTPException(404, "opened documents are not recorded here")
        try:
            return opened(reader(request))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @api.get("/opened")
    def get_opened(request: Request) -> dict[str, Any]:
        """This reader's opens: ``{"since", "docs": {id: {"first", "last", "n"}}}`` (``since``:
        their first open, before which every document counts as read; ``None`` until then).
        The page reads a document's state with the rule of :func:`annals.opened.read_state`
        (the reference its ``readState`` follows)."""
        docs = _opened(request).snapshot()
        return {"since": opened_log.since(docs), "docs": docs}

    @api.post("/opened/{doc_id}", dependencies=[Depends(_require_same_origin)])
    def record_opened(doc_id: str, request: Request) -> dict[str, Any]:
        """Record that this reader opened the document. Opening an older version (``<id>@n``)
        records nothing: what changed since is still unread. Answers the record."""
        records = _opened(request)
        meta = _meta_or_404(store, doc_id, settle=False)
        if meta.get(
            "version_of"
        ):  # an older version: the document as it is now is not read
            return records.get(meta["version_of"]) or {}
        return _modified(records, meta["id"], lambda r: opened_log.record_open(r))

    # -- answers: what a published page sent back, through the page around its frame ----
    def _answers(doc_id: str) -> tuple[answers_log.AnswerStore, dict[str, Any]]:
        if answers is None:
            raise HTTPException(404, "answers are not kept here")
        meta = _meta_or_404(store, doc_id, settle=False)
        return answers(meta.get("version_of") or meta["id"]), meta

    @api.get("/docs/{doc_id}/answers")
    def list_answers(doc_id: str) -> dict[str, Any]:
        """What this document's page sent back, newest first: ``{"answers": [...]}``
        (:mod:`annals.answers`), whoever sent it. A version answers for its document."""
        return {"answers": answers_log.rows(_answers(doc_id)[0].snapshot())}

    @api.post("/docs/{doc_id}/answers", dependencies=[Depends(_require_same_origin)])
    def add_answer(
        doc_id: str, request: Request, body: dict[str, Any] = Body(...)
    ) -> dict[str, Any]:
        """Keep what the page sent: ``{"text", "about"?, "id"?, "version"?}`` (the version that
        was on screen). The same ``id`` again keeps one. A document in the bin takes none (409), nor one that is full (429)."""
        records, meta = _answers(doc_id)
        if meta.get("in_trash"):
            raise HTTPException(409, "this document is in the bin")
        try:
            return answers_log.add(
                records,
                body,
                reader=reader(request),
                version=answers_log.version_of(meta, body.get("version")),
            )
        except answers_log.Full as e:
            raise HTTPException(429, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e))

    # -- preferences: each reader's page settings, kept for all their devices ----------
    def _prefs(request: Request):
        if prefs is None:
            raise HTTPException(404, "preferences are not kept here")
        try:
            return prefs(reader(request))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @api.get("/prefs")
    def get_prefs(request: Request) -> dict[str, Any]:
        """This reader's preferences: ``{section: object}`` (the page knows what each means)."""
        return _prefs(request).snapshot()

    @api.put("/prefs/{section}", dependencies=[Depends(_require_same_origin)])
    def put_prefs(
        section: str, request: Request, body: dict[str, Any] = Body(...)
    ) -> dict[str, Any]:
        """Keep ``body`` as this reader's ``section``; answers every section."""
        try:
            return prefs_log.put_section(_prefs(request), section, body)
        except ValueError as e:
            raise HTTPException(422, str(e))

    @api.delete("/prefs/{section}", dependencies=[Depends(_require_same_origin)])
    def reset_prefs(section: str, request: Request) -> dict[str, Any]:
        """Forget this reader's ``section``: the page's defaults apply again."""
        records = _prefs(request)
        _modified(records, section, lambda v: None)
        return records.snapshot()

    # -- highlights: passages a reader kept, each reader's own -------------------------
    # The page reaches these through manicules' httpStore (vendored under ui/vendor/); the
    # routes are annals.highlights_api's, answering for this API's reader.
    # Added to this app's own table, one by one: the room gate reads it route by route.
    mk_highlights_router(
        highlights,
        reader=reader,
        write_dependencies=[Depends(_require_same_origin)],
        router=api,
    )

    @api.post("/docs/{doc_id}/trash", dependencies=[Depends(_require_same_origin)])
    def trash_doc(doc_id: str) -> dict[str, Any]:
        """Move a document to the recycle bin."""
        _meta_or_404(store, doc_id)
        try:
            return store.trash(doc_id)
        except RuntimeError as e:
            raise HTTPException(409, str(e))

    @api.post("/docs/{doc_id}/restore", dependencies=[Depends(_require_same_origin)])
    def restore_doc(doc_id: str) -> dict[str, Any]:
        """Bring a document back from the bin."""
        _meta_or_404(store, doc_id)
        try:
            return store.restore(doc_id)
        except RuntimeError as e:
            raise HTTPException(409, str(e))

    # -- bulk actions: one request per action on a selection (annals.bulk) ------------
    # Each answers {done, refused}; a selection over bulk.MAX_BULK_ITEMS is refused whole.

    def _bulk(run):
        try:
            return run()
        except ValueError as e:
            raise HTTPException(422, str(e))

    def _body_list(body: dict[str, Any], name: str) -> list[Any]:
        value = body.get(name) if isinstance(body, dict) else None
        if not isinstance(value, list):
            raise HTTPException(422, f'send {{"{name}": [...]}}')
        return value

    @api.post("/bulk/tags", dependencies=[Depends(_require_same_origin)])
    def bulk_tags(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Add and remove tags on many items: ``{"ops": [{"key", "add", "remove"}]}``."""
        return _bulk(lambda: bulk.edit_tags(catalog, _body_list(body, "ops")))

    @api.post("/bulk/trash", dependencies=[Depends(_require_same_origin)])
    def bulk_trash(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Move many documents to the recycle bin: ``{"ids": [...]}``."""
        return _bulk(lambda: bulk.trash(store, _body_list(body, "ids")))

    @api.post("/bulk/restore", dependencies=[Depends(_require_same_origin)])
    def bulk_restore(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Bring many documents back from the recycle bin: ``{"ids": [...]}``."""
        return _bulk(lambda: bulk.restore(store, _body_list(body, "ids")))

    @api.post("/bulk/purge", dependencies=[Depends(_require_same_origin)])
    def bulk_purge(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Delete forever the listed documents that are in the bin: ``{"ids": [...]}``."""
        return _bulk(lambda: bulk.purge(store, catalog, _body_list(body, "ids")))

    def _new_title(patch: dict[str, Any]) -> str:
        if set(patch) != {"title"} or not isinstance(patch["title"], str):
            raise HTTPException(
                422, 'send {"title": "..."}; the title is the only field renamed here'
            )
        return patch["title"]

    @api.patch("/docs/{doc_id}", dependencies=[Depends(_require_same_origin)])
    def rename_doc(doc_id: str, patch: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Rename a document: ``{"title": "..."}``. A later version keeps the owner's name."""
        title = _new_title(patch)
        _meta_or_404(store, doc_id)
        try:
            if store.is_room:
                refuse_title(title, opened_by=ROOM_OPENS)
            if any(doc_id in link["docs"] for link in shares.list()):
                refuse_title(title, opened_by="a share link that is live shows it")
            return store.rename(doc_id, title)
        except KeyError:  # gone between the check and the write
            raise HTTPException(404, "no such document")
        except ValueError as e:
            raise HTTPException(422, str(e))
        except RuntimeError as e:
            raise HTTPException(409, str(e))

    @api.patch("/groups/{gid}", dependencies=[Depends(_require_same_origin)])
    def rename_group(gid: str, patch: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Rename a group: ``{"title": "..."}``."""
        title = _new_title(patch)
        try:
            store.group(gid)
        except (KeyError, ValueError):
            raise HTTPException(404, "no such group")
        try:
            if store.is_room:
                refuse_title(title, opened_by=ROOM_OPENS)
            return store.rename_group(gid, title)
        except KeyError:
            raise HTTPException(404, "no such group")
        except ValueError as e:
            raise HTTPException(422, str(e))
        except RuntimeError as e:
            raise HTTPException(409, str(e))

    @api.delete("/docs/{doc_id}", dependencies=[Depends(_require_same_origin)])
    def purge_doc(doc_id: str) -> dict[str, Any]:
        """Delete forever; only allowed for a document already in the bin."""
        _meta_or_404(store, doc_id)
        try:
            return purge_document(store, catalog, doc_id)
        except PermissionError as e:
            raise HTTPException(409, str(e))

    @api.get("/groups")
    def list_groups() -> dict[str, Any]:
        """Every group, newest first."""
        return {"groups": store.list_groups()}

    def _doc_ids(body: dict[str, Any]) -> list[str]:
        """The ``docs`` of a request body, as a list of strings (the store checks them)."""
        ids = body.get("docs")
        if not (
            isinstance(ids, list) and ids and all(isinstance(x, str) and x for x in ids)
        ):
            raise HTTPException(422, "send {'docs': [<document ids>]}")
        return ids

    @api.post("/groups", dependencies=[Depends(_require_same_origin)])
    def make_group(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Make a group by hand: ``{"title": str, "docs": [<document ids>]}``; returns it."""
        try:
            if store.is_room:
                refuse_title(body.get("title"), opened_by=ROOM_OPENS)
            return store.make_group(body.get("title"), _doc_ids(body))
        except ValueError as e:
            raise HTTPException(422, str(e)[:200])

    @api.post("/groups/{gid}/docs", dependencies=[Depends(_require_same_origin)])
    def add_to_group(gid: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Add documents to a group, keeping its order and skipping ones already in it.

        ``{"docs": [<document ids>]}``; returns the group. Nothing is ever removed this way.
        """
        ids = _doc_ids(body)
        try:
            store.group(gid)
        except (KeyError, ValueError):
            raise HTTPException(404, "no such group")
        try:
            return store.add_to_group(gid, ids)
        except ValueError as e:
            raise HTTPException(422, str(e)[:200])
        except RuntimeError as e:  # another writer of this group did not let go in time
            raise HTTPException(409, str(e))

    @api.get("/groups/{gid}")
    def get_group(gid: str) -> dict[str, Any]:
        """A group with the meta of each document it names (missing ones are skipped)."""
        try:
            group = store.group(gid)
        except (KeyError, ValueError):
            raise HTTPException(404, "no such group")
        docs = []
        for i in group["docs"]:
            try:
                meta = store.meta(i)
            except (KeyError, ValueError):
                continue
            row = _owner_tags(list_meta(meta))
            row["sessions"] = checked_sessions(sessions_of(meta), check_artifact_url)
            # what the page offers on a selection: text to combine, and each review's state
            row["has_markdown"] = any(kind_of(f) == "md" for f in meta.get("files", []))
            row["held_kinds"] = sorted({kind_of(f) for f in meta.get("files", [])})
            if requests and overview.eligible(meta):
                row["listen"] = overview.state_of(store, requests, meta)
            docs.append(row)
        out = {**group, "items": docs}
        # the sessions that made its documents, merged once here: the page only draws them
        out["sessions"] = merged_sessions(
            *(d["sessions"] for d in docs if not d.get("in_trash"))
        )
        if requests:
            out["listen"] = {"choices": overview.choices(), "limits": overview.limits()}
        return out

    @api.post("/overviews", dependencies=[Depends(_require_same_origin)])
    def request_combined_overview(
        body: dict[str, Any] = Body(default={}),
    ) -> dict[str, Any]:
        """ONE spoken overview of several documents ``{"docs": [...], "group"?, "minutes"?, "instructions"?}``.

        Their text is put in one document (added to ``group`` when given; the documents must
        then be in it), and that document gets an ordinary overview; the same documents at
        the same versions reuse it, and a combined document among them counts as what it
        combines. The document is made by the worker when it starts the job, so ``doc`` is
        ``None`` until then (and for good if no worker ever runs it). This spends money.
        Returns ``{"doc": <id or None>, "listen": <state>}``.
        """
        if not requests:
            raise HTTPException(404, "overviews are not offered here")
        ids, group = body.get("docs"), body.get("group") or ""
        if not (
            isinstance(ids, list) and ids and all(isinstance(x, str) and x for x in ids)
        ):
            raise HTTPException(
                422, "send {'docs': [<document ids>], 'group'?: <group id>}"
            )
        if not isinstance(group, str):
            raise HTTPException(422, "group must be a group id")
        title, docs = _selection(ids, group)
        if not docs:
            raise HTTPException(422, "none of these documents can be read")
        try:
            return overview.request_combined(
                store, requests, docs, title=f"{title}: {len(docs)} documents together",
                group=group or None, minutes=body.get("minutes", overview.DFLT_MINUTES),
                instructions=body.get("instructions"), max_bytes=MAX_AGGREGATE_BYTES,
            )  # fmt: skip
        except ValueError as e:
            raise HTTPException(400, str(e))

    def _group_selection(
        gid: str, doc: list[str]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """A group and its documents, only the ``doc`` ids among them when any are given."""
        try:
            group, docs = store.group_docs(gid)
        except (KeyError, ValueError):
            raise HTTPException(404, "no such group")
        chosen = {d for d in doc if d}
        if chosen:
            unknown = chosen - set(group["docs"])
            if unknown:
                raise HTTPException(
                    422, f"not documents of this group: {sorted(unknown)[:5]}"
                )
            docs = [m for m in docs if m["id"] in chosen]
        return group, docs

    def _selection(doc: list[str], group: str) -> tuple[str, list[dict[str, Any]]]:
        """What an action works on: a group (or some of its documents), or documents by id.

        Returns a title for the result and the documents' meta; binned ones are left out.
        """
        if group:
            g, docs = _group_selection(group, doc)
            return g.get("title") or group, docs
        ids = list(dict.fromkeys(d for d in doc if d))
        if not ids:
            raise HTTPException(422, "name a group or at least one document")
        docs = [_meta_or_404(store, i) for i in ids]
        docs = [m for m in docs if not m.get("in_trash")]
        if len(docs) == 1:
            return docs[0].get("title") or docs[0]["id"], docs
        return f"{len(docs)} documents", docs

    @api.get("/references")
    async def references(
        doc: list[str] = Query(default=[]),
        group: str = "",
        form: str = DFLT_REFERENCE_FORM,
        download: bool = False,
    ) -> Response:
        """The references of a document, a group, or a selection, in one of three forms.

        ``group`` (with ``doc`` repeated to keep only some of its documents) or ``doc``
        repeated alone. ``form``: ``grouped`` (each document's references section as it
        is), ``deduped`` (every entry once, numbers removed) or ``urls`` (one address per
        line, nothing else: what a notebook takes as pasted sources). See
        :mod:`annals.references`. ``X-Annals-Items`` says how many documents had
        references, ``X-Annals-Without`` how many had none, ``X-Annals-Count`` how many
        lines of references (or addresses) came out.
        """
        if form not in REFERENCE_FORMS:
            raise HTTPException(422, f"form must be one of {list(REFERENCE_FORMS)}")

        def make() -> Response:
            title, docs = _selection(doc, group)
            found = collect_references(
                docs, read=store.read_text, title=title, form=form
            )
            if not found["text"]:
                raise HTTPException(404, "no references section in these documents")
            response = markdown_response(
                found["text"],
                title=f"{title} references",
                download=download,
                ext="txt" if form == "urls" else "md",
            )
            response.headers["X-Annals-Items"] = str(found["items"])
            response.headers["X-Annals-Without"] = str(found["without"])
            response.headers["X-Annals-Count"] = str(found["count"])
            return response

        return await anyio.to_thread.run_sync(make)

    def _originals_plan(doc: list[str]) -> tuple[str, originals.Plan]:
        title, docs = _selection(doc, "")

        def path_of(doc_id: str, rel: str) -> Path:
            try:
                return doc_file_path(store, doc_id, rel)
            except HTTPException as e:
                if e.status_code == 404:  # a file gone from disk is left out, not fatal
                    raise FileNotFoundError(rel)
                raise

        try:
            return title, originals.plan(docs, path_of=path_of)
        except originals.TooBig as e:
            raise HTTPException(413, str(e))

    @api.get("/originals/info")
    async def originals_info(doc: list[str] = Query(default=[])) -> dict[str, Any]:
        """What ``/originals.zip`` would hold, before it starts: ``{docs, files, bytes, text}``.

        413 (with the cap in the message) when the pick is over the cap.
        """
        _, p = await anyio.to_thread.run_sync(_originals_plan, doc)
        return {
            "docs": p.docs,
            "files": len(p.entries),
            "bytes": p.bytes,
            "text": originals.size_text(p.bytes),
        }

    @api.get("/originals.zip")
    async def originals_zip(doc: list[str] = Query(default=[])) -> Response:
        """The picked documents' original files as one streamed zip, a folder per document."""
        title, p = await anyio.to_thread.run_sync(_originals_plan, doc)
        return StreamingResponse(
            originals.stream(p),
            media_type="application/zip",
            headers={
                "Content-Disposition": attachment_header(title, "zip"),
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
                "X-Annals-Files": str(len(p.entries)),
                "X-Annals-Bytes": str(p.bytes),
            },
        )

    @api.get("/combine/formats")
    def combine_formats() -> dict[str, Any]:
        """What ``/aggregate`` can make: ``{format: {label, ext, kinds}}`` (see ``annals.combine``)."""
        return {"formats": supported()}

    @api.get("/aggregate")
    async def aggregate_selection(
        doc: list[str] = Query(default=[]),
        group: str = "",
        download: bool = False,
        demote: int = 1,
        format: str = "md",
    ) -> Response:
        """Some documents (``doc`` repeated, and/or ``group``) as one ``md``, ``html`` or ``pdf``.

        The same file as ``/groups/{gid}/aggregate``, for any pick of documents: a group's,
        one document's (a folder's files), or documents from anywhere. Markdown, html, text,
        PDFs and images go in; what cannot is listed in ``X-Annals-Skipped``.
        """
        title, docs = await anyio.to_thread.run_sync(_selection, doc, group)
        return await _combined(
            docs, title=title, download=download, demote=demote, fmt=format
        )

    @api.get("/groups/{gid}/aggregate")
    async def aggregate_group(
        gid: str,
        download: bool = False,
        demote: int = 1,
        doc: list[str] = Query(default=[]),
        format: str = "md",
    ) -> Response:
        """Every file of a group's documents as one ``md`` (default), ``html`` or ``pdf``.

        Made per request. Markdown is shown as plain text, or saved as ``<title>.md`` with
        ``?download=1``. ``doc`` (repeated) keeps only those documents of the group, in the
        group's order. Documents in the bin are left out. See :mod:`annals.combine` for what
        goes into which format and :mod:`annals.aggregate` for the markdown layout.
        """
        group, docs = await anyio.to_thread.run_sync(_group_selection, gid, doc)
        return await _combined(
            docs,
            title=group.get("title") or gid,
            download=download,
            demote=demote,
            fmt=format,
        )

    async def _combined(docs, *, title, download, demote, fmt) -> Response:
        """``docs`` as one file; a PDF, or any PDF to read, takes one of the heavy slots."""
        pairs = [(m, m.get("files", [])) for m in docs]

        def make() -> Response:
            return aggregate_response(
                pairs,
                read=store.read_text,
                open_path=functools.partial(doc_file_path, store),
                title=title,
                download=download,
                demote=demote,
                fmt=fmt,
            )

        return await run_limited(make, limited=combine_is_heavy(fmt, pairs))

    # -- shares: public links to one document or group (the owner's side) -------------
    # The recipient's side is annals.share_api, mounted where this API's login does not
    # reach. Here the owner makes, lists and revokes them; a password arrives in the clear
    # over the owner's own session and only its hash is stored.

    def _with_link(rec: dict[str, Any]) -> dict[str, Any]:
        rec["url"] = share_url(share_base, rec["token"])
        if feedback_of(rec) is not None:
            try:  # the count is a nicety: never lose the listing for it
                threads = comments_of(rec, share_base=_comments_base(share_base))
            except CommentsUnreadable:
                threads = None  # not readable here: unknown, said as no count
            except Exception:
                logging.getLogger(__name__).exception("feedback comments unreadable")
                threads = None
            rec["comments"] = None if threads is None else count_comments(threads)
        rec["links"] = share_links(
            share_base, rec["token"], feedback=feedback_of(rec) is not None
        )
        return rec

    @api.get("/shares")
    def list_shares(all: bool = False, ref: str = "") -> dict[str, Any]:
        """Live shares, newest first (``all``: revoked and expired too; ``ref``: of one id)."""
        recs = [
            r for r in shares.list(all=all) if not ref or r["root"].get("id") == ref
        ]
        recs = shares.with_closed(recs)  # ``closed``: what it opened became private
        return {"shares": [_with_link(r) for r in recs], "linkable": bool(share_base)}

    @api.post("/shares", dependencies=[Depends(_require_same_origin)])
    def create_share(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Share ``{"ref": id, "include"?, "exclude"?, "password"?, "expires"?, "title"?, "files"?, "feedback"?, "discuss"?, "allow_private"?, "allow_keys"?}``.

        A share reaching a document tagged ``private`` is a 409 unless ``allow_private``,
        and one that opens what looks like a key or a token is a 409 unless ``allow_keys``;
        ``allow`` in the answer names which, ``reason`` says why in words for a person
        (the page shows it above its button), and ``detail`` adds what to send.
        ``expires`` defaults to 7 days; ``"never"`` (or ``null``) makes a lasting link.
        ``"files": "sources"`` shares only each document's pages and what they show
        (:func:`annals.notebook.source_scope`), for a notebook; ``"all"`` is the default.
        """
        known = {
            "ref",
            "include",
            "exclude",
            "password",
            "expires",
            "title",
            "files",
            "feedback",
            "discuss",
            "allow_private",
            "allow_keys",
        }
        if set(body) - known or not isinstance(body.get("ref"), str):
            raise HTTPException(
                422,
                f"send {{'ref': <doc or group id>}} plus any of {sorted(known - {'ref'})}",
            )
        for k in ("include", "exclude"):
            if body.get(k) is not None and not (
                isinstance(body[k], list) and all(isinstance(x, str) for x in body[k])
            ):
                raise HTTPException(422, f"{k} must be a list of strings")
        for k in ("password", "expires", "title"):
            if body.get(k) is not None and not isinstance(body[k], str):
                raise HTTPException(422, f"{k} must be a string")
        for k in ("feedback", "discuss", "allow_private", "allow_keys"):
            if not isinstance(body.get(k, False), bool):
                raise HTTPException(422, f"{k} must be true or false")
        try:
            return make_share(
                shares,
                body["ref"],
                base=share_base,
                include=body.get("include"),
                exclude=body.get("exclude") or (),
                password=body.get("password"),
                expires=body["expires"] if "expires" in body else DFLT_EXPIRES,
                title=body.get("title"),
                files=body.get("files", "all"),
                feedback=body.get("feedback", False),
                discuss=body.get("discuss", False),
                allow_private=body.get("allow_private", False),
                allow_keys=body.get("allow_keys", False),
            )
        except KeyError:
            raise HTTPException(404, "no such document or group")
        except (PrivateShareError, KeysFound) as e:  # the page offers to share anyway
            allow = "allow_keys" if isinstance(e, KeysFound) else "allow_private"
            said = f"{e.reason} Send {allow}: true to share it anyway."
            answer = {"detail": said, "reason": e.reason, "allow": allow}
            return JSONResponse(answer, status_code=409)
        except ValueError as e:
            raise HTTPException(422, str(e))

    @api.get("/shares/{token}/sources")
    def share_sources(token: str) -> dict[str, Any]:
        """A share's text files as notebook sources: a title and a public link each.

        One link per markdown or html file of the documents the share includes, in its
        order (:mod:`annals.notebook`); a notebook makes one source of each link pasted.
        """
        state, rec = shares.status(token)  # a revoked link reads as missing
        if state != "ok":
            raise HTTPException(404 if state == "missing" else 410, f"share {state}")
        link = share_url(share_base, token)
        if not link:
            raise HTTPException(409, "no public share address (ANNALS_SHARE_BASE_URL)")
        return {
            "token": token,
            "protected": bool(rec.get("password")),
            "expires": rec.get("expires"),
            **notebook_sources(shares.included(rec), link=link),
        }

    @api.delete("/shares/{token}", dependencies=[Depends(_require_same_origin)])
    def revoke_share(token: str) -> dict[str, Any]:
        """Turn a link off now; its record stays, revoked, in ``/shares?all=1``."""
        try:
            return _with_link(shares.revoke(token))
        except KeyError:
            raise HTTPException(404, "no such share")

    @api.get("/docs/{doc_id}/shareable")
    def shareable(doc_id: str) -> dict[str, Any]:
        """What the Share dialog offers: the document's files, and the pages it links."""
        _meta_or_404(store, doc_id)
        try:
            return shares.resources(doc_id)
        except (KeyError, ValueError):
            raise HTTPException(404, "no such document")

    # -- every source's items: one list, full-text search, the owner's tags ---------
    # The page reaches these through @zodal/store-http's provider: GET /items?q= answers
    # {data, total}; GET and PATCH /items/{key} one item. A key is "<source>:<id>".

    @api.get("/sources")
    def list_sources() -> dict[str, Any]:
        """The sources listed, in order (``published`` first); ``room`` tells the page to
        show a reader's view (no owner controls), ``highlights`` that readers' highlights
        are kept here (the page then offers them), ``prefs`` that their settings are (the page
        then offers Settings), ``opened`` that the documents each reader opened are (the page
        then marks the unread ones), ``answers`` that what a page sends back is kept."""
        return {
            "sources": catalog.sources_info(),
            "room": room,
            "highlights": highlights is not None,
            "prefs": prefs is not None,
            "opened": opened is not None,
            "answers": answers is not None,
            "links": [dict(x) for x in links],
        }

    @api.get("/items")
    async def list_items(
        request: Request, q: str = "", source: str = "", trash: bool = False
    ) -> dict[str, Any]:
        """Items newest first, from every source or one, matching every word of ``q``.

        While someone types, each word's request is superseded by the next: one whose
        client has gone by the time the listing is made skips the search.
        """
        loop = asyncio.get_running_loop()

        def superseded() -> bool:  # runs in the worker thread; the loop answers
            return asyncio.run_coroutine_threadsafe(
                request.is_disconnected(), loop
            ).result()

        try:
            rows = await run_in_threadpool(
                catalog.rows,
                q,
                source=source or None,
                trash=trash,
                superseded=superseded,
            )
        except KeyError as e:
            raise HTTPException(404, str(e.args[0]) if e.args else "no such source")
        return {"data": rows, "total": len(rows)}

    @api.get("/items/{key:path}")
    def get_item(key: str) -> dict[str, Any]:
        """One item: its row, plus its text when it is markdown or text."""
        return _item_or_404(catalog, key)

    @api.patch("/items/{key:path}", dependencies=[Depends(_require_same_origin)])
    def patch_item(key: str, patch: dict[str, Any] = Body(...)) -> dict[str, Any]:
        """Change an item's tags, the one thing the owner edits: ``{"tags": [...]}``."""
        extra = set(patch) - {"tags"}
        if extra or not isinstance(patch.get("tags"), list):
            raise HTTPException(
                422, 'send {"tags": [...]}; tags are the only editable field'
            )
        _item_or_404(catalog, key)
        try:
            return catalog.set_tags(key, patch["tags"])
        except ValueError as e:
            raise HTTPException(422, str(e))

    @api.get("/tags")
    def list_tags() -> dict[str, Any]:
        """Every tag in use, with how many items carry it."""
        return {"tags": catalog.tag_counts()}

    @api.get("/files/{source}/{rel:path}")
    def source_file(source: str, rel: str, download: bool = False) -> Response:
        """A file of a folder source as itself (sandboxed like every raw file).

        ``?download=1`` makes the browser save it instead of showing it.
        """
        src = catalog.sources.get(source)
        file_path = getattr(src, "file_path", None)
        if file_path is None:
            raise HTTPException(404, "no such source")
        try:
            path = file_path(rel)
        except KeyError:
            raise HTTPException(404, "no such file")
        # these files change in place (a ledger grows), so revalidate every time
        return raw_response(path, rel, cache="private, no-cache", download=download)

    @api.get("/raw/{doc_id}/{rel:path}")
    def raw_file(
        doc_id: str,
        rel: str,
        if_none_match: str | None = Header(None),
        download: bool = False,
        print: bool = False,
    ) -> Response:
        """A document's file as itself, streamed, with byte ranges (video and audio seek).

        ``FileResponse`` answers ``Range`` with ``206 Partial Content`` and never loads the
        file into memory, which is what a ``<video>`` element needs (Safari will not play
        without ranges). ``?download=1`` answers with ``Content-Disposition: attachment``,
        so every kind of media, a PDF included, can be saved from its viewer. ``?print=1`` on
        an html file opens the browser's print dialog once the page has loaded (the page
        alone, none of the viewer; "Save as PDF" there is a faithful PDF, grid and all).
        """
        path = doc_file_path(store, doc_id, rel)
        cache = RAW_CACHE if _is_version(doc_id) else CURRENT_CACHE
        if download:
            return raw_response(path, rel, cache=cache, download=True)
        if kind_of(rel) == "html":
            return _html_response(
                path, rel, cache=cache, request_etag=if_none_match, print_on_load=print
            )
        return raw_response(path, rel, cache=cache)

    @api.get("/export/{doc_id}")
    async def export_doc(
        doc_id: str,
        request: Request,
        format: str = "pdf",
        file: str = "",
        base: str = "",
    ) -> Response:
        """A markdown document as a ``.md`` or a titled ``.pdf`` download (images inside),
        or (``format=html``) as a web page of its own, with a Download PDF button.

        ``file`` names another markdown file of a folder document (default: the main
        one); ``base`` is the page's own url prefix, for the links to media in the PDF.
        """
        meta = _meta_or_404(store, doc_id)
        rel = file or meta["main"]
        if rel not in meta["files"] or kind_of(rel) != "md":
            raise HTTPException(404, "no markdown file to export")
        if (meta.get("sizes") or {}).get(rel, 0) > MAX_INLINE_TEXT_BYTES:
            raise HTTPException(413, "this file is too large to export")
        try:
            text = await anyio.to_thread.run_sync(store.read_text, doc_id, rel)
        except (KeyError, OSError, ValueError):
            raise HTTPException(404, "no readable text for this document")
        return await run_export(
            format,
            title=meta.get("title") or doc_id,
            text=text,
            rel=rel,
            files=meta["files"],
            open_file=functools.partial(doc_file_path, store, doc_id),
            file_url=file_url_builder(trusted_base(request, base), doc_id),
            created=meta.get("created", ""),
            pdf_href=_same_with_format(request, "pdf") if format == "html" else None,
        )

    thumbs = ThumbServer(store, thumbnailer)

    @api.get("/thumb/{doc_id}/{rel:path}")
    async def thumb_file(doc_id: str, rel: str, w: int = 320) -> Response:
        """A small webp of an image, made once and cached (see :class:`ThumbServer`)."""
        path = await anyio.to_thread.run_sync(doc_file_path, store, doc_id, rel)
        return await thumbs.respond(
            path, doc_id, rel, w, fallback=lambda: raw_file(doc_id, rel, None)
        )

    if UI_DIR.is_dir():  # never fail a host's import over a missing asset dir
        api.mount("/ui", _RevalidatingStatic(directory=str(UI_DIR)), name="ui")
    api.state.store = store
    api.state.catalog = catalog
    api.state.shares = shares
    return api


def is_listenable(meta: dict[str, Any]) -> bool:
    """Whether a document is listed under Audio and its listening is recorded (where it
    stopped, what was heard): a spoken overview (tagged :data:`annals.overview.TAG`) or an
    audio file, in sight. The page reads this answer (``listenable`` on a document), so
    widening it is a change here only."""
    spoken = overview.TAG in (meta.get("tags") or []) or meta.get("kind") == "audio"
    return spoken and not meta.get("in_trash")


def reader_of(request: Request) -> str:
    """Who is asking: the standalone gate's user, else the host login's email or id, else ``owner``.

    ``annals serve`` puts its authorizer's answer in ``request.state.annals_user``; an enlace
    host puts the login's ``user_email`` and ``user_id`` there.
    """
    state = request.state
    for attr in ("annals_user", "user_email", "user_id"):
        who = getattr(state, attr, None)
        if isinstance(who, str) and who.strip():
            return who.strip().lower()
    return "owner"


def doc_file_path(store: DocStore, doc_id: str, rel: str) -> Path:
    """A document's file on disk, or a 404.

    It must be listed in the meta AND stay inside the document's directory (meta.json is
    written by the publisher, so it is not trusted to keep paths in bounds).
    """
    meta = _meta_or_404(store, doc_id, settle=False)  # hot path: the page settled it
    if rel not in meta["files"]:
        raise HTTPException(404, "no such file in document")
    try:
        check_rel(rel)
    except ValueError:
        raise HTTPException(404, "no such file in document")
    try:
        doc_rel = store.doc_rel(doc_id)
    except (KeyError, ValueError):
        raise HTTPException(404, "no such document")
    doc_dir = store.target.local_path(doc_rel)
    path = store.target.local_path(f"{doc_rel}/{rel}")
    if doc_dir is None:
        raise HTTPException(501, "raw files are served from a local data dir only")
    if path is None or not path.is_relative_to(doc_dir) or not path.is_file():
        raise HTTPException(404, "file missing on disk")
    return path


class ThumbServer:
    """Small webp thumbnails of a store's images, made once and cached under the data root.

    When none can be made, the original is sent if it is small (``fallback``), else a
    placeholder: a phone never downloads a 60 MB photo for a 160 px tile. Waiting for a
    slot must not hold one of the threads every app shares, so :meth:`respond` is async and
    only the work goes to a thread, ``THUMB_CONCURRENCY`` at a time.
    """

    def __init__(self, store: DocStore, thumbnailer: Thumbnailer | None):
        """Serve thumbnails of ``store``'s documents made by ``thumbnailer`` (``None``: no thumbnails are made), at most ``THUMB_CONCURRENCY`` at a time."""
        self.store = store
        self.thumbnailer = thumbnailer
        self.limiter = anyio.CapacityLimiter(THUMB_CONCURRENCY)

    async def respond(
        self,
        path: Path,
        doc_id: str,
        rel: str,
        w: int,
        *,
        fallback: Callable[[], Response],
        cache: str | None = None,
    ) -> Response:
        """The thumbnail of ``path`` (``rel`` of ``doc_id``) at the width snapped from ``w``."""
        width = next((x for x in THUMB_WIDTHS if x >= w), THUMB_WIDTHS[-1])
        root = self.store.target.local_path(".")
        if self.thumbnailer and root and Path(rel).suffix.lower() in THUMBNAILABLE:
            # a replace reuses file names, so the thumbnail is the file's at this version
            meta = await anyio.to_thread.run_sync(
                functools.partial(self.store.meta, doc_id, settle=False)
            )
            stamp = meta.get("updated", "")
            key = hashlib.sha1(f"{rel}|{stamp}".encode("utf-8")).hexdigest()[:20]
            cached = root / THUMB_CACHE / doc_id / f"{key}.w{width}.webp"
            made = cached.is_file() or await anyio.to_thread.run_sync(
                self.thumbnailer, path, cached, width, limiter=self.limiter
            )
            cache = cache or (RAW_CACHE if _is_version(doc_id) else CURRENT_CACHE)
            if made:
                return FileResponse(
                    cached,
                    media_type="image/webp",
                    headers={"Cache-Control": cache},
                )
            if path.stat().st_size > THUMB_FALLBACK_MAX_BYTES:
                return Response(
                    _TOO_BIG_SVG,
                    media_type="image/svg+xml",
                    headers={"Cache-Control": cache},
                )
        return fallback()


def _item_or_404(catalog: Catalog, key: str) -> dict[str, Any]:
    try:
        return catalog.item(key)
    except (KeyError, ValueError, OSError):
        raise HTTPException(404, "no such item")


def _is_version(doc_id: str) -> bool:
    try:
        return split_version(doc_id)[1] is not None
    except ValueError:
        return False


def doctype_guard(html: bytes) -> bytes:
    """``html`` as a standards-mode page: the doctype, charset and viewport it lacks, first.

    A page that already starts with a doctype (after a BOM, blanks or comments) is returned
    as it is. Prepending is valid html: the parser takes a doctype before ``<html>``, and
    ``<meta>`` before ``<html>`` goes into the head it opens.
    """
    if _DOCTYPE_RE.match(html):
        return html
    head = html[:HTML_HEAD_BYTES].lower()
    missing = [DOCTYPE]
    if b"charset" not in head:
        missing.append(CHARSET_META)
    if b'name="viewport"' not in head and b"name=viewport" not in head:
        missing.append(VIEWPORT_META)
    bom = b"\xef\xbb\xbf"
    body = html[len(bom) :] if html.startswith(bom) else html
    return ("\n".join(missing) + "\n").encode("utf-8") + body


_OTHER_SITE_RE = re.compile(r"^\s*(?:https?:)?//", re.I)


def _other_site_link_offsets(text: str) -> list[int]:
    """Where to write ``target`` in each ``<a>``/``<area>`` to another site that names none.

    The offset is just after the tag's name. None when a ``<base target>`` decides it.
    """

    class _Links(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.at, self.base_target = [], False

        def handle_starttag(self, tag, attrs):
            names = {k for k, _ in attrs}
            if tag == "base" and "target" in names:
                self.base_target = True
            elif tag in ("a", "area") and "target" not in names:
                href = dict(attrs).get("href") or ""
                if _OTHER_SITE_RE.match(href):
                    line, col = self.getpos()
                    self.at.append((line, col + 1 + len(tag)))

        handle_startendtag = handle_starttag

    parser = _Links()
    parser.feed(text)
    parser.close()
    if parser.base_target:
        return []
    starts = line_starts(text)
    return [starts[line - 1] + col for line, col in parser.at]


def links_open_apart(html: bytes, *, max_bytes: int = LINK_REWRITE_MAX_BYTES) -> bytes:
    """``html`` with ``target="_blank"`` on each link to another site that names no target.

    A document is shown in a sandboxed frame, where a plain link loads the site *in the
    frame*, and most sites refuse to be framed ("refused to connect"). A new tab always
    works. Links within the document (relative, ``#anchor``) keep loading in the frame, an
    author's own ``target`` is kept, and so is a page whose ``<base target>`` decides. Bytes
    that are not utf-8 pass through unchanged (``surrogateescape``).
    """
    if len(html) > max_bytes or b"//" not in html:
        return html
    text = html.decode("utf-8", "surrogateescape")
    offsets = _other_site_link_offsets(text)
    if not offsets:
        return html
    parts, prev = [], 0
    for at in offsets:
        parts += [text[prev:at], ' target="_blank"']
        prev = at
    parts.append(text[prev:])
    return "".join(parts).encode("utf-8", "surrogateescape")


def _same_with_format(request: Request, fmt: str) -> str:
    """This request's own url, relative (``?...``), with ``format`` set to ``fmt``."""
    from urllib.parse import urlencode

    query = [(k, v) for k, v in request.query_params.multi_items() if k != "format"]
    return "?" + urlencode([("format", fmt), *query])


def serve_html(html: bytes, *, media_relay: bool = True) -> bytes:
    """An html file as it is served: standards mode, links that leave open apart, table
    tools, the PDF button as annals makes it today (:func:`annals.pagepdf.refresh_button`:
    at the end, never over the content), the media seek guard, and the media relay that lets
    the owner's page record what was heard (:mod:`annals.media`; ``media_relay=False`` for a
    page nobody records, a share's, which keeps the guard)."""
    if b"<!--annals-pdf-->" in html:
        html = refresh_button(html.decode("utf-8", "surrogateescape")).encode(
            "utf-8", "surrogateescape"
        )
    html = add_table_tools(links_open_apart(doctype_guard(html)))
    return add_media_relay(html, relay=media_relay)


#: Opens the print dialog once the page (images and fonts included) has loaded; the
#: sandbox's ``allow-modals`` lets a document print itself.
PRINT_ON_LOAD = (
    b"<script>addEventListener('load',function(){setTimeout(print,300)})</script>"
)


def _with_print_on_load(html: bytes) -> bytes:
    """``html`` with :data:`PRINT_ON_LOAD` just before ``</body>`` (else at the end)."""
    at = html.lower().rfind(b"</body")
    at = at if at >= 0 else len(html)
    return html[:at] + PRINT_ON_LOAD + html[at:]


def _html_response(
    path: Path,
    rel: str,
    *,
    cache: str,
    request_etag: str | None = None,
    print_on_load: bool = False,
) -> Response:
    """An html file through :func:`doctype_guard`, under the sandbox policy.

    Carries an ETag from the file's size and mtime, so a revalidation is a 304.
    """
    st = path.stat()
    etag = f'"{st.st_size:x}-{st.st_mtime_ns:x}-{tables_version()}-{media_version()}-{HTML_SERVING_VERSION}"'
    headers = {
        "Cache-Control": cache,
        "ETag": etag,
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": RAW_SANDBOX_CSP,
    }
    if (
        print_on_load
    ):  # a different body under the same url: never cached or revalidated
        headers.pop("ETag")
        headers["Cache-Control"] = "private, no-store"
    elif request_etag and etag in {t.strip() for t in request_etag.split(",")}:
        return Response(status_code=304, headers=headers)
    body = serve_html(path.read_bytes())
    return Response(
        _with_print_on_load(body) if print_on_load else body,
        media_type=media_type_of(rel),
        headers=headers,
    )


def raw_response(
    path: Path, rel: str, *, cache: str = RAW_CACHE, download: bool = False
) -> Response:
    """A file as itself, streamed, with byte ranges, under the sandbox policy (not PDF).

    With ``download`` it carries ``Content-Disposition: attachment`` (named after the file).
    """
    media_type = media_type_of(rel)
    headers = {"Cache-Control": cache, "X-Content-Type-Options": "nosniff"}
    if media_type.split(";")[0] not in NO_SANDBOX_TYPES:
        headers["Content-Security-Policy"] = RAW_SANDBOX_CSP
    if download:
        return FileResponse(
            path,
            media_type=media_type,
            headers=headers,
            filename=Path(rel).name,
            content_disposition_type="attachment",
        )
    return FileResponse(path, media_type=media_type, headers=headers)


def page_html(
    *, base: str = DFLT_BASE_PATH, api: str | None = None, title: str = APP_NAME
) -> str:
    """The page shell: where the page lives (``base``) and where its API is (``api``).

    A host that serves the API under another prefix (enlace: ``/api/annals``) writes this
    once as its frontend: ``annals page-shell --api /api/annals > frontend/index.html``.
    The shell only names the two paths and loads the assets from the API, so the page
    itself upgrades with the package, never with the shell. The shell holds the page's
    content policy (:data:`PAGE_CSP`). What a page cannot say of itself is the host's to
    send, as :func:`mk_app` does with :data:`SHELL_HEADERS`: never stored, framed only by
    its own origin.
    """
    base = "/" + base.strip("/")
    api = "/" + (api or base + "/api").strip("/")
    shell = (UI_DIR / "index.html").read_text(encoding="utf-8")
    return (
        shell.replace("{{BASE}}", base)
        .replace("{{API}}", api)
        .replace("{{TITLE}}", title)
        .replace("{{CSP}}", PAGE_CSP)
    )


def _wants_html(request: Request) -> bool:
    return request.method == "GET" and "text/html" in request.headers.get("accept", "")


#: the routes that write only records about reading (what a reader opened, heard, chose, what a
#: page sent back): no
#: source changes, so the catalog's listings stay (a page view records an open)
_READER_RECORD_PATH = re.compile(
    r"^/(?:(?:opened|listening|prefs)(?:/[^/]+)?|docs/[^/]+/answers)$"
)


class _RefreshAfterWrites:
    """Pure ASGI: after any request that is not a read, the catalog lists afresh (so a write,
    done or failed half way, shows in the very next search). A write to a reader's own
    records (:data:`_READER_RECORD_PATH`) changes no source and keeps the listings."""

    def __init__(self, app, *, catalog) -> None:
        self.app, self.catalog = app, catalog

    async def __call__(self, scope, receive, send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] in ("GET", "HEAD", "OPTIONS")
            or _READER_RECORD_PATH.match(_route_path(scope))
        ):
            return await self.app(scope, receive, send)

        async def refreshing(message) -> None:
            if message["type"] == "http.response.start":
                self.catalog.refresh()  # before the answer goes out: nothing can search ahead of it
            await send(message)

        try:
            await self.app(scope, receive, refreshing)
        finally:
            self.catalog.refresh()


class _ByReader:
    """Pure ASGI middleware: a reader ``admits`` accepts is served by the app, others by ``others``.

    Routing by reader before anything else runs means a route cannot forget the check:
    the two apps differ only in what they are built over.
    """

    def __init__(self, app, *, others, admits: Callable[[Request], bool]):
        self.app, self.others, self.admits = app, others, admits

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not self._admits(Request(scope)):
            await self.others(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _admits(self, request: Request) -> bool:
        try:
            return bool(self.admits(request))
        except (
            Exception
        ):  # a host's reader or predicate failing: fail closed, not a 500
            return False


class _RoomGate:
    """Pure ASGI middleware: answer only ``GET`` on the ``allowed`` route paths.

    The route is found the way the router finds it (``route.matches``), so a mount prefix
    is handled exactly as routing handles it; an unknown path or route is a 404 and any
    other method a 405, before the app sees the request.
    """

    def __init__(self, app, *, routes, allowed: frozenset[str]):
        self.app, self.routes, self.allowed = app, routes, allowed

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            refused = self._refusal(scope)
            if refused:
                status, detail = refused
                await JSONResponse({"detail": detail}, status_code=status)(
                    scope, receive, send
                )
                return
        await self.app(scope, receive, send)

    def _refusal(self, scope) -> tuple[int, str] | None:
        if scope.get("method") not in ("GET", "HEAD"):
            return 405, "this room is read only"
        for route in self.routes:
            match, _ = route.matches(scope)
            if match == Match.FULL:
                return None if route.path in self.allowed else (404, "Not Found")
        return 404, "Not Found"


def _token_of(scope) -> tuple[str | None, bool]:
    """The read token a request carries, and whether its credentials are ambiguous.

    Ambiguous: several ``Authorization`` headers, or one that names the bearer scheme or holds
    a token-looking value without being exactly ``Bearer annt_...``. A host lets a request past
    its login on a looser reading than this one; such a request must be refused here, never
    passed on to what the login guards.

    >>> h = lambda *v: {"headers": [(b"authorization", x.encode()) for x in v]}
    >>> _token_of(h("Bearer annt_x.y")), _token_of(h()), _token_of(h("Basic abc"))
    (('annt_x.y', False), (None, False), (None, False))
    >>> _token_of(h("Basic x", "Bearer annt_x.y"))[1], _token_of(h("Bearer:annt_x.y"))[1]
    (True, True)
    """
    from annals.tokens import PREFIX, bearer_of

    values = [
        v.decode("latin-1")
        for k, v in scope.get("headers", ())
        if k.lower() == b"authorization"
    ]
    if not values:
        return None, False
    looks = [
        v for v in values if v.lower().lstrip().startswith("bearer") or PREFIX in v
    ]
    if len(values) > 1:
        return None, bool(looks)
    token = bearer_of(values[0])
    return token, token is None and bool(looks)


def _route_path(scope) -> str:
    """The request's path below where its app is mounted (``root_path``), as routing sees it.

    >>> _route_path({"path": "/api/annals/groups/g", "root_path": "/api/annals"})
    '/groups/g'
    >>> _route_path({"path": "/annals/api/health", "root_path": ""})
    '/annals/api/health'
    """
    path, root = scope["path"], scope.get("root_path", "")
    if root and path.startswith(root) and path[len(root) : len(root) + 1] in ("/", ""):
        return path[len(root) :]
    return path


class _BearerGate:
    """Pure ASGI middleware: a request with a read token (``Authorization: Bearer annt_...``)
    is answered by a read-only API over the token's group and nothing else.

    A token that does not check out is a 401 and never falls through to the login: whoever
    sends one is not the owner. A token reaches only ``GET`` on ``{base}/api`` routes in
    :data:`TOKEN_ROUTES`; everything else is a 403 (a page, a share, any other method). The
    scoped API of a group is built once and reads its group and tags on every request.

    What a token may not reach (tagged ``private`` or ``noindex``) is judged, as a share
    judges it, by every place the owner's tags may be: the tag file under the data root,
    read through the target (so over ssh too) at most once per ``tags_ttl_s`` seconds, and
    ``tags`` (the API's own store; by default that file, read here). A tag file that cannot
    be read withholds every document until it can: a token is refused, never let through.
    """

    def __init__(
        self,
        app,
        *,
        store: DocStore,
        api_prefix: str,
        tags,
        title: str,
        tags_ttl_s: float = DFLT_TAGS_TTL_S,
    ):
        """Judge tokens for the API at ``api_prefix`` of the route path (``""``: the app is the API)."""
        from annals.tokens import ReadTokens

        self.app, self.store, self.title = app, store, title
        self.api_prefix = api_prefix
        self.tokens = ReadTokens(store)
        self.tags = tags if tags is not None else default_tags(store)
        self._tag_file = tags_reader(store.target, ttl_s=tags_ttl_s)
        self._said = (
            SaidLately()
        )  # the tag file's read errors, each logged once a while
        self._apis: dict[str, FastAPI] = {}

    def _withheld(self, meta: dict[str, Any]) -> bool:
        """Whether the owner's tags, or the publisher's, keep ``meta`` from a token."""
        from annals.records import is_withheld

        try:
            owners = (self._tag_file(), self.tags)
        except ValueError as e:
            # by type, not text: ssh's stderr varies between attempts (#228)
            cause = getattr(e, "kind", None) or str(e)
            if self._said.due(cause):  # once per cause, not once per document
                logging.getLogger(__name__).warning("read tokens reach nothing: %s", e)
            return True
        return any(is_withheld(meta, o) for o in owners)

    def _api_for(self, gid: str) -> FastAPI:
        from annals.store import GroupScopedStore

        if gid not in self._apis:
            scoped = GroupScopedStore(self.store, gid, withheld=self._withheld)
            self._apis[gid] = _mk_room(
                scoped,
                thumbnailer=None,
                tags=self.tags,
                search=scan_search,
                title=self.title,
                allowed=TOKEN_ROUTES,
            )
        return self._apis[gid]

    async def __call__(self, scope, receive, send):
        from annals.tokens import bearer_of

        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        token, ambiguous = _token_of(scope)
        if ambiguous:  # something that looks like a token but is not one plain token: never the owner
            await JSONResponse({"detail": TOKEN_REFUSED}, 401)(scope, receive, send)
            return
        if token is None:
            await self.app(scope, receive, send)
            return
        record = await anyio.to_thread.run_sync(self.tokens.verify, token)
        path = _route_path(scope)  # below where this app is mounted, if it is
        if record is None:
            refusal = JSONResponse({"detail": TOKEN_REFUSED}, 401)
        elif not path.startswith(self.api_prefix + "/"):
            refusal = JSONResponse({"detail": "a read token reaches the API only"}, 403)
        else:
            refusal = None
        if refusal is not None:
            await refusal(scope, receive, send)
            return
        inner = {
            **scope,
            "path": path[len(self.api_prefix) :],
            "root_path": scope.get("root_path", "") + self.api_prefix,
        }
        inner.setdefault("state", {})["annals_user"] = f"token:{record['id']}"
        await self._api_for(record["group"])(inner, receive, send)


def mk_token_api(
    *,
    data_dir: Path | str | None = None,
    store: DocStore | None = None,
    tags: MutableMapping[str, list[str]] | None = None,
    title: str = APP_NAME,
) -> FastAPI:
    """An API that answers read tokens and nothing else, rooted at ``/``: safe to serve in public.

    A request with a valid read token (``Authorization: Bearer annt_...``) is answered by a
    read-only API over the token's group (:data:`TOKEN_ROUTES`, ``GET`` only); a bad token is
    a 401 saying so; a request with no token is a 401 too, so nothing of the owner's API is
    ever reached through it. For a host whose login a machine cannot pass: serve this as its
    own public app beside the owner's, and point ``api_url`` (``ANNALS_API``) at it.
    """
    store = store or DocStore(Path(data_dir) if data_dir else default_data_dir())
    nothing = FastAPI(title=title, docs_url=None, redoc_url=None, openapi_url=None)

    @nothing.api_route(
        "/{rest:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"]
    )
    def _no_token(rest: str) -> JSONResponse:
        return JSONResponse(
            {"detail": "a read token is needed (Authorization: Bearer annt_...)"}, 401
        )

    nothing.add_middleware(
        _BearerGate, store=store, api_prefix="", tags=tags, title=title
    )
    return _no_store_by_default(nothing)


class _AuthGate:
    """Pure ASGI middleware: ask the authorizer, deny like enlace_auth does.

    Paths under a ``public`` prefix (the share server) pass ungated: their own token is
    their gate.
    """

    def __init__(self, app, authorizer: Authorizer, public: tuple[str, ...] = ()):
        self.app = app
        self.authorizer = authorizer
        self.public = tuple(p.rstrip("/") + "/" for p in public)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith(self.public):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        # authorizers may block on the network: keep them off the event loop
        who = await anyio.to_thread.run_sync(self.authorizer, request)
        if who is None:
            await self._deny(request)(scope, receive, send)
            return
        scope.setdefault("state", {})["annals_user"] = who
        await self.app(scope, receive, send)

    def _deny(self, request: Request):
        login_url = getattr(self.authorizer, "login_url", None)
        if login_url and _wants_html(request):
            nxt = request.url.path + (
                f"?{request.url.query}" if request.url.query else ""
            )
            return RedirectResponse(
                f"{login_url}?login_required=1&next={quote(nxt, safe='')}",
                status_code=303,
            )
        default = (
            f'Basic realm="{APP_NAME}"'
            if login_url is None and self.authorizer is not no_auth
            else None
        )
        challenge = getattr(self.authorizer, "challenge", default)
        headers = {"WWW-Authenticate": challenge} if challenge else {}
        return JSONResponse(
            {"detail": "Not authenticated", "auth": "user"},
            status_code=401,
            headers=headers,
        )


def mk_app(
    *,
    data_dir: Path | str | None = None,
    store: DocStore | None = None,
    authorizer: Authorizer | None = None,
    base_path: str = DFLT_BASE_PATH,
    sources: Mapping[str, Source | Path | str] | None = None,
    tags: MutableMapping[str, list[str]] | None = None,
    search: SearchStrategy | None = None,
    overviews: bool | Iterable[str] | Callable[[str], bool] | str | None = None,
    listening: listen_log.ForReader | bool | None = True,
    highlights: hl_log.ForReader | bool | None = True,
    prefs: prefs_log.ForReader | bool | None = True,
    opened: opened_log.ForReader | bool | None = True,
    answers: answers_log.ForDocument | bool | None = True,
    title: str = APP_NAME,
    links: Sequence[Mapping[str, str]] | None = None,
    notify: feedback_notice.Notify | bool | None = None,
) -> FastAPI:
    """The standalone server: page + API under ``base_path``, behind ``authorizer``.

    Every argument has a working default (the local data dir; auth from the environment,
    which is none on a bare machine, so bind to localhost). ``sources``, ``tags`` and
    ``search`` are :func:`mk_api`'s, and so are ``overviews``, ``listening``, ``highlights``, ``prefs``, ``opened``, ``answers``, ``links`` (the owner's other pages) and ``notify`` (a notice of new feedback comments); ``overviews`` defaults to
    ``ANNALS_OVERVIEWS`` (unset: off; ``*``: every reader; else the readers offered them,
    separated by commas), so a server started from a factory can turn them on. Share links are served, ungated, at ``{base_path}/shared/<token>/``
    (:func:`annals.share_api.mk_share_api`).

    On a data root that is not on this machine (ssh), the tags set on the page live in this
    process only (:func:`annals.catalog.default_tags`): the read-token gate also reads the
    tag file through the target, so a document the owner tags private on the page is
    withheld here at once, but not by another worker or after a restart. :func:`serve` runs
    one worker. Either store saying private withholds a document, so removing ``private``
    on the page while the file still has it keeps tokens refused (fails safe) (#228).
    """
    from annals.share_api import mk_share_api

    store = store or DocStore(Path(data_dir) if data_dir else default_data_dir())
    authorizer = authorizer or authorizer_from_env()
    if tags is None:  # one tag store for the owner's page and the read-token gate
        tags = default_tags(store)
    if overviews is None:
        overviews = os.environ.get(overview.ENV_OVERVIEWS, "")
    base = "/" + base_path.strip("/")
    app = FastAPI(title=title, docs_url=None, redoc_url=None, openapi_url=None)
    shell = page_html(base=base, title=title)

    @app.get(base + "/", response_class=HTMLResponse, include_in_schema=False)
    @app.get(base + "/d/{doc_id}", response_class=HTMLResponse, include_in_schema=False)
    @app.get(base + "/g/{gid}", response_class=HTMLResponse, include_in_schema=False)
    @app.get(base + "/trash", response_class=HTMLResponse, include_in_schema=False)
    @app.get(base + "/shares", response_class=HTMLResponse, include_in_schema=False)
    @app.get(base + "/audio", response_class=HTMLResponse, include_in_schema=False)
    @app.get(base + "/highlights", response_class=HTMLResponse, include_in_schema=False)
    @app.get(base + "/settings", response_class=HTMLResponse, include_in_schema=False)
    @app.get(base + "/all", response_class=HTMLResponse, include_in_schema=False)
    @app.get(base + "/s/{source}", response_class=HTMLResponse, include_in_schema=False)
    @app.get(
        base + "/i/{key:path}", response_class=HTMLResponse, include_in_schema=False
    )
    def page(
        doc_id: str = "", gid: str = "", source: str = "", key: str = ""
    ) -> HTMLResponse:
        return HTMLResponse(shell, headers=SHELL_HEADERS)

    @app.get("/", include_in_schema=False)
    @app.get(base, include_in_schema=False)
    def root_redirect() -> RedirectResponse:
        return RedirectResponse(base + "/", status_code=307)

    shared = base + "/shared"
    owner_api = mk_api(
        store=store,
        sources=sources,
        tags=tags,
        search=search,
        share_base_url=shared,
        title=title,
        overviews=overviews,
        listening=listening,
        highlights=highlights,
        prefs=prefs,
        opened=opened,
        answers=answers,
        links=links,
        notify=notify,
    )
    app.mount(base + "/api", owner_api)
    app.mount(shared, mk_share_api(shares=owner_api.state.shares, title=title))
    app.state.store = store
    app.state.base_path = base
    app.add_middleware(
        _AuthGate, authorizer=authorizer, public=(shared,)
    )  # pure ASGI, never BaseHTTPMiddleware
    # outermost: a read token is judged before the login is asked
    app.add_middleware(
        _BearerGate, store=store, api_prefix=base + "/api", tags=tags, title=title
    )
    return _no_store_by_default(app)


def _meta_or_404(
    store: DocStore, doc_id: str, *, settle: bool = True
) -> dict[str, Any]:
    try:
        return store.meta(doc_id, settle=settle)
    except (KeyError, ValueError):
        raise HTTPException(404, "no such document")


def _is_loopback(host: str) -> bool:
    """True for ``localhost`` and any loopback address (``127.0.0.1``, ``::1``)."""
    if host.lower() == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]").partition("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def serve(
    *,
    host: str = "127.0.0.1",
    port: int = DFLT_SERVE_PORT,
    data_dir: str | None = None,
    base_path: str = DFLT_BASE_PATH,
    allow_open: bool = False,
    overviews: str | None = None,
) -> None:
    """Run the standalone server with uvicorn (needs the ``annals[server]`` extra).

    ``overviews`` turns spoken overviews on, as ``ANNALS_OVERVIEWS`` does (which it overrides;
    unset, that variable decides, and unset it is off): ``*`` for every reader the login lets
    in, or reader names separated by commas as the login names them. It spends money, so a
    server with no login refuses it unless it is on this machine only (bound to loopback, no
    ``allow_open``): there everyone who reaches the page is the owner.

    Refuses (``ValueError``) a non-loopback ``host`` while no auth is configured in the
    environment, because everyone reaching the port would be the owner. ``allow_open=True``
    is the explicit override, for a host that does its own gating in front.
    """
    import uvicorn

    authorizer = authorizer_from_env()
    if (
        isinstance(authorizer, TrustedHeader)
        and not _is_loopback(host)
        and not allow_open
    ):
        raise ValueError(
            f"refused: host {host!r} is reachable beyond this machine and readers are named by "
            f"the {authorizer.header!r} header, which anyone reaching the port could send. Bind "
            "to 127.0.0.1 behind the gateway that sets it, or pass allow_open=True (--allow-open)."
        )
    if authorizer is no_auth and not _is_loopback(host) and not allow_open:
        raise ValueError(
            f"refused: host {host!r} is reachable beyond this machine and no auth is configured, "
            "so anyone who can reach the port would read every document. Set ANNALS_WHOAMI_URL + "
            "ANNALS_ALLOWED_USERS or ANNALS_BASIC_USER + ANNALS_BASIC_PASSWORD, bind to 127.0.0.1, "
            "or pass allow_open=True (--allow-open) if something in front of it does the gating."
        )
    spoken = overview.ENV_OVERVIEWS
    asked = overviews if overviews is not None else os.environ.get(spoken, "")
    if asked and authorizer is no_auth and (allow_open or not _is_loopback(host)):
        raise ValueError(
            f"refused: spoken overviews spend money and this server has no login, so anyone who "
            f"reaches {host!r} could queue them. Set a login (ANNALS_WHOAMI_URL + "
            f"ANNALS_ALLOWED_USERS or ANNALS_BASIC_USER + ANNALS_BASIC_PASSWORD), or serve on "
            f"127.0.0.1 without allow_open."
        )
    if asked and asked != "*" and authorizer is no_auth:
        raise ValueError(
            "overviews for named readers need a login that names them; with no login every "
            "reader is the owner, so use '*' (this machine only) or set a login"
        )
    app = mk_app(
        data_dir=data_dir or os.environ.get(ENV_DATA_DIR),
        base_path=base_path,
        authorizer=authorizer,
        overviews=overviews,
    )
    uvicorn.run(app, host=host, port=port, log_level="info")
