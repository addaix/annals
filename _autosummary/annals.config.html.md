# annals.config

Settings: where documents are published and what link to print.

Two values matter to a publisher:

* `target`: where the documents go. A directory (`~/.local/share/annals`) or an ssh
  destination (`tw:/root/.local/share/annals`). This is the data root the annals server
  reads, locally or on another machine.
* `base_url`: the public root of the annals app, so a publish can print the link the owner
  opens (`https://apps.example.com/annals`).
* `share_base_url`: where the public share server answers, so `annals share` prints the
  link a recipient opens (`<share_base_url>/<token>/`). It defaults to
  `<base_url>/shared`, which is where `annals serve` mounts it; a platform that runs the
  share server as its own public app sets it (`ANNALS_SHARE_BASE_URL` or the config file).
* `api_url`: where an agent holding a read token reads the API, the one place the token is
  sent (`annals token new` prints it as `ANNALS_API`). Never guessed: `annals serve` puts
  the API at `<base_url>/api`, a platform may serve a tokens-only API as an app of its own
  (`annals.api.mk_token_api`); set it with `annals configure --api-url`.

Resolution order, highest first: explicit keyword arguments, environment variables
(`ANNALS_TARGET`, `ANNALS_BASE_URL`), the config file (`$ANNALS_CONFIG` or
`$XDG_CONFIG_HOME/annals/config.toml`, default `~/.config/annals/config.toml`), then the
local defaults (publish into the local data dir, link to a local `annals serve`).

Named targets (`--to NAME`): a second place to publish, opted into per command. The config
file holds them as `[targets.NAME]` tables with the same two keys; `annals configure --to
NAME --target ... --base-url ...` writes one. `to` picks it over the environment and the
file’s default, and explicit `target`/`base_url` arguments still win over `to`.

