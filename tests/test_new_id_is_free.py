"""A new document, or a new group, never takes the place of one that is there: when its id
is taken (the same title in the same second, and the same four hex), it gets another."""

import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from annals import store as store_mod
from annals import target as target_mod
from annals.still_open import still_open
from annals.store import DocStore
from annals.target import LocalTarget, SshTarget

ID = r"20260102-030405-notes-[0-9a-f]{4}"


@pytest.fixture
def one_draw(monkeypatch):
    """Every id is made in one second, with one hex."""
    clock = SimpleNamespace(
        now=lambda tz=None: datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        fromisoformat=datetime.fromisoformat,
    )
    real = store_mod.secrets.token_hex
    monkeypatch.setattr(store_mod, "datetime", clock)
    monkeypatch.setattr(
        store_mod.secrets, "token_hex", lambda n=None: "fffe" if n == 2 else real(n)
    )


def _far(root, monkeypatch, *, shell="sh"):
    """The ssh target of a host whose login shell is ``shell``: this machine's runs its
    commands, on the folder ``root`` here. ``asked`` holds them."""
    if not shutil.which(shell):
        pytest.skip(f"no {shell} here")
    real, far = subprocess.run, SshTarget("far", str(root))
    far.asked = []

    def run(cmd, **kw):
        if cmd[0] == "ssh":
            far.asked.append(cmd[-1])
            return real([shell, "-c", cmd[-1]], **kw)
        assert cmd[0] == "rsync"
        src, dst = cmd[-2], cmd[-1].removeprefix("far:")
        return real(["cp", "-R", f"{src}.", dst], **kw)

    monkeypatch.setattr(target_mod.subprocess, "run", run)
    return far


@pytest.fixture(params=["local", "ssh"])
def target(request, tmp_path, monkeypatch):
    """A folder here, and the same one reached by the commands of the ssh target."""
    root = tmp_path / "an nals"
    return LocalTarget(root) if request.param == "local" else _far(root, monkeypatch)


def _texts(store, metas):
    return [store.read_text(m["id"]) for m in metas]


def test_documents_of_one_draw_are_all_kept(one_draw, target):
    store = DocStore(target)
    made = [store.publish(text=f"# {i}", title="Notes") for i in range(4)]
    ids = [m["id"] for m in made]
    assert len(set(ids)) == 4 and all(re.fullmatch(ID, i) for i in ids)
    assert ids[0].endswith("-fffe")  # the first keeps the id it drew
    assert _texts(store, made) == ["# 0", "# 1", "# 2", "# 3"]
    assert {m["id"] for m in store.list()} == set(ids)
    assert [
        store.meta(i)["id"] for i in ids
    ] == ids  # the record says the id it is under


def test_an_id_in_the_bin_is_taken_too(one_draw, target):
    store = DocStore(target)
    first = store.publish(text="# one", title="Notes")
    store.trash(first["id"])
    second = store.publish(text="# two", title="Notes")
    assert second["id"] != first["id"]
    store.trash(second["id"])
    assert _texts(store, [first, second]) == ["# one", "# two"]


def test_an_outbox_keeps_both(one_draw, tmp_path):
    outbox = DocStore(tmp_path, settle=False)
    made = [outbox.publish(text=t, title="Notes") for t in ("# one", "# two")]
    assert _texts(outbox, made) == ["# one", "# two"]


def test_groups_of_one_draw_are_all_kept(one_draw, target):
    store = DocStore(target)
    docs = [store.publish(text=f"# {i}", title="Notes")["id"] for i in range(3)]
    groups = [store.make_group("Notes", [d]) for d in docs]
    assert len({g["id"] for g in groups}) == 3
    assert [store.group(g["id"])["docs"] for g in groups] == [[d] for d in docs]
    again = store.make_group("Other", docs, gid=groups[0]["id"])  # named: rewritten
    assert again["id"] == groups[0]["id"] and store.group(again["id"])["docs"] == docs


