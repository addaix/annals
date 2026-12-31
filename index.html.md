# annals

Annals for AI agents. An agent publishes a document (markdown, html, an image, a video, a PDF, or a whole folder of renders) with one command and gets back a link; the owner opens their annals on a phone and finds everything their agents left for them, newest first, searchable, with a recycle bin.

```bash
pip install annals
annals publish report.md --session my-agent
# https://apps.example.com/annals/d/20261003-203301-quarterly-report-3f9a
```

Beside what agents publish, the page can list other folders read in place, such as the sessions’ ledgers (`~/.local/share/crowsnest/ledger`): one search over every word of every item, filters by source, kind, session, date and tag, and tags you add from the page, kept apart from the files.

Documents are plain files in a directory. The directory can be on this machine or on another one over ssh, and the page that serves it reads it directly, so publishing never redeploys anything. No database, no build step, no API token.

## For agents

Load the shipped skill, `annals-publish`, and you have the whole protocol: one command, one link, put the link in your reply.

```bash
annals publish report.md                          # one document, prints its link
annals publish a.md b.md c.html --group "Review"  # one link for a set (the group link prints first)
annals publish d.md --add-to <group-id>           # add to that set later (same link)
annals publish ./renders                          # a folder: a gallery with inline images, video, audio
annals publish ./site_dir                         # an html page with its assets, as one document
annals publish clip.mp4                           # media plays inline (streamed, seekable)
some-command | annals publish - --title "Log"     # from stdin
annals publish guide.html --replace <link-or-id>  # a new version of a document: same link
annals publish page.md --upsert item=X --add-to <group>  # replace the document whose meta item is X, or create it (and group it)
annals publish page.html --artifact <claude.ai artifact link>  # plus a button to its interactive version
annals publish r.md --session <name>             # the page links the Claude Code session that made it (never in a share)
annals ls "search words"                          # what is there, newest first
annals trash <id>  /  annals restore <id>         # the recycle bin
annals rename <link-or-id> "New title"           # rename a document or group (kept by later versions)
```

Handed an annals link to read? It is private, so fetching it gets a login page. Read it through the same channel that publishes, on any machine where `annals publish` works; no share link is needed:

```bash
annals aggregate <link>   # the text of a document, or of every document in a group, as one markdown on stdout
annals show <link>        # its metadata, the groups it is in, and the annals links in its text
```

A link finds its own annals: its host is matched against every place the config knows (the default `base_url` and each named target’s), so a link to a second annals reads from there without `--to`.

What each kind looks like on the page:

| Published                                      | Shown as                                                                                                                                                                                                                                                                                                                                             |
|------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| a `.md` file                                   | rendered markdown, with a toggle to the source and a copy button; its relative images and links resolve to its own files, and an image, video or audio element whose file is on another site is shown as a link to it (the page’s content policy lets it load none, nor fonts, styles or data; a page you share does show pictures from other sites) |
| an `.html` file, or a folder with `index.html` | the page itself, in a sandboxed frame                                                                                                                                                                                                                                                                                                                |
| an image, video, audio file or PDF             | inline: image, player (byte-range streaming, so video seeks), PDF viewer                                                                                                                                                                                                                                                                             |
| a folder with one page in it                   | that page, with the other files below it                                                                                                                                                                                                                                                                                                             |
| any other folder                               | a gallery: image thumbnails (a page at a time), players, a file list; every file opens on its own with prev/next                                                                                                                                                                                                                                     |
| anything else                                  | a download                                                                                                                                                                                                                                                                                                                                           |

A folder skips hidden files and caches (`.*`, `__pycache__`, `*.pyc`); `--all-files` keeps them.

### Interactive version (`--artifact`)

`annals publish page.html --artifact https://claude.ai/...` stores the link of a Claude Artifact holding the same page in the document’s meta (`artifact`), and the document’s page shows an “Open the interactive version” button next to the frame. Comments, per-viewer and shared state and sharing then live on the artifact while annals stays the single in-tray. Only plain `https` links to `claude.ai` are accepted (`annals.store.ARTIFACT_HOSTS`; no port, credentials or odd characters), `--artifact` takes one path, and a `--replace` without `--artifact` keeps the current link.

### A web app as a page (`bundle-html`)

A published html page runs in a sandbox that refuses module scripts and sibling files, so a stock Vite build loads blank. `annals bundle-html dist/ -o page.html --check` makes one html file from the built folder (styles inline, the script inline and classic after the root element, icon links and a Content-Security-Policy meta dropped), refuses an ES module with imports and says to build an IIFE, and with `--check` loads the result under the same sandbox policy and lists the console errors (needs Playwright and a browser). Then `annals publish page.html`. The code is `annals.bundle`. Behind a login, Chrome also refuses the files that a page loads from beside it (a script, a style, an image, a sound), though an iPhone shows them; `annals publish` warns when a page’s tags do that.

### Diagrams written as Mermaid

A ````mermaid` block in a markdown document is drawn as a diagram on its page, as GitHub draws it, so a flowchart or a sequence written as text needs no rendering step. The page loads [mermaid](https://mermaid.js.org) (vendored, MIT) only when a document has a diagram. A document cannot loosen how its diagrams are drawn (security level, labels, theme, CSS and fonts are fixed by the page), and a diagram that asks for anything outside the page (an outside `url()`, `image-set`, …), or is too large to draw on a phone (over 300 lines), is refused rather than drawn, so a diagram fetches nothing. The check reads the diagram’s text, so a label that merely mentions `url(...)` or `image(...)` is refused too (it stays readable as code). One that cannot be drawn stays as code under a line saying why, and **Source** still shows what was written. Share pages and downloads (Markdown, PDF, one file) keep the block as code for now.

### Links to what a document mentions

The owner reads on a phone and clicks through, so a document that mentions an issue or a message should link to it. `annals publish` reads markdown and text documents before publishing and warns on stderr about bare issue references (`#12`, `owner/repo#12`) and dated mentions of a message (“Nila asked on 03-14 in #garden-club”) that have no link (`annals.linkcheck`). It is a warning, not a gate: the document is published either way. `--no-link-check` turns it off.

