"""Publishing warns about issues and messages a document mentions without a link, and still publishes."""

import io
import time

import pytest

from annals.__main__ import run
from annals.linkcheck import relative_links, unlinked_mentions


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("ANNALS_TARGET", str(tmp_path / "data"))
    monkeypatch.setenv("ANNALS_BASE_URL", "https://example.com/annals/")
    monkeypatch.delenv("ANNALS_CONFIG", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))


def test_mentions_found_and_links_respected():
    doc = "\n".join(
        [
            "# Catch-up, 2026-10-04 → 2026-11-07",
            "- Jahrl asked on 10-29 in #tech-app-test what was missing.",
            "- Jahrl [asked on 10-29](https://x.slack.com/archives/C1/p1793282410143959).",
            "- Open: o/r#3 and #4; done: [o/r#5](https://github.com/o/r/issues/5).",
            "```",
            "Karl asked on 10-29, see #9",
            "```",
        ]
    )
    got = [(m.line, m.kind) for m in unlinked_mentions(doc)]
    assert got == [(2, "message"), (4, "issue"), (4, "issue")]


def test_publish_warns_on_stderr_and_still_prints_the_link(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    src = tmp_path / "r.md"
    src.write_text("# R\n\nKarl asked in a thread on 11-06; tracked in o/r#4.\n")
    out, err = io.StringIO(), io.StringIO()
    assert run(["publish", str(src)], out=out, err=err) == 0
    assert out.getvalue().startswith("https://example.com/annals/d/")
    assert "r.md: 2 mentions without a link" in err.getvalue()


def test_publish_without_link_check_is_silent(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    src = tmp_path / "r.md"
    src.write_text("# R\n\nKarl asked in a thread on 11-06.\n")
    out, err = io.StringIO(), io.StringIO()
    assert run(["publish", str(src), "--no-link-check"], out=out, err=err) == 0
    assert "without a link" not in err.getvalue()


def test_a_colour_is_not_an_issue_but_a_real_reference_still_is():
    got = [
        m.ref
        for m in unlinked_mentions(
            "Surface #121212, text #0b0b12; fixed in #31 and o/r#121212."
        )
    ]
    assert got == ["#31", "o/r#121212"]


def test_the_shapes_of_one_message_are_still_found():
    for line in [
        "Karl said on 2026-10-29 that it broke.",
        "See Karl's message of 10-29.",
        "The thread from 2026-10-29 has it.",
        "On 10-29 Karl wrote that it broke.",
    ]:
        assert [m.kind for m in unlinked_mentions(line)] == ["message"], line


def test_more_real_shapes_are_found():
    for line in [
        "the Slack message 2026-10-29 says so",
        "Karl's 10-29 message",
        "Karl replied 10-29: fine.",
        "- 10-29: Karl wrote that it broke",
        "2026-10-29 Karl wrote that it broke",
        "| Karl | said on 10-29 |",
        "O'Brien's message of 10-29 and Jean-Luc's reply from 10-30",
        "Karl's post of 10-29",
    ]:
        assert [m.kind for m in unlinked_mentions(line)] == ["message"], line


def test_prose_with_a_date_and_a_conversation_word_far_apart_is_not_flagged():
    for line in [
        "Released on 2026-05-01; its documentation said nothing about this.",
        "archived on 2026-09-18, as the README said",
        "The deadline of 2026-12-01 was set; nobody replied.",
        "Updated 10-29: the reply rate is 4.",
        "at 10-29% load the message queue grows",
        "| archived, last push 2026-09-18 | can post to a URL |",
    ]:
        assert unlinked_mentions(line) == [], line


def test_eight_digit_colours_too():
    assert unlinked_mentions("Overlay #12121280 on #121212.") == []


@pytest.mark.parametrize(
    "text, found",
    [
        ("[it][r]\n\n[r]: b.md", [(3, "b.md")]),
        ("[R][] and [ r ]\n\n[r]:\n  <b c.md> 'T'", [(4, "b c.md")]),
        ("[a [n] b](b.md)", [(1, "b.md")]),
        ("[it](b.md 'T') [it](c.md (T))", [(1, "b.md"), (1, "c.md")]),
        ("[it](<b c.md>)", [(1, "b c.md")]),
        ("[it\nover](b.md)", [(2, "b.md")]),
        ("[it](b_(1).md) (see [it](c.md))", [(1, "b_(1).md"), (1, "c.md")]),
        (
            r"[it](b\_c.md) \![it](d.md) \\[it](e.md)",
            [(1, n) for n in ("b_c.md", "d.md", "e.md")],
        ),
        ("[![a picture](i.png)](b.md)", [(1, "b.md")]),
        ("```\n[no](a.md)\n```\n[`code`](b.md)", [(4, "b.md")]),
        ("![no](i.png) ![no][r] ![r]\n\n[r]: i.png", []),
        ("[r]: unused.md", []),
        ("a note[^1] and [a tick]\n\n[^1]: note.md", []),
        (r"\[no](b.md)", []),
        ("[no\n\nlink](b.md) `[r]`\n\n[r]: b.md", []),
        ("[see [a](b.md) for more](c.md)", [(1, "b.md")]),
        ("in [0, 1) see\n[a](b.md) then ](z.md)", [(2, "b.md")]),
        ("[a]`x`(b.md) [a](`b.md`)", []),
        ("[a](\n\nb.md) [a](b.md\n\n'T')", []),
        ("[a](\nb.md\n'T'\n)", [(2, "b.md")]),
        ("![a [b] c](i.png)", []),
        ('[see [a](b.md "T") for](c.md)', [(1, "b.md")]),
        ("[see [a](<b c.md>) for](c.md)", [(1, "b c.md")]),
        ("[see [a]( b.md ) for](c.md)", [(1, "b.md")]),
        ('[a](b.md"x y") [r]\n\n[r]: b.md"x y"', []),
        ("[a](<b.md)", []),
        ("[`a.py`]\n\n[`a.py`]: a.md\n[`b.py`]: b.md", [(3, "a.md")]),
        ("[`b.py`]\n\n[`a.py`]: a.md\n[`b.py`]: b.md", [(4, "b.md")]),
        ("[a](\U00100000.md) `x`", [(1, "\U00100000.md")]),
        ('[a](b.md "a \\" b") \\`[b](c.md)\\`', [(1, "b.md"), (1, "c.md")]),
        ("\\\\\\[a](b.md) \\\\\\\\[a](c.md)", [(1, "c.md")]),
        (
            "[Array[int](N, M) docs](b.md) [f[0](see below)](c.md)",
            [(1, "b.md"), (1, "c.md")],
        ),
        ("![a\nb](i.png) [x](c.md)", [(2, "c.md")]),
        (r"[a](b(\)).md) [a \] b](c.md)", [(1, "b()).md"), (1, "c.md")]),
        ("[r]\n\n  [r]: b.md", [(3, "b.md")]),
        ("[r]\n\n    [r]: b.md", []),
        ("[r]\n\n[r]: see the plan", []),
        ("[x](https://a.b)\n\n[x]: old.md", []),
        ("[r]: b.md\n\n[r] [x](c.md)", [(1, "b.md"), (3, "c.md")]),
        ("[R] [a  b]\n\n[r]: b.md\n[a b]: c.md", [(3, "b.md"), (4, "c.md")]),
        ("[a](<>)", []),
    ],
)
def test_each_way_markdown_writes_a_link_is_seen(text, found):
    assert relative_links(text) == found


def test_more_codes_than_there_are_marks_change_no_target():
    codes = " ".join(f"`{n}`" for n in range(65_600))
    text = codes + r" [a](e\_f.md) [b\]](g.md)"
    assert relative_links(text) == [(1, "e_f.md"), (1, "g.md")]
    taken = "".join(map(chr, range(0x100000, 0x10FFFE)))
    assert relative_links(f"{taken} `x` [a](b.md)") == [(1, "b.md")]


@pytest.mark.parametrize(
    "start, junk",
    [
        ("[x](", j)
        for j in ("[", "[a](", '[x](a "', "[[a]", "![", "[a]: b\n", "[a\n", "\\(")
    ]
    + [("", "[a\\]"), ("", "[  \\] "), ("[a]:", " "), ("[a]: b", " "), ("[a](", " ")]
    + [("", "\\\\\\["), ("", "\\\\\\[[" + "x" * 298 + "]"), ("", "`a` [`b`]")],
)
def test_a_long_run_of_openers_is_read_in_a_moment(start, junk):
    began = time.perf_counter()
    relative_links(start + junk * (300_000 // len(junk)))
    assert (
        time.perf_counter() - began < 5
    )  # 0.1 s; a time that grows as a square, minutes
