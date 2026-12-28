"""Share links: one document (or a group) behind a public, unguessable, revocable link.

A share is a record under the data root, ``shares/<token>.json``, written through the
same :class:`annals.target.Target` as the documents, so ``annals share`` works over ssh
exactly like ``annals publish``. The record is the whole contract; the owner's API, the
page's Share button, the CLI and the public share server (:mod:`annals.share_api`) are
surfaces over it::

    {
     "token": "<22 url-safe chars, 128 random bits>",
     "title": "...", "created": "<iso>",
     "root": {"kind": "doc" | "group", "id": "<id>"},
     "docs": {"<doc id>": ["<file>", ...], ...},   # what the link may reach, and only that
     "expires": "<iso>" | null,
     "password": "scrypt$..." | null,               # a hash; the password is never stored
     "revoked": "<iso>" | null                       # a tombstone: a revoked link is a 404
    }

``docs`` is the scope. Every request of the public server is checked against it, never
against what the link was made from: a file not listed is a 404 even when it sits beside
the shared page, and a page or a link of the shared text that points outside the scope is
removed before the text leaves the server (:func:`filter_refs`), so the recipient sees
neither private ids nor private paths.

A document tagged ``private`` (:data:`PRIVATE_TAG`, by the owner or by its publisher) is
refused unless the share is made with ``allow_private``: a share hands out everything it
reaches, so sharing such a document takes a deliberate step (:class:`PrivateShareError`).

The link itself (the token, the password gate, expiry, revocation) is a
:class:`caplinks.CapabilityLinks` over these records; what is annals' own is the scope
and the filtering. The password is a gate on the link, not an account: anyone who knows
both may read. It is hashed (stdlib ``scrypt`` by default, the ``hasher`` seam takes
argon2), and a correct one earns an HMAC cookie keyed by that hash, so changing the
password or revoking the link ends every open session.
"""

from __future__ import annotations

import json
import copy
import logging
import re
import unicodedata
import threading
import time
from dataclasses import dataclass, field
from collections.abc import Iterator, Mapping, MutableMapping
from html import escape as _escape
from types import MappingProxyType
from html.parser import HTMLParser
from datetime import datetime
from typing import Any, Callable, Iterable
from urllib.parse import quote, unquote

from caplinks import (  # noqa: F401  (ScryptHasher, is_expired, parse_expires: re-exported)
    DFLT_EXPIRES,
    CapabilityLinks,
    JsonRecords,
    PasswordHasher,
    ScryptHasher,
    is_expired,
    now_utc,
    parse_expires,
)

from annals.keys import KeysFound, Scanner, files_in_docs, look, safe_name, words_of
from annals.pagepdf import button_href, strip_button
from annals.store import (
    SWAP_STEP_S,
    DocStore,
    check_id,
    kind_of,
    withdrawn_from,
    meta_reader,
)

SHARES = "shares"
#: an annals id (doc or group) as :func:`annals.store.mk_id` makes them
ANNALS_ID = r"\d{8}-\d{6}-[a-z0-9]+(?:-[a-z0-9]+)*"
# no lookahead: the pattern is greedy, and an id glued to more text is not shared (removed)
# (a digit that ends a percent escape is no part of what follows it)
_ANNALS_ID_RE = re.compile(rf"(?:(?<!\d)|(?<=%[0-9a-fA-F]\d))(?P<id>{ANNALS_ID})")
#: path segments that name a document (or group) in any annals url
_ID_IN_URL_RE = re.compile(
    rf"/(?P<seg>d|g|raw|thumb|docs|groups)/(?P<id>{ANNALS_ID})(?![\w-])"
)
#: an absolute link to an annals document or group page (``.../d/<id>``, ``.../g/<id>``)
_ANNALS_PAGE_URL_RE = re.compile(
    rf"https?://[^\s<>()\"'\]\[*`,|]+?/(?:d|g)/{ANNALS_ID}(?![\w-])"
)
REMOVED_LINK = "(link not shared)"
REMOVED_ID = "(not shared)"


# -- references in a shared text ----------------------------------------------------

_MD_LINK_RE = re.compile(
    r"(?P<bang>!?)\[(?P<text>(?:[^\[\]\n]|\[[^\]\n]*\])*)\]"
    r"\([ \t]*(?P<url><[^>\n]*>|[^)\s]+)(?P<title>\s+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^)\n]*\)))?\s*\)"
)
_MD_REFDEF_RE = re.compile(
    # also inside a quote or a list item: "> [x]: url", "- [x]: url"
    r"^(?P<lead>[ \t]*(?:>[ \t]*)*(?:(?:[*+-]|\d+[.)])[ \t]+)?\[[^\]\n]+\]:[ \t]*)"
    r"(?P<url><[^>\n]*>|\S+)(?P<rest>.*)$",
    re.M,
)
_MD_AUTOLINK_RE = re.compile(r"<(?P<url>(?:https?:)?/[^>\s]*)>", re.I)
_HTML_ATTR_RE = re.compile(
    r"(?P<attr>\b(?:src|href|poster|data|action|formaction|srcset|imagesrcset|xlink:href|ping"
    r"|background|cite|longdesc|usemap|manifest|codebase|archive|content|srcdoc)\s*=\s*)"
    r"(?:\"(?P<u1>[^\"]*)\"|'(?P<u2>[^']*)'|(?P<u3>[^\s>]+))",
    re.I,
)
#: what a bare url is made of (it ends at whitespace, a bracket or a quote)
_URL_RUN = r"[^\s<>()\"'\]]"
#: the part of a bare url that names an annals page; the url around it is found from here
_BARE_ANCHOR_RE = re.compile(rf"/(?:d|g|raw|thumb|docs|groups)/{ANNALS_ID}")
_URL_RUN_RE = re.compile(rf"{_URL_RUN}*")
_URL_START_RE = re.compile(r"https?://|/")
_SCHEME_RE = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
#: ``<meta http-equiv=refresh content="0;url=...">``: the one ``content`` that is a url
_REFRESH_RE = re.compile(r"^(?P<lead>\s*\d*\s*;?\s*url\s*=\s*)(?P<url>.*)$", re.I)


#: attributes whose value is a url (or a list of them), read off a parsed start tag
#: the attributes of an svg animation (``<set>``, ``<animate>``) that hold its values
_SMIL_VALUE_ATTRS = frozenset({"to", "from", "by", "values"})
_URL_ATTRS = frozenset(
    "src href poster data action formaction srcset imagesrcset xlink:href ping background"
    " cite longdesc usemap manifest codebase archive".split()
)


#: elements whose content a browser reads as raw text (scripting on, as on a shared page):
#: their content is still filtered as markup, and a ``<script>`` inside one opens nothing
RAW_TEXT_TAGS = frozenset({"iframe", "noembed", "noframes", "noscript", "xmp"})
#: foreign content: a ``<script>`` in it is markup to a browser, and ``<script/>`` is closed
FOREIGN_TAGS = frozenset({"svg", "math"})
#: html inside svg (an "integration point"): its scripts are html scripts again
SVG_HTML_TAGS = frozenset({"foreignobject", "desc", "title"})
#: kinds read as xml (by extension, never by sniffing): no raw text, no script exemption
XML_KINDS = frozenset({"svg", "xhtml"})


def line_starts(text: str) -> list[int]:
    """Where each line of ``text`` starts, as ``HTMLParser.getpos`` counts lines: a newline
    ends one, and nothing else does (``str.splitlines`` knows ten more ends).

    >>> line_starts("a\\r\\nb\\x0cc\\u2028d\\n")
    [0, 3, 9]
    """
    return [0, *(m.end() for m in re.finditer("\n", text))]


class _StartTags(HTMLParser):
    """The start tags of an html text as ``(start, end, name, [(attr, value), ...])``.

    Offsets are into the text as given. The parser reads attributes the way a browser
    does (quoting, entities, repeated and glued attributes), which a regex cannot.

    ``script_starts`` are the scripts a browser runs as code, so the share filter leaves
    their text alone. Where the parser and a browser could disagree, it errs towards fewer
    scripts (more text filtered as markup): never inside a raw-text element or svg/math
    content, never in an ``xml`` page, and ``<script/>`` only before any svg or math.
    The content of a raw-text element is parsed as tags, so its attributes are filtered too.
    """

    def __init__(self, text: str, *, xml: bool = False):
        super().__init__(convert_charrefs=False)
        self.tags: list[tuple[int, int, list[Any]]] = []
        #: where each ``<script>`` start tag ends (its text begins there)
        self.script_starts: list[int] = []
        self._xml = xml
        self._raw: str | None = None  # the raw-text element we are in
        self._svg = self._math = self._svg_html = 0
        self._foreign_seen = False
        self._open = False  # the tag just read opens a script's text
        self._line_start = line_starts(text)
        self.feed(text)
        self.close()

    def _tag(self, attrs):
        line, col = self.getpos()
        start = self._line_start[line - 1] + col
        self.tags.append((start, start + len(self.get_starttag_text()), attrs))

    def _in_foreign(self) -> bool:
        return bool(self._math or (self._svg and not self._svg_html))

    def set_cdata_mode(self, elem, *args, **kwargs):
        # the parser's own raw text (script, style): only where a browser has it too
        if self._open or (
            elem != "script"
            and not self._xml
            and not self._raw
            and not self._in_foreign()
        ):
            super().set_cdata_mode(elem, *args, **kwargs)
        self._open = False

    def handle_starttag(self, tag, attrs):
        self._tag(attrs)
        self._open = False
        if self._raw or self._xml:
            return
        if tag == "script":
            if not self._in_foreign():
                self._open = True
                self.script_starts.append(self.tags[-1][1])
        elif tag in RAW_TEXT_TAGS and not self._in_foreign():
            self._raw = tag
        elif tag == "svg":
            self._svg += 1
            self._foreign_seen = True
        elif tag == "math":
            self._math += 1
            self._foreign_seen = True
        elif tag in SVG_HTML_TAGS and self._svg:
            self._svg_html += 1

    def handle_endtag(self, tag):
        if self._raw:
            if tag == self._raw:
                self._raw = None
            return
        if tag in SVG_HTML_TAGS and self._svg_html:
            self._svg_html -= 1
        elif tag == "svg" and self._svg and not self._svg_html:
            self._svg -= 1
        elif tag == "math" and self._math:
            self._math -= 1

    def handle_startendtag(self, tag, attrs):
        self._tag(attrs)
        # ``<script/>`` opens a script in an html page, as in a browser; once svg or math
        # has been seen the parser cannot be sure, and what follows stays markup
        if tag == "script" and not (self._xml or self._raw or self._foreign_seen):
            self.script_starts.append(self.tags[-1][1])


