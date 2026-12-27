"""The glance check: warned at publish, never a gate."""

import io
import time

import pytest

from annals.__main__ import run
from annals.glance import glance_warning
from annals.store import DocStore
from annals.tools import publish

PARAGRAPH = "The garden club met again and talked about the beds by the gate. " * 6
LONG = "# Minutes\n\n" + (PARAGRAPH + "\n\n") * 12

@pytest.fixture
def sent(tmp_path, monkeypatch):
    """``sent(name, text, *args)``: publish a file of that text; its (exit code, stdout, stderr)."""
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.setenv("ANNALS_TARGET", str(tmp_path / "data"))
    monkeypatch.setenv("ANNALS_BASE_URL", "https://example.com/annals")

    def _sent(name, text, *args):
        src = tmp_path / "in" / name
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(text)
        out, err = io.StringIO(), io.StringIO()
        return run(["publish", str(src), *args], out=out, err=err), out.getvalue(), err.getvalue()  # fmt: skip

    return _sent


def test_a_long_page_is_published_with_one_warning(sent):
    code, out, err = sent("minutes.md", LONG)
    assert code == 0 and out.startswith("https://example.com/annals/d/")
    (line,) = [x for x in err.splitlines() if "at a glance" in x]
    assert line.endswith(
        "minutes.md: hard to take in at a glance: 937 words with no picture, table or diagram, "
        "nothing folded and 0 links"
    )  # counts, never the text


@pytest.mark.parametrize(
    "name, text",
    [
        ("short.md", "# Short\n\nOne line."),
        ("talk.md", "<!-- glance: off: a transcript -->\n" + LONG),
        ("minutes.txt", LONG),
        ("minutes.html", "<h1>Minutes</h1><p>" + PARAGRAPH * 12 + "</p>"),
    ],
)
def test_no_warning(sent, name, text):
    code, _, err = sent(name, text)
    assert code == 0 and "at a glance" not in err


LINKS = " ".join(f"[bed {i}](https://garden.example/{i})" for i in range(8))


@pytest.mark.parametrize(
    "helps",
    [
        "![Beds](beds.png)",
        "Here ![the beds [3]](beds.png) in June.",
        "![Beds][b]\n\n[b]: beds.png",
        '<img src="beds.png" alt="Beds">',
        "<svg viewBox='0 0 1 1'><path d='M0 0'/></svg>",
        "```mermaid\nflowchart LR\n  A --> B\n```",
        "- The way:\n\n  ~~~ mermaid\n  flowchart LR\n  ~~~",
        "| Bed | State |\n|---|---|\n| Gate | planted |",
        "Bed | State\n:--|--:\nGate | planted",
        "> | Bed | State |\n> |---|---|\n> | Gate | planted |",
        "1. The way:\n2. ```mermaid\n   flowchart LR\n   ```",
        "1. ```sh\n   ls\n   ```\n\n![Beds](beds.png)",
        "> ```sh\n> ls\n> ```\n\n![Beds](beds.png)",
        "Write `<!--` to open a comment.\n\n![Beds](beds.png)",
        "```annals ls``` lists them.\n\n![Beds](beds.png)",
        "<table><tr><td>Gate</td></tr></table>",
        "<details><summary>More</summary>\n\nIt rained.\n\n</details>",
        LINKS,
        "## " + LINKS,
        "| " + LINKS + " |",
        " ".join(f"<https://garden.example/{i}>" for i in range(8)),
        "\n".join(f"[bed {i}]: https://garden.example/{i}" for i in range(8)),
    ],
)
def test_a_page_that_helps_its_reader_in_one_way_is_left_alone(helps):
    assert glance_warning(LONG) and glance_warning(f"{LONG}\n{helps}\n\n{PARAGRAPH}") is None


@pytest.mark.parametrize(
    "hidden",
    [
        "```md\n![Beds](beds.png)\n<details>\n| a |\n|---|\n```",
        "<!-- ![Beds](beds.png) <details> -->",
    ],
)
def test_what_a_reader_does_not_see_helps_nobody(hidden):
    assert glance_warning(f"{LONG}\n{hidden}\n") == glance_warning(LONG)


def test_code_and_addresses_are_no_words_to_read():
    short = "# Beds\n\n" + PARAGRAPH
    assert glance_warning(f"{short}\n```py\n{'x = 1; ' * 900}\n```\n") is None
    front = "---\n" + "key: a value\n" * 300 + "---\n"
    assert glance_warning(f"{front}{short}") is None
    assert glance_warning(short + '<p class="a b c" title="d e f">x</p>\n' * 100) is None
    data = "data:image/png;base64," + "ab+/" * 40_000
    assert glance_warning(f"{short}\n{data}\n") is None


@pytest.mark.parametrize("text", ["# head\n\n", "[", "![", "<!--", "a < b ", "List<int is ", "```\n", "~~~a\n", "1. ", "> - ", "1) `", "```a", "---\n", "`" * 299_999 + "a`", "<a b>", "- ", "|-", "https://", "<a ", "data:", "\t", "> "])  # fmt: skip
def test_no_text_makes_a_publish_wait(text):
    start = time.perf_counter()
    glance_warning(text * (300_000 // len(text)))
    glance_warning("x " * 700 + text * (300_000 // len(text)))
    assert time.perf_counter() - start < 3


def test_a_folder_is_measured_by_its_main_page_and_stdin_by_its_text(tmp_path, monkeypatch):  # fmt: skip
    folder = tmp_path / "doc"
    folder.mkdir()
    (folder / "index.md").write_text(LONG)
    (folder / "bed.png").write_bytes(b"x")
    to = {"target": str(tmp_path / "data"), "base_url": "https://example.com/annals"}
    assert "index.md: hard to take in" in publish([str(folder)], **to)["warning"]
    monkeypatch.setattr("sys.stdin", io.StringIO(LONG))
    assert "stdin: hard to take in" in publish(["-"], title="M", **to)["warning"]


def test_every_other_warning_is_kept(sent):
    _, _, err = sent("minutes.md", LONG + "\nTracked in o/r#4.\n")
    assert 0 < err.index("minutes.md: 1 mention without a link") < err.index("at a glance")
    _, _, err = sent("minutes.md", LONG + "\nTracked in o/r#4.\n", "--no-link-check")
    assert "without a link" not in err and "at a glance" in err


def test_what_is_stored_is_what_was_written(sent, tmp_path):
    sent("minutes.md", LONG)
    store = DocStore(tmp_path / "data")
    (doc,) = store.list()
    stored = tmp_path / "data" / "docs" / doc["id"] / doc["main"]
    assert stored.read_text() == LONG
