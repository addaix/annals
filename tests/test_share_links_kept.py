"""A link to a live share stays in shared text, although it is on the owner's host: the
share's token is the access. A revoked or unknown share's link, and any other path on the
owner's host, still go."""

import time
from datetime import datetime, timezone
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from annals.share import ScryptHasher, ShareRefs, Shares, _url_host, filter_refs
from annals.share_api import mk_share_api
from annals.store import DocStore

HOST = "owner.example"
ROOT = "/api/annals_share"
LIVE = {"OWNTOKEN", "OTHERTOKEN"}


def _filtered(text, kind="md", *, files=()):
    refs = ShareRefs(root=ROOT, link=f"{ROOT}/OWNTOKEN", live=LIVE.__contains__)
    return filter_refs(
        text,
        kind,
        files=set(files),
        shared=lambda i: None,
        private_hosts={HOST},
        share_refs=refs,
    )


def test_the_pages_own_share_md_is_kept():
    url = f"https://{HOST}{ROOT}/OWNTOKEN/share.md"
    assert _filtered(f"[version for agents]({url})") == f"[version for agents]({url})"
    html = f'<a href="{url}">version for agents</a>'
    assert _filtered(html, "html") == html


def test_a_relative_share_md_names_the_pages_own_share():
    assert _filtered("[md](share.md)") == f"[md]({ROOT}/OWNTOKEN/share.md)"
    assert _filtered('<a href="./share.pdf">pdf</a>', "html") == (
        f'<a href="{ROOT}/OWNTOKEN/share.pdf">pdf</a>'
    )


def test_a_file_of_the_document_called_share_md_is_that_file():
    assert _filtered("[x](share.md)", files={"share.md"}) == "[x](share.md)"


def test_another_live_share_is_kept():
    url = f"https://{HOST}{ROOT}/OTHERTOKEN/#A10"
    assert _filtered(f"see [A10]({url})") == f"see [A10]({url})"
    assert _filtered(f'<a href="{url}">A10</a>', "html") == f'<a href="{url}">A10</a>'


@pytest.mark.parametrize(
    "url",
    [
        f"https://{HOST}{ROOT}/REVOKEDTOKEN/",  # revoked, expired or unknown: not live
        f"https://{HOST}/annals/d/x",  # the owner's own pages
        f"https://{HOST}{ROOT}/",  # the share server, no token
        f"https://{HOST}{ROOT}/OTHERTOKEN/../../annals/",  # climbs out of the share
        f"https://{HOST}{ROOT}/OTHERTOKEN/%2e%2e/%2e%2e/annals/",
        f"https://{HOST}\\annals?{ROOT}/OTHERTOKEN/",
        f"https://{HOST}/elsewhere{ROOT}/OTHERTOKEN/",
        f"https://{HOST}{ROOT}/OTHERTOKEN/.\t./.\t./annals/",  # a browser deletes tabs
        f"https://{HOST}{ROOT}/OTHERTOKEN/./../../annals/",
        f"https://{HOST}{ROOT}/OTHERTOKEN/..\x01",  # a browser strips a trailing control
        f"https://{HOST}{ROOT}/OTHERTOKEN/.. ",
        f"https://{HOST}{ROOT}/OTHERTOKEN//../annals/",
        f"https://{HOST}{ROOT}/OTHERTOKEN/?r=/annals/d/20261210-120722-a-doc",
        f"https://{HOST}{ROOT}/OTHERTOKEN/d/20261210-120722-a-doc",  # its documents: by id
    ],
)
def test_anything_else_on_the_owners_host_is_removed(url):
    assert _filtered(f"[x](<{url}>)") == "x"  # the bracketed form takes any url
    assert "href" not in _filtered(f'<a href="{url}">x</a>', "html")


def test_without_share_refs_every_link_to_the_owners_host_goes():
    url = f"https://{HOST}{ROOT}/OWNTOKEN/share.md"
    out = filter_refs(
        f"[md]({url})", "md", files=set(), shared=lambda i: None, private_hosts={HOST}
    )
    assert out == "md"


# -- through the share server ---------------------------------------------------------


@pytest.fixture
def shares(tmp_path):
    clock = lambda: datetime(2026, 10, 22, 12, 0, tzinfo=timezone.utc)  # noqa: E731
    return Shares(DocStore(tmp_path / "data"), hasher=ScryptHasher(n=2**4), clock=clock)


