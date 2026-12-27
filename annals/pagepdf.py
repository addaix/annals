"""Every published html page carries its own Download PDF button, and the PDF beside it.

A page is often read without the annals page around it: opened full page, its raw url
mailed on, or shared. So at publish time the stored html itself gets a "Download this page
as PDF" link, pointing at ``<stem>.pdf`` in the same document. It is a line of its own at
the end of the page, in the page's flow, so it never covers anything (it floated at the top
right until 2026-12-03, over the page's title and an audio player's controls). It is hidden
when printing, and it takes itself out inside a frame: in annals the page sits in one, and
annals offers the PDF in its own More menu. Serving a page runs :func:`refresh_button`, so a
page stored with an older button gets this one. What is added:

1. **The page opts out** (``data-annals-pdf="off"`` on ``<html>`` or ``<body>``, or
   ``annals publish --no-pdf``): nothing is added.
2. **The page has its own button** (any element with ``data-annals-pdf``): nothing is
   added; it already says where its PDF is.
3. **The page declares its PDF** (``<link rel="alternate" type="application/pdf"
   href="...">``): the button points there, and nothing is printed.
4. **The document already holds** ``<stem>.pdf`` beside the page: the button points at it.
5. **Otherwise the page is printed** to ``<stem>.pdf`` by ``pdf_renderer`` (default
   :func:`print_with_chromium`, pdfdol's headless Chromium, in the ``pdf`` extra). When it
   cannot print (no Chromium, a page that will not load in time), the button calls the
   browser's own print dialog instead, so it is never missing.

What this adds is one block wrapped in ``<!--annals-pdf-->`` markers (pure ASCII, so it
suits a page in any charset), so publishing a page that already went through here (a new
version through ``--replace``) swaps the old button for a new one and prints the new page
again. The page's bytes are otherwise kept as they were, whatever their encoding.
"""

import html as _html
import logging
import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, urlsplit

log: logging.Logger = logging.getLogger(__name__)

#: ``path of a staged html page -> PDF bytes``; raises when it cannot print
PdfRenderer = Callable[[Path], bytes]
#: the longest a page may take to print, in seconds, before the button prints instead
DFLT_PRINT_TIMEOUT_S = 60

_OPEN, _CLOSE = "<!--annals-pdf-->", "<!--/annals-pdf-->"
#: what holds text that only looks like markup: a tag found there is not a tag
_OPAQUE_RE = re.compile(
    r"<(script|style|textarea|template)\b.*?</\1\s*>|<!--.*?-->", re.I | re.S
)
#: the rest of a tag after its name; quoted attribute values may hold ``>``
_TAG_REST = r"""(?:[^>"']|"[^"]*"|'[^']*')*>"""
_LINK_RE = re.compile(r"<link\b" + _TAG_REST, re.I)
_OPT_OUT_RE = re.compile(
    r"<(?:html|body)\b[^>]*\bdata-annals-pdf\s*=\s*[\"']?off\b", re.I
)
_OWN_BUTTON_RE = re.compile(r"<[a-z][^>]*\sdata-annals-pdf(?=[\s=/>])", re.I)
_ATTR_RE = re.compile(r"""([a-zA-Z-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))""")
_LAZY_RE = re.compile(r"""\sloading\s*=\s*["']?lazy["']?""", re.I)
_INJECTED_HREF_RE = re.compile(r'<a id="annals-pdf"[^>]*\shref="([^"]*)"')
_BODY_END_RE = re.compile(r"</body\s*>", re.I)
_HTML_END_RE = re.compile(r"</html\s*>", re.I)

