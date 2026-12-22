"""Find what a document mentions without linking to it: the owner reads on a phone and clicks through.

A published report says "Karl asked on 10-29 in #tech-app-test" or "see owner/repo#12".
Without a link the reader has to go and find the message or the issue, often on a phone.
This module finds such mentions so ``annals publish`` can warn the author. It only warns
and never blocks: the author decides.

Two kinds, both in markdown or plain text (code spans and fenced blocks are ignored):

- ``issue``: a GitHub-style reference, ``owner/repo#12`` or a bare ``#12``, outside a link;
- ``message``: a line that points at one message (a message, a thread, a DM, a reply, a
  post, someone who asked, said or wrote, or a ``#channel``) tied to a date,
  and has no web address at all. A dated pointer to a conversation names one message, so it should be
  its permalink. Headings and date ranges ("2026-10-04 → 2026-11-07") are periods, not
  messages, and are skipped.

>>> doc = '''# Catch-up
... - Karl asked on 2026-10-29 in #tech-app-test what was missing.
... - Karl asked on [2026-10-29](https://x.slack.com/archives/C1/p1) in #tech-app-test.
... - Tracked in inoocq/meta#7 and #12.
... - Tracked in [inoocq/meta#7](https://github.com/inoocq/meta/issues/7).
... - Run `git log #3` here.
... ## Slack, 2026-10-04 → 2026-11-07
... - 574 messages from 2026-10-04 to 2026-11-07, Slack read by hand until 10-04.
... '''
>>> [(m.line, m.kind, m.ref) for m in unlinked_mentions(doc)]
[(2, 'message', 'Slack/chat message of 2026-10-29'), (4, 'issue', 'inoocq/meta#7'), (4, 'issue', '#12')]

Ordinary prose is not flagged: a colour, a date that is not tied to the conversation word, a
table row.

>>> prose = '''A base surface of #121212 and #0b0b12.
... The composition review of 2026-11-12 [19] found that the owner's reply reaches an agent.
... | library | archived, last push 2026-09-18 | can post to a URL |
... Released 2026-05-01; its documentation said nothing about this.
... '''
>>> unlinked_mentions(prose)
[]
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator, Mapping

#: a web address anywhere on a line
URL = re.compile(r"https?://\S+")
#: a markdown link or image ``[text](url)``, or an autolink ``<url>``
MD_LINK = re.compile(r"!?\[[^\]]*\]\([^)]*\)|<https?://[^>]+>")
#: an inline code span
CODE_SPAN = re.compile(r"`[^`]*`")
#: a GitHub-style issue or PR reference, qualified or bare. A bare ``#`` and six or eight
#: digits (``#121212``, ``#12121280``) is a colour far more often than an issue
ISSUE_REF = re.compile(
    r"(?<![\w/&#])(?:[A-Za-z0-9][\w.-]*/[\w.-]+#\d+|#(?!\d{6}\b|\d{8}\b)\d+)\b"
)
#: words that point at one message, and a #channel (letters, not a number)
CONVERSATION = re.compile(
    r"\b(?:message|thread|DM|e-?mail|reply|replied|post|posted|asked|said|wrote)\b"
    r"|(?<![\w&/])#[a-z][\w-]*[a-z]\b",
    re.IGNORECASE,
)
#: a date: 2026-10-29, or the short 10-29 form reports use within one year
_D = r"(?<![\d-])\b(?:\d{4}-)?(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b"
DATE = re.compile(_D)
#: a period between two dates, which names no single message
DATE_RANGE = re.compile(_D + r"\s*(?:→|->|–|—|to|-)\s*" + _D)
_W = CONVERSATION.pattern
#: how a conversation word is tied to the date of one message. Never across clause
#: punctuation (``; . |``) and never over more than a few words, so "its documentation
#: said ... released 2026-05-01" and table cells of a survey are not messages:
#: "said on <date>", "the thread from <date>"; "<date>: Karl wrote"; "Karl's <date> email"
_GAP = r"[^\w;.|]+"
MESSAGE_DATE = re.compile(
    rf"(?:{_W})(?:{_GAP}[\w'’-]+){{0,3}}{_GAP}(?P<d>{_D})(?![%\d])"
    rf"|(?:^\W*|\bon{_GAP})(?P<d2>{_D})(?:{_GAP}[\w'’-]+){{0,2}}{_GAP}(?:{_W})"
    rf"|(?P<d3>{_D}){_GAP}(?:{_W})",
    re.IGNORECASE,
)
#: how many mentions a warning lists before it says "and N more"
MAX_LISTED = 5


@dataclass(frozen=True)
class Mention:
    """One unlinked mention: the 1-based ``line``, its ``kind`` and the ``ref`` it names."""

    line: int
    kind: str
    ref: str


def _prose_lines(text: str) -> Iterator[tuple[int, str]]:
    """The lines outside fenced code blocks, numbered from 1."""
    fenced = False
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if not fenced:
            yield n, line


def _date_of_a_conversation(line: str) -> str | None:
    """The date of the first conversation word tied to a date, else None."""
    m = MESSAGE_DATE.search(DATE_RANGE.sub(" ", line))
    return m and (m.group("d") or m.group("d2") or m.group("d3"))


def unlinked_mentions(text: str) -> list[Mention]:
    """Every issue reference and dated conversation mention in ``text`` that has no link."""
    found = []
    for n, line in _prose_lines(text):
        line = CODE_SPAN.sub("", line)
        bare = MD_LINK.sub("", line)
        for m in ISSUE_REF.finditer(URL.sub("", bare)):
            found.append(Mention(n, "issue", m.group(0)))
        if line.lstrip().startswith("#") and not ISSUE_REF.match(line.lstrip()):
            continue  # a heading names a period or a subject, not one message
        if not URL.search(line):
            date = _date_of_a_conversation(bare)
            if date:
                found.append(Mention(n, "message", f"Slack/chat message of {date}"))
    return found


def unlinked_warning(text: str, *, max_listed: int = MAX_LISTED) -> str | None:
    """A one-paragraph warning naming the unlinked mentions in ``text``, or None if there are none.

    >>> print(unlinked_warning("Fixed in #4."))
    1 mention without a link (the reader clicks through from a phone): line 1 #4. Link each one: an issue or PR to its GitHub URL, a Slack/email/chat message to its permalink.
    >>> unlinked_warning("All linked: [#4](https://github.com/o/r/issues/4).") is None
    True
    """
    found = unlinked_mentions(text)
    if not found:
        return None
    listed = "; ".join(f"line {m.line} {m.ref}" for m in found[:max_listed])
    more = f"; and {len(found) - max_listed} more" if len(found) > max_listed else ""
    s = "" if len(found) == 1 else "s"
    return (
        f"{len(found)} mention{s} without a link (the reader clicks through from a phone): "
        f"{listed}{more}. Link each one: an issue or PR to its GitHub URL, "
        f"a Slack/email/chat message to its permalink."
    )


# The patterns below read a text whose escapes and codes are marks already (`_marked`), so
# a bracket they see is a bracket, and none of them has to look behind it.
#: an image, whose target is not a link; it may stand inside a link's text
_IMAGE = re.compile(r"!\[[^\[\]]{0,1000}\](?:\([^()\n]*\)|\[[^\[\]]{0,1000}\])?")
#: where a link goes: ``<b c.md>``, or a word whose brackets are in pairs, ``b_(1).md``
_ANGLED, _BARE = r"[^<>\n]*", r"(?!<)(?:[^\s()]|\([^\s()]*\))+"
_DEST = rf"(?:<(?P<angled>{_ANGLED})>|(?P<bare>{_BARE}))"
#: the space around these: over one line's end, not over an empty line
_GAP = r"[ \t]*(?:\n[ \t]*)?"
_TITLE = r"""(?:"[^"]{0,1000}"|'[^']{0,1000}'|\([^()]{0,1000}\))"""
#: a markdown link ``[text](target)``: its text may hold brackets in pairs and run over a
#: line's end, not over an empty line; a link inside it is the link, not what is around it
MD_HREF = re.compile(
    r"(?<!!)\[(?:[^\[\]\n]|\n(?![ \t]*\n)|\[[^\[\]\n]{0,300}\]"
    rf"(?!\({_GAP}(?:<{_ANGLED}>|{_BARE})(?:(?=\s){_GAP}{_TITLE})?{_GAP}\))){{0,1000}}\]"
    rf"\({_GAP}{_DEST}(?:(?=\s){_GAP}{_TITLE})?{_GAP}\)"
)
#: where a link written ``[text][label]`` goes: a line ``[label]: target``. ``[^1]:`` is a note
_DEFINED = re.compile(
    rf"^ {{0,3}}\[(?P<label>(?!\^)[^\[\]]{{1,1000}})\]:{_GAP}{_DEST}"
    rf"(?:(?=\s){_GAP}{_TITLE})?[ \t]*$",
    re.MULTILINE,
)
_LABEL = re.compile(r"\[([^\[\]]{1,1000})\](?!\()")
#: a mark written with ``\`` before it is that mark
_ESCAPED = re.compile(r"\\[!-/:-@\[-`{-~]")
_CODE_OR_ESCAPED = re.compile(rf"{_ESCAPED.pattern}|{CODE_SPAN.pattern}")