def test_a_shared_page_keeps_links_to_live_shares_only(shares):
    store = shares.store
    other = shares.create(store.publish(text="# Other", title="Other")["id"])
    gone = shares.create(store.publish(text="# Gone", title="Gone")["id"])
    shares.revoke(gone["token"])
    page = (
        "<p><a href='share.md'>version for agents</a> "
        f"<a href='http://testserver/{other['token']}/#A10'>A10</a> "
        f"<a href='http://testserver/{gone['token']}/'>gone</a> "
        "<a href='http://testserver/annals/'>private</a></p>"
    )
    doc = store.publish(text=page, title="Page", filename="page.html")
    rec = shares.create(doc["id"])
    client = TestClient(mk_share_api(shares=shares, thumbnailer=None))
    for path in ("/", f"/raw/{doc['id']}/page.html"):  # the page, and its raw file
        body = client.get(f"/{rec['token']}{path}").text
        assert f'href="/{rec["token"]}/share.md"' in body
        assert f"http://testserver/{other['token']}/#A10" in body
        assert gone["token"] not in body and "/annals/" not in body
        assert body.count("data-annals-removed") == 2


def test_a_shared_markdown_page_keeps_links_to_live_shares(shares):
    store = shares.store
    other = shares.create(store.publish(text="# Other", title="Other")["id"])
    text = f"[agents](share.md) and [A10](http://testserver/{other['token']}/#A10)"
    rec = shares.create(store.publish(text=text, title="Notes")["id"])
    client = TestClient(mk_share_api(shares=shares, thumbnailer=None))
    body = client.get(f"/{rec['token']}/").text
    assert f"/{rec['token']}/share.md" in body
    assert f"http://testserver/{other['token']}/#A10" in body
    md = client.get(f"/{rec['token']}/share.md").text
    assert f"http://testserver/{other['token']}/#A10" in md


@pytest.mark.parametrize("ws", ["&#9;", "&#10;", "&#13;"])
def test_a_dot_segment_split_by_an_entity_is_still_a_dot_segment(ws):
    url = f"{ROOT}/OTHERTOKEN/.{ws}./.{ws}./annals/"
    assert "annals/" not in _filtered(f'<a href="{url}">x</a>', "html")
    refresh = f'<meta http-equiv="refresh" content="0;url={url}">'
    assert "annals/" not in _filtered(refresh, "html")


@pytest.mark.parametrize(
    "host", [HOST, f"{HOST}:8765", f"{HOST}.", f"{HOST}.:8765", f" {HOST.upper()}:8765"]
)
def test_the_owners_host_is_known_by_its_name_whatever_its_port(host):
    for url in (f"https://{HOST}/notes/", f"http://{HOST}:8765/notes/", f"//{HOST}:99/x"):
        for text, kind in ((f"[n]({url})", "md"), (f'<a href="{url}">n</a>', "html")):
            out = filter_refs(
                text, kind, files=set(), shared=lambda i: None, private_hosts={host}
            )
            assert HOST not in out
    for end in (".", ":", ".:8765.", ":8765:"):  # what a sentence leaves at its end
        for text, kind in (
            (f"// see http://{HOST}:8765{end}", "script"),
            (f"see <http://{HOST}:8765{end}>", "md"),
        ):
            out = filter_refs(
                text, kind, files=set(), shared=lambda i: None, private_hosts={host}
            )
            assert HOST not in out
    elsewhere = f"[n](https://not-{HOST}:8765/notes/)"
    assert elsewhere == filter_refs(
        elsewhere, "md", files=set(), shared=lambda i: None, private_hosts={host}
    )


def test_a_server_on_a_port_removes_links_to_its_own_host(tmp_path):
    store = DocStore(tmp_path)
    text = "[own](http://127.0.0.1:8765/notes/) [six](http://[::1]:8765/notes/) [web](https://web.example/x)"
    doc = store.publish(text=text, title="T")["id"]
    shares = Shares(store, hasher=ScryptHasher(n=2**4))
    token = shares.create(doc)["token"]
    client = TestClient(mk_share_api(shares=shares, thumbnailer=None))
    own, six = "http://127.0.0.1:8765/notes/", "http://[::1]:8765/notes/"
    for host, gone, kept in (("127.0.0.1:8765", own, six), ("[::1]:8765", six, own), ("[::1]", six, own)):  # fmt: skip
        for form in ("/", "/share.md"):
            body = unquote(client.get(f"/{token}{form}", headers={"host": host}).text)
            assert gone not in body
            assert kept in body and "https://web.example/x" in body
        behind = {"host": "elsewhere.example", "x-forwarded-host": host}
        assert gone not in client.get(f"/{token}/share.md", headers=behind).text


def test_a_long_run_of_ports_is_read_once():
    start = time.perf_counter()
    for run in (":1", ".", "1", ":", "1."):
        _url_host("http://h" + run * 20_000 + "x")
    assert time.perf_counter() - start < 3