#: The footer and its link carry their own look (``all:initial``, their own colours), so they
#: read the same on any page: dark or light, any font, a flex or grid body.
_STYLE = (
    "#annals-pdf-foot{all:initial;display:block!important;box-sizing:border-box;width:100%;"
    "flex:none;align-self:stretch;grid-column:1/-1;order:2147483647;margin:48px 0 0;"
    "padding:16px 16px calc(16px + env(safe-area-inset-bottom));text-align:center;"
    "border-top:1px solid rgb(128 128 128/.35)}"
    "#annals-pdf{all:initial;display:inline-flex;align-items:center;gap:8px;min-height:40px;"
    "padding:0 14px;border-radius:8px;cursor:pointer;"
    "font:500 14px/1 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;color:#1d1d1b;"
    "background:#fff;border:1px solid rgb(0 0 0/.18);box-shadow:0 0 0 1px rgb(255 255 255/.25)}"
    "#annals-pdf svg{width:16px;height:16px;flex:none}"
    "#annals-pdf:focus-visible{outline:2px solid #2f5d8a;outline-offset:2px}"
    "@media (pointer:coarse){#annals-pdf{min-height:44px}}"
    "@media print{#annals-pdf-foot{display:none!important}}"
)
#: Lucide's "file-down" (ISC licence, https://lucide.dev)
_ICON = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7z"/>'
    '<path d="M14 2v4a2 2 0 0 0 2 2h4M12 18v-6M9 15l3 3 3-3"/></svg>'
)
LABEL = "Download this page as PDF"
PRINT_LABEL = "Print or save as PDF"
#: inside a frame (annals' page) the footer goes: annals has the PDF in its More menu
#: (in a function of its own: a page's globals, ``f`` or any other, are left alone)
_NOT_FRAMED = (
    "<script>(function(){if(self!==top){var f=document.getElementById('annals-pdf-foot');"
    "if(f)f.remove()}})()</script>"
)


def _attrs(tag: str) -> dict[str, str]:
    return {
        m.group(1).lower(): next(g for g in m.groups()[1:] if g is not None)
        for m in _ATTR_RE.finditer(tag)
    }


def _masked(page: str) -> str:
    """``page`` with scripts, styles and comments blanked, every offset kept."""
    return _OPAQUE_RE.sub(lambda m: " " * len(m.group(0)), page)


def strip_button(page: str) -> str:
    """``page`` without what :func:`add_button` put in it.

    >>> strip_button(add_button("<body><p>x</p></body>", "x.pdf"))
    '<body><p>x</p></body>'
    """
    out, pos = [], 0
    while (i := page.find(_OPEN, pos)) != -1:
        j = page.find(_CLOSE, i + len(_OPEN))
        if j == -1:  # no closing marker after this one: none after a later one either
            break
        out.append(page[pos:i])
        pos = j + len(_CLOSE)
    out.append(page[pos:])
    return "".join(out)


def button_href(page: str) -> str | None:
    """Where the button annals put in ``page`` points (``None``: none, or a print button).

    >>> button_href(add_button("<p>x</p>", "x.pdf"))
    'x.pdf'
    """
    m = _INJECTED_HREF_RE.search(page)
    return _html.unescape(m.group(1)) if m else None


def declared_pdf(page: str) -> str | None:
    """The href of the page's own ``<link rel="alternate" type="application/pdf">``.

    A link annals added itself does not count: that is not the page declaring one.

    >>> declared_pdf('<link rel="alternate" type="application/pdf" href="guide.pdf">')
    'guide.pdf'
    >>> declared_pdf('<link rel="stylesheet" href="a.css">') is None
    True
    """
    for m in _LINK_RE.finditer(_masked(strip_button(page))):
        a = _attrs(m.group(0))
        rels = a.get("rel", "").lower().split()
        if "alternate" in rels and a.get("type", "").lower() == "application/pdf":
            href = _html.unescape(a["href"]) if a.get("href") else None
            return href if href and _safe_href(href) else None
    return None


def _safe_href(href: str) -> bool:
    """A link a page may declare for its PDF: relative, or http(s); never ``javascript:``.

    >>> [_safe_href(h) for h in ("g.pdf", "https://x.org/g.pdf", "javascript:alert(1)")]
    [True, True, False]
    """
    return urlsplit(href.strip()).scheme.lower() in ("", "http", "https")