def _marked(text: str) -> tuple[str, dict[str, str]]:
    """The prose of ``text``, line for line, each escape and each inline code in it one
    character that ``text`` does not hold; and what each of these characters stands for."""
    here = set(text)
    free = (c for c in map(chr, range(0x100000, 0x10FFFE)) if c not in here)
    # the escapes first: however many codes there are, a target is read right
    marks = {f"\\{c}": next(free, "\0") for c in string.punctuation}

    def mark(m: re.Match) -> str:
        if m[0] not in marks:
            marks[m[0]] = next(free, "\0")  # past 65,534 of them, codes share one
        return marks[m[0]]

    lines = [""] * len(text.splitlines())
    for n, line in _prose_lines(text):
        lines[n - 1] = _CODE_OR_ESCAPED.sub(mark, line)
    return "\n".join(lines), {c: said for said, c in marks.items()}


def relative_links(text: str) -> list[tuple[int, str]]:
    """Every relative markdown link target in ``text``, with its line: what needs a file beside it.

    Web, mail and in-page (``#``) links are not relative; code is skipped. The target of a
    link by label (``[text][label]``) is on the line that defines the label.

    >>> relative_links('''See [inventory](01-inventory.md#top) and [site](https://x.y).
    ... [top](#top) [mail](mailto:a@b.c) [up](../notes/a.md) `[no](code.md)`''')
    [(1, '01-inventory.md#top'), (2, '../notes/a.md')]
    >>> relative_links('''[a [n] b](b_(1).md) [c](<c d.md> 'T') and [the
    ... plan][p]
    ...
    ... [p]: plan.md "The plan"
    ... [unused]: old.md''')
    [(1, 'b_(1).md'), (1, 'c d.md'), (4, 'plan.md')]
    """
    prose, marks = _marked(text)
    prose = _IMAGE.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), prose)
    used = {_label(m[1]) for m in _LABEL.finditer(_DEFINED.sub("", prose))}
    found = [(m.start(m.lastgroup), m) for m in MD_HREF.finditer(prose)]
    found += [
        (m.start(m.lastgroup), m)
        for m in _DEFINED.finditer(prose)
        if _label(m["label"]) in used
    ]
    out, n, at = [], 1, 0
    for start, m in sorted(found, key=lambda f: f[0]):
        n, at = n + prose.count("\n", at, start), start
        href = m["angled"] or m["bare"] or ""
        said = [marks[c] for c in href if c in marks]
        if not all(map(_ESCAPED.fullmatch, said)):
            continue  # a code is no part of a target
        href = "".join(marks[c][1] if c in marks else c for c in href)
        if href and not re.match(r"[a-z][a-z0-9+.-]*:|//|/|#", href, re.I):
            out.append((n, href))
    return out


