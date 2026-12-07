"""Read tokens: a credential for an agent that cannot reach the store (a cloud session).

A token is scoped to ONE group, can only read (``GET``), is stored hashed, and expires (14
days unless told, 90 at most; there is no "never"). It never reaches a document tagged
``private`` or ``noindex`` (:func:`annals.records.is_withheld`), however the group is edited
later. The server accepts it as ``Authorization: Bearer <token>`` on the API
(:func:`annals.api.mk_app`), where it is answered by a read-only room over the group
(:class:`annals.store.GroupScopedStore`), so a route added later is out of reach until it is
named in :data:`annals.api.TOKEN_ROUTES`.

The records are ``tokens/<id>.json`` under the data root (through the store's target, so
``annals token new`` works over ssh like ``annals publish``)::

    {"id": "...", "name": "cloud-agent", "group": "<gid>", "created": "<iso>",
     "expires": "<iso>", "hash": "<sha256 of the secret>", "revoked": "<iso>" | null}

The token itself, ``annt_<id>.<secret>``, is shown once at creation and never stored. The
secret is 256 random bits, so a plain SHA-256 is enough (there is nothing to guess and
nothing to stretch); it is compared in constant time.

>>> import tempfile
>>> from annals.store import DocStore
>>> store = DocStore(tempfile.mkdtemp())
>>> d = store.publish(text="# a", title="A")["id"]
>>> g = store.make_group("G", [d])["id"]
>>> tokens = ReadTokens(store)
>>> token, rec = tokens.create(g, name="agent")
>>> tokens.verify(token)["group"] == g, tokens.verify(token + "x")
(True, None)
>>> _ = tokens.revoke(rec["id"]); tokens.verify(token)
"""

from __future__ import annotations

from typing import Any
import hashlib
import hmac
from collections.abc import Callable
from datetime import datetime, timedelta

from caplinks import JsonRecords, is_expired, new_token, now_utc, parse_expires

from annals.share import _TargetTexts
from annals.store import DocStore, check_id

TOKENS = "tokens"
PREFIX = "annt_"
DFLT_EXPIRES = "14d"
#: the longest a token may live: a long-lived credential is what the scope exists to avoid
MAX_DAYS = 90


def _is_token_record(rec: dict[str, Any]) -> bool:
    return all(isinstance(rec.get(k), str) for k in ("id", "group", "hash", "expires"))


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def bearer_of(header: str | None) -> str | None:
    """The token in an ``Authorization`` header, or ``None`` when it carries none of ours.

    >>> bearer_of("Bearer annt_x.y"), bearer_of("Basic abc"), bearer_of(None)
    ('annt_x.y', None, None)
    """
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    value = value.strip()
    return value if scheme.lower() == "bearer" and value.startswith(PREFIX) else None


class ReadTokens:
    """Make, check, list and revoke the read tokens of a :class:`DocStore`'s groups."""

    def __init__(
        self,
        store: DocStore,
        *,
        clock: Callable[[], datetime] = now_utc,
        max_days: int = MAX_DAYS,
    ):
        """Keep read tokens for ``store``'s groups; ``clock`` gives the time and ``max_days`` caps how long a token may live."""
        self.store: DocStore = store
        self.clock: Callable[[], datetime] = clock
        self.max_days: int = max_days
        self.records = JsonRecords(
            _TargetTexts(store.target, TOKENS),
            valid=_is_token_record,
            deletable=False,
            indent=1,
        )

    def create(
        self, group: str, *, name: str, expires: str = DFLT_EXPIRES
    ) -> tuple[str, dict[str, Any]]:
        """``(token, record)``: the token is shown once, only its hash is kept."""
        check_id(group)
        self.store.group(group)  # KeyError for a group that does not exist
        name = " ".join(str(name).split())
        if not name:
            raise ValueError("a token needs a name (who holds it)")
        now = self.clock()
        when = parse_expires(expires, now=now)
        if when is None:
            raise ValueError(
                "a read token always expires: give a duration, at most 90d"
            )
        if datetime.fromisoformat(when) > now + timedelta(days=self.max_days):
            raise ValueError(f"a read token lives at most {self.max_days} days")
        ident, secret = new_token(), new_token() + new_token()
        record = {
            "id": ident,
            "name": name[:80],
            "group": group,
            "created": now.isoformat(),
            "expires": when,
            "hash": _digest(secret),
            "revoked": None,
        }
        self.records[ident] = record
        return f"{PREFIX}{ident}.{secret}", record

    def verify(self, token: str | None) -> dict[str, Any] | None:
        """The record of a good token, else ``None``: unknown, wrong secret, revoked, expired."""
        if not token or not token.startswith(PREFIX):
            return None
        ident, _, secret = token[len(PREFIX) :].partition(".")
        try:
            record = self.records[ident]
        except (KeyError, ValueError):
            return None
        if not hmac.compare_digest(
            str(record["hash"]).encode(), _digest(secret).encode()
        ):
            return None
        now = self.clock()
        if record.get("revoked") is not None or is_expired(record, now=now):
            return None
        try:  # a record edited past the ceiling is not honoured
            if datetime.fromisoformat(record["expires"]) > now + timedelta(
                days=self.max_days
            ):
                return None
        except ValueError:
            return None
        return record

    def list(self, *, all: bool = False) -> list[dict[str, Any]]:
        """The records without their hash, newest first (``all``: revoked and expired too)."""
        out = []
        for ident in list(self.records):
            try:
                rec = self.records[ident]
            except KeyError:
                continue
            live = not rec.get("revoked") and not is_expired(rec, now=self.clock())
            if all or live:
                out.append({k: v for k, v in rec.items() if k != "hash"})
        return sorted(out, key=lambda r: r["created"], reverse=True)

    def revoke(self, ident: str) -> dict[str, Any]:
        """Stop a token working at once (its id, or the token itself); the record stays."""
        ident = ident.removeprefix(PREFIX).partition(".")[0]
        try:
            record = self.records[ident]
        except (KeyError, ValueError):
            raise KeyError(f"no such token: {ident}") from None
        self.records[ident] = {**record, "revoked": self.clock().isoformat()}
        return {k: v for k, v in self.records[ident].items() if k != "hash"}