def wants_button(page: str) -> bool:
    """False when the page opts out, or already has a PDF button of its own.

    >>> wants_button("<p>plain</p>")
    True
    >>> wants_button('<body data-annals-pdf="off"><p>x</p></body>')
    False
    >>> wants_button('<a href="g.pdf" data-annals-pdf>PDF</a>')
    False
    >>> wants_button('<script>"<a data-annals-pdf>"</script><p data-annals-pdf-note=1>')
    True
    """
    page = _masked(strip_button(page))
    return not (_OPT_OUT_RE.search(page) or _OWN_BUTTON_RE.search(page))


def _insertion_point(page: str) -> int:
    """Right before the last ``</body>``; else before the last ``</html>``; else the end."""
    masked = _masked(page)
    for pattern in (_BODY_END_RE, _HTML_END_RE):
        if ends := list(pattern.finditer(masked)):
            return ends[-1].start()
    return len(page)


def add_button(page: str, href: str | None) -> str:
    """``page`` with a Download PDF link to ``href`` (or a print button when ``None``).

    One block goes at the end of the body (right before ``</body>``, else ``</html>``,
    else the end of the page): a ``<link rel="alternate">`` declaring the PDF, so readers
    and agents find it, its style, the footer holding the link, and the line that takes
    the footer out inside a frame. Any button added earlier is replaced. ``href`` is used
    as given (quote a file name first: :func:`attach_pdf` does).

    >>> page = "<!doctype html><html><head></head><body><p>x</p></body></html>"
    >>> out = add_button(page, "x.pdf")
    >>> 'href="x.pdf"' in out and 'type="application/pdf"' in out
    True
    >>> out.startswith("<!doctype html>") and out.endswith("</body></html>")
    True
    >>> "window.print()" in add_button("<p>x</p>", None)
    True
    """
    page = strip_button(page)
    style = f"<style>{_STYLE}</style>"
    if href:
        h = _html.escape(href, quote=True)
        parts = (
            f'<link rel="alternate" type="application/pdf" href="{h}">',
            style,
            f'<div id="annals-pdf-foot"><a id="annals-pdf" data-annals-pdf="auto" href="{h}" '
            f'download target="_blank" rel="noopener">{_ICON}{LABEL}</a></div>',
            _NOT_FRAMED,
        )
    else:
        parts = (
            style,
            '<div id="annals-pdf-foot"><button id="annals-pdf" data-annals-pdf="print" '
            f'type="button" onclick="window.print()">{_ICON}{PRINT_LABEL}</button></div>',
            _NOT_FRAMED,
        )
    at = _insertion_point(page)
    return page[:at] + _OPEN + "".join(parts) + _CLOSE + page[at:]


def refresh_button(page: str) -> str:
    """``page`` with the button annals added (if any) as :func:`add_button` makes it now.

    Pages keep the button they were published with, so serving them runs this: a page
    stored with an older button (one floating over the content) is served with today's.

    >>> old = '<body><!--annals-pdf--><a id="annals-pdf" href="g.pdf">PDF</a><!--/annals-pdf--><p>x</p></body>'
    >>> new = refresh_button(old)
    >>> new.startswith("<body><p>x</p><!--annals-pdf-->") and button_href(new)
    'g.pdf'
    >>> refresh_button(new) == new and refresh_button("<p>none</p>") == "<p>none</p>"
    True
    """
    if not _has_block(page) or not wants_button(page):
        return page
    return add_button(page, button_href(page))


def _has_block(page: str) -> bool:
    """Whether ``page`` holds a block annals added: its markers in the markup itself, not
    text in a script, a style or a comment that merely mentions them.

    >>> _has_block('<script>var s = "<!--annals-pdf-->x<!--/annals-pdf-->";</script>')
    False
    """
    if _OPEN not in page:
        return False
    probe = page.replace(_OPEN, "\x00open\x00")
    return "\x00open\x00" in _masked(probe)