A third, `outbox`, is true for a target another machine pulls and empties (the server
fetches documents from it rather than being written to): a replacement published there
travels as it is and is applied where it lands (see [`annals.store`](annals.store.html.md#module-annals.store)). `ANNALS_OUTBOX`
overrides it.

A fourth, `room`, is true for a target an outside audience reads (a client’s room, served
with `mk_api(room=True)`): `publish` and `copy` to it write no provenance (the
publisher’s host, cwd, session and `--meta` keys), so it never reaches that disk.

A link names its own place. [`link_target()`](#annals.config.link_target) reads the instance out of a document’s or
group’s link by matching it against every configured `base_url` (the default’s and each
named target’s), so `annals aggregate <link>` reads the right annals without `--to`. The
config file stays the one list of the annals this machine can read. [`link_target()`](#annals.config.link_target)
itself refuses a link to any other host; the read commands then fall back to the default
annals (ids are unique across annals, so that read finds the document or says there is none).

The server side has two knobs of its own. `ANNALS_DATA_DIR` is the directory the API
reads. It defaults to `~/.local/share/annals`, which is also the default publish target,
so with no configuration at all `annals publish` and `annals serve` meet in the same
place. `ANNALS_SOURCES` names extra folders the page lists beside the published documents,
read in place (`ledgers=~/.local/share/crowsnest/ledger`; several, comma-separated).

### Module Attributes

| [`ENV_SHARE_BASE_URL`](#annals.config.ENV_SHARE_BASE_URL)   | where the public share server answers (a share link is `<this>/<token>/`)   |
|-----------------------------------------------------------------------|-----------------------------------------------------------------------------|
| [`ENV_SOURCES`](#annals.config.ENV_SOURCES)          | "name=path, name2=path2"                                                    |

### Functions

| [`default_config_path`](#annals.config.default_config_path)()                          | `$ANNALS_CONFIG`, else `$XDG_CONFIG_HOME/annals/config.toml`.                                                                                                                                                     |
|-------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`default_data_dir`](#annals.config.default_data_dir)()                             | The local data root: `$ANNALS_DATA_DIR` or `~/.local/share/annals`.                                                                                                                                               |
| [`is_safe_href`](#annals.config.is_safe_href)(href)                             | Whether a page link's address may be shown: an `http(s)` URL a browser can parse, or a path on this host.                                                                                                         |
| [`link_target`](#annals.config.link_target)(ref, \*[, config_path])            | The configured place a document's or group's link lives in: `None` (the default) or a target's name.                                                                                                              |
| [`load_settings`](#annals.config.load_settings)(\*[, target, base_url, to, ...]) | Resolve settings: arguments, then `to`, env, the config file, then local defaults.                                                                                                                                |
| [`named_targets`](#annals.config.named_targets)(\*[, config_path])               | The `[targets.NAME]` tables of the config file: name -> {target, base_url}.                                                                                                                                       |
| [`page_links`](#annals.config.page_links)(\*[, config_path])                  | The links the page shows to the owner's other pages: the config file's `[links]` table of `label = address` pairs, in file order, as `{"label", "href"}`.                                                         |
| [`room_targets`](#annals.config.room_targets)(\*[, config_path])                | Where the rooms of the config file are, named or its default.                                                                                                                                                     |
| [`safe_page_links`](#annals.config.safe_page_links)(links)                         | The `{"label", "href"}` rows of `links` whose address [`is_safe_href()`](#annals.config.is_safe_href), with the text trimmed: the one filter every way of giving the page its links goes through. |
| [`write_config`](#annals.config.write_config)(settings, \*[, to, config_path])  | Write the config file (string keys only; no TOML writer dependency needed).                                                                                                                                       |

### Classes

| [`Settings`](#annals.config.Settings)(target, base_url[, configured, ...])   | Where to publish and what link to print.   |
|--------------------------------------------------------------------------------------------------|--------------------------------------------|

### annals.config.ENV_SHARE_BASE_URL *= 'ANNALS_SHARE_BASE_URL'*

where the public share server answers (a share link is `<this>/<token>/`)

### annals.config.ENV_SOURCES *= 'ANNALS_SOURCES'*

“name=path, name2=path2”

* **Type:**
  extra folders the page lists beside the published documents

### *class* annals.config.Settings(target, base_url, configured=True, outbox=False, share_base_url='', room=False, api_url='')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Where to publish and what link to print. See the module docstring for precedence.

#### api_url *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= ''*

not set

* **Type:**
  where a read token’s holder reads the API (the token is sent nowhere else); empty

#### as_dict()

Plain dict, for the CLI and MCP surfaces.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

#### configured *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= True*

publishing then lands
in the local data dir and the link points at a local server, which is rarely meant

* **Type:**
  False when nothing (argument, env, config file) named a target

#### outbox *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= False*

the target is pulled and emptied by another machine; replacements apply there

#### room *: [bool](https://docs.python.org/3/builtins/functions.html#bool)* *= False*

what is written to it carries no provenance

* **Type:**
  an outside audience reads this target

#### share_base_url *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)* *= ''*

where share links point (`<this>/<token>/`); `<base_url>/shared` by default

### annals.config.default_config_path()

`$ANNALS_CONFIG`, else `$XDG_CONFIG_HOME/annals/config.toml`.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### annals.config.default_data_dir()

The local data root: `$ANNALS_DATA_DIR` or `~/.local/share/annals`.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)

### annals.config.is_safe_href(href)

Whether a page link’s address may be shown: an `http(s)` URL a browser can parse, or a
path on this host. Refused: any other scheme (`javascript:`), `//host`, a backslash
anywhere (browsers read `\` as `/`, so `/\host` leaves the site), a port out of
range, an unclosed `[`, an escape in the host.

```pycon
>>> [is_safe_href(x) for x in ("/a/", "https://x.org/p", "/\evil.org", "//evil.org", "javascript:alert(1)", "https://localhost:99999/", "https://[")]
[True, True, False, False, False, False, False]
```

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.config.link_target(ref, `*`, config_path=None)

The configured place a document’s or group’s link lives in: `None` (the default) or a target’s name.

`ref` that is not an http(s) link (a bare id) names no place, so the answer is
`None`: read the default. A link is matched against the default `base_url` and
every `[targets.NAME]` one; the longest matching `base_url` wins, and among equals
a readable target beats an outbox (an outbox is written to, never read). Hosts and
paths are compared as a browser reaches them (`_url_key()`). A link that matches
none raises `ValueError` naming the places this machine knows.

```pycon
>>> import tempfile, pathlib
>>> cfg = pathlib.Path(tempfile.mkdtemp()) / "config.toml"
>>> _ = cfg.write_text('''[annals]
... target = "/srv/annals"
... base_url = "https://apps.example.com/annals"
... [targets.team]
... target = "team:/var/lib/annals"
... base_url = "https://annals.team.example.org/annals"
... ''')
>>> link_target("https://annals.team.example.org/annals/d/20261119-075018-a-4a58", config_path=cfg)
'team'
>>> link_target("https://APPS.example.com/annals/g/20261119-075018-b?f=x", config_path=cfg) is None
True
>>> link_target("20261119-075018-a-4a58", config_path=cfg) is None
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.config.load_settings(`*`, target=None, base_url=None, to=None, outbox=None, share_base_url=None, room=None, api_url=None, config_path=None)

Resolve settings: arguments, then `to`, env, the config file, then local defaults.

`to` names a `[targets.NAME]` table of the config file; it replaces the environment
and the file’s default target for this call (explicit arguments still win).

* **Return type:**
  [`Settings`](#annals.config.Settings)

### annals.config.named_targets(`*`, config_path=None)

The `[targets.NAME]` tables of the config file: name -> {target, base_url}.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.config.page_links(`*`, config_path=None)

The links the page shows to the owner’s other pages: the config file’s `[links]`
table of `label = address` pairs, in file order, as `{"label", "href"}`.

An address is an `http(s)` URL or a path on this host (`/crowsnest/`); anything else
(`javascript:`, a scheme-less `//host`, an empty one) is left out, so a link never
runs code. No table, no links.

```pycon
>>> import tempfile, pathlib
>>> p = pathlib.Path(tempfile.mkdtemp()) / "c.toml"
>>> _ = p.write_text('[links]\nTasks = "/tasks/"\nBad = "javascript:alert(1)"\n')
>>> page_links(config_path=p)
[{'label': 'Tasks', 'href': '/tasks/'}]
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.config.room_targets(`*`, config_path=None)

Where the rooms of the config file are, named or its default.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### annals.config.safe_page_links(links)

The `{"label", "href"}` rows of `links` whose address [`is_safe_href()`](#annals.config.is_safe_href), with
the text trimmed: the one filter every way of giving the page its links goes through.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

### annals.config.write_config(settings, `*`, to=None, config_path=None)

Write the config file (string keys only; no TOML writer dependency needed).

With `to`, `settings` is saved as the named target `[targets.<to>]` and the
default section is left as it was; without it the default section is replaced. Either
way the other tables are kept.

* **Return type:**
  [`Path`](https://docs.python.org/3/library/pathlib.html#pathlib.Path)
