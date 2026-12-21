"""A document tagged ``private`` is shared only when asked in so many words (#197, #206).

Every surface goes through :meth:`annals.share.Shares.create`: the CLI and MCP
(``annals share --allow-private``), the owner's API (``allow_private``, a 409 without it)
and the page's Share button (which offers "Share it anyway" on that 409).
"""

import io
import json

import pytest
from fastapi.testclient import TestClient

from annals.api import mk_app
from annals.auth import no_auth
from annals.share import PRIVATE_TAG, PrivateShareError, Shares, make_share
from annals.sources import PUBLISHED, mk_key
from annals.store import DocStore
from annals.target import LocalTarget


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


@pytest.fixture
def docs(store):
    secret = store.publish(text="# Notes\n\nmine", title="Notes", tags=["research", "Private"])
    plain = store.publish(text="# Report\n\nfor all", title="Report")
    return secret, plain


def _records(store):
    return list(Shares(store).list(all=True))


def test_a_private_document_is_refused_and_nothing_is_written(store, docs):
    secret, _ = docs
    with pytest.raises(PrivateShareError) as e:
        make_share(Shares(store), secret["id"])
    said = str(e.value)
    assert "'Notes'" in said and f"'{PRIVATE_TAG}'" in said and "--allow-private" in said
    assert _records(store) == []


def test_allow_private_shares_it_and_says_so(store, docs):
    secret, plain = docs
    rec = make_share(Shares(store), secret["id"], allow_private=True)
    assert secret["id"] in rec["docs"] and rec["private"] == [secret["id"]]
    assert make_share(Shares(store), plain["id"])["private"] == []


def test_a_document_without_the_tag_shares_as_before(store, docs):
    _, plain = docs
    rec = make_share(Shares(store), plain["id"])
    assert list(rec["docs"]) == [plain["id"]]


def test_a_group_holding_one_private_document_is_refused(store, docs):
    secret, plain = docs
    group = store.make_group("Both", [plain["id"], secret["id"]])
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), group["id"])
    rec = make_share(Shares(store), group["id"], include=[plain["id"]])
    assert list(rec["docs"]) == [plain["id"]]  # leaving the private one out is enough


def test_a_linked_private_page_included_in_a_share_is_refused(store, docs):
    secret, _ = docs
    page = store.publish(text=f"# Index\n\nsee [notes](/annals/d/{secret['id']})", title="Index")
    make_share(Shares(store), page["id"])  # the link alone reaches nothing
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), page["id"], include=[secret["id"]])


def test_the_owner_tag_counts_and_so_does_the_publisher_tag(store, docs):
    secret, plain = docs
    owner = {mk_key(PUBLISHED, plain["id"]): ["private"]}
    with pytest.raises(PrivateShareError):
        make_share(Shares(store, tags=owner), plain["id"])
    # the owner retagging it without "private" does not clear the publisher's tag (as an index judges it)
    owner = {mk_key(PUBLISHED, secret["id"]): ["research"]}
    with pytest.raises(PrivateShareError):
        make_share(Shares(store, tags=owner), secret["id"])


def test_the_owner_api_answers_409_and_shares_with_allow_private(store, docs):
    secret, plain = docs
    client = TestClient(mk_app(store=store, authorizer=no_auth), follow_redirects=False)
    refused = client.post("/annals/api/shares", json={"ref": secret["id"]})
    assert refused.status_code == 409 and "allow_private" in refused.json()["detail"]
    bad = client.post("/annals/api/shares", json={"ref": secret["id"], "allow_private": "yes"})
    assert bad.status_code == 422
    made = client.post("/annals/api/shares", json={"ref": secret["id"], "allow_private": True})
    assert made.status_code == 200 and made.json()["private"] == [secret["id"]]
    assert client.post("/annals/api/shares", json={"ref": plain["id"]}).status_code == 200


def test_the_cli_refuses_then_shares_with_allow_private_and_warns(tmp_path, monkeypatch):
    from annals.__main__ import run

    data = tmp_path / "data"
    monkeypatch.setenv("ANNALS_TARGET", str(data))
    monkeypatch.setenv("ANNALS_BASE_URL", "http://127.0.0.1:8000/annals")
    monkeypatch.delenv("ANNALS_SHARE_BASE_URL", raising=False)
    monkeypatch.delenv("ANNALS_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    secret = DocStore(data).publish(text="# Notes", title="Notes", tags=["private"])

    out, err = io.StringIO(), io.StringIO()
    assert run(["share", secret["id"]], out=out, err=err) == 1
    assert out.getvalue() == ""
    assert "tagged 'private'" in err.getvalue() and "--allow-private" in err.getvalue()

    out, err = io.StringIO(), io.StringIO()
    assert run(["share", secret["id"], "--allow-private"], out=out, err=err) == 0, err.getvalue()
    assert "/shared/" in out.getvalue()
    assert "warning" in err.getvalue() and secret["id"] in err.getvalue()


class _Elsewhere(LocalTarget):
    """A data root as an ssh target looks to annals: its root is no path on this machine
    (the files are still read through the target, as over ssh)."""

    def local_path(self, rel):
        return None if rel in (".", "") else super().local_path(rel)


def test_a_remote_data_root_has_its_owner_tags_read_through_the_target(tmp_path):
    root = tmp_path / "data"
    local = DocStore(root)
    plain = local.publish(text="# Report", title="Report")
    remote = DocStore(_Elsewhere(root))
    assert make_share(Shares(remote), plain["id"])["private"] == []  # no tag file: no tags
    (root / "tags").mkdir(exist_ok=True)
    (root / "tags" / "tags.json").write_text(json.dumps({mk_key(PUBLISHED, plain["id"]): ["private"]}))
    with pytest.raises(PrivateShareError):
        make_share(Shares(remote), plain["id"])
    # the API's own (in-memory) store does not hide the remote file
    with pytest.raises(PrivateShareError):
        make_share(Shares(remote, tags={}), plain["id"])
    (root / "tags" / "tags.json").write_text("{damaged")
    with pytest.raises(ValueError, match="owner's tags"):  # refused, never passed
        make_share(Shares(remote), plain["id"])


def test_a_damaged_local_tag_file_refuses_rather_than_passes(store, docs):
    _, plain = docs
    tags = store.target.root / "tags" / "tags.json"
    tags.parent.mkdir(exist_ok=True)
    tags.write_text("{damaged")
    with pytest.raises(ValueError, match="owner's tags") as refused:
        make_share(Shares(store), plain["id"])
    assert str(refused.value).count("share again") == 1  # #228: said once, by the share
    assert refused.value.kind == "JSONDecodeError"
    tags.write_text(json.dumps({mk_key(PUBLISHED, plain["id"]): ["Private"]}))
    with pytest.raises(PrivateShareError):
        make_share(Shares(store), plain["id"])


def test_an_entry_that_is_not_a_tag_list_is_skipped_as_the_tag_store_skips_it(store, docs):
    _, plain = docs
    tags = store.target.root / "tags" / "tags.json"
    tags.parent.mkdir(exist_ok=True)
    for bad in (3, "private", {"private": 1}):
        tags.write_text(json.dumps({mk_key(PUBLISHED, plain["id"]): bad}))
        assert make_share(Shares(store), plain["id"])["private"] == []
