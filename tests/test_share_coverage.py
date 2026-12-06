"""Share filtering and scopes on the paths the other share tests do not reach.

A share's text is the owner's, but the page it serves is read by strangers: what a reference
inside it may still point at is the security surface. Coverage lane, tests only.
"""

import pytest

from annals.share import Shares, filter_refs, references, ScryptHasher
from annals.store import DocStore

PRIVATE = {"private.host"}


def _html(text, **kw):
    kw.setdefault("files", {"ok.png"})
    kw.setdefault("shared", lambda i: None)
    return filter_refs(text, "html", **kw)


def test_a_document_inside_srcdoc_is_filtered_as_a_document():
    out = _html('<iframe srcdoc="&lt;img src=&quot;secret.png&quot;&gt;"></iframe>')
    assert "secret.png" not in out and "data-annals-removed" in out


def test_a_meta_refresh_to_the_owners_host_goes_but_an_ordinary_content_stays():
    out = _html(
        '<meta http-equiv="refresh" content="0; url=http://private.host/x">'
        '<meta name="description" content="url=a.png">',
        private_hosts=PRIVATE,
    )
    assert 'content="0' not in out and 'content="url=a.png"' in out


def test_srcset_and_ping_lists_are_checked_url_by_url():
    out = _html(
        '<img srcset="ok.png 1x, secret.png 2x"><img srcset="ok.png 1x">'
        '<a ping="http://private.host/p ok.png" href="ok.png">x</a>',
        private_hosts=PRIVATE,
    )
    assert out.count("data-annals-removed") == 2  # one image, one ping
    assert '<img srcset="ok.png 1x">' in out


def test_script_schemes_and_the_owners_own_scheme_less_urls_are_removed():
    out = _html(
        '<a href="javascript:alert(1)">a</a><a href="VBScript:x">b</a>'
        '<a href="intent://private.host/x">c</a><a href="//private.host/y">d</a>'
        '<a href="https://elsewhere.example/">e</a>',
        private_hosts=PRIVATE,
    )
    assert "javascript" not in out.lower() and "vbscript" not in out.lower()
    assert "private.host" not in out and "https://elsewhere.example/" in out


def test_kept_references_are_kept_whatever_their_spelling():
    page = '<a href="ok.png">k</a><a href="#top">t</a><a href="">e</a><a href="<ok.png>">w</a>'
    out = _html(page)
    assert out.count("data-annals-removed") == 0 and 'href="#top"' in out


def test_markdown_reference_definitions_autolinks_and_script_links():
    text = '[a]: secret.png "t"\n[b]: ok.png\n<http://private.host/x> [w](javascript:x) ![i](nope.png)\n'
    out = filter_refs(text, "md", files={"ok.png"}, shared=lambda i: None, private_hosts=PRIVATE)
    assert "secret.png" not in out and "[b]: ok.png" in out
    assert "private.host" not in out and "javascript" not in out and "nope.png" not in out
    assert "(link not shared)" in out


def test_references_reads_markdown_definitions_and_html_lists():
    assert references("[x](a.png) [r][1]\n\n[1]: b.png\n", "md")["files"] == ["a.png", "b.png"]
    got = references('<img src="a.png" srcset="b.png 1x"><a ping="c.png d.png">', "html")["files"]
    assert got == ["a.png", "b.png", "c.png", "d.png"]


# -- scopes -------------------------------------------------------------------------


@pytest.fixture
def shares(tmp_path):
    return Shares(DocStore(tmp_path / "data"), hasher=ScryptHasher(n=2**4))


def test_a_document_in_the_bin_cannot_be_shared_or_listed(shares):
    store = shares.store
    meta = store.publish(text="# Gone", title="Gone")
    store.trash(meta["id"])
    with pytest.raises(ValueError, match="bin|restore"):
        shares.create(meta["id"])
    with pytest.raises(ValueError, match="restore"):
        shares.resources(meta["id"])


def test_a_linked_page_in_the_bin_is_refused_and_a_group_needs_documents(shares):
    store = shares.store
    other = store.publish(text="# Other", title="Other")
    main = store.publish(text=f"see {other['id']}\n", title="Main")
    store.trash(other["id"])
    with pytest.raises(ValueError, match="bin"):
        shares.create(main["id"], include=[other["id"]])
    other2 = store.publish(text="# Other 2", title="Other 2")
    group = store.make_group("G", [main["id"], other2["id"]])
    with pytest.raises(ValueError, match="not documents of group"):
        shares.create(group["id"], include=["nope"])
    store.trash(main["id"])
    store.trash(other2["id"])
    with pytest.raises(ValueError, match="nothing to share"):
        shares.create(group["id"])


def test_share_records_are_never_deleted(shares):
    from annals.share import _TargetTexts

    with pytest.raises(TypeError, match="revoke"):
        del _TargetTexts(shares.store.target)["x"]


# -- the share server: what a stranger can reach ------------------------------------

from fastapi.testclient import TestClient  # noqa: E402

from annals.share_api import mk_share_api  # noqa: E402


@pytest.fixture
def served(shares):
    return TestClient(mk_share_api(shares=shares, thumbnailer=None), follow_redirects=False)


def test_a_document_trashed_after_sharing_disappears_from_the_link(shares, served):
    store = shares.store
    a = store.publish(text="# A\n\nbody a", title="A")
    b = store.publish(text="# B\n\nbody b", title="B")
    group = store.make_group("G", [a["id"], b["id"]])
    rec = shares.create(group["id"])
    link = f"/{rec['token']}"
    assert {d["id"] for d in served.get(f"{link}/share").json()["docs"]} == {a["id"], b["id"]}
    store.trash(b["id"])
    listed = {d["id"] for d in served.get(f"{link}/share").json()["docs"]}
    assert listed == {a["id"]}  # skipped, not an error
    assert served.get(f"{link}/docs/{b['id']}").status_code == 404
    assert served.get(f"{link}/raw/{b['id']}/document.md").status_code == 404


def test_a_document_outside_the_share_is_one_404_whatever_the_route(shares, served):
    store = shares.store
    a = store.publish(text="# A", title="A")
    secret = store.publish(text="# Secret", title="Secret")
    link = f"/{shares.create(a['id'])['token']}"
    for route in ("docs", "raw", "source", "export"):
        tail = "document.md" if route in ("raw", "source") else ""
        r = served.get(f"{link}/{route}/{secret['id']}/{tail}".rstrip("/"))
        assert r.status_code == 404, route
        assert "Secret" not in r.text


@pytest.mark.parametrize("route", ["raw/{id}/document.md", "source/{id}/document.md", "export/{id}"])
def test_a_page_over_the_size_cap_is_refused_on_every_route(shares, served, monkeypatch, route):
    import annals.share_api as sa

    meta = shares.store.publish(text="# Big\n\n" + "words " * 50, title="Big")
    link = f"/{shares.create(meta['id'])['token']}"
    monkeypatch.setattr(sa, "MAX_SHARED_PAGE_BYTES", 10)
    r = served.get(f"{link}/{route.format(id=meta['id'])}", params={"format": "html"})
    assert r.status_code == 413 and "words words" not in r.text


def test_only_the_pages_own_script_and_style_are_served_from_ui(served):
    assert served.get("/ui/app.js").status_code == 200
    assert served.get("/ui/..%2Fshare_api.py").status_code == 404
    assert served.get("/ui/nope.js").status_code == 404
