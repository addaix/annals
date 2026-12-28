"""What looks like a key or a token is said when a page is published, and asked about
before others can open it: a share link, a room. Its value is told nowhere (#285)."""

import io
import json
import logging
import re
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from annals import keys, target as target_mod, tools
from annals.__main__ import run
from annals.api import mk_api, mk_app
from annals.auth import no_auth
from annals.keys import File, KeysFound, files_in, files_in_docs, look
from annals.share import Shares, make_share
from annals.store import DocStore
from annals.target import LocalTarget, SshTarget

pytest.importorskip("openloops.egress")

SECRET = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" + "k1L2m3N4o5P6q7R8"  # made up
LIKELY = f"# Setup\n\ntoken: {SECRET}\n"
PASSWORD = "tr0ub4dor" + "-and-3-more"
DOUBTFUL = "# Setup\n\npostgres://bob" + f":{PASSWORD}" + "@db.example.com/x\n"
EXAMPLE = "# Setup\n\nAKIA" + "IOSFODNN7EXAMPLE\n"
DOUBTFUL_TITLE = "Set pass" + "word: rotate-weekly-2027"
CLEAN = "# Setup\n\nNothing here.\n"


@pytest.fixture
def config(tmp_path, monkeypatch):
    """An annals of one's own (the default) and a room."""
    path = tmp_path / "config.toml"
    path.write_text(
        f'target = "{tmp_path}/own"\nbase_url = "https://example.com/annals"\n'
        f'[targets.client]\ntarget = "{tmp_path}/room"\nroom = true\n'
        'base_url = "https://example.com/files"\n'
    )
    monkeypatch.setenv("ANNALS_CONFIG", str(path))
    return tmp_path


@pytest.fixture
def cli(config, caplog):
    """The command line, which never tells the value."""
    caplog.set_level(logging.DEBUG)

    def call(*argv):
        out, err = io.StringIO(), io.StringIO()
        code = run([str(a) for a in argv], out=out, err=err)
        for text in (out.getvalue(), err.getvalue(), caplog.text):
            low = text.lower()
            assert SECRET[4:].lower() not in low and PASSWORD not in low
        return code, out.getvalue(), err.getvalue()

    return call


def _page(folder, text, name="a.md"):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _id(out):
    return out.strip().rsplit("/", 1)[-1]


def _shares(config):
    return Shares(DocStore(config / "own")).list(all=True)


def _in_room(config):
    return DocStore(config / "room").list()


# -- one's own annals: said, and published --


def test_a_page_with_a_key_is_published_with_a_warning(cli, config):
    code, out, err = cli("publish", _page(config, LIKELY))
    assert code == 0 and "/annals/d/" in out
    assert "a.md, line 3 (github_token)" in err


@pytest.mark.parametrize("text", [CLEAN, EXAMPLE, DOUBTFUL])
def test_a_page_with_none_or_a_doubtful_one_is_published_in_silence(cli, config, text):
    code, _, err = cli("publish", _page(config, text))
    assert code == 0 and "key" not in err


def test_every_text_file_of_a_folder_is_read(cli, config):
    folder = config / "site"
    _page(folder, "<h1>Hi</h1>", "index.html")
    names = ("js/app.js", "data.json", "t.csv", "notes.txt", "p.svg", ".hidden/x.js")
    for name in names[:-1]:
        _page(folder, f"x\n{SECRET}\n", name)
    (folder / "b.png").write_bytes(b"\x89PNG\0" + SECRET.encode())
    err = cli("publish", folder)[2]
    assert all(f"{name}, line 2" in err for name in names[:-1]) and "b.png" not in err


def test_a_key_in_a_title_is_in_no_link(cli, config):
    code, out, err = cli("publish", _page(config, f"# {SECRET}\n"))
    assert (
        code == 0 and "-untitled-" in out and "the title or a tag (github_token)" in err
    )
    code, out, err = cli("publish", _page(config, CLEAN), "--title", SECRET, "--json")
    assert json.loads(out)["title"] == "Untitled" and "the title" in err
    assert SECRET not in (config / "own/docs" / _id(json.loads(out)["url"]) / "meta.json").read_text()  # fmt: skip


@pytest.mark.parametrize(
    "path, publish",
    [
        (f"{SECRET}.txt", f"{SECRET}.txt"),
        (f"{SECRET}/a.txt", SECRET),
        (f"b/{SECRET}.txt", "b"),
        (f"2026-01-02-{SECRET}/output.txt", f"2026-01-02-{SECRET}/output.txt"),
        (f"2026-01-02-{SECRET}/output.txt", f"2026-01-02-{SECRET}"),
        (
            f"2026-01-02-acme.com-{SECRET}-7d32/output.txt",
            f"2026-01-02-acme.com-{SECRET}-7d32/output.txt",
        ),
        (f"v1.2-{SECRET}/a.txt", f"v1.2-{SECRET}"),
        (f"v1.2-{SECRET}/a.png", f"v1.2-{SECRET}"),
    ],
)
def test_a_title_made_from_a_name_holds_none_either(cli, config, path, publish):
    _page(config, "see [it](no/such.md)", path)
    code, out, err = cli("publish", config / publish, "--json")
    meta = json.loads(out)["docs"][0] if "docs" in json.loads(out) else json.loads(out)
    assert code == 0 and meta["title"].lower() in ("untitled", "output", "a")
    assert SECRET[4:].lower() not in (meta["id"] + meta["url"] + err).lower()


