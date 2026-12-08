"""A shared html page is the owner's page: its scripts run as written (#172, #171).

The share filter removes references the recipient may not follow. Script text is code, not
markup: reading it as html attributes turned ``a=i.data={}`` into ``a=i.data-annals-removed``
and the page's module never ran. And a long ``data:`` run made the filter take minutes.
"""

import time

import pytest
from fastapi.testclient import TestClient

from annals.share import (
    REMOVED_LINK,
    ScryptHasher,
    Shares,
    filter_refs,
    references,
    script_bodies,
    text_kind,
)
from annals.share_api import mk_share_api
from annals.store import DocStore

SECRET_ID = "20261119-075018-secret-page-4a58"
#: minified-bundle shapes that look like attributes, urls or css to a markup reader
BUNDLE = (
    'var a=i.data={},o=i.NATIVE=i.src="x",s=href=1;'
    "const u=new URL(p,location.href),k=url(q);"
    'fetch("data/x.json");el.innerHTML=`<img src="${n}">`;'
)
#: a large inline image: base64 holds many slashes, and no whitespace to end a url run
BIG_IMAGE = "data:image/jpeg;base64," + ("ab/+cd/E" * 64_000)


def _html(text, **kw):
    kw.setdefault("files", {"ok.png"})
    kw.setdefault("shared", lambda i: None)
    kw.setdefault("private_hosts", {"private.host"})
    return filter_refs(text, kw.pop("kind", "html"), **kw)


def test_a_scripts_text_is_kept_as_written():
    page = (
        '<html><head><script type="module">' + BUNDLE + "</script>"
        '<script type="application/json" id="d">{"src": "a/b", "data": 1}</script>'
        '</head><body><img src="ok.png"></body></html>'
    )
    assert _html(page) == page


def test_an_annals_page_named_in_a_script_still_goes():
    url = f"https://h.example/annals/d/{SECRET_ID}"
    out = _html(f'<script>const a="{url}", b="{SECRET_ID}";{BUNDLE}</script>')
    assert SECRET_ID not in out and REMOVED_LINK in out and BUNDLE in out


def test_markup_around_scripts_is_still_filtered():
    out = _html(
        '<p title="<script>"><a href="http://private.host/x">a</a></p>'
        '<!-- <script> --><img src="secret.png">'
        f'<script>{BUNDLE}</script><a href="secret.png">b</a>'
    )
    assert "private.host" not in out and "secret.png" not in out
    assert BUNDLE in out


def test_a_script_file_is_code_and_kept_as_written():
    code = BUNDLE + f'\nconst page="/annals/d/{SECRET_ID}";'
    assert text_kind("lib/app.js") == "script"
    out = _html(code, kind=text_kind("lib/app.js"))
    assert out.startswith(BUNDLE) and SECRET_ID not in out


def test_a_large_inline_image_is_kept_and_quick():
    page = f'<p>x</p><img src="{BIG_IMAGE}"><a href="/annals/d/{SECRET_ID}">y</a>'
    t = time.time()
    out = _html(page)
    refs = references(page, "html")
    assert time.time() - t < 3  # minutes before #171
    assert BIG_IMAGE in out and SECRET_ID not in out
    assert refs["ids"] == [SECRET_ID]


def test_script_bodies_end_where_a_browser_ends_them():
    t = '<script>"</scr"+"ipt>"</script><SCRIPT src=x></SCRIPT ><script/>a<b>'
    assert [t[s:e] for s, e in script_bodies(t)] == ['"</scr"+"ipt>"', "", "a<b>"]


# -- end to end: the share serves the page the owner sees ----------------------------------


@pytest.fixture
def served(tmp_path):
    store = DocStore(tmp_path / "data")
    src = tmp_path / "viewer"
    src.mkdir()
    page = (
        "<!doctype html><html><head><title>Viewer</title>"
        f'<script type="module">{BUNDLE}</script></head>'
        f'<body><canvas id="c"></canvas><img src="{BIG_IMAGE}"></body></html>'
    )
    (src / "index.html").write_text(page)
    (src / "app.js").write_text(BUNDLE)
    meta = store.publish(src, title="Viewer")
    shares = Shares(store, hasher=ScryptHasher(n=2**4))
    rec = shares.create(meta["id"])
    client = TestClient(mk_share_api(shares=shares, thumbnailer=None))
    return client, f"/{rec['token']}", meta


def test_the_share_page_runs_the_owners_scripts(served):
    client, link, meta = served
    r = client.get(f"{link}/")
    assert r.status_code == 200
    assert f'<script type="module">{BUNDLE}</script>' in r.text
    assert BIG_IMAGE in r.text
    csp = r.headers["content-security-policy"]
    assert "allow-scripts" in csp and "allow-same-origin" not in csp
    js = client.get(f"{link}/raw/{meta['id']}/app.js")
    assert js.status_code == 200 and js.text == BUNDLE


# -- one share function behind the page's Share button and `annals share` -----------------


