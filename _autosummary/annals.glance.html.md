# annals.glance

The glance check: a long markdown page with no picture, nothing folded and few links.

A page is often read on a phone, between two other things. [`glance_warning()`](#annals.glance.glance_warning) counts what
helps such a reader in the text of a markdown document, and says so in one line when a long
one has none of it: no picture (an image, a table, a diagram, a video), no `<details>`, and
hardly a link. All three together, so a page that helps its reader in any way is left alone:
a warning nobody needed costs more than one that is missing.

It is a warning, never a gate; it repeats counts only, no word of the document. A page that is
not meant to be taken in at a glance (a transcript, a draft of a message) says so in a comment
anywhere, with its reason: `<!-- glance: off: a transcript -->`.

### Module Attributes

| [`LONG_PAGE_WORDS`](#annals.glance.LONG_PAGE_WORDS)         | words on show from which a page is long               |
|--------------------------------------------------------------------------|-------------------------------------------------------|
| [`FEW_LINKS_PER_100_WORDS`](#annals.glance.FEW_LINKS_PER_100_WORDS) | fewer links than this for every hundred words are few |

### Functions

| [`glance_warning`](#annals.glance.glance_warning)(text, \*[, long_page, few_links])   | What makes a markdown text hard to take in at a glance, in one line, or `None`.   |
|-----------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------|

### annals.glance.FEW_LINKS_PER_100_WORDS *= 0.7*

fewer links than this for every hundred words are few

### annals.glance.LONG_PAGE_WORDS *= 600*

words on show from which a page is long

### annals.glance.glance_warning(text, `*`, long_page=600, few_links=0.7)

What makes a markdown text hard to take in at a glance, in one line, or `None`.

```pycon
>>> glance_warning("word " * 700)
'hard to take in at a glance: 700 words with no picture, table or diagram, nothing folded and 0 links'
>>> glance_warning("word " * 700 + "![The map](map.png)") is None
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
