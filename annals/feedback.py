"""Feedback shares: a share link whose readers can highlight and comment, through annoquest.

A share made with ``feedback`` (:func:`annals.share.make_share`) is still an ordinary share:
same token, scope, filter, expiry, password and revocation. What it adds:

- ``<share link>/feedback``, the link to hand over. The share server answers it with a
  redirect to an annoquest viewer that frames the shared page. The annoquest link carries
  a token signed with annoquest's own secret, which lives on the server beside it, so the
  link is minted there, when it is opened, never where the share was made (a CLI on
  another machine has no secret). A revoked or expired share has no ``/feedback``.
- the shared page of such a link loads annoquest's in-page agent, and may be framed by the
  viewer (``frame-ancestors``); it stays sandboxed, so it holds nothing a reader could lose:
  drafts, the outbox and the event log are the viewer's.

Reviewers see only their own comments unless the share was made with ``discuss``: then
every reader of the link is in one annoquest group (named after the share), and they see
and answer each other's comments.

The settings are :class:`FeedbackSettings`; :func:`feedback_settings` reads them from the
environment. ``linker`` is the seam: any ``(page_url, *, group) -> str | None``.

>>> s = FeedbackSettings(viewer="https://v.example/annoquest/", agent="https://v.example/annoquest/agent.js",
...                      linker=lambda url, *, group: f"{s.viewer}?content={url}&g={group}")
>>> s.frame_ancestors, s.script_origin
('https://v.example', 'https://v.example')
>>> s.link("https://h/x/tok/", group=None)
'https://v.example/annoquest/?content=https://h/x/tok/&g=None'
"""

from __future__ import annotations

import base64
import hashlib
import html
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

#: where the annoquest viewer answers (its page, ending in ``/``)
ENV_VIEWER = "ANNALS_FEEDBACK_VIEWER"
#: the in-page agent script; by default ``agent.js`` beside the viewer
ENV_AGENT = "ANNALS_FEEDBACK_AGENT"
#: annoquest's data directory, where its signing secret is (annoquest's own variable)
ENV_ANNOQUEST_DATA = "ANNOQUEST_SERVER_DATA_DIR"
DFLT_ANNOQUEST_DATA = "~/.local/share/annoquest/server"
#: the agent's file name beside the viewer, when ``ANNALS_FEEDBACK_AGENT`` is not set
AGENT_FILE = "agent.js"
GROUP_PREFIX = "annals-"


class Linker(Protocol):
    def __call__(self, page_url: str, *, group: str | None) -> str | None: ...


def _origin(url: str) -> str:
    u = urlsplit(url)
    return f"{u.scheme}://{u.netloc}"


@dataclass(frozen=True)
class FeedbackSettings:
    """Where readers give feedback: the viewer, the agent script, and how links are minted."""

    viewer: str
    agent: str
    linker: Linker

    @property
    def frame_ancestors(self) -> str:
        """The origin allowed to frame a feedback share's page (the viewer's)."""
        return _origin(self.viewer)

    @property
    def script_origin(self) -> str:
        """The origin the agent script is loaded from."""
        return _origin(self.agent)

    @property
    def script_source(self) -> str:
        """The agent's own URL as a CSP source: that one script, not its whole origin."""
        return self.agent.replace(";", "%3B").replace(",", "%2C").replace(" ", "%20")

    def link(self, page_url: str, *, group: str | None) -> str | None:
        """The annoquest link for a shared page, or ``None`` when none can be made here."""
        return self.linker(page_url, group=group)

    def agent_tag(self) -> str:
        """The ``<script>`` that loads the in-page agent (a classic script, run after parsing)."""
        return f'<script src="{html.escape(self.agent, quote=True)}" defer></script>'

    def page_csp(self, csp: str, *, sandbox: str | None = None) -> str:
        """``csp`` for a feedback share's page: the viewer may frame it, the agent may load.

        ``frame-ancestors`` becomes the share's own pages and the viewer (``'self'`` too,
        since the share's interactive view frames its own html). A policy that limits
        scripts (``script-src``, ``script-src-elem``, else ``default-src``) gets the agent's
        own URL added, and loses a ``'none'``; ``sandbox`` (the flags, e.g.
        ``"allow-scripts"``) is added when the policy has none, so a page that ran no script
        before runs the agent in an opaque origin, never as the share host.

        >>> s = FeedbackSettings("https://v.example/aq/", "https://v.example/aq/agent.js", None)
        >>> s.page_csp("Default-Src 'none'; Script-Src 'none'; frame-ancestors 'none'")
        "Default-Src 'none'; Script-Src https://v.example/aq/agent.js; frame-ancestors 'self' https://v.example"
        """
        parts = [p.strip() for p in csp.split(";") if p.strip()]

        def name(p):
            return p.split()[0].lower()

        def add_agent(p):
            head, *sources = p.split()
            sources = [x for x in sources if x.lower() != "'none'"]
            return " ".join([head, *sources, self.script_source])

        names = {name(p) for p in parts}
        script_names = {"script-src", "script-src-elem"} & names
        out = [p for p in parts if name(p) != "frame-ancestors"]
        out = [add_agent(p) if name(p) in script_names else p for p in out]
        if not script_names and "default-src" in names:
            out.append(f"script-src {self.script_source}")
        out.append(f"frame-ancestors 'self' {self.frame_ancestors}")
        if sandbox and "sandbox" not in names:
            out.insert(0, f"sandbox {sandbox}")
        return "; ".join(out)


