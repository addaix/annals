"""Host mirrors: each ``ledger-hosts/<machine>/`` folder is a source of its own, with its push time."""

import json

import pytest
from fastapi.testclient import TestClient

from annals.api import mk_app
from annals.auth import no_auth
from annals.catalog import mk_catalog
from annals.sources import HostMirrors, MirrorSource, parse_sources_spec
from annals.store import DocStore

API = "/annals/api"


def _mirror(root, machine, files, *, pushed_at="2026-12-05T10:00:00Z", info=True):
    d = root / machine
    d.mkdir(parents=True)
    for name, text in files.items():
        (d / name).write_text(text)
    if info:
        (d / "_mirror.json").write_text(
            json.dumps({"machine": machine, "pushed_at": pushed_at, "files": len(files)})
        )
    return d


@pytest.fixture
def hosts(tmp_path):
    root = tmp_path / "ledger-hosts"
    _mirror(root, "twb", {"worker.md": "# Worker on twb"})
    _mirror(root, "iqb", {"worker.md": "# Worker on iqb"}, pushed_at="2026-12-04T08:00:00Z")
    return root


def test_each_machine_is_its_own_source_and_same_named_sessions_stay_apart(tmp_path, hosts):
    cat = mk_catalog(DocStore(tmp_path / "data"), sources={"ledger-hosts": HostMirrors(hosts, name="ledger-hosts")}, tags={})
    names = [s["name"] for s in cat.sources_info()]
    assert names == ["published", "ledger-hosts-iqb", "ledger-hosts-twb"]
    rows = cat.rows()
    assert sorted((r["source"], r["id"], r["machine"], r["title"]) for r in rows) == [
        ("ledger-hosts-iqb", "worker.md", "iqb", "Worker on iqb"),
        ("ledger-hosts-twb", "worker.md", "twb", "Worker on twb"),
    ]
    assert len({r["key"] for r in rows}) == 2  # two keys: never merged
    by = {r["machine"]: r["pushed_at"] for r in rows}
    assert by == {"twb": "2026-12-05T10:00:00Z", "iqb": "2026-12-04T08:00:00Z"}
    info = {s["name"]: s for s in cat.sources_info()}["ledger-hosts-iqb"]
    assert info["machine"] == "iqb" and info["pushed_at"] == "2026-12-04T08:00:00Z"
    assert info["title"] == "Ledger hosts: iqb"
    assert cat.item("ledger-hosts-twb:worker.md")["machine"] == "twb"


def test_a_machine_that_starts_pushing_appears_without_a_restart(tmp_path, hosts):
    cat = mk_catalog(DocStore(tmp_path / "data"), sources={"ledger-hosts": HostMirrors(hosts, name="ledger-hosts")}, tags={})
    before = set(cat.sources)
    _mirror(hosts, "mac", {"a.md": "# A"})
    assert set(cat.sources) - before == {"ledger-hosts-mac"}
    assert [r["machine"] for r in cat.rows(source="ledger-hosts-mac")] == ["mac"]


def test_the_info_file_is_not_an_item_and_a_missing_one_says_nothing(tmp_path):
    root = tmp_path / "h"
    _mirror(root, "old", {"a.md": "# A"}, info=False)
    (root / "old" / "_mirror.json").write_text("not json")
    src = HostMirrors(root, name="hosts").sources()["hosts-old"]
    assert isinstance(src, MirrorSource) and src.pushed_at() == ""
    assert [r["id"] for r in src.rows()] == ["a.md"]  # _mirror.json is not listed
    assert src.rows()[0]["pushed_at"] == ""


def test_stray_entries_are_not_machines(tmp_path):
    root = tmp_path / "h"
    _mirror(root, "ok", {"a.md": "# A"})
    (root / ".hidden").mkdir()
    (root / "file.txt").write_text("x")
    (tmp_path / "outside").mkdir()
    (root / "link").symlink_to(tmp_path / "outside")
    assert list(HostMirrors(root, name="hosts").sources()) == ["hosts-ok"]
    assert HostMirrors(tmp_path / "missing", name="hosts").sources() == {}


def test_the_env_spelling_makes_a_group(tmp_path, hosts, monkeypatch):
    monkeypatch.setenv("ANNALS_SOURCES", f"ledger-hosts=hosts:{hosts}")
    assert parse_sources_spec(f"ledger-hosts=hosts:{hosts}") == {"ledger-hosts": f"hosts:{hosts}"}
    cat = mk_catalog(DocStore(tmp_path / "data"), tags={})
    assert [s["name"] for s in cat.sources_info()][1:] == ["ledger-hosts-iqb", "ledger-hosts-twb"]


