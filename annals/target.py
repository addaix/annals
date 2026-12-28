"""The transport seam: a document tree lands in a directory, here or on another machine.

A ``Target`` is the handful of filesystem verbs the store needs (put a directory, move,
remove, read and write a text file, list sub-directories, read every ``meta.json`` under a
directory). Two implementations:

* :class:`LocalTarget`: a directory on this machine, plain ``pathlib``/``shutil``.
* :class:`SshTarget`: ``host:path`` on another machine, through the system ``ssh`` and
  ``rsync`` in batch mode (no prompts, so an agent never hangs). The host is whatever the
  user's ``~/.ssh/config`` resolves, so an alias such as ``tw`` works.

:func:`parse_target` picks one from a string. An HTTP target (a bearer-token ingest
endpoint) is the declared replacement for the ssh one and is not built yet.
"""

from __future__ import annotations

import base64
import fnmatch
import glob
import json
import os
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from contextlib import suppress
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

#: Separator between concatenated meta.json files when reading many at once over ssh.
RECORD_SEP = "\x1e"
#: what :meth:`Target.read_metas` reads by default: each document's meta.json
RECORD = "meta.json"  # what a document's folder says of it
META_GLOB = f"*/{RECORD}"
_GLOB_RE = re.compile(r"^[A-Za-z0-9_.*-]+(/[A-Za-z0-9_.*-]+)*$")
_SOCKET_MAX = 100  # a unix socket path's limit: 104 bytes on macOS, 108 on Linux


def check_glob(pattern: str) -> str:
    """A glob safe to hand a remote shell unquoted: names, ``*`` and ``/`` only, no hidden part."""
    if (
        not _GLOB_RE.match(pattern)
        or "**"
        in pattern  # recursive for pathlib, a plain * for sh: the two would differ
        or any(p.startswith(".") for p in pattern.split("/"))
    ):
        raise ValueError(f"not a plain glob: {pattern!r}")
    return pattern


#: the note a lock directory is created with (see :meth:`Target.make_lock`)
LOCK_NOTE = "lock.json"
#: how often a lock that is released as we ask for it is asked for again, in one call
LOCK_TRIES = 5
SSH_OPTS = ("-o", "BatchMode=yes", "-o", "ConnectTimeout=15")
#: how long the shared ssh connection outlives its last use: the several calls of one command
#: (and the next command soon after) reuse it instead of paying a handshake each (~3 s to a far host)
SSH_SHARE_S = 60


def ssh_opts(*, share_dir: Path | None = None) -> tuple[str, ...]:
    """The ssh options: batch mode, and one connection shared by consecutive calls.

    The shared connection's socket lives in ``share_dir`` (default ``~/.ssh``); without that
    directory every call opens its own connection, as plain ``ssh`` would.
    """
    share_dir = Path.home() / ".ssh" if share_dir is None else share_dir
    socket = f"{share_dir}/annals-%C"  # ssh expands %C to 40 hex characters
    if not share_dir.is_dir() or len(socket) - 2 + 40 > _SOCKET_MAX:
        return SSH_OPTS
    return SSH_OPTS + (
        # a shared connection skips ConnectTimeout: a dead one (a network change) is noticed this way
        "-o",
        "ServerAliveInterval=10",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "ControlMaster=auto",
        "-o",
        f"ControlPath={socket}",
        "-o",
        f"ControlPersist={SSH_SHARE_S}",
    )


_SSH_TARGET_RE = re.compile(r"^(?P<host>[A-Za-z0-9][A-Za-z0-9_.@-]*):(?P<path>[~/].*)$")


def _q(path: str) -> str:
    """``shlex.quote`` for a remote shell, leaving a leading ``~/`` for the shell to expand.

    Quoted, ``~`` is a literal directory name; rsync expands it remotely, so the
    two transports would otherwise disagree about where ``host:~/x`` is. Only the
    current user's ``~/`` is supported: ``~user/x`` stays literal on the ssh side.
    """
    if path.startswith("~/"):
        return "~/" + shlex.quote(path[2:])
    return shlex.quote(path)


#: the last line of a remote listing: without it the answer is not whole
LIST_END = ":end"


#: how the host answers a writer who wants a place for something new
MADE, TAKEN = ":made", ":taken"


def _patterns_above(pattern: str) -> list[str]:
    """The folders on the way to ``pattern``.

    >>> _patterns_above("*/old/x")
    ['*', '*/old']
    """
    parts = pattern.split("/")
    return ["/".join(parts[:n]) for n in range(1, len(parts))]


