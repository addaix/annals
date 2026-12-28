# annals.target

The transport seam: a document tree lands in a directory, here or on another machine.

A `Target` is the handful of filesystem verbs the store needs (put a directory, move,
remove, read and write a text file, list sub-directories, read every `meta.json` under a
directory). Two implementations:

* [`LocalTarget`](#annals.target.LocalTarget): a directory on this machine, plain `pathlib`/`shutil`.
* [`SshTarget`](#annals.target.SshTarget): `host:path` on another machine, through the system `ssh` and
  `rsync` in batch mode (no prompts, so an agent never hangs). The host is whatever the
  user’s `~/.ssh/config` resolves, so an alias such as `tw` works.

[`parse_target()`](#annals.target.parse_target) picks one from a string. An HTTP target (a bearer-token ingest
endpoint) is the declared replacement for the ssh one and is not built yet.

### Module Attributes

| [`RECORD_SEP`](#annals.target.RECORD_SEP)   | Separator between concatenated meta.json files when reading many at once over ssh.                                                  |
|---------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------|
| [`RECORD`](#annals.target.RECORD)       | each document's meta.json                                                                                                           |
| [`LOCK_NOTE`](#annals.target.LOCK_NOTE)    | the note a lock directory is created with (see [`Target.make_lock()`](#annals.target.Target.make_lock))                 |
| [`LOCK_TRIES`](#annals.target.LOCK_TRIES)   | how often a lock that is released as we ask for it is asked for again, in one call                                                  |
| [`SSH_SHARE_S`](#annals.target.SSH_SHARE_S)  | the several calls of one command (and the next command soon after) reuse it instead of paying a handshake each (~3 s to a far host) |
| [`LIST_END`](#annals.target.LIST_END)     | without it the answer is not whole                                                                                                  |
| [`MADE`](#annals.target.MADE)         | how the host answers a writer who wants a place for something new                                                                   |
| [`TAKEN`](#annals.target.TAKEN)        | how the host answers a writer who wants a place for something new                                                                   |

### Functions

| [`check_glob`](#annals.target.check_glob)(pattern)       | A glob safe to hand a remote shell unquoted: names, `*` and `/` only, no hidden part.                                                                             |
|----------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`check_rel`](#annals.target.check_rel)(rel)            | Refuse anything that could escape the root; the store only ever passes safe paths.                                                                                |
| [`parse_target`](#annals.target.parse_target)(spec)        | `host:/path` becomes an [`SshTarget`](#annals.target.SshTarget); anything else a [`LocalTarget`](#annals.target.LocalTarget). |
| [`ssh_opts`](#annals.target.ssh_opts)(\*[, share_dir]) | The ssh options: batch mode, and one connection shared by consecutive calls.                                                                                      |

### Classes

| [`LocalTarget`](#annals.target.LocalTarget)(root)          | A directory on this machine.                                                |
|-----------------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`SshTarget`](#annals.target.SshTarget)(host, root)      | `host:path` on another machine, via the system ssh and rsync in batch mode. |
| [`Target`](#annals.target.Target)(\*args, \*\*kwargs) | What the store needs from wherever the documents live.                      |

### annals.target.LIST_END *= ':end'*

without it the answer is not whole

* **Type:**
  the last line of a remote listing

### annals.target.LOCK_NOTE *= 'lock.json'*

the note a lock directory is created with (see [`Target.make_lock()`](#annals.target.Target.make_lock))

### annals.target.LOCK_TRIES *= 5*

how often a lock that is released as we ask for it is asked for again, in one call

### *class* annals.target.LocalTarget(root)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A directory on this machine.

[`read_metas()`](#annals.target.LocalTarget.read_metas) keeps each meta it parsed, keyed by its file’s inode, mtime, ctime
and size (every write replaces the file, so a new inode), and resolves the root once
per listing, not twice per file: listing a thousand documents costs a `stat` per
document and a `json.loads` of kept text, not a read. It hands back fresh objects, so
a caller may change what it gets.

#### describe()

The root folder, as text.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### exists(rel)

Whether anything exists at `rel`, a link to nothing too.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### file_sizes(rel, files)

The byte size of each of `files` under `rel` that is a regular file (symlinks are left out).

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

#### folders_in(rel, \*parents)

The folders directly under each folder below `rel` that matches one of `parents`, sorted.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### get_tree(rel, dst_dir)

Copy the folder at `rel` into `dst_dir`; a symlinked document is refused.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### is_older(rel, `*`, minutes)

Whether the file `rel` was last written more than `minutes` ago.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### list_dirs(rel)

The names of the folders directly under `rel`, sorted; empty if `rel` is not a folder.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### list_files(rel)

The names of the files directly under `rel`, sorted; empty if `rel` is not a folder.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### local_path(rel)

`rel` under the root, resolved; `None` if it escapes the root (a symlink).

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### make_lock(rel, note)

Create the folder `rel` holding the lock note in one rename; `OSError` if it already exists (only one taker wins).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### move(rel_src, rel_dst)

Rename `rel_src` to `rel_dst`; `FileExistsError` if the destination exists.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### put_new_tree(src_dir, rel, `*`, unless=())

Copy `src_dir` to `rel` under the root; `FileExistsError` when that is taken.

The folder is made, then the record’s file in it, as over ssh, for a writer that
comes that way at the same time (see [`SshTarget.put_new_tree()`](#annals.target.SshTarget.put_new_tree)).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### put_tree(src_dir, rel)

Copy `src_dir` to `rel` under the root, replacing what was there.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### read_bytes(rel)

The file at `rel` as it is; a symlink pointing out of the root is refused.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

#### read_metas(rel, `*`, pattern='\*/meta.json')

Every JSON file under `rel` matching `pattern`, parsed, skipping hidden and half-written ones and symlinks out of the root.

Every search lists every document, so this is on the path of each query: it walks
with string paths (no `pathlib` per file), resolves a path only when a symlink is
in it, and parses each kept text afresh (a fresh object, cheaper than a deep copy).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### read_text(rel)

The text of the file at `rel`; a symlink pointing out of the root is refused.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### remove_tree(rel)

Delete the folder at `rel` and everything in it.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### write_new_text(rel, text)

Write the file `rel` under the root, whole or not at all; `FileExistsError`
when it is there.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### write_text(rel, text)

Replace the file at `rel` with `text` via a uniquely named temporary file, so two writers never share one.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.target.MADE *= ':made'*

how the host answers a writer who wants a place for something new

### annals.target.RECORD *= 'meta.json'*

each document’s meta.json

* **Type:**
  what [`Target.read_metas()`](#annals.target.Target.read_metas) reads by default

### annals.target.RECORD_SEP *= '\\x1e'*

Separator between concatenated meta.json files when reading many at once over ssh.

### annals.target.SSH_SHARE_S *= 60*

the several calls of one command
(and the next command soon after) reuse it instead of paying a handshake each (~3 s to a far host)

* **Type:**
  how long the shared ssh connection outlives its last use

### *class* annals.target.SshTarget(host, root)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

`host:path` on another machine, via the system ssh and rsync in batch mode.

#### describe()

`host:root`, for messages.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### exists(rel)

Whether anything exists at `rel` on the host, a link to nothing too.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### file_sizes(rel, files)

The byte size of each of `files` under `rel` that is a regular file, in one remote call.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

#### folders_in(rel, \*parents)

The folders directly under each folder below `rel` on the host that matches one
of `parents` (written here, never taken from a name), sorted, in one remote call.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### get_tree(rel, dst_dir)

Copy the remote folder at `rel` into `dst_dir` with rsync, leaving symlinks out.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### is_older(rel, `*`, minutes)

Whether the file `rel` was last written more than `minutes` ago, by the host’s
own clock.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### list_dirs(rel)

The names of the folders directly under `rel` on the host (hidden ones too), sorted; empty if `rel` is not a folder.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### list_files(rel)

The names of the files directly under `rel` on the host, sorted; empty if `rel` is not a folder.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### local_path(rel)

`None`: nothing remote can be streamed from this machine’s disk.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### make_lock(rel, note)

Create the remote folder `rel` holding the lock note; `FileExistsError` if it is already held.

The shell makes the note’s file, which only one can, and that is whose the lock is:
`mkdir` alone may tell two at once that they made the folder (see
[`put_new_tree()`](#annals.target.SshTarget.put_new_tree)). For a moment the folder is there without its note.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### move(rel_src, rel_dst)

Rename `rel_src` to `rel_dst` on the host; fails if the destination exists.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### put_new_tree(src_dir, rel, `*`, unless=())

Copy `src_dir` to `rel` on the host with rsync; `FileExistsError` when that is taken.

`mkdir` alone does not say whose the place is: one of two at once may be told that
it made the folder though the other did (uutils’ `mkdir` up to 0.8). So the shell
makes the record’s file in it, empty, which only one can; the copy then fills it.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### put_tree(src_dir, rel)

Mirror `src_dir` to `rel` on the host with rsync (`--delete`: the remote folder ends up identical).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### read_bytes(rel)

The remote file at `rel` as it is, by way of base64.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

#### read_first(asked)

For each `(markers, sub)` of `asked`: the first marker file that exists picks
a folder, and the file of the same name under that folder plus `sub` is read, all
in one remote call. Each answer is `(which marker, text)`, or `None`.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

#### read_metas(rel, `*`, pattern='\*/meta.json')

Every JSON file under `rel` matching `pattern`, read in one remote call and parsed.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### read_text(rel)

The text of the remote file at `rel`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### remove_tree(rel)

Delete the remote folder at `rel` and everything in it.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### run(script, `*`, stdin=None)

Run a shell `script` on the target’s machine; its stdout, or `RuntimeError`
carrying its stderr.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### write_new_text(rel, text)

Write the file `rel` on the host, whole or not at all; `FileExistsError` when
it is there.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### write_text(rel, text)

Replace the remote file at `rel` with `text` through a temporary file and a rename.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.target.TAKEN *= ':taken'*

how the host answers a writer who wants a place for something new

### *class* annals.target.Target(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

What the store needs from wherever the documents live.

#### describe()

A short name for where the documents live, for messages (a path, or `host:path`).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### exists(rel)

Whether anything exists at `rel`.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### file_sizes(rel, files)

The byte size of each of `files` under `rel` that is a regular file.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]

#### folders_in(rel, \*parents)

The folders directly under each folder below `rel` that matches one of
`parents` (patterns as a shell reads them: `*` leaves out what starts with a
dot), by their path from `rel`, sorted. One that cannot be read is an error.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### get_tree(rel, dst_dir)

Copy the folder at `rel` into `dst_dir`.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### is_older(rel, `*`, minutes)

Whether the file `rel` was last written more than `minutes` ago, by the clock
of where it is; `False` when it is not there.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

#### list_dirs(rel)

The names of the folders directly under `rel`, sorted; empty if `rel` is not a folder.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### list_files(rel)

The names of the files directly under `rel`, sorted; empty if `rel` is not a folder.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

#### local_path(rel)

The file on this machine’s disk, when the documents are local (to stream it).

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### make_lock(rel, note)

Create directory `rel` holding `lock.json` (`note`) as one step; fail if
it exists. An atomic test-and-set: only one gets it, whoever asks at once.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### move(rel_src, rel_dst)

Rename; fails when the source is gone or the destination already exists.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### put_new_tree(src_dir, rel, `*`, unless=())

Copy the folder `src_dir` to `rel`, where nothing is yet. `FileExistsError`
when something is there, or at a path of `unless`, and only then: nothing changed.
Of several writers at once, one gets the place.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### put_tree(src_dir, rel)

Copy the folder `src_dir` to `rel`, replacing what was there.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### read_bytes(rel)

The file at `rel` as it is, text or not.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

#### read_metas(rel, `*`, pattern='\*/meta.json')

Every JSON file under `rel` matching `pattern`, read in one go (hidden ones skipped).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

#### read_text(rel)

The text of the file at `rel`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### remove_tree(rel)

Delete the folder at `rel` and everything in it.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### write_new_text(rel, text)

Write the file `rel`, which is not there yet: `FileExistsError` when it is, as
[`put_new_tree()`](#annals.target.Target.put_new_tree).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### write_text(rel, text)

Replace the file at `rel` with `text` in one step, so a reader never sees half of it.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.target.check_glob(pattern)

A glob safe to hand a remote shell unquoted: names, `*` and `/` only, no hidden part.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.target.check_rel(rel)

Refuse anything that could escape the root; the store only ever passes safe paths.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.target.parse_target(spec)

`host:/path` becomes an [`SshTarget`](#annals.target.SshTarget); anything else a [`LocalTarget`](#annals.target.LocalTarget).

* **Return type:**
  [`Target`](#annals.target.Target)

### annals.target.ssh_opts(`*`, share_dir=None)

The ssh options: batch mode, and one connection shared by consecutive calls.

The shared connection’s socket lives in `share_dir` (default `~/.ssh`); without that
directory every call opens its own connection, as plain `ssh` would.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`...`](https://docs.python.org/3/builtins/constants.html#Ellipsis)]