@pytest.mark.parametrize("path", ["{}.txt", "2026-01-02-{}-7d32/output.txt"])
def test_a_key_that_a_title_spells_otherwise_is_known_by_the_name(cli, config, path):
    name = "sk-" + "ant-api03-" + "aB3_dE5x" * 12
    out = cli("publish", _page(config, "x", path.format(name)))[1]
    assert "-untitled-" in out or "-output-" in out
    assert "api03" not in DocStore(config / "own").meta(_id(out))["title"]


def test_a_name_that_glues_a_word_to_a_key_is_told_nowhere(cli, config):
    for name in (f"notes_{SECRET}.md", f"{SECRET}_old.md"):
        code, out, err = cli(
            "publish", _page(config, f"[it](notes_{SECRET}.txt)", name)
        )
        assert code == 0 and "-untitled-" in out and "the name of a file" in err


def test_a_page_that_is_called_untitled_loses_nothing(cli, config):
    err = cli("publish", _page(config, f"# Untitled\n\n{SECRET}\n"))[2]
    assert "line 3" in err and "go without it" not in err


def test_a_page_beside_a_file_named_by_a_key_keeps_its_title(cli, config):
    _page(config, "# Fine\n", "b/index.md")
    _page(config, "x", f"b/{SECRET}.txt")
    code, out, err = cli("publish", config / "b")
    assert code == 0 and "-fine-" in out and "the name of a file" in err
    assert "go without it" not in err
    code, out, err = cli("publish", config / f"b/{SECRET}.txt", "--title", "Good")
    assert code == 0 and "-good-" in out and "go without it" not in err


def test_no_refusal_tells_a_name_that_looks_like_a_key(cli, config):
    folder = _page(config, CLEAN, "b/index.md").parent
    _page(config, "x", f"b/{SECRET}.txt")
    doc = _id(cli("publish", folder)[1])
    code, _, err = cli("share", doc, "--include", "nothing.txt")
    assert code == 1 and "not files of" in err and SECRET not in err


