"""Bulk actions: one action over a selection of items, in one request.

Every single-item action on a document has a batch form here (anything done to one item can
be done to a selection), so the page sends one request per
action and gets one answer, never N requests and N toasts. Each function answers
``{"done": [...], "refused": [{"id" or "key", "why"}]}``: an item that cannot take the
action is refused with a reason and the rest go ahead, and ``done`` says what actually
changed, which is exactly what an Undo takes back.

- :func:`edit_tags`: add and remove tags, per item, atomically (``ops`` may differ per item,
  so an Undo can take back only what each item gained or lost).
- :func:`trash` and :func:`restore`: move to and from the recycle bin (each the other's Undo);
  one already where it was asked to go is listed in ``already``, not ``done``.
- :func:`purge`: delete forever, only what is already in the bin. Irreversible: the page asks
  first (with the count; typed above a threshold).

A selection larger than ``max_items`` is refused whole (``ValueError``): the page says so
rather than starting a request that could time out half way.

>>> from annals.store import DocStore
>>> import tempfile
>>> store = DocStore(tempfile.mkdtemp())
>>> a = store.publish(text="# A", title="A", filename="a.md")["id"]
>>> trash(store, [a, "nope"])["refused"]
[{'id': 'nope', 'why': 'no such document'}]
>>> restore(store, [a])["done"] == [a]
True
"""

from __future__ import annotations

from typing import Any
from collections.abc import Iterable, Mapping, Sequence

from annals.catalog import Catalog, purge_document
from annals.store import DocStore

MAX_BULK_ITEMS = 500  # above this a selection is refused whole (a bin move of 500 takes seconds; the store grows slower per move with the bin), and the page says so
NO_SUCH_DOC = "no such document"
NOT_IN_BIN = "not in the bin"


def _checked(items: Sequence[Any], max_items: int) -> Sequence[Any]:
    if not isinstance(items, (list, tuple)):
        raise ValueError("send a list")
    if len(items) > max_items:
        raise ValueError(f"at most {max_items} items at a time; pick fewer")
    return items


def _ids(ids: Iterable[Any], max_items: int) -> list[str]:
    ids = _checked(ids, max_items)
    if not all(isinstance(i, str) for i in ids):
        raise ValueError("ids are strings")
    return list(dict.fromkeys(ids))  # once each, in the order given


def edit_tags(
    catalog: Catalog,
    ops: Sequence[Mapping[str, Any]],
    *,
    max_items: int = MAX_BULK_ITEMS,
) -> dict[str, Any]:
    """Apply ``[{"key", "add": [...], "remove": [...]}, ...]``, each item on its own, in
    one write of the tag store.

    ``done`` lists ``{"key", "added", "removed", "tags"}`` for each item that changed or was
    already as asked; ``refused`` names the rest (no such item, an invalid tag).
    """
    ops = _checked(ops, max_items)
    good = [
        op for op in ops if isinstance(op, Mapping) and isinstance(op.get("key"), str)
    ]
    refused = [
        {
            "key": op.get("key") if isinstance(op, Mapping) else None,
            "why": "each op needs a key",
        }
        for op in ops
        if not (isinstance(op, Mapping) and isinstance(op.get("key"), str))
    ]
    done = []
    for out in catalog.edit_tags_many(good):
        err = out.get("error")
        if err is None:
            done.append(out)
        else:
            refused.append(
                {
                    "key": out["key"],
                    "why": "no such item" if isinstance(err, KeyError) else str(err),
                }
            )
    return {"done": done, "refused": refused}


def _each(ids, act, *, max_items: int, already=None) -> dict[str, Any]:
    """``act`` on each id; ``already(id)`` true means there is nothing to do for it, and
    it goes in ``already``, not ``done`` (an Undo must not touch what this did not)."""
    done, skipped, refused = [], [], []
    for doc_id in _ids(ids, max_items):
        try:
            if already is not None and already(doc_id):
                skipped.append(doc_id)
                continue
            act(doc_id)
        except (KeyError, ValueError, FileNotFoundError):
            refused.append({"id": doc_id, "why": NO_SUCH_DOC})
        except PermissionError:  # purge: only what is in the bin
            refused.append({"id": doc_id, "why": NOT_IN_BIN})
        except RuntimeError as e:  # it is changing right now; the rest goes on
            refused.append({"id": doc_id, "why": f"not done: {e}"})
        except OSError as e:  # a disk error on one does not sink the rest
            refused.append({"id": doc_id, "why": f"not done: {e.strerror or e}"})
        else:
            done.append(doc_id)
    return {"done": done, "already": skipped, "refused": refused}


def _in_bin(store: DocStore, doc_id: str) -> bool:
    return bool(store.meta(doc_id, settle=False).get("in_trash"))


def trash(
    store: DocStore, ids: Sequence[str], *, max_items: int = MAX_BULK_ITEMS
) -> dict[str, Any]:
    """Move each document to the recycle bin (already there counts as done)."""
    return _each(
        ids, store.trash, max_items=max_items, already=lambda i: _in_bin(store, i)
    )


def restore(
    store: DocStore, ids: Sequence[str], *, max_items: int = MAX_BULK_ITEMS
) -> dict[str, Any]:
    """Bring each document back from the recycle bin (already out counts as done)."""
    return _each(
        ids, store.restore, max_items=max_items, already=lambda i: not _in_bin(store, i)
    )


def purge(
    store: DocStore,
    catalog: Catalog,
    ids: Sequence[str],
    *,
    max_items: int = MAX_BULK_ITEMS,
) -> dict[str, Any]:
    """Delete each document forever, only those in the bin (the ids the person confirmed,
    never "everything in the bin now": one binned since from another tab survives)."""
    return _each(ids, lambda i: purge_document(store, catalog, i), max_items=max_items)