def _filter_html_attrs(
    text: str, decide: Callable[[str], str | None], *, xml: bool = False
) -> str:
    """``text`` with the url attributes of its tags decided by ``decide`` (or removed).

    Tags are found by an html parser, so the attribute the filter judges is the attribute
    a browser follows. What the parser does not see as a tag (comments, script and style
    text, stray text) goes through the strict regex, which only ever removes more.
    """
    out: list[str] = []
    pos = 0
    for start, end, attrs in _StartTags(text, xml=xml).tags:
        if start < pos:
            continue
        out.append(_HTML_ATTR_RE.sub(lambda m: _regex_attr(m, decide), text[pos:start]))
        raw = text[start:end]
        out.append(_rewrite_tag(raw, attrs, decide))
        pos = end
    out.append(_HTML_ATTR_RE.sub(lambda m: _regex_attr(m, decide), text[pos:]))
    return "".join(out)


def bare_annals_urls(text: str) -> Iterator[tuple[int, int]]:
    """``(start, end)`` of each bare url in ``text`` that names an annals page, in order.

    A url is a run of url characters from its first ``http(s)://`` or ``/`` up to the end of
    the run, holding ``/d/<id>`` (or ``/g/``, ``/raw/``, ...). Found from the anchor
    outwards, so the time is linear in the text: a lazy regex scanning from every ``/``
    of a long base64 run (an inline ``data:`` image) took minutes (#171, #172).

    >>> t = "see https://x.org/annals/d/20261119-075018-the-map-4a58?f=a and /a/g/20261117-163049-set."
    >>> [t[s:e] for s, e in bare_annals_urls(t)]
    ['https://x.org/annals/d/20261119-075018-the-map-4a58?f=a', '/a/g/20261117-163049-set.']
    """
    pos = 0
    while (m := _BARE_ANCHOR_RE.search(text, pos)) is not None:
        # the run of url characters the anchor sits in: back to its start, on to its end
        run_start = m.start() - _URL_RUN_RE.match(text[pos : m.start()][::-1]).end()
        run_end = _URL_RUN_RE.match(text, m.end()).end()
        last = m.start()  # a url may start anywhere before the run's last anchor
        for a in _BARE_ANCHOR_RE.finditer(text, m.end(), run_end):
            last = a.start()
        if (s := _URL_START_RE.search(text, run_start, last)) is not None:
            yield s.start(), run_end
        pos = run_end


def _sub_bare_urls(text: str, repl: Callable[[str], str]) -> str:
    out, pos = [], 0
    for start, end in bare_annals_urls(text):
        out += [text[pos:start], repl(text[start:end])]
        pos = end
    out.append(text[pos:])
    return "".join(out)


_SCRIPT_CLOSE_RE = re.compile(r"</script(?=[\s/>])", re.I)


def script_bodies(text: str, *, xml: bool = False) -> Iterator[tuple[int, int]]:
    """``(start, end)`` of the text of each ``<script>`` element of an html page.

    The start tags are those an html parser finds (so not one inside a comment or an
    attribute value), and a script's text runs to the first ``</script``, as in a browser.

    >>> t = '<p title="<script>"><!-- <script>x --><script type="module">a.data={}</script><b>'
    >>> [t[s:e] for s, e in script_bodies(t)]
    ['a.data={}']
    """
    pos = 0
    for start in _StartTags(text, xml=xml).script_starts:
        if start < pos:
            continue  # a parser that missed a script's start read its text as markup
        c = _SCRIPT_CLOSE_RE.search(text, start)
        pos = c.start() if c else len(text)
        yield start, pos


def _outside_scripts(
    text: str,
    f: Callable[[str], str],
    code: Callable[[str], str],
    *,
    xml: bool = False,
) -> str:
    """``text`` with ``f`` applied to its markup and ``code`` to its script elements' text."""
    out, pos = [], 0
    for start, end in script_bodies(text, xml=xml):
        out += [f(text[pos:start]), code(text[start:end])]
        pos = end
    out.append(f(text[pos:]))
    return "".join(out)


#: an absolute url written in code: ``https://h/p``, ``//h/p``, or json's ``https:\/\/h\/p``
#: (or ``https:/\\h``, which a browser reads as ``https://h``). The host ends where a host
#: cannot go on, and a path never takes ``*`` (``//h/a*/`` may close a comment), so a
#: removal leaves the code around it as it was.
_CODE_URL_HEAD = r"(?:https?:(?:\\?[/\\]){2}|(?:\\?/){2})"
_CODE_URL_HEAD_RE = re.compile(_CODE_URL_HEAD, re.I)
_CODE_URL_PATH = r"(?:(?:\\?/)(?:[^\s'\"<>)`\\*]|\\/)*)?"
_CODE_URL_RE = re.compile(_CODE_URL_HEAD + r"[\w.~%@:\[\]-]+" + _CODE_URL_PATH, re.I)
#: the same with every other character that a browser may read as one of a host's (a combining
#: mark, a fullwidth dot), up to the next url. It takes in what follows a host in some
#: languages too, so it is asked beside the other, never in its place
_CODE_URL_ANY_HOST_RE = re.compile(
    rf"{_CODE_URL_HEAD}(?:(?!{_CODE_URL_HEAD})(?:[\w.~%@:\[\]-]|[^\x00-\x7f\s]))+"
    rf"(?:(?!{_CODE_URL_HEAD}){_CODE_URL_PATH})?",
    re.I,
)


def _code_refs(text: str, decide: Callable[[str], str | None]) -> str:
    """Code with the absolute urls ``decide`` refuses replaced by a marker, nothing else
    touched: a string stays a string. The script exemption's safety net, for text the html
    parser took for a script that a browser reads as markup (``<noscript>``, svg's
    ``<script/>``), and for markup a script writes (``el.innerHTML = '<a href=...>'``)."""

    def one(m: re.Match) -> str:
        url = m.group(0)
        if (
            decide(_CODE_URL_HEAD_RE.sub("//", url, count=1).replace("\\/", "/"))
            is not None
        ):
            return url
        # keep the scheme and the ``//``: when they opened a line comment, the rest of
        # the comment must stay a comment
        return _CODE_URL_HEAD_RE.match(url).group(0) + REMOVED_LINK

    text = _CODE_URL_RE.sub(one, text)
    return text if text.isascii() else _CODE_URL_ANY_HOST_RE.sub(one, text)


def _without_scripts(text: str, *, xml: bool = False) -> str:
    """The markup of an html page, its script elements' text left out."""
    out, pos = [], 0
    for start, end in script_bodies(text, xml=xml):
        out.append(text[pos:start])
        pos = end
    out.append(text[pos:])
    return "\n".join(out)


#: kinds of text that are markup a browser runs scripts in: a ``<script>``'s text is code
MARKUP_KINDS = frozenset({"html", "svg", "xhtml"})
#: kinds of text that are code (or data) through and through: no markup, no css in them
CODE_KINDS = frozenset({"script"})
_CODE_EXTS = frozenset(".js .mjs .cjs .jsx .ts .tsx .json .jsonl .map".split())


def text_kind(rel: str) -> str:
    """How :func:`filter_refs` reads a file: ``md``, ``html``, ``svg``, ``script`` or another
    kind of :func:`annals.store.kind_of`.

    >>> [text_kind(f) for f in ("a.md", "b.htm", "c.svg", "app.js", "d.json", "e.txt", "f.xhtml")]
    ['md', 'html', 'svg', 'script', 'script', 'text', 'xhtml']
    """
    from pathlib import PurePosixPath

    ext = PurePosixPath(rel).suffix.lower()
    if ext == ".svg":
        return "svg"
    if ext in (".xhtml", ".xht"):
        return "xhtml"
    if ext in _CODE_EXTS:
        return "script"
    return kind_of(rel)


def _same_url(a: str, b: str) -> bool:
    from html import unescape

    return unescape(a).strip() == unescape(b).strip()


_CSS_ESCAPE_RE = re.compile(r"\\(?:([0-9a-f]{1,6})[ \t\n\r\f]?|(.))", re.I | re.S)
#: an absolute url written inside script text (an ``on*`` or ``data-*`` attribute)
_SCRIPT_URL_RE = re.compile(r"(?:https?:)?//[^\s'\"<>)\\]+", re.I)


def _css_unescape(css: str) -> str:
    """``css`` with its escapes decoded (``u\\72 l(`` is ``url(``), as a browser reads it."""

    def one(m: re.Match) -> str:
        if m.group(1):
            n = int(m.group(1), 16)
            return chr(n) if 0 < n <= 0x10FFFF else "\ufffd"
        return m.group(2)

    return _CSS_ESCAPE_RE.sub(one, css)


_URL_FUNCS = frozenset(
    "image-set -webkit-image-set cross-fade -webkit-cross-fade src image".split()
)
_STYLE_CLOSE_RE = re.compile(r"</style(?=[\s/>])", re.I)
_STYLE_OPEN_RE = re.compile(r"<style(?=[\s/>])[^>]*>", re.I)


def _filter_css(
    css: str, decide, *, comments: bool = True, functions: bool = True
) -> str:
    """``css`` without the urls ``decide`` refuses, in one linear pass.

    Finds ``url(...)`` (quoted or not, comments inside), the string after ``@import`` and,
    with ``functions``, the strings inside ``image-set()`` and its kin. ``comments=False``
    (for text that is only partly css) does not skip ``/* */``: it may look at more, never
    at less. Expects decoded css: see :func:`_css_clean`.
    """
    out: list[str] = []
    i, n = 0, len(css)
    stack: list[str] = []
    last = ""  # the last significant token, for ``@import "x"``

    def skip_ws(j: int) -> int:
        while j < n:
            if css[j].isspace():
                j += 1
            elif css.startswith("/*", j):
                k = css.find("*/", j + 2)
                j = n if k < 0 else k + 2
            else:
                break
        return j

    def string_end(j: int) -> int:  # css[j] is the quote
        q = css[j]
        j += 1
        while j < n and css[j] != q and css[j] != "\n":
            j += 2 if css[j] == "\\" else 1
        return min(j + 1, n)

    while i < n:
        c = css[i]
        if comments and css.startswith("/*", i):
            k = css.find("*/", i + 2)
            k = n if k < 0 else k + 2
            out.append(css[i:k])
            i = k
        elif c in "\"'":
            e = string_end(i)
            in_url = last == "@import" or (
                functions and stack and stack[-1] in _URL_FUNCS
            )
            if in_url and decide(css[i + 1 : max(i + 1, e - 1)]) is None:
                out.append(c + c)
            else:
                out.append(css[i:e])
            last, i = "str", e
        elif css[i : i + 4].lower() == "url(" and (i == 0 or not css[i - 1].isalnum()):
            j = skip_ws(i + 4)
            if j < n and css[j] in "\"'":
                e = string_end(j)
                url, k = css[j + 1 : max(j + 1, e - 1)], skip_ws(e)
            else:
                k = j
                while k < n and css[k] not in ")\"'" and not css[k].isspace():
                    k += 1
                url, k = css[j:k], skip_ws(k)
            if k < n and css[k] == ")":
                k += 1
            if decide(url) is None:
                out.append("url()")
            else:
                out.append(css[i:k])
            last, i = "url", k
        elif css[i : i + 7].lower() == "@import":
            out.append(css[i : i + 7])
            last, i = "@import", i + 7
        elif c == "(":
            m = re.search(r"[A-Za-z0-9_-]+$", css[max(0, i - 24) : i])
            stack.append(m.group(0).lower() if m else "")
            out.append(c)
            last, i = "(", i + 1
        elif c == ")":
            if stack:
                stack.pop()
            out.append(c)
            last, i = ")", i + 1
        else:
            out.append(c)
            if not c.isspace():
                last = c
            i += 1
    return "".join(out)