def with_agent(body: bytes, tag: str) -> bytes:
    """``body`` (an html page) with ``tag`` at its very end.

    Html parsers put what follows ``</body></html>`` into the body, so the end is the one
    place that is never inside the page's own script, style or comment text (a ``</body>``
    can be, in a string a script writes).

    >>> with_agent(b"<p>x</p></body></html>", "<s>")
    b'<p>x</p></body></html>\\n<s>\\n'
    """
    return body + b"\n" + tag.encode("utf-8") + b"\n"


def discussion_group(token: str) -> str:
    """The annoquest group of a share made with ``discuss``: one per share, named by a hash
    of its token, so the viewer's store never holds the link itself.

    >>> g = discussion_group("Ab_cd-12345678901234567890")
    >>> g.startswith("annals-") and len(g) == 29 and "Ab_cd" not in g
    True
    """
    digest = hashlib.sha256(token.encode("utf-8")).digest()[:16]
    return GROUP_PREFIX + base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def annoquest_linker(data_dir: Path | str | None = None, *, viewer: str) -> Linker:
    """Mint links with annoquest's own :func:`annoquest_server.content.content_link`.

    The secret is read from annoquest's data directory each time (``ANNOQUEST_SERVER_DATA_DIR``,
    else annoquest's default), and never made here: a missing package, directory or secret,
    or one that cannot be read, makes no link instead of failing the share page.
    """

    def link(page_url: str, *, group: str | None) -> str | None:
        try:
            from annoquest_server.content import content_link, load_secret
        except ImportError:
            return None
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
            return None  # annoquest makes its secret on first use; a reader never does
        try:
            secret = load_secret(root)
        except (OSError, ValueError, KeyError):
            return None
        # ask the viewer to talk to the page's agent (annoquest >= 0.5); an older one
        # has no `agent` (it then shows a script-less copy) or no `group` argument
        kwargs = {"group": group} if group else {}
        for extra in ({"agent": True}, {}):
            try:
                return content_link(secret, page_url, viewer=viewer, **kwargs, **extra)
            except TypeError:
                continue
        return None  # an annoquest too old for this link: no link, never a 500

    return link


def feedback_settings(
    *,
    viewer: str | None = None,
    agent: str | None = None,
    linker: Linker | None = None,
) -> FeedbackSettings | None:
    """The settings from the arguments, else the environment; ``None`` when no viewer is set
    (feedback shares are then made, but their ``/feedback`` says it is not available here)."""
    viewer = viewer or os.environ.get(ENV_VIEWER)
    if not viewer:
        return None
    viewer = viewer if viewer.endswith("/") else viewer + "/"
    agent = agent or os.environ.get(ENV_AGENT) or viewer + AGENT_FILE
    return FeedbackSettings(
        viewer=viewer, agent=agent, linker=linker or annoquest_linker(viewer=viewer)
    )
