"""The glance check: a long markdown page with no picture, nothing folded and few links.

A page is often read on a phone, between two other things. :func:`glance_warning` counts what
helps such a reader in the text of a markdown document, and says so in one line when a long
one has none of it: no picture (an image, a table, a diagram, a video), no ``<details>``, and
hardly a link. All three together, so a page that helps its reader in any way is left alone:
a warning nobody needed costs more than one that is missing.

It is a warning, never a gate; it repeats counts only, no word of the document. A page that is
not meant to be taken in at a glance (a transcript, a draft of a message) says so in a comment
anywhere, with its reason: ``<!-- glance: off: a transcript -->``.
"""

from __future__ import annotations

import re

#: words on show from which a page is long
LONG_PAGE_WORDS = 600
#: fewer links than this for every hundred words are few
FEW_LINKS_PER_100_WORDS = 0.7

_OFF = re.compile(r"<!--\s{0,9}glance:\s{0,9}off\b", re.I)
#: a line that opens or closes fenced code, in a list or a quote too; one with a backtick
#: after its backticks is a line that starts with inline code
_FENCE = re.compile(
    r"\s*(?:(?:>|[-*+]\s|\d{1,9}[.)]\s)\s*)*(`{3,}(?!`|.*`)|~{3,})\s*\{?([\w-]*)"
)
_DIAGRAMS = frozenset({"mermaid", "dot", "graphviz", "plantuml", "svg", "vega", "vega-lite"})  # fmt: skip
_PICTURE = re.compile(
    r"!\[|<(?:img|svg|picture|figure|video|audio|iframe|canvas|table)\b", re.I
)
_FOLD = re.compile(r"<details\b", re.I)
_LINK = re.compile(r"\]\(|\]\[|^ {0,3}\[[^\]\n]{1,200}\]:|<a\s|(?<![(\"'\w])https?://", re.I | re.M)  # fmt: skip
_ADDRESS = re.compile(r"\b(?:https?|data):\S+", re.I)
_TAG = re.compile(r"<[^<>]{1,2000}>")


def glance_warning(
    text: str,
    *,
    long_page: int = LONG_PAGE_WORDS,
    few_links: float = FEW_LINKS_PER_100_WORDS,
) -> str | None:
    """What makes a markdown text hard to take in at a glance, in one line, or ``None``.

    >>> glance_warning("word " * 700)
    'hard to take in at a glance: 700 words with no picture, table or diagram, nothing folded and 0 links'
    >>> glance_warning("word " * 700 + "![The map](map.png)") is None
    True
    """
    if _OFF.search(text):
        return None
    prose, diagram = _prose(text)
    if diagram or _PICTURE.search(prose) or _FOLD.search(prose):
        return None
    links = len(_LINK.findall(prose))
    said = _TAG.sub(" ", _ADDRESS.sub(" ", prose)).split()
    words = sum(any(c.isalnum() for c in word) for word in said)
    if words < long_page or links * 100 >= few_links * words:
        return None
    return (
        f"hard to take in at a glance: {words} words with no picture, table or diagram, "
        f"nothing folded and {links} link{'' if links == 1 else 's'}"
    )


def _prose(text: str) -> tuple[str, bool]:
    """``text`` without its front matter, comments and fenced code, and whether it holds a
    table or a fenced diagram. One pass, whatever the text: it runs at every publish.

    >>> _prose("a <!-- b --> c\\n```py\\nd\\n```\\ne")
    ('a  c\\ne', False)
    >>> _prose("| a | b |\\n|---|---|")[1], _prose("- ```mermaid\\n  x\\n  ```")[1]
    (True, True)
    """
    if text.startswith("---\n"):
        text = text[4:].partition("\n---\n")[2] or text
    first, *rest = text.split("<!--")
    parts = [(part, *part.partition("-->")[1:]) for part in rest]
    text = first + "".join(after if end else part for part, end, after in parts)
    kept, fence, drawn = [], "", False
    for line in text.splitlines():
        mark = _FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2]:
                fence = ""
        elif mark:
            fence = mark[1]
            drawn = drawn or mark[2].lower() in _DIAGRAMS
        else:
            kept.append(line)
            drawn = drawn or ("|" in line and "-" in line and not line.strip(" \t|:->"))
    return "\n".join(kept), drawn