### Pages that can be taken in at a glance

`annals publish` also warns, in one line on stderr, when a long markdown page (600 words on show) has no picture, table or diagram, nothing folded in `<details>`, and hardly a link (`annals.glance`). It takes all three: a page that helps its reader in any of these ways is left alone. The document is published either way. A page that is not meant for that says so anywhere in it: `<!-- glance: off: a transcript -->`.

### Every html page carries its own PDF button

A page is often read without the annals page around it: opened full page, its raw link mailed on, or shared. So `annals publish` puts a **Download this page as PDF** link inside the stored html itself (a line of its own at the end of the page, in its flow, so it never covers anything; hidden when printing, and taken out inside a frame, where annals offers the PDF in its own bar), pointing at `<stem>.pdf` beside it in the same document, printed at publish time by headless Chromium with the page’s print css (the `pdf` extra, then `playwright install chromium`). Printing runs in a child process killed after 60 seconds (`annals.pagepdf.DFLT_PRINT_TIMEOUT_S`); without Chromium, or when the page does not print in time, the button opens the browser’s print dialog instead, so it is never missing. The `server` extra leaves Playwright out on purpose (a server publishes only its own overview pages), so those get the print button. The document’s meta records the PDF as `pdf`. A share of the page includes the PDF, since the page links to it.

- A page that already has its PDF declares it, and nothing is printed: `<link rel="alternate" type="application/pdf" href="guide.pdf">` in its `<head>` (the button points there), or a `<stem>.pdf` published beside it.
- A page with its own download button marks it with `data-annals-pdf` (any element), and nothing is added.
- `data-annals-pdf="off"` on `<html>` or `<body>`, or `annals publish --no-pdf`, leaves the page as it is.
- `--replace` swaps the old button for a new one and prints the new version again.

In Python the printer is a seam: `DocStore.publish(..., pdf_renderer=fn)` takes any `fn(html_path) -> pdf bytes` (`None` never prints; the default is `annals.pagepdf.DFLT_PDF_RENDERER`, Chromium through pdfdol), and `pdf=False` turns it off. See `annals.pagepdf`.

### Living pages (`--replace`, `--upsert`)

`annals publish <path> --upsert key=value` is `--replace` for a document you find by its meta: it replaces the newest live document whose `source.<key>` equals the value, or creates one carrying that `key=value`, in one call. The reply adds `"created": true|false`, and `--group` / `--add-to` apply only when the document is new, so a repeated run changes nothing but the content (`--add-to` also heals a grouping that failed the first time). Upserts of one `key=value` are serialised by a lock beside the documents, so concurrent runs make one document. A document in the bin is not found: upserting after trashing it creates a new one. It needs a store it can read, so not an outbox or a room (use `--replace` with the id there).

`annals publish <path> --replace <link-or-id>` publishes a new version of an existing document: the id and the link stay, the page shows the new version marked “updated” and lists the earlier ones, each readable at `/d/<id>@<n>`. The previous files are kept under the document’s `.versions/<n>/`; nothing is deleted. It takes one path (a file, a folder, stdin), and a replaced group member stays in its group. A new version given no `--tags` keeps the last one’s; given some, it still keeps `private` and `noindex`, so a republish never opens what was closed. To lift one, name it: `--replace <link> --drop-tags private`. That opens the new version only: the earlier private ones, and whatever was made from their text (a combined document, an overview), stay closed.

A replacement is written next to the document as a pending directory (`docs/<id>.r<stamp>-<hex>/`), never over it, and applied by whoever reads the store (the server, or the next publish): a few renames, the first of which claims the document, so concurrent readers never apply one twice or out of order. That is what lets a replace travel through an **outbox**, a directory another machine pulls and empties: mark it with `annals configure --outbox` (or `ANNALS_OUTBOX=1`), and replacements published there are left for the server to apply when they land. HTML pages without a doctype are served with `<!doctype html>` (plus a charset and viewport when missing), so they render in standards mode.

With `pip install 'annals[mcp]'`, the same operations are an MCP server: `python -m annals.mcp`.

## Where documents go

```bash
annals configure --target tw:/root/.local/share/annals --base-url https://apps.example.com/annals
```

That writes `~/.config/annals/config.toml`. `target` is a directory, or `host:/path` for a directory on another machine reached by `ssh host` (keys, no prompt; `host` can be an alias from `~/.ssh/config`). `ANNALS_TARGET` and `ANNALS_BASE_URL` override it per shell. With no configuration, documents go to `~/.local/share/annals` and the link points at a local `annals serve`.

### A second place (`--to`)

A config file can name more places: `annals configure --to team --target host:/path --base-url https://team.example.com/annals` saves a `[targets.team]` table and leaves the default alone. Then `annals publish r.md --to team` (also `ls`, `show`, `trash`, `restore`, `group`, `groups`) works on that place only, and `annals copy <link-or-id> --to team [--source other]` copies documents or whole groups there, keeping their ids. What closes a page here closes it there: the copy carries `private` and `noindex`, whether you or the publisher gave them, and tags so a page made from a private one. A page in the bin here is not copied, and a group copied again leaves out a page that is in the bin there; the answer names both. Nothing about the place is in the code: a name, a target and a base url.

### A room for an outside audience (`--room`)

