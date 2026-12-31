"""Files an html page loads from beside it: warned at publish, since Chrome refuses them behind a login."""

import io

import pytest

from annals.__main__ import run
from annals.beside import beside_warning, files_beside

FILES = {"index.html", "app.js", "look.css", "bird song.mp3", "img/a.png", "sub/page.html"}  # fmt: skip


@pytest.mark.parametrize(
    "tag, name",
    [
        ('<script src="app.js"></script>', "app.js"),
        ('<SCRIPT SRC="./app.js?v=2#x"></SCRIPT>', "app.js"),
        ('<link rel="Stylesheet" href="look.css">', "look.css"),
        ('<audio><source src="bird%20song.mp3"></audio>', "bird song.mp3"),
        ('<img src="img/a.png">', "img/a.png"),
        ('<video poster="img/a.png"></video>', "img/a.png"),
    ],
)
def test_a_file_loaded_by_a_tag_is_found(tag, name):
    assert files_beside(tag, FILES) == [name]


@pytest.mark.parametrize(
    "tag",
    [
        '<script src="https://cdn.example/app.js"></script>',
        '<script src="//cdn.example/app.js"></script>',
        '<img src="data:image/png;base64,AAAA">',
        '<img src="missing.png">',
        '<a href="sub/page.html">a link is followed, not loaded</a>',
        '<link rel="alternate" type="application/pdf" href="app.js">',
        "<script>const s = '<img src=\"img/a.png\">'</script>",
        '<!-- <script src="app.js"></script> -->',
        '<img src="http://[bad">',
        "<img src>",
    ],
)
def test_what_is_not_loaded_from_beside_is_left_alone(tag):
    assert beside_warning(tag, FILES) is None


def test_names_are_read_from_the_folder_of_the_page():
    assert files_beside('<img src="../img/a.png">', FILES, page="sub/page.html") == ["img/a.png"]  # fmt: skip


def test_many_files_are_counted_not_listed():
    names = [f"p{i}.png" for i in range(9)]
    said = beside_warning("".join(f'<img src="{n}">' for n in names), names)
    assert "p0.png, p1.png, p2.png and 6 more from beside it" in said


@pytest.fixture
def publish(tmp_path, monkeypatch):
    monkeypatch.setenv("ANNALS_TARGET", str(tmp_path / "data"))
    monkeypatch.setenv("ANNALS_BASE_URL", "https://example.com/annals")

    def _publish(html):
        site = tmp_path / "site"
        site.mkdir()
        (site / "index.html").write_text(html)
        (site / "app.js").write_text("document.title = 'x'")
        out, err = io.StringIO(), io.StringIO()
        code = run(["publish", str(site), "--title", "Birds"], out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    return _publish


def test_a_folder_page_is_published_with_the_warning(publish):
    code, out, err = publish('<!doctype html><script src="app.js"></script>')
    assert code == 0 and out.startswith("https://example.com/annals/d/")
    assert "index.html: loads app.js from beside it" in err


def test_a_page_with_everything_inside_has_no_warning(publish):
    code, _, err = publish("<!doctype html><script>document.title = 'x'</script>")
    assert code == 0 and "beside it" not in err