def test_a_stored_group_title_is_asked_about_before_a_room_shows_it(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    group = json.loads(cli("group", "Fine", doc)[1])["id"]
    path = config / "own/groups" / f"{group}.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "title": SECRET}))
    code, _, err = cli("copy", group, "--to", "client")
    assert code == 1 and "the title or a tag" in err and not _in_room(config)
    code, _, err = cli("copy", group, "--to", "client", "--allow-keys")
    assert "as --allow-keys asked" in err and SECRET not in err


def test_no_other_warning_tells_a_name_or_a_link_that_looks_like_a_key(cli, config):
    text = (
        f"see PR #123, [it]({SECRET}.txt) and [that](gone.md?token={SECRET})\n"
        + "x " * 3000
    )
    code, _, err = cli("publish", _page(config, text, f"{SECRET}.md"))
    assert code == 0 and "the page cannot follow" in err and "#123" in err, err
    assert SECRET not in err


@pytest.mark.parametrize(
    "title",
    [
        "API token: what changed",
        "github pat rotation notes for the team",
        "github pat secret_rotation_runbook_notes",
    ],
)
def test_an_ordinary_title_about_keys_is_none(cli, config, title):
    code, out, err = cli("publish", _page(config, "x"), "--title", title)
    assert (code, err) == (0, "") and "untitled" not in out
    assert cli("share", _id(out))[0] == 0
    assert cli("group", title, _id(out))[0] == 0


def test_a_stored_title_that_is_a_number_stops_nothing(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    _entitled(config, doc, 2027)
    assert cli("share", doc)[0] == 0 and cli("copy", doc, "--to", "client")[0] == 0


def test_an_ordinary_folder_named_like_a_key_changes_no_title(cli, config):
    page = _page(
        config, "# Experiments\n", "s" + "k-learn-experiments-2027-winter/a.md"
    )
    assert "-experiments-" in cli("publish", page)[1]


def test_a_doubtful_title_is_kept(cli, config):
    text = "# Set pass" + "word: rotate-weekly-2027\n"
    code, out, err = cli("publish", _page(config, text))
    assert (code, err) == (0, "") and "rotate-weekly" in out
    assert cli("copy", _id(out), "--to", "client")[0] == 1  # others read it: a question
    assert cli("copy", _id(out), "--to", "client", "--allow-keys")[0] == 0


def test_a_new_version_takes_no_title_with_a_key(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    code, _, err = cli("publish", _page(config, f"# {SECRET}\n"), "--replace", doc)
    assert code == 0 and "its title and its tags go without it" in err
    assert SECRET not in DocStore(config / "own").meta(doc)["title"]


def test_a_key_in_a_tag_is_left_out_and_the_title_stays(cli, config):
    code, out, err = cli("publish", _page(config, "# Fine\n"), "--tags", f"a,{SECRET}")
    assert code == 0 and "-fine-" in out and "the title or a tag" in err
    assert DocStore(config / "own").meta(_id(out))["tags"] == ["a"]


def test_a_tag_with_a_key_is_asked_about_before_others_read_it(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    path = config / "own/docs" / doc / "meta.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "tags": [SECRET]}))
    code, _, err = cli("copy", doc, "--to", "client")
    assert code == 1 and "the title or a tag" in err and not _in_room(config)


def test_a_share_looks_at_the_title_of_each_page(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    _entitled(config, doc, SECRET)
    code, _, err = cli("share", doc, "--title", "Fine")
    assert code == 1 and "the title or a tag" in err and SECRET not in err


def test_every_live_link_counts_and_only_what_each_opens(cli, config):
    folder = _page(config / "f", CLEAN, "index.html").parent
    for name in ("a.txt", "b.txt", "c.txt"):
        _page(folder, CLEAN, name)
    doc = _id(cli("publish", folder)[1])
    assert cli("share", doc, "--exclude", "a.txt,c.txt")[0] == 0
    assert cli("share", doc, "--exclude", "b.txt,c.txt")[0] == 0
    for name, code in (("a.txt", 1), ("b.txt", 1), ("c.txt", 0)):
        _page(folder, LIKELY, name)
        got, _, err = cli("publish", folder, "--replace", doc)
        assert (got, "is live" in err) == (code, bool(code)), name
        _page(folder, CLEAN, name)


def test_a_title_that_is_given_holds_none(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    group = json.loads(cli("group", "Fine", doc)[1])["id"]
    for args in (
        ("group", SECRET, doc),
        ("publish", config / "a.md", "--group", SECRET),
        ("rename", doc, SECRET),
        ("rename", group, SECRET),
    ):
        code, _, err = cli(*args)
        assert code == 1 and "the title looks like" in err
    assert len(DocStore(config / "own").list()) == 1


def test_a_refusal_of_a_private_page_does_not_tell_it(config):
    store = DocStore(config / "own")
    doc = store.publish(text=CLEAN, title=SECRET, tags=["private"])["id"]
    for refused in (
        lambda: make_share(Shares(store), doc),
        lambda: tools.copy([doc], to="client"),
    ):
        with pytest.raises(ValueError, match="tagged 'private'") as e:
            refused()
        assert SECRET not in str(e.value)


def test_an_outbox_cannot_see_a_link_so_a_new_version_is_asked_about(cli, config):
    with (config / "config.toml").open("a") as f:
        f.write(f'[targets.box]\ntarget = "{config}/box"\noutbox = true\nbase_url = "https://b.example"\n')  # fmt: skip
    doc = _id(cli("publish", _page(config, LIKELY))[1])
    assert (
        cli("publish", config / "a.md", "--to", "box")[0] == 0
    )  # a new page: no link yet
    code, _, err = cli("publish", config / "a.md", "--replace", doc, "--to", "box")
    assert code == 1 and "not seen here" in err
    assert cli("copy", doc, "--to", "box")[0] == 1
    assert cli("copy", doc, "--to", "box", "--allow-keys")[0] == 0
    code, _, err = cli("publish", _page(config, CLEAN), "--replace", doc, "--to", "box")
    assert code == 0 and "key" not in err


def test_what_goes_to_an_outbox_over_a_page_is_read_for_as_long_as_for_a_room(cli, config, monkeypatch):  # fmt: skip
    with (config / "config.toml").open("a") as f:
        f.write(f'[targets.box]\ntarget = "{config}/box"\noutbox = true\nbase_url = "https://b.example"\n')  # fmt: skip
    doc = _id(cli("publish", _page(config, LIKELY))[1])
    monkeypatch.setattr(tools, "PUBLISHING", keys.Within(10**7, 0))
    assert cli("publish", config / "a.md", "--replace", doc, "--to", "box")[0] == 1


def test_a_page_made_from_a_withdrawn_one_is_refused_without_its_title():
    from annals.share import said_withdrawn

    assert SECRET not in said_withdrawn({"id": "d", "title": SECRET}, ["x"])


def test_a_new_version_that_a_live_link_opens_is_asked_about(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    page = _page(config, DOUBTFUL)
    assert cli("publish", page, "--replace", doc)[2] == ""  # no link: silent, as ever
    cli("publish", _page(config, CLEAN), "--replace", doc)
    token = _id(cli("share", doc)[1].splitlines()[0].rstrip("/"))
    _page(config, DOUBTFUL)
    code, _, err = cli("publish", page, "--replace", doc)
    assert code == 1 and "line 3 (url_inline_password)" in err and "is live" in err
    assert DocStore(config / "own").read_text(doc) == CLEAN
    code, _, err = cli("publish", page, "--replace", doc, "--allow-keys")
    assert code == 0 and "is live" in err
    cli("unshare", token)
    assert cli("publish", page, "--replace", doc)[2] == ""


def test_a_new_version_is_asked_about_for_what_the_link_opens_only(cli, config):
    folder = config / "site"
    _page(folder, "<h1>Hi</h1>", "index.html")
    _page(folder, "x", "notes.txt")
    doc = _id(cli("publish", folder)[1])
    cli("share", doc, "--exclude", "notes.txt")
    _page(folder, LIKELY, "notes.txt")
    code, _, err = cli("publish", folder, "--replace", doc)
    assert code == 0 and "notes.txt, line 3" in err and "is live" not in err


def test_a_scanner_that_fails_stops_nothing_and_says_so(cli, config, monkeypatch):
    def fail(text):
        raise ValueError(text)

    monkeypatch.setattr(keys, "default_scanner", lambda: fail)
    code, out, err = cli("publish", _page(config, CLEAN))
    assert code == 0 and "not checked" in err and "a.md" in err and "Nothing" not in err
    code, _, err = cli("share", _id(out))
    assert code == 0 and "not checked" in err


# -- a share link: asked --


@pytest.mark.parametrize(
    "text, kind", [(LIKELY, "github_token"), (DOUBTFUL, "url_inline_password")]
)
def test_a_share_of_it_is_refused_until_it_is_asked_for(cli, config, text, kind):
    doc = _id(cli("publish", _page(config, text))[1])
    code, out, err = cli("share", doc)
    assert code == 1 and not out and not _shares(config)
    assert f"a.md of {doc}, line 3 ({kind})" in err and "--allow-keys" in err
    code, out, err = cli("share", doc, "--allow-keys")
    assert code == 0 and "/shared/" in out and kind in err
    assert len(_shares(config)) == 1


@pytest.mark.parametrize("text", [CLEAN, EXAMPLE])
def test_a_share_of_a_page_with_none_is_silent(cli, config, text):
    code, _, err = cli("share", _id(cli("publish", _page(config, text))[1]))
    assert code == 0 and "key" not in err and "checked" not in err


def test_only_what_the_link_opens_is_asked_about(cli, config):
    folder = config / "site"
    _page(folder, "<h1>Hi</h1>", "index.html")
    _page(folder, LIKELY, "notes.txt")
    doc = _id(cli("publish", folder)[1])
    assert cli("share", doc)[0] == 1
    assert cli("share", doc, "--exclude", "notes.txt")[0] == 0


def test_what_a_share_did_not_read_is_named(cli, config):
    folder = config / "site"
    _page(folder, "<h1>Hi</h1>", "index.html")
    (folder / "b.png").write_bytes(b"\x89PNG\0")
    (folder / "c.dat").write_bytes(b"a\0b")
    code, out, err = cli("publish", folder)
    assert "checked" not in err
    code, _, err = cli("share", _id(out))
    assert code == 0 and "not text" in err and "b.png" in err and "c.dat" in err


def test_a_key_in_the_name_of_a_file_is_asked_about_and_not_told(cli, config):
    folder = config / "site"
    _page(folder, "<h1>Hi</h1>", "index.html")
    _page(folder, LIKELY, f"{SECRET}.txt")
    code, out, err = cli("publish", folder)
    assert code == 0 and "the name of a file (github_token)" in err
    code, _, err = cli("share", _id(out))
    assert code == 1 and "a file with such a name" in err and not _shares(config)


def test_a_key_in_the_title_of_a_link_is_asked_about(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    code, _, err = cli("share", doc, "--title", SECRET)
    assert code == 1 and "the title" in err


def test_a_group_with_one_such_page_is_asked_about(cli, config):
    paths = [_page(config, CLEAN, "a.md"), _page(config, LIKELY, "b.md")]
    out = cli("publish", *paths, "--group", "G", "--json")[1]
    said = json.loads(out)
    code, _, err = cli("share", said["group_id"])
    assert code == 1 and f"b.md of {said['docs'][1]['id']}" in err


def test_a_refusal_has_a_reason_for_a_person_beside_the_api_s_words(config):
    store = DocStore(config / "own")
    doc = store.publish(text=LIKELY, title="S", tags=["private"])["id"]
    client = TestClient(mk_app(store=store, authorizer=no_auth))
    for sent, allow, about in (
        ({}, "allow_private", "tagged 'private'"),
        ({"allow_private": True}, "allow_keys", "line 3 (github_token)"),
    ):
        said = client.post("/annals/api/shares", json={"ref": doc, **sent}).json()
        assert said["allow"] == allow and about in said["reason"]
        assert "allow_" not in said["reason"]
        assert said["detail"] == f"{said['reason']} Send {allow}: true to share it anyway."


def test_one_consent_never_stands_for_the_other(config):
    store = DocStore(config / "own")
    doc = store.publish(text=LIKELY, title="S", tags=["private"])["id"]
    client = TestClient(mk_app(store=store, authorizer=no_auth))

    def post(**said):
        r = client.post("/annals/api/shares", json={"ref": doc, **said})
        assert SECRET not in r.text
        return r.status_code, r.json().get("allow"), r.json().get("detail", "")

    assert post()[:2] == post(allow_keys=True)[:2] == (409, "allow_private")
    status, allow, detail = post(allow_private=True)
    assert (status, allow) == (409, "allow_keys") and "line 3 (github_token)" in detail
    assert "--allow" not in detail and "allow_keys: true" in detail
    assert post(allow_private=True, allow_keys=True)[0] == 200
    assert post(allow_private=True, allow_keys="yes")[0] == 422


# -- a room: asked too --


def test_nothing_with_a_key_is_published_in_a_room_unasked(cli, config):
    paths = [_page(config, CLEAN, "a.md"), _page(config, DOUBTFUL, "b.md")]
    code, _, err = cli("publish", *paths, "--to", "client")
    assert code == 1 and "b.md, line 3" in err and "--allow-keys" in err
    assert not _in_room(config)  # not the page before it either
    code, _, err = cli("publish", *paths, "--to", "client", "--allow-keys")
    assert code == 0 and "b.md, line 3" in err and len(_in_room(config)) == 2


def test_several_clean_pages_go_to_a_room_once_each(cli, config):
    paths = [_page(config, CLEAN, "a.md"), _page(config, CLEAN + "\nmore", "b.md")]
    assert cli("publish", *paths, "--to", "client", "--group", "Both")[0] == 0
    assert len(_in_room(config)) == 2


def test_a_doubtful_title_is_asked_about_where_others_read_it(cli, config):
    page = _page(config, CLEAN)
    code, _, err = cli("publish", page, "--to", "client", "--group", DOUBTFUL_TITLE)
    assert code == 1 and "--allow-keys" in err and not _in_room(config)
    there = _id(cli("publish", page, "--to", "client")[1])
    group = json.loads(cli("group", "Fine", there, "--to", "client")[1])["id"]
    own = _id(cli("publish", page)[1])
    assert cli("rename", own, DOUBTFUL_TITLE)[0] == 0  # one's own page
    assert cli("rename", own, "Mine")[0] == 0
    assert cli("share", own)[0] == 0
    for asked in (
        ("group", DOUBTFUL_TITLE, there, "--to", "client"),
        ("rename", group, DOUBTFUL_TITLE, "--to", "client"),
        ("rename", there, DOUBTFUL_TITLE, "--to", "client"),
        ("rename", own, DOUBTFUL_TITLE),
        ("rename", own, DOUBTFUL_TITLE.replace("-", "\u200b-")),  # as it will be shown
        # a room is one by whatever name it is reached
        ("group", DOUBTFUL_TITLE, there, "--target", config / "room"),
        ("rename", group, DOUBTFUL_TITLE, "--target", config / "room"),
        ("rename", there, DOUBTFUL_TITLE, "--target", config / "room"),
    ):
        code, _, err = cli(*asked)
        assert code == 1 and "give another" in err, asked
    api = TestClient(mk_api(store=DocStore(config / "own"), listening=False))
    assert api.patch(f"/docs/{own}", json={"title": DOUBTFUL_TITLE}).status_code == 422
    assert api.patch(f"/docs/{own}", json={"title": "Ours"}).status_code == 200
    room = TestClient(mk_api(store=DocStore(config / "room"), listening=False))
    doubtful = {"title": DOUBTFUL_TITLE, "docs": [there]}
    assert room.post("/groups", json=doubtful).status_code == 422
    assert room.post("/groups", json={**doubtful, "title": "Good"}).status_code == 200
    for path in (f"/docs/{there}", f"/groups/{group}"):
        assert room.patch(path, json={"title": DOUBTFUL_TITLE}).status_code == 422, path
        assert room.patch(path, json={"title": "Good"}).status_code == 200, path


def test_a_title_that_nothing_looked_at_is_said(cli, config, monkeypatch):
    there = _id(cli("publish", _page(config, CLEAN), "--to", "client")[1])
    monkeypatch.setattr("annals.keys.default_scanner", lambda: None)
    for asked in (("group", "Fine", there), ("rename", there, "Fine")):
        code, _, err = cli(*asked, "--to", "client")
        assert code == 0 and "the title was not checked" in err, asked


def test_a_room_says_which_version_still_holds_one(cli, config):
    there = _id(cli("publish", _page(config, LIKELY), "--to", "client", "--allow-keys")[1])
    clean = _page(config, CLEAN)
    code, _, err = cli("publish", clean, "--replace", there, "--to", "client")
    assert code == 0 and f"can still open it, as {there}@1" in err
    code, _, err = cli("publish", clean, "--replace", there, "--to", "client")
    assert code == 0 and "still open it" not in err


@pytest.mark.parametrize("odd", [KeyError("gone"), {"files": None}, {"files": [1]}])
def test_a_version_that_cannot_be_looked_at_leaves_the_publish_as_it_is(cli, config, monkeypatch, odd):  # fmt: skip
    there = _id(cli("publish", _page(config, LIKELY), "--to", "client", "--allow-keys")[1])
    replace = ("publish", _page(config, CLEAN), "--replace", there, "--to", "client")
    meta = DocStore.meta

    def gone(self, ref, **how):
        if "@" in ref and isinstance(odd, Exception):
            raise odd
        return {**meta(self, ref, **how), **(odd if "@" in ref else {})}

    with monkeypatch.context() as m:
        m.setattr(DocStore, "meta", gone)
        code, out, err = cli(*replace, "--group", "Set")
    assert code == 0 and "could not be looked at" in err and "/g/" in out


def test_nothing_is_said_of_the_version_before_of_a_page_in_the_bin(cli, config):
    there = _id(cli("publish", _page(config, LIKELY), "--to", "client", "--allow-keys")[1])
    assert cli("trash", there, "--to", "client")[0] == 0
    clean = _page(config, CLEAN)
    code, _, err = cli("publish", clean, "--replace", there, "--to", "client")
    room = DocStore(config / "room")
    assert room.meta(there)["in_trash"] and room.meta(there)["versions"]
    assert code == 0 and "version before" not in err  # its readers open none of them


@pytest.mark.parametrize("text", [CLEAN, LIKELY])
def test_what_was_not_read_of_the_version_before_is_said(cli, config, monkeypatch, text):  # fmt: skip
    page = config / "site"
    page.mkdir()
    (page / "a.md").write_text(text)
    (page / "big.txt").write_text("word " * 1000)
    there = _id(cli("publish", page, "--to", "client", "--allow-keys")[1])
    monkeypatch.setattr(tools, "PUBLISHING", keys.Within(file_bytes=4000, seconds=8))
    clean = _page(config, CLEAN)
    code, _, err = cli("publish", clean, "--replace", there, "--to", "client")
    assert code == 0 and "out of time): big.txt" in err
    assert ("still open it" in err) == (text == LIKELY)


def test_standard_input_goes_to_a_room_in_its_turn(cli, config, monkeypatch):
    pages = ("publish", _page(config, CLEAN), "-", "--to", "client", "--tags", "t1")
    monkeypatch.setattr(sys, "stdin", io.StringIO("# Read once\n"))
    assert cli(*pages)[0] == 0
    metas = DocStore(config / "room").list()
    assert len(metas) == 2 and all(m["tags"] == ["t1"] for m in metas)
    monkeypatch.setattr(sys, "stdin", io.StringIO(LIKELY))
    code, _, err = cli(*pages)
    assert code == 1 and "Published before it" in err


def test_only_a_room_is_told_of_the_version_before(cli, config):
    own = _id(cli("publish", _page(config, LIKELY))[1])
    code, _, err = cli("publish", _page(config, CLEAN), "--replace", own)
    assert code == 0 and "version before" not in err


def test_a_group_title_passes_where_it_is_asked_for_or_not_used(cli, config):
    page = _page(config, CLEAN)
    named = ("publish", page, "--to", "client", "--group", DOUBTFUL_TITLE, "--allow-keys")
    assert cli(*named)[0] == 0
    group = json.loads(cli("groups", "--to", "client")[1])["groups"][0]["id"]
    there = _id(cli("publish", page, "--to", "client")[1])
    added = cli("group", DOUBTFUL_TITLE, there, "--add-to", group, "--to", "client")
    assert added[0] == 0  # it is ignored


def test_a_refusal_for_a_title_says_what_the_link_keeps(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    assert cli("rename", doc, DOUBTFUL_TITLE)[0] == 0
    code, _, err = cli("share", doc)
    assert code == 1 and "publish it anew" in err


def test_a_copy_to_a_room_is_refused_whole(cli, config):
    paths = [_page(config, CLEAN, "a.md"), _page(config, LIKELY, "b.md")]
    group = json.loads(cli("publish", *paths, "--group", "G", "--json")[1])["group_id"]
    code, _, err = cli("copy", group, "--to", "client")
    assert code == 1 and "line 3 (github_token)" in err and not _in_room(config)
    code, _, err = cli("copy", group, "--to", "client", "--allow-keys")
    assert "as --allow-keys asked" in err and "line 3 (github_token)" in err
    assert code == 0 and len(_in_room(config)) == 2


def test_an_earlier_version_with_a_key_stays_out_of_a_room(cli, config):
    doc = _id(cli("publish", _page(config, LIKELY))[1])
    cli("publish", _page(config, CLEAN), "--replace", doc)
    _page(config, DOUBTFUL)
    cli("publish", config / "a.md", "--replace", doc)
    code, _, err = cli("copy", doc, "--to", "client", "--allow-keys")
    assert code == 0 and f"version 1 of {doc}" in err  # nobody was asked about that one
    room = DocStore(config / "room")
    assert room.read_text(doc) == DOUBTFUL
    assert [v["n"] for v in room.meta(doc)["versions"]] == [2]
    assert SECRET not in "".join(
        p.read_text() for p in (config / "room").rglob("*") if p.is_file()
    )


def test_a_copy_over_a_page_that_a_live_link_opens_is_asked_about(cli, config):
    with (config / "config.toml").open("a") as f:
        f.write(
            f'[targets.other]\ntarget = "{config}/other"\nbase_url = "https://o.example"\n'
        )
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    cli("copy", doc, "--to", "other")
    cli("publish", _page(config, LIKELY), "--replace", doc)
    assert cli("copy", doc, "--to", "other")[::2] == (0, "")  # nobody else reads it
    cli("publish", _page(config, CLEAN), "--replace", doc)
    cli("copy", doc, "--to", "other")
    assert cli("share", doc, "--to", "other")[0] == 0
    cli("publish", _page(config, LIKELY), "--replace", doc)
    other = DocStore(config / "other")
    code, _, err = cli("copy", doc, "--to", "other")
    assert code == 1 and "is live" in err and other.read_text(doc) == CLEAN
    code, _, err = cli("copy", doc, "--to", "other", "--allow-keys")
    assert code == 0 and "is live" in err and other.read_text(doc) == LIKELY


def _entitled(config, doc, title):
    """``doc`` with a title that was given before titles were looked at."""
    path = config / "own/docs" / doc / "meta.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "title": title}))


def test_a_title_is_asked_about_before_anything_is_copied(cli, config):
    paths = [_page(config, CLEAN, "a.md"), _page(config, CLEAN, "b.md")]
    made = json.loads(cli("publish", *paths, "--group", "G", "--json")[1])
    _entitled(config, made["docs"][1]["id"], SECRET)
    code, _, err = cli("copy", made["group_id"], "--to", "client")
    assert code == 1 and "the title or a tag" in err and not _in_room(config)


def test_an_earlier_title_with_a_key_stays_out_of_a_room(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    _entitled(config, doc, SECRET)
    cli("publish", _page(config, CLEAN), "--replace", doc, "--title", "Fine")
    code, _, err = cli("copy", doc, "--to", "client")
    assert code == 0 and f"version 1 of {doc}" in err
    for path in (config / "room").rglob("*"):
        assert not path.is_file() or SECRET not in path.read_text()


def test_a_title_spelled_from_a_name_before_titles_were_looked_at_is_known(cli, config):
    doc = _id(cli("publish", _page(config, CLEAN))[1])
    _entitled(config, doc, "old " + SECRET.replace("_", " "))
    for others in (("share", doc), ("copy", doc, "--to", "client")):
        code, _, err = cli(*others)
        assert code == 1 and "the title or a tag" in err, others


def test_an_outbox_that_is_no_room_keeps_every_version(cli, config):
    with (config / "config.toml").open("a") as f:
        f.write(f'[targets.box]\ntarget = "{config}/box"\noutbox = true\nbase_url = "https://b.example"\n')  # fmt: skip
    doc = _id(cli("publish", _page(config, LIKELY))[1])
    cli("publish", _page(config, CLEAN), "--replace", doc)
    assert cli("copy", doc, "--to", "box")[0] == 0
    assert DocStore(config / "box").read_text(f"{doc}@1") == LIKELY


def test_links_of_other_pages_cost_a_new_version_one_look(cli, config, monkeypatch):
    doc, other = (_id(cli("publish", _page(config, CLEAN))[1]) for _ in range(2))
    for _ in range(3):
        cli("share", other)
    read = []
    real = LocalTarget.read_text
    monkeypatch.setattr(LocalTarget, "read_text", lambda self, rel: (read.append(rel), real(self, rel))[1])  # fmt: skip
    assert cli("publish", _page(config, LIKELY), "--replace", doc)[0] == 0
    assert not [rel for rel in read if rel.startswith("shares/")]


def test_what_was_copied_before_a_refusal_is_said(cli, config, monkeypatch):
    paths = [_page(config, CLEAN, "a.md"), _page(config, LIKELY, "b.md")]
    made = json.loads(cli("publish", *paths, "--group", "G", "--json")[1])
    monkeypatch.setattr(
        tools, "_to_look_at", lambda *a: {}
    )  # as when its time runs out
    code, _, err = cli("copy", made["group_id"], "--to", "client")
    assert code == 1 and "Copied before it" in err and made["docs"][0]["id"] in err


def test_what_changes_while_it_is_copied_is_looked_at_as_it_goes(config, monkeypatch):
    src = DocStore(config / "own")
    doc = src.publish(text=CLEAN, title="S")["id"]
    real = tools._fetch_copy

    def fetch(src_, doc_id, folder):
        src.publish(text=LIKELY, title="S", replace=doc)
        real(src_, doc_id, folder)

    monkeypatch.setattr(tools, "_fetch_copy", fetch)
    with pytest.raises(KeysFound):
        tools.copy([doc], to="client")
    assert not _in_room(config)


# -- the scanner, and what it did not read --


def test_without_a_scanner_only_what_opens_to_others_says_so(cli, config, monkeypatch):
    monkeypatch.setitem(sys.modules, "openloops.egress", None)
    code, out, err = cli("publish", _page(config, LIKELY))
    assert code == 0 and "key" not in err
    code, _, err = cli("share", _id(out))
    assert code == 0 and err.count("annals[scan]") == 1
    code, _, err = cli("publish", _page(config, LIKELY), "--to", "client")
    assert code == 0 and err.count("annals[scan]") == 1
    code, _, err = cli("copy", _id(out), "--to", "client")
    assert code == 0 and err.count("annals[scan]") == 1


def test_another_scanner_takes_its_place(config):
    store = DocStore(config / "own")
    doc = store.publish(text=CLEAN, title="S")["id"]
    shares = Shares(
        store,
        scan=lambda text: [
            ("house_key", m.start()) for m in re.finditer("Nothing", text)
        ],
    )
    with pytest.raises(KeysFound, match=r"document.md of .*, line 3 \(house_key\)"):
        make_share(shares, doc)


def test_what_is_too_large_or_out_of_time_is_named(cli, config, monkeypatch):
    monkeypatch.setattr(keys, "PIECE", 1000)
    slow = lambda text: time.sleep(0.02) or []  # noqa: E731
    page = File("a.md", 9000, lambda: b"x\n" * 4500)
    seen = look([page], within=keys.Within(10_000, 0.05), scan=slow)
    assert seen.too_much == ("a.md",)
    assert look([page], within=keys.Within(8000, 5), scan=slow).too_much == ("a.md",)

    monkeypatch.setattr(tools, "PUBLISHING", keys.Within(10, 5))
    code, _, err = cli("publish", _page(config, LIKELY))
    assert code == 0 and "not checked" in err and "a.md" in err
    monkeypatch.setattr(keys, "OPENING", keys.Within(10, 5))
    code, _, err = cli("share", _id(cli("publish", _page(config, CLEAN))[1]))
    assert code == 0 and "not checked" in err


def test_a_key_across_two_pieces_is_found_once_on_its_line(monkeypatch):
    monkeypatch.setattr(keys, "PIECE", 100)
    for before in range(60, 140, 7):
        text = "a\n" * (before // 2) + f"{SECRET}\nend\n" + "b\n" * 100
        seen = look([File("a.md", len(text), text.encode)])
        assert [(k.line, k.kind) for k in seen.keys] == [(before // 2 + 1, "github_token")]  # fmt: skip


def test_a_far_page_is_read_byte_by_byte(tmp_path, monkeypatch):
    """A text of another encoding is one there too."""
    real = subprocess.run
    monkeypatch.setattr(
        target_mod.subprocess,
        "run",
        lambda cmd, **kw: real(["sh", "-c", cmd[-1]], **kw),
    )
    raw = b"caf\xe9\n" + SECRET.encode()
    (tmp_path / "b c.txt").write_bytes(raw)
    doc = DocStore(tmp_path / "own").publish(tmp_path / "b c.txt")["id"]
    far = DocStore(SshTarget("far", str(tmp_path / "own")))
    (page,) = files_in_docs(far, {doc: ["b c.txt", "gone.txt"]})
    assert page.read() == raw
    (key,) = look([page]).keys
    assert (key.file, key.line, key.doc) == ("b c.txt", 2, doc)


def test_a_file_named_like_a_record_in_an_earlier_version_is_read(tmp_path):
    for rel in ("meta.json", ".versions/1/meta.json", ".versions/1/data/meta.json"):
        _page(tmp_path, SECRET, rel)
    assert [f.name for f in files_in(tmp_path)] == [".versions/1/data/meta.json"]


def test_many_keys_take_no_longer_than_their_text():
    text = f"{SECRET}\n" * 25_000  # 1 MB
    start = time.perf_counter()
    seen = look([File("a.md", len(text), text.encode)], within=keys.Within(10**7, 60))
    assert seen.keys[-1].line == 25_000 and time.perf_counter() - start < 5


def test_a_line_is_told_once_by_what_it_surely_holds():
    text = f"token: {SECRET}\nx\npostgres://bob" + f":{PASSWORD}" + "@db.example.com/x"
    seen = look([File("a.md", len(text), text.encode)])
    assert [(k.line, k.kind) for k in seen.keys] == [(1, "github_token"), (3, "url_inline_password")]  # fmt: skip


def test_pictures_written_in_a_page_cost_no_time():
    page = b'<img src="data:image/png;base64,' + b"aB3d" * 3_000_000 + b'">\n' + SECRET.encode()  # fmt: skip
    seen = look([File("a.html", len(page), lambda: page)], within=keys.PUBLISHING)
    assert [k.line for k in seen.keys] == [2] and not seen.unread


def test_a_text_written_in_a_page_is_no_picture():
    page = b"data:application/json;base64," + b"aB3d" * 300 + SECRET.encode()
    scan = lambda text: [("all", len(text))]  # noqa: E731
    assert look([File("a.html", len(page), lambda: page)], scan=scan).keys
    assert len(keys._text_of(page)) == len(page)


def test_texts_of_other_encodings_are_read(tmp_path):
    (tmp_path / "c.txt").write_bytes(LIKELY.encode("utf-32"))
    (tmp_path / "a.txt").write_bytes(LIKELY.encode("utf-16"))
    (tmp_path / "b.txt").write_bytes(b"caf\xe9\n" + SECRET.encode())
    assert {k.file for k in look(files_in(tmp_path)).keys} == {
        "a.txt",
        "b.txt",
        "c.txt",
    }