def _label(text: str) -> str:
    """A label as markdown compares it: any case, any run of spaces."""
    return " ".join(text.split()).casefold()


def link_targets(text: str, *, rel: str) -> list[tuple[int, str, str]]:
    """``(line, href, target)`` for each relative link of the markdown file ``rel``: ``target``
    is the path it names, relative to the document's root (``..`` kept where it leaves it).

    >>> link_targets("[b](b.md#x) [c](../notes/c%20d.md) [top](#top)", rel="sub/a.md")
    [(1, 'b.md#x', 'sub/b.md'), (1, '../notes/c%20d.md', 'notes/c d.md')]
    >>> link_targets("[up](../../up.md)", rel="a.md")
    [(1, '../../up.md', '../../up.md')]
    """
    import posixpath
    from urllib.parse import unquote

    out = []
    for n, href in relative_links(text):
        path = unquote(href.split("#")[0].split("?")[0])
        if path:
            target = posixpath.normpath(posixpath.join(posixpath.dirname(rel), path))
            out.append((n, href, target))
    return out


#: at most this many markdown files of a document, and this many bytes of them, are read
#: for links to other documents on each view (a 13 MB folder took half a second otherwise)
PATH_LINK_MAX_FILES = 20
PATH_LINK_MAX_BYTES = 1_000_000