def _css_clean(css: str, decide, **kw) -> str:
    """The css with its refused urls removed.

    The decision is made on the css as a browser decodes it (escapes, and entities for
    svg). When the owner wrote it with no escapes the removal is in place; when escapes
    hide a refused url the whole text goes: decoded text is never written back, since a
    decoded ``\\3c`` is markup.
    """
    from html import unescape

    decoded = _css_unescape(unescape(css)) if ("\\" in css or "&" in css) else css
    if decoded == css:
        return _filter_css(css, decide, **kw)
    return "" if _filter_css(decoded, decide, **kw) != decoded else css


def _style_elements(text: str, decide) -> str:
    """``text`` with the css of every ``<style>`` element cleaned (one pass; an element
    with no end runs to the end of the text, as in a browser)."""
    out, pos = [], 0
    while (o := _STYLE_OPEN_RE.search(text, pos)) is not None:
        c = _STYLE_CLOSE_RE.search(text, o.end())
        end = c.start() if c else len(text)
        out.append(text[pos : o.end()])
        out.append(_css_clean(text[o.end() : end], decide))
        pos = end
    out.append(text[pos:])
    return "".join(out)


def _script_refused(value: str, decide) -> bool:
    """True when script text (an event handler, a data attribute) names an absolute url
    the share may not reach."""
    value = value.replace("\\/", "/")  # json writes a slash as \\/
    return any(decide(u) is None for u in _SCRIPT_URL_RE.findall(value))


def _decide_attr(
    name: str,
    value: str | None,
    decide,
    *,
    refresh: bool = False,
    animates_href: bool = False,
) -> tuple[str | None, bool]:
    """``(new value, keep)`` for one attribute of a tag (``value`` is already decoded)."""
    name = name.lower()
    if value is None:
        return value, True
    if name == "style":
        return _css_clean(value, decide), True
    if name.startswith(
        ("on", "data-")
    ):  # script text: refused only when it names a url
        return value, not _script_refused(value, decide)
    if name == "srcdoc":  # a whole document inside an attribute
        return _filter_html_attrs(value, decide), True
    if name == "content":
        if not refresh:
            return value, True  # an ordinary content="...", not a redirect
        r = _REFRESH_RE.match(value)
        new = decide(r.group("url").strip("'\" ")) if r else None
        return value, new is not None
    smil = animates_href and name in _SMIL_VALUE_ATTRS
    if name not in _URL_ATTRS and not name.endswith(":href") and not smil:
        return value, True
    if name in ("srcset", "imagesrcset"):
        urls = [c.strip().split()[0] for c in value.split(",") if c.strip()]
    elif name == "ping":
        urls = value.split()
    elif smil and name == "values":
        urls = [u.strip() for u in value.split(";") if u.strip()]
    else:
        urls = [value]
    news = [decide(u) for u in urls]
    if any(n is None for n in news):
        return value, False
    if len(urls) == 1 and not _same_url(news[0], urls[0]):
        return news[0], True  # an annals id mapped to where the recipient opens it
    return value, True


def _rewrite_tag(raw: str, attrs, decide) -> str:
    refresh = any(
        n.lower() == "http-equiv" and (v or "").strip().lower() == "refresh"
        for n, v in attrs
    )
    # an svg animation that sets an href carries the url in to/from/by/values
    animates_href = any(
        n.lower() == "attributename" and (v or "").strip().lower().endswith("href")
        for n, v in attrs
    )
    verdicts = [
        (n, *_decide_attr(n, v, decide, refresh=refresh, animates_href=animates_href))
        for n, v in attrs
    ]
    if all(keep and new == v for (n, new, keep), (_, v) in zip(verdicts, attrs)):
        return raw  # nothing changes: the owner's markup, as written
    m = re.match(r"<\s*([^\s/>]+)", raw)
    name = m.group(1) if m else ""
    parts = []
    for n, new, keep in verdicts:
        found = re.search(rf"(?<=[\s/\"'])({re.escape(n)})(?=[\s/=>])", raw, re.I)
        n = found.group(1) if found else n  # the name as the owner wrote its case
        if not keep:
            parts.append("data-annals-removed")
        elif new is None:
            parts.append(n)
        else:
            parts.append(f'{n}="{_escape(new, quote=True)}"')
    tail = "/>" if raw.rstrip().endswith("/>") else ">"
    return f"<{name}{''.join(' ' + p for p in parts)}{tail}"


def _regex_attr(m: re.Match, decide) -> str:
    if m.group("attr").strip().lower().startswith("content"):
        r = _REFRESH_RE.match(_attr_url(m))
        if not r or not re.search(r"url\s*=", r.group("lead"), re.I):
            return m.group(0)
        return (
            m.group(0)
            if decide(r.group("url").strip("'\" ")) is not None
            else "data-annals-removed"
        )
    urls = _srcset_urls(m)
    news = [decide(u) for u in urls]
    if any(n is None for n in news):
        return "data-annals-removed"
    if len(urls) == 1 and not _same_url(news[0], urls[0]):
        return f'{m.group("attr")}"{_escape(news[0], quote=True)}"'
    return m.group(0)


def annals_urls(text: str) -> list[str]:
    """The absolute links to annals document and group pages in ``text``, once each, in order.

    Any host: which annals a link belongs to is the reader's config to decide
    (:func:`annals.config.link_target`). Relative links (``../d/<id>``) are not found:
    a document's own links to its annals are absolute, as ``annals publish`` prints them.

    >>> annals_urls("see **[map](https://a.example.io/annals/d/20261119-075018-the-map-4a58)**, "
    ...             "<https://b.example.com/annals/g/20261117-163049-set?f=x> and "
    ...             "https://a.example.io/annals/d/20261119-075018-the-map-4a58 again")
    ['https://a.example.io/annals/d/20261119-075018-the-map-4a58', 'https://b.example.com/annals/g/20261117-163049-set']
    """
    return list(dict.fromkeys(m.group(0) for m in _ANNALS_PAGE_URL_RE.finditer(text)))


def resolve_rel(url: str, from_dir: str = "") -> str | None:
    """A relative url as a file path inside the document, or ``None`` if it is not one.

    >>> resolve_rel("img/a.png?x=1#y", "notes/")
    'notes/img/a.png'
    >>> resolve_rel("../../etc/passwd") is None, resolve_rel("https://x.org/a") is None
    (True, True)
    """
    from urllib.parse import unquote

    if not url or url.startswith(("#", "/", "\\")) or _SCHEME_RE.match(url):
        return None
    path = unquote(url.split("#")[0].split("?")[0])
    out: list[str] = []
    for part in (from_dir + path).split("/"):
        if part == "..":
            if not out:
                return None  # climbs out of the document
            out.pop()
        elif part and part != ".":
            out.append(part)
    return "/".join(out) or None


#: the files every share answers under its link, which a page may name relatively
SHARE_ALTERNATES = ("share.md", "share.pdf")
#: a share link: a host (or none), the share server's path, a token, then the rest
_SHARE_URL_RE = re.compile(
    r"^(?:https?://[^/?#@\\]+)?(?P<path>/[^?#]*)(?P<rest>[?#].*)?$", re.I | re.S
)


@dataclass(frozen=True)
class ShareRefs:
    """The share links a shared text may keep although they are on the owner's host.

    A share link is public by construction (its token is the access), so a link to a live
    share stays, whichever share it is: the page's own ``share.md`` for agents, another
    share's page. ``root`` is the share server's path (``"/api/annals_share"``; ``""`` when
    it answers at the root), ``link`` this share's address (``"<root>/<token>"``) and
    ``live(token)`` whether a share is live (not revoked, not expired). A relative
    ``share.md`` or ``share.pdf`` names this share's own, wherever the page is.

    >>> refs = ShareRefs(root="/s", link="/s/OWN", live={"OWN", "OTHER"}.__contains__)
    >>> refs("https://host.example/s/OTHER/#A10"), refs("share.md"), refs("./share.pdf")
    ('https://host.example/s/OTHER/#A10', '/s/OWN/share.md', '/s/OWN/share.pdf')
    >>> refs("/s/GONE/"), refs("/s/OWN/../../annals/d/x"), refs("/annals/")
    (None, None, None)
    """

    root: str
    link: str
    live: Callable[[str], bool]

    def __call__(self, url: str) -> str | None:
        """``url`` (or this share's file it names) when it is a live share's, else ``None``.

        The url is read as a browser reads it: tabs and newlines deleted, dot segments
        resolved; the result must still be under ``<root>/<token>/``, and is what is kept.
        A url naming an annals id is left to the id rule (a share's page, not its documents).
        """
        import posixpath

        url = re.sub(r"[\t\r\n]", "", url)
        if re.search(r"[\x00-\x20\x7f]", url):
            return None  # a browser strips or reads these: refuse rather than guess
        bare = url[2:] if url.startswith("./") else url
        name = re.split(r"[?#]", bare, maxsplit=1)[0]
        if name in SHARE_ALTERNATES:
            return f"{self.link.rstrip('/')}/{bare}"
        m = _SHARE_URL_RE.match(url)
        if not m or "\\" in url or "%" in m.group("path") or _ANNALS_ID_RE.search(url):
            return None
        path = m.group("path")
        norm = posixpath.normpath(path) + ("/" if path.endswith("/") else "")
        if norm != path:
            return (
                None  # a dot segment, or a doubled slash: read the plain form or none
            )
        root = [p for p in self.root.strip("/").split("/") if p]
        rest = path.split("/")[1:]
        if rest[: len(root)] != root or len(rest) <= len(root):
            return None
        token = rest[len(root)]
        return url if token and self.live(token) else None