class Target(Protocol):
    """What the store needs from wherever the documents live."""

    def describe(self) -> str:
        """A short name for where the documents live, for messages (a path, or ``host:path``)."""

    def put_tree(self, src_dir: Path, rel: str) -> None:
        """Copy the folder ``src_dir`` to ``rel``, replacing what was there."""

    def put_new_tree(
        self, src_dir: Path, rel: str, *, unless: Iterable[str] = ()
    ) -> None:
        """Copy the folder ``src_dir`` to ``rel``, where nothing is yet. ``FileExistsError``
        when something is there, or at a path of ``unless``, and only then: nothing changed.
        Of several writers at once, one gets the place."""
        ...

    def write_new_text(self, rel: str, text: str) -> None:
        """Write the file ``rel``, which is not there yet: ``FileExistsError`` when it is, as
        :meth:`put_new_tree`."""
        ...

    def get_tree(self, rel: str, dst_dir: Path) -> None:
        """Copy the folder at ``rel`` into ``dst_dir``."""

    def move(self, rel_src: str, rel_dst: str) -> None:
        """Rename; fails when the source is gone or the destination already exists."""
        ...

    def remove_tree(self, rel: str) -> None:
        """Delete the folder at ``rel`` and everything in it."""

    def make_lock(self, rel: str, note: str) -> None:
        """Create directory ``rel`` holding ``lock.json`` (``note``) as one step; fail if
        it exists. An atomic test-and-set: only one gets it, whoever asks at once."""
        ...

    def file_sizes(self, rel: str, files: list[str]) -> dict[str, int]:
        """The byte size of each of ``files`` under ``rel`` that is a regular file."""
        ...

    def is_older(self, rel: str, *, minutes: int) -> bool:
        """Whether the file ``rel`` was last written more than ``minutes`` ago, by the clock
        of where it is; ``False`` when it is not there."""
        ...

    def exists(self, rel: str) -> bool:
        """Whether anything exists at ``rel``."""

    def read_text(self, rel: str) -> str:
        """The text of the file at ``rel``."""

    def read_bytes(self, rel: str) -> bytes:
        """The file at ``rel`` as it is, text or not."""

    def write_text(self, rel: str, text: str) -> None:
        """Replace the file at ``rel`` with ``text`` in one step, so a reader never sees half of it."""

    def list_dirs(self, rel: str) -> list[str]:
        """The names of the folders directly under ``rel``, sorted; empty if ``rel`` is not a folder."""

    def read_metas(self, rel: str, *, pattern: str = META_GLOB) -> list[dict[str, Any]]:
        """Every JSON file under ``rel`` matching ``pattern``, read in one go (hidden ones skipped)."""
        ...

    def folders_in(self, rel: str, *parents: str) -> list[str]:
        """The folders directly under each folder below ``rel`` that matches one of
        ``parents`` (patterns as a shell reads them: ``*`` leaves out what starts with a
        dot), by their path from ``rel``, sorted. One that cannot be read is an error."""

    def list_files(self, rel: str) -> list[str]:
        """The names of the files directly under ``rel``, sorted; empty if ``rel`` is not a folder."""

    def local_path(self, rel: str) -> Path | None:
        """The file on this machine's disk, when the documents are local (to stream it)."""
        ...


def check_rel(rel: str) -> str:
    """Refuse anything that could escape the root; the store only ever passes safe paths."""
    p = PurePosixPath(rel)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError(f"unsafe relative path: {rel!r}")
    return str(p)


def _unclaim(claim: Path) -> None:
    """Remove the empty record that took a place; one with a text is another's by now."""
    with suppress(OSError):
        if not claim.stat().st_size:
            claim.unlink()


def _link_in(tmp: str, path: Path) -> None:
    """Give the file ``tmp`` the name ``path``, which nothing has yet, or fail: one step."""
    try:
        os.link(tmp, path)
    except FileExistsError:
        raise
    except OSError:
        if not os.path.exists(
            tmp
        ):  # it was taken away: there is nothing to give a name
            raise
        # a disk without links: the name is taken first, then given the file
        path.touch(exist_ok=False)
        try:
            os.replace(tmp, path)
        except OSError:
            path.unlink(missing_ok=True)  # an empty file is not the text
            raise
    else:
        Path(tmp).unlink(missing_ok=True)  # an outbox may be emptied at any time