def link_paths(
    texts: Mapping[str, str],
    *,
    folders: Iterable[str],
    own: Iterable[str] = (),
    skip: Iterable[str] = (),
) -> dict[str, list[str]]:
    """``{target: [absolute path, ...]}`` for the relative links of a document's markdown files.

    ``texts`` maps each file (relative to the document's root) to its text, ``folders`` are
    the names of where that root was on the publishing machine
    (:func:`annals.store.source_dirs`: one path for each). A target that is a file of the
    document itself (``own``) or in ``skip`` is left out.

    >>> link_paths({"sub/a.md": "[b](b.md) [c](../../notes/c.md) [me](a.md)"},
    ...            folders=["/w"], own=["sub/a.md"])
    {'sub/b.md': ['/w/sub/b.md'], '../notes/c.md': ['/notes/c.md']}
    """
    import posixpath

    own, skip, folders = set(own), set(skip), list(folders)
    out = {}
    for rel, text in texts.items():
        for _, _, target in link_targets(text, rel=rel):
            if target not in own and target not in skip and target not in out:
                out[target] = [
                    posixpath.normpath(posixpath.join(f, target)) for f in folders
                ]
    return out


def path_links(
    store,
    meta: dict,
    *,
    skip: Iterable[str] = (),
    max_files: int = PATH_LINK_MAX_FILES,
    max_bytes: int = PATH_LINK_MAX_BYTES,
) -> dict[str, dict[str, str]]:
    """The documents the relative links of ``meta``'s markdown name by where they were published.

    A link in ``a.md`` to ``b.md`` or ``../notes/c.md`` names a file beside it on the
    publishing machine. When that file was published as a document of its own (another
    call, no shared group), this maps the link's target (relative to the document's root,
    ``..`` kept; :func:`link_targets`) to ``{"id", "file"?}``
    (:meth:`annals.store.DocStore.published_from`, same host only), so the page can open
    it. Targets that are the document's own files or in ``skip`` (already resolved) are not
    looked up, and the store is listed only when one is left. When a target has several
    names (the folder by its link and by its real path), the newest document published from
    any of them wins. At most ``max_files`` markdown files and ``max_bytes`` of them are read,
    by the sizes ``meta`` records or, for a document that recorded none, the files' own sizes;
    a file whose size cannot be told is not read. ``store`` is a
    :class:`~annals.store.DocStore` (any that hides documents never names one).
    """
    from annals.store import kind_of, source_dirs

    folders, host = source_dirs(meta), (meta.get("source") or {}).get("host")
    if not folders or not host:
        return {}
    files, sizes = meta.get("files", []), dict(meta.get("sizes") or {})
    markdown = [f for f in files if kind_of(f) == "md"][:max_files]
    if unsized := [f for f in markdown if f not in sizes]:
        try:
            sizes.update(store.file_sizes(meta["id"], unsized))
        except (KeyError, OSError, RuntimeError, ValueError):
            pass  # left unread
    texts, budget = {}, max_bytes
    for rel in markdown:
        if rel not in sizes or sizes[rel] > budget:
            continue
        try:
            texts[rel] = store.read_text(meta["id"], rel)
        except (KeyError, OSError, ValueError):
            continue
        budget -= sizes[rel]
    wanted = link_paths(texts, folders=folders, own=files, skip=skip)
    if not wanted:
        return {}
    found = store.published_from(host, {p for ps in wanted.values() for p in ps})
    me = {meta["id"], meta.get("version_of"), meta.get("replaces")}
    out = {}
    newest = {p: n for n, p in enumerate(found)}  # found is newest document first
    for target, paths in wanted.items():
        named = min(
            (p for p in paths if p in found), key=newest.__getitem__, default=None
        )
        hit = found[named] if named else None
        if hit and hit["id"] not in me:
            out[target] = hit
    return out