def ref_decider(
    *,
    from_dir: str,
    files: set[str],
    shared: Callable[[str], str | None],
    private_hosts: Iterable[str] = (),
    share_refs: Callable[[str], str | None] | None = None,
) -> Callable[[str], str | None]:
    """``url -> new url`` (often the same) or ``None`` (remove it).

    The one rule of what a shared text may point at; :func:`filter_refs` applies it to
    the references it finds in text, :mod:`annals.notebook` to a rendered page's links.
    ``share_refs`` (a :class:`ShareRefs`) keeps links to live shares, which the owner's
    host would otherwise remove; without it every link to the owner's host goes.
    """
    from html import unescape

    # a Host header has the port in it, and the host of a link is read without one
    private_hosts = list(private_hosts)
    given = [h.lower() for h in private_hosts]
    hosts = {*given, *(_url_host(f"//{h.strip()}") for h in given)}
    for h in private_hosts:  # an IPv6 address may be given without its brackets
        hosts |= _browser_hosts(f"//{h.strip()}") | _browser_hosts(f"//[{h.strip()}]")
    hosts -= {""}

    def decide(url: str) -> str | None:
        url = unescape(url).strip()
        if url.startswith("<") and url.endswith(">"):
            url = url[1:-1]
        if not url or url.startswith("#"):
            return url
        if share_refs is not None and resolve_rel(url, from_dir) not in files:
            if (kept := share_refs(url)) is not None:
                return kept  # a live share: public, whoever's host it is on
        m = _ID_IN_URL_RE.search(url)
        if m:  # a link to an annals page, any host: in scope, or gone
            return shared(m.group("id"))
        if url.lower().startswith(("javascript:", "vbscript:")):
            return None
        if _SCHEME_RE.match(url) or url.startswith("//"):
            try:
                named = {_url_host(url)} | _browser_hosts(url, in_text=True)
            except ValueError:
                return None
            if named & hosts:
                return None  # the owner's own host: some other private page
            return url  # elsewhere on the web: not ours to hide
        if url.startswith(("/", "\\")):
            return None  # a path on the owner's host: never meaningful to a recipient
        rel = resolve_rel(url, from_dir)
        return url if rel is not None and rel in files else None

    return decide


#: ports and dots at the end of a host. It is matched against the host read backwards, so
#: that a long run of them is read once
_PORTS_AND_DOTS_REVERSED = re.compile(r"(?:\d*:|\.)*")
#: the same, with the punctuation that a sentence may leave right after a link
_AFTER_HOST_REVERSED = re.compile(r"(?:\d*:|[^\w-])*")
#: what a browser deletes from a url before it reads it
_DELETED_IN_URLS = re.compile(r"[\t\r\n]")
#: characters that count for nothing in a host's name (UTS 46), so that it is one more spelling
_IGNORED_IN_HOSTS = re.compile(
    "[\u00ad\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b\u2060-\u2064\u206a-\u206f\u3164"
    "\ufe00-\ufe0f\ufeff\uffa0\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0100-\U000e01ef]"
)
_IPV4_PARTS = re.compile(r"(?:0x[0-9a-f]*|\d+)(?:\.(?:0x[0-9a-f]*|\d+)){0,3}")
_IPV4_BITS = 32
_MAX_LABEL = 63  # of a name in the dns
_MAX_HOST = 4096  # far over what a name may have, for one with many ignored characters


def _url_host(url: str) -> str:
    """The host of ``url`` as it is written, in small letters, without a port or a trailing
    dot: backslashes, a scheme without slashes, userinfo and percent-escapes all read as a
    browser does."""
    return _without_end(_PORTS_AND_DOTS_REVERSED, _raw_host(url).lower())


def _browser_hosts(url: str, *, in_text: bool = False) -> set[str]:
    """The host of ``url`` in the one spelling that a browser makes of it
    (:func:`_host_name`). A link that is ``in_text`` has a second reading, without the
    punctuation that a sentence leaves after it.

    >>> [_browser_hosts(u) for u in ("http://me@0x7f.1:80/x", "//[0:0::1]:8", "//\uff28.example.")]
    [{'127.0.0.1'}, {'[::1]'}, {'h.example'}]
    >>> sorted(_browser_hosts("//h.example:1,", in_text=True))
    ['h.example', 'h.example:1,']
    """
    host = _raw_host(_DELETED_IN_URLS.sub("", url))
    if len(host) > _MAX_HOST:
        return set()
    if host.startswith("[") and "]" in host:
        return {_host_name(host[: host.index("]") + 1])}
    host = _host_name(host, address=False)
    ends = [_PORTS_AND_DOTS_REVERSED, *([_AFTER_HOST_REVERSED] if in_text else [])]
    return {_host_name(name) for name in {_without_end(end, host) for end in ends}}


def _raw_host(url: str) -> str:
    from urllib.parse import unquote

    rest = re.sub(r"^[a-z][a-z0-9+.-]*:", "", url.replace("\\", "/"), flags=re.I)
    if _SCHEME_RE.match(url) and not url.lower().startswith(("http", "ws", "ftp")):
        rest = url.replace("\\", "/")
        rest = rest if rest.startswith("//") else "//" + rest.split(":", 1)[1]
    netloc = re.split(r"[/?#]", rest.lstrip("/"), maxsplit=1)[0]
    return unquote(netloc.rsplit("@", 1)[-1])


def _without_end(reversed_end: re.Pattern, host: str) -> str:
    return host[: len(host) - reversed_end.match(host[::-1]).end()]


def _host_name(host: str, *, address: bool = True) -> str:
    """``host`` in the one spelling that a browser makes of it: compatible forms of a letter
    or a dot (fullwidth, ideographic) as the plain one, small letters, a name in another
    script as its ``xn--`` form, an ip address (``address``) as it is written in full.

    >>> [_host_name(h) for h in ("\uff28\u3002example", "b\u00fccher.example", "2130706433", "[0:0::1]")]
    ['h.example', 'xn--bcher-kva.example', '127.0.0.1', '[::1]']
    """
    from unicodedata import normalize

    if not host.isascii():
        host = _folded(normalize("NFKC", _folded(_IGNORED_IN_HOSTS.sub("", host))))
        host = normalize("NFC", host).replace("\u3002", ".")
        if address:
            host = ".".join(map(_ascii_label, host.split(".")))
    host = host.lower()
    return _ip_address(host) if address else host


def _folded(name: str) -> str:
    """``name`` in small letters, one by one; two that others fold are letters of their own."""
    return "".join(c if c in "\u00df\u03c2" else c.casefold() for c in name)


def _ascii_label(label: str) -> str:
    # one that is too long is no name, in any spelling
    if label.isascii() or len(label) > _MAX_LABEL:
        return label
    return "xn--" + label.encode("punycode").decode()


def _ip_address(host: str) -> str:
    """``host`` written in full when it is an ip address in a form that browsers take, else as
    it is. An IPv4 address has one to four parts, each decimal, octal or hexadecimal, and
    the last holds what the others leave."""
    import ipaddress

    if host.startswith("["):
        try:
            six = ipaddress.IPv6Address(host[1:-1])
        except ValueError:
            return host
        # one that holds an IPv4 address reaches the same machine: read as that one
        return str(six.ipv4_mapped or f"[{six}]")
    if not _IPV4_PARTS.fullmatch(host):
        return host
    *first, last = host.split(".")
    try:
        first, last = [_ipv4_part(p) for p in first], _ipv4_part(last)
        left = _IPV4_BITS - 8 * len(first)
        whole = int.from_bytes(bytes(first), "big") << left
    except ValueError:  # no such digit, or a part over 255
        return host
    return str(ipaddress.IPv4Address(whole + last)) if last < 1 << left else host


def _ipv4_part(part: str) -> int:
    base = 16 if part.startswith("0x") else 8 if part.startswith("0") else 10
    digits = part.removeprefix("0x").lstrip("0") or "0"
    if len(digits) > _IPV4_BITS:
        raise ValueError(part)
    return int(digits, base)


def references(text: str, kind: str, *, from_dir: str = "") -> dict[str, Any]:
    """What a page points at: files of its document, and annals pages (by id).

    ``{"files": [rel, ...], "ids": [annals id, ...]}``, each in first-seen order; it
    feeds the Share dialog, which offers them to the owner.
    """
    files: list[str] = []
    ids: list[str] = []

    def seen(url: str) -> str:
        url = url.strip().strip("<>")
        m = _ID_IN_URL_RE.search(url)
        if m and m.group("id") not in ids:
            ids.append(m.group("id"))
        rel = None if m else resolve_rel(url, from_dir)
        if rel and rel not in files:
            files.append(rel)
        return url

    if kind == "md":
        for m in _MD_LINK_RE.finditer(text):
            seen(m.group("url"))
        for m in _MD_REFDEF_RE.finditer(text):
            seen(m.group("url"))
    if kind not in CODE_KINDS:
        # a script's text is code: no attribute is in it
        markup = (
            _without_scripts(text, xml=kind in XML_KINDS)
            if kind in MARKUP_KINDS
            else text
        )
        for m in _HTML_ATTR_RE.finditer(markup):
            for url in _srcset_urls(m):
                seen(url)
    for start, end in bare_annals_urls(text):
        seen(text[start:end])
    return {"files": files, "ids": ids}


def _attr_url(m: re.Match) -> str:
    return next(
        g for g in (m.group("u1"), m.group("u2"), m.group("u3")) if g is not None
    )


def _srcset_urls(m: re.Match) -> list[str]:
    value = _attr_url(m)
    name = m.group("attr").strip().lower().rstrip("= \t")
    if name.endswith("srcset"):
        return [c.strip().split()[0] for c in value.split(",") if c.strip()]
    if name == "ping":
        return value.split()
    return [value]


def filter_refs(
    text: str,
    kind: str,
    *,
    files: Iterable[str],
    shared: Callable[[str], str | None],
    from_dir: str = "",
    private_hosts: Iterable[str] = (),
    share_refs: Callable[[str], str | None] | None = None,
) -> str:
    """``text`` with every reference outside the share removed (or rewritten).

    ``files`` are the document's files the share includes; ``shared(id)`` maps an annals
    id to where the recipient opens it (in scope) or ``None`` (not shared). A markdown
    image out of scope disappears, a link keeps its words; an html attribute goes; a bare
    annals url becomes "(link not shared)" and a bare annals id "(not shared)". The text
    of the page itself is the owner's: only references are touched. An absolute url on
    one of ``private_hosts`` (the owner's own) goes too, whatever its path, unless
    ``share_refs`` (:class:`ShareRefs`) keeps it as a live share's link. Every kind of
    text is filtered (markdown, html, plain text, svg): only markdown syntax is markdown's.

    Code is the owner's too, and runs as written (#172): the text of an html or svg page's
    ``<script>`` elements, and a ``script`` file (:func:`text_kind`: ``.js``, ``.json``, ...),
    lose only their annals urls and ids and the absolute urls the share may not reach (the
    owner's hosts), each replaced by a marker. Nothing reads them as
    markup or css, where ``a.data={}`` looked like an attribute and broke the page.
    ``kind`` is :func:`text_kind` of the file. Best effort by design, and the second line of defence: the share server answers 404
    for anything outside the share however the text names it.
    """
    files = set(files)
    decide = ref_decider(
        from_dir=from_dir,
        files=files,
        shared=shared,
        private_hosts=private_hosts,
        share_refs=share_refs,
    )
    if (
        kind not in CODE_KINDS
        and (pdf := button_href(text)) is not None
        and decide(pdf) is None
    ):
        text = strip_button(text)  # a PDF button whose PDF is not shared: no dead chip

    def md_link(m: re.Match) -> str:
        new = decide(m.group("url"))
        if new is None:
            return "" if m.group("bang") else m.group("text")
        return f"{m.group('bang')}[{m.group('text')}]({new}{m.group('title') or ''})"

    def md_refdef(m: re.Match) -> str:
        new = decide(m.group("url"))
        return f"{m.group('lead')}{new if new is not None else '#'}{m.group('rest')}"

    def md_autolink(m: re.Match) -> str:
        new = decide(m.group("url"))
        return f"<{new}>" if new else REMOVED_LINK

    xml = kind in XML_KINDS

    def markup(t: str) -> str:
        t = _filter_html_attrs(t, decide, xml=xml)
        t = _filter_css(t, decide, comments=False, functions=False)
        return _style_elements(t, decide)

    if kind == "md":
        text = _MD_LINK_RE.sub(md_link, text)
        text = _MD_REFDEF_RE.sub(md_refdef, text)
        text = _MD_AUTOLINK_RE.sub(md_autolink, text)

    def code(t: str) -> str:
        return _code_refs(t, decide)

    if kind in MARKUP_KINDS:
        text = _outside_scripts(text, markup, code, xml=xml)
    elif kind in CODE_KINDS:
        text = code(text)
    else:
        text = markup(text)
    # everywhere, code included: an annals page or id only the owner may open
    text = _sub_bare_urls(text, lambda url: decide(url) or REMOVED_LINK)
    return remove_unshared_ids(text, shared, files=files)