def test_the_api_lists_machines_with_their_push_time(tmp_path, hosts):
    client = TestClient(
        mk_app(store=DocStore(tmp_path / "data"), authorizer=no_auth, sources={"ledger-hosts": f"hosts:{hosts}"}),
        follow_redirects=False,
    )
    sources = {s["name"]: s for s in client.get(f"{API}/sources").json()["sources"]}
    assert sources["ledger-hosts-twb"]["pushed_at"] == "2026-12-05T10:00:00Z"
    items = client.get(f"{API}/items?source=ledger-hosts-iqb").json()["data"]
    assert [(i["machine"], i["id"]) for i in items] == [("iqb", "worker.md")]
    got = client.get(f"{API}/items/ledger-hosts-twb:worker.md").json()
    assert got["machine"] == "twb" and "Worker on twb" in got["text"]


def test_the_page_names_the_machine_and_when_it_last_pushed(tmp_path, hosts, serve, chromium):
    base = serve(DocStore(tmp_path / "data"), sources={"ledger-hosts": f"hosts:{hosts}"})
    page = chromium.new_context(viewport={"width": 390, "height": 844}).new_page()
    page.goto(base + "/s/ledger-hosts-iqb")
    note = page.locator(".mirror-note")
    note.wait_for()
    assert "Mirror of iqb, last pushed" in note.inner_text()
    assert page.get_by_role("link", name="Ledger hosts: twb").count() == 1  # each machine in the navigation
    page.locator("a.card").first.wait_for()
    assert page.locator("a.card").count() == 1  # only this machine's ledger


def test_machines_whose_names_slug_alike_stay_two_sources_with_stable_names(tmp_path):
    root = tmp_path / "h"
    _mirror(root, "mac-mini", {"w.md": "# plain"})
    before = HostMirrors(root, name="h").sources()
    _mirror(root, "Mac Mini", {"w.md": "# odd one"})
    after = HostMirrors(root, name="h").sources()
    assert "h-mac-mini" in before and before["h-mac-mini"].root == after["h-mac-mini"].root  # unchanged
    assert len(after) == 2
    other = next(n for n in after if n != "h-mac-mini")
    assert other.startswith("h-mac-mini-") and after[other].machine == "Mac Mini"


def test_a_search_looks_at_the_mirror_folder_once_not_once_per_row(tmp_path, monkeypatch):
    root = tmp_path / "h"
    _mirror(root, "twb", {f"s{i}.md": f"# S{i}" for i in range(30)})
    group = HostMirrors(root, name="h")
    cat = mk_catalog(DocStore(tmp_path / "data"), sources={"h": group}, tags={})
    calls = []
    real = HostMirrors.sources
    monkeypatch.setattr(HostMirrors, "sources", lambda self: calls.append(1) or real(self))
    cat.rows("zzzz-no-match")
    assert len(calls) == 1


@pytest.mark.parametrize("value", ["soon", "2999-01-01T00:00:00Z", 12345, None])
def test_a_push_time_that_is_not_valid_or_is_in_the_future_is_not_shown(tmp_path, value):
    root = tmp_path / "h"
    d = _mirror(root, "m", {"a.md": "# A"})
    (d / "_mirror.json").write_text(json.dumps({"machine": "m", "pushed_at": value}))
    assert HostMirrors(root, name="h").sources()["h-m"].pushed_at() == ""


def test_a_huge_or_irregular_info_file_is_not_read(tmp_path):
    import os

    root = tmp_path / "h"
    d = _mirror(root, "big", {"a.md": "# A"})
    (d / "_mirror.json").write_text('{"pushed_at": "2020-01-01T00:00:00Z", "pad": "' + "x" * 10_000 + '"}')
    assert HostMirrors(root, name="h").sources()["h-big"].pushed_at() == ""
    d2 = _mirror(root, "fifo", {"a.md": "# A"}, info=False)
    os.mkfifo(d2 / "_mirror.json")  # reading it would block forever
    assert HostMirrors(root, name="h").sources()["h-fifo"].pushed_at() == ""
    d3 = _mirror(root, "link", {"a.md": "# A"}, info=False)
    (tmp_path / "elsewhere.json").write_text('{"pushed_at": "2020-01-01T00:00:00Z"}')
    (d3 / "_mirror.json").symlink_to(tmp_path / "elsewhere.json")
    assert HostMirrors(root, name="h").sources()["h-link"].pushed_at() == ""


def test_a_machine_that_cannot_be_named_is_skipped_with_one_warning(tmp_path, caplog):
    root = tmp_path / "h"
    _mirror(root, "x" * 80, {"a.md": "# A"})
    _mirror(root, "ok", {"a.md": "# A"})
    group = HostMirrors(root, name="h")
    with caplog.at_level("WARNING", logger="annals"):
        assert list(group.sources()) == ["h-ok"]
        group.sources()
    assert len([r for r in caplog.records if "not listed" in r.message]) == 1