#: run in a child process, so a hung page can be killed and an asyncio caller is no obstacle
_PRINT_SCRIPT = (
    "import sys\n"
    "from pdfdol.chromium import html_to_pdf_w_chromium\n"
    "html_to_pdf_w_chromium(sys.argv[1], sys.argv[2], media='print',"
    " on_overlap='ignore', wait_until='load')\n"
)


def print_with_chromium(page: Path, *, timeout: float = DFLT_PRINT_TIMEOUT_S) -> bytes:
    """Print an html file to PDF with headless Chromium (pdfdol), with its print css.

    Needs the ``pdf`` extra and ``playwright install chromium``. It runs in a child
    process, killed (with its browser) after ``timeout`` seconds. Images marked
    ``loading="lazy"`` would print blank, so the page is printed from a copy without
    that attribute, beside it so its relative files still load.
    """
    from annals.requirements import check_requirements

    check_requirements("pdfdol", "playwright", what="Printing an html page to PDF")
    copy = page.with_name(f".annals-print-{page.name}")
    out = copy.with_suffix(".pdf")
    raw = page.read_bytes().decode("utf-8", "surrogateescape")
    copy.write_bytes(_LAZY_RE.sub("", raw).encode("utf-8", "surrogateescape"))
    try:
        proc = subprocess.Popen(
            [sys.executable, "-c", _PRINT_SCRIPT, str(copy), str(out)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            start_new_session=True,  # its own process group: the browser dies with it
        )
        try:
            _, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if hasattr(os, "killpg"):  # POSIX: the whole group, browser included
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.communicate()
            raise TimeoutError(f"printing took more than {timeout:g}s") from None
        if proc.returncode or not out.is_file():
            lines = err.decode(errors="replace").strip().splitlines()
            raise RuntimeError(lines[-1] if lines else f"exit {proc.returncode}")
        return out.read_bytes()
    finally:
        copy.unlink(missing_ok=True)
        out.unlink(missing_ok=True)


#: what :func:`attach_pdf` prints with when not told; read at call time, so a test or an
#: embedding app can swap it once
DFLT_PDF_RENDERER: PdfRenderer | None = print_with_chromium
#: "the default renderer", told apart from ``None`` (never print)
DFLT = "default"


def attach_pdf(
    root: Path,
    main: str,
    files: list[str],
    *,
    pdf_renderer: PdfRenderer | None | str = DFLT,
) -> tuple[list[str], str | None]:
    """Give the staged html page ``root/main`` its PDF button (and its PDF).

    Returns ``(files, pdf)``: ``files`` (relative to ``root``) gains ``<stem>.pdf`` when it
    is printed here, and ``pdf`` is where the page's PDF is (a file of the document, or
    the url the page declared), ``None`` when there is none. ``pdf_renderer`` defaults to
    :data:`DFLT_PDF_RENDERER`; ``None`` never prints: the button links to a PDF the
    document or the page already has, else opens the print dialog. A renderer that fails
    is logged and treated the same way; publishing never fails for want of a PDF.
    """
    if pdf_renderer == DFLT:
        pdf_renderer = DFLT_PDF_RENDERER
    path = root / main
    page = path.read_bytes().decode("utf-8", "surrogateescape")
    if not wants_button(page):
        return files, None
    pdf_rel = str(Path(main).with_suffix(".pdf"))
    pdf = href = declared_pdf(page)
    if pdf is None:
        pdf = next((f for f in files if f.lower() == pdf_rel.lower()), None)
    if pdf is None and pdf_renderer is not None:
        clean = strip_button(page)
        if clean != page:  # print the page itself, not its old button
            path.write_bytes(clean.encode("utf-8", "surrogateescape"))
        try:
            (root / pdf_rel).write_bytes(pdf_renderer(path))
            files, pdf = sorted({*files, pdf_rel}), pdf_rel
        except Exception as e:  # noqa: BLE001 - any failure falls back to print
            log.warning(
                "annals: no PDF for %s (%s); the button prints instead", main, e
            )
    if href is None and pdf is not None:
        href = quote(Path(pdf).name)
    path.write_bytes(add_button(page, href).encode("utf-8", "surrogateescape"))
    return files, pdf
