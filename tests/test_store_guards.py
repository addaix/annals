"""The publish path's guards: what a document, a title, an id or an artifact link may be.

Coverage lane, tests only: these are the checks between a caller's text and the store.
"""

import pytest

from annals.store import (
    MAX_GROUP_TITLE,
    DocStore,
    check_artifact_url,
    check_id,
    clean_title,
)


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


@pytest.mark.parametrize(
    "url",
    [
        "http://claude.ai/x",  # not https
        "https://user@claude.ai/x",  # credentials
        "https://claude.ai:8443/x",  # a port
        "https://CLAUDE.ai/x",  # upper case
        "https://evil.example/x",  # another host
        "https://claude.ai.evil.com/x",  # a look-alike
        "https://claude.ai/x y",  # a space
        "https://claude.ai/a\\b",  # a backslash
        'https://claude.ai/"x',  # a quote
        "https://[",  # unparseable
    ],
)
def test_an_artifact_link_must_be_plain_https_to_a_known_host(url):
    with pytest.raises(ValueError, match="artifact link"):
        check_artifact_url(url)


def test_an_artifact_link_to_a_host_or_its_subdomain_passes_unchanged():
    assert check_artifact_url("https://claude.ai/artifacts/x") == "https://claude.ai/artifacts/x"
    assert check_artifact_url("https://a.claude.ai/p?q=1#h") == "https://a.claude.ai/p?q=1#h"
    assert check_artifact_url(" https://claude.ai/x ") == "https://claude.ai/x"
    assert check_artifact_url("https://my.example/x", hosts=("my.example",))


def test_titles_lose_invisible_characters_and_must_be_text_of_a_sane_length():
    assert clean_title("  A​  title\n\twith\x00 space ") == "A title with space"
    for bad in ("", "  ​ ", 5, None):
        with pytest.raises(ValueError):
            clean_title(bad)
    with pytest.raises(ValueError, match="longer"):
        clean_title("x" * (MAX_GROUP_TITLE + 1))


@pytest.mark.parametrize("bad", ["", "../x", "a/b", ".hidden", "x" * 201])
def test_an_id_that_mk_id_could_not_have_made_is_refused(bad):
    with pytest.raises(ValueError, match="not a document id"):
        check_id(bad)


def test_publishing_nothing_is_refused_and_a_versions_folder_is_not_published(store, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="nothing to publish"):
        store.publish(empty, title="Empty")
    kept = tmp_path / "kept"
    (kept / ".versions").mkdir(parents=True)
    (kept / ".versions" / "1").write_text("x")
    (kept / "a.md").write_text("# A")
    meta = store.publish(kept, title="Kept")
    assert meta["files"] == ["a.md"]  # hidden names are left out, so annals' own folder cannot ride in


def test_replacing_something_that_is_not_there_is_refused(store):
    with pytest.raises(KeyError, match="no document"):
        store.publish(text="# B", title="B", replace="20261206-000000-nope-0000")
    with pytest.raises(ValueError):
        store.publish(text="# B", title="B", replace="not an id")


def test_a_group_needs_documents_and_skips_the_ones_in_the_bin(store):
    with pytest.raises(ValueError, match="no documents"):
        store.make_group("Empty", [])
    a = store.publish(text="# A", title="A")
    b = store.publish(text="# B", title="B")
    group = store.make_group("G", [a["id"], b["id"]])
    store.trash(b["id"])
    _, docs = store.group_docs(group["id"])
    assert [d["id"] for d in docs] == [a["id"]]
