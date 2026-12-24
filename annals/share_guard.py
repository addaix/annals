"""An answer of the share server goes out only for the version of a document that was checked.

A request asks whether a document may be read, then reads it, and a new version may take its
place in between. :class:`AsChecked` holds the first bytes of every answer until the document
is seen to be the one the question was about, and asks everything again when it is not, so
no route has to think of it. A route says what it asked about with :func:`checked`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

#: how many times a request is asked again before it is told to come back
TRIES = 4
#: where a request keeps what was checked for it: ``(document ids, their state then)``
_KEY = "annals.checked"


class _Changed(Exception):
    """What was checked is not what is there now."""


def checked(scope: dict[str, Any], ids: tuple[str, ...], state: Any) -> None:
    """Record that this request's answer rests on ``ids`` being in ``state``."""
    scope.setdefault(_KEY, []).append((ids, state))


class AsChecked:
    """ASGI middleware: see the module. ``state_of(ids)`` is the state of documents now."""

    def __init__(self, app, *, state_of: Callable[[tuple[str, ...]], Any]):
        self.app, self.state_of = app, state_of

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("GET", "HEAD"):
            await self.app(scope, receive, send)
            return
        for _ in range(TRIES):
            if await self._answered(scope, receive, send):
                return
        await _come_back(scope, receive, send)

    async def _answered(self, scope, receive, send) -> bool:
        """Whether the request was answered; if not, nothing of it was sent."""
        import anyio

        asked: list = []
        extensions = dict(scope.get("extensions") or {})
        extensions.pop("http.response.pathsend", None)  # it would open the file later
        own = {**scope, "extensions": extensions, _KEY: asked}
        held, sent, changed = [], False, False

        def is_other() -> bool:
            return any(self.state_of(ids) != state for ids, state in asked)

        async def as_checked(message) -> None:
            nonlocal sent, changed
            if not sent:
                if message["type"] == "http.response.start":
                    held.append(message)
                    return
                # the first bytes were read by now, from the file that is still open
                if asked and await anyio.to_thread.run_sync(is_other):
                    changed = True
                    raise _Changed
                sent = True
                for m in held:
                    await send(m)
            await send(message)

        try:
            await self.app(own, receive, as_checked)
        except Exception:
            if changed or (
                not sent and asked and await anyio.to_thread.run_sync(is_other)
            ):
                return False
            raise
        return True


async def _come_back(scope, receive, send) -> None:
    from starlette.responses import JSONResponse

    answer = JSONResponse(
        {"detail": "this page is being replaced: try again"},
        status_code=503,
        headers={"Retry-After": "1", "Cache-Control": "no-store"},
    )
    await answer(scope, receive, send)
