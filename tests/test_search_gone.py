"""The search index drops what its source no longer has, however it went (#258).

A purge through a catalog drops the item from that catalog's index. A purge run on another
machine over ssh, or a file deleted from a folder, tells no catalog here: the next search
over all of a source's items, or the next start, drops it.
"""

import os

import pytest

from annals.catalog import Catalog, mk_catalog, purge_document
from annals.search import IndexedSearch
from annals.search_meaning import IrSearch
from annals.sources import FolderSource, PublishedSource
from annals.store import DocStore, HidingStore
from annals.target import LocalTarget


class FarTarget(LocalTarget):
    """The same data root as another machine reaches it: it can write, but has no path to it."""

    def local_path(self, rel):
        return None if rel in (".", "") else super().local_path(rel)


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


def _publish(store, word):
    return store.publish(
        text=f"# About {word}\n\nThe {word} text.",
        title=f"About {word}",
        filename="a.md",
    )["id"]


def _indexed(search):
    """The ids of the indexed items, and every text the index holds."""
    db = search._connect()
    keys = {k.partition(":")[2] for (k,) in db.execute("SELECT key FROM stamps")}
    return keys, " ".join(b for (b,) in db.execute("SELECT body FROM fts"))


def _purge_from_afar(store, *ids):
    far = DocStore(FarTarget(store.target.root))
    catalog = mk_catalog(far, sources={})
    for i in ids:
        far.trash(i)
        purge_document(far, catalog, i)


def test_a_purge_from_another_machine_leaves_the_index_at_the_next_search(store):
    kept, purged = _publish(store, "walnut"), _publish(store, "zanzibar")
    cat = mk_catalog(store, sources={})
    assert cat.rows("zanzibar")
    _purge_from_afar(store, purged)
    assert [r["id"] for r in cat.rows("walnut")] == [kept]
    keys, text = _indexed(cat.search)
    assert keys == {kept} and "walnut" in text and "zanzibar" not in text


def test_a_start_drops_what_went_while_the_service_was_down(store):
    kept, purged = _publish(store, "walnut"), _publish(store, "zanzibar")
    mk_catalog(store, sources={}).warm()
    _purge_from_afar(store, purged)
    cat = mk_catalog(store, sources={})
    cat.warm()
    assert _indexed(cat.search)[0] == {kept}


def test_what_is_in_the_bin_or_hidden_from_a_reader_stays_indexed(store):
    shown, binned, hidden = (
        _publish(store, w) for w in ("walnut", "zanzibar", "quokka")
    )
    search = IndexedSearch()
    cat = Catalog({"published": PublishedSource(store)}, tags={}, search=search)
    cat.rows("walnut")
    store.trash(binned)
    view = HidingStore(store, hide=lambda m: m["id"] == hidden)
    others = Catalog({"published": PublishedSource(view)}, tags={}, search=search)
    assert others.rows("quokka") == []
    others.warm()
    assert _indexed(search)[0] == {shown, binned, hidden}


def test_a_search_of_the_bin_or_of_one_source_asks_nothing_of_the_others(
    store, tmp_path, monkeypatch
):
    doc = _publish(store, "walnut")
    folder = tmp_path / "notes"
    folder.mkdir()
    (folder / "n.md").write_text("# N\n\nzanzibar")
    (folder / "o.md").write_text("# O\n\nzanzibar")
    cat = mk_catalog(store, sources={"notes": folder})
    cat.rows("walnut")
    asked = []
    for cls in (PublishedSource, FolderSource):
        answer = cls._gone
        monkeypatch.setattr(
            cls,
            "_gone",
            lambda self, ids, a=answer: asked.append(type(self)) or a(self, ids),
        )
    _purge_from_afar(store, doc)
    (folder / "o.md").unlink()
    assert cat.rows("walnut", trash=True) == [] and asked == []
    assert cat.rows("walnut", source="notes") == [] and asked == [FolderSource]
    assert _indexed(cat.search)[0] == {doc, "n.md"}


