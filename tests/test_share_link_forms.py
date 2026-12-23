"""Every form of a share's link names the share: to revoke it, and to read its comments."""

import pytest

from annals import tools
from annals.share import share_links, share_token
from annals.store import DocStore

BASE = "https://example.com/annals/shared"


@pytest.fixture
def shared(tmp_path, monkeypatch):
    monkeypatch.setenv("ANNALS_TARGET", str(tmp_path / "data"))
    monkeypatch.setenv("ANNALS_BASE_URL", "https://example.com/annals/")
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "config.toml"))
    monkeypatch.setenv("ANNALS_SHARE_BASE_URL", BASE)
    doc = DocStore(tmp_path / "data").publish(
        title="A plan with a long enough name", text="# Plan"
    )
    return doc["id"], tools.share(doc["id"], feedback=True)


def _forms(doc_id, token):
    page = f"{BASE}/{token}"
    return [
        token,
        page,
        *share_links(BASE, token, feedback=True).values(),
        f"{page}/?viewer",
        f"{page}/feedback/",
        f"{page}/feedback?x=1#top",
        f"{page}/d/{doc_id}",
        f"{page}/d/{doc_id}.md",
        f"{page}/raw/{doc_id}/img/a.png",
        f"  {page}/share.pdf\n",
        f"({page}).",
        f"{token}\u200b,",
        f"see: https://[x/{token}",
    ]


def test_share_token_reads_every_form(shared):
    doc_id, made = shared
    for form in _forms(doc_id, made["id"]):
        assert share_token(form, {made["id"]}.__contains__) == made["id"], form


@pytest.mark.parametrize("n", range(15))
def test_unshare_takes_any_form_of_the_link(shared, n):
    doc_id, made = shared
    form = _forms(doc_id, made["id"])[n]
    assert tools.unshare([form]) == {"revoked": [made["id"]]}
    assert tools.shares()["shares"] == []


def test_unshare_refuses_what_names_no_share(shared):
    doc_id, made = shared
    for ref in (
        f"{BASE}/{'x' * 22}/feedback",
        f"https://example.com/annals/d/{doc_id}",
        "nothing",
        "",
    ):
        with pytest.raises(KeyError, match="no share for"):
            tools.unshare([ref])
    assert [s["id"] for s in tools.shares()["shares"]] == [made["id"]]


def test_feedback_reads_any_form_of_the_link_and_the_documents_own(shared, monkeypatch):
    doc_id, made = shared
    monkeypatch.setattr("annals.feedback_comments.comments_of", lambda r, **k: [])
    for ref in (
        *_forms(doc_id, made["id"]),
        doc_id,
        f"https://example.com/annals/d/{doc_id}?f=a.md",
    ):
        (one,) = tools.feedback(ref, threads=True)["shares"]
        assert one["share"] == made["id"], ref
    plain = tools.share(doc_id)["id"]
    for ref in (f"{BASE}/{'x' * 22}/feedback", f"{BASE}/{plain}/d/{doc_id}"):
        with pytest.raises(ValueError, match="no live feedback share"):
            tools.feedback(ref)