def _coded(chars: str, codes: str) -> str:
    """A pattern for one of ``chars``, as it is or percent-encoded (more than once, even)."""
    return rf"(?:[{chars}]|%(?:25)*(?:{codes}))"


_DIGIT, _DASH = _coded("0-9", "3[0-9]"), _coded("-", "2[dD]")
_ALNUM = _coded("a-z0-9", "3[0-9]|6[1-9a-fA-F]|7[0-9aA]")
#: an annals id (:data:`ANNALS_ID`) with any of its characters percent-encoded
_CODED_ID_RE = re.compile(
    # after a digit it is no id, but for the digit that ends a percent escape
    r"(?:(?<!\d)|(?P<before>%(?:25)*[0-9a-fA-F]{2}))"
    rf"(?P<id>{_DIGIT}{{8}}{_DASH}{_DIGIT}{{6}}{_DASH}{_ALNUM}+(?:{_DASH}{_ALNUM}+)*)"
)


def _decoded(text: str) -> str:
    text = re.sub("%(?:25)+", "%", text)  # one round for all of a deep nesting
    while (plain := unquote(text)) != text:
        text = plain
    return text


def remove_unshared_ids(
    text: str, shared: Callable[[str], str | None], *, files: Iterable[str] = ()
) -> str:
    """``text`` with every annals id that ``shared`` does not map replaced by a marker, also
    one that is percent-encoded. What looks like an id in the name of one of ``files``, which
    the share includes, stays where that name is written: a photo may be named by its date."""
    named = _names_by_id(files)

    def is_in_a_name(ref: str, start: int) -> bool:
        for name, at in named.get(ref, ()):
            begin = start - at
            if begin >= 0 and text.startswith(name, begin):
                if not begin or not re.match(r"[\w-]", text[begin - 1]):
                    return True
        return False

    def kept_or_not(m: re.Match) -> str:
        ref, start = m.group("id"), m.start("id")
        if is_in_a_name(ref, start) or shared(_decoded(ref)):
            return m.group(0)
        return text[m.start() : start] + REMOVED_ID

    return (_CODED_ID_RE if "%" in text else _ANNALS_ID_RE).sub(kept_or_not, text)


def _names_by_id(files: Iterable[str]) -> dict[str, set[tuple[str, int]]]:
    """What looks like an annals id in the name of a file, or of its folder: each way that
    name is written in a text, and where in it the id begins."""
    out: dict[str, set[tuple[str, int]]] = {}
    for name in {n for f in files for n in f.split("/") if _ANNALS_ID_RE.search(n)}:
        coded = {quote(name), quote(name, safe="!~*'()+,;=@&$")}
        coded |= {re.sub("%..", lambda m: m.group(0).lower(), c) for c in coded}
        for form in {
            f for c in (name, *coded) for f in (c, _escape(c), _escape(c, quote=False))
        }:
            for m in _CODED_ID_RE.finditer(form):
                out.setdefault(m.group("id"), set()).add((form, m.start("id")))
    return out


# -- the store of shares ------------------------------------------------------------


def share_url(base: str | None, token: str) -> str | None:
    """The link a recipient opens, or ``None`` when no share server is configured."""
    return f"{base.rstrip('/')}/{token}/" if base else None


#: the path, under a share's link, of its feedback form (:mod:`annals.feedback`)
FEEDBACK_PATH = "feedback"


def share_links(
    base: str | None, token: str, *, feedback: bool = False
) -> dict[str, str]:
    """The forms of one share link: ``page`` (people, and fetchers that run no script),
    ``markdown`` (agents: the whole share as one text) and ``pdf`` (images inside, or for an
    upload), and with ``feedback`` the link where readers highlight and comment; empty when
    no share server is configured. :mod:`annals.share_page`, :mod:`annals.feedback`."""
    page = share_url(base, token)
    if page is None:
        return {}
    out = {"page": page, "markdown": f"{page}share.md", "pdf": f"{page}share.pdf"}
    if feedback:
        out["feedback"] = page + FEEDBACK_PATH
    return out


#: what is not a token's character, at either end of a path segment
_NOT_IN_TOKEN_ENDS = re.compile(r"^[^A-Za-z0-9_-]+|[^A-Za-z0-9_-]+$")


def share_token(ref: str, known: Callable[[str], bool]) -> str:
    """The share token in ``ref``: a token, or any link under a share's (:func:`share_links`,
    one of its documents or files), with whatever punctuation a sentence left at its ends.
    ``known`` says whether a path segment is a token; when none is, the last segment is
    returned, for the caller to look up as something else.

    >>> share_token("https://x.com/shared/tok/feedback?a=1", {"tok"}.__contains__)
    'tok'
    >>> share_token("(https://x.com/shared/tok).", {"tok"}.__contains__)
    'tok'
    >>> share_token("https://x.com/annals/d/some-page", {"tok"}.__contains__)
    'some-page'
    """
    path = re.split(r"[?#]", ref, maxsplit=1)[0]
    parts = [_NOT_IN_TOKEN_ENDS.sub("", unquote(p)) for p in path.split("/")]
    parts = [p for p in parts if p]
    return next((p for p in parts if known(p)), parts[-1] if parts else "")


def feedback_of(record: dict[str, Any]) -> dict[str, Any] | None:
    """A share's feedback options (``{"discuss": bool}``), or ``None`` for a plain share."""
    fb = record.get("feedback")
    return fb if isinstance(fb, dict) else None


#: what of each document a share reaches: every file, or only its pages and what they show
SHARE_FILES = ("all", "sources", "linked")


def make_share(
    shares: "Shares",
    ref: str,
    *,
    base: str | None = None,
    include: Iterable[str] | None = None,
    exclude: Iterable[str] = (),
    password: str | None = None,
    expires=DFLT_EXPIRES,
    title: str | None = None,
    files: str = "all",
    feedback: bool = False,
    discuss: bool = False,
    allow_private: bool = False,
    allow_keys: bool = False,
    expect_title: str | None = None,
    one_document: bool = False,
) -> dict[str, Any]:
    """Make a share link: the one function behind the page's Share button and ``annals share``.

    Returns the record (no password hash) with ``url``, the page a recipient opens, and
    ``links``, its forms (:func:`share_links`), both ``None``/empty when ``base``, the share
    server's address, is not known. ``files="sources"`` shares only each document's pages
    and what they show (:func:`annals.notebook.source_scope`), for a notebook. ``feedback``
    lets the link's readers highlight and comment (:mod:`annals.feedback`; ``links`` then has
    ``feedback``, the link to hand over); with ``discuss`` they also see and answer each
    other's comments. A share reaching a document tagged :data:`PRIVATE_TAG` is refused
    (:class:`PrivateShareError`) unless ``allow_private``; ``private`` in the result lists
    the ids of those it reached anyway. One that opens what looks like a key or a token is
    refused too (:class:`annals.keys.KeysFound`) unless ``allow_keys``; ``keys`` then says
    where, and ``unchecked`` what was not looked at. ``expect_title`` is the
    title the person who agreed was told: a reference to anything else is refused
    (:class:`OtherTitleError`). ``one_document`` refuses a group, which opens every document in
    it under one title (:class:`GroupShareError`). The other arguments are :meth:`Shares.create`'s.
    """
    if discuss and not feedback:
        raise ValueError("discuss is a kind of feedback share: pass feedback too")
    if feedback and password:
        # the viewer frames the page from its own site, and a sandboxed page's own
        # requests do not carry the unlock cookie: a locked page would never open there
        raise ValueError("a link that collects feedback cannot have a password")
    if files not in SHARE_FILES:
        raise ValueError(f"files must be one of {SHARE_FILES}, not {files!r}")
    if password is not None and not password.strip():
        # an unset variable must never publish an open link: no password is ``None``
        raise ValueError(
            "the password is empty or blank; leave it out for a link with none"
        )
    files_of = None
    if files == "sources":
        from annals.notebook import source_scope  # annals.notebook imports this module

        files_of = source_scope(shares.store.read_text)
    if files == "linked":
        files_of = linked_scope(shares.store.read_text)
    if one_document:
        _refuse_group(shares.store, ref)
    if expect_title is not None:
        _refuse_other_title(shares.store, ref, expect_title)
    rec = shares.create(
        ref,
        include=None if include is None else list(include),
        exclude=list(exclude or ()),
        password=password,
        expires=expires,
        title=title or None,
        files_of=files_of,
        feedback={"discuss": bool(discuss)} if feedback else None,
        allow_private=allow_private,
        allow_keys=allow_keys,
    )
    return {
        **rec,
        "url": share_url(base, rec["token"]),
        "links": share_links(base, rec["token"], feedback=feedback),
    }


class OtherTitleError(ValueError):
    """The document (or group) to share does not have the title that was expected."""


def _title_words(text: str) -> list[str]:
    """A title's words, for a comparison that forgives what speech and typing change.

    Case goes, and the accents of Latin letters; not the marks of other scripts, nor ``+``
    and ``#``, which make another word.

    >>> _title_words("Résumé: C++") == _title_words("resume c++") != _title_words("resume c#")
    True
    """
    kept, latin = [], False
    for c in unicodedata.normalize("NFD", text):
        if unicodedata.combining(c):
            if not latin:
                kept.append(c)
            continue
        latin = "LATIN" in unicodedata.name(c, "")
        kept.append(c)
    plain = unicodedata.normalize("NFC", "".join(kept)).casefold()
    words = "".join(
        c if c.isalnum() or c in "+#" or unicodedata.category(c)[0] == "M" else " "
        for c in plain
    )
    return words.split()


