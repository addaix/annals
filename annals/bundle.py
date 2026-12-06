"""One html file from a built web app, so it renders in the page's sandbox.

A published html page is shown in a sandboxed frame (:data:`annals.api.RAW_SANDBOX_CSP`): a
module script and a fetch of a sibling file are refused there, so the folder a bundler
(Vite, Rollup, esbuild) writes loads blank. What works is one html file with its styles
inline and its script inline as a *classic* script placed after the root element.
:func:`bundle_html` makes that file from a built folder, and :func:`check_in_sandbox` loads
the result under the same sandbox policy and reports what the browser complained about, so
a page that would render blank is caught before the link is sent.

>>> import tempfile, pathlib
>>> d = pathlib.Path(tempfile.mkdtemp())
>>> _ = (d / "app.js").write_text("document.title = 'hi'")
>>> _ = (d / "app.css").write_text("body { margin: 0 }")
>>> _ = (d / "index.html").write_text(
...     '<html><head><link rel="stylesheet" href="app.css"><link rel="icon" href="x.ico">'
...     '<script defer src="app.js"></script></head><body><div id="root"></div></body></html>')
>>> out = bundle_html(d).html
>>> "<style>body { margin: 0 }</style>" in out and 'src="app.js"' not in out and "icon" not in out
True
>>> out.index('id="root"') < out.index("document.title")
True
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from annals.requirements import check_requirements

#: the entry file of a built folder
DFLT_ENTRY = "index.html"
#: seconds the page gets to run before the console is read
DFLT_SETTLE_S = 1.5

_TAG = re.compile(
    r"<!--.*?-->"  # a comment: left exactly as it is, whatever tags it holds
    r"|<(?P<name>script)\b(?P<attrs>[^>]*)>.*?</script\s*>"
    r"|<(?P<name2>link|meta)\b(?P<attrs2>[^>]*)>",
    re.I | re.S,
)
_ATTR = re.compile(r"""([^\s=/>]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?""")
#: a top-level ES module statement: the script cannot run as a classic one
_ES_MODULE = re.compile(
    r"\bimport\.meta\b"
    r"|(?:^|[;}])[ \t]*(?:import\s*[\w{*'\"]|export\s*(?:default\b|const\b|let\b|var\b|function\b|class\b|async\b|\{|\*))",
    re.M,
)
#: the end of a script or style element, in any case: it must not appear inside inlined code
_CLOSER = re.compile(r"</(script|style)", re.I)


def _escaped(code: str) -> str:
    return _CLOSER.sub(r"<\\/\1", code)


def _free_mark(page: str) -> str:
    """A marker that does not occur in ``page``, to hold an inlined script's place."""
    n = 0
    while (mark := f"\x00annals-script-{n}\x00") in page:
        n += 1
    return mark


_CSS_URL = re.compile(r"url\(\s*['\"]?(?!data:|#|https?:|//)([^)'\"]+)")


class BundleError(ValueError):
    """The folder cannot be made into one sandbox-safe page; the message says why and what to do."""


@dataclass
class Bundle:
    """The one file, and what a person should know about it."""

    html: str
    warnings: list[str] = field(default_factory=list)


def _attrs(raw: str) -> dict[str, str]:
    return {
        m[1].lower(): next((g for g in m.groups()[1:] if g is not None), "")
        for m in _ATTR.finditer(raw)
    }


def _read(folder: Path, ref: str, *, what: str) -> str:
    path = (folder / ref.split("?")[0].split("#")[0].lstrip("/")).resolve()
    if folder.resolve() not in path.parents:
        raise BundleError(f"{what} {ref!r} is outside the folder {folder}")
    try:
        return path.read_text(encoding="utf-8")
    except OSError as e:
        raise BundleError(
            f"{what} {ref!r} is not in {folder}: {e.strerror or e}"
        ) from e


def _is_remote(ref: str) -> bool:
    return bool(re.match(r"^(?:[a-z][a-z0-9+.-]*:|//)", ref, re.I))


def bundle_html(folder: Path | str, *, entry: str = DFLT_ENTRY) -> Bundle:
    """The built ``folder``'s ``entry`` page as ONE html file.

    Local stylesheets become ``<style>``; a local classic script becomes an inline one where it
    stood (the order of the scripts is kept), a ``type=module`` or ``defer`` one an inline
    classic script at the end of ``<body>`` (after the root element, as it would have run),
    with ``</script`` escaped in any case; comments are left alone; icon links and any ``Content-Security-Policy`` meta (it would
    refuse the inline script) are dropped. A script or stylesheet at an ``http(s)`` address
    stays as it is. A script that is an ES module with imports or exports is refused: build
    it as an IIFE (``format: 'iife'``). ``warnings`` list what the page may still miss (a
    stylesheet that points at a sibling file).
    """
    folder = Path(folder)
    page = _read(folder, entry, what="the entry page")
    warnings: list[str] = []
    scripts: list[str] = []
    inlined: list[
        str
    ] = []  # classic scripts, put back after the deferred block is placed
    mark = _free_mark(page)

    def one(m: re.Match) -> str:
        if m["name"] is None and m["name2"] is None:
            return m[0]  # a comment
        name = (m["name"] or m["name2"]).lower()
        attrs = _attrs(m["attrs"] if m["name"] else m["attrs2"])
        if name == "meta":
            csp = attrs.get("http-equiv", "").lower() == "content-security-policy"
            return "" if csp else m[0]
        if name == "link":
            rel, href = attrs.get("rel", "").lower().split(), attrs.get("href", "")
            if "icon" in rel or "apple-touch-icon" in rel or "manifest" in rel:
                return ""
            if "stylesheet" not in rel or not href or _is_remote(href):
                return m[0]
            css = _read(folder, href, what="the stylesheet")
            warnings.extend(
                f"{href}: points at {u.strip()!r}, a file the page will not have"
                for u in _CSS_URL.findall(css)
            )
            return "<style>" + _escaped(css) + "</style>"
        src = attrs.get("src", "")
        if not src or _is_remote(src):
            return m[
                0
            ]  # an inline script, or one at an http(s) address, stays as it is
        code = _read(folder, src, what="the script")
        deferred = attrs.get("type", "").lower() == "module" or "defer" in attrs
        if deferred and _ES_MODULE.search(code):
            raise BundleError(
                f"the script {src!r} is an ES module with imports or exports, which the sandbox "
                "will not load as one file. Build it as an IIFE (Vite: "
                "rollupOptions.output.format = 'iife'; esbuild: --format=iife)."
            )
        if not deferred:
            # a classic script runs where it stood; its code goes in after the deferred
            # block is placed, so a "</body>" in it is never taken for the page's (#158)
            inlined.append(f"<script>{_escaped(code)}</script>")
            return f"{mark}{len(inlined) - 1}{mark}"
        scripts.append(_escaped(code))
        return ""

    out = _TAG.sub(one, page)
    block = "".join(f"<script>{code}</script>" for code in scripts)
    if block:
        # the page's own closer is the last one: an earlier one sits in a comment or a string
        closers = list(re.finditer(r"</body\s*>", out, re.I))
        at = closers[-1].start() if closers else len(out)
        out = out[:at] + block + out[at:]
    out = re.sub(
        re.escape(mark) + r"(\d+)" + re.escape(mark), lambda m: inlined[int(m[1])], out
    )
    return Bundle(out, warnings)


def check_in_sandbox(html: str, *, settle_s: float = DFLT_SETTLE_S) -> list[str]:
    """Load ``html`` as annals serves a raw page (the sandbox policy) and return the browser's
    console errors and uncaught exceptions; an empty list means it ran clean.

    Needs Playwright and a browser (the ``pdf`` extra of annals, then ``playwright install
    chromium``); a missing one is a :class:`annals.requirements.MissingDependency`.
    """
    from annals.api import RAW_SANDBOX_CSP

    check_requirements("playwright", what="Checking a page in the sandbox")
    from playwright.sync_api import sync_playwright

    body = html.encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (the http.server name)
            ok = self.path.split("?")[0] in ("/", "/page.html")
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", RAW_SANDBOX_CSP)
            self.end_headers()
            self.wfile.write(body if ok else b"")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    problems: list[str] = []
    crashed: list[BaseException] = []

    def browse() -> None:
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(args=["--mute-audio"])
                page = browser.new_page()
                page.on("pageerror", lambda e: problems.append(f"error: {e}"))
                page.on(
                    "console",
                    lambda m: (
                        m.type == "error" and problems.append(f"console: {m.text}")
                    ),
                )
                page.goto(f"http://127.0.0.1:{server.server_port}/page.html")
                page.wait_for_timeout(int(settle_s * 1000))
                browser.close()
        except BaseException as e:  # re-raised below, in the caller's thread
            crashed.append(e)

    # Playwright's sync API refuses to run in a thread that has an asyncio loop (a notebook,
    # an async host, a test runner that left one): a thread of its own has none.
    worker = threading.Thread(target=browse)
    try:
        worker.start()
        worker.join()
    finally:
        server.shutdown()
    if crashed:
        raise crashed[0]
    return problems
