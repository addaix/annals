"""The owner's side of feedback shares: what readers commented, counted and printed.

Readers comment through annoquest (:mod:`annals.feedback`), which keeps their events beside
its server. A feedback share's page is ``<share base>/<token>/``, and annoquest derives the
content request from that URL and its site token, so nothing is stored here: :func:`comments_of`
derives the same request id and folds the events into threads.

``source`` is the seam: any ``(page_url) -> list[batch] | None`` (annoquest's event batches for that
page). The default reads annoquest's own data directory, so annals and annoquest run on the
same machine (as the viewer link already requires). A source that cannot read (no annoquest,
no secret, no data here) raises :class:`CommentsUnreadable` saying which, which is not the
same as no comments. Over an ssh target the owner's machine asks the target's own ``annals``
(:func:`annals.tools.feedback`), so the comments are read where annoquest's data is.

>>> evs = lambda *e: {"reader": "r1", "events": list(e)}
>>> ex = lambda i, c, at, **kw: {"type": "extra", "at": at, "extra": {"id": i, "comment": c, "at": at, **kw}}
>>> batches = [evs(ex("a", "hm", "2026-01-01", target={"quote": {"exact": "the text"}}),
...                ex("b", "no", "2026-01-02", parent="a"), ex("c", "bye", "2026-01-03"),
...                {"type": "remove", "at": "2026-01-04", "extra": "c"})]
>>> t = fold_threads(batches)
>>> [(x["quote"], [c["comment"] for c in x["comments"]]) for x in t], count_comments(t)
([('the text', ['hm', 'no'])], 2)
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from annals.feedback import DFLT_ANNOQUEST_DATA, ENV_ANNOQUEST_DATA

Source = Callable[[str], list[dict] | None]


class CommentsUnreadable(RuntimeError):
    """The comments cannot be read here; the message names the condition that failed and
    the value it saw (no annoquest, no secret, no data, no share address)."""


def annoquest_source(data_dir: Path | str | None = None) -> Source:
    """Read comment events from annoquest's data directory, for the page a share is served at.

    Raises :class:`CommentsUnreadable` saying why when it cannot: annoquest's server package
    is not importable by this Python, or its data directory has no secret, or cannot be read.
    """

    def read(page_url: str) -> list[dict] | None:
        try:
            from annoquest_server.content import (
                content_request_id,
                load_secret,
                site_token,
            )
            from annoquest_server.store import Store
        except ImportError as e:
            raise CommentsUnreadable(
                f"annoquest's server package is not importable by {sys.executable} ({e}): "
                "run this where annoquest-server is installed"
            ) from e
        setting = data_dir or os.environ.get(ENV_ANNOQUEST_DATA)
        root = Path(os.path.expanduser(str(setting or DFLT_ANNOQUEST_DATA)))
        if not (root / "secret").is_file():
            seen = f"{ENV_ANNOQUEST_DATA}={setting}" if setting else "the default"
            raise CommentsUnreadable(
                f"annoquest's data is not on this machine: no {root / 'secret'} ({seen})"
            )
        try:
            secret = load_secret(root)
            rid = content_request_id(page_url, site_token(secret, page_url))
            return Store(root).events(rid)
        except (OSError, ValueError, KeyError) as e:
            raise CommentsUnreadable(
                f"annoquest's data at {root} could not be read for {page_url}: {e}"
            ) from e

    return read


def _reader(batch: dict) -> str:
    """Who a batch is from, as annoquest names a reader: the signed-in identity the server
    recorded (``by``) when there is one, else the id the batch claims."""
    by = batch.get("by")
    return (by.lower() if isinstance(by, str) else "") or str(batch.get("reader") or "")


def _valid_extra(x: Any) -> bool:
    """The fields the fold reads, checked here because annoquest's ingest checks only ``id``
    and ``parent`` (its own fold drops a malformed batch; a bad one here must not raise)."""
    return (
        isinstance(x, dict)
        and isinstance(x.get("id"), str)
        and bool(x["id"])
        and isinstance(x.get("at"), str)
        and isinstance(x.get("comment"), str)
        and isinstance(x.get("rev", 0), int)
        and isinstance(x.get("target", {}), dict)
        and (x.get("parent") is None or isinstance(x["parent"], str))
    )


def _quote(x: dict) -> str | None:
    """The passage a comment is about, when it names one as text."""
    q = (x.get("target") or {}).get("quote")
    exact = q.get("exact") if isinstance(q, dict) else None
    return exact if isinstance(exact, str) else None


def fold_threads(batches: list[dict]) -> list[dict[str, Any]]:
    """Readers' comments as threads, oldest first: ``{id, quote, resolved, comments: [...]}``.

    Each comment is ``{id, reader, name, comment, at, reply}``. Like annoquest's own fold:
    comments are kept per reader (another reader cannot edit or remove yours), the highest
    ``rev`` of a comment wins, a resolve counts from the comment's author or the owner (the
    owner wins a tie), the owner's own comments are not readers', and a reply whose parent is
    gone starts its own thread. Malformed events are skipped.
    """
    mine: dict[tuple[str, str], dict] = {}  # (reader, comment id) -> extra
    removed: set[tuple[str, str]] = set()
    resolves: dict[
        tuple[str, str], tuple[str, bool, bool]
    ] = {}  # (who, id) -> (at, resolved, owner)
    names: dict[str, str] = {}
    events = sorted(
        (
            (e.get("at") if isinstance(e.get("at"), str) else "", b, e)
            for b in batches
            if isinstance(b, dict)
            for e in (b.get("events") if isinstance(b.get("events"), list) else [])
            if isinstance(e, dict)
        ),
        key=lambda t: t[0],
    )
    for at, b, e in events:
        who, owner, kind = _reader(b), b.get("role") == "owner", e.get("type")
        x = e.get("extra")
        if owner and kind != "resolve":
            continue
        if kind == "extra" and _valid_extra(x):
            old = mine.get((who, x["id"]))
            if old is None or (x.get("rev") or 0, x["at"]) >= (
                old.get("rev") or 0,
                old["at"],
            ):
                mine[(who, x["id"])] = x
        elif kind == "remove" and isinstance(x, str):
            removed.add((who, x))
        elif (
            kind == "resolve"
            and isinstance(x, str)
            and isinstance(e.get("resolved"), bool)
        ):
            key = ("", x) if owner else (who, x)
            resolves[key] = (at, e["resolved"], owner)
        elif kind == "name" and isinstance(e.get("name"), str):
            names[who] = e["name"].strip()
    live = {k: x for k, x in mine.items() if k not in removed}
    holders: dict[str, list[tuple[str, str]]] = {}
    for k in live:
        holders.setdefault(k[1], []).append(k)
    # a reply names its parent by id; an id two readers hold is ambiguous (a client sets its
    # own ids and times), so a reply to it, and an owner's resolve of it, attach to nothing
    by_id = {i: ks[0] for i, ks in holders.items() if len(ks) == 1}

    def root_of(k: tuple[str, str]) -> tuple[str, str]:
        seen = set()
        while (p := by_id.get(live[k].get("parent") or "")) and k not in seen:
            seen.add(k)
            k = p
        return k

    def resolution(k: tuple[str, str]) -> bool:
        theirs = resolves.get(k)
        owners = resolves.get(("", k[1])) if k[1] in by_id else None
        latest = max(
            (r for r in (theirs, owners) if r), key=lambda r: (r[0], r[2]), default=None
        )
        return bool(latest and latest[1])

    threads: dict[tuple[str, str], dict[str, Any]] = {}
    for k, x in sorted(live.items(), key=lambda kv: kv[1]["at"]):
        r = root_of(k)
        t = threads.setdefault(
            r,
            {
                "id": r[1],
                "quote": _quote(live[r]),
                "resolved": resolution(r),
                "comments": [],
            },
        )
        t["comments"].append(
            {
                "id": k[1],
                "reader": k[0],
                "name": names.get(k[0]) or None,
                "comment": x["comment"],
                "at": x["at"],
                "reply": k != r,
            }
        )
    for t in threads.values():  # the root first, then its replies by time
        t["comments"].sort(key=lambda c: (c["reply"], c["at"]))
    return list(threads.values())


def count_comments(threads: list[dict]) -> int:
    """How many comments (replies included) the threads hold."""
    return sum(len(t["comments"]) for t in threads)


def comments_of(
    rec: dict[str, Any], *, share_base: str | None, source: Source | None = None
) -> list[dict[str, Any]] | None:
    """The threads on a feedback share, or ``None`` when it is not one.

    The page annoquest knows the comments by is ``<share_base>/<token>/``, so ``share_base``
    must be where the share server answers. :class:`CommentsUnreadable` says why the
    comments cannot be read here (no share address, or what ``source`` raised).
    """
    from annals.share import feedback_of, share_url

    if feedback_of(rec) is None:
        return None
    url = share_url(share_base, rec["token"])
    if not url:
        raise CommentsUnreadable(
            "no share address is configured (`annals configure --share-base-url`): "
            "the comments are kept under the share's page address"
        )
    batches = (source or annoquest_source())(url)
    return None if batches is None else fold_threads(batches)


_MD_SPECIAL = "\\`*_[]<>!#|"


def _inline(text: Any) -> str:
    """Reader-chosen text as one line of plain Markdown: whitespace collapsed, markup escaped,
    so a name, time or comment can never start a line, a link, an image or html."""
    one = " ".join(str(text).split())
    return "".join("\\" + c if c in _MD_SPECIAL else c for c in one)


def comments_markdown(title: str, threads: list[dict[str, Any]]) -> str:
    """The threads as Markdown: each comment under its quote, replies indented, resolved marked.

    >>> t = [{"quote": "q", "resolved": False, "comments": [{"reader": "r", "name": "E\\n- **T**",
    ...      "at": "1\\n> x", "comment": "![](u)", "reply": False}]}]
    >>> print(comments_markdown("D", t).splitlines()[-1])
    - **E - \\*\\*T\\*\\*** (1 \\> x): \\!\\[\\](u)
    """
    n = count_comments(threads)
    lines = [
        f"# Feedback on {_inline(title)}",
        "",
        f"{n} comment{'s' if n != 1 else ''}",
        "",
    ]
    for t in threads:
        lines.append(f"> {_inline(t['quote'])}" if t["quote"] else "> (no quote)")
        if t["resolved"]:
            lines.append("> *(resolved)*")
        lines.append("")
        for c in t["comments"]:
            who = _inline(c["name"] or c["reader"][:8])
            lines.append(
                f"{'  ' if c['reply'] else ''}- **{who}** ({_inline(c['at'])}): {_inline(c['comment'])}"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