def unresolved_links(
    text: str,
    *,
    rel: str,
    files: Iterable[str],
    siblings: Iterable[str] = (),
    grouped: bool = True,
    elsewhere: Iterable[str] = (),
    is_dir: Callable[[str], bool] | None = None,
) -> list[str]:
    """What is wrong with the relative links of the markdown file ``rel``, one line each.

    ``files`` are the files of its own document, ``siblings`` the names of the files
    published beside it as documents of their own. A link to a sibling opens it only when
    they share a group, so without ``grouped`` it is reported too; a link to neither leads
    nowhere, unless its target (as :func:`link_targets` gives it) is in ``elsewhere``: a
    document published from that very file, which the page opens whatever the groups.
    A link to a folder is said to be one: written as one (``sub/``, ``..``), or, where
    ``is_dir`` can tell (given the target, it says whether it is a folder on disk: the
    publish step, which has the files), with no trailing slash (``[x](sub)``).

    >>> text = "[a](a.md) [img](fig.png) [gone](missing.md)"
    >>> unresolved_links(text, rel="s.md", files=["s.md", "fig.png"], siblings=["a.md"])
    ['line 1 missing.md: no such file in this document or among those published with it (if missing.md is not published yet, publish it too)']
    >>> unresolved_links("[a](a.md)", rel="s.md", files=["s.md"], siblings=["a.md"], grouped=False)
    ['line 1 a.md: a.md is published as its own document; publish them with --group (or --add-to) so the link opens it']
    >>> unresolved_links("[x](sub)", rel="s.md", files=["s.md"], is_dir=lambda t: t == "sub")[0][:33]
    'line 1 sub: a link to a folder; t'
    """
    import posixpath
    from urllib.parse import unquote

    own, sibs, found = set(files), set(siblings), set(elsewhere)
    sib_names = sibs | {posixpath.basename(s) for s in sibs}
    problems = []
    for n, href, target in link_targets(text, rel=rel):
        if target in own or target in found:
            continue
        if target in sib_names or posixpath.basename(target) in sib_names:
            if not grouped:
                problems.append(
                    f"line {n} {href}: {posixpath.basename(target)} is published as its own "
                    "document; publish them with --group (or --add-to) so the link opens it"
                )
            continue
        path = unquote(
            href.split("#")[0].split("?")[0]
        )  # as the target is read: %2E%2E is ..
        if (
            path.endswith("/")
            or posixpath.basename(path) in ("..", ".")
            or (is_dir is not None and is_dir(target))
        ):
            problems.append(
                f"line {n} {href}: a link to a folder; the page opens files only "
                "(link to a file in it, its index.md say)"
            )
            continue
        problems.append(
            f"line {n} {href}: no such file in this document or among those published with it "
            f"(if {posixpath.basename(target)} is not published yet, publish it too)"
        )
    return problems
