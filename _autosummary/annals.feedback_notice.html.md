# annals.feedback_notice

A notice to the owner when readers comment through a feedback link.

A feedback share ([`annals.feedback`](annals.feedback.html.md#module-annals.feedback)) lets its readers comment; the owner sees the count
on the Shares page and the comments with `annals feedback <id>`. [`check()`](#annals.feedback_notice.check) adds the
push: for each live feedback share it reads the comments ([`annals.feedback_comments.comments_of()`](annals.feedback_comments.html.md#annals.feedback_comments.comments_of)),
compares them with the ones already told, and sends one notice when there are new ones, at
most one per share per `min_interval_s` (an hour). Comments that arrive within the hour are
told in the next notice, so none is lost, and a reader writing ten comments in a row makes
one notice. Comments are told by identity, not by count: a comment deleted while another is
written still leaves the new one to tell.

What was told lives beside the share records, in `feedback-seen.json` under the data root
([`SeenComments`](#annals.feedback_notice.SeenComments), one entry per share token, comments kept as short hashes), so a
restart neither repeats a notice nor loses one. A share made before notices began here is
counted from what it has the first time it is checked; one made after starts from nothing,
so a comment made in the minutes before the first check is still told.

`notify` is the seam: any `(key, title, message, url) -> id | None` that raises when it
could not deliver (nothing is then recorded, and the next check tries again). `key` is
stable per share (a hash, never its token), so a channel that can update a notice in place
does. When it answers the notice’s id and has a `retract(id)` (as [`notices_notifier()`](#annals.feedback_notice.notices_notifier)
does), a share’s previous notice is withdrawn once the next one is out, so one notice per
share stays: a channel that keeps items (a reminders list, a calendar) and the `notices`
ledger do not fill up with spent counts.
[`notices_notifier()`](#annals.feedback_notice.notices_notifier) sends through the [notices](https://github.com/thorwhalen/notices)
package (its channels, routing and secrets: an ntfy topic, macOS, …). A notice says how many
comments and where to read them (the owner’s Shares page, behind the login), never a title,
a comment or a link token.

[`notice_in_background()`](#annals.feedback_notice.notice_in_background) runs the check on a timer in the server process;
`annals.api.mk_api()` starts it when `ANNALS_NOTIFY=notices` (`ANNALS_NOTIFY_EVERY`:
seconds between checks).

```pycon
>>> import tempfile, pathlib
>>> class Shares:
...     def list(self): return [{"token": "t1", "feedback": {}, "created": "2026-01-02T00:00:00+00:00"}]
>>> ids = []
>>> extra = lambda i: {"type": "extra", "at": "2026-01-02", "extra": {"id": i, "comment": "hm", "at": "2026-01-02"}}
>>> source = lambda url: [{"reader": "r", "events": [extra(i) for i in ids]}]
>>> sent = []
>>> seen = SeenComments(pathlib.Path(tempfile.mkdtemp()) / "feedback-seen.json", since="2026-01-01T00:00:00+00:00")
>>> go = lambda now: [n["new"] for n in check(Shares(), share_base="https://x/shared", seen=seen,
...     source=source, notify=lambda *a: sent.append(a), now=now)]
>>> go("2026-01-02T00:00:00+00:00"), sent
([], [])
>>> ids[:] = ["a", "b"]; go("2026-01-02T00:05:00+00:00"), sent[-1][2]
([2], '2 new comments on a feedback share')
>>> ids[:] = ["a", "c"]; go("2026-01-02T00:10:00+00:00")   # b deleted, c new: told after the hour
[]
>>> go("2026-01-02T01:06:00+00:00")
[1]
```

### Module Attributes

| [`ENV_NOTIFY`](#annals.feedback_notice.ENV_NOTIFY)           | the server tells the owner of new feedback comments through that package   |
|-----------------------------------------------------------------------|----------------------------------------------------------------------------|
| [`ENV_NOTIFY_EVERY`](#annals.feedback_notice.ENV_NOTIFY_EVERY)     | seconds between two checks of the feedback shares in the server process    |
| [`CHECK_EVERY_BOUNDS_S`](#annals.feedback_notice.CHECK_EVERY_BOUNDS_S) | a check a minute at most, a day at least                                   |
| [`DFLT_MIN_INTERVAL_S`](#annals.feedback_notice.DFLT_MIN_INTERVAL_S)  | at most one notice per share in this many seconds                          |
| [`SEEN_FILE`](#annals.feedback_notice.SEEN_FILE)            | the file, under the data root, that keeps what was told                    |

### Functions

| [`check`](#annals.feedback_notice.check)(shares, \*, share_base, seen, notify[, ...])   | Tell the owner of new comments on live feedback shares; answers the notices sent.                                                                                         |
|-------------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`check_every_from_env`](#annals.feedback_notice.check_every_from_env)()                               | `ANNALS_NOTIFY_EVERY` seconds, within [`CHECK_EVERY_BOUNDS_S`](#annals.feedback_notice.CHECK_EVERY_BOUNDS_S), else `DFLT_CHECK_EVERY_S`.                                   |
| [`notice_in_background`](#annals.feedback_notice.notice_in_background)(run, \*[, every_s])             | Call `run` now and then every `every_s` seconds on a daemon thread, until the returned event is set.                                                                      |
| [`notices_notifier`](#annals.feedback_notice.notices_notifier)(\*[, send, retract, clock])         | A notifier that sends through the `notices` package (`pip install notices`): its routing picks the channels (an ntfy topic, a macOS banner, ...) and holds their secrets. |
| [`notifier_from_env`](#annals.feedback_notice.notifier_from_env)()                                  | The notifier `ANNALS_NOTIFY` names (`notices`), or `None` when it is not set.                                                                                             |
| [`seen_at`](#annals.feedback_notice.seen_at)(root)                                        | What was told, for the data root `root`.                                                                                                                                  |

### Classes

| [`SeenComments`](#annals.feedback_notice.SeenComments)(path, \*[, since])   | `{token: {"told": [comment hash, ...], "noticed": iso | None, "notice": id}}` (the last notice's id, when the notifier gave one), plus `_since`: `{"at": iso}`, when notices began here (shares made after it start from nothing).   |
|------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|

### annals.feedback_notice.CHECK_EVERY_BOUNDS_S *= (30.0, 86400.0)*

a check a minute at most, a day at least

* **Type:**
  the bounds of `ANNALS_NOTIFY_EVERY`

### annals.feedback_notice.DFLT_MIN_INTERVAL_S *= 3600*

at most one notice per share in this many seconds

### annals.feedback_notice.ENV_NOTIFY *= 'ANNALS_NOTIFY'*

the server tells the owner of new feedback comments through that package

* **Type:**
  `notices`

### annals.feedback_notice.ENV_NOTIFY_EVERY *= 'ANNALS_NOTIFY_EVERY'*

seconds between two checks of the feedback shares in the server process

### annals.feedback_notice.SEEN_FILE *= 'feedback-seen.json'*

the file, under the data root, that keeps what was told

### *class* annals.feedback_notice.SeenComments(path, `*`, since=None)

Bases: [`JsonFileStore`](annals.jsonstore.html.md#annals.jsonstore.JsonFileStore)

`{token: {"told": [comment hash, ...], "noticed": iso | None, "notice": id}}` (the
last notice’s id, when the notifier gave one), plus `_since`:
`{"at": iso}`, when notices began here (shares made after it start from nothing).

`_since` is written the first time the file is made (`since` given, else now). What
was told but could not be written (a full disk) is kept in memory too, so a notice is
not sent again at every check.

#### *property* since *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

When notices began here (an ISO time).

#### valid(value)

An entry is the hashes told with the time of the last notice, or the `_since` stamp.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.feedback_notice.check(shares, `*`, share_base, seen, notify, source=None, click=None, now=None, min_interval_s=3600, retract=None)

Tell the owner of new comments on live feedback shares; answers the notices sent.

Each notice is `{"token", "new", "comments"}`. A share whose comments cannot be read
here is skipped, with one log line per reason and check (the link token left out); a
notice that `notify` could not deliver is logged and tried again at the next check.
`click` is where the notice leads (the owner’s Shares page). `retract` (default:
`notify`’s own `retract`, if it has one) withdraws a share’s previous notice once
the next one is out; a failure there is logged, never raised. A notice sent but not
recorded (a full disk) still withdraws the one before; should this process then stop
before the record is written, that newer notice is not withdrawn later: one stays.

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]]

### annals.feedback_notice.check_every_from_env()

`ANNALS_NOTIFY_EVERY` seconds, within [`CHECK_EVERY_BOUNDS_S`](#annals.feedback_notice.CHECK_EVERY_BOUNDS_S), else
`DFLT_CHECK_EVERY_S`.

* **Return type:**
  [`float`](https://docs.python.org/3/builtins/functions.html#float)

### annals.feedback_notice.notice_in_background(run, `*`, every_s=300)

Call `run` now and then every `every_s` seconds on a daemon thread, until the
returned event is set. A failure is logged, never raised.

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Thread`](https://docs.python.org/3/library/threading.html#threading.Thread), [`Event`](https://docs.python.org/3/library/threading.html#threading.Event)]

### annals.feedback_notice.notices_notifier(`*`, send=None, retract=None, clock=None)

A notifier that sends through the `notices` package (`pip install notices`): its
routing picks the channels (an ntfy topic, a macOS banner, …) and holds their secrets.
It keeps its record of what it sent under the server user’s home and reads its channel
settings (`NTFY_TOPIC`, …) from the server’s environment.

Each notice is a new one (its id carries the time): `notices` treats a notice it has
already sent, same id and same text, as delivered, and “1 new comment” is often said
twice. The notifier answers the notice’s id, and its `retract(id)` withdraws one
(`notices.retract`): [`check()`](#annals.feedback_notice.check) withdraws a share’s previous notice so. Raises
`ImportError` when the package is not installed, and the returned notifier raises
`RuntimeError` when no channel took the notice. `send` and `retract` replace
`notices.send` and `notices.retract`, `clock` the current time (tests).

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)]

### annals.feedback_notice.notifier_from_env()

The notifier `ANNALS_NOTIFY` names (`notices`), or `None` when it is not set.
Raises `ValueError` for another value and `ImportError` when its package is missing.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)], [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.feedback_notice.seen_at(root)

What was told, for the data root `root`.

* **Return type:**
  [`SeenComments`](#annals.feedback_notice.SeenComments)