A room is an annals for people outside (a client, a team): `annals configure --to client --target host:/path --base-url https://.../client_files --room`, then `annals copy <link> --to client` or `annals publish f.pdf --to client`, and nothing written there carries provenance (host, cwd, session, `--meta`). Serve it with `mk_api(data_dir=..., room=True)` behind the host’s login: read only, no bin, no ledgers, listening, overviews or shares, and only the meta fields a reader needs (no provenance) in any page or API answer, even for documents written by other means. Withdraw a document with `annals trash <id> --to client`. It stays withdrawn when its group is copied there again, also once it is deleted for good (`annals purge <id> --to client`): the copy leaves it out and names it. To bring one back, name it by itself: `annals copy <id> --to client` (as it is now) or `annals restore <id> --to client` (as it was); each says that readers can open it again. (Through an outbox the copy cannot see what was withdrawn where it lands, and says so.) A room shows a page whatever its tags, so `private` is refused there, by `annals publish --tags private --to client` and by `annals tag <id> private --to client`. The data folder of a room says that it is one (`room.json`), so it is treated as one by whatever name or path you reach it; remove that file if it is not. A copy to a room is refused, whole, when it holds a document tagged `private` or one made from it (a combined document, an overview); one that was private in an earlier version, by the publisher’s tag or yours, is copied without that version. `--allow-private` copies everything anyway. A page that looks like it holds a key or a token needs `--allow-keys` (see [Sharing one page]()).

`annals still-open --to client` lists what the room (or another annals) shows that is in the bin, deleted, `private` or unreadable here, or was made from such a page, earlier versions too: ids and reasons, no titles. `only_there` are the pages this annals does not know. `room` says whether the target was read as a room: configure it with `--room` first, or a page that is `private` there counts as closed. It changes nothing; `annals trash <id> --to client` withdraws a page.

What was made from a withdrawn page is withdrawn with it: a combined document or an overview that holds its text is neither shown in the room nor copied there, and is back once the page is. The room learns from the copy what a page was made from, and shows none of it: copy a page again to bring an older copy up to date.

## Hosting the page

**Inside an app platform** (the usual case). Mount the API under the platform’s prefix and let the platform’s login gate it:

```python
# server.py of the host app; the platform serves frontend/ at /annals/ and this at /api/annals
from annals.api import mk_api
app = mk_api(data_dir="/root/.local/share/annals")
```

and write the page shell once as the app’s frontend:

```bash
annals page-shell --api /api/annals --base /annals > frontend/index.html
```

The shell only names those two paths; the page’s script and style load from the API, so upgrading the package upgrades the page. The shell also holds the page’s content policy: write it again after an upgrade that changes the policy. Gallery thumbnails are made with Pillow when it is installed (cached under the data root’s `cache/`), and fall back to the original image when it is not.

**Standalone**, for a machine with no platform:

```bash
pip install 'annals[server]'
ANNALS_DATA_DIR=~/.local/share/annals annals serve --host 127.0.0.1 --port 8765
```

The page is at `http://127.0.0.1:8765/annals/`, its API under `/annals/api/`. Auth is chosen by environment variables:

| Situation                                                                 | Set                                                                                                   | Effect                                                                                                                                                                                   |
|---------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| Behind an existing login that exposes a who-am-I endpoint                 | `ANNALS_WHOAMI_URL`, `ANNALS_ALLOWED_USERS=me@example.com`, optionally `ANNALS_LOGIN_URL=/auth/login` | the browser’s cookies are forwarded to that endpoint and the listed emails are allowed; anyone else is sent to the login page                                                            |
| No platform login                                                         | `ANNALS_BASIC_USER`, `ANNALS_BASIC_PASSWORD`                                                          | HTTP Basic                                                                                                                                                                               |
| Behind a gateway that names the reader in a header (a forward-auth proxy) | `ANNALS_USER_HEADER=X-Iq-User`, optionally `ANNALS_ALLOWED_USERS`                                     | the header names the reader, so each one’s listening is their own and overviews can be offered to some; bind to 127.0.0.1 behind the gateway, which must replace any copy a client sends |
| Localhost only                                                            | nothing                                                                                               | open                                                                                                                                                                                     |

## Acting on documents: pick, then choose what you want back

On a group’s page, tick the documents you want (with none ticked, all of them count); a bar at the bottom says what is picked and offers three buttons named after what they give, each opening one sheet (Back closes it):

- **Share**: **One link** for a person (expiry, optional password, and on a document “What’s included”) or **A link per document** for a notebook (one plain page each, no password). Your own agents need neither: the sheet’s first line copies the private address, which they read with `annals aggregate <link>`. Every link has its own copy button, plus **Copy all**.
- **One file**: the picked documents’ files (Markdown, html, text, PDFs, images) as one Markdown, PDF or web page file, to copy, download or open.
- **Listen**: a spoken review (when the host offers them, see below). For several documents, **One review of all** (their text is put in one document, tagged `combined` and added to the group, and that document gets an ordinary review; the same documents at the same versions reuse it) or **One each** (makes only the missing or out-of-date ones).

Under **⋯ More**, **Download originals (.zip)** streams the picked documents’ files exactly as published (audio and video too, which One file cannot hold): one folder per document, named after its title. The size is shown before the download starts; a pick of more than 100 documents or 512 MB (`annals.originals.MAX_DOCS`, `MAX_BYTES`) is refused with that limit named. `GET /originals/info?doc=<id>...` answers the size, `GET /originals.zip?doc=<id>...` the zip.

A document’s page has the same three buttons, acting on that document, and both pages keep the rest (copy the text, downloads, open raw, move to bin) under **⋯ More**. Every link, password and code block on the page has the same copy button: it copies inside the tap and answers on itself with a check and “Copied”.

## Spoken overviews

A document’s page can offer a Listen button: a few minutes of speech about the document, played with its script in sync. It is off unless the host turns it on, because making one spends money.

```python
app = mk_api(overviews=True)  # the button, and POST /docs/{id}/overview
```

Or only for some readers. The others see no Listen button, the overview routes answer them 404, and the documents overviews made are in none of their lists, searches, groups or Audio tab:

```python
app = mk_api(overviews={"me@example.com"})  # names as the login gives them
```

`annals serve --overviews '*'` turns it on without host code (or reader names separated by commas, as your login names them; with no login it is for this machine only, since anyone reaching the page could spend money); `annals serve` and the `annals.api:mk_app` factory also read the same choice from `ANNALS_OVERVIEWS`: unset for off, `*` for every reader, or names separated by commas. What the command may rely on and owes is written down in `misc/docs/design.md` (“The overview engine contract”).

