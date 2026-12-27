"""The operations never read the process's standard input on their own: another surface
(the MCP server over stdio) speaks on it. The command line says that ``-`` reads it."""

import io
import json
import os
import subprocess
import sys

import pytest

from annals import tools
from annals.__main__ import run
from annals.store import DocStore


class _Protocol(io.StringIO):
    """A standard input that is not for reading."""

    def read(self, *a):
        raise AssertionError("an operation read the process's standard input")

    readline = readlines = __next__ = read


@pytest.fixture
def to(tmp_path):
    return {"target": str(tmp_path / "data"), "base_url": "https://example.com/annals"}


def _refused_unread(to, monkeypatch):
    monkeypatch.setattr(sys, "stdin", _Protocol())
    before = len(DocStore(to["target"]).list())
    for paths in ("-", ["-"], [__file__, "-"]):  # nothing is published before it
        with pytest.raises(ValueError, match="command line"):
            tools.publish(paths, **to)
    assert len(DocStore(to["target"]).list()) == before
    doc = DocStore(to["target"]).publish(text="# T", title="T")["id"]
    with pytest.raises(ValueError, match="command line"):
        tools.share(doc, password="-", **to)
    assert tools.shares(**to)["shares"] == []


def test_a_dash_is_refused_where_nobody_gave_an_input(to, monkeypatch):
    _refused_unread(to, monkeypatch)


def _cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = run([*argv], out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def test_the_command_line_reads_it_and_only_for_itself(to, tmp_path, monkeypatch):
    page = tmp_path / "a.md"
    page.write_text("# A")
    where = ("--target", to["target"], "--base-url", to["base_url"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("# T\n\nbody"))
    code, out, _ = _cli("publish", str(page), "-", "--group", "G", "--json", *where)
    ids = [d["id"] for d in json.loads(out)["docs"]]
    store = DocStore(to["target"])
    assert code == 0 and [store.read_text(i) for i in ids] == ["# A", "# T\n\nbody"]

    monkeypatch.setattr(sys, "stdin", io.StringIO("s3cret-pw\nmore\n"))
    token = json.loads(_cli("share", ids[0], "--password", "-", "--json", *where)[1])["id"]
    (rec,) = tools.shares(**to)["shares"]
    assert rec["protected"] and sys.stdin.read() == "more\n"
    tools.unshare([token], target=to["target"])
    _refused_unread(to, monkeypatch)


def test_a_wrong_target_is_told_before_anything_is_read(tmp_path, monkeypatch):
    monkeypatch.setenv("ANNALS_CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.setattr(sys, "stdin", _Protocol())
    code, _, err = _cli("publish", "-", "--to", "nope")
    assert code == 1 and "unknown annals target 'nope'" in err


def _far(tmp_path, code, *, given):
    """What ``code`` prints when the far host's ssh and rsync read all the input they get."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for name, last in (("ssh", "echo :made"), ("rsync", "exit 0")):
        (folder / name).write_text(f'#!/bin/sh\ncat >> "{tmp_path}/{name}.got"\n{last}\n')
        (folder / name).chmod(0o755)
    done = subprocess.run(
        [sys.executable, "-c", f"import sys; from annals import tools\n{code}"],
        input=given,
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"},
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


FAR = "target='far.example:/x', base_url='https://far.example'"


def test_a_far_host_is_not_given_it(tmp_path):
    """ssh and rsync read their input to the end, whatever the far command does with it."""
    page = tmp_path / "a.md"
    page.write_text("# A")
    code = f"tools.ls({FAR}); tools.publish({str(page)!r}, {FAR}); print(sys.stdin.read())"
    assert _far(tmp_path, code, given="the protocol").strip() == "the protocol"
    assert (tmp_path / "rsync.got").read_text() == ""


def test_what_is_piped_to_the_command_line_reaches_the_page_of_a_far_host(tmp_path):
    code = (
        "from annals.__main__ import run\n"
        "run(['publish', '-', '--target', 'far.example:/x', '--base-url', 'https://far.example'])"
    )
    assert "-beans-" in _far(tmp_path, code, given="# Beans\n\nbody")


def test_the_printer_of_a_page_is_not_given_it(tmp_path, monkeypatch):
    from annals import pagepdf

    class _Started(Exception):
        pass

    def popen(cmd, **kw):
        assert kw["stdin"] is subprocess.DEVNULL
        raise _Started

    monkeypatch.setattr("annals.requirements.check_requirements", lambda *a, **kw: None)
    monkeypatch.setattr(pagepdf.subprocess, "Popen", popen)
    page = tmp_path / "p.html"
    page.write_text("<h1>Hi</h1>")
    with pytest.raises(_Started):
        pagepdf.print_with_chromium(page)


def test_an_error_ends_what_the_surface_said(to, monkeypatch):
    with pytest.raises(KeyError), tools.dash_reads(io.StringIO("x")):
        raise KeyError
    _refused_unread(to, monkeypatch)
