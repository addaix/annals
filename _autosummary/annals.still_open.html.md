# annals.still_open

What another annals, or a room, shows and is withdrawn or closed here (`annals still-open`).

Pages are copied, then binned, deleted or made private where they came from, and the copy may
still be there. [`still_open()`](#annals.still_open.still_open) finds those: it takes what the other place serves from the
folders that are there, each earlier version too, and asks this annals about each, by the
rules a copy and a share go by ([`annals.records.closing_tags()`](annals.records.html.md#annals.records.closing_tags),
[`annals.store.withdrawn_from()`](annals.store.html.md#annals.store.withdrawn_from)). Ids and states, no titles. It changes nothing.

### Functions

| [`still_open`](#annals.still_open.still_open)(src, dst, \*, room)   | The pages of `dst` that its readers can open and that are withdrawn or closed in `src`: `{"room", "looked_at", "pages": [{"id", "why"}], "only_there": [id]}`.   |
|-----------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------|

### annals.still_open.still_open(src, dst, `*`, room)

The pages of `dst` that its readers can open and that are withdrawn or closed in
`src`: `{"room", "looked_at", "pages": [{"id", "why"}], "only_there": [id]}`.

`room`: whether `dst` shows what it holds whatever its tags. `only_there` are open
there and unknown here: published there, or copied by an earlier version of annals and
deleted here since. Pass stores that do not settle, and nothing is written.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`Any`](https://docs.python.org/3/library/typing.html#typing.Any)]
