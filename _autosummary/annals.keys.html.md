# annals.keys

Does a page hold a key or a token? Said when it is published, asked before others can open it.

[`look()`](#annals.keys.look) reads the text files of a document and gives, for each thing that looks like a
credential, the file, the line and the kind, and never the thing itself: no result, message
or error made here holds any of the text.

What a wrong answer costs is not the same in the two places it is used, so neither is what
counts ([`DOUBTFUL`](#annals.keys.DOUBTFUL), [`Within`](#annals.keys.Within)):

|                    | a false alarm                                         | a miss                                                                          |
|--------------------|-------------------------------------------------------|---------------------------------------------------------------------------------|
| publishing         | one line, that is read less<br/>each time it is wrong | small: only the owner reads the page,<br/>and it is looked at again when shared |
| a share, a room, a | one question to answer                                | large: the key is out, and has to be                                            |
| new version that a |                                                       | replaced                                                                        |
| live link opens    |                                                       |                                                                                 |

The scanner is a function from a text to `(kind, offset)` pairs. By default it is
openloops’ `find_credentials` (`pip install 'annals[scan]'`); without it nothing is
looked at, and a share says so.

### Module Attributes

| [`Scanner`](#annals.keys.Scanner)    | the kind of each, and where it begins                                                                               |
|-------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------|
| [`DOUBTFUL`](#annals.keys.DOUBTFUL)   | asked about before a page opens to others, not worth a line each time one is published.                             |
| [`PUBLISHING`](#annals.keys.PUBLISHING) | the time is the limit                                                                                               |
| [`OPENING`](#annals.keys.OPENING)    | a person, or an agent, is about to hand the page to others                                                          |
| [`PIECE`](#annals.keys.PIECE)      | a text is read in pieces, so that the time can be watched.                                                          |
| [`BEFORE`](#annals.keys.BEFORE)     | a text is read in pieces, so that the time can be watched.                                                          |
| [`AFTER`](#annals.keys.AFTER)      | a text is read in pieces, so that the time can be watched.                                                          |
| [`TITLE`](#annals.keys.TITLE)      | what a [`Key`](#annals.keys.Key) says instead of a file, when it is not in a file's text |
| [`NAME`](#annals.keys.NAME)       | what a [`Key`](#annals.keys.Key) says instead of a file, when it is not in a file's text |
| [`MAX_NAMED`](#annals.keys.MAX_NAMED)  | how many places, or files, one message names                                                                        |
| [`ROOM_OPENS`](#annals.keys.ROOM_OPENS) | why a key in a room matters, as [`KeysFound`](#annals.keys.KeysFound) says it                  |

### Functions

| [`default_scanner`](#annals.keys.default_scanner)()                  | openloops' scanner, or `None` where it is not installed.                                                                                                     |
|-------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`files_in`](#annals.keys.files_in)(folder)                   | The files of the document in `folder`, its earlier versions' too, without the records annals keeps of them.                                                  |
| [`files_in_docs`](#annals.keys.files_in_docs)(store, docs)         | The files that `docs` names, by document, of those in `store`.                                                                                               |
| [`holds_key`](#annals.keys.holds_key)(title)                   | Whether `title` holds what is likely a key: it is then told and linked nowhere.                                                                              |
| [`is_past`](#annals.keys.is_past)(rel, \*[, depth])          | Whether the file `rel` of a document is one of an earlier version's.                                                                                         |
| [`listed`](#annals.keys.listed)(things)                     | `things` in one line, the first [`MAX_NAMED`](#annals.keys.MAX_NAMED) of them.                                                          |
| [`look`](#annals.keys.look)(files, \*[, within, scan])    | Look for keys in `files`, the smallest first, for as long as `within` allows ([`OPENING`](#annals.keys.OPENING) unless given).        |
| [`refuse_title`](#annals.keys.refuse_title)(title, \*, opened_by) | `ValueError` for a `title` that others are about to read (`opened_by` says why) and that may hold a key, also a doubtful one: another title is easily given. |
| [`safe_name`](#annals.keys.safe_name)(name)                    | `name`, a title or the name of a file, as a message may say it.                                                                                              |
| [`words_of`](#annals.keys.words_of)(title[, tags, doc])       | A page's title and tags, which its readers see too, as a file to look at.                                                                                    |

### Classes

| [`File`](#annals.keys.File)(name, size, read[, doc])            | A file to look at: its size is known before it is read.                                                                                          |
|-------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------|
| [`Key`](#annals.keys.Key)(file, line, kind[, doc])             | What looks like a key: where it is and of what kind, never what it says.                                                                         |
| [`Look`](#annals.keys.Look)([keys, too_much, no_text, scanned]) | What was found, and which files were not read: `too_much` are those over a limit or that could not be read, `no_text` are pictures and the like. |
| [`Within`](#annals.keys.Within)(file_bytes, seconds)              | How much of a document is looked at: the largest file, and the seconds for it all.                                                               |

### Exceptions

| [`KeysFound`](#annals.keys.KeysFound)(seen, \*, opened_by)   | A page that others are about to be able to open looks like it holds a key.   |
|-----------------------------------------------------------------------------------|------------------------------------------------------------------------------|

### annals.keys.AFTER *= 8000*

a text is read in pieces, so that the time can be watched. Each piece is read with some of
the text on either side, so that nothing is cut in two (in characters)

### annals.keys.BEFORE *= 200*

a text is read in pieces, so that the time can be watched. Each piece is read with some of
the text on either side, so that nothing is cut in two (in characters)

### annals.keys.DOUBTFUL *= frozenset({'json_web_token', 'secret_assignment', 'url_inline_password'})*

asked about before a
page opens to others, not worth a line each time one is published. Any other kind, also
one of a scanner we do not know, is likely a key.

* **Type:**
  kinds that are as often an example, or no secret at all, as a key

### *class* annals.keys.File(name, size, read, doc='')

Bases: [`NamedTuple`](https://docs.python.org/3/library/typing.html#typing.NamedTuple)

A file to look at: its size is known before it is read. `doc` is the document it is
of, to be named with it.

#### doc *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

Alias for field number 3

#### name *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

Alias for field number 0

#### read *: [Callable](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[], [bytes](https://docs.python.org/3/builtins/stdtypes.html#bytes)]*

Alias for field number 2

#### size *: [int](https://docs.python.org/3/builtins/functions.html#int)*

Alias for field number 1

### *class* annals.keys.Key(file, line, kind, doc='')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What looks like a key: where it is and of what kind, never what it says. `line` is 0
when it is not in a file’s text but in its name, or in the page’s title.

#### *property* likely *: [bool](https://docs.python.org/3/builtins/functions.html#bool)*

Whether it is a key more often than not.

### *exception* annals.keys.KeysFound(seen, `*`, opened_by)

Bases: [`ValueError`](https://docs.python.org/3/builtins/exceptions.html#ValueError)

A page that others are about to be able to open looks like it holds a key.

`reason` says where and of what kind; each surface words the way past it (the message
adds the command line’s and the API’s).

### *class* annals.keys.Look(keys=(), too_much=(), no_text=(), scanned=True)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What was found, and which files were not read: `too_much` are those over a limit
or that could not be read,
`no_text` are pictures and the like. `scanned` is false when there is no scanner.

#### *property* cut_short *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)*

What to say of the files that a limit kept from being read; `None` for none.

#### *property* unread *: [str](https://docs.python.org/3/builtins/stdtypes.html#str) | [None](https://docs.python.org/3/builtins/constants.html#None)*

What to say, to who opens it to others, of everything that was not read.

### annals.keys.MAX_NAMED *= 5*

how many places, or files, one message names

### annals.keys.NAME *= 'the name of a file'*

what a [`Key`](#annals.keys.Key) says instead of a file, when it is not in a file’s text

### annals.keys.OPENING *= (32000000, 30)*

a person, or an agent, is about to hand the page to others

### annals.keys.PIECE *= 200000*

a text is read in pieces, so that the time can be watched. Each piece is read with some of
the text on either side, so that nothing is cut in two (in characters)

### annals.keys.PUBLISHING *= (32000000, 8)*

the time is the limit

* **Type:**
  nobody waits for this one

### annals.keys.ROOM_OPENS *= 'a room shows what it holds to people outside'*

why a key in a room matters, as [`KeysFound`](#annals.keys.KeysFound) says it

### annals.keys.Scanner

the kind of each, and where it begins

* **Type:**
  finds what looks like a credential in a text

alias of [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]]]

### annals.keys.TITLE *= 'the title or a tag'*

what a [`Key`](#annals.keys.Key) says instead of a file, when it is not in a file’s text

### *class* annals.keys.Within(file_bytes, seconds)

Bases: [`NamedTuple`](https://docs.python.org/3/library/typing.html#typing.NamedTuple)

How much of a document is looked at: the largest file, and the seconds for it all.

#### file_bytes *: [int](https://docs.python.org/3/builtins/functions.html#int)*

Alias for field number 0

#### seconds *: [float](https://docs.python.org/3/builtins/functions.html#float)*

Alias for field number 1

### annals.keys.default_scanner()

openloops’ scanner, or `None` where it is not installed.

* **Return type:**
  [`Callable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`Iterable`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterable)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str), [`int`](https://docs.python.org/3/builtins/functions.html#int)]]] | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.keys.files_in(folder)

The files of the document in `folder`, its earlier versions’ too, without the
records annals keeps of them.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`File`](#annals.keys.File)]

### annals.keys.files_in_docs(store, docs)

The files that `docs` names, by document, of those in `store`.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/collections.abc.html#collections.abc.Iterator)[[`File`](#annals.keys.File)]

### annals.keys.holds_key(title)

Whether `title` holds what is likely a key: it is then told and linked nowhere.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.keys.is_past(rel, `*`, depth=None)

Whether the file `rel` of a document is one of an earlier version’s.

* **Return type:**
  [`bool`](https://docs.python.org/3/builtins/functions.html#bool)

### annals.keys.listed(things)

`things` in one line, the first [`MAX_NAMED`](#annals.keys.MAX_NAMED) of them.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.keys.look(files, `*`, within=None, scan=None)

Look for keys in `files`, the smallest first, for as long as `within` allows
([`OPENING`](#annals.keys.OPENING) unless given).

`scan` is the scanner ([`default_scanner()`](#annals.keys.default_scanner) unless given).

```pycon
>>> page = File("a.md", 11, lambda: b"one\ntwo KEY")
>>> def scan(text):
...     return [("some_key", text.index("KEY"))] if "KEY" in text else []
>>> look([page], scan=scan).keys
(Key(file='a.md', line=2, kind='some_key', doc=''),)
```

* **Return type:**
  [`Look`](#annals.keys.Look)

### annals.keys.refuse_title(title, `*`, opened_by)

`ValueError` for a `title` that others are about to read (`opened_by` says why)
and that may hold a key, also a doubtful one: another title is easily given. It is looked
at as it will be shown. Returns what to say when it could not be looked at.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.keys.safe_name(name)

`name`, a title or the name of a file, as a message may say it.

```pycon
>>> safe_name("a.md")
'a.md'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.keys.words_of(title, tags=(), `*`, doc='')

A page’s title and tags, which its readers see too, as a file to look at.

* **Return type:**
  [`File`](#annals.keys.File)
