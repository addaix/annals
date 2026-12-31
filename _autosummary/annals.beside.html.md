# annals.beside

The files an html page loads from beside it, which Chrome refuses behind a login (#267).

A published html page runs in a sandboxed frame with an origin of its own. Chromium sends no
`SameSite` login cookie with what such a frame asks for, so an annals behind a login answers
401 to the page’s own script, style, image or sound: the page is empty or silent in Chrome and
on Android. WebKit (every browser on an iPhone) sends the cookie, so the same page looks right
there. [`beside_warning()`](#annals.beside.beside_warning) says so when the page is published; it never refuses one.

It reads the tags of the page only: a file that a script asks for later is not seen.

### Module Attributes

| [`MAX_NAMED`](#annals.beside.MAX_NAMED)   | how many names a warning gives   |
|--------------------------------------------------------------|----------------------------------|

### Functions

| [`beside_warning`](#annals.beside.beside_warning)(html, files, \*[, page])   | What Chrome will refuse of a page behind a login, in one line, or `None`.         |
|--------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------|
| [`files_beside`](#annals.beside.files_beside)(html, files, \*[, page])     | Which of `files` (names in the document's folder) the page `page` loads by a tag. |

### annals.beside.MAX_NAMED *= 3*

how many names a warning gives

### annals.beside.beside_warning(html, files, `*`, page='index.html')

What Chrome will refuse of a page behind a login, in one line, or `None`.

```pycon
>>> beside_warning('<p>All in one file</p>', {"index.html"}) is None
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.beside.files_beside(html, files, `*`, page='index.html')

Which of `files` (names in the document’s folder) the page `page` loads by a tag.

```pycon
>>> files_beside('<script src="app.js?v=2"></script><img src="https://x.org/a.png">', {"app.js", "a.png"})
['app.js']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]