def test_the_share_button_and_the_cli_make_the_same_link(tmp_path, monkeypatch):
    import io
    import json

    from annals.__main__ import run
    from annals.api import mk_app
    from annals.auth import no_auth

    data = tmp_path / "data"
    monkeypatch.setenv("ANNALS_TARGET", str(data))
    monkeypatch.setenv("ANNALS_BASE_URL", "https://example.com/annals")
    monkeypatch.delenv("ANNALS_SHARE_BASE_URL", raising=False)
    monkeypatch.delenv("ANNALS_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    store = DocStore(data)
    src = tmp_path / "viewer"
    src.mkdir()
    (src / "index.html").write_text(
        f'<html><body><img src="a.png"><script type="module">{BUNDLE}</script></body></html>'
    )
    (src / "a.png").write_bytes(b"a")
    (src / "b.png").write_bytes(b"b")
    meta = store.publish(src, title="Viewer")
    choices = {"include": ["a.png"], "expires": "30d"}

    app = mk_app(store=store, authorizer=no_auth)
    client = TestClient(app, follow_redirects=False)
    made = client.post("/annals/api/shares", json={"ref": meta["id"], **choices})
    assert made.status_code == 200, made.text
    by_button = made.json()

    out, err = io.StringIO(), io.StringIO()
    argv = ["share", meta["id"], "--include", "a.png", "--expires", "30d"]
    assert run(argv, out=out, err=err) == 0, err.getvalue()
    by_cli = out.getvalue().strip().rstrip("/").rsplit("/", 1)[1]

    listed = {s["token"]: s for s in client.get("/annals/api/shares").json()["shares"]}
    a, b = listed[by_button["token"]], listed[by_cli]
    for key in ("root", "docs", "title", "protected"):
        assert a[key] == b[key], key
    assert a["expires"][:10] == b["expires"][:10]
    assert by_button["links"]["markdown"] == by_button["url"] + "share.md"

    def served(token):
        page = client.get(f"/annals/shared/{token}/").text
        return page.replace(token, "<token>")

    assert served(by_button["token"]) == served(by_cli)
    assert f'<script type="module">{BUNDLE}</script>' in served(by_cli)
    for token in (by_button["token"], by_cli):
        assert (
            client.get(f"/annals/shared/{token}/raw/{meta['id']}/b.png").status_code
            == 404
        )


# -- the adversarial review: where a parser sees a script that a browser does not ----------

OWNER = "https://owner.example/secret/x"


@pytest.mark.parametrize(
    "page",
    [
        f'<noscript><script></noscript><a href="{OWNER}">x</a>',
        f'<xmp><script></xmp><a href="{OWNER}">x</a>',
        f'<svg><script/></svg><a href="{OWNER}">x</a>',
        f'<svg><script>x<img src="{OWNER}"></script></svg>',
        f"<script>el.innerHTML='<a href=\"{OWNER}\">';a.data={{}}</script>",
        '<script>var j={"u":"https:\\/\\/owner.example\\/secret\\/x"}</script>',
    ],
)
def test_the_owners_host_never_survives_a_script_exemption(page):
    out = _html(page, private_hosts={"owner.example"})
    assert "owner.example" not in out, out


def test_code_files_lose_the_owners_urls_and_keep_their_code():
    out = _html(
        f'fetch("{OWNER}");a.data={{}};// a comment',
        kind="script",
        private_hosts={"owner.example"},
    )
    assert out == f'fetch("https://{REMOVED_LINK}");a.data={{}};// a comment'


def test_bare_annals_urls_find_what_the_old_pattern_found():
    import random
    import re

    from annals.share import ANNALS_ID, bare_annals_urls

    old = re.compile(
        rf"(?:https?://|/)[^\s<>()\"'\]]*?/(?:d|g|raw|thumb|docs|groups)/{ANNALS_ID}[^\s<>()\"'\]]*"
    )
    parts = [
        "/",
        "d",
        "h",
        "http://",
        "https://",
        " ",
        "x",
        '"',
        "20261119-075018-ab",
        "-c",
        "/d/",
        "raw",
        "/raw/",
    ]
    rnd = random.Random(7)
    for _ in range(20000):
        t = "".join(rnd.choice(parts) for _ in range(rnd.randint(1, 16)))
        assert list(bare_annals_urls(t)) == [m.span() for m in old.finditer(t)], t


# -- #180: what a review of #173 found ------------------------------------------------------


def test_a_removed_link_leaves_a_line_comment_a_comment():
    out = _html(
        "x=1;//owner.example hack", kind="script", private_hosts={"owner.example"}
    )
    assert out == f"x=1;//{REMOVED_LINK} hack"
    assert "owner.example" not in out


@pytest.mark.parametrize("tag", ["iframe", "noembed", "noframes"])
def test_markup_after_a_raw_text_script_is_still_filtered(tag):
    out = _html(f'<{tag}><script></{tag}><img src="secret.png"><img src="ok.png">')
    assert "secret.png" not in out and "ok.png" in out


def test_a_self_closed_script_in_svg_opens_no_script():
    page = '<svg><script/></svg><img src="secret.png"><script>a.data={}</script>'
    assert [page[a:b] for a, b in script_bodies(page)] == ["a.data={}"]
    out = _html(page)
    assert "secret.png" not in out and "<script>a.data={}</script>" in out


def _doc(tmp_path):
    store = DocStore(tmp_path / "data")
    src = tmp_path / "doc"
    src.mkdir()
    (src / "index.md").write_text("# Doc\n\n![a](a.png)\n")
    (src / "a.png").write_bytes(b"a")
    (src / "private-notes.txt").write_text("not for the link")
    meta = store.publish(src, title="Doc")
    return store, meta, Shares(store, hasher=ScryptHasher(n=2**4))


def test_an_empty_password_never_makes_an_open_link(tmp_path):
    from annals.share import make_share

    store, meta, shares = _doc(tmp_path)
    with pytest.raises(ValueError, match="empty"):
        make_share(shares, meta["id"], password="")
    assert shares.list() == []
    assert make_share(shares, meta["id"])["protected"] is False


def test_sources_limits_one_documents_share_as_it_does_a_groups(tmp_path):
    from annals.share import make_share

    store, meta, shares = _doc(tmp_path)
    rec = make_share(shares, meta["id"], files="sources")
    assert sorted(rec["docs"][meta["id"]]) == ["a.png", "index.md"]
    assert "private-notes.txt" in make_share(shares, meta["id"])["docs"][meta["id"]]


def test_a_self_closed_script_in_an_xhtml_page_opens_no_script():
    page = (
        '<html xmlns="http://www.w3.org/1999/xhtml"><body><script/>'
        '<img src="secret.png"/></body></html>'
    )
    assert list(script_bodies(page, xml=True)) == []
    assert "secret.png" not in _html(page, kind="xhtml")


def test_the_cli_refuses_an_empty_password_from_stdin(tmp_path, monkeypatch):
    import io

    from annals.__main__ import run

    data = tmp_path / "data"
    monkeypatch.setenv("ANNALS_TARGET", str(data))
    monkeypatch.setenv("ANNALS_BASE_URL", "https://example.com/annals")
    monkeypatch.delenv("ANNALS_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    store, meta, _ = _doc(tmp_path)
    monkeypatch.setattr("sys.stdin", io.StringIO("\n"))
    out, err = io.StringIO(), io.StringIO()
    assert run(["share", meta["id"], "--password", "-"], out=out, err=err) == 1
    assert out.getvalue() == "" and "empty" in err.getvalue()


# -- #180, second review: where the parser and a browser could disagree, filter more -------


@pytest.mark.parametrize(
    "page",
    [
        '<svg><script><img src="secret.png"></script></svg>',
        '<math><script><img src="secret.png"></script></math>',
        '<svg></math><script/><img src="secret.png"></script>',
        '<svg><foreignObject><p></svg></p></foreignObject><script/><img src="secret.png"></script>',
        '<noscript><div style="background:u&#114;l(secret.png)"></div></noscript>',
        '<noscript><div style="background:u\\72 l(secret.png)"></div></noscript>',
        '<svg><image x:href="secret.png" xmlns:x="http://www.w3.org/1999/xlink"/></svg>',
        '<svg><set attributeName="href" to="secret.png"/></svg>',
    ],
)
def test_no_unshared_file_survives_where_parsers_could_disagree(page):
    assert "secret.png" not in _html(page)


@pytest.mark.parametrize(
    "page, kind",
    [
        (
            '<html xmlns="http://www.w3.org/1999/xhtml"><script><img src="secret.png"/></script></html>',
            "xhtml",
        ),
        (
            '<svg><script><img xmlns="http://www.w3.org/1999/xhtml" src="secret.png"/></script></svg>',
            "svg",
        ),
    ],
)
def test_an_xml_page_has_no_script_exemption(page, kind):
    assert "secret.png" not in _html(page, kind=kind)


def test_xml_is_decided_by_the_extension():
    assert text_kind("a.xhtml") == "xhtml" and text_kind("a.xht") == "xhtml"
    assert text_kind("a.svg") == "svg" and text_kind("a.html") == "html"


def test_an_html_script_after_inline_svg_is_still_code():
    page = '<svg><path d="M0"/></svg><svg/><script>a.data={};el.src="x.png"</script>'
    assert 'a.data={};el.src="x.png"' in _html(page)


@pytest.mark.parametrize(
    "code, out",
    [
        ("x=1 /* //owner.example/a*/;y=2", f"x=1 /* //{REMOVED_LINK}*/;y=2"),
        ("// https://owner.example, ask", f"// https://{REMOVED_LINK}, ask"),
        ('"https:/\\\\owner.example/p"', f'"https:/\\\\{REMOVED_LINK}"'),
    ],
)
def test_a_removed_url_ends_where_its_host_ends(code, out):
    assert _html(code, kind="script", private_hosts={"owner.example"}) == out


def test_a_blank_password_is_refused_too(tmp_path):
    from annals.share import make_share

    _, meta, shares = _doc(tmp_path)
    with pytest.raises(ValueError, match="blank"):
        make_share(shares, meta["id"], password="        ")