def linked_scope(
    read_text: Callable[[str, str], str],
) -> Callable[[Mapping[str, Any]], list[str]]:
    """``meta -> files``: a document's page and what it shows or links to, page after page.

    A file nothing points at stays out. A document that is not a page goes whole: a folder
    (which shows the list of its files), a gallery, a recording and its transcript, a pdf.
    """

    def files_of(meta: Mapping[str, Any]) -> list[str]:
        files, main = list(meta.get("files", [])), meta["main"]
        if (meta.get("kind") or kind_of(main)) not in ("md", "html"):
            return files
        keep, to_read = {main}, [main]
        while to_read:
            rel = to_read.pop()
            try:
                text = read_text(meta["id"], rel)
            except (KeyError, OSError, ValueError):  # a picture, or not there
                continue
            from_dir = rel.rpartition("/")[0]
            found = set(references(text, kind_of(rel), from_dir=from_dir)["files"])
            fresh = [f for f in files if f in found - keep]
            keep.update(fresh)
            to_read += fresh
        return [f for f in files if f in keep]

    return files_of


class GroupShareError(ValueError):
    """A group was given where one document was to be shared."""


def _refuse_group(store, ref: str) -> None:
    check_id(ref)
    try:
        store.meta(ref)
    except KeyError:
        n = len(store.group(ref).get("docs") or ())
        raise GroupShareError(
            f"refused: {ref} is a group of {n} documents, not one document. "
            "Nothing was shared."
        ) from None


def _refuse_other_title(store, ref: str, expected: str) -> None:
    """Refuse unless ``expected`` is ``ref``'s whole title (case, accents and punctuation aside)."""
    check_id(ref)
    try:
        title = store.meta(ref).get("title")
    except KeyError:
        title = store.group(ref).get("title")
    want, have = _title_words(expected), _title_words(title or "")
    same = bool(want) and want == have
    if (
        not same and expected.strip() != (title or "").strip()
    ):  # a title of symbols only
        raise OtherTitleError(
            f"refused: {ref} is titled {title or '(none)'!r}, not {expected!r}. "
            "Nothing was shared."
        )


class _TargetTexts(MutableMapping):
    """The files of ``shares/`` under the data root as a mapping of text, through the
    store's :class:`~annals.target.Target` (so it works over ssh). Reading a file that
    cannot be read is a ``KeyError``; records are never deleted (a revoke leaves a
    tombstone).
    """

    def __init__(self, target, folder: str = SHARES):
        self.target, self.folder = target, folder

    def __getitem__(self, name: str) -> str:
        try:
            return self.target.read_text(f"{self.folder}/{name}")
        except (OSError, RuntimeError, ValueError):  # ValueError: outside the root
            raise KeyError(name) from None

    def __setitem__(self, name: str, text: str) -> None:
        self.target.write_text(f"{self.folder}/{name}", text)

    def __delitem__(self, name: str) -> None:
        raise TypeError("share records are never deleted; revoke the link instead")

    def __iter__(self) -> Iterator[str]:
        return iter(self.target.list_files(self.folder))

    def __len__(self) -> int:
        return sum(1 for _ in self)


def _is_share_record(rec: dict[str, Any]) -> bool:
    """A record without its scope grants nothing: the link is then missing."""
    return isinstance(rec.get("docs"), dict) and isinstance(rec.get("root"), dict)


def _share_records(target) -> JsonRecords:
    """The share records, ``shares/<token>.json`` under the data root, as a mapping."""
    return JsonRecords(
        _TargetTexts(target), valid=_is_share_record, deletable=False, indent=1
    )


#: the tag that keeps a document out of a share unless the share is made with ``allow_private``
PRIVATE_TAG = "private"


def said_private(titles: list[str]) -> str:
    """Which documents were refused, and why, for every surface that hands documents out."""
    named = ", ".join(repr(safe_name(str(t))) for t in titles[:3]) + (
        f" and {len(titles) - 3} more" if len(titles) > 3 else ""
    )
    return (
        f"{named} {'is' if len(titles) == 1 else 'are'} tagged '{PRIVATE_TAG}' (by the "
        "owner, or by the publisher: that tag still counts after a retag), or made from a "
        "document that is"
    )


def private_among(
    store: DocStore,
    doc_ids: Iterable[str],
    owners: Iterable[Mapping[str, Any]],
    *,
    read=None,
) -> list[dict[str, Any]]:
    """The metas of those of ``doc_ids`` that are tagged :data:`PRIVATE_TAG` by the owner
    (``owners``: each place the owner's tags may be) or the publisher, or that carry the
    text of one that is: a combined document, an overview
    (:func:`annals.store.made_from`). ``read`` is a :func:`annals.store.meta_reader` to
    share between calls."""
    owners, out, read = list(owners), [], read or meta_reader(store)
    for doc_id in doc_ids:
        try:
            meta = store.meta(doc_id)
        except (KeyError, ValueError):
            continue
        if is_private(store, meta, owners, read=read):
            out.append({**meta, "id": doc_id})  # as asked: a hand-edited one may differ
    return out


def is_private(
    store: DocStore,
    meta: dict[str, Any],
    owners: Iterable[Mapping[str, Any]],
    *,
    read=None,
) -> bool:
    """Whether the document of ``meta`` is private, as :func:`private_among` says it."""
    from annals.records import closing_tags

    return bool(closing_tags(store, meta, owners, skip=(PRIVATE_TAG,), read=read))


def _reading_once(store: DocStore) -> DocStore:
    """``store`` as it is for one judgement: the meta of a document is read once."""
    once, seen = copy.copy(store), {}

    def meta(doc_id: str, *, settle: bool = True) -> dict[str, Any]:
        if (doc_id, settle) not in seen:
            seen[doc_id, settle] = store.meta(doc_id, settle=settle)
        return dict(seen[doc_id, settle])

    once.meta = meta
    return once


def withdrawn_among(store: DocStore, doc_ids: Iterable[str]) -> list[str]:
    """Those of ``doc_ids`` that were made from a document withdrawn since
    (:func:`annals.store.withdrawn_from`)."""
    out, read = [], meta_reader(store)
    for doc_id in doc_ids:
        try:
            meta = store.meta(doc_id)
        except (KeyError, ValueError):
            continue
        if withdrawn_from(store, meta, read=read):
            out.append(doc_id)
    return out


def refuse_withdrawn(store: DocStore, meta: dict[str, Any], *, read=None) -> None:
    """``ValueError`` when ``meta`` was made from a document withdrawn since."""
    if gone := withdrawn_from(store, meta, read=read):
        raise ValueError(said_withdrawn(meta, gone))


def said_withdrawn(meta: Mapping[str, Any], gone: Iterable[str]) -> str:
    """Why a document made from ``gone`` is not handed out, and the way on."""
    return (
        f"refused: {safe_name(str(meta.get('title') or meta['id']))!r} was made from {', '.join(gone)}, "
        "which is in the bin, or not here any more, or cannot be read. Restore that one, or make this one "
        "again from the others; if this is a copy, copy it here again."
    )


def _heeds_private(record: Mapping[str, Any]) -> bool:
    """Whether a link closes on what became private: not one made with ``allow_private``,
    nor one from before links recorded that."""
    return record.get("allow_private") is False


class PrivateShareError(ValueError):
    """A share would reach documents tagged :data:`PRIVATE_TAG` and was not made with ``allow_private``.

    ``reason`` says what was refused and why; each surface words the way past it (the
    message adds the command line's and the API's).
    """

    def __init__(self, titles: list[str]):
        self.titles = titles
        self.reason = f"refused: {said_private(titles)}, and a share hands out everything it reaches."
        super().__init__(
            f"{self.reason} To share anyway: --allow-private (command line), "
            "allow_private (API, MCP)."
        )


def tags_through(target) -> dict[str, list[str]]:
    """The owner's tags under ``target``'s root, read once through the target (over ssh too).

    No tag file is no tags; a file that cannot be read or is not a JSON object is a
    ``ValueError``, so a guard that needs the tags refuses rather than passes (the tag
    store itself reads a damaged file as empty). So is a damaged file that was set aside:
    the tag store does that when a tag is next written, and the file that takes its place
    holds none of the tags that kept documents private. An entry that is not a list of text
    tags is skipped, as the tag store skips it.
    """
    from annals.jsonstore import DAMAGED_SUFFIX
    from annals.tags import TAGS_DIR, TAGS_FILE, is_tag_list

    rel = f"{TAGS_DIR}/{TAGS_FILE}"
    # what to do next is the caller's to say (share again; a read token's gate, nothing)
    fix = "; repair that file"
    try:
        aside = f"{TAGS_FILE}{DAMAGED_SUFFIX}"  # and .2, .3: one for each accident
        if left := [f for f in target.list_files(TAGS_DIR) if f.startswith(aside)]:
            rel = f"{TAGS_DIR}/{left[0]}"
            fix = (
                f", under the data root; put its tags back in {TAGS_FILE} (what was "
                "tagged since is there), then move it away"
            )
            raise ValueError(
                "a damaged tag file was set aside, and its tags do not count"
            )
        if not target.exists(rel):
            if target.exists(TAGS_DIR) and TAGS_DIR not in target.list_dirs(""):
                raise ValueError(f"{TAGS_DIR} is not a folder")
            return {}
        data = json.loads(target.read_text(rel))
    except (OSError, RuntimeError, ValueError) as e:
        raise TagFileError(
            f"cannot read the owner's tags ({rel}): {e}{fix}", kind=type(e).__name__
        ) from e
    if not isinstance(data, dict):
        raise TagFileError(
            f"cannot read the owner's tags ({rel}): not a JSON object{fix}",
            kind="not a JSON object",
        )
    return {str(k): v for k, v in data.items() if is_tag_list(v)}


class TagFileError(ValueError):
    """The owner's tag file could not be read. ``kind`` names the cause by its type, not
    its text (ssh's stderr differs between attempts), so a caller that logs once per
    cause logs once for one failing file (#228)."""

    def __init__(self, message: str, *, kind: str):
        super().__init__(message)
        self.kind = kind


#: A guard says a cause of refusing again only after this long.
LOG_AGAIN_S = 3600.0


