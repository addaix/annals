"""``document_text`` on what the review of #145 found (#152): the size gate, and a linear strip."""

import time

from annals.pagepdf import strip_button
from annals.store import DocStore
from annals.text import document_text

FILLER = "filler words go here. " * 330  # ~7 KB


def test_a_photo_beside_the_markdown_does_not_hide_the_markdown(tmp_path):
    folder = tmp_path / "notebook"
    folder.mkdir()
    (folder / "README.md").write_text(f"# Notebook\n\n{FILLER}\n\nthe quokka chapter\n")
    (folder / "photo.png").write_bytes(b"\x89PNG" + b"0" * 2_100_000)
    store = DocStore(tmp_path / "data")
    meta = store.publish(folder, title="Notebook", pdf=False)
    assert "quokka" in document_text(store, meta, max_bytes=2_000_000)


def test_a_folder_of_too_much_markdown_is_still_skipped(tmp_path):
    folder = tmp_path / "big"
    folder.mkdir()
    (folder / "a.md").write_text("x" * 3000)
    store = DocStore(tmp_path / "data")
    meta = store.publish(folder, title="Big", pdf=False)
    assert document_text(store, meta, max_bytes=1000) == ""


def test_stripping_the_button_is_linear_on_many_unclosed_markers():
    page = "<!--annals-pdf-->x" * 20_000  # 360 KB, no closing marker
    started = time.monotonic()
    assert strip_button(page) == page
    assert time.monotonic() - started < 0.5


def test_stripping_keeps_what_surrounds_each_block():
    page = "a<!--annals-pdf-->B<!--/annals-pdf-->c<!--annals-pdf-->D<!--/annals-pdf-->e<!--annals-pdf-->f"
    assert strip_button(page) == "ace<!--annals-pdf-->f"
