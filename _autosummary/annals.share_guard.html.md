# annals.share_guard

An answer of the share server goes out only for the version of a document that was checked.

A request asks whether a document may be read, then reads it, and a new version may take its
place in between. [`AsChecked`](#annals.share_guard.AsChecked) holds the first bytes of every answer until the document
is seen to be the one the question was about, and asks everything again when it is not, so
no route has to think of it. A route says what it asked about with [`checked()`](#annals.share_guard.checked).

### Module Attributes

| [`TRIES`](#annals.share_guard.TRIES)   | how many times a request is asked again before it is told to come back   |
|----------------------------------------------------------|--------------------------------------------------------------------------|

### Functions

| [`checked`](#annals.share_guard.checked)(scope, ids, state)   | Record that this request's answer rests on `ids` being in `state`.   |
|-------------------------------------------------------------------------------|----------------------------------------------------------------------|

### Classes

| [`AsChecked`](#annals.share_guard.AsChecked)(app, \*, state_of)   | ASGI middleware: see the module.   |
|---------------------------------------------------------------------------------|------------------------------------|

### *class* annals.share_guard.AsChecked(app, `*`, state_of)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

ASGI middleware: see the module. `state_of(ids)` is the state of documents now.

### annals.share_guard.TRIES *= 4*

how many times a request is asked again before it is told to come back

### annals.share_guard.checked(scope, ids, state)

Record that this request’s answer rests on `ids` being in `state`.

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)
