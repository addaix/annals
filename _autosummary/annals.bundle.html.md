# annals.bundle

One html file from a built web app, so it renders in the page’s sandbox.

A published html page is shown in a sandboxed frame (`annals.api.RAW_SANDBOX_CSP`): a
module script and a fetch of a sibling file are refused there, so the folder a bundler
(Vite, Rollup, esbuild) writes loads blank. What works is one html file with its styles
inline and its script inline as a *classic* script placed after the root element.
[`bundle_html()`](#annals.bundle.bundle_html) makes that file from a built folder, and [`check_in_sandbox()`](#annals.bundle.check_in_sandbox) loads
the result under the same sandbox policy and reports what the browser complained about, so
a page that would render blank is caught before the link is sent.

```pycon
>>> import tempfile, pathlib
>>> d = pathlib.Path(tempfile.mkdtemp())
>>> _ = (d / "app.js").write_text("document.title = 'hi'")
>>> _ = (d / "app.css").write_text("body { margin: 0 }")
>>> _ = (d / "index.html").write_text(
...     '<html><head><link rel="stylesheet" href="app.css"><link rel="icon" href="x.ico">'
...     '<script defer src="app.js"></script></head><body><div id="root"></div></body></html>')
>>> out = bundle_html(d).html
>>> "<style>body { margin: 0 }</style>" in out and 'src="app.js"' not in out and "icon" not in out
True
>>> out.index('id="root"') < out.index("document.title")
True
```

### Module Attributes

| [`DFLT_ENTRY`](#annals.bundle.DFLT_ENTRY)    | the entry file of a built folder                        |
|----------------------------------------------------------------|---------------------------------------------------------|
| [`DFLT_SETTLE_S`](#annals.bundle.DFLT_SETTLE_S) | seconds the page gets to run before the console is read |

### Functions

| [`bundle_html`](#annals.bundle.bundle_html)(folder, \*[, entry])       | The built `folder`'s `entry` page as ONE html file.                                                                                                             |
|-----------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`check_in_sandbox`](#annals.bundle.check_in_sandbox)(html, \*[, settle_s]) | Load `html` as annals serves a raw page (the sandbox policy) and return the browser's console errors and uncaught exceptions; an empty list means it ran clean. |

### Classes

| [`Bundle`](#annals.bundle.Bundle)(html[, warnings])   | The one file, and what a person should know about it.   |
|-----------------------------------------------------------------------------|---------------------------------------------------------|

### Exceptions

| [`BundleError`](#annals.bundle.BundleError)   | The folder cannot be made into one sandbox-safe page; the message says why and what to do.   |
|----------------------------------------------------------------|----------------------------------------------------------------------------------------------|

### *class* annals.bundle.Bundle(html, warnings=list())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

The one file, and what a person should know about it.

### *exception* annals.bundle.BundleError

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

The folder cannot be made into one sandbox-safe page; the message says why and what to do.

### annals.bundle.DFLT_ENTRY *= 'index.html'*

the entry file of a built folder

### annals.bundle.DFLT_SETTLE_S *= 1.5*

seconds the page gets to run before the console is read

### annals.bundle.bundle_html(folder, `*`, entry='index.html')

The built `folder`’s `entry` page as ONE html file.

Local stylesheets become `<style>`; a local classic script becomes an inline one where it
stood (the order of the scripts is kept), a `type=module` or `defer` one an inline
classic script at the end of `<body>` (after the root element, as it would have run),
with `</script` escaped in any case; comments are left alone; icon links and any `Content-Security-Policy` meta (it would
refuse the inline script) are dropped. A script or stylesheet at an `http(s)` address
stays as it is. A script that is an ES module with imports or exports is refused: build
it as an IIFE (`format: 'iife'`). `warnings` list what the page may still miss (a
stylesheet that points at a sibling file).

* **Return type:**
  [`Bundle`](#annals.bundle.Bundle)

### annals.bundle.check_in_sandbox(html, `*`, settle_s=1.5)

Load `html` as annals serves a raw page (the sandbox policy) and return the browser’s
console errors and uncaught exceptions; an empty list means it ran clean.

Needs Playwright and a browser (the `pdf` extra of annals, then `playwright install
chromium`); a missing one is a [`annals.requirements.MissingDependency`](annals.requirements.html.md#annals.requirements.MissingDependency).

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
