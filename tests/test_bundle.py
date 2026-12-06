"""``annals bundle-html``: a built web app as one html file that renders in the sandbox (#115)."""

import io

import pytest

from annals.__main__ import run
from annals.bundle import BundleError, bundle_html, check_in_sandbox

INDEX = (
    '<!doctype html><html><head><meta charset="utf-8">'
    '<meta http-equiv="Content-Security-Policy" content="script-src \'self\'">'
    '<link rel="icon" href="/favicon.ico"><link rel="stylesheet" href="/assets/app.css">'
    '<script type="module" crossorigin src="/assets/app.js"></script></head>'
    '<body><div id="root"></div></body></html>'
)


@pytest.fixture
def built(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text(INDEX)
    (tmp_path / "assets/app.css").write_text("#root { color: red } /* </style> */")
    (tmp_path / "assets/app.js").write_text(
        "document.getElementById('root').textContent = 'hello'; var s = '</script>';"
    )
    return tmp_path


def test_a_build_becomes_one_page_with_a_classic_script_after_the_root(built):
    out = bundle_html(built).html
    assert "<style>#root { color: red }" in out and "<\\/style" in out
    assert "<script>document.getElementById" in out and "<\\/script>" in out
    assert 'type="module"' not in out and "src=" not in out
    assert "Content-Security-Policy" not in out and "icon" not in out
    assert out.index('id="root"') < out.index("document.getElementById")
    assert out.rstrip().endswith("</body></html>") and out.count("<script") == 1


def test_an_es_module_with_imports_is_refused_with_the_fix(built):
    (built / "assets/app.js").write_text("import { x } from './chunk.js';\nx();")
    with pytest.raises(BundleError, match="IIFE"):
        bundle_html(built)
    (built / "assets/app.js").write_text("export default 1;")
    with pytest.raises(BundleError, match="ES module"):
        bundle_html(built)


def test_what_it_cannot_inline_is_said_not_guessed(built, tmp_path_factory):
    (built / "assets/app.css").write_text("@font-face { src: url(./f.woff2) } .a { background: url(data:image/png;base64,AA) }")
    result = bundle_html(built)
    assert [w for w in result.warnings if "f.woff2" in w] and len(result.warnings) == 1
    (built / "index.html").write_text('<script src="../outside.js"></script>')
    with pytest.raises(BundleError, match="outside"):
        bundle_html(built)
    (built / "index.html").write_text('<script src="/nope.js"></script>')
    with pytest.raises(BundleError, match="not in"):
        bundle_html(built)


def test_remote_scripts_and_inline_ones_stay_as_they_are(built):
    (built / "index.html").write_text(
        '<head><script src="https://cdn.example.com/x.js"></script><script>var a = 1;</script></head><body></body>'
    )
    out = bundle_html(built).html
    assert 'src="https://cdn.example.com/x.js"' in out and "var a = 1;" in out


def test_the_cli_prints_or_writes_the_page_and_names_the_fix(built, tmp_path):
    out, err = io.StringIO(), io.StringIO()
    assert run(["bundle-html", str(built)], out=out, err=err) == 0
    assert "<style>" in out.getvalue()
    target = tmp_path / "page.html"
    assert run(["bundle-html", str(built), "-o", str(target)], out=io.StringIO(), err=io.StringIO()) == 0
    assert "document.getElementById" in target.read_text()
    (built / "assets/app.js").write_text("import 'x';")
    err = io.StringIO()
    assert run(["bundle-html", str(built)], out=io.StringIO(), err=err) == 1
    assert "IIFE" in err.getvalue()


def test_the_sandbox_check_passes_a_working_page_and_reports_a_broken_one(built):
    # (also the proof it runs where an event loop is already running: CI's runner leaves one)
    pytest.importorskip("playwright")
    assert check_in_sandbox(bundle_html(built).html, settle_s=0.3) == []
    (built / "assets/app.js").write_text("throw new Error('boom');")
    problems = check_in_sandbox(bundle_html(built).html, settle_s=0.3)
    assert any("boom" in p for p in problems)



@pytest.fixture
def tricky(tmp_path):
    """The folder of #150: ordering, a commented-out script, module forms, an upper-case closer."""
    files = {
        "config.js": "window.CFG={ok:1};",
        "chunk.js": "const a=1;export{a as b};",
        "meta.js": 'console.log(new URL("x", import.meta.url));',
        "upper.js": 'var s="</SCRIPT><img src=x onerror=alert(1)>";',
        "old.js": 'document.body.dataset.old="ran";',
    }
    for name, body in files.items():
        (tmp_path / name).write_text(body)
    return tmp_path


def _page(tmp_path, head="", body=""):
    (tmp_path / "index.html").write_text(
        f'<html><head>{head}</head><body><div id="root"></div>{body}</body></html>'
    )


def test_classic_scripts_keep_their_order_with_inline_ones(tricky):
    _page(
        tricky,
        head='<script src="config.js"></script><script>document.title = window.CFG ? "ok" : "BROKEN";</script>',
    )
    out = bundle_html(tricky).html
    assert out.index("window.CFG={ok:1}") < out.index('document.title = window.CFG')


def test_a_module_script_still_runs_after_the_root(tricky):
    (tricky / "m.js").write_text("document.title='m';")
    _page(tricky, head='<script type="module" src="m.js"></script>')
    out = bundle_html(tricky).html
    assert out.index('id="root"') < out.index("document.title='m'")


def test_a_commented_out_script_is_left_alone(tricky):
    _page(tricky, head='<!-- <script src="gone.js"></script> --><!-- <script src="old.js"></script> -->')
    out = bundle_html(tricky).html
    assert '<script src="gone.js">' in out and "dataset.old" not in out


@pytest.mark.parametrize("script", ["chunk.js", "meta.js"])
def test_module_syntax_in_any_form_is_refused_with_the_fix(tricky, script):
    _page(tricky, body=f'<script type="module" src="{script}"></script>')
    with pytest.raises(BundleError, match="IIFE"):
        bundle_html(tricky)


def test_the_closing_tag_is_escaped_in_any_case(tricky):
    _page(tricky, body='<script src="upper.js"></script>')
    out = bundle_html(tricky).html
    assert "<\\/SCRIPT>" in out and out.count("</script>") == 1


@pytest.mark.parametrize(
    "lib, comment",
    [('window.tpl = "<p></body>";', ""), ("var a = 1;", "<!-- moved out of </body> -->")],
)
def test_deferred_scripts_go_before_the_pages_own_body_closer(tmp_path, lib, comment):
    """A ``</body>`` in an inlined classic script or in a comment is not the page's (#158)."""
    (tmp_path / "index.html").write_text(
        f'<html><head><script src="lib.js"></script></head><body>{comment}<div id=root></div>'
        '<script type="module" src="main.js"></script></body></html>'
    )
    (tmp_path / "lib.js").write_text(lib)
    (tmp_path / "main.js").write_text('document.getElementById("root").textContent="ok";')
    html = bundle_html(tmp_path).html
    assert f"<script>{lib}</script>" in html  # the classic script whole, where it stood
    assert html.index("<div id=root>") < html.index("textContent")
    assert html.endswith('textContent="ok";</script></body></html>')
