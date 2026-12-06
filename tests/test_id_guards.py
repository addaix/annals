"""Ids: ``check_id`` and ``DocStore.holds`` refuse what mk_id could not have made (#161)."""

import pytest

from annals.store import DocStore, check_id


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


def test_an_id_with_a_trailing_newline_is_not_an_id():
    """#161: ``$`` matched before a final newline."""
    for bad in ("20261206-120000-x-abcd\n", "20261206\n", "a\n\n"):
        with pytest.raises(ValueError, match="not a document id"):
            check_id(bad)
    assert check_id("20261206-120000-x-abcd") == "20261206-120000-x-abcd"


def test_holds_answers_false_for_garbage_ids_and_true_for_documents_and_groups(store):
    """#161: it raised ValueError on a bad id."""
    doc = store.publish(text="# A", title="A")
    group = store.make_group("G", [doc["id"]])
    assert store.holds(doc["id"]) and store.holds(group["id"])
    for bad in ("../etc/passwd", "", "20261206-000000-nope-0000", doc["id"] + "\n"):
        assert store.holds(bad) is False


def test_a_highlight_id_with_a_trailing_newline_is_refused():
    from annals.highlights import _ID_RE

    assert _ID_RE.fullmatch("h-1") and not _ID_RE.fullmatch("h-1\n")