def test_a_deleted_file_leaves_the_index(tmp_path):
    folder = tmp_path / "notes"
    (folder / "sub").mkdir(parents=True)
    for name in ("a.md", "b.md", "sub/c.md"):
        (folder / name).write_text(f"# {name}\n\nzanzibar")
    cat = Catalog(
        {"notes": FolderSource(folder, name="notes")}, tags={}, search=IndexedSearch()
    )
    assert len(cat.rows("zanzibar")) == 3
    (folder / "b.md").unlink()
    (folder / "sub" / "c.md").unlink()
    (folder / "sub").rmdir()
    assert [r["id"] for r in cat.rows("zanzibar")] == ["a.md"]
    assert _indexed(cat.search)[0] == {"a.md"}


def test_a_name_that_holds_no_text_any_more_leaves_the_index(tmp_path):
    folder = tmp_path / "notes"
    (folder / "Sub").mkdir(parents=True)
    for name in ("a.md", "b.md", "Case.md", "Sub/c.md"):
        (folder / name).write_text(f"# {name}\n\nzanzibar")
    source = FolderSource(folder, name="notes")
    if hasattr(os, "symlink"):
        (folder / "link.md").symlink_to("a.md")
        (folder / "a.md").unlink()
        assert source._gone(["a.md", "link.md"]) == {"a.md", "link.md"}
    (folder / "b.md").unlink()
    (folder / "b.md").mkdir()
    (folder / "Case.md").rename(folder / "case.md")
    (folder / "Sub").rename(folder / "sub")
    ids = ["b.md", "Case.md", "case.md", "Sub/c.md", "sub/c.md"]
    assert source._gone(ids) == {"b.md", "Case.md", "Sub/c.md"}


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no links here")
def test_a_link_the_folder_does_not_list_holds_no_text(tmp_path):
    folder, away = tmp_path / "notes", tmp_path / "away"
    (folder / "sub").mkdir(parents=True)
    away.mkdir()
    for name in ("out.md", "loop.md", "kept.md", "sub/c.md"):
        (folder / name).write_text(f"# {name}\n\nzanzibar")
    (folder / "in.md").symlink_to("kept.md")
    cat = Catalog(
        {"notes": FolderSource(folder, name="notes")}, tags={}, search=IndexedSearch()
    )
    assert len(cat.rows("zanzibar")) == 5
    (folder / "out.md").rename(away / "out.md")
    (folder / "out.md").symlink_to(away / "out.md")
    (folder / "sub").rename(away / "sub")
    (folder / "sub").symlink_to(away / "sub")
    (folder / "loop.md").unlink()
    (folder / "loop.md").symlink_to("loop.md")
    assert len(cat.rows("zanzibar")) == 2
    assert _indexed(cat.search)[0] == {"in.md", "kept.md"}


def _unmount(path):
    path.rename(path.with_name(path.name + "-away"))


def _shut(path):
    path.chmod(0)


CANNOT_READ = [
    _unmount,
    pytest.param(
        _shut,
        marks=pytest.mark.skipif(
            os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0,
            reason="folder permissions do not stop this user",
        ),
    ),
]


@pytest.mark.parametrize("part", ["", "docs", "trash"])
@pytest.mark.parametrize("cannot_read", CANNOT_READ)
def test_a_data_root_that_cannot_be_read_keeps_its_items(store, cannot_read, part):
    if part == "trash" and cannot_read is _unmount:
        pytest.skip("a store that never binned anything has no bin")
    live, binned = _publish(store, "walnut"), _publish(store, "zanzibar")
    search = IndexedSearch()
    source = PublishedSource(store)
    cat = Catalog({"published": source}, tags={}, search=search)
    cat.rows("walnut")
    store.trash(binned)
    folder = store.target.root / part
    cannot_read(folder)
    try:
        assert source._gone([live, binned]) == set()
        cat._forget_gone(cat.sources, listed=set())
        assert _indexed(search)[0] == {live, binned}
    finally:
        if folder.exists():
            folder.chmod(0o755)


