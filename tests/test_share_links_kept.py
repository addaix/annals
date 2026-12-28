"""A link to a live share stays in shared text, although it is on the owner's host: the
share's token is the access. A revoked or unknown share's link, and any other path on the
owner's host, still go."""

import time
from datetime import datetime, timezone
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from annals.share import ScryptHasher, ShareRefs, Shares, _browser_hosts, _url_host, filter_refs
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


def _shared(text, kind, host):
    return filter_refs(
        text, kind, files=set(), shared=lambda i: None, private_hosts={host}
    )


ELSEWHERE = "http://web.example/x"


@pytest.mark.parametrize(
    "host, spelled",
    [
        (HOST, "ow\tner.example"),  # a browser deletes it
        (HOST, "owner\u3002example"),
        (HOST, "owner\uff0eexample"),
        (HOST, "\uff4f\uff57\uff4e\uff45\uff52.example"),
        (HOST, "ow\u00adner.example"),
        (HOST, "%6Fwner.example"),
        ("127.0.0.1", "127.1"),
        ("127.0.0.1", "2130706433"),
        ("127.0.0.1", "0x7f.0.0.1"),
        ("127.0.0.1", "0177.0.0.1"),
        ("[::1]", "[0:0:0:0:0:0:0:1]"),
        ("xn--bcher-kva.example", "b\u00fccher.example"),
        ("xn--bcher-kva.example", "BU\u0308CHER.example"),
        ("b\u00fccher.example", "xn--bcher-kva.example"),
        ("\u2603", "\u2603"),  # a name of signs alone
        ("\u2764.\u2603", "\u2764.\u2603"),
        (
            "own.xn--fzc2c9e2c",
            "own.\u0dbd\u0d82\u0d9a\u0dcf",
        ),  # it ends in a vowel sign
        (HOST, "ow\u2061ner.example"),
        ("xn--pxavbq.example", "\u039f\u0394\u039f\u03a3.example"),
        ("::1", "[::1]"),
        ("127.0.0.1", "[::ffff:127.0.0.1]"),
        ("\u039f\u0394\u039f\u03a3.example", "xn--pxavbq.example"),
    ],
)
def test_the_owners_host_is_known_in_each_spelling_a_browser_reads(host, spelled):
    for at in (spelled, f"{spelled}:8765", f"{spelled}."):
        url = f"http://{at}/notes/"
        html = f'<a href="{url}">n</a> <a href="{ELSEWHERE}">w</a>'
        out = _shared(html, "html", host)
        assert "/notes/" not in out and ELSEWHERE in out
        if "\t" not in url:  # no url in a text, or in code, has a tab in it
            assert _shared(f"[n]({url})", "md", host) == "n"
            code = f"fetch('{url}'); fetch('{ELSEWHERE}')"
            out = _shared(code, "script", host)
            assert "/notes/" not in out and ELSEWHERE in out


@pytest.mark.parametrize(
    "after",
    ["\u3002\u7136\u540e", "\uff0e\u7136", "\u201dand", "\u2026more", "\u3001x"],
)
def test_what_follows_a_host_in_code_does_not_make_it_another(after):
    out = _shared(f"// http://{HOST}{after}\nfetch('{ELSEWHERE}')", "script", HOST)
    assert HOST not in out and after in out and ELSEWHERE in out


@pytest.mark.parametrize(
    "end", ["]", ",", ";", "!", "],", ":8765]", ":8765,", "**", "'"]
)
@pytest.mark.parametrize("host", [HOST, "127.0.0.1", "[::1]"])
def test_what_a_sentence_leaves_after_a_link_is_no_part_of_its_host(host, end):
    assert host in _browser_hosts(f"http://{host}{end}", in_text=True)
    if end != "'":
        assert host not in _shared(f"see <http://{host}{end}>", "md", host)
    if end.endswith("]"):
        assert host not in _shared(f"// see [http://{host}{end}", "script", host)


@pytest.mark.parametrize(
    "host, other",
    [
        (HOST, "owner.example,web.example"),
        (HOST, "owner-.example"),
        (HOST, "owner.example-web.example"),
        (HOST, "xn--owner.example"),
        ("127.0.0.1", "127.0.0.2"),
        ("127.0.0.1", "127.0.0.1.web.example"),
        ("127.0.0.1", "127.256"),
        ("127.0.0.1", "2130706434"),
        ("127.0.0.1", "127.0.0.0.1"),
        ("127.0.0.1", "0127.0.0.1"),  # octal: 87.0.0.1
        ("[::1]", "[::2]"),
        ("strasse.example", "stra\u00dfe.example"),
        ("own.\u0dbd\u0d82\u0d9a\u0dcf", "own.\u0dbd\u0d82\u0d9a"),
        ("xn--bcher-kva.example", "bucher.example"),
    ],
)
def test_another_host_is_kept_however_near(host, other):
    link = f"[n](http://{other}/notes/)"
    assert _shared(link, "md", host) == link


def test_a_long_host_is_read_once():
    start = time.perf_counter()
    for run in ("\u00e9", "\u00e9.", "]", "[", "0x", "\u00ad", "9", "9.", "%5D"):
        for end in ("", "x"):
            for n in (1_000, 20_000):
                _browser_hosts("http://" + run * n + end, in_text=True)
    many = "".join(map(chr, range(0x4E00, 0x9000)))
    _browser_hosts(f"http://{many[:4000]}.example", in_text=True)
    assert time.perf_counter() - start < 3


@pytest.mark.parametrize(
    "host",
    [HOST, "OWNER.example.", f"{HOST}:8765", "a_b.example", "localhost", "*", "\u2603", "x" * 70 + "\u00e9.example",
     "127.0.0.1", "0x7f.1", "[::1]:8765", "2001:db8::1", "fe80::1", "2001:db8::a:8765", "b\u00fccher.example"],
)  # fmt: skip
def test_a_link_with_the_owners_host_just_as_it_is_given_goes(host):
    for url in (f"http://{host}/notes/", f"//{host}/notes/", f"http://u@{host}/notes/"):
        assert _shared(f"[n]({url})", "md", host) == "n"
        assert "/notes/" not in _shared(f'<a href="{url}">n</a>', "html", host)
        if host[0] not in "*\u2603":  # no letter begins such a host in code
            assert "/notes/" not in _shared(f"f('{url}')", "script", host)


def test_a_host_too_long_for_a_browser_is_compared_as_it_is_written():
    name = "a." * 2100 + "example"
    assert _shared(f"[n](http://{name}/notes/)", "md", f"{name.upper()}:8765") == "n"


def test_the_owners_hosts_may_come_one_by_one():
    text = f"[n](http://{HOST}/notes/) [n](http://owner\u3002example/notes/)"
    out = filter_refs(text, "md", files=set(), shared=lambda i: None, private_hosts=iter([HOST]))  # fmt: skip
    assert out == "n n"


def test_a_host_in_code_ends_where_two_slashes_follow_it():
    assert "owner" not in _shared("f('http://owner\u3002example//notes/')", "script", HOST)
    near = "'\u00e9 http://owner.examplex//notes/'"
    assert _shared(near, "script", HOST) == near


def test_a_url_right_after_another_in_code_is_judged_by_itself():
    own = "http://owner\u3002example/notes/"
    for between in ("\u3001", "\u3001//web.example\u3001"):
        out = _shared(f"'{ELSEWHERE[:-2]}{between}{own}'", "script", HOST)
        assert "/notes/" not in out and ELSEWHERE[:-2] in out