def test_writers_at_once_each_get_a_place(one_draw, target):
    n, made, failed = 6, {}, []
    ready = threading.Barrier(n)

    def write(i):
        store = DocStore(target)
        ready.wait()
        try:
            doc = store.publish(text=f"# {i}", title="Notes")
            made[i] = doc["id"], store.make_group("Notes", [doc["id"]])["id"]
        except Exception as e:  # noqa: BLE001 - told below
            failed.append(e)

    threads = [threading.Thread(target=write, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not failed
    store = DocStore(target)
    assert {i: store.read_text(d) for i, (d, _) in made.items()} == {
        i: f"# {i}" for i in range(n)
    }
    assert all(store.group(g)["docs"] == [d] for d, g in made.values())
    assert len(store.list()) == len(store.list_groups()) == n


@pytest.mark.parametrize("new", ["tree", "text"])
def test_a_place_that_another_takes_just_before_is_not_ours(target, tmp_path, monkeypatch, new):  # fmt: skip
    """The other writer comes after anything we may have looked at."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.md").write_text("ours")
    root = tmp_path / "an nals"

    def theirs():
        if new == "tree" and not (root / "docs/d1").exists():
            (root / "docs/d1").mkdir(parents=True)
            (root / "docs/d1/a.md").write_text("theirs")
        elif new == "text" and not (root / "docs/d1.md").exists():
            (root / "docs").mkdir(parents=True, exist_ok=True)
            (root / "docs/d1.md").write_text("theirs")

    if isinstance(target, LocalTarget):
        real = target._new_place
        monkeypatch.setattr(target, "_new_place", lambda rel: (real(rel), theirs())[0])
    else:  # as the last thing before the command that takes the place
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        made = "mkdir -p docs/d1; echo theirs > docs/d1/a.md" if new == "tree" else "echo theirs > docs/d1.md"  # fmt: skip
        fake = bin_dir / "mkdir"
        fake.write_text(
            f'#!/bin/sh\n/bin/mkdir "$@"; said=$?\n[ "$1" = -p ] && [ ! -e "{tmp_path}/once" ] && '
            f'{{ : > "{tmp_path}/once"; cd "{root}"; PATH=/bin:/usr/bin; {made}; }}\nexit $said\n'
        )
        fake.chmod(0o755)
        monkeypatch.setenv("PATH", str(bin_dir), prepend=":")
    with pytest.raises(FileExistsError):
        if new == "tree":
            target.put_new_tree(src, "docs/d1")
        else:
            target.write_new_text("docs/d1.md", "ours")
    kept = root / ("docs/d1/a.md" if new == "tree" else "docs/d1.md")
    assert kept.read_text().strip() == "theirs"


@pytest.mark.parametrize("root", ["docs", "trash"])
def test_what_is_out_of_its_place_for_a_moment_keeps_it(one_draw, target, root):
    store = DocStore(target)
    first = store.publish(text="# one", title="Notes")["id"]
    if root == "trash":
        store.trash(first)
    with store._locked(root, first) as lock:  # as while it is replaced, or restored
        target.move(f"{root}/{first}", f"{lock}/old")
        second = store.publish(text="# two", title="Notes")["id"]
        assert second != first and not target.exists(f"docs/{first}")
        target.move(f"{lock}/old", f"docs/{first}")
    assert [store.read_text(i) for i in (first, second)] == ["# one", "# two"]


def _fake(tmp_path, monkeypatch, name, body):
    """The far host's command ``name`` runs ``body`` (a shell text) before itself."""
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(
        f'#!/bin/sh\nonce="{tmp_path}/once"\n{body}\nexec /bin/{name} "$@"\n'
    )
    (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(folder), prepend=":")


def test_what_comes_back_into_the_place_we_just_took_is_kept(target, tmp_path, monkeypatch):  # fmt: skip
    src, aside, dst = tmp_path / "src", tmp_path / "aside", tmp_path / "an nals/docs/d1"
    for folder, text in ((src, "ours"), (aside, "theirs")):
        folder.mkdir()
        (folder / "a.md").write_text(text)
    if isinstance(target, LocalTarget):
        real = type(dst).mkdir

        def mkdir(self, *a, **kw):
            real(self, *a, **kw)
            if self == dst:
                aside.rename(dst)  # as a restore does: over our empty folder

        monkeypatch.setattr(type(dst), "mkdir", mkdir)
    else:
        back = f'/bin/mkdir "$1"; exec /bin/mv "{aside}/a.md" "$1"'
        _fake(tmp_path, monkeypatch, "mkdir", f'if [ "$1" != -p ]; then {back}; fi')
    with pytest.raises(FileExistsError):
        target.put_new_tree(src, "docs/d1")
    assert (dst / "a.md").read_text() == "theirs"


@pytest.mark.parametrize("theirs", ["", "{}"])  # just taken, or filled since
def test_a_mkdir_that_says_yes_to_two_gives_the_place_to_one(tmp_path, monkeypatch, theirs):  # fmt: skip
    """As uutils' does when another makes the folder after its own first look."""
    src, dst = tmp_path / "src", tmp_path / "an nals/docs/d1"
    src.mkdir()
    (src / "meta.json").write_text('{"id": "ours"}')
    other = f'/bin/mkdir "$1" && printf "%s" "{theirs}" > "$1/meta.json"; exit 0'
    _fake(tmp_path, monkeypatch, "mkdir", f'if [ "$1" != -p ]; then {other}; fi')
    with pytest.raises(FileExistsError):
        _far(tmp_path / "an nals", monkeypatch).put_new_tree(src, "docs/d1")
    assert (dst / "meta.json").read_text() == theirs


def _loose_mkdir(tmp_path, monkeypatch):
    """A ``mkdir`` on the path that looks, waits, then takes a folder that is there for one
    it made, as uutils' does up to 0.8."""
    look = '[ -e "$1" ] && exit 1; sleep 0.05; /bin/mkdir "$1" 2>/dev/null; [ -d "$1" ]; exit'
    _fake(tmp_path, monkeypatch, "mkdir", f'if [ "$1" != -p ]; then {look}; fi')


def test_writers_here_and_over_ssh_at_once_each_get_a_place(one_draw, tmp_path, monkeypatch):  # fmt: skip
    _loose_mkdir(tmp_path, monkeypatch)
    root = tmp_path / "an nals"
    targets = [_far(root, monkeypatch), LocalTarget(root)] * 3
    made, ready = {}, threading.Barrier(len(targets))

    def write(i):
        ready.wait()
        time.sleep(
            0.02 * i
        )  # so that some come between the look and the mkdir of others
        made[i] = DocStore(targets[i]).publish(text=f"# {i}", title="Notes")["id"]

    threads = [threading.Thread(target=write, args=(i,)) for i in range(len(targets))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    store = DocStore(root)
    assert {i: store.read_text(d) for i, d in made.items()} == {
        i: f"# {i}" for i in range(len(targets))
    }
    assert len(store.list()) == len(targets)


@pytest.mark.parametrize("name", ["ls", "rm"])  # as we look, or a moment later
def test_a_record_that_came_into_our_place_is_not_removed(tmp_path, monkeypatch, name):
    src, dst = tmp_path / "src", tmp_path / "an nals/docs/d1"
    src.mkdir()
    (src / "meta.json").write_text('{"id": "ours"}')
    far = _far(tmp_path / "an nals", monkeypatch)
    lock = dst.parent / ".lock-d1"
    if name == "ls":
        body = f'printf theirs > "{dst}/meta.json"; echo a > "{dst}/a.md"'
        _fake(tmp_path, monkeypatch, "ls", body)
        with pytest.raises(FileExistsError):
            far.put_new_tree(src, "docs/d1", unless=["docs/.lock-d1"])
        assert (dst / "meta.json").read_text() == "theirs"
    else:  # one that starts to move as we make the folder: we make no record in it
        body = f'if [ "$1" != -p ]; then /bin/mkdir "{lock}"; fi'
        _fake(tmp_path, monkeypatch, "mkdir", body)
        _fake(tmp_path, monkeypatch, "rm", f'echo removed > "{tmp_path}/removed"')
        with pytest.raises(FileExistsError):
            far.put_new_tree(src, "docs/d1", unless=["docs/.lock-d1"])
        assert not dst.exists() and not (tmp_path / "removed").exists()


def test_a_place_made_here_is_not_given_over_ssh(tmp_path, monkeypatch):
    """The host's ``mkdir`` says yes to a folder that was just made here, and still empty."""
    root = tmp_path / "an nals"
    ask, made, over = (tmp_path / name for name in ("ask", "made", "over"))
    wait = f'touch "{ask}"; while [ ! -e "{made}" ]; do sleep 0.01; done; exit 0'
    _fake(tmp_path, monkeypatch, "mkdir", f'if [ "$1" != -p ]; then {wait}; fi')
    far, copytree = _far(root, monkeypatch), shutil.copytree

    def until(path):
        for _ in range(1000):
            if path.exists():
                return
            time.sleep(0.01)
        raise TimeoutError(path)

    def copy_later(*a, **kw):
        made.touch()
        until(over)
        return copytree(*a, **kw)

    monkeypatch.setattr(target_mod.shutil, "copytree", copy_later)
    for name in ("here", "there"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "meta.json").write_text(name)
    said = []

    def write_here():
        until(ask)
        said.append(LocalTarget(root).put_new_tree(tmp_path / "here", "docs/d1"))

    writer = threading.Thread(target=write_here)
    writer.start()
    try:
        with pytest.raises(FileExistsError):
            far.put_new_tree(tmp_path / "there", "docs/d1")
    finally:
        over.touch()
        writer.join()
    assert said == [None] and (root / "docs/d1/meta.json").read_text() == "here"


@pytest.mark.parametrize("when", ["before", "after"])
def test_what_moves_as_we_claim_a_place_here_keeps_it(tmp_path, monkeypatch, when):
    target, lock = LocalTarget(tmp_path / "own"), tmp_path / "own/docs/.lock-d1"
    (tmp_path / "src").mkdir()
    real = type(lock).touch
    seen = []

    def touch(self, *a, **kw):
        seen.append(self.name)
        real(self, *a, **kw)
        if when == "after":
            lock.mkdir()

    monkeypatch.setattr(type(lock), "touch", touch)
    if when == "before":
        mkdir = type(lock).mkdir

        def and_lock(self, *a, **kw):
            mkdir(self, *a, **kw)
            if self.name == "d1":
                mkdir(lock)

        monkeypatch.setattr(type(lock), "mkdir", and_lock)
    with pytest.raises(FileExistsError):
        target.put_new_tree(tmp_path / "src", "docs/d1", unless=["docs/.lock-d1"])
    assert not (tmp_path / "own/docs/d1").exists()
    assert seen == ([] if when == "before" else ["meta.json"])


def test_a_record_that_came_into_our_place_here_is_not_removed(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    real = type(tmp_path).touch

    def touch(self, *a, **kw):
        real(self, *a, **kw)
        self.write_text("theirs")
        (self.parent / "a.md").write_text("theirs")

    monkeypatch.setattr(type(tmp_path), "touch", touch)
    with pytest.raises(FileExistsError):
        LocalTarget(tmp_path / "own").put_new_tree(tmp_path / "src", "docs/d1")
    assert (tmp_path / "own/docs/d1/meta.json").read_text() == "theirs"


def test_a_copy_that_fails_leaves_no_empty_record(target, tmp_path, monkeypatch):
    src = tmp_path / "src"
    src.mkdir()

    def fails(*a, **kw):
        raise RuntimeError("no space")

    monkeypatch.setattr(target_mod.shutil, "copytree", fails)
    monkeypatch.setattr(SshTarget, "_mirror", fails)
    with pytest.raises(RuntimeError, match="no space"):
        target.put_new_tree(src, "docs/d1")
    assert not (tmp_path / "an nals/docs/d1/meta.json").exists()


def test_a_place_that_is_only_taken_yet_is_no_document(target):
    target.write_text("docs/20260102-030405-notes-fffe/meta.json", "")
    store = DocStore(target)
    assert store.list() == []
    with pytest.raises(KeyError):
        store.meta("20260102-030405-notes-fffe")
    assert still_open(store, store, room=False)["looked_at"] == 0


def test_what_starts_to_move_as_we_take_its_place_keeps_it(target, tmp_path, monkeypatch):  # fmt: skip
    """Nothing says so before the place is taken; what we made is gone again."""
    src, lock = tmp_path / "src", tmp_path / "an nals/docs/.lock-d1"
    src.mkdir()
    if isinstance(target, LocalTarget):
        real = type(src).mkdir

        def mkdir(self, *a, **kw):
            real(self, *a, **kw)
            if self.name == "d1":
                real(lock)

        monkeypatch.setattr(type(src), "mkdir", mkdir)
    else:
        body = f'if [ "$1" != -p ]; then /bin/mkdir "{lock}"; fi'
        _fake(tmp_path, monkeypatch, "mkdir", body)
    with pytest.raises(FileExistsError):
        target.put_new_tree(src, "docs/d1", unless=["docs/.lock-d1"])
    assert lock.exists() and not (lock.parent / "d1").exists()


@pytest.mark.parametrize("name", ["mkdir", "ln"])
def test_a_place_that_is_free_again_is_taken(target, tmp_path, monkeypatch, name):
    """It was there when we tried, and gone when we looked."""
    if isinstance(target, LocalTarget):
        pytest.skip("here one step says it")
    first_time = 'if [ "$1" != -p ] && [ ! -e "$once" ]; then : > "$once"; exit 1; fi'
    _fake(tmp_path, monkeypatch, name, first_time)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.md").write_text("ours")
    target.put_new_tree(src, "docs/d1")
    target.write_new_text("groups/g.json", "ours")
    assert (tmp_path / "once").exists()
    assert target.read_text("docs/d1/a.md") == target.read_text("groups/g.json") == "ours"  # fmt: skip


@pytest.mark.parametrize("name", ["mkdir", "ln"])
def test_a_place_that_cannot_be_taken_is_an_error(target, tmp_path, monkeypatch, name):
    if isinstance(target, LocalTarget):
        pytest.skip("the far host's commands")
    _fake(tmp_path, monkeypatch, name, 'if [ "$1" != -p ]; then exit 1; fi')
    with pytest.raises(RuntimeError):
        if name == "mkdir":
            target.put_new_tree(tmp_path, "docs/d1")
        else:
            target.write_new_text("groups/g.json", "ours")


def test_a_text_that_cannot_be_written_whole_leaves_nothing(target, tmp_path, monkeypatch):  # fmt: skip
    if isinstance(target, LocalTarget):
        with pytest.raises(UnicodeEncodeError):
            target.write_new_text("groups/g.json", "half" * 9999 + "\ud800")
    else:
        _fake(tmp_path, monkeypatch, "cat", "echo half; exit 1")
        with pytest.raises(RuntimeError):
            target.write_new_text("groups/g.json", "whole")
    assert list((tmp_path / "an nals/groups").iterdir()) == []


def test_a_disk_without_links_takes_a_new_text_too(tmp_path, monkeypatch):
    def no_link(*a):
        raise PermissionError(1, "no links here")

    monkeypatch.setattr(target_mod.os, "link", no_link)
    here = LocalTarget(tmp_path)
    here.write_new_text("groups/g.json", "one")
    with pytest.raises(FileExistsError):
        here.write_new_text("groups/g.json", "two")
    assert here.read_text("groups/g.json") == "one"
    assert [p.name for p in (tmp_path / "groups").iterdir()] == ["g.json"]


def test_a_text_taken_away_as_it_is_written_leaves_no_empty_one(tmp_path, monkeypatch):
    def pulled(src, dst):
        os.unlink(src)
        raise FileNotFoundError(src)

    monkeypatch.setattr(target_mod.os, "link", pulled)
    with pytest.raises(FileNotFoundError):
        LocalTarget(tmp_path / "own").write_new_text("groups/g1.json", "{}")
    assert list((tmp_path / "own/groups").iterdir()) == []


def test_a_text_pulled_as_soon_as_it_is_there_was_written(tmp_path, monkeypatch):
    link = os.link

    def and_pulled(src, dst):
        link(src, dst)
        os.unlink(src)
        os.unlink(dst)

    monkeypatch.setattr(target_mod.os, "link", and_pulled)
    LocalTarget(tmp_path / "own").write_new_text("groups/g1.json", "{}")


def test_the_place_of_what_is_on_its_way_back_is_never_made(target, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    target.put_tree(src, "docs/.lock-d1")
    before = (tmp_path / "an nals/docs").stat().st_mtime_ns
    with pytest.raises(FileExistsError):
        target.put_new_tree(src, "docs/d1", unless=["docs/.lock-d1"])
    assert (tmp_path / "an nals/docs").stat().st_mtime_ns == before


def test_a_new_tree_or_text_never_goes_over_what_is_there(target, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.md").write_text("new")
    target.put_new_tree(src, "docs/d1")
    target.write_new_text("groups/it's g.json", "new")
    (src / "a.md").write_text("newer")
    with pytest.raises(FileExistsError):
        target.put_new_tree(src, "docs/d1")
    with pytest.raises(FileExistsError):
        target.write_new_text("groups/it's g.json", "newer")
    with pytest.raises(FileExistsError):
        target.put_new_tree(src, "docs/d2", unless=["docs/d3", "docs/d1"])
    assert not target.exists("docs/d2")
    assert target.read_text("docs/d1/a.md") == "new"
    assert target.read_text("groups/it's g.json") == "new"


def test_a_host_whose_login_shell_is_csh_takes_new_things_too(tmp_path, monkeypatch):
    far = _far(tmp_path / "an nals", monkeypatch, shell="tcsh")
    test_a_new_tree_or_text_never_goes_over_what_is_there(far, tmp_path)


@pytest.mark.parametrize("folder", ["docs", "groups"])
def test_another_failure_is_said_at_once_and_is_not_a_taken_place(target, tmp_path, folder):  # fmt: skip
    store = DocStore(target)
    doc = store.publish(text="# zero", title="Zero")["id"]
    blocked = tmp_path / "an nals" / folder
    if blocked.exists():
        blocked.rename(tmp_path / "aside")
    blocked.write_text("a file where the folder should be")
    with pytest.raises((RuntimeError, OSError)) as e:
        if folder == "docs":
            store.publish(text="# one", title="Notes")
        else:
            store.make_group("Notes", [doc])
    assert not isinstance(e.value, FileExistsError)
    assert "no free id" not in str(e.value) and "try again" not in str(e.value)


def test_a_host_that_talks_first_is_understood(tmp_path, monkeypatch):
    said = {"out": "Welcome\n:taken\n"}
    monkeypatch.setattr(
        target_mod.subprocess,
        "run",
        lambda cmd, **kw: SimpleNamespace(returncode=0, stdout=said["out"], stderr=""),
    )
    far = SshTarget("far", "/srv/a")
    with pytest.raises(FileExistsError):
        far.write_new_text("groups/g.json", "{}")
    said["out"] = "Welcome\n:made\n"
    far.write_new_text("groups/g.json", "{}")
    said["out"] = (
        "Welcome\n"  # it stopped half way: not ours, and not known to be taken
    )
    with pytest.raises(RuntimeError, match="far"):
        far.put_new_tree(tmp_path, "docs/d1")


def test_a_far_host_is_asked_no_more_than_before(target):
    if isinstance(target, LocalTarget):
        pytest.skip("nothing is asked of a host")
    store = DocStore(target)
    target.asked.clear()
    doc = store.publish(text="# one", title="Notes")["id"]
    assert len(target.asked) == 1  # and one rsync
    target.asked.clear()
    store._group_docs_checked([doc])
    looked = len(target.asked)
    target.asked.clear()
    store.make_group("Notes", [doc])
    assert len(target.asked) == looked + 1


def test_a_new_version_whose_record_cannot_be_written_leaves_nothing(tmp_path):
    store = DocStore(tmp_path)
    doc = store.publish(text="# one", title="Notes")["id"]
    with pytest.raises(TypeError):
        store.publish(text="# two", title="Notes", replace=doc, source={"p": object()})
    assert [p.name for p in (tmp_path / "docs").iterdir()] == [doc]


def test_the_next_id_comes_round_to_every_one():
    seen, i = set(), "20260102-030405-notes-fffe"
    for _ in range(store_mod.ID_DRAWS):
        seen.add(i)
        i = store_mod.next_id(i)
    assert len(seen) == store_mod.ID_DRAWS and i in seen


# -- a lock is for one (#291) --


def _notes(root):
    return [p.read_text() for p in root.glob("docs/.lock-d1/lock.json")]


def test_a_lock_over_ssh_is_for_one_where_mkdir_says_yes_to_two(tmp_path, monkeypatch):
    _loose_mkdir(tmp_path, monkeypatch)
    root = tmp_path / "an nals"
    n, took, held = 6, [], []
    far, ready = _far(root, monkeypatch), threading.Barrier(n)

    def take(i):
        ready.wait()
        try:
            far.make_lock("docs/.lock-d1", f"note {i}")
            took.append(f"note {i}")
        except FileExistsError:
            held.append(i)

    threads = [threading.Thread(target=take, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(took) == 1 and len(held) == n - 1
    assert _notes(root) == took  # and it says whose it is


def test_a_lock_taken_here_as_one_is_made_over_ssh_is_kept(tmp_path, monkeypatch):
    """A lock taken here goes over a folder that is empty: the far one has no note yet."""
    root = tmp_path / "an nals"
    aside = tmp_path / "aside"
    aside.mkdir()
    (aside / "lock.json").write_text("here")
    here = f'/bin/mkdir "$1" && rmdir "$1" && exec /bin/mv "{aside}" "$1"'
    _fake(tmp_path, monkeypatch, "mkdir", f'if [ "$1" != -p ]; then {here}; fi')
    with pytest.raises(FileExistsError):
        _far(root, monkeypatch).make_lock("docs/.lock-d1", "far")
    assert _notes(root) == ["here"]


def test_a_lock_released_as_we_take_it_is_only_held(tmp_path, monkeypatch):
    """Told that it made the folder, which the holder has put away since."""
    _fake(tmp_path, monkeypatch, "mkdir", 'if [ "$1" != -p ]; then exit 0; fi')
    with pytest.raises(FileExistsError):
        _far(tmp_path / "an nals", monkeypatch).make_lock("docs/.lock-d1", "x")


def test_a_lock_whose_note_cannot_be_written_is_not_left_behind(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch, "cat", "echo no space >&2; exit 1")
    far = _far(tmp_path / "an nals", monkeypatch)
    with pytest.raises(RuntimeError, match="no space"):
        far.make_lock("docs/.lock-d1", "x")
    assert list((tmp_path / "an nals/docs").iterdir()) == []


def test_a_copy_never_takes_the_place_of_a_page_on_its_way(target, tmp_path):
    """The place is taken, with an empty record, and the page's files come next."""
    store, folder = DocStore(target), tmp_path / "copy"
    folder.mkdir()
    (folder / "meta.json").write_text('{"id": "d1"}')
    place = tmp_path / "an nals/docs/d1"
    place.mkdir(parents=True)
    (place / "meta.json").touch()
    with pytest.raises(RuntimeError, match="try again"):
        store.take_in(folder, "d1")
    assert [p.name for p in place.parent.iterdir()] == ["d1"]  # no lock, nothing beside
    assert (place / "meta.json").read_text() == ""
    (place / "meta.json").write_text('{"id": "d1", "title": "here"}')
    assert store.take_in(folder, "d1") is True  # there by now: replaced, as ever
    assert (place / "meta.json").read_text() == '{"id": "d1"}'


def test_a_page_that_was_cut_short_long_ago_is_replaced(target, tmp_path):
    store, folder = DocStore(target), tmp_path / "copy"
    folder.mkdir()
    (folder / "meta.json").write_text('{"id": "d1"}')
    record = tmp_path / "an nals/docs/d1/meta.json"
    record.parent.mkdir(parents=True)
    record.touch()
    long_ago = time.time() - (store_mod.ON_ITS_WAY_MIN + 5) * 60
    os.utime(record, (long_ago, long_ago))
    assert store.take_in(folder, "d1") is True
    assert record.read_text() == '{"id": "d1"}'


def test_a_copy_to_an_outbox_that_stops_half_way_can_be_made_again(tmp_path, monkeypatch):
    store, folder = DocStore(tmp_path / "out", settle=False), tmp_path / "copy"
    folder.mkdir()
    (folder / "meta.json").write_text('{"id": "d1"}')
    put = LocalTarget.put_tree

    def stops(self, src, rel):
        put(self, src, rel)
        (self.root / rel / "meta.json").write_text("")
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m, pytest.raises(OSError, match="No space"):
        m.setattr(LocalTarget, "put_tree", stops)
        store.take_in(folder, "d1")
    assert not (tmp_path / "out/docs/d1").exists()
    assert store.take_in(folder, "d1") is True


def test_a_lock_that_another_takes_between_our_two_tries_is_held(tmp_path, monkeypatch):
    """The first ``mkdir`` finds it held, it is released, and another has it by the next."""
    root = tmp_path / "an nals"
    again = f'''if [ "$1" != -p ]; then
      if [ -e "{tmp_path}/once" ]; then /bin/mkdir "$1"; echo theirs > "$1/lock.json"; fi
      touch "{tmp_path}/once"; echo "mkdir: cannot create directory: File exists" >&2; exit 1; fi'''
    _fake(tmp_path, monkeypatch, "mkdir", again)
    with pytest.raises(FileExistsError):
        _far(root, monkeypatch).make_lock("docs/.lock-d1", "x")
    assert _notes(root) == ["theirs\n"]


def test_a_lock_whose_note_does_not_arrive_is_not_left_behind(tmp_path, monkeypatch):
    far = _far(tmp_path / "an nals", monkeypatch)
    with pytest.raises(RuntimeError, match="no whole note"):
        far.make_lock("docs/.lock-d1", "")
    assert list((tmp_path / "an nals/docs").iterdir()) == []


def test_a_lock_that_cannot_be_made_is_an_error(tmp_path, monkeypatch):
    _fake(tmp_path, monkeypatch, "mkdir", 'if [ "$1" != -p ]; then echo "no space" >&2; exit 1; fi')  # fmt: skip
    with pytest.raises(RuntimeError, match="no space"):
        _far(tmp_path / "an nals", monkeypatch).make_lock("docs/.lock-d1", "x")