A worker on the same machine fulfils the requests. It runs a command you choose, which takes a text file and writes one HTML page, and publishes that page as a document of its own:

```bash
export ANNALS_OVERVIEW_COMMAND='hailing overview {source} --minutes {minutes} --focus={instructions} --no-publish --player-to {out}'
annals listen-work                 # fulfils what is queued, one at a time
annals listen <doc-id> --minutes 3 # asks for one from the command line, as the button does
annals listen <doc-id> --minutes 2 --instructions "only the costs, for a newcomer"
```

The length is any whole number of minutes from 1 to 15 (the page offers 3, 5 and 7 as buttons, and a field for any other), and instructions are optional free text: what to focus on, the tone, what to skip, who it is for. annals passes both to the command as they are (`{minutes}`, `{instructions}`, empty when none were given); it writes no prompt. A command that does not name `{instructions}` cannot honour them, so a request that has some fails before anything is spent. Asking again with another length or other instructions makes a new overview, titled with the instructions, and keeps the old one.

Run `annals listen-work` from a timer, not from a watcher on the folder: finished request files stay there, so a watcher would keep waking it. A current overview is not made again with the same options unless forced, and at most 20 are started in any 24 hours (`ANNALS_OVERVIEW_DAILY_LIMIT`). `annals.overview` has the details.

When the command cannot work until someone acts (an expired login, a voice account out of credit), the worker notices (the same failure, fast, from two documents in a row) and marks it down. The Audio tab and the Listen control then say why instead of offering a Try again, new requests wait, one is tried again every few hours, and the first success makes everything that waited. An agent that filed the fix can attach it, so the page links to it:

```bash
annals listen-down "the server's login expired" --link https://github.com/<owner>/<repo>/issues/<n>
annals listen-down            # shows the current state
annals listen-down --clear    # it works again: clears the mark and queues what waited
```

## Audio: what you still have to listen to

The **Audio** tab lists every spoken overview (documents tagged `overview`), newest first, with a search box and a filter by what you have heard: **Not started**, **In progress**, **Done**. Each row shows how much of it you heard and how many times you heard it to the end, and has a **Mark done** button for one you heard elsewhere.

A search worth keeping becomes a **saved view** (**Save view** under the status buttons; **Rename** and **Delete view** when it is the one shown): it sits next to the status buttons and follows you to every device, since it is kept with your other page settings on the server. **Select** picks overviews to act on together, as in the document list: **Mark done** (on the bar) or **Mark not done**, **Share**, **Download originals**, **Add to group**, **Tags** and **Move to bin**, each with one Undo; the picks survive Back and a reload.

An overview you asked for that is not made yet is listed above them, under **Not made yet**: being made (the tab looks again every few seconds and moves it into the list when it is ready), or failed, with when it was last tried, the document’s date, why (behind **Why**) and a **Try again** button. A command that answers in JSON (as `claude -p --output-format json` does) has its reason read out of it, so you see the reason rather than the envelope. A failure stays there for a week, so an overview you asked for never silently fails to appear.

Progress is kept on the server, per reader (the login’s email; `owner` with no login), so it follows you from the phone to the tablet: an overview you stopped halfway picks up where you stopped, on any device, with **Start over** beside it. What counts:

- **heard**: the distinct seconds played, so a replayed minute counts once; at 95% it is done;
- **listens**: each play that reaches the end of audio heard almost whole (dragging to the end is not a listen), counted once however often the page reports it;
- **your mark**: Mark done (or not done) wins over both; Reset forgets the document.

An overview plays inside a sandboxed frame, so the page cannot see its audio directly: every served html page that may play media gets a small relay script (`annals.media`) that posts what the player itself says it played to the page around it, so a locked screen, seeking or 2× speed are counted right (opt out with `data-annals-media="off"` on `<html>` or `<body>`; share links never carry it). Plain audio files are tracked from their own player. Records are one JSON file per reader under the data root (`listening/<reader>.json`); `mk_api(listening=...)` takes any other store, and `listening=None` keeps none. Progress is recorded on the annals page itself; a page opened on its own (“Open full page”) does not report.

## Highlights: keep a passage, find it again

On a document’s page, select some text and tap **Highlight**: the passage is kept, under the name `<title>-highlight-<n>`. A short note offers “Add a note or tags”; the name, the note (a comment), the tags and a colour are all optional and can be changed later. The page draws its highlights (a dotted line under the ones with a note), a tap on one shows its card, and removing one offers Undo.

**Highlights** in the navigation lists every passage you kept and filters as you type, over names, passages, notes, tags and document titles. A row opens its document on the passage: scrolled to it, in the middle of the screen, with its card open. The address is `…/d/<id>?h=<highlight>`, and Copy link on a card gives it.

To keep a whole document, highlight its title (select it, or “Highlight this page” under More → Highlights). It then sits in the same list, so the list is also your favourites, and it survives a rename.

More → Highlights is the page’s panel: its highlights, a switch to hide them, and two settings: the default colour (six of them, each legible in light and dark) and whether a page shows all of its highlights when it opens, or only the one you came for.

Highlights are each reader’s own, kept on the server (`highlights/<reader>.json` under the data root), so they follow you to every device behind the same login. There are none on a share link or in a room, where nobody is signed in. A markdown or text document is highlighted in its rendered view; an html page lives in a closed frame, so only its title can be kept.

For agents, the same collection:

```bash
annals highlights "rye water table"                  # search: every word, in name, passage, note, tags or title
annals highlights --doc <link or id> --tag later     # one document's, one tag's
annals highlight-add <link or id> "the passage, word for word" --comment "why" --tags "a, b"
annals highlight-add <link or id> "a passage" --file notes.md   # in one file of a folder document
annals highlight-add <link or id> "its title" --whole   # keep the document itself
annals highlight-edit <highlight id> --comment "..." --color green
annals highlight-remove <highlight id>
```

