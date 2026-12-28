"""``expect_title``: a share goes to the document whose title was said, or nowhere."""

import pytest

from annals.share import OtherTitleError, Shares, make_share
from annals.store import DocStore


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


@pytest.mark.parametrize(
    "said", ["Résumé of the budget, 2027", "budget 2027", "RESUME", "the budget"]
)
def test_words_of_the_title_share_it(store, said):
    doc = store.publish(text="x", title="Résumé of the budget, 2027")
    assert make_share(Shares(store), doc["id"], expect_title=said)["root"]["id"] == doc["id"]


@pytest.mark.parametrize("said", ["Minutes", "budget 2026", "budget resume", "bud", "", " - "])
def test_anything_else_is_refused_and_nothing_is_shared(store, said):
    doc = store.publish(text="x", title="Résumé of the budget, 2027")
    with pytest.raises(OtherTitleError, match="Nothing was shared"):
        make_share(Shares(store), doc["id"], expect_title=said)
    assert list(Shares(store).list(all=True)) == []


def test_a_group_goes_by_its_own_title(store):
    doc = store.publish(text="x", title="Budget")
    group = store.make_group("Meeting papers", [doc["id"]])
    make_share(Shares(store), group["id"], expect_title="meeting papers")
    with pytest.raises(OtherTitleError):
        make_share(Shares(store), group["id"], expect_title="Budget")
