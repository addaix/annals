"""``expect_title``: a share goes to the document whose title was said, or nowhere."""

import pytest

from annals.share import GroupShareError, OtherTitleError, Shares, make_share
from annals.store import DocStore


@pytest.fixture
def store(tmp_path):
    return DocStore(tmp_path / "data")


@pytest.mark.parametrize(
    "said", ["Résumé of the budget, 2027", "resume of the BUDGET 2027"]
)
def test_the_title_shares_it(store, said):
    doc = store.publish(text="x", title="Résumé of the budget, 2027")
    assert make_share(Shares(store), doc["id"], expect_title=said)["root"]["id"] == doc["id"]


@pytest.mark.parametrize("said", ["Minutes", "budget 2027", "resume", "résumé of the budget 2027 secret", "", " - "])
def test_anything_else_is_refused_and_nothing_is_shared(store, said):
    doc = store.publish(text="x", title="Résumé of the budget, 2027")
    with pytest.raises(OtherTitleError, match="Nothing was shared"):
        make_share(Shares(store), doc["id"], expect_title=said)
    assert list(Shares(store).list(all=True)) == []


def test_a_group_goes_by_its_own_title(store):
    doc = store.publish(text="x", title="Budget")
    group = store.make_group("Meeting papers", [doc["id"]])
    make_share(Shares(store), group["id"], expect_title="meeting papers")
    with pytest.raises(OtherTitleError):
        make_share(Shares(store), group["id"], expect_title="Budget")


def test_a_group_is_refused_where_one_document_is_asked(store):
    doc = store.publish(text="x", title="Budget")
    group = store.make_group("Budget", [doc["id"]])
    with pytest.raises(GroupShareError, match="a group of 1 documents"):
        make_share(Shares(store), group["id"], expect_title="Budget", one_document=True)
    assert list(Shares(store).list(all=True)) == []
    make_share(Shares(store), doc["id"], expect_title="Budget", one_document=True)


def test_the_command_answers_a_program_with_the_end_date_and_a_person_with_the_bare_link(
    store, tmp_path, monkeypatch, capsys
):
    import json

    from annals.__main__ import run

    monkeypatch.setenv("ANNALS_TARGET", str(tmp_path / "data"))
    monkeypatch.setenv("ANNALS_BASE_URL", "http://127.0.0.1:1/annals")
    doc = store.publish(text="x", title="Budget")
    assert not run(["share", doc["id"], "--expect-title", "budget", "--json"])
    said = json.loads(capsys.readouterr().out)
    assert said["expires"] and said["protected"] is False
    assert not run(["share", doc["id"]])
    assert capsys.readouterr().out.strip().splitlines()[1:] == []


@pytest.fixture
def cli(tmp_path, monkeypatch, capsys):
    from annals.__main__ import run

    monkeypatch.setenv("ANNALS_TARGET", str(tmp_path / "data"))
    monkeypatch.setenv("ANNALS_BASE_URL", "http://127.0.0.1:1/annals")

    def call(*argv):
        status = run(list(argv))
        said = capsys.readouterr()
        return status, said.out, said.err

    return call


def test_a_made_password_is_said_once_and_opens_the_link(store, cli):
    import json

    doc = store.publish(text="x", title="Budget")
    said = json.loads(cli("share", doc["id"], "--make-password", "--json")[1])
    assert said["protected"] and len(said["password"]) == 14 and "1 file shared" in said["note"]
    assert said["password"] not in str(list(Shares(store).list(all=True)))
    assert "its password" in cli("share", doc["id"], "--make-password")[2]
    assert cli("share", doc["id"], "--make-password", "--password", "long enough")[0] != 0


def test_a_link_of_another_site_is_refused(store, cli, monkeypatch):
    doc = store.publish(text="x", title="Budget")
    assert cli("share", f"http://localhost:1/annals/d/{doc['id']}")[0] == 0  # no address of its own
    monkeypatch.setenv("ANNALS_BASE_URL", "https://pages.example/annals")
    for link in ("https://other.example/annals/d/", "https://pages.example/other/d/"):
        status, _, err = cli("share", link + doc["id"])
        assert status != 0 and "not of this annals" in err and "--to" in err
    assert cli("share", f"https://pages.example/annals/d/{doc['id']}")[0] == 0
    assert cli("share", doc["id"])[0] == 0


def test_the_brief_list_is_one_line_per_link(store, cli):
    assert cli("shares", "--brief")[1].strip() == "no links"
    store.publish(text="x", title="Budget")
    doc = store.publish(text="x", title="Meeting")
    cli("share", doc["id"], "--make-password")
    cli("share", doc["id"], "--expires", "never")
    # two links of one second are in no order
    lines = sorted(cli("shares", "--brief")[1].strip().splitlines())
    assert len(lines) == 2 and lines[0].startswith("Meeting (never ends): http")
    assert ", password): http" in lines[1]


@pytest.mark.parametrize(
    "title,other", [("Notes on C++", "Notes on C#"), ("काम", "कीम"), ("かき", "がぎ"), ("🎉", "🎈")]
)
def test_titles_that_differ_by_a_mark_are_two_titles(store, title, other):
    doc = store.publish(text="x", title=title)
    make_share(Shares(store), doc["id"], expect_title=title)
    with pytest.raises(OtherTitleError):
        make_share(Shares(store), doc["id"], expect_title=other)


def test_linked_follows_the_page_and_names_what_stays_out(store, cli, tmp_path):
    import json

    folder = tmp_path / "report"
    folder.mkdir()
    (folder / "index.html").write_text("<h1>Report</h1><img src=chart.png><a href='more.md'>more</a>")
    (folder / "more.md").write_text("[data](data.csv)")
    for name in ("chart.png", "data.csv", "internal-notes.md"):
        (folder / name).write_bytes(b"x")
    doc = store.publish(folder, title="Report")
    said = json.loads(cli("share", doc["id"], "--files", "linked", "--json")[1])
    assert "4 files shared" in said["note"] and "1 left out: internal-notes.md" in said["note"]
    (rec,) = Shares(store).list()
    assert "internal-notes.md" not in rec["docs"][doc["id"]]


def test_linked_takes_a_document_that_is_no_page_whole(store):
    from annals.share import linked_scope

    files = ["a.png", "b.png"]
    scope = linked_scope(lambda *a: pytest.fail("nothing to read"))
    assert scope({"id": "x", "main": "a.png", "files": files}) == files
    assert scope({"id": "x", "main": "a.md", "kind": "folder", "files": files}) == files