class LocalTarget:
    """A directory on this machine.

    :meth:`read_metas` keeps each meta it parsed, keyed by its file's inode, mtime, ctime
    and size (every write replaces the file, so a new inode), and resolves the root once
    per listing, not twice per file: listing a thousand documents costs a ``stat`` per
    document and a ``json.loads`` of kept text, not a read. It hands back fresh objects, so
    a caller may change what it gets.
    """

    def __init__(self, root: Path | str):
        """Use the folder ``root`` (``~`` expanded) as the base of every ``rel`` path."""
        self.root = Path(root).expanduser()
        self._metas: dict[str, tuple[tuple[int, ...], str]] = {}
        self._metas_lock = threading.Lock()

    def _inside(self, path: Path | str, *, root: str | None = None) -> str | None:
        """``path`` resolved, if it is under the root (resolved now, unless given)."""
        real = os.path.realpath(path)
        root = root if root is not None else os.path.realpath(self.root)
        prefix = root if root.endswith(os.sep) else root + os.sep  # the root may be "/"
        return real if real == root or real.startswith(prefix) else None

    def describe(self) -> str:
        """The root folder, as text."""
        return str(self.root)

    def _abs(self, rel: str) -> Path:
        return self.root / check_rel(rel)

    def put_tree(self, src_dir: Path, rel: str) -> None:
        """Copy ``src_dir`` to ``rel`` under the root, replacing what was there."""
        dst = self._abs(rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src_dir, dst)

    def put_new_tree(
        self, src_dir: Path, rel: str, *, unless: Iterable[str] = ()
    ) -> None:
        """Copy ``src_dir`` to ``rel`` under the root; ``FileExistsError`` when that is taken.

        The folder is made, then the record's file in it, as over ssh, for a writer that
        comes that way at the same time (see :meth:`SshTarget.put_new_tree`)."""
        dst, unless = self._new_place(rel), list(unless)
        claim = dst / RECORD

        def held() -> bool:
            return any(map(self.exists, unless))

        if held():
            raise FileExistsError(rel)
        dst.mkdir()  # takes the place, or fails: one step
        try:
            if held():  # what was on its way back came before us
                raise FileExistsError(rel)
            claim.touch(exist_ok=False)
            # and again: or it came into our folder
            if held() or [p.name for p in dst.iterdir()] != [RECORD]:
                _unclaim(claim)
                raise FileExistsError(rel)
        except (FileExistsError, FileNotFoundError):  # or it was moved aside
            with suppress(OSError):  # not empty: it is not ours
                dst.rmdir()
            raise FileExistsError(rel) from None
        try:
            shutil.copytree(src_dir, dst, dirs_exist_ok=True)
        except BaseException:
            _unclaim(claim)
            raise

    def write_new_text(self, rel: str, text: str) -> None:
        """Write the file ``rel`` under the root, whole or not at all; ``FileExistsError``
        when it is there."""
        self._put_whole(self._new_place(rel), text, _link_in)

    def _new_place(self, rel: str) -> Path:
        """Where ``rel`` goes, its parent made. A parent that cannot be a folder is not
        ``rel`` being taken, so it is another error."""
        path = self._abs(rel)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except FileExistsError as e:
            raise NotADirectoryError(str(path.parent)) from e
        return path

    def get_tree(self, rel: str, dst_dir: Path) -> None:
        """Copy the folder at ``rel`` into ``dst_dir``; a symlinked document is refused."""
        src = self._abs(rel)
        if src.is_symlink():
            raise ValueError(f"refusing to read a symlinked document: {rel}")
        shutil.copytree(src, dst_dir, symlinks=True, dirs_exist_ok=True)

    def move(self, rel_src: str, rel_dst: str) -> None:
        """Rename ``rel_src`` to ``rel_dst``; ``FileExistsError`` if the destination exists."""
        src, dst = self._abs(rel_src), self._abs(rel_dst)
        if dst.exists():
            raise FileExistsError(rel_dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.rename(src, dst)

    def remove_tree(self, rel: str) -> None:
        """Delete the folder at ``rel`` and everything in it."""
        shutil.rmtree(self._abs(rel))

    def make_lock(self, rel: str, note: str) -> None:
        """Create the folder ``rel`` holding the lock note in one rename; ``OSError`` if it already exists (only one taker wins)."""
        path = self._abs(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        prep = Path(tempfile.mkdtemp(prefix=".lockprep-", dir=path.parent))
        (prep / LOCK_NOTE).write_text(note, encoding="utf-8")
        try:  # a rename onto a lock (never empty) fails: only one taker wins
            os.rename(prep, path)
        except OSError:
            shutil.rmtree(prep, ignore_errors=True)
            raise

    def file_sizes(self, rel: str, files: list[str]) -> dict[str, int]:
        """The byte size of each of ``files`` under ``rel`` that is a regular file (symlinks are left out)."""
        base = self._abs(rel)
        out = {}
        for f in files:
            path = base / check_rel(f)
            if path.is_file() and not path.is_symlink():
                out[f] = path.stat().st_size
        return out

    def is_older(self, rel: str, *, minutes: int) -> bool:
        """Whether the file ``rel`` was last written more than ``minutes`` ago."""
        try:
            return time.time() - self._abs(rel).stat().st_mtime > minutes * 60
        except FileNotFoundError:
            return False

    def exists(self, rel: str) -> bool:
        """Whether anything exists at ``rel``, a link to nothing too."""
        return os.path.lexists(self._abs(rel))

    def read_text(self, rel: str) -> str:
        """The text of the file at ``rel``; a symlink pointing out of the root is refused."""
        path = self.local_path(rel)
        if path is None:  # a symlink pointing out of the root
            raise ValueError(f"refusing to read outside the root: {rel}")
        return path.read_text(encoding="utf-8")

    def read_bytes(self, rel: str) -> bytes:
        """The file at ``rel`` as it is; a symlink pointing out of the root is refused."""
        path = self.local_path(rel)
        if path is None:
            raise ValueError(f"refusing to read outside the root: {rel}")
        return path.read_bytes()

    def write_text(self, rel: str, text: str) -> None:
        """Replace the file at ``rel`` with ``text`` via a uniquely named temporary file, so two writers never share one."""
        path = self._abs(rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._put_whole(path, text, os.replace)

    def _put_whole(self, path: Path, text: str, put: Callable[[str, Path], None]):
        """``text`` in a file beside ``path``, then ``put`` in its place in one step."""
        # a temp name of its own, so two writers of one file never share (and lose) it
        fd, tmp = tempfile.mkstemp(
            dir=path.parent, prefix=path.name + ".", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            put(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def list_dirs(self, rel: str) -> list[str]:
        """The names of the folders directly under ``rel``, sorted; empty if ``rel`` is not a folder."""
        base = self._abs(rel)
        if not base.is_dir():
            return []

        # scandir's entries know their type without a stat each: reading one document
        # settles it, which lists this folder, so this runs once per document indexed
        def is_dir(entry: os.DirEntry) -> bool:
            try:
                return entry.is_dir()
            except OSError:  # a looping symlink: not a folder (as Path.is_dir says)
                return False

        with os.scandir(base) as entries:
            return sorted(e.name for e in entries if is_dir(e))

    def folders_in(self, rel: str, *parents: str) -> list[str]:
        """The folders directly under each folder below ``rel`` that matches one of ``parents``, sorted."""
        base = self._abs(rel)
        os.listdir(base)  # a pattern would only find nothing in one that cannot be read
        found = set()
        for pattern in parents:
            for above in _patterns_above(pattern):
                for folder in glob.glob(above, root_dir=base):
                    if (base / folder).is_dir() and not os.access(
                        base / folder, os.X_OK
                    ):
                        raise PermissionError(f"cannot read {rel}/{folder}")
            for parent in glob.glob(pattern, root_dir=base):
                if (base / parent).is_dir():
                    with os.scandir(base / parent) as entries:
                        found |= {f"{parent}/{e.name}" for e in entries if e.is_dir()}
        return sorted(found)

    def list_files(self, rel: str) -> list[str]:
        """The names of the files directly under ``rel``, sorted; empty if ``rel`` is not a folder."""
        base = self._abs(rel)
        return (
            sorted(p.name for p in base.iterdir() if p.is_file())
            if base.is_dir()
            else []
        )

    def local_path(self, rel: str) -> Path | None:
        """``rel`` under the root, resolved; ``None`` if it escapes the root (a symlink)."""
        real = self._inside(self._abs(rel))
        return Path(real) if real is not None else None

    def read_metas(self, rel: str, *, pattern: str = META_GLOB) -> list[dict[str, Any]]:
        """Every JSON file under ``rel`` matching ``pattern``, parsed, skipping hidden and half-written ones and symlinks out of the root.

        Every search lists every document, so this is on the path of each query: it walks
        with string paths (no ``pathlib`` per file), resolves a path only when a symlink is
        in it, and parses each kept text afresh (a fresh object, cheaper than a deep copy).
        """
        base, pattern = self._abs(rel), check_glob(pattern)
        if not base.is_dir():
            return []
        root = os.path.realpath(self.root)
        real_base = self._inside(base, root=root)
        if real_base is None:
            return []  # the folder itself is a symlink out of the root
        metas, seen = [], set()
        for sub in glob.glob(pattern, root_dir=real_base):
            if not fnmatch.fnmatchcase(sub, pattern):
                continue  # a case-insensitive disk's ``Meta.json``: not ours
            parts = sub.split(os.sep)
            if any(part.startswith(".") for part in parts):
                continue  # work in progress (a replacement being applied), like ssh's glob
            path = os.path.join(real_base, sub)
            try:
                real = self._unlinked(real_base, parts) and path
                if (
                    not real
                ):  # a symlink on the way: resolve it, and keep it only inside
                    real = self._inside(path, root=root)
                    if real is None:
                        continue  # a symlink out of the root: not the reader's problem
                st = os.stat(real)
                stamp = (st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
                cached = self._metas.get(real)
                if cached is None or cached[0] != stamp:
                    with open(real, encoding="utf-8") as f:
                        text = f.read()
                    meta = json.loads(text)
                    with self._metas_lock:
                        self._metas[real] = (stamp, text)
                else:
                    meta = json.loads(cached[1])  # a fresh copy the caller may change
                seen.add(real)
                metas.append(meta)
            except (OSError, ValueError):
                continue  # half-written or gone: not the reader's problem
        with self._metas_lock:  # forget what this folder no longer holds
            prefix = real_base + os.sep
            for gone in [
                k for k in self._metas if k.startswith(prefix) and k not in seen
            ]:
                del self._metas[gone]
        return metas

    @staticmethod
    def _unlinked(real_base: str, parts: list[str]) -> bool:
        """Whether no component of ``parts`` below ``real_base`` is a symlink (one ``lstat``
        each), so the joined path is already its own real path."""
        at = real_base
        for part in parts:
            at = os.path.join(at, part)
            if stat.S_ISLNK(os.lstat(at).st_mode):
                return False
        return True


def _run(cmd: list[str], *, stdin: str | None = None) -> subprocess.CompletedProcess:
    """Run ``cmd`` with ``stdin`` as its input, or an empty one: never this process's own,
    which ssh would read to its end (the MCP server is spoken to on it)."""
    given = {"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}
    return subprocess.run(cmd, **given, capture_output=True, text=True)


class SshTarget:
    """``host:path`` on another machine, via the system ssh and rsync in batch mode."""

    def __init__(self, host: str, root: str):
        """Use ``root`` on the machine ``host`` (anything ``ssh`` accepts) as the base of every ``rel`` path."""
        self.host = host
        self.root = root.rstrip("/") or "/"

    def describe(self) -> str:
        """``host:root``, for messages."""
        return f"{self.host}:{self.root}"

    def _abs(self, rel: str) -> str:
        return f"{self.root}/{check_rel(rel)}"

    def run(self, script: str, *, stdin: str | None = None) -> str:
        """Run a shell ``script`` on the target's machine; its stdout, or ``RuntimeError``
        carrying its stderr."""
        return self._ssh(script, stdin=stdin)

    def _ssh(self, script: str, *, stdin: str | None = None) -> str:
        cmd = ["ssh", *ssh_opts(), self.host, script]
        proc = _run(cmd, stdin=stdin)
        if proc.returncode != 0:
            raise RuntimeError(
                f"ssh {self.host} failed ({proc.returncode}): {proc.stderr.strip()[:500]}"
            )
        return proc.stdout

    def put_tree(self, src_dir: Path, rel: str) -> None:
        """Mirror ``src_dir`` to ``rel`` on the host with rsync (``--delete``: the remote folder ends up identical)."""
        self._ssh(f"mkdir -p {_q(self._abs(rel))}")
        self._mirror(src_dir, rel)

    def put_new_tree(
        self, src_dir: Path, rel: str, *, unless: Iterable[str] = ()
    ) -> None:
        """Copy ``src_dir`` to ``rel`` on the host with rsync; ``FileExistsError`` when that is taken.

        ``mkdir`` alone does not say whose the place is: one of two at once may be told that
        it made the folder though the other did (uutils' ``mkdir`` up to 0.8). So the shell
        makes the record's file in it, empty, which only one can; the copy then fills it."""
        dst, others = _q(self._abs(rel)), " ".join(_q(self._abs(p)) for p in unless)
        self._make(
            rel,
            f'held() {{ for p in {others}; do if [ -e "$p" ] || [ -L "$p" ]; then '
            "return 0; fi; done; return 1; }",
            "if held || there; then taken; fi",
            f"mkdir {dst} 2>/dev/null || {{ if there; then taken; fi; mkdir {dst} || exit 1; }}",
            f"claim={dst}/{RECORD}",
            f"if held; then rmdir {dst} 2>/dev/null; taken; fi",
            '(set -C; : > "$claim") 2>/dev/null || { if [ -e "$claim" ]; then taken; fi; '
            '(set -C; : > "$claim") || exit 1; }',
            # and again: what was on its way back came before us, or into our empty folder
            f'if held || [ "$(QUOTING_STYLE=literal ls -A {dst})" != {RECORD} ]; then '
            '[ -s "$claim" ] || rm -f "$claim"; '  # one with a text is another's by now
            f"rmdir {dst} 2>/dev/null; taken; fi",
        )
        try:
            self._mirror(src_dir, rel)
        except BaseException:
            claim = f"{dst}/{RECORD}"
            with suppress(OSError, RuntimeError):  # the host may be gone
                self._ssh(f"test -s {claim} || rm -f {claim}")
            raise

    def write_new_text(self, rel: str, text: str) -> None:
        """Write the file ``rel`` on the host, whole or not at all; ``FileExistsError`` when
        it is there."""
        dst = _q(self._abs(rel))
        tmp = _q(f"{self._abs(rel)}.{secrets.token_hex(4)}.tmp")
        self._make(
            rel,
            f"trap 'rm -f \"$tmp\"' EXIT; tmp={tmp}",
            'cat > "$tmp" || exit 1',
            f'ln "$tmp" {dst} 2>/dev/null || {{ if there; then taken; fi; ln "$tmp" {dst} || exit 1; }}',
            stdin=text,
        )

    def _make(self, rel: str, *steps: str, stdin: str | None = None) -> None:
        """Run ``steps``, which make ``rel``, on the host, in one call. ``FileExistsError``
        when one of them says ``taken``; ``there`` tells them whether anything is at ``rel``."""
        dst, parent = (_q(self._abs(p)) for p in (rel, str(PurePosixPath(rel).parent)))
        script = "; ".join(
            (
                f"there() {{ [ -e {dst} ] || [ -L {dst} ]; }}",
                f"taken() {{ echo {TAKEN}; exit; }}",
                f"mkdir -p {parent} || exit 1",
                *steps,
                f"echo {MADE}",
            )
        )
        # by sh, in one line: a login shell may read another language (csh ends a quoted
        # text at its line), and say something of its own first
        said = self._ssh(f"sh -c {shlex.quote(script)}", stdin=stdin).split()[-1:]
        if said == [TAKEN]:
            raise FileExistsError(rel)
        if said != [MADE]:
            raise RuntimeError(f"no whole answer from {self.host} for {rel}")

    def _mirror(self, src_dir: Path, rel: str) -> None:
        cmd = [
            "rsync",
            "-a",
            "--delete",
            "-e",
            shlex.join(["ssh", *ssh_opts()]),
            f"{src_dir}/",
            f"{self.host}:{self._abs(rel)}/",
        ]
        proc = _run(cmd)
        if proc.returncode != 0:
            raise RuntimeError(
                f"rsync to {self.host} failed: {proc.stderr.strip()[:500]}"
            )

    def get_tree(self, rel: str, dst_dir: Path) -> None:
        """Copy the remote folder at ``rel`` into ``dst_dir`` with rsync, leaving symlinks out."""
        dst_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            "rsync",
            "-a",
            "--no-links",
            "-e",
            shlex.join(["ssh", *ssh_opts()]),
            f"{self.host}:{self._abs(rel)}/",
            f"{dst_dir}/",
        ]
        proc = _run(cmd)
        if proc.returncode != 0:
            raise RuntimeError(
                f"rsync from {self.host} failed: {proc.stderr.strip()[:500]}"
            )

    def move(self, rel_src: str, rel_dst: str) -> None:
        """Rename ``rel_src`` to ``rel_dst`` on the host; fails if the destination exists."""
        src, dst = self._abs(rel_src), self._abs(rel_dst)
        parent = str(PurePosixPath(dst).parent)
        self._ssh(
            f"[ ! -e {_q(dst)} ] && mkdir -p {_q(parent)} && mv {_q(src)} {_q(dst)}"
        )

    def remove_tree(self, rel: str) -> None:
        """Delete the remote folder at ``rel`` and everything in it."""
        self._ssh(f"rm -rf {_q(self._abs(rel))}")

    def make_lock(self, rel: str, note: str) -> None:
        """Create the remote folder ``rel`` holding the lock note; ``FileExistsError`` if it is already held.

        The shell makes the note's file, which only one can, and that is whose the lock is:
        ``mkdir`` alone may tell two at once that they made the folder (see
        :meth:`put_new_tree`). For a moment the folder is there without its note."""
        dst = _q(self._abs(rel))
        self._make(
            rel,
            f"note={dst}/{LOCK_NOTE}; tries={LOCK_TRIES}; got=",
            # it is there: held. Not there after we failed: released meanwhile, so once more
            'while [ -z "$got" ] && [ "$tries" -gt 0 ]; do tries=$((tries - 1)); '
            f"if there; then taken; fi; why=$(LC_ALL=C mkdir {dst} 2>&1) || continue; "
            'why=$( (set -C; : > "$note") 2>&1) && got=1 && continue; '
            'if [ -e "$note" ]; then taken; fi; '
            f"if there; then rmdir {dst} 2>/dev/null; else why=; fi; done",
            # released each time, or taken by yet another: held too, as far as we can tell
            'if [ -z "$got" ]; then case "$why" in ""|*"File exists"*) taken;; esac; '
            'echo "$why" >&2; exit 1; fi',
            '{ cat > "$note" && [ -s "$note" ]; } || '
            f'{{ rm -f "$note"; rmdir {dst}; echo "no whole note" >&2; exit 1; }}',
            stdin=note,
        )

    def file_sizes(self, rel: str, files: list[str]) -> dict[str, int]:
        """The byte size of each of ``files`` under ``rel`` that is a regular file, in one remote call."""
        if not files:
            return {}
        base = self._abs(rel)
        paths = " ".join(_q(f"{base}/{check_rel(f)}") for f in files)
        out = self._ssh(
            f'for f in {paths}; do if [ -f "$f" ] && [ ! -L "$f" ]; then wc -c < "$f"; '
            f"else echo -1; fi; done"
        )  # one line per file, in order: no file name is parsed back
        sizes = [int(x) for x in out.split()]
        return {f: n for f, n in zip(files, sizes) if n >= 0}

    def is_older(self, rel: str, *, minutes: int) -> bool:
        """Whether the file ``rel`` was last written more than ``minutes`` ago, by the host's
        own clock."""
        path = _q(self._abs(rel))
        said = self._ssh(f"[ ! -e {path} ] || find {path} -prune -mmin +{minutes}")
        return bool(said.strip())

    def exists(self, rel: str) -> bool:
        """Whether anything exists at ``rel`` on the host, a link to nothing too."""
        path = _q(self._abs(rel))
        out = self._ssh(f"test -e {path} -o -L {path} && echo yes || echo no")
        return out.strip() == "yes"

    def read_first(
        self, asked: list[tuple[list[str], str]]
    ) -> list[tuple[int, str] | None]:
        """For each ``(markers, sub)`` of ``asked``: the first marker file that exists picks
        a folder, and the file of the same name under that folder plus ``sub`` is read, all
        in one remote call. Each answer is ``(which marker, text)``, or ``None``."""
        script = []
        for markers, sub in asked:
            tests = []
            for i, marker in enumerate(markers):
                folder, name = marker.rsplit("/", 1)
                path = _q(self._abs(f"{folder}{sub}/{name}"))
                tests.append(
                    f"[ -e {_q(self._abs(marker))} ]; then [ -f {path} ] && "
                    f"{{ printf {i}; cat {path}; }}"
                )
            script.append(f"if {'; elif '.join(tests)}; fi; printf '\\036'")
        out = self._ssh("sh -s", stdin="\n".join(script) + "\ntrue\n")
        chunks = out.split(RECORD_SEP)
        if (
            len(chunks) != len(asked) + 1
        ):  # a record holds the separator: read one by one
            return [None] * len(asked)
        return [(int(c[0]), c[1:]) if c else None for c in chunks[:-1]]

    def read_text(self, rel: str) -> str:
        """The text of the remote file at ``rel``."""
        return self._ssh(f"cat {_q(self._abs(rel))}")

    def read_bytes(self, rel: str) -> bytes:
        """The remote file at ``rel`` as it is, by way of base64."""
        return base64.b64decode(self._ssh(f"base64 < {_q(self._abs(rel))}"))

    def write_text(self, rel: str, text: str) -> None:
        """Replace the remote file at ``rel`` with ``text`` through a temporary file and a rename."""
        path = self._abs(rel)
        parent = str(PurePosixPath(path).parent)
        q = _q(path)
        self._ssh(
            f"mkdir -p {_q(parent)} && cat > {q}.tmp && mv {q}.tmp {q}",
            stdin=text,
        )

    def list_dirs(self, rel: str) -> list[str]:
        """The names of the folders directly under ``rel`` on the host (hidden ones too), sorted; empty if ``rel`` is not a folder."""
        base = _q(self._abs(rel))
        out = self._ssh(
            f"[ -d {base} ] && cd {base} && ls -1A | while IFS= read -r n; do "
            '[ -d "./$n" ] && printf "%s\\n" "$n"; done; true'
        )  # as local: hidden too
        return sorted(name for name in out.splitlines() if name)

    def folders_in(self, rel: str, *parents: str) -> list[str]:
        """The folders directly under each folder below ``rel`` on the host that matches one
        of ``parents`` (written here, never taken from a name), sorted, in one remote call."""
        above = [a for pattern in parents for a in _patterns_above(pattern)]
        # in braces: read whole or not at all. To sh: a login shell may refuse a pattern
        # that nothing matches
        script = f"""{{
no() {{ echo "cannot read $1" >&2; exit 1; }}
cd {_q(self._abs(rel))} || exit 1
[ -r . ] || no .
for p in {" ".join(above)}; do
  if [ -d "$p" ] && ! [ -x "$p" ]; then no "$p"; fi
done
for p in {" ".join(parents)}; do
  [ -d "$p" ] || continue
  if ! [ -r "$p" ] || ! [ -x "$p" ]; then no "$p"; fi
  for d in "$p"/* "$p"/.[!.]*; do
    if [ -d "$d" ]; then printf '%s\\n' "$d"; fi
  done
done
echo {LIST_END}
}}
"""
        *found, end = self._ssh("sh -s", stdin=script).splitlines() or [""]
        if end != LIST_END:  # something else read the script, or it stopped half way
            raise RuntimeError(f"no whole answer from {self.host} for {rel}")
        return sorted(set(found))

    def list_files(self, rel: str) -> list[str]:
        """The names of the files directly under ``rel`` on the host, sorted; empty if ``rel`` is not a folder."""
        base = _q(self._abs(rel))
        out = self._ssh(
            f"[ -d {base} ] && ls -1p {base} | grep -v / || true"
        )  # portable (no GNU find)
        return sorted(name for name in out.splitlines() if name)

    def local_path(self, rel: str) -> Path | None:
        """``None``: nothing remote can be streamed from this machine's disk."""
        return None  # remote: nothing to stream from this machine's disk

    def read_metas(self, rel: str, *, pattern: str = META_GLOB) -> list[dict[str, Any]]:
        """Every JSON file under ``rel`` matching ``pattern``, read in one remote call and parsed."""
        base = _q(self._abs(rel))
        script = (
            f"[ -d {base} ] || exit 0; for f in {base}/{check_glob(pattern)}; do "
            f'[ -f "$f" ] && cat "$f" && printf "{RECORD_SEP}"; done; true'
        )
        out = self._ssh(script)
        metas = []
        for chunk in out.split(RECORD_SEP):
            chunk = chunk.strip()
            if not chunk:
                continue
            try:
                metas.append(json.loads(chunk))
            except json.JSONDecodeError:
                continue
        return metas


def parse_target(spec: str | Path) -> Target:
    """``host:/path`` becomes an :class:`SshTarget`; anything else a :class:`LocalTarget`."""
    if isinstance(spec, Path):
        return LocalTarget(spec)
    m = _SSH_TARGET_RE.match(spec)
    if m and not Path(spec).exists():
        return SshTarget(m.group("host"), m.group("path"))
    return LocalTarget(spec)