Reading works wherever the documents can be read. Changes are made on the machine that holds them (`ssh <host> annals highlight-add …`), because the server locks its files and a write from elsewhere would not; `--reader` (the address they sign in with) says whose: it can be left out once one reader, and only one, has highlights, and one reader’s are never listed with another’s. The page side is the [manicules](https://github.com/thorwhalen/manicules) widget, vendored under `annals/data/ui/vendor/manicules/` (`scripts/vendor-manicules.sh`); `annals.highlights` is the server side, and `mk_api(highlights=...)` the seam (any `(reader) -> ReaderHighlights` callable, or `None` to keep none).

## Read tokens: one group, for an agent that cannot reach the store

A cloud session with no ssh and no connector can read one group over HTTPS with a token:

```default
annals token-new <group-id-or-link> --name cloud-agent          # 14 days; --expires 30d, at most 90d
annals tokens                                                   # live tokens (--all: revoked and expired too)
annals token-revoke <id>                                        # stops working at once
```

The agent reads the group by its link, with the token in its environment (never on the command line):

```default
export ANNALS_TOKEN=annt_... ANNALS_API=https://host/api/annals   # as `annals token-new` printed them
annals show https://host/annals/g/<group-id>            # the group and its documents' links
annals aggregate https://host/annals/g/<group-id> > group.md
annals show https://host/annals/d/<doc-id> --file report.pdf --output report.pdf
```

The token is sent under `ANNALS_API` and nowhere else: a link only names the group or document to read, so a link to another host or another app on the same host, even one a document contains, never draws the token away. It goes over https only, and a redirect is never followed. This happens only for a link on `ANNALS_API`’s host that the machine has no annals configured for; the server makes the aggregate (`--order`, `--no-toc` and `--keep-wraps` are not offered). `annals token-new` prints the API address from the config’s `api_url`, set with `annals configure --api-url URL` and never guessed (`<base_url>/api` under `annals serve`). An app that mounts `mk_api` behind its own login honours tokens with `mk_api(read_tokens=True)`, and its login must let `Authorization: Bearer annt_...` requests through to annals, which checks them. Or, where a host’s login cannot be opened that way, serve `annals.api.mk_token_api()` as its own public app: it answers read tokens and nothing else (no token, a 401), and `api_url` points there.

The token is printed once and only its hash is kept. It is sent as `Authorization: Bearer <token>` and reads (`GET`) the API of that group and nothing else: no other group, no publishing, no bin, no shares, no pages. A document tagged `private` or `noindex` is never reachable, and a combined document or overview is reachable only when every document it was made from is, all the way up. Nothing is said of a document’s earlier versions, whose titles may be what was redacted. A document dropped from the group, retagged or binned leaves the token’s reach within about two seconds. An agent is never offered `token-new` or `token-revoke` (they are `credential` operations, not served by the MCP surface unless asked).

## Sharing one page

The annals is private; a **share link** lets someone without an account read ONE document (or one group) and nothing else. From the page, **Share › One link** on a document lists its files and the annals pages it links to under “What’s included”, so you choose what goes; from a shell:

```bash
annals share <id-or-link> --password -                       # 7 days by default; password from stdin
annals share <id> --expires 2026-11-30                       # or 12h, 30d, an ISO time, `never`
annals share <id> --include img/chart.png,img/map.png        # only these files (the page always goes)
annals share <id> --allow-private                           # a document tagged `private`, or made from one, is refused without it
annals share <id> --allow-keys                              # one that looks like it holds a key or a token is refused without it
annals share <id> --make-password                            # a new password, said once
annals share <id> --expect-title "Budget 2027" --one-document # refused when <id> has another title, or is a group (for an agent)
annals shares --brief                                        # one line per link
annals shares                                                # live links (--all: revoked and expired too)
annals unshare <link-or-token>                               # off at once (any form of the link: page, feedback, share.md…)
```

The link is `<share_base_url>/<token>/`: 128 random bits, `noindex`, `no-referrer`. A document that becomes `private` after the link was made (you tag it, or a new version is published with that tag) leaves the link within about two seconds, unless the link was made with `--allow-private`. Every request is checked against the share’s record (`shares/<token>.json` under the data root), so a file you did not choose is a 404 even beside the shared page, a revoke or an expiry takes effect on the next request, and references to anything outside the share (an image you left out, a link to another annals page or to anything else on your annals’ host, an annals id in the text) are removed from every text file before it is sent (markdown, html, plain text, svg). A linked page you tick goes with the files it shows, not every file beside it. The password is a gate on the link, not an account: at least 8 characters, stored hashed (stdlib scrypt), with attempts limited per client and per link, and a correct one earns a cookie scoped to that link. Links are read-only and last 7 days unless you say otherwise. A document tagged `private` (by you or by its publisher), or a group or chosen linked page holding one, is refused unless you pass `--allow-private` (the API’s `allow_private`; the Share sheet offers *Share it anyway*), and then the CLI warns which documents it reached.

**Keys and tokens.** With the `scan` extra (`pip install 'annals[scan]'`, which brings in [openloops](https://github.com/addaix/openloops)’ scanner), every text file of a page is looked at for what looks like a key or a token. `annals publish` says so in a warning that names the file, the line and the kind, never the value, and publishes the page (one with a key in its title, or in the name of the file, is published as “Untitled”, since a title is in the link; a tag with one is left out). What would open one to others is refused until you pass `--allow-keys` (the API’s `allow_keys`; the Share sheet asks, and this question is apart from the one about `private`): a share link, a new version of a page that a live link opens (published, or copied over it; through an outbox, where nobody can see whether a link does, any new version), a copy to a room and a page published in one. An earlier version that holds one is always left out of a copy to a room. In a room, a title that may hold one is refused when a group is made or renamed or a page renamed, as is a page’s new title under a live link; as far as keys go, several pages published there go together or not at all (but standard input goes in its turn); and a new version says when the one it replaces, which readers can still open, looks like it holds one. Your own annals hears only of what is likely a key; where others read it, doubtful ones count too (a password in a link, a line that sets a secret). A few well-known example keys never count. A scan finds known forms of keys, not every secret. What was not read is named where others read it: a file that is no text (a picture, audio, a PDF, an archive), and one that is too large, unreadable, or that the time did not reach. A read token is not asked about: it is for an agent of your own. Without the extra nothing is looked at, and a share says so. `annals.keys` holds the limits and the two thresholds; `Shares(scan=...)` takes any function from a text to `(kind, offset)` pairs.

**A page made from others follows them.** A combined document or an overview carries the text of what it was made from, so a share link and a read token follow one rule: while one of those is in the bin, or `private`, or its record cannot be read, what was made from it is closed too (`--allow-private` lifts `private` only). Restore the page and it opens again; or combine the others again, which leaves out the one in the bin. Once that page is deleted for good, a combined document that holds its text stays closed; an overview, which has a text of its own, stays closed only if the page was `private` or `noindex` (delete the overview too if it should go). A copy of a combined document that an earlier version of annals made, without its sources, is closed until it is copied again. No link opens a page that was deleted for good, also if it is copied back under its id: share it again.

**One link, readable by people and agents.** The page a link opens is the shared text itself, rendered on the server, with no script: markdown rendered, a group’s documents one after another, audio and video with the browser’s players. A document that is an html page is served as itself, sandboxed, with its own scripts running as on your page (a canvas viewer stays interactive): only the references outside the share are taken out of its markup, never out of its script or a long inline image. So a person, NotebookLM, a link preview or `curl` all read the document, not only its title. The script viewer (galleries, downloads) is a link away (`<link>/?viewer`). The same link also answers as one file, under the same token, expiry, password and revocation:

| form     | address                                                                    | give it to                                                                     |
|----------|----------------------------------------------------------------------------|--------------------------------------------------------------------------------|
| page     | `<link>/` (a group: every document, in order); `<link>/d/<id>` one of them | a person, NotebookLM or any web reader                                         |
| Markdown | `<link>/share.md`; `<link>/d/<id>.md`                                      | an agent: the whole share as one text                                          |
| PDF      | `<link>/share.pdf`; `<link>/d/<id>.pdf`                                    | someone who wants the images in one file, or an upload (needs the `pdf` extra) |

The page names the other two in `<link rel="alternate">`, `annals share` prints all three, and the Share sheet offers them under “Same link as Markdown or PDF”.

**Links that collect feedback.** `annals share <id> --feedback` (the Share sheet’s *Collect feedback*) makes a link whose readers can highlight passages and comment, with no account: hand over `<link>/feedback` (what `annals share` prints first). It sends them to an [annoquest](https://github.com/i2mint/annoquest) viewer that frames the shared page; their comments are saved as they type and sent to the viewer’s server, so a closed tab or a dropped connection loses nothing. Each reviewer sees only their own comments unless the link is made with `--discuss` (*Reviewers see each other’s comments*), which puts every reader of the link in one discussion. The page itself is the same page: same filter, password, expiry and revocation; it also loads the viewer’s small in-page agent, which highlights and reports the reader’s selection, and may be framed by the viewer, and nothing else. A script-free page (markdown) runs that agent sandboxed, never as the share’s host. The share server needs to know the viewer and its own public address: `mk_share_api(feedback=feedback_settings(viewer="https://.../annoquest/"), public_base="https://.../shared")`, or `ANNALS_FEEDBACK_VIEWER` and `ANNALS_SHARE_BASE_URL` (never the request’s Host, which a client chooses); the viewer’s link is signed with its own secret, so the share server must be able to read the viewer’s data directory (`ANNOQUEST_SERVER_DATA_DIR`) and import `annoquest_server`. Without them, `/feedback` says comments are not available and the page still opens. Two limits, for now: a feedback link has no password (the viewer frames the page from its own site, where a sandboxed page’s requests do not carry the unlock cookie); and comments are the viewer’s, so revoking the link ends the page but not a discussion already under way, and the viewer’s token covers the share host rather than this one page (i2mint/annoquest#42).

**A notice when readers comment.** Set `ANNALS_NOTIFY=notices` where the server runs, with the [notices](https://github.com/thorwhalen/notices) package installed and set up for the server’s user: it holds the channel and its secret (an ntfy topic in `NTFY_TOPIC`, a macOS banner, …) and keeps its record of what it sent under that user’s home. The server then checks the feedback shares every five minutes (`ANNALS_NOTIFY_EVERY`, in seconds) and sends one line, *3 new comments on a feedback share*, at most once per share an hour; comments that arrive within the hour are told in the next one, and a comment deleted while another is written still leaves the new one told. The notice leads to your Shares page (`base_url`) and never carries a title, a comment or the link’s token. The comments are kept under the share page’s public address, so the server needs it (`ANNALS_SHARE_BASE_URL`, `annals configure --share-base-url`, or a public `base_url`); with only this machine’s address, notices stay off and the log says why. What was told is kept in `feedback-seen.json` under the data root, so a restart repeats nothing; a share made before notices were switched on is counted from what it had then. Only live links are checked: once a link is revoked or expired, comments made in the viewer afterwards are not told. `mk_api(notify=...)` takes any `(key, title, message, url)` callable instead (`False`: none), and `annals.feedback_notice.check` is the one check, for a timer of your own.

Where the links are served:

- **Standalone** (`annals serve`): at `/annals/shared/<token>/`, outside the login, with nothing to configure.
- **Inside an app platform**: the share server must be reachable without the platform’s login, so run it as its own public app and tell annals where it is:

```python
# server.py of a second, PUBLIC app (the owner's app keeps its login)
from annals.share_api import mk_share_api
app = mk_share_api(data_dir="/root/.local/share/annals")
```

then set `ANNALS_SHARE_BASE_URL` (or `annals configure --share-base-url ...`, or `mk_api(share_base_url=...)` for the owner’s page) to that app’s public URL. Until it is set, shares are made but carry no link. `mk_share_api` takes `rate_limiter=` and `link_failure_limiter=` (anything with `allow(key) -> bool`, such as heed’s Redis limiter; the defaults count per process), `trusted_proxies=` (whose `X-Forwarded-For` names the client; loopback by default) and `private_hosts=`; the password `hasher` is a keyword of `annals.share.Shares` (argon2, or anything with `hash`/`verify`).

## Downloads

Every markdown page offers two downloads made by the server, under **One file** and under **⋯ More**: **Markdown (.md)** and a titled **PDF** with the images inside (audio, video and other files appear as a link to the resource). Both are named after the title (`quarterly-report-q3.pdf`) and are served under the same rules as the page: the owner’s login, or a share link’s scope (a recipient gets the filtered text and only the files the link includes). The PDF needs `pip install "annals[pdf]"` (WeasyPrint, which uses Pango; `annals[server]` includes it); without it the PDF action answers with that hint. Pages (`/d/<id>`) are drawn in the browser by `app.js`, so a page that gains an action gains it for every existing document.

A markdown page also opens **as a web page of its own** (**⋯ More → Open as web page**, `/api/annals/export/<id>?format=html`): the rendered text with its images inside, no script, no annals page around it, and the same **↓ PDF** button every annals-made html page carries, pointing at the PDF above. That is the link to open full page or send on; **Open raw** still gives the markdown itself.

## One file from many: Markdown, PDF or a web page

**One file** (on a group, a selection or one document) combines the picked documents’ files into a single file and lets you choose its format: **Markdown** (shown, with **Copy Markdown**, **Download .md** and **Open as text**), **PDF** (with a bookmark for each file) or a **Web page** (one self-contained `.html`). Audio and video cannot be part of a document; they are listed as left out, each with the reason, and so is a file that cannot be read (a damaged or password-protected PDF) while the others still go in. It is made on each request and never stored. A share link has the same button, built from the share’s filtered text and only the files it includes.

| input                                 | to Markdown                     | to web page / to PDF                                                                  |
|---------------------------------------|---------------------------------|---------------------------------------------------------------------------------------|
| markdown                              | as it is                        | rendered, the document’s images inside                                                |
| html                                  | converted (needs `markdownify`) | its structure and words; scripts, styles, frames, forms and remote images are dropped |
| text (`.txt`, `.json`, `.csv`, code…) | a code block                    | a preformatted block                                                                  |
| PDF                                   | its text (a scan has none)      | web page: its text; PDF: its pages, joined as they are                                |
| image                                 | not supported                   | a figure / a page of its own                                                          |

An image or a text file that sits in a document with pages (markdown, html, a PDF) belongs to that document, not a section of its own: a report and its figures combine as the report. Files are arranged with numbered names first, in numeric order, then the rest in the documents’ order.

```bash
annals aggregate <group-or-doc-id-or-link> > all.md                    # Markdown, from a shell
annals aggregate <id> --format pdf --output all.pdf                     # a PDF needs --output
annals aggregate <id> --format html --output all.html
annals aggregate <id> --order given --demote 0 --no-toc --keep-wraps   # Markdown options
```

The libraries behind each pair load only when it is used: PDF pages need WeasyPrint (which uses Pango), joining and reading PDFs need `pypdf` and `pdfdol`, html to Markdown needs `markdownify`. `pip install "annals[pdf]"` installs them all; a missing one stops the job before it starts, naming the library and the command. The API is `GET /groups/<gid>/aggregate?format=md|html|pdf` and `GET /aggregate?doc=<id>&doc=<id>` (`&download=1` to save, `&demote=`), `GET /<token>/aggregate` on the share server, and `GET /combine/formats` for what can be made; the response carries `X-Annals-Sections` (files that went in) and `X-Annals-Skipped` (percent-encoded JSON: which were left out and why).

A new pair (say docx to PDF) is one function in `annals/combine.py`, and every surface above learns it:

```python
from annals.combine import register

@register("docx", "pdf", requires=("some_module",))
def docx_to_pdf(item, ctx):          # item.text(), item.data(), item.rel; return the part for the format
    ...
```

```python
from annals.aggregate import aggregate_markdown        # the text mechanism, no documents involved
aggregate_markdown({"notes.md": "# Notes", "01-intro.md": "Hello"}, title="Bundle", demote=1)
```

`aggregate_markdown` takes `(path, text)` pairs and knows nothing of annals: `order=` (`numbered_first` by default, `None` for the order given, or any `paths -> paths` callable), `demote=`, `unwrap=`, `toc=`. The Markdown file has the title, a table of contents, and one `##` section per file named after its path (`Report/01-intro.md`); each file’s headings go one level down and hard-wrapped lines are joined. Footnotes are renamed per file so they do not collide, and a code block a file leaves open is closed at the end of its section. Relative links and images keep their paths, so they do not resolve inside the combined Markdown.

## A group’s documents as separate notebook sources

To take a group into a notebook (NotebookLM, now Gemini Notebook) with each document as its own source, open the group, tick the documents (none ticked means all), tap **Share**, choose **A link per document** and when the links expire (in 1 day by default), and tap **Make N links**. You get one link per page, each with its own copy button; tap **Copy all N links**, then in the notebook choose Add source → Website and paste: the notebook makes one source of each link, named after the document.

The links are an ordinary share of just those documents (no password, since the notebook cannot type one): unguessable, filtered like every shared text, and revocable with **Turn these links off** or under the **Shares** tab. The notebook keeps its own copy once a link is added, so turning the links off afterwards does not remove the sources. Each link is a plain web page with no script (`<share link>/source/<doc id>/<file>`); markdown is rendered on the server, images, audio and PDFs get no link (a notebook takes those only as uploads). Why links and not a zip or a download: `misc/docs/notebook-sources.md`.

The API: `GET /shares/<token>/sources` (the owner’s) or `GET <share link>/sources` (the recipient’s) lists `{title, url}` per page; `GET /groups/<gid>/aggregate?doc=<id>&doc=<id>` combines only those documents.

## Other folders, search, filters and tags

Name extra folders when you mount the API, and they appear beside the published documents, each in its own section (`/annals/s/<name>`) and in `/annals/all`:

```python
app = mk_api(data_dir="~/.local/share/annals", sources={"ledgers": "~/.local/share/crowsnest/ledger"})
```

or, with no code, `ANNALS_SOURCES="ledgers=~/.local/share/crowsnest/ledger"` (several: comma-separated). A folder is read in place and never written: its files are listed newest first with their age, markdown renders, html is framed, the rest shows by its kind, and a sub-folder’s files count as written by the sub-folder’s name. Hidden files and caches are skipped.

**Per-machine mirrors.** `ANNALS_SOURCES="ledger-hosts=hosts:/srv/ledger-hosts"` (in Python, `sources={"ledger-hosts": annals.sources.HostMirrors(path, name="ledger-hosts")}`) lists each `<path>/<machine>/` folder as a source of its own, `ledger-hosts-<machine>`, titled “Ledger hosts: ”: the folder name is the machine, so two machines holding a session of the same name stay two entries. A machine’s page says when it last pushed, read from the `_mirror.json` the pusher keeps in its folder (`{"machine", "pushed_at", "files"}`; the file is not listed as an item), so a ledger is never read as current on a machine that stopped pushing; the API’s rows and `/sources` carry `machine` and `pushed_at`. The folders are looked at again on every listing: a machine that starts pushing appears without a restart. A folder name that is not already lowercase letters, digits, `-` and `_` gets a short hash in its source name, so no two machines share one; renaming a machine’s folder makes it a new source (its tags stay with the old name). A push time that is not a valid ISO time, or is in the future, is not shown.

On every list:

- **Search** matches every word, case-insensitively, against titles, tags, sessions, excerpts and the full text of markdown and text files (on the server; the matching passage shows under the title).
- **Filters** are one button per family (source, kind, session, date, tag, read). Checked values within a family are alternatives (“any of”), families combine (“and”), the counts are what each choice would give now, and the active filters show as removable chips. The filters and the search are in the URL, so Back undoes a filter and a link reproduces the view.
- **Unread.** Opening a document’s page records it for you (one file per reader on the server, `annals.opened`; `mk_api(opened=None)` keeps none). A document you have not opened since it was published is marked **unread**, one with a new version since you last opened it **changed since read**, and the **Read** filter shows either kind. Documents published before your first open count as read, so turning this on does not mark every older report.
- **Answers.** An html page that ends in a result (a test run on a phone, a form) can send it back: its script posts `{annals: "answer", id, about, text}` to the page around it, which keeps the text with the document under the reader’s login and answers `{annals: "answer-kept", id, ok}` (`annals.answers`; `mk_api(answers=None)` keeps none). Whoever published the page reads it with `annals answers <link>`, and so may every reader who can open the document on this server. A share and a room keep none.
- **Tags**: add or remove them on any item’s page; they save as you go. They are stored apart from the items, in one file under the data root (`tags/tags.json`), so a ledger is never touched; on a published document they replace the tags the publisher gave. A comma separates two tags. If that file is damaged, or was and a copy of it still lies beside it (`tags.json.damaged`, `.damaged.2`…), shares, read tokens, copies (but for `--allow-private` to a room) and index records are refused until you put its tags back in `tags.json` and move the copy away: without them nothing says what is private.

The API behind it: `GET /items?q=&source=&trash=` → `{data, total}`, `GET /items/<source>:<id>`, `PATCH /items/<source>:<id>` with `{"tags": [...]}`, `GET /tags`, `GET /sources`, and `GET /files/<source>/<path>` for a folder’s raw files. The page reaches items through [`@zodal/store-http`](https://www.npmjs.com/package/@zodal/store-http)’s provider (vendored; rebuild with `misc/vendor/build.sh`).

To find a document by meaning (“when does the last bus leave” finds “Evening timetable for the harbour line”), install `annals[meaning]`, register the records for `ir` once (`annals.records`, see its docstring; `title_records` gives titles only, and works from a machine that only publishes), keep the corpus fresh with `ir maintain`, and start the server with `ANNALS_SEARCH_CORPUS=annals`. Words still match as before; without the corpus, search is by words alone.

## Python API

```python
from annals import DocStore, publish
meta = DocStore("~/.local/share/annals").publish("report.md", tags=["q3"])
publish(["report.md"], tags="q3")["url"]          # same, through the configured target
```

`annals.api.mk_api(...)` is the mountable API; `annals.api.mk_app(data_dir=..., authorizer=...)` the standalone app. Both take `sources=` (name → folder path, or any `annals.sources.Source`) and `tags=` (any `MutableMapping` from item key to tag list; default `JsonTagStore`). `annals.catalog.Catalog` is the facade they stand on: every source’s rows as one list, searched, with the owner’s tags.

## Design notes

Flat store with tags and groups, not a hierarchy: agents from many projects do not share one, and every placement decision costs tokens. A document is `docs/<id>/meta.json` plus its files; the bin is `trash/<id>/`; `purged/` keeps, for a document deleted for good that was withheld or made from others, the tags and sources that what was made from it is judged by; a group is `groups/<gid>.json`. Ids are `YYYYMMDD-HHMMSS-<slug>-<4 hex>`, so a listing is already in time order and a URL says what it points to. The transport is a seam (`annals.target`): local directory, ssh, and later an http ingest endpoint. More in `misc/docs/design.md`.

## Skills

```bash
gh skill install thorwhalen/annals annals-publish
```

The skill also ships inside the package at `annals/data/skills/annals-publish/`.
