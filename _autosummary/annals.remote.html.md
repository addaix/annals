# annals.remote

Read a document or a group by its link over HTTPS, with a read token: for an agent that cannot reach the store.

A cloud session, a phone-only session or a chat has no ssh to the server and no annals config.
Given a read token for one group (`annals token new <group> --name <who>`, made where the
store is, which also prints the API address the token is for), it can still read that group
by link:

```default
export ANNALS_TOKEN=annt_...                          # never on the command line
export ANNALS_API=https://apps.example.com/api/annals # the one place the token is sent
annals show https://apps.example.com/annals/g/<group-id>
annals aggregate https://apps.example.com/annals/g/<group-id> > group.md
```

[`annals.tools.show()`](annals.tools.html.md#annals.tools.show) and [`annals.tools.aggregate()`](annals.tools.html.md#annals.tools.aggregate) come here for a link on the
API’s host that this machine has no annals configured for. Everything is read through the
server’s own routes (`/docs/<id>`, `/groups/<id>`, `/aggregate`, `/raw`), so what a
token may read is decided there, once, and nothing here can widen it.

The token goes to one place only: requests under `ANNALS_API`, and nowhere else. A link
only says which document or group to read; it is never where the token is sent, so a link
a document contains, or one to another app on the same host, cannot draw the token away.
It is sent over `https` only (`http` to this machine, for tests), and a redirect is never
followed, since following one would carry the token to wherever it points.

A 401 is read as “the token was refused” only when annals says so; a host’s own login
answering first (it does not let read tokens through to annals) is said as that.

```pycon
>>> parse_link("https://apps.example.com/annals/g/20261119-075018-b?x=1")
('https://apps.example.com:443', '/annals', 'group', '20261119-075018-b')
>>> parse_link("https://h.example/x/g/evil/annals/d/20261119-075018-a-4a58")
('https://h.example:443', '/x/g/evil/annals', 'doc', '20261119-075018-a-4a58')
```

### Module Attributes

| [`ENV_TOKEN`](#annals.remote.ENV_TOKEN)      | the read token, from the environment only                                                              |
|-----------------------------------------------------------------|--------------------------------------------------------------------------------------------------------|
| [`ENV_API`](#annals.remote.ENV_API)        | the API's address, the one place the token is sent (`annals token new` prints it)                      |
| [`TOKEN_REFUSED`](#annals.remote.TOKEN_REFUSED)  | what annals answers (with a 401) to a token it does not know (`annals.api.TOKEN_REFUSED`)              |
| [`DFLT_TIMEOUT_S`](#annals.remote.DFLT_TIMEOUT_S) | seconds a request may take; an aggregate of a large group is made on the server                        |
| [`MAX_BYTES`](#annals.remote.MAX_BYTES)      | the most bytes one answer may bring (a group's PDF is the largest thing read)                          |
| [`SKIPPED_HEADER`](#annals.remote.SKIPPED_HEADER) | what the server lists in this header was left out of an aggregate, with why                            |
| [`LOOPBACK`](#annals.remote.LOOPBACK)       | this machine only                                                                                      |
| [`Get`](#annals.remote.Get)            | `(url, headers, timeout) -> (status, body bytes, response headers)`; raises `OSError` when unreachable |

### Functions

| [`aggregate`](#annals.remote.aggregate)(reader, link, \*[, format, output, ...])   | [`annals.tools.aggregate()`](annals.tools.html.md#annals.tools.aggregate) over HTTPS: the server makes the file, this saves or returns it.   |
|-------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`is_link`](#annals.remote.is_link)(ref)                                         | Whether `ref` is an http(s) link (not a bare id).                                                                                                                   |
| [`origin_of`](#annals.remote.origin_of)(url)                                       | `scheme://host:port` of `url` as a browser compares origins (no userinfo, the default port named).                                                                  |
| [`parse_link`](#annals.remote.parse_link)(link)                                     | `(origin, base path, "doc" | "group", id)` of a document's or group's page link.                                                                                    |
| [`reader_for`](#annals.remote.reader_for)(link, \*[, environ, get])                 | A reader for `link` when a read token is set and `link` is on its API's host; else `None`.                                                                          |
| [`show`](#annals.remote.show)(reader, link, \*[, file, output])               | [`annals.tools.show()`](annals.tools.html.md#annals.tools.show) over HTTPS: the document or group, or one file saved to `output`.            |
| [`token_from_env`](#annals.remote.token_from_env)([environ])                            | The read token in `ANNALS_TOKEN`, or `None`.                                                                                                                        |

### Classes

| [`RemoteReader`](#annals.remote.RemoteReader)(api, token, \*[, get])   | Reads one annals over HTTPS as a read token allows (`GET` only).   |
|----------------------------------------------------------------------------------------|--------------------------------------------------------------------|

### annals.remote.DFLT_TIMEOUT_S *= 120*

seconds a request may take; an aggregate of a large group is made on the server

### annals.remote.ENV_API *= 'ANNALS_API'*

the API’s address, the one place the token is sent (`annals token new` prints it)

### annals.remote.ENV_TOKEN *= 'ANNALS_TOKEN'*

the read token, from the environment only

### annals.remote.Get

`(url, headers, timeout) -> (status, body bytes, response headers)`; raises `OSError` when unreachable

alias of [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`float`](https://docs.python.org/3/builtins/functions.html#float)], [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`int`](https://docs.python.org/3/builtins/functions.html#int), [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes), [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]]

### annals.remote.LOOPBACK *= frozenset({'127.0.0.1', '::1', 'localhost'})*

this machine only

* **Type:**
  hosts a token may be sent to over plain http

### annals.remote.MAX_BYTES *= 209715200*

the most bytes one answer may bring (a group’s PDF is the largest thing read)

### *class* annals.remote.RemoteReader(api, token, \*, get=<function \_urllib_get>)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Reads one annals over HTTPS as a read token allows (`GET` only).

#### aggregate(kind, ident, `*`, format='md', demote=1)

A group’s (or one document’s) files as one file, made by the server; and what it left out.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes), [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

#### fetch(path, params=())

The body and headers of `GET <api><path>`; a refusal raises with what it means.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes), [`Mapping`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Mapping)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]]

#### file(ident, rel)

One file of a document, as it was published.

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)

#### json(path, params=())

`GET <api><path>` as JSON; an answer that is not JSON says so.

* **Return type:**
  [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)

#### show(kind, ident)

A document’s meta (its groups, links) or a group with its documents, as the server gives them.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.remote.SKIPPED_HEADER *= 'X-Annals-Skipped'*

what the server lists in this header was left out of an aggregate, with why

### annals.remote.TOKEN_REFUSED *= 'invalid or expired token'*

what annals answers (with a 401) to a token it does not know (`annals.api.TOKEN_REFUSED`)

### annals.remote.aggregate(reader, link, `*`, format='md', output=None, demote=1, warn=None)

[`annals.tools.aggregate()`](annals.tools.html.md#annals.tools.aggregate) over HTTPS: the server makes the file, this saves or returns it.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.remote.is_link(ref)

Whether `ref` is an http(s) link (not a bare id).

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.remote.origin_of(url)

`scheme://host:port` of `url` as a browser compares origins (no userinfo, the default port named).

```pycon
>>> origin_of("https://u@Apps.Example.com/annals") == origin_of("https://apps.example.com:443/x")
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.remote.parse_link(link)

`(origin, base path, "doc" | "group", id)` of a document’s or group’s page link.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]

### annals.remote.reader_for(link, \*, environ=None, get=<function \_urllib_get>)

A reader for `link` when a read token is set and `link` is on its API’s host; else `None`.

With a token but no `ANNALS_API`, nothing is sent and the answer says how to name it.

* **Return type:**
  [`RemoteReader`](#annals.remote.RemoteReader) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.remote.show(reader, link, `*`, file=None, output=None)

[`annals.tools.show()`](annals.tools.html.md#annals.tools.show) over HTTPS: the document or group, or one file saved to `output`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]

### annals.remote.token_from_env(environ=None)

The read token in `ANNALS_TOKEN`, or `None`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
