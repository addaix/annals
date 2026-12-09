"""The owner's side of feedback shares: what readers commented, counted and printed.

Readers comment through annoquest (:mod:`annals.feedback`), which keeps their events beside
its server. A feedback share's page is ``<share base>/<token>/``, and annoquest derives the
content request from that URL and its site token, so nothing is stored here: :func:`comments_of`
derives the same request id and folds the events into threads.

``source`` is the seam: any ``(page_url) -> list[batch]`` (annoquest's event batches for that
page). The default reads annoquest's own data directory, so annals and annoquest run on the
same machine (as the viewer link already requires); no annoquest, no secret or no data makes
no comments, never an error.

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
from collections.abc import Callable
from pathlib import Path
from typing import Any

from annals.feedback import DFLT_ANNOQUEST_DATA, ENV_ANNOQUEST_DATA

Source = Callable[[str], list[dict]]


def annoquest_source(data_dir: Path | str | None = None) -> Source:
    """Read comment events from annoquest's data directory, for the page a share is served at."""

    def read(page_url: str) -> list[dict]:
        try:
            from annoquest_server.content import (
                content_request_id,
                load_secret,
                site_token,
            )
            from annoquest_server.store import Store
        except ImportError:
            return []
        root = Path(
            os.path.expanduser(
                str(
                    data_dir
                    or os.environ.get(ENV_ANNOQUEST_DATA)
                    or DFLT_ANNOQUEST_DATA
                )
            )
        )
        if not (root / "secret").is_file():
            return []
        try:
            secret = load_secret(root)
            rid = content_request_id(page_url, site_token(secret, page_url))
            return Store(root).events(rid)
        except (OSError, ValueError, KeyError):
            return []

    return read


def fold_threads(batches: list[dict]) -> list[dict[str, Any]]:
    """Readers' comments as threads, oldest first: ``{id, quote, resolved, comments: [...]}``.

    Each comment is ``{id, reader, comment, at, reply}``. The latest edit of a comment wins,
    a reader's own removal drops it, a resolve counts when its author (the comment's reader)
    made it, and the owner's own batches (``role``) are not readers' comments. A reply whose
    parent is gone starts its own thread.
    """
    extras: dict[str, dict] = {}
    removed: set[str] = set()
    resolves: dict[str, tuple[str, bool]] = {}
    events = sorted(
        (
            (e.get("at", ""), b.get("reader", ""), e)
            for b in batches
            if not b.get("role")
            for e in b.get("events", [])
        ),
        key=lambda t: t[0],
    )
    for at, reader, e in events:
        kind, x = e.get("type"), e.get("extra")
        if kind == "extra" and isinstance(x, dict) and x.get("id"):
            old = extras.get(x["id"])
            if old is None or (x.get("rev") or 0) >= (old["x"].get("rev") or 0):
                extras[x["id"]] = {"x": x, "reader": old["reader"] if old else reader}
        elif kind == "remove" and isinstance(x, str):
            removed.add((x, reader))
        elif kind == "resolve" and isinstance(x, str):
            resolves[(x, reader)] = (at, bool(e.get("resolved")))
    live = {
        i: v
        for i, v in extras.items()
        if (i, v["reader"]) not in removed  # only the author's removal counts
    }

    def root_of(i: str) -> str:
        seen = set()
        while (p := live[i]["x"].get("parent")) in live and i not in seen:
            seen.add(i)
            i = p
        return i

    threads: dict[str, dict[str, Any]] = {}
    for i, v in sorted(live.items(), key=lambda kv: kv[1]["x"].get("at", "")):
        x = v["x"]
        r = root_of(i)
        t = threads.setdefault(
            r,
            {
                "id": r,
                "quote": (((live[r]["x"].get("target") or {}).get("quote")) or {}).get(
                    "exact"
                ),
                "resolved": resolves.get((r, live[r]["reader"]), (None, False))[1],
                "comments": [],
            },
        )
        t["comments"].append(
            {
                "id": i,
                "reader": v["reader"],
                "comment": x.get("comment", ""),
                "at": x.get("at"),
                "reply": i != r,
            }
        )
    return list(threads.values())


def count_comments(threads: list[dict]) -> int:
    """How many comments (replies included) the threads hold."""
    return sum(len(t["comments"]) for t in threads)


def comments_of(
    rec: dict[str, Any], *, share_base: str | None, source: Source | None = None
) -> list[dict[str, Any]] | None:
    """The threads on a feedback share, or ``None`` when it takes none (or has no page URL)."""
    from annals.share import feedback_of, share_url

    url = share_url(share_base, rec["token"])
    if feedback_of(rec) is None or not url:
        return None
    return fold_threads((source or annoquest_source())(url))


def comments_markdown(title: str, threads: list[dict[str, Any]]) -> str:
    """The threads as Markdown: each comment under its quote, replies indented, resolved marked."""
    n = count_comments(threads)
    lines = [f"# Feedback on {title}", "", f"{n} comment{'s' if n != 1 else ''}", ""]
    for t in threads:
        lines.append(f"> {' '.join(t['quote'].split())}" if t["quote"] else "> (no quote)")
        if t["resolved"]:
            lines.append("> *(resolved)*")
        lines.append("")
        for c in t["comments"]:
            who = c["reader"][:8]
            text = " ".join(c["comment"].split())
            lines.append(f"{'  ' if c['reply'] else ''}- **{who}** ({c['at']}): {text}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
