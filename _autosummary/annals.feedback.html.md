# annals.feedback

Feedback shares: a share link whose readers can highlight and comment, through annoquest.

A share made with `feedback` ([`annals.share.make_share()`](annals.share.html.md#annals.share.make_share)) is still an ordinary share:
same token, scope, filter, expiry, password and revocation. What it adds:

- `<share link>/feedback`, the link to hand over. The share server answers it with a
  redirect to an annoquest viewer that frames the shared page. The annoquest link carries
  a token signed with annoquest’s own secret, which lives on the server beside it, so the
  link is minted there, when it is opened, never where the share was made (a CLI on
  another machine has no secret). A revoked or expired share has no `/feedback`.
- the shared page of such a link loads annoquest’s in-page agent, and may be framed by the
  viewer (`frame-ancestors`); it stays sandboxed, so it holds nothing a reader could lose:
  drafts, the outbox and the event log are the viewer’s.

Reviewers see only their own comments unless the share was made with `discuss`: then
every reader of the link is in one annoquest group (named after the share), and they see
and answer each other’s comments.

The settings are [`FeedbackSettings`](#annals.feedback.FeedbackSettings); [`feedback_settings()`](#annals.feedback.feedback_settings) reads them from the
environment. `linker` is the seam: any `(page_url, *, group) -> str | None`.

```pycon
>>> s = FeedbackSettings(viewer="https://v.example/annoquest/", agent="https://v.example/annoquest/agent.js",
...                      linker=lambda url, *, group: f"{s.viewer}?content={url}&g={group}")
>>> s.frame_ancestors, s.script_origin
('https://v.example', 'https://v.example')
>>> s.link("https://h/x/tok/", group=None)
'https://v.example/annoquest/?content=https://h/x/tok/&g=None'
```

### Module Attributes

| [`ENV_VIEWER`](#annals.feedback.ENV_VIEWER)         | where the annoquest viewer answers (its page, ending in `/`)                       |
|---------------------------------------------------------------------|------------------------------------------------------------------------------------|
| [`ENV_AGENT`](#annals.feedback.ENV_AGENT)          | the in-page agent script; by default `agent.js` beside the viewer                  |
| [`ENV_ANNOQUEST_DATA`](#annals.feedback.ENV_ANNOQUEST_DATA) | annoquest's data directory, where its signing secret is (annoquest's own variable) |
| [`AGENT_FILE`](#annals.feedback.AGENT_FILE)         | the agent's file name beside the viewer, when `ANNALS_FEEDBACK_AGENT` is not set   |

### Functions

| [`annoquest_linker`](#annals.feedback.annoquest_linker)([data_dir])                   | Mint links with annoquest's own `annoquest_server.content.content_link()`.                                                                                                |
|-------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`discussion_group`](#annals.feedback.discussion_group)(token)                        | The annoquest group of a share made with `discuss`: one per share, named by a hash of its token, so the viewer's store never holds the link itself.                       |
| [`feedback_settings`](#annals.feedback.feedback_settings)(\*[, viewer, agent, linker]) | The settings from the arguments, else the environment; `None` when no viewer is set (feedback shares are then made, but their `/feedback` says it is not available here). |
| [`with_agent`](#annals.feedback.with_agent)(body, tag)                          | `body` (an html page) with `tag` at its very end.                                                                                                                         |

### Classes

| [`FeedbackSettings`](#annals.feedback.FeedbackSettings)(viewer, agent, linker)   | Where readers give feedback: the viewer, the agent script, and how links are minted.   |
|--------------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------|
| [`Linker`](#annals.feedback.Linker)(\*args, \*\*kwargs)                |                                                                                        |

### annals.feedback.AGENT_FILE *= 'agent.js'*

the agent’s file name beside the viewer, when `ANNALS_FEEDBACK_AGENT` is not set

### annals.feedback.ENV_AGENT *= 'ANNALS_FEEDBACK_AGENT'*

the in-page agent script; by default `agent.js` beside the viewer

### annals.feedback.ENV_ANNOQUEST_DATA *= 'ANNOQUEST_SERVER_DATA_DIR'*

annoquest’s data directory, where its signing secret is (annoquest’s own variable)

### annals.feedback.ENV_VIEWER *= 'ANNALS_FEEDBACK_VIEWER'*

where the annoquest viewer answers (its page, ending in `/`)

### *class* annals.feedback.FeedbackSettings(viewer, agent, linker)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Where readers give feedback: the viewer, the agent script, and how links are minted.

#### agent_tag()

The `<script>` that loads the in-page agent (a classic script, run after parsing).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### *property* frame_ancestors *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

The origin allowed to frame a feedback share’s page (the viewer’s).

#### link(page_url, `*`, group)

The annoquest link for a shared page, or `None` when none can be made here.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

#### page_csp(csp, `*`, sandbox=None)

`csp` for a feedback share’s page: the viewer may frame it, the agent may load.

`frame-ancestors` becomes the share’s own pages and the viewer (`'self'` too,
since the share’s interactive view frames its own html). A policy that limits
scripts (`script-src`, `script-src-elem`, else `default-src`) gets the agent’s
own URL added, and loses a `'none'`; `sandbox` (the flags, e.g.
`"allow-scripts"`) is added when the policy has none, so a page that ran no script
before runs the agent in an opaque origin, never as the share host.

```pycon
>>> s = FeedbackSettings("https://v.example/aq/", "https://v.example/aq/agent.js", None)
>>> s.page_csp("Default-Src 'none'; Script-Src 'none'; frame-ancestors 'none'")
"Default-Src 'none'; Script-Src https://v.example/aq/agent.js; frame-ancestors 'self' https://v.example"
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

#### *property* script_origin *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

The origin the agent script is loaded from.

#### *property* script_source *: [str](https://docs.python.org/3/builtins/stdtypes.html#str)*

that one script, not its whole origin.

* **Type:**
  The agent’s own URL as a CSP source

### *class* annals.feedback.Linker(\*args, \*\*kwargs)

Bases: [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)

### annals.feedback.annoquest_linker(data_dir=None, `*`, viewer)

Mint links with annoquest’s own `annoquest_server.content.content_link()`.

The secret is read from annoquest’s data directory each time (`ANNOQUEST_SERVER_DATA_DIR`,
else annoquest’s default), and never made here: a missing package, directory or secret,
or one that cannot be read, makes no link instead of failing the share page.

* **Return type:**
  [`Linker`](#annals.feedback.Linker)

### annals.feedback.discussion_group(token)

The annoquest group of a share made with `discuss`: one per share, named by a hash
of its token, so the viewer’s store never holds the link itself.

```pycon
>>> g = discussion_group("Ab_cd-12345678901234567890")
>>> g.startswith("annals-") and len(g) == 29 and "Ab_cd" not in g
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### annals.feedback.feedback_settings(`*`, viewer=None, agent=None, linker=None)

The settings from the arguments, else the environment; `None` when no viewer is set
(feedback shares are then made, but their `/feedback` says it is not available here).

* **Return type:**
  [`FeedbackSettings`](#annals.feedback.FeedbackSettings) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### annals.feedback.with_agent(body, tag)

`body` (an html page) with `tag` at its very end.

Html parsers put what follows `</body></html>` into the body, so the end is the one
place that is never inside the page’s own script, style or comment text (a `</body>`
can be, in a string a script writes).

```pycon
>>> with_agent(b"<p>x</p></body></html>", "<s>")
b'<p>x</p></body></html>\n<s>\n'
```

* **Return type:**
  [`bytes`](https://docs.python.org/3/builtins/stdtypes.html#bytes)