class SaidLately:
    """Which causes were logged lately, so that one that comes and goes is said once in a while.

    >>> now = [0.0]
    >>> said = SaidLately(again_s=10, clock=lambda: now[0])
    >>> said.due("a"), said.due("b"), said.due("a")
    (True, True, False)
    >>> now[0] = 10.0
    >>> said.due("a")
    True
    """

    def __init__(
        self,
        *,
        again_s: float = LOG_AGAIN_S,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._again_s, self._clock = again_s, clock
        self._at: dict[str, float] = {}

    def due(self, cause: str) -> bool:
        now, last = self._clock(), self._at.get(cause)
        if last is not None and now - last < self._again_s:
            return False
        self._at[cause] = now
        return True


#: How often a document that reads as private for the first time is asked about again.
SWAP_TRIES = 3

DFLT_TAGS_TTL_S = 2.0  # how stale a guard's read of the owner's tag file may be


def tags_reader(
    target, *, ttl_s: float = DFLT_TAGS_TTL_S, clock: Callable[[], float] | None = None
) -> Callable[..., Mapping[str, tuple[str, ...]]]:
    """A function giving :func:`tags_through` ``target``, read at most once per ``ttl_s`` seconds.

    For a guard asked about many documents per request (a read token's listing): one read
    of the tag file, here or over ssh, serves them all, and a retag made on another machine
    counts within ``ttl_s``. A file that cannot be read is the same ``ValueError`` on every
    call until it is read again, so the guard refuses for that long rather than passes.
    ``read(fresh=True)`` reads it now, whenever it was read last.
    ``clock`` gives monotonic seconds (tests pin it). The mapping is read-only and so is
    each tag list in it (a tuple), since one read serves every caller.
    """
    clock = clock or time.monotonic
    lock = threading.Lock()
    last: list[tuple[float, Mapping | TagFileError]] = []

    def read(*, fresh: bool = False) -> Mapping[str, tuple[str, ...]]:
        with lock:
            now = clock()
            if fresh or not last or now - last[0][0] > ttl_s:
                try:
                    got: Mapping | TagFileError = MappingProxyType(
                        {k: tuple(v) for k, v in tags_through(target).items()}
                    )  # one read serves every caller: none may change it, nor a list in it
                except TagFileError as e:
                    got = e
                last[:] = [(now, got)]
            got = last[0][1]
        if isinstance(got, TagFileError):
            raise TagFileError(str(got), kind=got.kind) from got
        return got

    return read


@dataclass(frozen=True)
class _Closed:
    """The closed documents among those asked about, and what each said then."""

    ids: frozenset[str] = frozenset()
    at: Mapping[str, Any] = field(default_factory=dict)


class _Answers:
    """An answer per question, kept for ``ttl_s`` from when it was ready. Of many who ask
    the same at once, one works it out and the others wait for it; other questions go on.

    >>> kept, asked = _Answers(ttl_s=60), []
    >>> [kept.get("q", lambda last: asked.append(last) or 7) for _ in range(3)], asked
    ([7, 7, 7], [None])
    """

    def __init__(self, *, ttl_s: float, most: int = 500):
        self.ttl_s, self.most = ttl_s, most
        self._lock = threading.Lock()
        self._cells: dict[Any, list] = {}  # question: [its lock, ready at, answer]

    def get(
        self,
        question,
        work_out: Callable[[Any], Any],
        *,
        fits: Callable[[Any], bool] = lambda answer: True,
    ):
        """The answer; ``work_out(last)`` gives it anew, ``last`` being the one before, when
        that has grown old or no longer ``fits``."""
        with self._lock:
            if question not in self._cells and len(self._cells) >= self.most:
                self._cells.clear()
            cell = self._cells.setdefault(question, [threading.Lock(), None, None])
        with cell[0]:
            old = cell[1] is None or time.monotonic() - cell[1] >= self.ttl_s
            if old or not fits(cell[2]):
                cell[2] = work_out(cell[2])
                cell[1] = time.monotonic()
            return cell[2]


def _title(meta: dict[str, Any] | None) -> str:
    return str((meta or {}).get("title") or "")


class Shares:
    """Create, read, list and revoke shares of a :class:`DocStore`'s documents.

    What a share reaches (its scope) is decided here; the link itself is ``links``, a
    :class:`caplinks.CapabilityLinks` over the records under ``shares/``. ``hasher``
    hashes link passwords (stdlib scrypt by default); ``clock`` returns the current UTC
    ``datetime`` (tests pin it). To find documents tagged :data:`PRIVATE_TAG`, each share
    reads the owner's tag file through the target (:func:`tags_through`: here or over ssh,
    and a damaged file refuses the share), and ``tags`` as well when given (the API's own
    store, which may hold tags not written to that file).
    """

    def __init__(
        self,
        store: DocStore,
        *,
        hasher: PasswordHasher | None = None,
        clock: Callable[[], datetime] = now_utc,
        tags: Mapping[str, list[str]] | None = None,
        ttl_s: float = DFLT_TAGS_TTL_S,
        scan: Scanner | None = None,
    ):
        """Keep shares of ``store``'s documents; ``hasher`` checks share passwords, ``clock`` gives the current time (replaced in tests) and ``ttl_s`` is how long a link may still open a document that was just made private. ``scan`` finds what looks like a key in a text (:func:`annals.keys.default_scanner`)."""
        self.store = store
        self.clock = clock
        self._tags = tags
        self._scan = scan
        # half each: an answer may rest on tags read that long before it
        self._tag_file = tags_reader(store.target, ttl_s=ttl_s / 2)
        self._answers = _Answers(ttl_s=ttl_s / 2)
        self._said = (
            SaidLately()
        )  # the tag file's read errors, each logged once a while
        self.links = CapabilityLinks(
            _share_records(store.target), hasher=hasher, clock=clock
        )

    def _owner_tags(self) -> list[Mapping[str, list[str]]]:
        """Every place the owner's tags may be: the tag file under the data root, read afresh
        through the target (it may change on another machine), and the store given."""
        given = [self._tags] if self._tags is not None else []
        try:
            return [tags_through(self.store.target), *given]
        except TagFileError as e:
            raise TagFileError(f"{e}, then share again", kind=e.kind) from e

    def private(self, doc_ids: Iterable[str], *, read=None) -> list[dict[str, Any]]:
        """The metas of ``doc_ids`` a share may not reach unasked (:func:`private_among`)."""
        return private_among(self.store, doc_ids, self._owner_tags(), read=read)

    # -- what can be shared --

    def resources(self, doc_id: str) -> dict[str, Any]:
        """What the Share dialog offers for a document: its files, and the pages it links.

        ``{"main", "files": [{"rel", "kind", "size", "referenced"}], "pages": [{"id",
        "title", "kind"}]}``. ``referenced`` marks the files the page itself shows or
        links; ``pages`` are the other annals documents its text links to.
        """
        meta = self.store.meta(doc_id)
        if meta.get("in_trash"):
            raise ValueError("restore it before sharing")
        refs = {"files": [], "ids": []}
        if meta["kind"] in ("md", "html"):
            try:
                text = self.store.read_text(doc_id)
                refs = references(text, meta["kind"], from_dir=dir_of(meta["main"]))
            except (KeyError, OSError, ValueError, UnicodeDecodeError):
                pass
        sizes = meta.get("sizes", {})
        files = [
            {
                "rel": f,
                "kind": kind_of(f),
                "size": sizes.get(f),
                "referenced": f in refs["files"],
                "main": f == meta["main"],
            }
            for f in meta.get("files", [])
        ]
        pages = []
        for i in refs["ids"]:
            if i == doc_id:
                continue
            try:
                m = self.store.meta(i)
            except (KeyError, ValueError):
                continue  # a group, or a document since deleted
            if not m.get("in_trash"):
                pages.append({"id": i, "title": m.get("title"), "kind": m.get("kind")})
        return {
            "id": doc_id,
            "title": meta.get("title"),
            "main": meta["main"],
            "files": files,
            "pages": pages,
        }

    def _doc_scope(
        self,
        doc_id: str,
        include: list[str] | None,
        exclude: list[str],
        files_of: Callable[[dict[str, Any]], list[str]] | None = None,
    ) -> dict[str, list[str]]:
        meta = self.store.meta(doc_id)
        if meta.get("in_trash"):
            raise ValueError(f"{doc_id} is in the bin; restore it before sharing it")
        all_files = list(meta.get("files", []))
        if files_of is not None:  # e.g. only its pages and what they show
            allowed = set(files_of(meta)) | {meta["main"]}
            all_files = [f for f in all_files if f in allowed]
        linked: list[str] = []
        if include is None:
            chosen = all_files
        else:
            unknown = []
            chosen = []
            for x in include:
                if x in all_files:
                    chosen.append(x)
                elif re.fullmatch(ANNALS_ID, x):
                    linked.append(x)
                else:
                    unknown.append(x)
            if unknown:
                raise ValueError(
                    f"not files of {doc_id}: {unknown[:5]}; "
                    f"its files: {[safe_name(f) for f in all_files[:20]]}"
                )
        if meta["main"] in exclude:
            raise ValueError(f"{meta['main']} is the page itself; it is always shared")
        chosen = [
            f
            for f in all_files
            if (f in chosen or f == meta["main"]) and f not in exclude
        ]
        docs = {doc_id: chosen}
        for i in linked:
            m = self.store.meta(i)
            if m.get("in_trash"):
                raise ValueError(f"linked page {i} is in the bin")
            docs[i] = self._page_files(i, m)
        return docs

    def _page_files(self, doc_id: str, meta: dict[str, Any]) -> list[str]:
        """A linked page goes with what it shows, not with every file beside it."""
        shown = {meta["main"]}
        if meta["kind"] in ("md", "html"):
            try:
                text = self.store.read_text(doc_id)
                shown |= set(
                    references(text, meta["kind"], from_dir=dir_of(meta["main"]))[
                        "files"
                    ]
                )
            except (KeyError, OSError, ValueError, UnicodeDecodeError):
                pass
        return [f for f in meta.get("files", []) if f in shown]

    def _group_scope(
        self,
        gid: str,
        include: list[str] | None,
        exclude: list[str],
        files_of: Callable[[dict[str, Any]], list[str]] | None = None,
    ) -> dict[str, list[str]]:
        group = self.store.group(gid)
        docs: dict[str, list[str]] = {}
        read = meta_reader(self.store)
        for i in group["docs"]:
            if include is not None and i not in include:
                continue
            if i in exclude:
                continue
            try:
                m = self.store.meta(i)
            except (KeyError, ValueError):
                continue
            if not m.get("in_trash") and not withdrawn_from(self.store, m, read=read):
                docs[i] = list(files_of(m) if files_of else m.get("files", []))
        unknown = [i for i in (include or []) if i not in group["docs"]]
        if unknown:
            raise ValueError(f"not documents of group {gid}: {unknown[:5]}")
        if not docs:
            raise ValueError(f"group {gid} has nothing to share")
        return docs

    # -- create / read / list / revoke --

    def create(
        self,
        ref: str,
        *,
        include: Iterable[str] | None = None,
        exclude: Iterable[str] = (),
        password: str | None = None,
        expires=DFLT_EXPIRES,
        title: str | None = None,
        files_of: Callable[[dict[str, Any]], list[str]] | None = None,
        feedback: dict[str, Any] | None = None,
        allow_private: bool = False,
        allow_keys: bool = False,
    ) -> dict[str, Any]:
        """Share a document or a group (``ref`` is its id); return the record (no hash).

        A document is shared with all its files unless ``include`` names some (the page
        itself always goes); ``include`` may also name annals pages the document links
        to, which then open inside the share. A group is shared with all its documents
        unless ``include`` names some. ``exclude`` removes files (or a group's documents).
        A linked page goes with the files it shows. ``expires`` is anything
        :func:`parse_expires` reads, 7 days by default (``"never"`` for none); ``password``
        gates the link (at least ``caplinks.MIN_PASSWORD_LEN`` characters).
        ``files_of(meta)`` narrows which files of each of a group's documents go (all of
        them by default; :func:`annals.notebook.source_scope` keeps only the pages and
        what they show). ``feedback`` (``{"discuss": bool}``) makes it a feedback share
        (:mod:`annals.feedback`). A share reaching any document tagged :data:`PRIVATE_TAG`
        is refused (:class:`PrivateShareError`, before anything is written) unless
        ``allow_private``; the record returned then lists their ids in ``private`` (it is
        not stored). So is one that opens what looks like a key or a token
        (:mod:`annals.keys`), unless ``allow_keys``; the record returned says where in
        ``keys`` and, in ``unchecked``, what was not looked at (neither is stored).
        """
        check_id(ref)
        include = None if include is None else [x for x in include if x]
        exclude = [x for x in exclude if x]
        try:
            self.store.meta(ref)
            kind = "doc"
        except KeyError:
            kind = "group"
        if kind == "doc":
            docs = self._doc_scope(ref, include, exclude, files_of)
            default_title = self.store.meta(ref).get("title")
        else:
            docs = self._group_scope(ref, include, exclude, files_of)
            default_title = self.store.group(ref).get("title")
        read = meta_reader(self.store)
        private = self.private(docs, read=read)
        if private and not allow_private:
            raise PrivateShareError([m.get("title") or m["id"] for m in private])
        if kind == "doc":
            for i in docs:
                refuse_withdrawn(self.store, self.store.meta(i), read=read)
        title = title or default_title or ref
        words = [words_of(title), *(words_of(_title(read(i)), doc=i) for i in docs)]
        seen = look([*words, *files_in_docs(self.store, docs)], scan=self._scan)
        if seen.keys and not allow_keys:
            raise KeysFound(seen, opened_by="a share link opens it to others")
        fields = {
            "title": title,
            "root": {"kind": kind, "id": ref},
            "docs": docs,
            # said by who shares, so a document made private later closes (:meth:`status`)
            "allow_private": bool(allow_private),
        }
        if feedback is not None:
            fields["feedback"] = dict(feedback)
        rec = self.links.create(
            fields,
            password=password,
            expires=expires,
        )
        return {
            **rec,
            "private": [m["id"] for m in private],
            "keys": [str(k) for k in seen.keys],
            "unchecked": seen.unread,
        }

    def included(
        self, record: dict[str, Any]
    ) -> list[tuple[dict[str, Any], list[str]]]:
        """``(meta, files)`` for each document of a share still there, in the share's order.

        ``files`` are the document's files the share includes; a document deleted or in
        the bin since the link was made is left out.
        """
        out = []
        for doc_id, files in record["docs"].items():
            try:
                meta = self.store.meta(doc_id)
            except (KeyError, ValueError):
                continue
            if meta.get("in_trash"):
                continue
            allowed = set(files or [])
            out.append((meta, [f for f in meta.get("files", []) if f in allowed]))
        return out

    # -- the link itself, delegated to caplinks --

    def _in_sight(self, record: dict[str, Any] | None) -> bool:
        """Whether the store shows everything a share reaches. Over a store that hides some
        documents (:class:`annals.store.HidingStore`), a share reaching one is hidden too:
        its token would open what the store hides."""
        hides = getattr(self.store, "hides", None)
        if hides is None or not isinstance(record, dict):
            return True
        root = record.get("root") or {}
        ids = {*(record.get("docs") or {}), root.get("id")}
        return not any(hides(i) for i in ids if isinstance(i, str))

    def record(self, token: str) -> dict[str, Any] | None:
        """The stored record (hash included), revoked or not; ``None`` if there is none."""
        rec = self.links.record(token)
        return rec if self._in_sight(rec) else None

    def state_of(self, doc_ids: Iterable[str]) -> dict[str, Any]:
        """What each document says of itself now: another value, another version."""
        out = {}
        for i in doc_ids:
            try:
                out[i] = self.store.meta(i, settle=False)
            except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):  # fmt: skip
                out[i] = None
        return out

    def status(
        self, token: str, *, at: Mapping[str, Any] | None = None
    ) -> tuple[str, dict[str, Any] | None]:
        """``("ok" | "expired" | "missing", record)``; a revoked link is ``missing``.

        The record of a live link holds the documents it reaches now: those that became
        :data:`PRIVATE_TAG` since it was made are left out (by the owner, by a new version,
        or because they were made from one), and with none left, or without the document it
        was made for, the link is ``missing``. A link made with ``allow_private``, and one
        from before links recorded that, reaches them still. No link reaches what was made
        from a document that is in the bin (:func:`annals.store.withdrawn_from`).

        ``at`` (:meth:`state_of`) are the versions the caller is about to read: an answer
        kept from before one of them does not count.
        """
        state, rec = self.links.status(token)
        if not self._in_sight(rec):
            return "missing", None
        if state == "ok":
            closed = self._closed(rec["docs"], private=_heeds_private(rec), at=at)
            docs = {i: files for i, files in rec["docs"].items() if i not in closed}
            if not docs or rec["root"].get("id") in closed:
                return "missing", None
            rec = {**rec, "docs": docs}
        return state, rec

    def _closed(
        self,
        doc_ids: Iterable[str],
        *,
        private: bool,
        at: Mapping[str, Any] | None = None,
    ) -> frozenset[str]:
        """Those of ``doc_ids`` that were made from a withdrawn document or, where
        ``private`` counts, are private now (kept for a moment: a page of many images asks
        once for each)."""
        ids = frozenset(doc_ids)
        at = {i: v for i, v in (at or {}).items() if i in ids}

        def work_out(last: _Closed | None) -> _Closed:
            last = last or _Closed()
            before = self.state_of(ids) if at else {}
            # the owner's tags as they are for these versions, not for the ones before
            found = self._find_closed(ids, last.ids, private=private, fresh=bool(at))
            return _Closed(found, before)

        def fits(answer: _Closed) -> bool:
            return all(i in answer.at and answer.at[i] == v for i, v in at.items())

        return self._answers.get((ids, private), work_out, fits=fits).ids

    def _find_closed(
        self,
        ids: frozenset[str],
        last: frozenset[str] = frozenset(),
        *,
        private: bool = True,
        fresh: bool = False,
    ) -> frozenset[str]:
        """Those of ``ids`` that are closed (:meth:`_closed`); all, while nobody can read the owner's tags
        (as a read token refuses then), which is logged once per cause. One that was open
        (``last`` are those that were not) is asked about again for a moment: while a new
        version of it, or of what it was made from, goes live, the old one cannot be read."""
        try:
            owners = [self._tag_file(fresh=fresh)] if private else None
        except TagFileError as e:
            if self._said.due(e.kind):
                logging.getLogger(__name__).warning("share links are closed: %s", e)
            return ids
        if private and self._tags is not None:
            owners.append(self._tags)
        closed = self._judge(ids, owners)
        for _ in range(SWAP_TRIES):
            if not (new := closed - last):
                break
            time.sleep(SWAP_STEP_S)
            closed -= new - self._judge(new, owners)
        return closed

    def _judge(self, ids: frozenset[str], owners: list | None) -> frozenset[str]:
        """:func:`private_among` (no ``owners``: private does not count) and what was made
        from a withdrawn one; a document whose record cannot be judged is closed, alone."""
        store = _reading_once(self.store)
        try:
            closed = set(withdrawn_among(store, ids))
            if owners is not None:
                closed |= {m["id"] for m in private_among(store, ids, owners)}
            return frozenset(closed)
        except Exception:  # noqa: BLE001 -- a hand-edited record: whatever it raises
            if len(ids) == 1:
                return ids
            return frozenset().union(
                *(self._judge(frozenset([i]), owners) for i in ids)
            )

    def is_live(self, token: str) -> bool:
        """Whether ``token`` opens a share now (not revoked, not expired, in sight)."""
        return self.status(token)[0] == "ok"

    def list(self, *, all: bool = False) -> list[dict[str, Any]]:
        """Every share, newest first, without hashes; ``all`` adds revoked and expired."""
        return [r for r in self.links.list(include_inactive=all) if self._in_sight(r)]

    def with_closed(self, records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """``records`` for the owner's list, with ``closed: True`` on each link that opens
        nothing now, because what it was made for became private, or was made from a
        document that is in the bin (:meth:`status`)."""
        records = list(records)
        closed_for = {}
        for private in (True, False):
            asked = [r for r in records if _heeds_private(r) is private]
            ids = [i for r in asked for i in r["docs"]]
            closed_for[private] = self._closed(ids, private=private) if ids else ()

        def is_closed(r) -> bool:
            made_for, closed = r["root"].get("id"), closed_for[_heeds_private(r)]
            return (isinstance(made_for, str) and made_for in closed) or (
                bool(r["docs"]) and all(i in closed for i in r["docs"])
            )

        return [{**r, "closed": True} if is_closed(r) else r for r in records]

    def revoke(self, token: str) -> dict[str, Any]:
        """End a link now (idempotent). The record stays, as a tombstone, for the list."""
        if not self._in_sight(self.links.record(token)):
            raise KeyError(token)
        return self.links.revoke(token)

    def forget(self, doc_id: str) -> None:
        """No link opens ``doc_id`` any more: one made for it is revoked, and one that
        reaches others too goes on without it."""
        records = self.links.store
        for token in list(records):
            rec = self.links.record(token)
            if rec is None or rec.get("revoked") or doc_id not in rec["docs"]:
                continue
            docs = {i: files for i, files in rec["docs"].items() if i != doc_id}
            if rec["root"].get("id") == doc_id or not docs:
                self.links.revoke(token)
            else:
                records[token] = {**rec, "docs": docs}

    def check_password(self, record: dict[str, Any], password: str) -> bool:
        """Whether ``password`` opens ``record``."""
        return self.links.check_password(record, password)

    def unlock_value(self, record: dict[str, Any]) -> str:
        """The cookie value a correct password earns."""
        return self.links.unlock_value(record)

    def unlocked(
        self, record: dict[str, Any], value: str | None, *, max_age_s: int
    ) -> bool:
        """Whether a cookie value is a live unlock of this record (no password: always)."""
        return self.links.unlocked(record, value, max_age_s=max_age_s)


def dir_of(rel: str) -> str:
    """The directory part of a relative path, with its trailing slash (``""`` at the top)."""
    i = rel.rfind("/")
    return "" if i < 0 else rel[: i + 1]