@pytest.mark.parametrize("cannot_read", CANNOT_READ)
@pytest.mark.parametrize("part", ["", "sub"])
def test_a_folder_that_cannot_be_read_keeps_its_items(tmp_path, cannot_read, part):
    if part and cannot_read is _unmount:
        pytest.skip("a sub-folder that is not there is a deleted one")
    folder = tmp_path / "notes"
    (folder / "sub").mkdir(parents=True)
    (folder / "sub" / "c.md").write_text("# C\n\nzanzibar")
    cat = Catalog(
        {"notes": FolderSource(folder, name="notes")}, tags={}, search=IndexedSearch()
    )
    assert cat.rows("zanzibar")
    cannot_read(folder / part)
    try:
        assert cat.rows("zanzibar") == []
        assert _indexed(cat.search)[0] == {"sub/c.md"}
    finally:
        if (folder / part).exists():
            (folder / part).chmod(0o755)


def test_a_source_that_is_not_configured_now_keeps_its_items(tmp_path, store):
    folder = tmp_path / "notes"
    folder.mkdir()
    (folder / "n.md").write_text("# N\n\nzanzibar")
    mk_catalog(store, sources={"notes": folder}).warm()
    cat = mk_catalog(store, sources={})
    cat.warm()
    assert _indexed(cat.search)[0] == {"n.md"}


def test_a_document_whose_replacement_is_going_live_is_not_gone(store):
    doc = _publish(store, "walnut")
    lock = store.target.root / "docs" / f".lock-{doc}"
    lock.mkdir()
    (store.target.root / "docs" / doc).rename(lock / "old")
    assert PublishedSource(store)._gone([doc, "never-was"]) == {"never-was"}


def test_a_document_that_moves_while_it_is_looked_for_is_not_gone(store, monkeypatch):
    doc = _publish(store, "walnut")
    listdir = os.listdir
    monkeypatch.setattr(os, "listdir", lambda p: [n for n in listdir(p) if n != doc])
    assert PublishedSource(store)._gone([doc, "never-was"]) == {"never-was"}


def test_one_odd_id_does_not_keep_the_others(store):
    doc = _publish(store, "walnut")
    odd = ["x/../odd", "n" * 300, "never-was"]
    assert PublishedSource(store)._gone([doc, *odd]) == set(odd)


def test_a_strategy_with_a_value_named_like_the_hook_still_searches(store):
    doc = _publish(store, "walnut")
    search = IndexedSearch()
    search._keys = {"not": "a method"}
    cat = Catalog({"published": PublishedSource(store)}, tags={}, search=search)
    assert [r["id"] for r in cat.rows("walnut")] == [doc]


def test_a_search_answers_even_when_the_index_cannot_drop_what_is_gone(
    store, monkeypatch, caplog
):
    import sqlite3

    kept, purged = _publish(store, "walnut"), _publish(store, "zanzibar")
    cat = mk_catalog(store, sources={})
    cat.rows("walnut")
    _purge_from_afar(store, purged)

    def locked(keys):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(cat.search, "_forget_all", locked)
    assert [r["id"] for r in cat.rows("walnut")] == [kept]
    assert "could not drop what is gone" in caplog.text


def test_a_source_that_fails_keeps_its_own_items_only(
    store, tmp_path, monkeypatch, caplog
):
    doc = _publish(store, "zanzibar")
    folder = tmp_path / "notes"
    folder.mkdir()
    (folder / "n.md").write_text("# N\n\nzanzibar")
    cat = mk_catalog(store, sources={"notes": folder})
    cat.rows("walnut")
    _purge_from_afar(store, doc)
    (folder / "n.md").unlink()

    def broken(self, ids):
        raise RuntimeError("no answer")

    monkeypatch.setattr(FolderSource, "_gone", broken)
    cat.rows("walnut")
    assert _indexed(cat.search)[0] == {"n.md"}
    assert "could not drop what is gone" in caplog.text


def test_search_by_meaning_drops_them_from_its_word_index(store):
    kept, purged = _publish(store, "walnut"), _publish(store, "zanzibar")
    words = IndexedSearch()
    cat = Catalog(
        {"published": PublishedSource(store)},
        tags={},
        search=IrSearch(fallback=words, searcher=lambda q, k: []),
    )
    cat.warm()
    _purge_from_afar(store, purged)
    cat.warm()
    assert _indexed(words)[0] == {kept}
