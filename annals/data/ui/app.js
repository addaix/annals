/* annals: the page. One file, no build. Routes by path under BASE (window.ANNALS.base):
   BASE/               the published documents: full-text search, facets, sort, newest first
   BASE/s/<source>     the same list over another source (BASE/s/ledgers: the crowsnest ledgers)
   BASE/all            every source at once
   BASE/i/<source>/<p> one file of a folder source (a ledger), rendered by its kind
   BASE/d/<id>         one document: markdown (rendered, with a source toggle), html (framed),
                       image, video, audio, pdf (inline), or a folder (gallery + file list)
   BASE/d/<id>?f=<p>   one file of a document, shown by its kind, with prev/next
   BASE/g/<gid>        a group: one URL for a set of documents
   BASE/trash          the recycle bin: restore, or delete forever
   BASE/shares         the shares the owner made ("Shares"): copy, or revoke
   BASE/highlights     every passage you kept (annals.highlights), searchable; a row opens
                       its page on the passage. BASE/d/<id>?h=<highlight> is that address
   BASE/audio          every spoken overview, searchable, by what you have heard of it
                       (not started, in progress, done); progress is kept per reader on the
                       server (annals.listening), so it follows you to every device
   Acting on documents is one model on a group and on a document: pick documents (a group's
   ticked cards, all of them when none is ticked; a document page is a pick of one), then
   one of three results, each in one sheet: Share (one link for a person, with expiry and
   password, or a link per document for a notebook; annals.share,
   annals.notebook), One file (the files as one Markdown, PDF or web page; annals.combine) and Listen (a
   spoken review of one, of all together, or one each; annals.overview). Actions that need
   no choosing are under More. The same file is the recipient's page: the share server sets
   window.ANNALS.share, BASE and API to the link, and the page then shows only what the
   share includes, without the owner's controls (its group keeps One file).
   The API lives at window.ANNALS.api (standalone: BASE/api; on enlace: /api/<app>). Items
   (every source's rows, and their tags) are read and patched through @zodal/store-http's
   provider, vendored at API/ui/vendor/, so the storage behind them can change without
   touching this page. Filters live in the URL: ?q=words&kind=md&session=a&date=7d&tag=x.  */
(function () {
  "use strict";
  var CFG = window.ANNALS || {};
  var BASE = (CFG.base || "/" + (location.pathname.split("/")[1] || "annals")).replace(/\/$/, "");
  var API = (CFG.api || BASE + "/api").replace(/\/$/, "");
  /* A document's frame: the same flags as the server's RAW_SANDBOX_FLAGS (annals/api.py; a
     test holds them equal). Escaping popups is what lets a link open a site that refuses
     sandboxed tabs (claude.ai). */
  var FRAME_SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-top-navigation-by-user-activation allow-forms allow-modals allow-downloads";
  var NAME = CFG.title || "annals";
  var SHARE = CFG.share || null;   /* set when this page is a share link's, for a recipient */
  var PREFS = false;   /* the server keeps each reader's settings (annals.prefs; told by /sources) */
  var LINKS = [];  /* the owner's other pages, from the config file (told by /sources): a row of links */
  var READER = false;  /* a room (mk_api(room=True), told by /sources): reading only, no owner controls */
  var HIGHLIGHTS = false;  /* readers' highlights are kept here (told by /sources) */
  var OPENED = false;  /* the documents each reader opened are recorded (annals.opened; told by /sources) */
  var ANSWERS = false;  /* what a page sends back is kept (annals.answers; told by /sources) */
  var UI = (CFG.ui || API + "/ui").replace(/\/$/, "");
  var app = document.getElementById("app");
  var toastEl;
  var MEDIA_SLOW_MS = 3000;
  var GALLERY_PAGE = 120;
  var LIST_PAGE = 60;
  var HL_HITS_SHOWN = 5;  /* highlight matches shown above a search's documents */
  var SEARCH_DEBOUNCE_MS = 300;
  var LIST_REUSE_MS = 60000;   /* Back to a list re-filters what was loaded, no refetch */
  var FACET_SHOWN = 8;         /* values shown before "Show all" */
  var FACET_FILTER_AT = 12;    /* a family this long gets a type-ahead box */
  var ERROR_TOAST_MS = 4000;   /* how long a failure stays up */
  var GROUP_TITLE_MAX = 200;   /* the server's longest group title (annals.store.MAX_GROUP_TITLE) */
  var TITLE_SUGGEST_MAX = 120; /* how much of a document's title a suggested group name keeps */

  /* -------- helpers ------------------------------------------------------------- */
  function h(tag, attrs, children) {
    var el = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      if (k === "class") el.className = attrs[k];
      else if (k === "html") el.innerHTML = attrs[k];
      else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), attrs[k]);
      else if (attrs[k] !== null && attrs[k] !== undefined && attrs[k] !== false) el.setAttribute(k, attrs[k]);
    });
    (children || []).forEach(function (c) {
      if (c === null || c === undefined) return;
      el.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    });
    return el;
  }
  function api(path, opts) {
    return fetch(API + path, Object.assign({ credentials: "same-origin" }, opts || {})).then(function (r) {
      if (r.status === 401) { if (SHARE) location.reload(); else toLogin(); throw new Error("login"); }
      if (!r.ok) return r.json().catch(function () { return {}; }).then(function (b) { var e = new Error(b.detail || r.statusText); e.status = r.status; e.allow = b.allow; e.reason = b.reason; throw e; });
      return r.json();
    });
  }
  function toLogin() { location.href = "/auth/login?login_required=1&next=" + encodeURIComponent(location.pathname + location.search); }
  function encPath(rel) { return rel.split("/").map(encodeURIComponent).join("/"); }
  function rawUrl(id, rel) { return API + "/raw/" + id + "/" + encPath(rel); }
  /* A markdown document as a download made by the server (annals.export): the same access
     as the page, the same filtered text on a share link. `base` lets the PDF link its media. */
  function exportUrl(id, fmt, file) {
    return API + "/export/" + id + "?format=" + fmt + (file ? "&file=" + encodeURIComponent(file) : "") + "&base=" + encodeURIComponent(new URL(API, location.href).href.replace(/\/$/, ""));
  }
  function filesUrl(source, rel) { return API + "/files/" + encodeURIComponent(source) + "/" + encPath(rel); }
  function itemHref(r) { return r.source === "published" ? BASE + "/d/" + r.id : BASE + "/i/" + encodeURIComponent(r.source) + "/" + encPath(r.id); }
  function scopeHref(scope) { return scope === "published" ? BASE + "/" : scope === "all" ? BASE + "/all" : BASE + "/s/" + encodeURIComponent(scope); }
  function thumbUrl(id, rel, w) { return API + "/thumb/" + id + "/" + encPath(rel) + "?w=" + w; }
  /* The same file as a download: the server answers with Content-Disposition: attachment,
     so it saves even where a viewer (a phone's PDF frame, a video tag) would show it. */
  function downloadUrl(url) { return url + (url.indexOf("?") < 0 ? "?" : "&") + "download=1"; }
  function downloadLink(url, name, cls) { return h("a", { class: cls || "btn", href: downloadUrl(url), download: basename(name) }, ["Download"]); }
  function fileUrl(id, rel) { return BASE + "/d/" + id + "?f=" + encodeURIComponent(rel); }
  /* Going somewhere is a new history entry; refining the current view replaces it.
     Each entry remembers the view it was reached from (`from`, and `fromLabel` to name it)
     so the page can offer its own Back: a home-screen app or a tab opened from a link has
     no browser Back button. A replaced entry keeps the origin of the one it replaces. */
  var viewLabel = "";
  /* A share link's plain page is its text; the viewer is ?viewer (annals.share_page), so
     the viewer's own addresses keep it, and a reload or a copied address stays in it. */
  function inViewer(path) {
    if (!SHARE || /[?&]viewer(=|&|$)/.test(path)) return path;
    var hash = path.indexOf("#") < 0 ? "" : path.slice(path.indexOf("#"));
    path = hash ? path.slice(0, path.indexOf("#")) : path;
    return path + (path.indexOf("?") < 0 ? "?" : "&") + "viewer" + hash;
  }
  function go(path, replace) {
    path = inViewer(path);
    if (path === location.pathname + location.search) return route();
    /* Back to a list returns to the same place in it: remember the scroll and how many
       rows were shown on the entry being left */
    var st = history.state || {};
    if (!replace) history.replaceState(Object.assign({}, st, { scrollY: window.scrollY, shown: listShown }), "");
    var origin = replace ? { from: st.from, fromLabel: st.fromLabel } : { from: location.pathname + location.search, fromLabel: typeof viewLabel === "function" ? viewLabel() : viewLabel };
    history[replace ? "replaceState" : "pushState"](origin, "", path);
    route();
  }
  /* A link up to `path` that steps back when `path` is the entry underneath, so that page's
     own Back still leads where it led before (a file viewer up to its document). */
  /* a long name cut in the middle, so its end (the extension, a number) stays readable */
  function middleCut(name, max) {
    if (name.length <= max) return name;
    var tail = Math.ceil((max - 1) / 2);
    return name.slice(0, max - 1 - tail) + "…" + name.slice(-tail);
  }
  function upTo(path, text, cls, label) {
    return h("a", { href: path, class: cls || null, "aria-label": label || null, title: label || null, onclick: function (e) {
      if (e.metaKey || e.ctrlKey) return;
      e.preventDefault();
      if ((history.state || {}).from === path) history.back(); else go(path);
    } }, Array.isArray(text) ? text : [text]);
  }
  /* "‹ <where you were>": the previous view exactly as it was left (its filters, search and
     scroll), through history.back(); reached from outside annals (a pasted link), the
     view's parent instead. */
  function backLink(parentHref, parentLabel) {
    var st = history.state || {}, inApp = !!st.from;
    var href = inApp ? st.from : parentHref, label = (inApp ? st.fromLabel : parentLabel) || "Back";
    return h("nav", { class: "back", "aria-label": "Back" }, [h("a", { href: href, onclick: function (e) {
      if (e.metaKey || e.ctrlKey) return;
      e.preventDefault();
      if (inApp) history.back(); else go(href);
    } }, ["‹ " + label])]);
  }
  function link(path, text, cls) {
    return h("a", { href: path, class: cls || null, onclick: function (e) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); go(path); } }, [text]);
  }
  function when(iso) {
    if (!iso) return "";
    var d = new Date(iso), now = new Date(), diff = (now - d) / 1000;
    var hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    if (diff < 60) return "just now";
    if (diff < 3600) return Math.round(diff / 60) + " min ago";
    if (d.toDateString() === now.toDateString()) return "today " + hm;
    var y = new Date(now); y.setDate(now.getDate() - 1);
    if (d.toDateString() === y.toDateString()) return "yesterday " + hm;
    return d.toLocaleDateString([], { month: "short", day: "numeric" }) + (d.getFullYear() !== now.getFullYear() ? " " + d.getFullYear() : "") + " " + hm;
  }
  /* How old something is, in the largest unit that fits: "5 min ago", "3 d ago". */
  function age(iso) {
    if (!iso) return "";
    var s = (Date.now() - new Date(iso)) / 1000;
    if (s < 60) return "just now";
    var units = [[60, "min"], [3600, "h"], [86400, "d"], [604800, "wk"], [2629800, "mo"], [31557600, "y"]], u = units[0];
    units.forEach(function (x) { if (s >= x[0]) u = x; });
    return Math.floor(s / u[0]) + " " + u[1] + " ago";
  }
  function ageEl(iso) { return h("span", { class: "age", title: when(iso) }, [age(iso)]); }
  function size(n) { return n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(0) + " KB" : (n / 1048576).toFixed(1) + " MB"; }
  /* says why an action failed; a 401 is already taking the person to the login page */
  function failToast(e) { if (e.message !== "login") toast("That did not work: " + (e.message || e), ERROR_TOAST_MS); }
  function toast(msg, ms) {
    if (!toastEl) { toastEl = h("div", { class: "toast", role: "status" }); document.body.appendChild(toastEl); }
    toastEl.textContent = msg; toastEl.classList.add("show");
    clearTimeout(toastEl._t); toastEl._t = setTimeout(function () { toastEl.classList.remove("show"); }, ms || 1600);
  }
  /* The old way to copy: select a hidden textarea and ask the browser to copy it. An
     editable one at 16px, because iOS Safari selects nothing in a read-only one and
     zooms on a smaller font; inputmode none keeps its keyboard down. */
  function copyByCommand(text) {
    var ta = h("textarea", { class: "copy-buffer", inputmode: "none", "aria-hidden": "true", tabindex: "-1" }, [text]);
    document.body.appendChild(ta);
    var ok = false;
    try { ta.focus(); ta.select(); ta.setSelectionRange(0, text.length); ok = document.execCommand("copy"); } catch (e) { ok = false; }
    ta.remove();
    return ok;
  }
  /* Selects all of a field's text so the device's own Copy can take it. iOS selects nothing
     in a read-only field, so the flag is lifted until the field loses focus (inputmode none
     keeps the keyboard down). True only when something really is selected. */
  function selectAll(el) {
    if (el.readOnly) {
      var mode = el.getAttribute("inputmode");
      el.readOnly = false; el.setAttribute("inputmode", "none");
      el.addEventListener("blur", function () { el.readOnly = true; if (mode === null) el.removeAttribute("inputmode"); else el.setAttribute("inputmode", mode); }, { once: true });
    }
    try { el.focus(); el.select(); el.setSelectionRange(0, el.value.length); } catch (e) { return false; }
    return el.selectionEnd - el.selectionStart > 0;
  }
  /* Copies inside the tap that asked for it (iOS Safari refuses a clipboard write that
     waited on the network, so the text must already be here): the clipboard API, else
     the old way. When both fail, `selectEl` (a textarea on the page holding the same
     text) is selected, so the device's own Copy finishes the job. */
  /* Resolves to how it went: "copied", "selected" (the device's Copy must finish it) or
     "failed"; says so in a toast unless `opts.quiet` (the copy button answers on itself). */
  var COPY_SAYS = { copied: "Copied", selected: "Selected: use Copy from your device's menu", failed: "Could not copy" };
  function copyText(text, selectEl, opts) {
    var quiet = opts && opts.quiet;
    function done(how) { if (!quiet) toast(COPY_SAYS[how], how === "copied" ? 1600 : 4000); return how; }
    function byHand() {
      if (copyByCommand(text)) return done("copied");
      var el = typeof selectEl === "function" ? selectEl() : selectEl;
      return done(el && selectAll(el) ? "selected" : "failed");
    }
    if (navigator.clipboard && navigator.clipboard.writeText && window.isSecureContext !== false) {
      return navigator.clipboard.writeText(text).then(function () { return done("copied"); }, byHand);
    }
    return Promise.resolve(byHand());
  }

  /* -------- the copy control: one button for every value worth copying -------------- */
  /* A link, a list of links, a password, a code block, combined text: each gets the same
     control. It copies inside the tap (see copyText) and answers on itself (tw-frontend-ux
     principle 1): pressed at once, then a check and "Copied" for COPIED_MS, announced to
     screen readers, a short buzz where the device has one. When the device refuses, the
     value's own field is selected so the device's Copy finishes it, and the button says
     "Selected". Icon-only beside a value that is shown (`name` is its accessible label);
     with `label` where the value is not on screen. Waiting to move to @zodal/ui-vanilla as
     the renderer of zodal's `copyable` affordance. */
  var COPIED_MS = 1600, HAPTIC_MS = 12, srStatus;
  function announce(msg) {
    if (!srStatus) { srStatus = h("div", { class: "sr-only", role: "status", "aria-live": "polite" }); document.body.appendChild(srStatus); }
    srStatus.textContent = ""; setTimeout(function () { srStatus.textContent = msg; }, 30);
  }
  /* copyButton(text | () => text, {name, label, primary, field: el | () => el, cls}) */
  function copyButton(text, opts) {
    opts = opts || {};
    var name = opts.name || "Copy", ico = icon("copy"), timer;
    var lbl = opts.label ? h("span", { class: "lbl" }, [opts.label]) : null;
    var btn = h("button", { type: "button", class: "btn copy-btn " + (lbl ? "with-label" : "icon-only") + (opts.primary ? " primary" : "") + (opts.cls ? " " + opts.cls : ""),
      "aria-label": lbl ? null : name, title: name, "data-state": "idle" }, [ico, lbl]);
    function set(state) {
      clearTimeout(timer);
      btn.setAttribute("data-state", state);
      ico.innerHTML = svgPath(state === "copied" ? "check" : "copy");
      var said = state === "copied" ? "Copied" : state === "selected" ? "Selected" : null;
      if (lbl) lbl.textContent = said || opts.label; else btn.setAttribute("aria-label", said || name);
      if (state !== "idle") timer = setTimeout(function () { set("idle"); }, state === "copied" ? COPIED_MS : 2 * COPIED_MS);
    }
    btn.addEventListener("click", function () {
      var value = typeof text === "function" ? text() : text;
      if (value === null || value === undefined || value === "") return toast("Nothing to copy yet");
      return copyText(String(value), opts.field, { quiet: true }).then(function (how) {
        set(how);
        if (how === "copied") {
          announce(opts.copied || "Copied");
          try { if (navigator.vibrate) navigator.vibrate(HAPTIC_MS); } catch (e) { /* no buzz: the button already said it */ }
        } else toast(COPY_SAYS[how], 4000);
      });
    });
    return btn;
  }
  /* A value shown in full, selectable by hand, with its copy button beside it. */
  /* copyField(value, {name: what the field holds, copyName: the button's label, copied}) */
  function copyField(value, opts) {
    opts = opts || {};
    var field = h("input", { type: "text", readonly: "", value: value, class: "copy-value", spellcheck: "false", autocomplete: "off",
      "aria-label": opts.name || "Value", onfocus: function (e) { e.target.select(); } });
    return h("div", { class: "copy-field" + (opts.cls ? " " + opts.cls : "") }, [field, copyButton(value, { name: opts.copyName || "Copy", field: field, copied: opts.copied })]);
  }
  /* Every code block in `root` (a rendered page, a source view) gets a copy button. */
  function withCodeCopy(root) {
    [].forEach.call(root.querySelectorAll("pre"), function (pre) {
      var up = pre.parentElement;
      if (!up || up.classList.contains("code-wrap") || up.closest("pre")) return;
      /* a whole document in one block (the source view): the button stays in sight as it scrolls */
      var whole = pre.classList.contains("source");
      var wrap = h("div", { class: "code-wrap" + (whole ? " whole" : "") });
      up.insertBefore(wrap, pre);
      var btn = copyButton(function () { return pre.getAttribute("data-loading") === null ? pre.textContent : ""; }, { name: whole ? "Copy all the text" : "Copy code", cls: "code-copy" });
      if (whole) { wrap.appendChild(btn); wrap.appendChild(pre); } else { wrap.appendChild(pre); wrap.appendChild(btn); }
    });
    return root;
  }
  /* Pressed at once, on every button and menu row (principle 1): the state is set on
     pointerdown, before any work, and cleared when the finger lifts or slides off. */
  var PRESSABLE = "button, .btn, .menuitem, [role=menuitem]";
  function unpress() { [].forEach.call(document.querySelectorAll("[data-pressed]"), function (el) { el.removeAttribute("data-pressed"); }); }
  document.addEventListener("pointerdown", function (e) {
    var el = e.target.closest && e.target.closest(PRESSABLE);
    if (el && el.getAttribute("aria-disabled") !== "true" && !el.disabled) el.setAttribute("data-pressed", "");
  }, true);
  ["pointerup", "pointercancel", "lostpointercapture", "dragstart", "visibilitychange"].forEach(function (t) { document.addEventListener(t, unpress, true); });
  window.addEventListener("pageshow", unpress);
  window.addEventListener("blur", unpress);
  function kindBadge(kind) { return h("span", { class: "kind " + kind }, [kind]); }
  function sourceText(src) { return src ? [src.session, src.host].filter(Boolean).join(" @ ") : ""; }
  function basename(rel) { return rel.split("/").pop(); }
  function dirname(rel) { var i = rel.lastIndexOf("/"); return i < 0 ? "" : rel.slice(0, i + 1); }

  /* The markdown renderer and its sanitizer load on first use, from the API. Markdown may
     carry raw html, and this page shares its origin with every app on the host, so the
     rendered html always passes through DOMPurify before it touches the page. */
  var markedReady;
  function loadScript(name) {
    return new Promise(function (ok, ko) {
      var s = h("script", { src: UI + "/" + name });
      s.onload = ok; s.onerror = function () { ko(new Error("could not load " + name)); };
      document.head.appendChild(s);
    });
  }
  function withMarked() {
    if (window.marked && window.DOMPurify && window.annalsTables) return Promise.resolve(window.marked);
    markedReady = markedReady || Promise.all([loadScript("marked.min.js"), loadScript("purify.min.js"), loadScript("tables.js")]).then(function () { return window.marked; });
    return markedReady;
  }
  /* Items go through @zodal/store-http's provider (GET /items?q=, GET and PATCH /items/<key>):
     the one place this page knows how items are stored. */
  var storeHttpReady;
  function itemsProvider(opts) {
    opts = opts || {};
    storeHttpReady = storeHttpReady || (window.ZodalStoreHttp ? Promise.resolve() : loadScript("vendor/zodal-store-http.min.js"));
    return storeHttpReady.then(function () {
      return window.ZodalStoreHttp.createHttpProvider({
        baseUrl: API + "/items",
        idField: "key",
        init: { credentials: "same-origin" },
        /* opts.signal lets a caller drop a request nobody waits for any more (a search typed
           past): the provider takes no signal itself, but it takes the fetch it calls */
        fetch: opts.signal ? function (url, init) { return window.fetch(url, Object.assign({}, init, { signal: opts.signal })); } : undefined,
        capabilities: { serverSearch: true },
        toQuery: function (p) {
          var q = new URLSearchParams();
          if (p.search) q.set("q", p.search);
          if (opts.source) q.set("source", opts.source);
          if (opts.trash) q.set("trash", "1");
          return q;
        }
      });
    });
  }
  function viaStore(promise) {
    return promise.catch(function (e) {
      if (e && e.status === 401) { toLogin(); throw new Error("login"); }
      if (e && e.status === 404) throw new Error("Not found");
      if (e && e.status === 422) throw new Error("Refused: " + (String(e.message).split(": ").pop() || "invalid"));
      throw e;
    });
  }
  /* The sources, for the navigation: published first, then folders read in place. */
  var sourcesReady;
  function sources() {
    sourcesReady = sourcesReady || api("/sources").then(function (b) { READER = !!b.room; LINKS = b.room ? [] : (b.links || []); HIGHLIGHTS = !!b.highlights; PREFS = !!b.prefs; OPENED = !!b.opened; ANSWERS = !!b.answers; return b.sources || []; }).catch(function () { sourcesReady = null; return [{ name: "published", title: "Published" }]; });
    return sourcesReady;
  }
  var knownSources = [{ name: "published", title: "Published" }];
  function sourceTitle(name) { var s = knownSources.filter(function (x) { return x.name === name; })[0]; return s ? s.title : name; }

  /* ```mermaid blocks of a rendered markdown file are drawn as diagrams, with mermaid
     (vendor/mermaid, rebuilt by misc/vendor/build.sh), loaded only by a page that has one.
     A document cannot loosen how: its %%{init}%% and frontmatter may not touch the security
     level, the labels (svg text, never html), the theme, its CSS or fonts (mermaid's
     `secure` list). A diagram whose text (its CSS escapes read) asks for anything outside
     the page (a url() not pointing inside the svg, image-set, image(), src()), or longer
     than MAX_DIAGRAM_LINES / MAX_DIAGRAM_CHARS, is refused before mermaid sees it: mermaid
     draws in the live page, so a check after it would come after the fetch. Then the svg
     passes DOMPurify's svg profile, and one whose styles or attributes still reach outside
     (as above, or an at-rule other than @keyframes or @media, or a CSS escape) is refused
     too, never rewritten. A refused diagram stays as code under a line saying why, as does
     one mermaid cannot draw. Diagrams are drawn one at a time, letting the page breathe
     between them, and stop once the reader has moved on; a page draws at most MAX_DIAGRAMS. Source still shows the text as written. Answers
     once every diagram is settled. */
  var mermaidReady, diagramSeq = 0, MAX_DIAGRAMS = 20, MAX_DIAGRAM_LINES = 300, MAX_DIAGRAM_CHARS = 15000;
  var LOCKED_CONFIG = ["htmlLabels", "flowchart", "theme", "themeCSS", "themeVariables", "fontFamily", "darkMode", "look", "handDrawnSeed", "maxEdges", "arrowMarkerAbsolute"];
  function withMermaid() {
    mermaidReady = mermaidReady || loadScript("vendor/mermaid/mermaid.min.js").then(function () {
      var m = window.mermaid, dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
      var secure = ((m.mermaidAPI.getConfig() || {}).secure || ["secure", "securityLevel", "startOnLoad", "maxTextSize", "suppressErrorRendering", "maxEdges"]).concat(LOCKED_CONFIG);
      m.initialize({ startOnLoad: false, securityLevel: "strict", theme: dark ? "dark" : "default", htmlLabels: false, flowchart: { htmlLabels: false },
        fontFamily: "inherit", suppressErrorRendering: true, maxEdges: 200, secure: secure });
      return m;
    });
    mermaidReady.catch(function () { mermaidReady = null; });
    return mermaidReady;
  }
  var OUTSIDE_REF = /image-set|image\s*\(|src\s*\(|cross-fade|element\s*\(|url\s*\(\s*(?!['"]?#)/i;
  var OUTSIDE_STYLE = new RegExp(OUTSIDE_REF.source + "|\\\\|@(?!keyframes\\b|media\\b)", "i");
  /* why a diagram's source is not drawn, or "" (its CSS escapes and entity codes read first) */
  var CONFIG_PART = /%%\{[\s\S]*?\}%%|^\s*---\r?\n[\s\S]*?\r?\n\s*---/;
  function codePoint(hex) { var n = parseInt(hex, 16); return n > 0 && n < 0x110000 ? String.fromCodePoint(n) : ""; }
  function refusedSource(src) {
    if (src.length > MAX_DIAGRAM_CHARS || src.split("\n").length > MAX_DIAGRAM_LINES) return "it is too large to draw here";
    /* a backslash in the config (%%{init}%%, frontmatter) is an escape its JSON or YAML
       parser reads: no diagram needs one there */
    if (/\\/.test((src.match(CONFIG_PART) || [""])[0])) return "it asks for something outside the page";
    /* read the text as mermaid's parsers and CSS will: JSON/YAML escapes, line joins, CSS
       escapes, mermaid's #NN; codes */
    var read = src.replace(/\\(?:x([0-9a-f]{2})|u([0-9a-f]{4})|U([0-9a-f]{8}))/gi, function (m, a, b, c) { return codePoint(a || b || c); })
      .replace(/\\\r?\n\s*/g, "").replace(/\\([0-9a-f]{1,6})\s?/gi, function (m, hex) { return codePoint(hex); })
      .replace(/\\(.)/g, "$1").replace(/#(\d+);/g, function (m, d) { return String.fromCharCode(+d % 0x10000); });
    /* an image shape (A@{ img: ... }) loads while mermaid draws */
    return /\bimg\b\s*["']?\s*:/i.test(read) || OUTSIDE_REF.test(read) ? "it asks for something outside the page" : "";
  }
  function safeSvg(svg) {
    var clean = window.DOMPurify.sanitize(svg, { USE_PROFILES: { svg: true, svgFilters: true }, FORBID_TAGS: ["foreignObject", "a", "image", "use", "feImage"] });
    var t = document.createElement("template"); t.innerHTML = clean;
    var styles = [].map.call(t.content.querySelectorAll("style"), function (el) { return el.textContent; })
      .concat([].map.call(t.content.querySelectorAll("[style]"), function (el) { return el.getAttribute("style"); }));
    var attrs = [].concat.apply([], [].map.call(t.content.querySelectorAll("*"), function (el) {
      return [].map.call(el.attributes, function (a) { return a.name === "style" ? "" : a.value; });
    }));
    if (styles.some(function (css) { return OUTSIDE_STYLE.test(css); }) || attrs.some(function (v) { return OUTSIDE_REF.test(v); }))
      throw new Error("its styles reach outside the page");
    return clean;
  }
  function drawDiagrams(art) {
    var all = [].slice.call(art.querySelectorAll("pre > code.language-mermaid"));
    if (!all.length) return Promise.resolve();
    function failed(code, why) {
      var pre = code.closest("pre"), at = pre.closest(".code-wrap") || pre;
      at.parentNode.insertBefore(h("p", { class: "diagram-failed muted" }, ["This diagram could not be drawn: " + why]), at);
    }
    all.slice(MAX_DIAGRAMS).forEach(function (code) { failed(code, "a page draws at most " + MAX_DIAGRAMS + " diagrams"); });
    var codes = all.slice(0, MAX_DIAGRAMS);
    function breathe() { return new Promise(function (ok) { setTimeout(ok, 0); }); }
    return withMermaid().then(function (m) {
      return codes.reduce(function (prev, code) {   /* one at a time: mermaid renders in one shared sandbox */
        return prev.then(breathe).then(function () {
          if (!art.isConnected) return;   /* the reader moved on (Source, another page) */
          var refused = refusedSource(code.textContent);
          if (refused) return failed(code, refused);
          var id = "annals-diagram-" + (++diagramSeq);
          function tidy() { ["d" + id, id].forEach(function (x) { var el = document.getElementById(x); if (el && !el.closest("figure.diagram")) el.remove(); }); }
          return m.render(id, code.textContent).then(function (r) {
            tidy();
            var pre = code.closest("pre"), at = pre.closest(".code-wrap") || pre;
            var fig = h("figure", { class: "diagram", html: safeSvg(r.svg) });
            at.parentNode.replaceChild(fig, at);
          }).catch(function (e) { tidy(); failed(code, String((e && e.message) || e).split("\n")[0]); });
        });
      }, Promise.resolve());
    }, function (e) { codes.forEach(function (code) { failed(code, String(e.message || e)); }); });
  }
  /* The owner's page loads no picture, video or audio from another site (its content policy
     refuses them, PAGE_CSP): one in a markdown document is shown as a link to it, or as its
     words where it is in a link already. Done in a template, where nothing loads, and before
     the html is made safe. A share's page has its own policy and is left as it is. */
  function outside(url) {
    try { var u = new URL(url, location.href); return /^https?:$/.test(u.protocol) && u.origin !== location.origin; } catch (e) { return false; }
  }
  /* the first address of another site in a srcset: addresses end at a space, since one may hold commas */
  function firstOutside(srcset) {
    var s = srcset || "", each = /[^\s,]\S*/g, m;
    while ((m = each.exec(s))) {
      var end = m[0].length;
      while (m[0][end - 1] === ",") end--;   /* by hand: an expression for it is slow on many commas */
      var url = m[0].slice(0, end);
      if (outside(url)) return url;
      if (end === m[0].length) {   /* no comma yet: a width or density comes first */
        var comma = s.indexOf(",", each.lastIndex);
        if (comma < 0) break;
        each.lastIndex = comma;
      }
    }
    return null;
  }
  function linkOutsideMedia(html) {
    if (SHARE) return html;
    var t = document.createElement("template"); t.innerHTML = html;
    function link(el, kind, src) {
      var said = (el.getAttribute("alt") || el.getAttribute("title") || "").trim() || decode(basename(src.split(/[?#]/)[0])) || src;
      /* the words are drawn by the style sheet: in the text, they would break a highlight across them */
      return el.closest("a[href]") ? h("span", { class: "outside-media", "data-said": said })
        : h("a", { class: "outside-media", "data-said": kind + ": " + said, href: src, target: "_blank", rel: "noopener noreferrer", title: el.getAttribute("title") || src });
    }
    t.content.querySelectorAll("img").forEach(function (img) {
      var box = img.closest("picture"), src = img.getAttribute("src"), set = img.getAttribute("srcset"), gone = null;
      if (outside(src || "")) { gone = src; img.removeAttribute("src"); }
      if (firstOutside(set)) { gone = gone || firstOutside(set); img.removeAttribute("srcset"); }
      if (box) box.querySelectorAll("source[srcset]").forEach(function (s) {
        var far = firstOutside(s.getAttribute("srcset"));
        if (far) { gone = gone || far; s.remove(); }
      });
      /* one whose src is the document's own file is still shown */
      if (!gone || img.getAttribute("src")) return;
      (box || img).replaceWith(link(img, "Picture", gone));
    });
    t.content.querySelectorAll("video, audio").forEach(function (el) {
      var gone = null;
      if (outside(el.getAttribute("poster") || "")) el.removeAttribute("poster");
      if (outside(el.getAttribute("src") || "")) { gone = el.getAttribute("src"); el.removeAttribute("src"); }
      el.querySelectorAll("source").forEach(function (s) {
        var src = s.getAttribute("src") || "";
        if (outside(src)) { gone = gone || src; s.remove(); }
      });
      if (!gone || el.getAttribute("src") || el.querySelector("source[src]")) return;
      el.replaceWith(link(el, el.localName === "video" ? "Video" : "Audio", gone));
    });
    return t.innerHTML;
  }
  function safeHtml(html) { return window.DOMPurify.sanitize(html, { ADD_ATTR: ["target"], FORBID_TAGS: ["style", "form", "input", "button", "textarea", "select"], FORBID_ATTR: ["style"] }); }
  function decode(s) { try { return decodeURIComponent(s); } catch (e) { return s; } }

  /* -------- media: reserved box, distinct loading / slow / failed states ------------ */
  function mediaBox(kind, src, opts) {
    opts = opts || {};
    var box = h("div", { class: "media " + kind + (opts.cls ? " " + opts.cls : "") + " loading" });
    var status = h("div", { class: "media-status" }, [h("span", { class: "spinner" })]);
    var slowTimer = setTimeout(function () { if (box.classList.contains("loading")) status.lastChild.textContent = "Still loading…"; }, MEDIA_SLOW_MS);
    status.appendChild(h("span", { class: "media-msg" }, [""]));
    function done() { clearTimeout(slowTimer); box.classList.remove("loading"); }
    function fail() {
      clearTimeout(slowTimer); box.classList.remove("loading"); box.classList.add("failed");
      status.innerHTML = "";
      status.appendChild(h("span", { class: "media-msg" }, ["Could not load " + basename(opts.name || src)]));
      status.appendChild(h("button", { class: "btn", onclick: function (e) { e.preventDefault(); e.stopPropagation(); box.replaceWith(mediaBox(kind, src, opts)); } }, ["Retry"]));
    }
    var el;
    if (kind === "image") {
      el = h("img", { src: src, alt: opts.name ? basename(opts.name) : "", loading: opts.lazy ? "lazy" : null, decoding: "async" });
      el.addEventListener("load", done); el.addEventListener("error", fail);
    } else if (kind === "video") {
      el = h("video", { src: src, controls: "", preload: opts.preload || "metadata", playsinline: "" });
      el.addEventListener("loadedmetadata", done); el.addEventListener("error", fail);
      if (opts.preload === "none") done();  /* nothing is fetched until pressed: nothing to wait for */
    } else if (kind === "audio") {
      el = h("audio", { src: src, controls: "", preload: opts.preload || "metadata" });
      el.addEventListener("loadedmetadata", done); el.addEventListener("error", fail);
      if (opts.preload === "none") done();  /* nothing is fetched until pressed: nothing to wait for */
    } else if (kind === "pdf") {
      el = h("iframe", { src: src, title: opts.name || "pdf" });
      el.addEventListener("load", done);
    }
    box.appendChild(el); box.appendChild(status);
    return box;
  }

  /* -------- layout -------------------------------------------------------------- */
  /* -------- page keys: a view binds a few plain keys; the next view starts with none ------ */
  /* One listener for the whole page. A key is the view's only when nothing else wants it:
     no modifier and no key held down, no field or slider (a range takes its arrows), no open
     menu or sheet, focus outside a player or a media element (their own controls answer
     there) and outside anything that scrolls sideways. Keys pressed inside a framed
     page never reach this document, so a page's own arrows stay its own. */
  var pageKeys = {}, stepFocus = null;
  var KEY_OWNERS = "input, textarea, select, audio, video, [contenteditable], [role=slider], [role=menu], .zs-player";
  function bindKeys(map) { pageKeys = map || {}; }
  document.addEventListener("keydown", function (e) {
    var run = pageKeys[e.key];
    if (!run || e.defaultPrevented || e.repeat || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || e.isComposing) return;
    if (openSheet || document.querySelector(".menu:not([hidden])")) return;
    var t = e.target;
    if (t && t.closest && (t.isContentEditable || t.closest(KEY_OWNERS))) return;
    if (t && t !== document.body && t.scrollWidth > t.clientWidth) return;   /* a wide code block scrolls sideways */
    if (run() !== false) e.preventDefault();
  });

  function page(title, nav, body) {
    bindKeys(null);
    dropSheet();
    stopListening();
    dropPlayer();
    dropHighlights();
    app.innerHTML = ""; listShown = 0;
    document.title = title ? title + " · " + NAME : NAME;
    viewLabel = title || NAME;
    var wrap = h("div", { class: "wrap" });
    var head = h("header", { class: "bar" }, [h("div", { class: "row" }, [
      h("h1", { class: "grow" }, [link(BASE + "/", NAME)]),
      h("nav", null, nav || [])
    ]), otherPages()]);
    wrap.appendChild(head);
    body.forEach(function (b) { if (b) wrap.appendChild(b); });
    app.appendChild(wrap);
    tellHeadHeight(head);
    liveBars = liveBars.filter(function (b) { return b.el.isConnected; });   /* the last view's bars go */
    window.scrollTo(0, 0);
  }
  /* What sticks under the masthead (--head-h) follows its height, which changes with the
     number of links, their size and the width of the screen. */
  var headWatch = null;
  function tellHeadHeight(head) {
    function tell() { document.documentElement.style.setProperty("--head-h", head.offsetHeight + "px"); }
    if (headWatch) headWatch.disconnect();
    headWatch = window.ResizeObserver ? new ResizeObserver(tell) : null;
    if (headWatch) headWatch.observe(head);
    tell();
  }
  /* The owner's other pages (config [links]): a row on a wide screen, one menu button on a
     phone. Each opens in the top window; the one whose address is this page's is marked. */
  function otherPages() {
    if (SHARE || READER || !LINKS.length) return null;
    var here = location.origin + location.pathname.replace(/\/$/, "");
    function one(x) {
      var a = h("a", { href: x.href, target: "_top" }, [x.label]), url;
      try { url = new URL(x.href, location.href); } catch (e) { return null; }   /* one bad address must not blank the page */
      if (url.origin + url.pathname.replace(/\/$/, "") === here) a.setAttribute("aria-current", "page");
      return a;
    }
    function all() { return LINKS.map(one).filter(Boolean); }
    return h("div", { class: "otherpages" }, [
      h("nav", { class: "pages-row", "aria-label": "Other pages" }, all()),
      h("details", { class: "pages-menu" }, [h("summary", { class: "btn" }, ["Pages"]), h("nav", { "aria-label": "Other pages" }, all())])
    ]);
  }
  /* One link per source, then everything at once, then the bin; the current one marked. */
  function mainNav(current) {
    if (SHARE || READER) return [];
    var items = knownSources.map(function (s) { return [scopeHref(s.name), s.title, s.name]; });
    if (knownSources.length > 1) items.push([BASE + "/all", "All", "all"]);
    if (HIGHLIGHTS) items.push([BASE + "/highlights", "Highlights", "highlights"]);
    items.push([BASE + "/audio", "Audio", "audio"]);
    items.push([BASE + "/shares", "Shares", "shares"]);
    items.push([BASE + "/trash", "Bin", "trash"]);
    var gear = link(BASE + "/settings", icon("settings"), "nav-gear");
    gear.setAttribute("aria-label", "Settings"); gear.setAttribute("title", "Settings");
    if (current === "settings") gear.setAttribute("aria-current", "page");
    return items.map(function (x) { var a = link(x[0], x[1]); if (x[2] === current) a.setAttribute("aria-current", "page"); return a; }).concat(prefsLive() ? [gear] : []);
  }
  function thumbFor(m) {
    if (!m.thumb) return null;
    return h("div", { class: "thumb" }, [mediaBox("image", thumbUrl(m.id, m.thumb, 160), { lazy: true, name: m.thumb, cls: "fill" })]);
  }
  /* "unread", or "changed since you read it", on a card; nothing for a read one */
  function readMark(m) {
    var st = readState(m);
    if (st === "unread") return h("span", { class: "tag unread" }, ["unread"]);
    if (st === "updated") return h("span", { class: "tag unread", title: "A new version since you last opened it" }, ["changed since read"]);
    return null;
  }
  function card(m, extra, opts) {
    opts = opts || {};
    var isRow = typeof m.source === "string";  /* an /items row, or a /docs meta */
    var href = isRow ? itemHref(m) : BASE + "/d/" + m.id;
    var t = m.time || m.created;
    var meta = h("div", { class: "meta" }, [
      opts.showSource && isRow ? h("span", { class: "src" }, [sourceTitle(m.source)]) : null,
      kindBadge(m.kind),
      t ? ageEl(t) : null,
      m.updated ? h("span", { class: "updated" }, ["updated"]) : null,
      readMark(m),
      (isRow ? sourceText({ session: m.session, host: m.host }) : sourceText(m.source)) ? h("span", null, [isRow ? sourceText({ session: m.session, host: m.host }) : sourceText(m.source)]) : null,
      m.size ? h("span", null, [size(m.size)]) : null,
      m.n_files > 1 ? h("span", null, [m.n_files + " files"]) : null,
      m.listen && m.listen.state === "done" ? h("span", { class: "tag review" }, [m.listen.stale ? "review (older)" : "▶ review"]) : null
    ].concat((m.tags || []).map(function (t) { return h("span", { class: "tag" }, [t]); })));
    var text = m.snippet || m.excerpt;
    var c = h("a", { class: "card" + (m.thumb ? " has-thumb" : ""), href: href, onclick: function (e) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); go(href); } }, [
      thumbFor(m),
      h("div", { class: "card-body" }, [h("p", { class: "title" }, [m.title || m.id]), meta, text ? h("p", { class: "excerpt" + (m.snippet ? " snippet" : "") }, [text]) : null])
    ]);
    return extra ? h("div", null, [c, extra]) : c;
  }
  /* A group's entry: audio, video and images play or show in place (nothing is fetched until
     pressed, for media with preload "none"), so options can be compared without a view each;
     other kinds keep their card. */
  var INLINE_KINDS = ["audio", "video", "image"], INLINE_IMAGE_W = 960;
  function inlineItem(m) {
    if (INLINE_KINDS.indexOf(m.kind) < 0 || !m.main) return card(m);
    return h("div", { class: "card inline-item" }, [
      h("p", { class: "title" }, [link(BASE + "/d/" + m.id, m.title || m.id)]),
      mediaBox(m.kind, m.kind === "image" ? thumbUrl(m.id, m.main, INLINE_IMAGE_W) : rawUrl(m.id, m.main), { name: m.main, preload: "none", lazy: true })
    ]);
  }
  /* `time`: the date it is listed by (its newest member's, see byDate), shown so its place makes sense */
  function groupCard(g, time) {
    var href = BASE + "/g/" + g.id;
    return h("a", { class: "card", href: href, onclick: function (e) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); go(href); } }, [
      h("div", { class: "card-body" }, [h("p", { class: "title" }, [g.title || g.id]),
        h("div", { class: "meta" }, [h("span", { class: "kind group" }, ["group"]), h("span", null, [g.docs.length + " documents"]), h("span", { title: when(time || g.created) }, [age(time || g.created)])])])
    ]);
  }
  /* Documents and groups as one list by date. A group dates from its newest member, or from
     its own creation or last addition when that is later, so it rises when something is added to it, and a
     new document is never pushed below the groups (they once all came first, whatever their
     dates). `all` is every loaded row, so a member that a search hides still dates its group. */
  function byDate(docs, groups, all, newestFirst) {
    var t = {};
    all.forEach(function (r) { t[r.id] = r.time || ""; });
    var entries = docs.map(function (r) { return { time: r.time || "", doc: r }; }).concat(groups.map(function (g) {
      var own = (g.updated || "") > (g.created || "") ? g.updated : g.created || "";
      var latest = (g.docs || []).reduce(function (m, id) { return t[id] && t[id] > m ? t[id] : m; }, own);
      return { time: latest, group: g };
    }));
    return entries.sort(function (a, b) { return newestFirst ? b.time.localeCompare(a.time) : a.time.localeCompare(b.time); });
  }

  /* -------- facets: OR within a family, AND across families ------------------------ */
  /* Counted here over the rows the search returned, so every toggle is instant and each
     count is what adding that value would give (a family's own selection is left out of
     its counts). zodal-groups' facetPanel has these semantics but was too slow for ~600
     items x ~500 sessions on a phone; see the annals ledger for the issue filed. */
  var DATES = [
    { v: "today", label: "Today", test: function (d, now) { return d.toDateString() === now.toDateString(); } },
    { v: "7d", label: "Past 7 days", test: function (d, now) { return now - d < 7 * 864e5; } },
    { v: "30d", label: "Past 30 days", test: function (d, now) { return now - d < 30 * 864e5; } },
    { v: "older", label: "Older", test: function (d, now) { return now - d >= 30 * 864e5; } }
  ];
  function dateValues(iso) {
    if (!iso) return [];
    var d = new Date(iso), now = new Date();
    return DATES.filter(function (x) { return x.test(d, now); }).map(function (x) { return x.v; });
  }
  var FAMILIES = [
    { key: "source", label: "Source", of: function (r) { return [r.source]; }, name: sourceTitle, allOnly: true },
    { key: "kind", label: "Kind", of: function (r) { return r.kind ? [r.kind] : []; } },
    { key: "session", label: "Session", of: function (r) { return r.session ? [r.session] : []; } },
    { key: "date", label: "Date", of: function (r) { return dateValues(r.time); }, order: DATES.map(function (x) { return x.v; }),
      name: function (v) { var d = DATES.filter(function (x) { return x.v === v; })[0]; return d ? d.label : v; } },
    { key: "tag", label: "Tag", of: function (r) { return r.tags || []; } },
    /* a changed one counts as unread: there is something new in it to read */
    { key: "read", label: "Read", of: function (r) { var st = openedRec && openedRec.since ? readState(r) : null; return st ? [st === "read" ? "read" : "unread"] : []; },
      order: ["unread", "read"], name: function (v) { return READ_NAMES[v] || v; } }
  ];
  /* What this reader has opened (GET /opened: {since, docs: {id: {first, last, n}}}), read
     again with each listing; null until then, or where nothing is recorded. readState is
     annals.opened.read_state: never opened and published since the reader's first open,
     or changed (a new version) after their last open, is unread; anything older is read. */
  var openedRec = null, openedAt = 0, OPENED_REUSE_MS = 60000, openedMine = {};
  /* read at most once a minute (a search types many listings): this page's own opens are
     kept current by noteOpened, another device's show within the minute */
  function loadOpened() {
    if (!OPENED || SHARE) return Promise.resolve(null);
    if (openedRec && Date.now() - openedAt < OPENED_REUSE_MS) return Promise.resolve(openedRec);
    return api("/opened").then(function (b) {
      var docs = b.docs || {};
      /* an open of this page's own may be newer than the answer (its POST still on its way) */
      Object.keys(openedMine).forEach(function (k) { if (!docs[k] || docs[k].last < openedMine[k].last) docs[k] = openedMine[k]; });
      openedRec = { since: b.since || null, docs: docs }; openedAt = Date.now(); return openedRec;
    }, function () { return openedRec; });
  }
  /* an older version is not the document as it is now: opening it records nothing; nor
     does drawing the same document again (another of its files, a restore): one open */
  var notedDoc = null, notedVersion = null;   /* a new version drawn in its place is another open */
  function noteOpened(m) {
    if (!OPENED || SHARE || m.version_of || (m.id === notedDoc && (m.version || 1) === notedVersion)) return;
    notedDoc = m.id; notedVersion = m.version || 1;
    api("/opened/" + encodeURIComponent(m.id), { method: "POST" }).then(function (rec) {
      if (!rec || !rec.last) return;
      openedMine[m.id] = rec;
      if (openedRec) { openedRec.docs[m.id] = rec; if (!openedRec.since) openedRec.since = rec.first; }
    }).catch(function () { if (notedDoc === m.id) notedDoc = null; /* told again next time */ });
  }
  /* null where it does not apply: nothing recorded here, a row in the bin, another source */
  function readState(r) {
    if (!openedRec || r.in_trash || (typeof r.source === "string" && r.source !== "published")) return null;
    var rec = openedRec.docs[r.id];
    /* `applied`: when a version went live here, on the opens' clock; `updated` is the
       publishing machine's, which may be behind or ahead */
    var changed = r.applied || r.updated;
    if (rec) return changed && changed > (rec.last || "") ? "updated" : "read";
    return openedRec.since && r.created && r.created >= openedRec.since ? "unread" : "read";
  }
  var READ_NAMES = { unread: "Unread", read: "Read" };
  function famName(f, v) { return f.name ? f.name(v) : v; }
  function inFamily(r, f, chosen) {
    if (!chosen || !chosen.length) return true;
    var vals = f.of(r);
    return chosen.some(function (c) { return vals.indexOf(c) >= 0; });
  }
  function facetCounts(rows, fams, sel) {
    var out = {};
    fams.forEach(function (f) {
      var counts = {};
      rows.forEach(function (r) {
        for (var i = 0; i < fams.length; i++) if (fams[i] !== f && !inFamily(r, fams[i], sel[fams[i].key])) return;
        f.of(r).forEach(function (v) { counts[v] = (counts[v] || 0) + 1; });
      });
      out[f.key] = counts;
    });
    return out;
  }

  /* -------- the list: one view over any source, the bin included ------------------- */
  /* "best" is the server's ranking (each row's score), for a search; without one it is newest first */
  var SORTS = {
    best: { label: "Best match", fn: function (a, b) { return (b.score || 0) - (a.score || 0) || (b.time || "").localeCompare(a.time || ""); } },
    newest: { label: "Newest first", fn: function (a, b) { return (b.time || "").localeCompare(a.time || ""); } },
    oldest: { label: "Oldest first", fn: function (a, b) { return (a.time || "").localeCompare(b.time || ""); } },
    title: { label: "Title A–Z", fn: function (a, b) { return (a.title || "").localeCompare(b.title || ""); } },
    kind: { label: "Kind", fn: function (a, b) { return (a.kind || "").localeCompare(b.kind || "") || (b.time || "").localeCompare(a.time || ""); } },
    size: { label: "Largest first", fn: function (a, b) { return (b.size || 0) - (a.size || 0); } }
  };
  function readPref(k, d) { try { return localStorage.getItem(NAME + ":" + k) || d; } catch (e) { return d; } }
  function writePref(k, v) { try { localStorage.setItem(NAME + ":" + k, v); } catch (e) { /* private mode */ } }
  function slimRow(r) { return { id: r.id, title: r.title, kind: r.kind, tags: r.tags || [] }; }
  /* -------- the picks: one selection for every list (#217) ----------------------------- */
  /* The shared toolkit, from one bundle loaded on demand (vendor/zodal-view-state.min.js):
     @zodal/core's Selection functions and acture's selection planning (planPicks), with the
     saved-view store. A list waits for it only to draw picks. Rejects when it cannot load. */
  var viewStateReady = null;
  function viewStateLib() {
    if (!viewStateReady) {
      /* a script that loads but throws before it sets its global is a failed load too:
         otherwise a list waiting for it would ask again, forever */
      var loading = (window.ZodalViewState ? Promise.resolve() : loadScript("vendor/zodal-view-state.min.js")).then(function () {
        if (!window.ZodalViewState) throw new Error("vendor/zodal-view-state.min.js loaded without its toolkit");
      });
      viewStateReady = loading;
      loading.catch(function () { if (viewStateReady === loading) viewStateReady = null; });   /* the next call tries again */
    }
    return viewStateReady.then(function () { return window.ZodalViewState; });
  }
  var PICKS_FAILED = "Picking needs a part of the page that did not load: try again";
  function always() { return true; }
  /* true when the picks can be drawn now (a list with picks, or in Select mode, waits for
     it); otherwise loads the toolkit, then again() (or failed() and a toast when it cannot
     load). here(): whether the list is still the page; a list that was left says nothing. */
  function picksReady(again, failed, here) {
    if (window.ZodalViewState) return true;
    if (!again.waiting) {   /* one wait per list, however often it draws meanwhile */
      again.waiting = true;
      viewStateLib().then(function () { again.waiting = false; again(); }, function () {
        again.waiting = false;
        failed();   /* the list draws without its picks; they stay kept for the next time */
        if ((here || always)()) toast(PICKS_FAILED, ERROR_TOAST_MS);
        again();
      });
    }
    return false;
  }
  /* turn Select on (once the toolkit is there) or off (at once). here(): whether the list
     is still the page when the toolkit arrives; if it was left meanwhile, nothing is done
     (the tap belonged to that list, and its record must not land in another page's entry).
     failed(): the tap is over, so the next one tries again; it says false when the tap was
     no longer waiting (Select turned off meanwhile), and then no toast is shown either. */
  function withPicks(on, fn, here, failed) {
    here = here || always;
    if (!on || window.ZodalViewState) return fn();
    viewStateLib().then(function () { if (here()) fn(); }, function () {
      var waiting = failed ? failed() !== false : true;
      if (waiting && here()) toast(PICKS_FAILED, ERROR_TOAST_MS);
    });
  }
  /* What a list has picked: @zodal/core's Selection (explicit ids), with each pick's slim row
     beside it so a pick the list no longer shows can still be acted on (its title, its tags).
     o.persist: kept in sessionStorage under a key the list's history entries carry, so Back,
     Forward, a reload and a filter change keep it, and clearing the record (after a group is
     made) clears it in every entry, whichever one is on screen. o.slim(row): what is kept of
     a row (slimRow). The Selection functions are called only once the toolkit is loaded
     (picksReady), and a list draws its picks only then. */
  /* record key -> the pick model of the list view that keeps that record, latest first: a
     view left while its bin call runs reaches the one now on screen through it (#244) */
  var picksByKey = {};
  /* o: persist (keep the picks in the history entry's record), slim(row), onPage(),
     refresh() (the view's: a left view's action that took ids out redraws this one) and
     turnOff() (the view's own Select off: a left view's group, made of the picks, turns
     this one off, #246) */
  function pickModel(o) {
    var slim = o.slim || slimRow, key = "", on = false, selection = { kind: "ids", ids: [] }, rows = {}, index = {};
    function Z() { return window.ZodalViewState; }
    /* the Selection, and an id index beside it: has() is asked for every row on every draw */
    function hold(s) {
      selection = s; index = Object.create(null);
      s.ids.forEach(function (id) { index[id] = true; });
    }
    if (o.persist) {
      key = (history.state || {}).selKey || "";
      var rec = null;
      try { rec = key ? JSON.parse(sessionStorage.getItem(NAME + ":sel:" + key) || "null") : null; } catch (e) { rec = null; }
      if (rec) {
        on = !!rec.on;
        rows = rec.rows || rec.picked || {};   /* picked: as kept before #217 */
        hold(rec.selection && rec.selection.kind === "ids" && Array.isArray(rec.selection.ids) ? rec.selection : { kind: "ids", ids: Object.keys(rows) });
      }
    }
    function keep() {
      if (!o.persist) return;
      /* a view that was left writes its record only while no newer view of it was made
         (that one's picks are the record now), and never the history entry on screen,
         another page's */
      var here = !o.onPage || o.onPage();
      if (!here && (!key || picksByKey[key] !== m)) return;
      key = key || Math.random().toString(36).slice(2);
      if (here) picksByKey[key] = m;
      try { sessionStorage.setItem(NAME + ":sel:" + key, JSON.stringify({ on: on, selection: selection, rows: rows })); } catch (e) { /* private mode: the picks last as long as the page */ }
      if (here && (history.state || {}).selKey !== key) history.replaceState(Object.assign({}, history.state, { selKey: key }), "");
    }
    /* drop ids from this view's own picks, when it is the page (and draw it again) */
    function dropShown(ids) {
      if (!o.onPage || !o.onPage()) return;
      var gone = {};
      ids.forEach(function (id) { gone[id] = true; delete rows[id]; });
      hold({ kind: "ids", ids: selection.ids.filter(function (id) { return !gone[id]; }) });
      keep();
      if (o.refresh) o.refresh();
    }
    function empty() { hold(Z() ? Z().EMPTY_SELECTION : { kind: "ids", ids: [] }); rows = {}; }
    var m = {
      on: function () { return on; },
      /* the record's key, for the list's next history entry to carry ("" until one is kept) */
      key: function () { return key; },
      setOn: function (v) { on = !!v; if (!on) empty(); keep(); },
      selection: function () { return selection; },
      /* from the index, so a list draws (without its picks) before the toolkit loads */
      has: function (id) { return !!index[id]; },
      count: function () { return selection.ids.length; },
      row: function (id) { return rows[id]; },
      rows: function () { return selection.ids.map(function (id) { return rows[id] || { id: id }; }); },
      set: function (list, v) {
        hold(Z().setSelected(selection, list.map(function (r) { return r.id; }), v));
        list.forEach(function (r) { if (v) rows[r.id] = slim(r); else delete rows[r.id]; });
        keep();
      },
      clear: function () { empty(); keep(); },
      /* for a list that was left: the ids an action took out are dropped from its record as
         it is stored now (a later visit to the list may have kept other picks there since,
         so this view's own state is not written), and the history entry on screen, another
         page's, is not written to */
      dropLeft: function (ids) {
        if (!o.persist || !key || !ids || !ids.length) return;
        var name = NAME + ":sel:" + key, rec = null;
        try { rec = JSON.parse(sessionStorage.getItem(name) || "null"); } catch (e) { rec = null; }
        if (rec) {
          /* read as the load reads it: a record kept before #217 has picked, no selection */
          var kept = rec.rows || rec.picked || {}, gone = {};
          var was = rec.selection && rec.selection.kind === "ids" && Array.isArray(rec.selection.ids) ? rec.selection.ids : Object.keys(kept);
          ids.forEach(function (id) { gone[id] = true; delete kept[id]; });
          var left = { on: !!rec.on, selection: { kind: "ids", ids: was.filter(function (id) { return !gone[id]; }) }, rows: kept };
          try { sessionStorage.setItem(name, JSON.stringify(left)); } catch (e) { /* private mode */ }
        }
        /* a view of the same list shown since (Back before the call ended) holds the old
           picks in memory: it drops them too, and draws again */
        var now = picksByKey[key];
        if (now && now !== m) now.dropShown(ids);
      },
      dropShown: dropShown,
      /* for a list that was left: a group was made of its picks, so Select goes off. The
         view of the list registered now (Back before the call ended) turns itself off, only
         while all its picks are among the ones grouped (this view's own: nothing changes
         them once it is left): picks made there since stay (#245's rule, #247 review), a
         group that already held one included; with no such view, or this one, the record
         is written off (keep() writes it only while no newer view holds it, never the
         history entry on screen) */
      offLeft: function () {
        var now = key ? picksByKey[key] : null;
        if (!now || now === m) { m.setOn(false); return; }
        if (now.selection().ids.every(function (id) { return index[id]; })) now.turnOffShown();
      },
      turnOffShown: function () { if (o.turnOff) o.turnOff(); else m.setOn(false); },
      /* only these ids are left (a full listing: picks of rows since binned or deleted go) */
      keepOnly: function (ids) {
        if (!selection.ids.length || !Z()) return;
        var here = {};
        ids.forEach(function (id) { here[id] = true; });
        var gone = selection.ids.filter(function (id) { return !here[id]; });
        if (gone.length) m.set(gone.map(function (id) { return { id: id }; }), false);
      }
    };
    if (key) picksByKey[key] = m;
    return m;
  }
  /* the bar's line for a list's picks: how many, and how many of them the list does not show */
  function pickState(m, shownRows, word) {
    var n = m.count(), inShown = shownRows.filter(function (r) { return m.has(r.id); }).length;
    var all = shownRows.length > 0 && inShown === shownRows.length;
    return { n: n, checked: all, indeterminate: !all && inShown > 0,
      text: n ? n + " picked" + (n > inShown ? ", " + (n - inShown) + " not shown" : "") : "Tap " + word + " to pick them" };
  }
  /* a list's row in Select mode: its box, and its card, a tap on which ticks it instead of
     opening it (one tab stop per row: its box) */
  function pickRowEl(m, r, cardEl, title, changed) {
    var input = h("input", { type: "checkbox", "aria-label": "Pick “" + title + "”", onchange: function () { flip(); } });
    var body = h("div", { class: "pick-body" }, [cardEl]);
    var link = body.querySelector("a.card");
    if (link) { link.setAttribute("tabindex", "-1"); link.setAttribute("aria-hidden", "true"); }
    var row = h("div", { class: "pick-row" + (m.has(r.id) ? " picked" : "") }, [h("label", { class: "pick" }, [input]), body]);
    input.checked = m.has(r.id);
    function flip() { m.set([r], input.checked); row.classList.toggle("picked", input.checked); changed(); }
    body.addEventListener("click", function (e) { e.preventDefault(); e.stopPropagation(); input.checked = !input.checked; flip(); }, true);
    return row;
  }
  var lastList = null;   /* {sig, rows, groups, at}: what the last list fetched */
  var listShown = 0;     /* how many rows the open list shows (0: no list open) */

  /* scope: a source name, "all", or "trash" (the published documents' bin) */
  function listView(scope) {
    var trash = scope === "trash", source = trash ? "published" : scope === "all" ? "" : scope;
    var fams = FAMILIES.filter(function (f) { return !f.allOnly || scope === "all"; });
    var params = new URLSearchParams(location.search);
    var back = history.state || {};
    /* two sorts remembered: one for browsing, one for searching (best match unless changed) */
    var state = { q: params.get("q") || "", sort: readPref("sort", "newest"), qsort: readPref("qsort", "best"), open: null, shown: Math.max(LIST_PAGE, back.shown || 0), showAll: {} };
    var restoreY = back.scrollY || 0;
    var sel = {};
    fams.forEach(function (f) { sel[f.key] = params.getAll(f.key); });
    var rows = [], groups = [], hls = [], loading = true, failed = null;
    var famBar = h("div", { class: "facets", role: "group", "aria-label": "Filters" });
    var panel = h("div", { class: "facet-panel", hidden: "" });
    var applied = h("div", { class: "applied", "aria-live": "polite" });
    var countEl = h("span", { class: "count" });
    var listEl = h("div", { class: "list" });
    /* a draw once the toolkit is there: only while this list is still the page */
    var openedAt = routeSeq;
    function onPage() { return listEl.isConnected && openedAt === routeSeq; }
    function renderLater() { if (onPage()) render(); }
    /* Select: only the published documents can be picked (a folder source's items are not documents) */
    var canSelect = scope === "published" || trash;
    /* Select mode and the picks: the list's Selection (pickModel), kept across Back, Forward,
       a reload and a filter change */
    var picks = pickModel({ persist: canSelect, onPage: function () { return onPage(); }, refresh: function () { lastList = null; load(); }, turnOff: function () { afterGroup(); } });
    var selecting = canSelect && picks.on();
    var picksOff = false;   /* the toolkit did not load: the list is drawn without its picks */
    var shownIds = [], shownSet = {}, shownRows = [];

    function anySelected() { return fams.some(function (f) { return sel[f.key].length; }); }
    /* "best" only ranks a search; without a query it is not offered */
    function activeSort() { var k = state.q ? state.qsort : state.sort; return SORTS[k] && (state.q || k !== "best") ? k : "newest"; }
    function urlFor() {
      var u = new URLSearchParams();
      if (state.q) u.set("q", state.q);
      fams.forEach(function (f) { sel[f.key].forEach(function (v) { u.append(f.key, v); }); });
      var qs = u.toString();
      return location.pathname + (qs ? "?" + qs : "");
    }
    /* each filter change is one history entry, so Back undoes it */
    function commit() { var u = urlFor(); if (u !== location.pathname + location.search) history.pushState({ list: true, selKey: picks.key() || undefined }, "", u); state.shown = LIST_PAGE; restoreY = 0; render(); }
    function toggle(f, v) {
      var i = sel[f.key].indexOf(v);
      if (i >= 0) sel[f.key].splice(i, 1); else sel[f.key].push(v);
      commit();
    }
    function clearFamily(f) { sel[f.key] = []; commit(); }

    function renderFacets(counts) {
      famBar.innerHTML = "";
      fams.forEach(function (f) {
        var n = sel[f.key].length, values = Object.keys(counts[f.key]).length;
        if (!values && !n) return;
        famBar.appendChild(h("button", { class: "btn fam" + (n ? " on" : ""), "aria-expanded": String(state.open === f.key), "aria-controls": "facet-panel",
          onclick: function () { state.open = state.open === f.key ? null : f.key; renderFacets(counts); } },
          [f.label + (n ? " · " + n : ""), h("span", { class: "caret", "aria-hidden": "true" }, [state.open === f.key ? "▴" : "▾"])]));
      });
      var f = fams.filter(function (x) { return x.key === state.open; })[0];
      panel.innerHTML = "";
      if (!f) { panel.hidden = true; return; }
      panel.hidden = false; panel.id = "facet-panel";
      var c = counts[f.key];
      var vals = Object.keys(c);
      sel[f.key].forEach(function (v) { if (vals.indexOf(v) < 0) vals.push(v); });  /* a choice never vanishes */
      if (f.order) vals.sort(function (a, b) { return f.order.indexOf(a) - f.order.indexOf(b); });
      else vals.sort(function (a, b) { return (c[b] || 0) - (c[a] || 0) || a.localeCompare(b); });
      var filterBox = null, needle = (state.filter || {})[f.key] || "";
      if (vals.length > FACET_FILTER_AT) {
        filterBox = h("input", { type: "search", class: "facet-filter", placeholder: "Find a " + f.label.toLowerCase(), value: needle, "aria-label": "Find a " + f.label.toLowerCase(),
          oninput: function (e) { state.filter = state.filter || {}; state.filter[f.key] = e.target.value; drawValues(); } });
      }
      var valuesEl = h("div", { class: "facet-values" });
      function drawValues() {
        var nd = ((state.filter || {})[f.key] || "").toLowerCase();
        var shown = vals.filter(function (v) { return !nd || famName(f, v).toLowerCase().indexOf(nd) >= 0 || sel[f.key].indexOf(v) >= 0; });
        var limit = state.showAll[f.key] || nd ? shown.length : FACET_SHOWN;
        valuesEl.innerHTML = "";
        shown.slice(0, limit).forEach(function (v) {
          var on = sel[f.key].indexOf(v) >= 0;
          valuesEl.appendChild(h("label", { class: "facet" + (on ? " on" : "") }, [
            h("input", { type: "checkbox", checked: on ? "" : null, onchange: function () { toggle(f, v); } }),
            h("span", { class: "facet-label" }, [famName(f, v)]),
            h("span", { class: "facet-count" }, [String(c[v] || 0)])
          ]));
        });
        if (!shown.length) valuesEl.appendChild(h("p", { class: "muted" }, ["None match."]));
        if (shown.length > limit) valuesEl.appendChild(h("button", { class: "btn more", onclick: function () { state.showAll[f.key] = true; drawValues(); } }, ["Show all " + shown.length]));
      }
      drawValues();
      panel.appendChild(h("div", { class: "facet-head" }, [
        h("strong", null, [f.label]), h("span", { class: "muted" }, ["any of"]),
        h("span", { class: "grow" }), sel[f.key].length ? h("button", { class: "btn link", onclick: function () { clearFamily(f); } }, ["Clear"]) : null,
        h("button", { class: "btn link", "aria-label": "Close", onclick: function () { state.open = null; renderFacets(counts); } }, ["Done"])
      ]));
      if (filterBox) panel.appendChild(filterBox);
      panel.appendChild(valuesEl);
    }

    /* the active query in words: one chip per family, "and" between them */
    function renderApplied() {
      applied.innerHTML = "";
      var active = fams.filter(function (f) { return sel[f.key].length; });
      if (!active.length) { applied.hidden = true; return; }
      applied.hidden = false;
      active.forEach(function (f, i) {
        if (i) applied.appendChild(h("span", { class: "and" }, ["and"]));
        var vs = sel[f.key].map(function (v) { return famName(f, v); });
        applied.appendChild(h("span", { class: "chip" }, [
          h("span", null, [f.label + (vs.length > 1 ? " is any of: " : " is: ") + vs.join(", ")]),
          h("button", { class: "chip-x", "aria-label": "Remove the " + f.label.toLowerCase() + " filter", onclick: function () { clearFamily(f); } }, ["×"])
        ]));
      });
      applied.appendChild(h("button", { class: "btn link", onclick: function () { fams.forEach(function (f) { sel[f.key] = []; }); commit(); } }, ["Clear all"]));
    }

    function pickedRows() { return picks.rows(); }
    /* Listen and One file need what a listing row lacks (files, review state): fetched when pressed */
    function resolvePick(sc) {
      return Promise.all(sc.items.map(function (m) { return api("/docs/" + m.id); })).then(function (metas) {
        var spoken = metas.filter(function (m) { return !!m.listen; })[0];
        return { kind: "list", items: metas, total: metas.length, listen: spoken ? { choices: spoken.listen.choices } : null };
      });
    }
    function afterGroup() {   /* the record is shared, so Back finds the list as it is now */
      selecting = false;
      if (!onPage()) { picks.offLeft(); return; }   /* left: the view on screen goes off (#246) */
      picks.setOn(false); syncSelectBtn(); render(); load();
    }
    /* onDone rides on the scope so Share can run it too */
    function listScope() { var p = pickedRows(); return { kind: "list", items: p, total: p.length, listen: null, onDone: afterGroup }; }
    /* every single-item action has its pick form here: Tags and Move to bin (the document
       page's), Restore and Delete forever in the bin (each row's) */
    function afterRemove(ids) { lastList = null; if (!onPage()) { picks.dropLeft(ids); return; } picks.clear(); load(); }
    function redraw() { lastList = null; if (onPage()) load(); }
    function unseenPicks() { return pickedRows().filter(function (r) { return !shownSet[r.id]; }).length; }
    function tagsOf(m) { var r = rows.filter(function (x) { return x.id === m.id; })[0]; return (r || m).tags || []; }
    var lockBox = {};   /* one bulk action at a time on this list */
    var acting = { picks: picks, shown: function () { return shownIds; }, lockBox: lockBox, afterRemove: afterRemove };
    var bar = canSelect ? pickBar({
      scope: listScope, resolve: resolvePick, allLabel: "Pick all shown documents", results: !trash,
      pinned: READER || !trash ? [] : binActions(acting).slice(0, 1),
      actions: READER ? [] : trash ? binActions(acting).slice(1)
        : [originalsAction(listScope), addToGroupAction(listScope, { onDone: afterGroup })].concat(bulkActions(listScope, Object.assign({ tagsOf: tagsOf, unseen: unseenPicks, onDone: redraw }, acting))),
      onAll: function (on) { picks.set(shownRows, on); render(); },
      onClear: function () { picks.clear(); render(); },
      state: function () { return pickState(picks, shownRows, "documents"); }
    }) : null;
    /* a Select tap waiting for the toolkit asks for this state; a second tap meanwhile
       asks for the other one, and the first is not carried out when the toolkit comes */
    var wanted = null;
    function setSelecting(on) {
      wanted = on;
      withPicks(on, function () {
        if (wanted !== on) return;
        wanted = null;
        selecting = on; picksOff = false; picks.setOn(on); syncSelectBtn(); render();
      }, onPage, function () { var mine = wanted === on; if (mine) wanted = null; return mine; });
    }
    function pickRow(r) {
      return pickRowEl(picks, r, card(r, null, { showSource: scope === "all" }), r.title || r.id, function () { bar.update(); });
    }

    /* the list is drawn by renderList; the bar under it is brought up to date after every draw */
    function render() {
      if ((selecting || picks.count()) && !picksOff && !picksReady(renderLater, function () { selecting = false; picksOff = true; syncSelectBtn(); }, onPage)) return;
      shownIds = []; shownSet = {}; shownRows = [];
      /* a full listing is every document there is: picks of ones since deleted or binned go */
      if (!loading && !failed && !state.q) picks.keepOnly(rows.map(function (r) { return r.id; }));
      renderList();
      if (bar) { bar.el.hidden = !selecting; bar.update(); }
    }
    function renderList() {
      var counts = facetCounts(rows, fams, sel);
      renderFacets(counts); renderApplied();
      listEl.innerHTML = "";
      listEl.setAttribute("aria-busy", String(loading));
      if (loading) { countEl.textContent = ""; listEl.appendChild(h("p", { class: "muted" }, [state.q ? "Searching…" : "Loading…"])); return; }
      if (failed) { listEl.appendChild(h("p", { class: "err" }, [failed])); return; }
      var shown = rows.filter(function (r) { return fams.every(function (f) { return inFamily(r, f, sel[f.key]); }); }).sort(SORTS[activeSort()].fn);
      var gs = scope === "published" && !anySelected() && !selecting ? groups.filter(function (g) { return !state.q || (g.title || "").toLowerCase().indexOf(state.q.toLowerCase()) >= 0; }) : [];
      countEl.textContent = shown.length + (shown.length === 1 ? " item" : " items") + (gs.length ? ", " + gs.length + (gs.length === 1 ? " group" : " groups") : "");
      var hits = state.q && !selecting ? hlHits() : null;
      if (!shown.length && !gs.length && !hits) { listEl.appendChild(emptyState()); return; }
      if (hits) listEl.appendChild(hits);
      var sortKey = activeSort(), byTime = sortKey === "newest" || sortKey === "oldest";
      /* a search's best matches come first; the groups whose title matched lead them */
      var entries = byTime ? byDate(shown, gs, rows, sortKey === "newest")
        : sortKey === "best" ? gs.map(function (g) { return { group: g, time: g.updated || g.created || "" }; }).concat(shown.map(function (r) { return { doc: r }; }))
        : shown.map(function (r) { return { doc: r }; });
      entries.slice(0, state.shown).forEach(function (e) {
        if (e.group) { if (!selecting) listEl.appendChild(groupCard(e.group, e.time)); return; }
        var r = e.doc;
        if (selecting) { shownIds.push(r.id); shownRows.push(r); shownSet[r.id] = true; return listEl.appendChild(pickRow(r)); }
        listEl.appendChild(trash ? card(r, trashActions(r)) : card(r, null, { showSource: scope === "all" }));
      });
      if (entries.length > state.shown) {
        listEl.appendChild(h("button", { class: "btn more", onclick: function () { state.shown += LIST_PAGE; listShown = state.shown; render(); } },
          ["Show " + Math.min(LIST_PAGE, entries.length - state.shown) + " more of " + (entries.length - state.shown)]));
      }
      listShown = state.shown;
      if (restoreY) { window.scrollTo(0, restoreY); restoreY = 0; }
    }
    /* the matching highlights: the name, the kept passage and its page, each opening the page on it */
    function hlHits() {
      if (!hls.length) return null;
      var lead = hls.slice(0, HL_HITS_SHOWN);
      var items = lead.map(function (x) {
        var href = hlHref(x), t = x.target || {};
        return h("a", { class: "hl-hit", href: href, onclick: function (e) { if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return; e.preventDefault(); go(href); } }, [
          x.name ? h("strong", null, [x.name]) : null,
          h("q", null, [(t.quote || {}).exact || ""]),
          h("span", { class: "muted" }, [(t.source || {}).title || ""])
        ]);
      });
      var more = hls.length > lead.length ? h("a", { class: "muted", href: BASE + "/highlights?q=" + encodeURIComponent(state.q) }, ["All " + hls.length + " highlights"]) : null;
      return h("section", { class: "hl-hits", "aria-label": "Matching highlights" }, [h("h3", null, ["Highlights"])].concat(items, more ? [more] : []));
    }
    /* "no results" always names the way back */
    function emptyState() {
      var active = fams.filter(function (f) { return sel[f.key].length; });
      if (!rows.length && !state.q) {
        if (trash) return h("div", { class: "empty" }, ["The recycle bin is empty."]);
        if (scope === "published") return h("div", { class: "empty" }, ["Nothing here yet. An agent publishes with ", h("code", null, ["annals publish report.md"]), "."]);
        return h("div", { class: "empty" }, ["This source is empty."]);
      }
      var ways = active.map(function (f) { return h("button", { class: "btn", onclick: function () { clearFamily(f); } }, ["Remove " + f.label.toLowerCase() + " filter"]); });
      if (state.q) ways.push(h("button", { class: "btn", onclick: function () { search.value = ""; state.q = ""; fillSort(); history.replaceState(history.state, "", urlFor()); load(); } }, ["Clear the search"]));
      return h("div", { class: "empty" }, [h("p", null, ["Nothing matches" + (state.q ? " “" + state.q + "”" : "") + (active.length ? " with these filters" : "") + "."]), h("div", { class: "toolbar center" }, ways)]);
    }
    function trashActions(r) {
      return h("div", { class: "toolbar" }, [
        h("button", { class: "btn", onclick: binOnce(function () {
          return bulkCall("restore", { ids: [r.id] }).then(function () {
            lastList = null; load();
            offerUndo("Restored “" + (r.title || r.id) + "”", function () { return bulkCall("trash", { ids: [r.id] }).then(redraw); }, RESTORE_UNDO);
          });
        }) }, ["Restore"]),
        h("button", { class: "btn danger", onclick: function (e) { confirmPurge([r], e.currentTarget, function () { lastList = null; if (listEl.isConnected) load(); }, 0); } }, ["Delete forever"])
      ]);
    }
    var seq = 0, inFlight = null;
    function load() {
      /* the search as it is now: more may be typed before the request is made */
      var q = state.q, sig = scope + "|" + q, my = ++seq;
      /* the listing asked for before this one is answered by nobody now: stop it, so the
         server stops too (#125) instead of finishing a search for a word still being typed */
      if (inFlight) inFlight.abort();
      inFlight = typeof AbortController === "function" ? new AbortController() : null;
      if (lastList && lastList.sig === sig && Date.now() - lastList.at < LIST_REUSE_MS) {
        rows = lastList.rows; groups = lastList.groups; hls = lastList.hls || []; loading = false; render(); return;
      }
      loading = true; failed = null; render();
      var reqs = [itemsProvider({ source: source, trash: trash, signal: inFlight && inFlight.signal }).then(function (p) { return viaStore(p.getList({ search: q || undefined })); })];
      if (scope === "published") reqs.push(api("/groups"));
      /* the passages the reader kept that match, shown above the documents: they are per reader,
         so they are not a source, and a failure here never fails the search */
      var hlReq = q && HIGHLIGHTS && !trash ? api("/highlights?q=" + encodeURIComponent(q)).then(function (b) { return b.data || []; }).catch(function () { return []; }) : Promise.resolve([]);
      Promise.all(reqs.concat([hlReq, loadOpened()])).then(function (res) {
        if (my !== seq) return;  /* a newer search is on its way */
        res.pop();   /* the opens: kept in openedRec */
        rows = res[0].data || []; groups = res.length > 2 ? (res[1].groups || []) : []; hls = res[res.length - 1];
        if (trash) rows.forEach(function (r) { r.in_trash = true; });   /* the bin's rows: never unread */
        lastList = { sig: sig, rows: rows, groups: groups, hls: hls, at: Date.now() };
        loading = false; renderLater();   /* a left view's late answer draws nothing (#245) */
      }).catch(function (e) { if (my !== seq) return; loading = false; failed = String(e.message || e); renderLater(); });
    }
    var timer;
    var search = h("input", { type: "search", placeholder: trash ? "Search the bin" : "Search all text", value: state.q, autocomplete: "off", "aria-label": "Search",
      oninput: function (e) {
        state.q = e.target.value.trim(); history.replaceState(history.state, "", urlFor());
        fillSort();
        clearTimeout(timer); timer = setTimeout(load, SEARCH_DEBOUNCE_MS);
      } });
    var sortSel = h("select", { "aria-label": "Sort", onchange: function (e) {
        if (state.q) { state.qsort = e.target.value; writePref("qsort", state.qsort); }
        else { state.sort = e.target.value; writePref("sort", state.sort); }
        render(); } });
    /* rebuilt, not hidden, when a query comes or goes: iOS Safari ignores a hidden option */
    function fillSort() {
      var want = activeSort();
      sortSel.innerHTML = "";
      Object.keys(SORTS).forEach(function (k) {
        if (k === "best" && !state.q) return;
        var o = h("option", { value: k }, [SORTS[k].label]); if (k === want) o.selected = true; sortSel.appendChild(o);
      });
    }
    fillSort();
    var selectBtn = canSelect ? h("button", { class: "btn select-btn", type: "button", "aria-pressed": String(selecting), onclick: function () { setSelecting(!(wanted === null ? selecting : wanted)); } }, ["Select"]) : null;
    function syncSelectBtn() { if (selectBtn) selectBtn.setAttribute("aria-pressed", String(selecting)); }
    var title = trash ? "Recycle bin" : scope === "all" ? "Everything" : scope === "published" ? "" : sourceTitle(scope);
    page(title, mainNav(scope), [
      trash ? h("div", { class: "notice" }, ["Documents here stay until you delete them forever."]) : null,
      title && !trash ? h("h2", { class: "scope-title" }, [title]) : null,
      mirrorNote(scope),
      h("div", { class: "controls" }, [search, sortSel, selectBtn]),
      famBar, panel, applied,
      h("div", { class: "row", style: "margin-bottom:8px" }, [countEl]),
      listEl,
      bar ? bar.el : null
    ]);
    /* named when it is left, so it says whether a search or filters were on */
    viewLabel = function () { return (title || sourceTitle(scope)) + (location.search ? ", filtered" : ""); };
    load();
  }

  /* A machine's mirror says whose it is and when it was last pushed, so a ledger is never
     read as current on a machine that stopped pushing (annals.sources.MirrorSource). */
  function mirrorNote(scope) {
    var s = knownSources.filter(function (x) { return x.name === scope && x.machine; })[0];
    if (!s) return null;
    return h("p", { class: "muted mirror-note" }, s.pushed_at
      ? ["Mirror of " + s.machine + ", last pushed ", ageEl(s.pushed_at), "."]
      : ["Mirror of " + s.machine + ". It has no valid time of its last push, so it may be out of date."]);
  }

  /* -------- rendering one file by its kind ---------------------------------------- */
  /* A file is shown through a context that says where its bytes are and where its
     neighbours open, so a published document and a file of a folder source (a ledger)
     render the same way:
       raw(rel)   the url of the file itself     view(rel)  where a link to it opens here
       known(rel) whether rel exists              main, text the main file and its inline text */
  function docCtx(m) {
    var files = m.files || [];
    return {
      title: m.title, main: m.main, text: m.text, sizes: m.sizes || {}, files: files, pdf: m.pdf || null,
      answerTo: { doc: m.id, version: m.version || 1 },   /* a page of this document may send an answer back */
      raw: function (rel) { return rawUrl(m.id, rel); },
      exportUrl: function (fmt, rel) { return exportUrl(m.id, fmt, rel === m.main ? "" : rel); },
      view: function (rel) { return (m.file_kinds || {})[rel] === "file" ? null : fileUrl(m.id, rel); },
      known: function (rel) { return files.indexOf(rel) >= 0; },
      /* a file published beside this one is its own document: a group sibling (by path,
         then by bare name), else the document published from that very file (exact path
         only: path_links); {id, file?} */
      sibling: function (rel) {
        var s = m.siblings || {}, p = m.path_links || {};
        if (s.hasOwnProperty(rel)) return { id: s[rel] };
        if (p.hasOwnProperty(rel)) return p[rel];
        return s.hasOwnProperty(basename(rel)) ? { id: s[basename(rel)] } : null;
      }
    };
  }
  function itemCtx(it) {
    return {
      title: it.title, main: it.id, text: it.text, sizes: {},
      raw: function (rel) { return filesUrl(it.source, rel); },
      view: function (rel) { return itemHref({ source: it.source, id: rel }); },
      /* the server answers 404 for a missing one; one above the source's root is none of its */
      known: function (rel) { return rel.indexOf("../") !== 0 && rel !== ".."; }
    };
  }

  /* Relative links in a markdown file point at its neighbours: images load from their raw
     url, links to other files open them here. */
  function rebase(article, ctx, fromRel) {
    var dir = dirname(fromRel);
    function relOf(u) {
      if (!u || /^([a-z][a-z0-9+.-]*:|\/\/|\/|#)/i.test(u)) return null;
      var parts = (dir + u.split("#")[0].split("?")[0]).split("/"), out = [];
      /* a ".." that leaves the document's root is kept: such a link names a file beside it
         where it was published, which the server may know as another document (siblings) */
      parts.forEach(function (p) {
        if (p === "..") { if (out.length && out[out.length - 1] !== "..") out.pop(); else out.push(".."); }
        else if (p && p !== ".") out.push(p);
      });
      return decode(out.join("/")) || null;
    }
    function resolve(u) { var rel = relOf(u); return rel && ctx.known(rel) ? rel : null; }
    article.querySelectorAll("img[src], video[src], audio[src], source[src]").forEach(function (el) {
      var rel = resolve(el.getAttribute("src")); if (rel) el.setAttribute("src", ctx.raw(rel));
    });
    article.querySelectorAll("a[href]").forEach(function (a) {
      var href = a.getAttribute("href"), rel = resolve(href);
      if (!rel) {
        var sib = ctx.sibling && relOf(href) ? ctx.sibling(relOf(href)) : null;
        if (!sib) return;
        var hash = href.indexOf("#") >= 0 ? href.slice(href.indexOf("#")) : "";
        var doc = BASE + "/d/" + encodeURIComponent(sib.id) + (sib.file ? "?f=" + encodeURIComponent(sib.file) : "") + hash;
        a.setAttribute("href", doc);
        a.addEventListener("click", function (e) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); go(doc); });
        return;
      }
      var to = ctx.view(rel);
      if (!to) { a.setAttribute("href", ctx.raw(rel)); return; }
      a.setAttribute("href", to);
      a.addEventListener("click", function (e) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); go(to); });
    });
  }

  function textOf(ctx, rel) {
    if (rel === ctx.main && typeof ctx.text === "string") return Promise.resolve(ctx.text);
    return fetch(ctx.raw(rel), { credentials: "same-origin" }).then(function (r) { if (!r.ok) throw new Error(r.statusText); return r.text(); });
  }

  /* -------- page actions: one declared list, one bar ----------------------------------- */
  /* Every action of a page is a spec {section, label, hint, icon, href|run, ...}; the bar
     shows the primary ones and puts the rest in one "Actions" menu, grouped by section
     (Share, Copy, Download, View, Manage), each with the same icon-and-label row, a
     tooltip, and the keyboard (arrows, Home/End, Esc, type to open). On a phone the menu is
     a bottom sheet with 44px rows. A recipient of a share link gets the same bar without
     the owner's sections. */
  var ACTION_SECTIONS = [["do", ""], ["copy", "Copy"], ["download", "Download"], ["view", "View"], ["manage", "Manage"], ["arrange", ""]];

  /* -------- the actions a reader may put on the bar, in their default order -------------- */
  /* The one list behind the bar, the More menu and Settings. An action names its row here by
     `id`, and the bar shows its short `bar` label (ten characters at most, so five fit across
     a phone). An action with no id (Move to bin, Restore) always stays in More: nothing that
     destroys goes on a reading bar. (The bin's own pick bar pins Restore: there it is the
     main action, and one Undo takes it back.) */
  /* `scope` declares each action's form on a pick (tw-frontend-ux principle 13): "set" takes
     the pick as one argument, "each" applies per document, "one" means nothing for several,
     with `why` naming the form that serves a pick instead. */
  var BAR_ACTIONS = [
    { id: "share", bar: "Share", icon: "share", label: "Share", applies: "Any document, group or pick", scope: "set" },
    { id: "file", bar: "One file", icon: "file", label: "One file", applies: "Documents with text or images", scope: "set" },
    { id: "listen", bar: "Listen", icon: "listen", label: "Listen", applies: "Documents that can be spoken", scope: "set" },
    { id: "tags", bar: "Tags", icon: "tag", label: "Tags", applies: "Picks of documents", scope: "each" },
    { id: "highlights", bar: "Highlights", icon: "highlight", label: "Highlights", applies: "Text you can highlight", scope: "one", why: "one page's passages" },
    { id: "discuss", bar: "Discuss", icon: "discuss", label: "Discuss with AI", applies: "Any one document", scope: "one", why: "one document is discussed at a time" },
    { id: "pdf", bar: "PDF", icon: "filedown", label: "Download as PDF", applies: "Markdown, and web pages with a ready-made PDF", scope: "one", why: "One file makes one PDF of a pick" },
    { id: "copy-text", bar: "Copy text", icon: "copy", label: "Copy the text or source", applies: "Markdown and text files", scope: "one", why: "One file copies the text of a pick" },
    { id: "open", bar: "Open", icon: "open", label: "Open the file on its own", applies: "Any file", scope: "one", why: "opens one file" },
    { id: "address", bar: "Copy URL", icon: "copy", label: "Copy my private address", applies: "Every page", scope: "one", why: "Share gives the addresses of a pick" },
    { id: "markdown", bar: "Markdown", icon: "filedown", label: "Download as Markdown", applies: "Markdown", scope: "one", why: "One file makes one Markdown of a pick" },
    { id: "print", bar: "Print", icon: "printer", label: "Print or save as PDF", applies: "Web pages", scope: "one", why: "One file makes one PDF of a pick" },
    { id: "original", bar: "Original", icon: "download", label: "Download the original file", applies: "Any file; a pick as one .zip, a folder for each document", scope: "set" },
    { id: "web-page", bar: "Web page", icon: "open", label: "Open as a web page", applies: "Markdown", scope: "one", why: "One file makes one web page of a pick" },
    { id: "group", bar: "To group", icon: "listplus", label: "Add to group", applies: "Groups and picks", scope: "set" }
  ];
  var BAR_IDS = BAR_ACTIONS.map(function (a) { return a.id; });
  /* ids an action had before, as saved in a reader's settings: old -> new. When an action
     takes the id "links" (a list of a document's own links), drop this entry: by then every
     reader's next save has written "share". */
  var BAR_RENAMED = { links: "share" };
  function barEntry(id) { return BAR_ACTIONS[BAR_IDS.indexOf(id)] || null; }
  /* How many buttons come before More, by the width of the window (fixed per class, never
     measured, so a bar does not change with a document's labels, and Settings can say where
     the cut falls). The view toggles (Source) count among them. */
  var BAR_SLOTS = [[360, 3], [641, 4], [1024, 5], [Infinity, 6]];
  function barSlots() {
    var w = window.innerWidth;
    for (var i = 0; i < BAR_SLOTS.length; i++) if (w < BAR_SLOTS[i][0]) return BAR_SLOTS[i][1];
    return BAR_SLOTS[BAR_SLOTS.length - 1][1];
  }

  /* -------- settings: each reader's, kept by the server for all their devices ------------ */
  /* The page owns each section's schema: its default and how a saved value is read (a
     newer page may know actions an older save does not name: they join at their default
     place, never dropped). The server keeps the sections (annals.prefs); this browser keeps
     a copy to draw the first screen. A share link or a reader who is not the owner has no
     settings: the defaults apply. */
  var SETTINGS = {
    bar: {
      dflt: function () { return { order: BAR_IDS.slice() }; },
      clean: function (v) {
        var seen = {}, order = (v && Array.isArray(v.order) ? v.order : []).map(function (id) {
          return BAR_RENAMED[id] || id;   /* an order saved before a rename keeps its place */
        }).filter(function (id) {
          var ok = typeof id === "string" && BAR_IDS.indexOf(id) >= 0 && !seen[id];
          seen[id] = true;
          return ok;
        });
        BAR_IDS.forEach(function (id, i) {
          if (seen[id]) return;
          var before = BAR_IDS.slice(0, i).reverse().filter(function (b) { return order.indexOf(b) >= 0; })[0];
          order.splice(before ? order.indexOf(before) + 1 : 0, 0, id);
        });
        return { order: order };
      }
    }
  };
  /* asked when drawing, never at load: a room, and a server keeping settings, are only known
     once /sources answered */
  function prefsLive() { return !SHARE && !READER && PREFS; }
  var PREFS_KEY = "prefs@" + BASE;   /* this browser's copy, apart for each annals on the origin */
  var prefsCache = (function () {
    if (SHARE) return {};
    try { var v = JSON.parse(readPref(PREFS_KEY, "{}")); return v && typeof v === "object" ? v : {}; } catch (e) { return {}; }
  })();
  function setting(name) { var sec = SETTINGS[name]; return sec.clean((prefsLive() && prefsCache[name]) || sec.dflt()); }
  function isDefault(name) { return !prefsCache[name] || JSON.stringify(setting(name)) === JSON.stringify(SETTINGS[name].dflt()); }
  function keepPrefs(all) {
    if (JSON.stringify(all || {}) === JSON.stringify(prefsCache)) return;
    prefsCache = all || {};
    writePref(PREFS_KEY, JSON.stringify(prefsCache));
    redrawBars();
  }
  /* Applied at once here; sent to the server one save after another, so quick taps arrive in
     order, and only the answer to the last one is taken (an earlier answer would undo a later
     tap). `value` null goes back to the default. */
  var saving = Promise.resolve(), saveSeq = 0;
  function saveSetting(name, value) {
    var all = Object.assign({}, prefsCache);
    if (value) all[name] = value; else delete all[name];
    keepPrefs(all);
    var seq = ++saveSeq;
    saving = saving.then(function () {
      return (value
        ? api("/prefs/" + name, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(value) })
        : api("/prefs/" + name, { method: "DELETE" }))
        .then(function (answer) { if (seq === saveSeq) keepPrefs(answer); })
        .catch(function (e) { if (e.message !== "login") toast("Could not save the setting: " + (e.message || e), 4000); });
    });
    return saving;
  }
  function loadPrefs() {
    if (SHARE) return;
    sources().then(function () {
      if (prefsLive()) api("/prefs").then(function (all) { if (!saveSeq) keepPrefs(all); }).catch(function () { /* the copy here stands */ });
    });
  }

  /* every bar on the page, redrawn when the settings or the window's width class change */
  var liveBars = [], drawnSlots = barSlots();
  function redrawBars() { liveBars = liveBars.filter(function (b) { return b.el.isConnected; }); liveBars.forEach(function (b) { b.draw(); }); }
  window.addEventListener("resize", function () { var n = barSlots(); if (n !== drawnSlots) { drawnSlots = n; redrawBars(); } });
  /* Which of `cands` go on the bar: those in the reader's order that apply here, as many as
     the width allows after `used` slots; the rest, in More. */
  function splitBar(cands, used) {
    var order = setting("bar").order, n = Math.max(0, barSlots() - used);
    var on = cands.filter(function (a) { return a && order.indexOf(a.id) >= 0; })
      .sort(function (a, b) { return order.indexOf(a.id) - order.indexOf(b.id); }).slice(0, n);
    return { bar: on, menu: cands.filter(function (a) { return a && on.indexOf(a) < 0; }) };
  }
  /* one action as a bar button: its short label, its full name in the tooltip */
  function barButton(a) {
    var e = barEntry(a.id), inner = [icon((e && e.icon) || a.icon), h("span", { class: "lbl" }, [e ? e.bar : a.bar || a.label])];
    var attrs = { class: "btn tile" + (a.result ? " result" : ""), "data-action": a.id, "data-result": a.result ? a.id : null,
      "aria-haspopup": a.result ? "dialog" : null, title: a.hint ? a.label + ": " + a.hint : a.label,
      "aria-label": !e && a.bar ? a.label : null };   /* a short bar label is still named in full */
    if (a.href) return h("a", Object.assign(attrs, { href: a.href, download: a.download || null, target: a.newTab ? "_blank" : null, rel: a.newTab ? "noopener" : null }), inner);
    var el = h("button", Object.assign(attrs, { type: "button", onclick: function () { a.run(el); } }), inner);
    return el;
  }
  /* the last row of every More: where the bar's order is chosen */
  var ARRANGE_ACTION = { section: "arrange", label: "Arrange document buttons…", hint: "Choose which actions are buttons and which stay in More", icon: "settings",
    run: function () { go(BASE + "/settings#bar"); } };
  var ICONS = {
    share: "M4 12v7a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-7M16 6l-4-4-4 4M12 2v14",
    listen: "M4 14v-2a8 8 0 0 1 16 0v2M4 14a2 2 0 0 1 2-2h1v7H6a2 2 0 0 1-2-2zM20 14a2 2 0 0 0-2-2h-1v7h1a2 2 0 0 0 2-2z",
    link: "M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1",
    copy: "M9 9h10a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V10a1 1 0 0 1 1-1zM5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1",
    download: "M12 3v12M7 10l5 5 5-5M5 21h14",
    file: "M14 3H7a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1V7zM14 3v4h4",
    open: "M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
    trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
    restore: "M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5",
    more: "M5 12h.01M12 12h.01M19 12h.01",
    check: "M5 12.5l4.5 4.5L19 7.5",
    code: "M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16",
    notebook: "M6 3h11a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H6zM6 3v18M10 8h5M10 12h5M3 7h3M3 12h3M3 17h3",
    rename: "M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4",
    /* tag: path data from Lucide (ISC licence, https://lucide.dev) */
    tag: "M12.6 2.6A2 2 0 0 0 11.2 2H4a2 2 0 0 0-2 2v7.2a2 2 0 0 0 .6 1.4l8.7 8.7a2.4 2.4 0 0 0 3.4 0l6.6-6.6a2.4 2.4 0 0 0 0-3.4zM7.5 7.5h.01",
    prev: "M15 18l-6-6 6-6",
    next: "M9 18l6-6-6-6",
    up: "M18 15l-6-6-6 6",
    down: "M6 9l6 6 6-6",
    top: "M17 11l-5-5-5 5M17 18l-5-5-5 5",
    back: "M19 12H5M12 19l-7-7 7-7",
    /* printer, list-plus, file-down: path data from Lucide (ISC licence, https://lucide.dev) */
    printer: "M6 9V2h12v7M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2M6 14h12v8H6z",
    listplus: "M11 12H3M16 6H3M16 18H3M18 9v6M21 12h-6",
    filedown: "M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7zM14 2v4a2 2 0 0 0 2 2h4M12 18v-6M9 15l3 3 3-3",
    /* the gear: path data from Lucide's "settings" (ISC licence, https://lucide.dev) */
    settings: "M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    /* the highlighter: path data from Lucide (ISC licence, https://lucide.dev), as in the vendored widget */
    highlight: "M9 11l-6 6v3h9l3-3M22 12l-4.6 4.6a2 2 0 0 1-2.8 0l-5.2-5.2a2 2 0 0 1 0-2.8L14 4",
    /* Discuss with AI: a speech bubble and a sparkle, the ICON_PATHS of discuss-with-ai (MIT) */
    discuss: "M10.5 4H5a2 2 0 0 0-2 2v14.5l3.5-3.5H19a2 2 0 0 0 2-2v-1.5M18 1.5Q19.35 4.65 22.5 6Q19.35 7.35 18 10.5Q16.65 7.35 13.5 6Q16.65 4.65 18 1.5Z"
  };
  function svgPath(name) {
    return '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="' + (ICONS[name] || ICONS.file) + '"/></svg>';
  }
  function icon(name) { return h("span", { class: "ico", "aria-hidden": "true", html: svgPath(name) }); }
  /* Saves what the server makes for `url` (a PDF takes a few seconds, so say so); a failure
     says why and leaves the page as it was. */
  var downloading = {};   /* one at a time per url: a second tap would start a second PDF job */
  function saveDownload(url, label) {
    if (downloading[url]) return toast("Still preparing the " + label + "…");
    downloading[url] = true;
    toast("Preparing " + label + "…", 30000);
    return fetch(url, { credentials: "same-origin" }).then(function (r) {
      if (r.status === 401) { if (SHARE) location.reload(); else toLogin(); throw new Error("login"); }
      if (!r.ok) return r.json().catch(function () { return {}; }).then(function (b) { throw new Error(b.detail || r.statusText); });
      var name = ((r.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/) || [])[1] || "download";
      return r.blob().then(function (blob) {
        var a = h("a", { href: URL.createObjectURL(blob), download: name });
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(a.href); }, 10000);
        toast("Saved " + name);
      });
    }).catch(function (e) { if (e.message !== "login") toast("Could not make the " + label + ": " + (e.message || e), 4000); })
      .then(function () { delete downloading[url]; });
  }
  /* The page's ready PDF: a file of the document, or an http(s) link the page declared;
     anything else (a malformed or javascript: link an agent wrote) is not offered. */
  function readyPdf(ctx, rel) {
    if (ctx.known(ctx.pdf)) return ctx.raw(ctx.pdf);
    try {
      var u = new URL(ctx.pdf, location.origin + ctx.raw(rel));
      return u.protocol === "https:" || u.protocol === "http:" ? u.href : null;
    } catch (e) { return null; }
  }
  /* The download actions for one file: a markdown file is exported (.md, PDF); anything else
     is the file itself. */
  function downloadActions(ctx, rel, kind) {
    if (kind === "md" && ctx.exportUrl) return [
      { id: "markdown", section: "download", label: "Markdown (.md)", hint: "Save the text as a .md file named after the title", icon: "file", run: function () { return saveDownload(ctx.exportUrl("md", rel), "Markdown"); } },
      { id: "pdf", section: "download", label: "PDF", hint: "Save a titled PDF with the images inside; other media are linked", icon: "download", run: function () { return saveDownload(ctx.exportUrl("pdf", rel), "PDF"); } }
    ];
    if (kind === "md") return [];
    /* a page annals printed at publish time (annals.pagepdf) has its PDF ready: offered here,
       first, since the page's own button is not drawn inside annals */
    var ready = kind === "html" && rel === ctx.main && ctx.pdf ? readyPdf(ctx, rel) : null;
    if (kind === "html") return [
      ready ? { id: "pdf", section: "download", label: "PDF", hint: "The ready-made PDF of this page", icon: "download", href: ready, download: ctx.known(ctx.pdf) ? basename(ctx.pdf) : null, newTab: !ctx.known(ctx.pdf) } : null,
      { id: "print", section: "download", label: ready ? "Print…" : "Print / Save as PDF", hint: ready ? "Print it, or save a PDF with your own settings" : "Open the page alone and print it; Save as PDF there keeps the layout exactly", icon: "download", href: ctx.raw(rel) + "?print=1", newTab: true },
      { id: "original", section: "download", label: "Original file", hint: "Save the file as it is", icon: "download", href: downloadUrl(ctx.raw(rel)), download: basename(rel) }
    ].filter(Boolean);
    return [{ id: "original", section: "download", label: kind === "file" ? "File" : "Original file", hint: "Save the file as it is", icon: "download", href: downloadUrl(ctx.raw(rel)), download: basename(rel) }];
  }
  function actionItem(a, close, returnTo) {
    var e = barEntry(a.id), inner = [icon((e && e.icon) || a.icon), h("span", { class: "lbl" }, [a.label, a.hint ? h("span", { class: "menuhint" }, [a.hint]) : null])];
    var attrs = { role: "menuitem", class: "menuitem" + (a.danger ? " danger" : ""), title: a.hint || null, tabindex: "-1" };
    if (a.href) {
      Object.assign(attrs, { href: a.href, download: a.download || null, target: a.newTab ? "_blank" : null, rel: a.newTab ? "noopener" : null, onclick: close });
      return h("a", attrs, inner);
    }
    attrs.type = "button"; attrs.onclick = function () { close(); a.run(returnTo); };
    return h("button", attrs, inner);
  }
  /* While `panel` is open, a finger on it or on its scrim (all inside `root`) never moves the
     page behind: a drag scrolls the panel where it can, and is refused otherwise. The style
     sheet's overflow: hidden does that too, except on iOS, which scrolls past it. On a phone,
     where the panel is a sheet with a grabber, a swipe down from its top closes it.
     The listeners sit on `root`, so they go with it when the page is drawn again. */
  var SWIPE = { top: 48 /* px of the sheet it may start in */, close: 60 /* px down that close it */ };
  function holdPage(root, panel, isOpen, close) {
    var from = null;   /* the touch under way: {y, last, swipe, by} */
    function room(el, down) {   /* can anything from `el` up to the panel still scroll that way? */
      for (; el && root.contains(el); el = el.parentElement) {
        var gap = el.scrollHeight - el.clientHeight;
        if (gap > 0 && /auto|scroll/.test(getComputedStyle(el).overflowY) && (down ? el.scrollTop > 0 : el.scrollTop < gap - 1)) return true;
        if (el === panel) return false;
      }
      return false;
    }
    function drop() { from = null; panel.style.transform = ""; }
    root.addEventListener("touchstart", function (e) {
      drop();
      if (!isOpen() || e.touches.length > 1) return;
      var y = e.touches[0].clientY;
      from = { y: y, last: y, by: 0, swipe: phoneSheet() && panel.contains(e.target) && panel.scrollTop <= 0 && y - panel.getBoundingClientRect().top <= SWIPE.top };
    }, { passive: true });
    root.addEventListener("touchmove", function (e) {
      if (!isOpen() || !from || e.touches.length > 1) return;   /* two fingers zoom */
      var y = e.touches[0].clientY, down = y > from.last;
      from.last = y;
      from.by = from.swipe ? Math.max(0, y - from.y) : 0;
      if (from.by) panel.style.transform = "translateY(" + from.by + "px)";
      if (e.cancelable && (from.by || !room(e.target, down))) e.preventDefault();
    }, { passive: false });
    root.addEventListener("touchend", function () {
      var closes = from && from.by >= SWIPE.close;
      drop();
      if (closes) close();
    });
    root.addEventListener("touchcancel", drop);
  }
  /* the width at which style.css makes a menu a sheet from the bottom */
  function phoneSheet() { return window.matchMedia("(max-width: 640px)").matches; }
  function actionMenu(actions) {
    if (prefsLive()) actions = actions.concat([ARRANGE_ACTION]);
    if (!actions.length) return null;
    var open = false, wasAt = 0, root = h("div", { class: "menu-wrap" });
    var btn = h("button", { class: "btn menu-btn", type: "button", "aria-haspopup": "menu", "aria-expanded": "false", "aria-label": "More actions" }, [icon("more"), h("span", { class: "lbl" }, ["More"])]);
    var menu = h("div", { class: "menu", role: "menu", "aria-label": "More actions", hidden: "" });
    var scrim = h("div", { class: "menu-scrim", hidden: "", onclick: function () { setOpen(false); } });
    ACTION_SECTIONS.forEach(function (sec) {
      var rows = actions.filter(function (a) { return a.section === sec[0]; });
      if (!rows.length) return;
      menu.appendChild(h("div", { class: "menu-group" + (sec[0] === "arrange" ? " menu-arrange" : ""), role: "group", "aria-label": sec[1] || null }, [sec[1] ? h("div", { class: "menu-title", "aria-hidden": "true" }, [sec[1]]) : null].concat(rows.map(function (a) { return actionItem(a, function () { setOpen(false, true); }, btn); }))));
    });
    function items() { return Array.prototype.slice.call(menu.querySelectorAll("[role=menuitem]")); }
    function setOpen(v, keepFocus) {
      open = v; btn.setAttribute("aria-expanded", String(v)); menu.hidden = !v; scrim.hidden = !v;
      if (v) { wasAt = btn.getBoundingClientRect().top; document.addEventListener("keydown", onKey, true); document.addEventListener("pointerdown", onOutside, true); }
      else {
        document.removeEventListener("keydown", onKey, true); document.removeEventListener("pointerdown", onOutside, true);
        if (!keepFocus) btn.focus();
        /* what the reader sees stays: by the button, not by scrollY, which the browser corrects
           itself when content above the bar grows */
        if (root.isConnected && phoneSheet()) window.scrollBy(0, btn.getBoundingClientRect().top - wasAt);
      }
    }
    function onOutside(e) { if (!root.contains(e.target)) setOpen(false, true); }
    function onKey(e) {
      if (!menu.isConnected) return setOpen(false, true);   /* the page changed under an open menu */
      var list = items(), i = list.indexOf(document.activeElement);
      if (e.key === "Escape") { e.preventDefault(); setOpen(false); }
      else if (e.key === "ArrowDown") { e.preventDefault(); list[(i + 1) % list.length].focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); list[(i - 1 + list.length) % list.length].focus(); }
      else if (e.key === "Home") { e.preventDefault(); list[0].focus(); }
      else if (e.key === "End") { e.preventDefault(); list[list.length - 1].focus(); }
      else if (e.key === "Tab") setOpen(false, true);
    }
    btn.addEventListener("click", function () { setOpen(!open); if (!open) return; items()[0].focus(); });
    btn.addEventListener("keydown", function (e) { if (e.key === "ArrowDown" && !open) { e.preventDefault(); setOpen(true); items()[0].focus(); } });
    root.appendChild(btn); root.appendChild(scrim); root.appendChild(menu);
    holdPage(root, menu, function () { return open; }, function () { setOpen(false); });
    return root;
  }
  /* A bin action that ignores a second press while the first runs, and says why it failed. */
  function binOnce(work) {
    var busy = false;
    return function () {
      if (busy) return;
      busy = true;
      return work().catch(failToast).then(function () { busy = false; });
    };
  }
  /* view: controls that change how it is shown (Rendered | Source), always first; results
     (resultActions) and actions: one list, the first that fit on the bar in the reader's
     order, the rest in More. Any may be empty. */
  function actionBar(parts) {
    var el = h("div", { class: "toolbar actionbar", role: "toolbar", "aria-label": "Page actions" });
    var view = parts.view || [], cands = (parts.results || []).concat(parts.actions || []).filter(Boolean);
    function draw() {
      var split = splitBar(cands, view.length);
      el.innerHTML = "";
      [parts.lead || null].concat(view, split.bar.map(barButton), [actionMenu(split.menu)]).forEach(function (c) { if (c) el.appendChild(c); });
    }
    draw();
    liveBars.push({ el: el, draw: draw });
    return el;
  }
  /* This page's own address: it needs the owner's login, so it is for the owner's use, never
     for sending (Share makes those). */
  var COPY_ADDRESS = function () {
    /* a document's or group's address is what the owner's agents read with `annals aggregate` */
    var readable = /\/(d|g)\/[^/]+$/.test(location.pathname);
    return { id: "address", section: "copy", label: "Copy my private address", hint: readable ? "Opens only with your login; your own agents read it with annals" : "Opens only with your login",
      icon: "link", run: function () { return copyText(readable ? location.origin + location.pathname : location.href); } };
  };

  /* Renders `rel` into a container; returns {view, actions} for the page's action bar. */
  /* -------- audio: the fleet's player, with the timed text published beside it ------ */
  /* An audio file plays in @zodal/speech's player (vendored under ui/vendor/zodal-speech/,
     see scripts/vendor-zodal-speech.sh): seek bar, skips, speed, and a transcript (tap a line
     to play from it) and chapters when they were published beside the audio as
     <stem>.cues.json, <stem>.vtt or <stem>.srt, and <stem>.chapters.vtt (SIDECARS, the same
     names annals.store reads). The <audio> element is made here, at once, so the listening
     panel tracks it and moves it to where the reader stopped; the player adopts it, source and
     place, once its script has loaded, and if that fails it keeps the browser's controls. */
  var SPEECH_UI = "vendor/zodal-speech/";
  var SIDECARS = { cues: ".cues.json", vtt: ".vtt", srt: ".srt", chapters: ".chapters.vtt" };
  var SIDECAR = {
    maxBytes: 8 * 1024 * 1024,  /* a bigger one is left out: the audio plays without it */
    waitMs: 10000               /* a sidecar slower than this is left out */
  };
  var speechReady, mountedPlayer = null;  /* the player on screen; page() destroys it */
  function dropPlayer() { if (mountedPlayer) { mountedPlayer.destroy(); mountedPlayer = null; } }
  function loadStyle(name) {
    return new Promise(function (ok, ko) {
      var l = h("link", { rel: "stylesheet", href: UI + "/" + name });
      l.onload = ok; l.onerror = function () { ko(new Error("could not load " + name)); };
      document.head.appendChild(l);
    });
  }
  function withSpeechPlayer() {
    if (window.ZodalSpeech) return Promise.resolve(window.ZodalSpeech);
    speechReady = speechReady || Promise.all([loadScript(SPEECH_UI + "player.iife.js"), loadStyle(SPEECH_UI + "styles.css")])
      .then(function () { return window.ZodalSpeech; }, function (e) { speechReady = null; throw e; });
    return speechReady;
  }
  function stemOf(rel) { var dot = rel.lastIndexOf("."); return dot > rel.lastIndexOf("/") ? rel.slice(0, dot) : rel; }
  function isTime(x) { return typeof x === "number" && isFinite(x) && x >= 0; }
  /* A cues JSON is a list of cues, or an object with "cues" (and "chapters"): the shape of
     @zodal/speech's track. Anything malformed in it is dropped, not fatal. */
  function cuesFromJson(j) {
    var list = Array.isArray(j) ? j : (j && Array.isArray(j.cues) ? j.cues : []);
    return list.filter(function (c) { return c && isTime(c.start) && isTime(c.end) && typeof c.text === "string"; }).map(function (c) {
      var out = { start: c.start, end: c.end, text: c.text };
      if (typeof c.speaker === "string") out.speaker = c.speaker;
      if (Number.isInteger(c.segment) && c.segment >= 0) out.segment = c.segment;
      if (Array.isArray(c.words)) out.words = c.words.filter(function (w) { return Array.isArray(w) && w.length === 3 && isTime(w[0]) && isTime(w[1]) && typeof w[2] === "string"; });
      return out;
    }).sort(function (a, b) { return a.start - b.start; });
  }
  function chaptersFrom(list) {
    return (Array.isArray(list) ? list : []).filter(function (c) { return c && isTime(c.start) && typeof (c.title || c.text) === "string"; })
      .map(function (c) { return { start: c.start, title: c.title || c.text }; });
  }
  /* The transcript and chapters published beside `rel`: the richest that is there wins
     (cues JSON, with words and paragraphs, over .vtt over .srt). A missing or bad one is
     left out: the audio still plays. */
  function timedTextOf(ctx, rel, ZS) {
    var stem = stemOf(rel), files = ctx.files || [];
    function get(suffix, parse) {
      var want = (stem + suffix).toLowerCase();  /* talk.VTT is talk.vtt, as annals.store reads it */
      var f = files.filter(function (x) { return x !== rel && x.toLowerCase() === want; })[0];
      if (!f || (ctx.sizes[f] || 0) > SIDECAR.maxBytes) return Promise.resolve(null);
      var late = new Promise(function (ok) { setTimeout(function () { ok(null); }, SIDECAR.waitMs); });
      return Promise.race([textOf(ctx, f).then(parse), late]).catch(function () { return null; });
    }
    return Promise.all([
      get(SIDECARS.cues, JSON.parse), get(SIDECARS.vtt, ZS.parseWebVtt), get(SIDECARS.srt, ZS.parseWebVtt), get(SIDECARS.chapters, ZS.parseWebVtt)
    ]).then(function (r) {
      var json = r[0], fromJson = json ? cuesFromJson(json) : [];
      var vttCues = (r[1] || r[2] || []).map(function (c) { var o = { start: c.start, end: c.end, text: c.text }; if (c.speaker) o.speaker = c.speaker; return o; });
      return {
        cues: fromJson.length ? fromJson : vttCues,
        chapters: r[3] ? chaptersFrom(r[3]) : chaptersFrom(json && !Array.isArray(json) ? json.chapters : null)
      };
    });
  }
  function audioPlayer(ctx, rel) {
    var src = ctx.raw(rel);
    var box = h("div", { class: "media audio full speech loading" });
    var el = h("audio", { src: src, preload: "metadata" });
    var status = h("div", { class: "media-status" }, [h("span", { class: "spinner" }), h("span", { class: "media-msg" }, [""])]);
    box.appendChild(el); box.appendChild(status);
    function native() { el.setAttribute("controls", ""); box.classList.remove("loading"); status.remove(); }
    withSpeechPlayer().then(function (ZS) {
      return timedTextOf(ctx, rel, ZS).then(function (tt) {
        if (!box.isConnected) return;  /* the reader moved on while it loaded */
        dropPlayer();
        mountedPlayer = ZS.mount(box, { title: ctx.title || basename(rel), audio: { src: src }, filename: basename(rel), cues: tt.cues, chapters: tt.chapters }, { audio: el });
        box.classList.remove("loading"); status.remove();
      });
    }).catch(native);
    return box;
  }

  /* the text of a file is on screen (again): what was kept on it is found and drawn again */
  function drawn(ctx) { if (ctx.onDrawn) ctx.onDrawn(); }
  function renderFile(ctx, rel, kind, container) {
    var view = [], actions = [];
    if (kind === "md") {
      var mode = readPref("mdmode", "rendered"), text = "";
      /* one toggle, pressed while the markdown source shows (one row of controls on a phone) */
      var seg = h("button", { class: "btn view-toggle", type: "button", "aria-pressed": String(mode === "source"), title: "Show the Markdown source", onclick: function () {
        mode = mode === "source" ? "rendered" : "source"; writePref("mdmode", mode); draw();
      } }, [icon("code"), h("span", { class: "lbl" }, ["Source"])]);
      function draw() {
        seg.setAttribute("aria-pressed", String(mode === "source"));
        container.innerHTML = "";
        if (mode === "source") { container.appendChild(h("pre", { class: "source" }, [text])); withCodeCopy(container); drawn(ctx); return; }
        withMarked().then(function (mk) {
          var art = h("article", { class: "rendered", html: safeHtml(linkOutsideMedia(mk.parse(text, { gfm: true, breaks: false }))) });
          rebase(art, ctx, rel); withCodeCopy(art); container.innerHTML = ""; container.appendChild(art);
          if (window.annalsTables) window.annalsTables.enhance(art);
          return drawDiagrams(art).then(function () { drawn(ctx); });
        }).catch(function (e) { container.appendChild(h("p", { class: "err" }, [String(e.message || e)])); });
      }
      container.appendChild(h("p", { class: "muted" }, ["Loading…"]));
      textOf(ctx, rel).then(function (t) { text = t; draw(); }).catch(function (e) { container.innerHTML = ""; container.appendChild(h("p", { class: "err" }, [String(e.message || e)])); });
      view.push(seg);
      actions.push({ id: "copy-text", section: "copy", label: "Copy source", hint: "Copy the markdown text", icon: "copy", run: function () { return copyText(text); } });
    } else if (kind === "text") {
      var pre = h("pre", { class: "source", "data-loading": "" }, ["Loading…"]), t2 = "";
      container.appendChild(pre);
      withCodeCopy(container);
      textOf(ctx, rel).then(function (t) { t2 = t; pre.textContent = t; pre.removeAttribute("data-loading"); drawn(ctx); }).catch(function (e) { pre.textContent = String(e.message || e); });
      actions.push({ id: "copy-text", section: "copy", label: "Copy text", hint: "Copy the file's text", icon: "copy", run: function () { return copyText(t2); } });
    } else if (kind === "html") {
      var pageFrame = h("iframe", { class: "frame", src: ctx.raw(rel), sandbox: FRAME_SANDBOX, title: ctx.title });
      if (ctx.answerTo) pageFrame.answers = { doc: ctx.answerTo.doc, version: ctx.answerTo.version, busy: false, sent: 0, said: false };
      container.appendChild(pageFrame);
    } else if (kind === "audio") {
      container.appendChild(audioPlayer(ctx, rel));
    } else if (kind === "image" || kind === "video" || kind === "pdf") {
      container.appendChild(mediaBox(kind, ctx.raw(rel), { name: rel, cls: "full" }));
    } else {
      container.appendChild(h("div", { class: "empty" }, [h("a", { class: "btn primary", href: ctx.raw(rel), download: basename(rel) }, ["Download " + basename(rel)]),
        ctx.sizes[rel] ? h("p", { class: "muted" }, [size(ctx.sizes[rel])]) : null]));
    }
    /* A markdown page on its own, rendered by the server: a link that can be opened full page
       or sent on, with the Download PDF button every annals-made page carries. */
    if (kind === "md" && ctx.exportUrl) actions.push({ id: "web-page", section: "view", label: "Open as web page", hint: "The rendered page on its own, with a Download PDF button", icon: "open", href: ctx.exportUrl("html", rel), newTab: true });
    actions.push({ id: "open", section: "view", label: kind === "html" ? "Open full page" : "Open raw", hint: "Open the file itself in a new tab", icon: "open", href: ctx.raw(rel), newTab: true });
    return { view: view, actions: actions.concat(downloadActions(ctx, rel, kind)) };
  }

  /* -------- the owner's tags on one item -------------------------------------------- */
  /* Saved as soon as a tag is added or removed (no Save button); a failed save puts the
     tags back and keeps what was typed. Tags live apart from the item: annals never edits
     a ledger. */
  var tagNamesReady;
  function tagNames() {
    tagNamesReady = tagNamesReady || api("/tags").then(function (b) { return Object.keys(b.tags || {}); }).catch(function () { tagNamesReady = null; return []; });
    return tagNamesReady;
  }
  function tagEditor(key, tags, listHref) {
    var current = (tags || []).slice(), saving = Promise.resolve();
    var box = h("div", { class: "tags-edit", "aria-label": "Tags" });
    var chips = h("span", { class: "chips" });
    var listId = "tag-names-" + Math.random().toString(36).slice(2);
    var datalist = h("datalist", { id: listId });
    var input = h("input", { type: "text", list: listId, placeholder: "Add a tag", "aria-label": "Add a tag", autocomplete: "off", enterkeyhint: "done", maxlength: "64" });
    function draw() {
      chips.innerHTML = "";
      current.forEach(function (t) {
        chips.appendChild(h("span", { class: "chip" }, [
          link(listHref + "?tag=" + encodeURIComponent(t), t, "chip-link"),
          h("button", { class: "chip-x", type: "button", "aria-label": "Remove tag " + t, onclick: function () { save(current.filter(function (x) { return x !== t; }), { remove: [t] }, "Removed “" + t + "”"); } }, ["×"])
        ]));
      });
    }
    /* one tag added or removed (POST /bulk/tags, the pick's own path with a pick of one), so a
       tag added meanwhile elsewhere is never overwritten by this page's older list */
    function save(next, change, msg, typed) {
      var before = current.slice();
      current = next; draw();
      saving = saving.then(function () {
        return bulkTags([{ key: key, add: change.add || [], remove: change.remove || [] }]).then(function (out) {
          if (!out.done.length) throw new Error((out.refused[0] || {}).why || "refused");
          current = out.done[0].tags || []; draw(); toast(msg);
          if (typed) input.value = "";
        }).catch(function (e) {
          current = before; draw(); toast("Not saved: " + (e.message || e));
        });
      });
      return saving;
    }
    var form = h("form", { class: "tag-add", onsubmit: function (e) {
      e.preventDefault();
      var t = input.value.replace(/\s+/g, " ").trim();
      if (!t) return;
      if (current.some(function (x) { return x.toLowerCase() === t.toLowerCase(); })) { input.value = ""; return; }
      save(current.concat([t]), { add: [t] }, "Tagged “" + t + "”", true);
    } }, [input, h("button", { class: "btn", type: "submit" }, ["Add"])]);
    input.addEventListener("focus", function () {
      tagNames().then(function (names) { datalist.innerHTML = ""; names.forEach(function (n) { datalist.appendChild(h("option", { value: n })); }); });
    }, { once: true });
    draw();
    box.appendChild(h("span", { class: "tags-label muted" }, ["Tags"]));
    box.appendChild(chips); box.appendChild(form); box.appendChild(datalist);
    return box;
  }

  /* -------- the files of a multi-file document: gallery, players, list ------------- */
  function filesPanel(m, opts) {
    var kinds = m.file_kinds || {}, sizes = m.sizes || {};
    var files = (m.files || []).filter(function (f) { return !(opts && opts.skip === f); });
    var images = files.filter(function (f) { return kinds[f] === "image"; });
    var videos = files.filter(function (f) { return kinds[f] === "video"; });
    var audios = files.filter(function (f) { return kinds[f] === "audio"; });
    var others = files.filter(function (f) { return ["image", "video", "audio"].indexOf(kinds[f]) < 0; });
    var out = h("div", { class: "files" });
    if (images.length) {
      /* a folder of renders can hold thousands: thumbnails, a page at a time */
      var grid = h("div", { class: "gallery" }), shown = 0;
      var more = h("button", { class: "btn more", onclick: function () { addTiles(); } }, [""]);
      function addTiles() {
        images.slice(shown, shown + GALLERY_PAGE).forEach(function (f) {
          var to = fileUrl(m.id, f);
          grid.appendChild(h("a", { class: "tile", href: to, title: f, onclick: function (e) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); go(to); } },
            [mediaBox("image", thumbUrl(m.id, f, 320), { lazy: true, name: f, cls: "fill" }), h("span", { class: "tile-name" }, [basename(f)])]));
        });
        shown = Math.min(images.length, shown + GALLERY_PAGE);
        more.textContent = "Show " + Math.min(GALLERY_PAGE, images.length - shown) + " more of " + (images.length - shown);
        more.style.display = shown < images.length ? "" : "none";
      }
      addTiles();
      out.appendChild(h("section", null, [h("h3", null, [images.length + (images.length === 1 ? " image" : " images")]), grid, more]));
    }
    if (videos.length) out.appendChild(h("section", null, [h("h3", null, [videos.length + (videos.length === 1 ? " video" : " videos")])].concat(videos.map(function (f) {
      return h("figure", { class: "player" }, [mediaBox("video", rawUrl(m.id, f), { name: f }), h("figcaption", null, [link(fileUrl(m.id, f), f), sizes[f] ? " · " + size(sizes[f]) : "", " · ", downloadLink(rawUrl(m.id, f), f, "dl")])]);
    }))));
    if (audios.length) out.appendChild(h("section", null, [h("h3", null, [audios.length + " audio"])].concat(audios.map(function (f) {
      return h("figure", { class: "player audio-row" }, [h("figcaption", null, [link(fileUrl(m.id, f), basename(f)), sizes[f] ? " · " + size(sizes[f]) : "", " · ", downloadLink(rawUrl(m.id, f), f, "dl")]), mediaBox("audio", rawUrl(m.id, f), { name: f })]);
    }))));
    if (others.length) out.appendChild(h("section", null, [h("h3", null, [others.length + (others.length === 1 ? " other file" : " other files")]),
      h("ul", { class: "filelist" }, others.map(function (f) {
        return h("li", null, [kindBadge(kinds[f] || "file"), " ", kinds[f] === "file" ? h("a", { href: rawUrl(m.id, f), download: basename(f) }, [f]) : link(fileUrl(m.id, f), f),
          sizes[f] ? h("span", { class: "muted" }, [" " + size(sizes[f])]) : null,
          kinds[f] === "file" ? null : h("span", null, [" · ", downloadLink(rawUrl(m.id, f), f, "dl")])]);
      }))]));
    return out;
  }

  /* -------- the versions of a replaced document (annals publish --replace) ---------- */
  function versionsPanel(m) {
    var base = m.version_of || m.id, list = (m.versions || []).slice();
    if (!list.length) return null;
    var current = m.version_of ? m.current_version : m.version;
    var rows = list.map(function (v) {
      var here = m.version_of && v.n === m.version;
      return h("li", null, [here ? h("strong", null, ["Version " + v.n]) : link(BASE + "/d/" + base + "@" + v.n, "Version " + v.n),
        " · ", h("span", { title: when(v.created) }, [age(v.created)]), v.title ? h("span", { class: "muted" }, [" " + v.title]) : null]);
    }).reverse();
    rows.unshift(h("li", null, [m.version_of ? link(BASE + "/d/" + base, "Version " + current + " (current)") : h("strong", null, ["Version " + current + " (current)"])]));
    return h("details", { class: "more-files versions" }, [h("summary", null, ["Versions (" + (list.length + 1) + ")"]), h("ul", { class: "filelist" }, rows)]);
  }

  /* -------- the title, renamed in place (PATCH /docs/<id> or /groups/<id>) ------------ */
  /* A pencil beside the title turns it into a field: Enter or Save keeps the new name,
     Escape or Cancel puts the old one back. The press answers at once (the field opens,
     Save is pending while it saves); a refusal says why and leaves the field open. */
  function titleHead(title, path, onRenamed) {
    var wrap = h("div", { class: "title-row" });
    function show(t) {
      wrap.textContent = "";
      wrap.appendChild(h("h2", null, [t]));
      if (path) wrap.appendChild(h("button", { class: "icon-btn rename-btn", type: "button", title: "Rename", "aria-label": "Rename", onclick: function () { edit(t); } }, [icon("rename")]));
    }
    function edit(t) {
      var input = h("input", { class: "title-input", type: "text", value: t, "aria-label": "New title", maxlength: "200", enterkeyhint: "done" });
      var save = h("button", { class: "btn primary", type: "submit" }, ["Save"]);
      var form = h("form", { class: "title-edit", onsubmit: function (e) {
        e.preventDefault();
        var next = input.value.trim();
        if (!next || next === t) { show(t); return; }
        save.disabled = true; save.textContent = "Saving…";
        api(path, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: next }) }).then(function (m) {
          show(m.title); toast("Renamed"); lastList = null; document.title = m.title + " · " + NAME; if (onRenamed) onRenamed(m);
        }).catch(function (err) { save.disabled = false; save.textContent = "Save"; toast("Not renamed: " + (err.message || err)); });
      } }, [input, h("div", { class: "title-edit-buttons" }, [save, h("button", { class: "btn", type: "button", onclick: function () { show(t); } }, ["Cancel"])])]);
      input.addEventListener("keydown", function (e) { if (e.key === "Escape") { e.preventDefault(); show(t); } });
      wrap.textContent = "";
      wrap.appendChild(form);
      input.focus(); input.select();
    }
    show(title);
    return wrap;
  }

  /* -------- the interactive version of a page (annals publish --artifact) ----------- */
  /* The publisher and the API validate the link (annals.store.check_artifact_url); a meta
     written elsewhere is checked again here: an https link to claude.ai, nothing else. */
  var ARTIFACT_HOSTS = ["claude.ai"];
  function isClaudeLink(url) {
    var u;
    if (typeof url !== "string" || !/^https:\/\/[A-Za-z0-9\-._~:\/?#\[\]@!$&()*+,;=%]+$/.test(url)) return false;
    try { u = new URL(url); } catch (e) { return false; }
    var known = ARTIFACT_HOSTS.some(function (d) { return u.hostname === d || u.hostname.slice(-d.length - 1) === "." + d; });
    return u.protocol === "https:" && known && !u.username && !u.password && !u.port;
  }
  function artifactLink(m) {
    if (!isClaudeLink(m.artifact)) return null;
    return h("a", { class: "btn primary", href: m.artifact, target: "_blank", rel: "noopener noreferrer" }, ["Open the interactive version"]);
  }

  /* -------- the sessions that made it (annals.sessions) ----------------------------- */
  /* One place for every document and group: the row under its title, on the owner's page.
     Never part of the document itself, so a share or a room has nothing to strip: their
     meta is an allowlist that does not name sessions, and the row is not drawn for them. */
  /* The server merged and checked the list (annals.sessions); the page draws it, checking
     each link once more. The first session and the latest two show; the rest on a tap. */
  var SESSIONS_SHOWN = 3;
  function madeBy(list, host) {
    var sessions = (list || []).filter(function (s) { return s && (s.name || s.url); });
    if (SHARE || READER || !sessions.length) return null;
    var nav = h("nav", { class: "made-by", "aria-label": "Sessions that made this" });
    function chip(s, i) {
      var label = s.name || (sessions.length > 1 ? "session " + (i + 1) : "this session");
      return isClaudeLink(s.url)
        ? h("a", { class: "session-chip", href: s.url, target: "_blank", rel: "noopener noreferrer", title: "Open the session in Claude" }, [label + " ↗"])
        : h("span", { class: "session-chip" }, [label]);
    }
    function draw(all) {
      var shown = all || sessions.length <= SESSIONS_SHOWN ? sessions.map(function (s, i) { return [s, i]; })
        : [[sessions[0], 0]].concat(sessions.slice(-(SESSIONS_SHOWN - 1)).map(function (s, k) { return [s, sessions.length - SESSIONS_SHOWN + 1 + k]; }));
      var hidden = sessions.length - shown.length;
      var parts = [h("span", { class: "muted" }, [sessions.length > 1 ? "Made in sessions" : "Made in session"])];
      shown.forEach(function (p, k) {
        parts.push(chip(p[0], p[1]));
        if (k === 0 && hidden) parts.push(h("button", { class: "session-chip more", type: "button", onclick: function () { draw(true); } }, ["+" + hidden + " more"]));
      });
      /* the host is the latest publisher's: said only when there is one session */
      if (host && sessions.length === 1) parts.push(h("span", { class: "muted" }, ["@ " + host]));
      nav.textContent = "";
      parts.forEach(function (p) { nav.appendChild(p); });
    }
    draw(false);
    return nav;
  }

  /* -------- highlights: passages the reader kept ----------------------------------------- */
  /* Select text on a page of text and keep it (a name, a note and tags are optional);
     highlighting a title keeps the page. The widget is manicules' (vendored under
     ui/vendor/manicules/, see scripts/vendor-manicules.sh): it finds each passage again from
     its quote and position, draws it without touching the page's elements, and holds the
     card, the page's panel and the two settings. annals.highlights keeps each reader's on
     the server, so they follow the reader to every device. BASE/highlights lists them all;
     BASE/d/<id>?h=<highlight> opens a page on one. Not on a share link or in a room (no
     reader there), and not inside a framed html page (the frame is closed to this script):
     such a page can still be kept by its title. */
  var HL_UI = "vendor/manicules/";
  var hlReady, mountedHl = null, mountedHlList = null, hlWanted = 0, hlFailed = false;
  function canHighlight() { return HIGHLIGHTS && !SHARE && !READER; }
  function dropHighlights() {
    hlWanted++;
    if (mountedHl) { mountedHl.destroy(); mountedHl = null; }
    if (mountedHlList) { mountedHlList.destroy(); mountedHlList = null; }
  }
  function refreshHighlights() { if (mountedHl) mountedHl.refresh(); }
  function withHighlights() {
    if (window.Manicules) return Promise.resolve(window.Manicules);
    hlReady = hlReady || Promise.all([loadScript(HL_UI + "manicules.global.js"), loadStyle(HL_UI + "styles.css")]).then(function () { return window.Manicules; });
    hlReady.then(function () { hlFailed = false; }, function () { hlReady = null; hlFailed = true; });
    return hlReady;
  }
  function hlStore(M) { return M.httpStore({ baseUrl: API + "/highlights" }); }
  /* a highlight's page, opened on it: the server builds the address (annals.highlights.href),
     relative to BASE; one just kept here has none yet, and its page is this one */
  function hlHref(x) {
    if (x.href) return BASE + "/" + x.href;
    var q = new URLSearchParams(location.search); q.set("h", x.id);
    return location.pathname + "?" + q;
  }
  /* a note being typed stays in this tab and goes with it: the widget's own default would keep it
     in the browser for a week, for whoever opens the page there next */
  function hlDrafts(id) {
    function key(x) { return NAME + ":manicules:draft:" + id + ":" + x; }
    function quietly(f) { try { return f(); } catch (e) { return null; /* storage is blocked or full: the text is still on screen */ } }
    return {
      read: function (x) { return quietly(function () { return JSON.parse(sessionStorage.getItem(key(x)) || "null"); }); },
      write: function (x, fields) { quietly(function () { sessionStorage.setItem(key(x), JSON.stringify(fields)); }); },
      forget: function (x) { quietly(function () { sessionStorage.removeItem(key(x)); }); }
    };
  }
  function hlError(e) { if (e && e.status === 401) { toLogin(); return true; } return false; }
  /* body: the element the file is rendered into; kind: the file's; titleSel: where the page's
     title is. A markdown file is highlighted as rendered, never in its source view: a passage
     kept there would carry markdown marks and not be found again in the rendered page. */
  function keepHighlights(source, body, kind, titleSel) {
    var mine = ++hlWanted;
    var bodySel = kind === "md" ? "article.rendered" : kind === "text" ? "pre.source:not([data-loading])" : null;
    var parts = {};
    if (bodySel) parts.body = function () { return body.querySelector(bodySel); };
    if (titleSel) parts.title = function () { return app.querySelector(titleSel); };
    withHighlights().then(function (M) {
      if (mine !== hlWanted) return;   /* the view changed while the widget loaded */
      mountedHl = M.mount({
        source: source, parts: parts, store: hlStore(M),
        focus: new URLSearchParams(location.search).get("h"),
        linkTo: function (x) { return location.origin + hlHref(x); },
        listHref: BASE + "/highlights", onNavigate: go, onError: hlError,
        drafts: hlDrafts(source().id),
        /* the address names the highlight being looked at, and stops naming it once its card is
           closed: a reload (a phone waking a sleeping tab) then returns to where the reader was */
        onFocusChange: function (id) {
          var q = new URLSearchParams(location.search);
          if (id) q.set("h", id); else q.delete("h");
          var qs = q.toString();
          history.replaceState(history.state, "", location.pathname + (qs ? "?" + qs : ""));
        }
      });
    }).catch(function () { /* the page reads without highlights */ });
  }
  /* -------- discuss with AI: this document, taken into the reader's own AI ------------- */
  /* The panel is discuss-with-ai's <discuss-with-ai no-trigger> (vendored under
     ui/vendor/discuss-with-ai/, see scripts/vendor-discuss-with-ai.sh), loaded on the first press;
     one element serves the whole page. What annals adds is only what the package cannot know:
     a document's address needs the owner's login, so the AI is told how to read it (the bosun
     connector for claude.ai, `annals aggregate` for a local Claude Code), and a share page's
     public Markdown twin is read as it is. The reader's custom buttons live in the platform's
     per-user store of the landing app (prefix discuss-with-ai/button/, through the vendored
     enlace-store), so they follow the reader across apps; when that store does not answer for
     this page (not on the platform, or signed out) the package's localStorage default stays. */
  var DWA_FILE = "vendor/discuss-with-ai/discuss-with-ai.min.js";
  var DWA_LOCAL = ["claude-code-desktop", "claude-code-command"];   /* targets that run on the owner's own machine */
  var DWA_FAILED = "If you cannot read it, say which tool failed.";
  var DWA_PHONE_PX = 641;    /* the same cut as the bar's slots: below it, no local Claude Code to open */
  var DWA_ENLACE = "vendor/enlace-store/enlace-store.min.js";
  /* Where the reader's custom buttons live: the platform's per-user store of the landing app (a store the whole
     platform shares), under discuss-with-ai's own prefix. The landing app does not own these keys, it lends the
     store: that tenancy is recorded in tw_platform's apps/landing/app.toml, which also names the planned move
     to a shared user-store app id. Change this one constant when that lands. */
  var DWA_USER_STORE = { app: "landing", prefix: "discuss-with-ai/button/" };
  var DWA_COPIED = "discuss-copied";   /* writePref key: the ids of local buttons already copied up (a JSON array) */
  var DWA_WAIT_MS = 1500;   /* longest a phone's first view waits to learn which store it has */
  var dwaReady, dwaEl = null;
  var dwaStoreReady = null, dwaStore = null, dwaCount = null;   /* dwaStore: the server's, or null for the package default; dwaCount: null until known */
  function withDiscuss() {
    dwaReady = dwaReady || loadScript(DWA_FILE).catch(function (e) { dwaReady = null; throw e; });
    return dwaReady;
  }
  /* The store, chosen once by the widget's withFallback: the server's when a first read of it answers (the page is
     on the platform and the reader is signed in), else the package's localStorage default. A network error or a
     5xx is not "no store": it stays on the server, and the panel says it could not read the buttons. */
  function discussStore() {
    dwaStoreReady = dwaStoreReady || withDiscuss().then(function () {
      var D = window.DiscussWithAI, local = D.createLocalStorageStore();
      if (SHARE) return (dwaStore = local);   /* a recipient is not the owner: the owner's store is not theirs */
      return loadScript(DWA_ENLACE).then(function () {
        var server = window.EnlaceStore.createUserStoreProvider({ app: DWA_USER_STORE.app, prefix: DWA_USER_STORE.prefix, schema: D.buttonChecker() });
        var store = D.withFallback(server, local);
        dwaStore = store;
        return store.active().then(function (which) { return which === "primary" ? copyUp(D, local, server) : null; }).then(function () { return store; });
      }).catch(function () { return (dwaStore = local); });
    }).catch(function () { return null; }).then(function (store) {
      return (store ? store.getList({}) : Promise.reject()).then(function (r) { dwaCount = r.data.length; }, function () { dwaCount = null; });
    });
    return dwaStoreReady;
  }
  /* Buttons made before the server held them are created there, by id; what is already there counts as done. The ids
     settled are recorded (a failed one is not, so the next load retries it, and a button the reader then deletes on
     the server is not brought back). The local copy stays as it was. The record is per account when the store says
     whose it is, else per browser: then a second account on one browser inherits the first's record, and its
     local buttons are not copied (a limit until the store exposes its owner). */
  function copiedKey(server) {
    // TODO: i2mint/enlace_auth#144 (provider.owner()); until it lands there is no owner to key by
    var owner = typeof server.owner === "function" ? server.owner() : null;
    return DWA_COPIED + (owner ? ":" + owner : "");
  }
  function copyUp(D, local, server) {
    var key = copiedKey(server), done = [];
    try { done = JSON.parse(readPref(key, "[]")); } catch (e) { /* a damaged record: start it again */ }
    if (!Array.isArray(done)) done = [];
    return D.copyButtons(local, server, { skipIds: done }).then(function (r) {
      if (r.copied.length) writePref(key, JSON.stringify(done.concat(r.copied)));
    }).catch(function () { /* nothing recorded: the next load counts again */ });
  }
  /* The count is computed at load and when the panel says the list changed, never inside the click. */
  function discussRecount() {
    var s = dwaStore || (window.DiscussWithAI && window.DiscussWithAI.createLocalStorageStore());
    return s ? s.getList({}).then(function (r) { dwaCount = r.data.length; }, function () { dwaCount = null; }) : Promise.resolve();
  }
  /* One destination and no custom buttons of the reader's: nothing to choose, so a press delivers. Only a phone
     on a private page gets there (claude.ai is the one destination it can offer). Not known yet: the sheet. */
  function discussOneTap() { return onPhone() && !SHARE && dwaCount === 0; }
  /* A phone's first view waits (briefly) to learn the count, so its action is drawn as it will behave. */
  function discussSettled() {
    if (!onPhone() || SHARE) return Promise.resolve();
    return Promise.race([discussStore(), new Promise(function (ok) { setTimeout(ok, DWA_WAIT_MS); })]).catch(function () {});
  }
  function onPhone() { return window.matchMedia("(pointer: coarse)").matches || window.innerWidth < DWA_PHONE_PX; }
  /* what the AI is told to read, per target (a resolver is synchronous: delivery stays in the click) */
  function discussSource(m) {
    return function (env, base) {
      var D = window.DiscussWithAI;
      if (SHARE) {   /* a recipient's page: the public Markdown twin, which any AI can fetch */
        var pub = Object.assign({}, base, { title: m.title || base.title, visibility: "public" });
        var twin = D.markdownAlternate(env, pub);
        if (twin.source !== pub.source) return twin;   /* the page advertises one */
        return Object.assign({}, pub, { source: new URL(BASE + "/d/" + encodeURIComponent(m.id) + ".md", location.href).href });
      }
      var link = location.origin + location.pathname, id = env.target.id;
      var source = id === "claude" ? link + " with the bosun connector's read_document tool"
        : DWA_LOCAL.indexOf(id) >= 0 ? "the output of `annals aggregate " + link + "`" : link;
      return Object.assign({}, base, { url: link, title: m.title || base.title, source: source,
        visibility: "private", reachableBy: ["claude"].concat(DWA_LOCAL) });
    };
  }
  function discussOptions(m) {
    var D = window.DiscussWithAI;
    var prompt = D.DEFAULT_PROMPT.replace(/If you cannot open it[^]*$/, DWA_FAILED);
    var phone = onPhone() && !SHARE;   /* a private page on a phone: only claude.ai can read it */
    var fixed = [
      { id: "claude", name: "With Claude AI", target: "claude", prompt: prompt },
      { id: "claude-code-desktop", name: "With Claude Code", target: "claude-code-desktop", prompt: prompt },
      { id: "claude-code-command", name: "Copy Claude Code command", target: "claude-code-command", prompt: prompt }
    ].filter(function (b) { return !phone || b.id === "claude"; });
    return { targetIds: fixed.map(function (b) { return b.target; }), builtinButtons: fixed, source: discussSource(m),
      page: { title: m.title }, labels: { panelTitle: "Discuss this document" }, store: dwaStore || undefined,
      notices: phone ? ["Claude Code: on a computer"] : [] };
  }
  /* The one-tap press: the widget's headless discuss(), called inside the tap so the browser lets the new tab open. */
  function discussNow(m) {
    var D = window.DiscussWithAI, o = discussOptions(m);
    return D.discuss({ button: "claude", page: { title: m.title } }, { source: o.source, builtinButtons: o.builtinButtons })
      .then(function (r) { toast(r.message, 4000); }, function (e) { failToast((e && e.message) || "Could not discuss"); });
  }
  function discussPanel(m, anchor) {
    if (discussOneTap() && window.DiscussWithAI) return discussNow(m);   /* loaded ahead (see DISCUSS_ACTION): still the tap's own call */
    return discussStore().then(function () {
      if (!dwaEl) {
        dwaEl = document.createElement("discuss-with-ai");
        dwaEl.setAttribute("no-trigger", "");
        dwaEl.addEventListener("discuss-buttons-change", function () { discussRecount(); });
        /* no toast from the panel: its own status line says what happened (a second message would say it twice) */
        document.body.appendChild(dwaEl);
      }
      dwaEl.options = discussOptions(m);
      /* the element builds its panel on the next microtask; show() after it, still inside the tap's activation */
      setTimeout(function () { dwaEl.show(anchor); }, 0);
    }).catch(function (e) { failToast(e); });
  }
  var DISCUSS_ACTION = function (m) {
    var one = discussOneTap();
    if (one) discussStore().catch(function () { /* a press loads it again and says why it failed */ });
    return { id: "discuss", section: "do", label: one ? "Discuss with Claude AI" : "Discuss with AI", hint: "Open this document in Claude with a prompt about it", icon: "discuss",
      run: function (returnTo) { return discussPanel(m, returnTo); } };
  };
  var HIGHLIGHTS_ACTION = { id: "highlights", section: "view", label: "Highlights", hint: "List, show or hide this page's highlights; highlight the page itself", icon: "highlight",
    run: function () {
      if (mountedHl) mountedHl.showPanel();
      else toast(hlFailed ? "Highlights could not be loaded. Reload the page to try again." : "Highlights are still loading", hlFailed ? ERROR_TOAST_MS : 0);
    } };
  function highlightsView() {
    var box = h("div", { class: "hl-all" });
    page("Highlights", mainNav("highlights"), [box]);   /* the navigation names the page: no second heading above the list */
    if (!canHighlight()) { box.appendChild(h("div", { class: "empty" }, ["Highlights are not kept here."])); return; }
    var mine = hlWanted, q = new URLSearchParams(location.search);
    var backTo = (history.state || {}).scrollY || 0;   /* where the list was when a highlight was opened from it */
    box.appendChild(h("p", { class: "muted", "aria-busy": "true" }, ["Loading…"]));
    withHighlights().then(function (M) {
      if (mine !== hlWanted) return;
      box.innerHTML = "";
      mountedHlList = M.mountList(box, {
        store: hlStore(M), search: q.get("q") || "", tag: q.get("tag") || "", hrefOf: hlHref, onError: hlError,
        onOpen: function (x, href) { go(href); },
        /* the search lives in the address, replaced as it is typed: a reload or Back finds it */
        onQuery: function (s) {
          var u = new URLSearchParams();
          if (s.search) u.set("q", s.search);
          if (s.tag) u.set("tag", s.tag);
          history.replaceState(history.state, "", BASE + "/highlights" + (u.toString() ? "?" + u : ""));
        }
      });
      /* Back from a highlight returns to the row it was opened from, once the rows exist */
      mountedHlList.ready.then(function () { if (mine === hlWanted && backTo) window.scrollTo(0, backTo); });
    }).catch(function (e) { box.innerHTML = ""; box.appendChild(h("div", { class: "empty" }, ["Highlights could not be loaded: " + String(e.message || e)])); });
  }

  /* -------- settings: one section for now, the order of the bar ------------------------ */
  /* Applied as it is changed (no Save), here at once and on the server for the reader's
     other devices. The list moves an item with buttons (up, down, to the top), which work on
     a phone, a keyboard and a screen reader alike; a line marks where, on this screen, the
     buttons end and More begins. The preview is the bar of a markdown document here. */
  var PREVIEW_IDS = ["share", "file", "listen", "highlights", "pdf", "copy-text", "open", "address", "markdown", "web-page"];
  function settingsView() {
    var box = h("div", { class: "settings" });
    page("Settings", mainNav("settings"), [backLink(BASE + "/", sourceTitle("published")), box]);
    function move(id, to, dir) {
      var order = setting("bar").order.slice(), from = order.indexOf(id);
      order.splice(from, 1); order.splice(to, 0, id);
      saveSetting("bar", { order: order });
      draw(id, dir);
    }
    function draw(focusId, focusDir) {
      var order = setting("bar").order, n = barSlots();
      var preview = h("div", { class: "toolbar actionbar preview", "aria-hidden": "true", inert: "" },
        [h("span", { class: "btn tile view-toggle" }, [icon("code"), h("span", { class: "lbl" }, ["Source"])])]
          .concat(order.filter(function (id) { return PREVIEW_IDS.indexOf(id) >= 0; }).slice(0, n - 1).map(function (id) {
            var e = barEntry(id); return h("span", { class: "btn tile" }, [icon(e.icon), h("span", { class: "lbl" }, [e.bar])]);
          }), [h("span", { class: "btn tile menu-btn" }, [icon("more"), h("span", { class: "lbl" }, ["More"])])]));
      /* where a markdown document's bar ends here: Source takes the first button, then the
         actions that apply to it, in this order */
      var mdOn = order.filter(function (id) { return PREVIEW_IDS.indexOf(id) >= 0; }).slice(0, n - 1);
      var cutAfter = mdOn.length ? order.indexOf(mdOn[mdOn.length - 1]) : -1;
      var rows = [h("li", { class: "fixed", "aria-label": "Source or Rendered, always first on a markdown document" }, [
        h("span", { class: "pos" }, []), icon("code"),
        h("span", { class: "lbl" }, ["Source / Rendered", h("span", { class: "menuhint" }, ["Markdown: always the first button"])])
      ])];
      order.forEach(function (id, i) {
        var e = barEntry(id);
        function mv(dir, to, name, ic) {
          var off = to === i || to < 0 || to >= order.length;
          return h("button", { class: "btn mv", type: "button", "data-move": dir, "data-id": id, disabled: off ? "" : null,
            "aria-label": name + ": " + e.label, title: name, onclick: function () { move(id, to, dir); } }, [icon(ic)]);
        }
        rows.push(h("li", { class: "order-row", "data-id": id }, [
          h("span", { class: "pos" }, [String(i + 1)]), icon(e.icon),
          h("span", { class: "lbl" }, [e.bar, h("span", { class: "menuhint" }, [(e.label !== e.bar ? e.label + " · " : "") + e.applies])]),
          mv("top", 0, "Move to the top", "top"), mv("up", i - 1, "Move up", "up"), mv("down", i + 1, "Move down", "down")
        ]));
        if (i === cutAfter) rows.push(h("li", { class: "cut", "aria-hidden": "true" }, ["For a markdown document on this screen, More starts here"]));
      });
      box.innerHTML = "";
      [h("h2", null, ["Settings"]),
        h("p", { class: "muted" }, ["Kept for your account: the same on every device you sign in on."]),
        h("section", { id: "bar", "aria-labelledby": "bar-h" }, [
          h("h3", { id: "bar-h" }, ["Action bar"]),
          h("p", { class: "muted" }, ["The order of a document's actions. The first ones that apply are buttons (" + n + " on this screen, more on a wider one); the rest are in More."]),
          preview,
          h("ol", { class: "order", "aria-label": "Action order" }, rows),
          h("p", { class: "muted" }, ["Always in More: Move to bin, Restore."]),
          isDefault("bar") ? null : h("button", { class: "btn link", type: "button", onclick: function () { saveSetting("bar", null); draw(); toast("Back to the default order"); } }, ["Reset to the default order"])
        ])].forEach(function (c) { if (c) box.appendChild(c); });
      if (focusId) {
        var b = box.querySelector("[data-id=\"" + focusId + "\"][data-move=" + focusDir + "]:not([disabled])")
          || box.querySelector("[data-id=\"" + focusId + "\"] .mv:not([disabled])");
        if (b) b.focus();
      }
    }
    draw();
    liveBars.push({ el: box, draw: function () { draw(); } });
  }

  /* -------- one document, or one file of it --------------------------------------- */
  function docView(id, rel) {
    page("Document", mainNav("published"), [h("p", { class: "muted" }, ["Loading…"])]);
    Promise.all([api("/docs/" + id), discussSettled()]).then(function (got) { return got[0]; }).then(function (m) {
      noteOpened(m);
      var kinds = m.file_kinds || {};
      if (rel && (m.files || []).indexOf(rel) < 0) rel = null;
      var showRel = rel || (m.kind === "folder" ? null : m.main);
      var body = h("div", { class: "doc-body" });
      var tools = { view: [], actions: [] };
      var ctx = docCtx(m);
      ctx.onDrawn = refreshHighlights;
      if (showRel) tools = renderFile(ctx, showRel, rel ? kinds[rel] : m.kind, body);
      /* highlights need something to sit in: rendered text, or the document's own title */
      var hlKind = showRel ? (rel ? kinds[rel] : m.kind) : null;
      var keeps = canHighlight() && !m.in_trash && (!rel || hlKind === "md" || hlKind === "text");
      if (keeps) tools.actions.push(HIGHLIGHTS_ACTION);

      var fileNav = null;
      if (rel) {  /* prev / next inside an open viewer replace the entry; Back returns to the document */
        /* step through files of the same kind (images among images), as the gallery shows them */
        var k = kinds[rel], same = m.files.filter(function (f) { return kinds[f] === k; });
        var files = ["image", "video", "audio", "pdf"].indexOf(k) >= 0 ? same : m.files, i = files.indexOf(rel);
        var prev = files[i - 1], next = files[i + 1];
        /* a step from a button gives the focus back to that button in the next view, so Enter keeps stepping */
        var step = function (to, dir) { return function (e) { if (!to) return false; var url = fileUrl(m.id, to); stepFocus = e && e.type === "click" ? { dir: dir, url: inViewer(url) } : null; go(url, true); }; };
        var pagerBtn = function (to, dir, name, key) {
          return h("button", { class: "btn pg", type: "button", "data-step": dir, disabled: to ? null : "", "aria-label": name, title: name + " (" + (dir === "prev" ? "←" : "→") + ")", "aria-keyshortcuts": key, onclick: step(to, dir) }, [icon(dir)]);
        };
        /* one row: back to the document, the file's name, the pager, More; the document's
           actions are all in that More (the bar is not drawn for a file) */
        fileNav = h("div", { class: "toolbar filenav", role: "toolbar", "aria-label": "This file" }, [
          upTo(BASE + "/d/" + m.id, [icon("back"), h("span", { class: "lbl" }, [m.title || "Document"])], "btn back-btn", "Back to " + (m.title || "the document")),
          h("span", { class: "filename", title: rel }, [middleCut(basename(rel), 24)]),
          h("div", { class: "pager" }, [
            pagerBtn(prev, "prev", "Previous file", "ArrowLeft"),
            h("span", { class: "counter", "aria-live": "polite" }, [(i + 1) + " / " + files.length]),
            pagerBtn(next, "next", "Next file", "ArrowRight")
          ])
        ].concat(tools.view, [actionMenu([COPY_ADDRESS()].concat(tools.actions))]));
        /* the neighbours are fetched now, so a step shows its picture at once */
        if (k === "image") [prev, next].forEach(function (f) { if (f) new Image().src = ctx.raw(f); });
      }
      if (!rel && !READER && !m.in_trash) tools.actions.push(DISCUSS_ACTION(m));   /* the owner's, and a recipient's share page */
      var owner = !(rel || SHARE || m.in_trash);
      /* the document is the pick: the same result buttons as a group's, acting on it */
      var docScope = function () { return { kind: "doc", doc: m, ref: m.id, ctx: docCtx(m), items: [m], total: 1, listen: m.listen ? { choices: m.listen.choices } : null }; };
      var docTools = actionBar({
        lead: SHARE ? null : artifactLink(m), view: tools.view,
        results: owner ? resultActions(docScope) : null,
        actions: [COPY_ADDRESS()].concat(tools.actions, [
          rel || SHARE || READER ? null : (m.in_trash
            ? { section: "manage", label: "Restore", hint: "Take it out of the recycle bin", icon: "restore", run: binOnce(function () { return api("/docs/" + m.id + "/restore", { method: "POST" }).then(function () { toast("Restored"); lastList = null; docView(m.id); }); }) }
            : { section: "manage", label: "Move to bin", hint: "You can restore it from the bin", icon: "trash", danger: true, run: binOnce(function () { return api("/docs/" + m.id + "/trash", { method: "POST" }).then(function () { toast("Moved to the bin"); lastList = null; go(BASE + "/"); }); }) })
        ])
      });
      var isVersion = !!m.version_of;
      var made = rel ? null : madeBy(m.sessions, m.source && m.source.host);
      var meta = h("div", { class: "meta" }, [
        kindBadge(m.kind), h("span", { title: when(m.created) }, [age(m.created)]),
        m.updated ? h("span", { class: "updated", title: when(m.updated) }, ["updated " + age(m.updated)]) : null,
        m.version > 1 || isVersion ? h("span", null, ["version " + m.version]) : null,
        m.size ? h("span", null, [size(m.size)]) : null,
        !made && sourceText(m.source) ? h("span", null, [sourceText(m.source)]) : null,
        m.source && /^[\w.-]+$/.test(m.source.of || "") ? h("span", null, ["Overview of ", link(BASE + "/d/" + m.source.of, "this document")]) : null,
        m.listen && m.listen.state === "done" && m.listen.overview ? h("span", null, [link(BASE + "/d/" + m.listen.overview, m.listen.stale ? "▶ review (older)" : "▶ review")]) : null,
        m.files && m.files.length > 1 ? h("span", null, [m.files.length + " files"]) : null
      ]);
      /* the groups it is in, each a way to its group (a document reached by a link has no other) */
      var groups = rel || SHARE || m.in_trash ? [] : (m.groups || []);  /* a binned document is hidden on its groups' pages */
      var inGroups = groups.length ? h("nav", { class: "in-groups", "aria-label": "Groups this document is in" },
        [h("span", { class: "muted" }, [groups.length > 1 ? "In groups" : "In group"])].concat(groups.map(function (g) {
          return link(BASE + "/g/" + g.id, g.title, "group-chip");
        }))) : null;
      var showFiles = !rel && m.files && m.files.length > 1;
      page(rel ? basename(rel) : m.title, mainNav(m.in_trash ? "trash" : "published"), [
        rel ? null : backLink(SHARE ? BASE + "/" : scopeHref("published"), SHARE ? "Shared documents" : sourceTitle("published")),
        m.in_trash ? h("div", { class: "notice" }, ["This document is in the recycle bin."]) : null,
        isVersion ? h("div", { class: "notice" }, ["An earlier version (" + m.version + ") of this document. ", link(BASE + "/d/" + m.version_of, "Open the current version")]) : null,
        SHARE && !rel ? shareNotice() : null,
        h("div", { class: "doc-head" }, [titleHead(m.title || m.id, rel || isVersion || SHARE || READER || m.in_trash || m.pending ? null : "/docs/" + m.id, refreshHighlights), meta, made, inGroups, rel || isVersion || SHARE || READER ? null : tagEditor("published:" + m.id, m.tags, BASE + "/")]),
        fileNav || (isVersion ? actionBar({ view: tools.view, actions: [COPY_ADDRESS()].concat(tools.actions) }) : docTools),
        rel || SHARE || isVersion || !m.listenable ? null : listeningPanel(m, body),
        body,
        rel || SHARE ? null : versionsPanel(m),
        showFiles ? (m.kind === "folder" ? filesPanel(m) : h("details", { class: "more-files", open: (m.files || []).some(function (f) { return f !== m.main && ["image", "video", "audio"].indexOf(kinds[f]) >= 0; }) ? "" : null }, [h("summary", null, ["All " + m.files.length + " files"]), filesPanel(m, { skip: m.main })])) : null
      ]);
      if (fileNav) {
        bindKeys({ ArrowLeft: step(prev, "prev"), ArrowRight: step(next, "next") });
        /* only in the view the step was for: a reader who went elsewhere meanwhile keeps their focus */
        var held = stepFocus && stepFocus.url === location.pathname + location.search ? stepFocus.dir : null;
        var again = held && (fileNav.querySelector("[data-step=" + held + "]:not([disabled])") || fileNav.querySelector(".pg:not([disabled])"));
        stepFocus = null;
        if (again) again.focus();
      }
      /* a file of the document is its own page of text: its highlights are its own */
      /* the title as it reads now: a highlight kept after a rename is named after the new one */
      function titleNow() { var t = rel ? null : app.querySelector(".doc-head .title-row h2"); return (t && t.textContent) || m.title || m.id; }
      if (keeps) keepHighlights(function () { return { id: m.id + (rel ? "?f=" + rel : ""), title: rel ? basename(rel) + " · " + titleNow() : titleNow(), url: "d/" + m.id + (rel ? "?f=" + encodeURIComponent(rel) : "") }; }, body, hlKind, rel ? null : ".doc-head .title-row h2");
    }).catch(function (e) { page("Not found", mainNav(""), [h("div", { class: "empty" }, [String(e.message || e)])]); });
  }

  /* -------- pick, then choose what you want back ------------------------------------ */
  /* One way to act on documents, the same on a group and on a document: the documents
     picked (a group's ticked cards, or all of them when none is ticked; a document page is
     a pick of one), then one of three results, each in one sheet: Share, One file, Listen.
     Actions that need no choosing stay in the ⋯ More menu. A scope is
     {kind: "doc" | "group" | "shared", doc?, group?, items: [meta], total, listen?}. */
  var RESULTS = [
    { id: "share", label: "Share", icon: "share", title: "Share", body: shareBody,
      hint: function (sc) { return "A link to give a person, or a link per document for a notebook"; },
      when: function (sc) { return sc.kind !== "shared"; } },
    { id: "file", label: "One file", icon: "file", title: "One file", body: fileBody,
      hint: function (sc) { return sc.items.length > 1 ? "All their files as one Markdown, PDF or web page file, to copy or save" : "Its files as one Markdown, PDF or web page file, to copy or save"; },
      when: function (sc) { return sc.items.some(canCombine); } },
    { id: "listen", label: "Listen", icon: "listen", title: "Listen", body: listenBody,
      hint: function (sc) { return "A few spoken minutes on " + (sc.items.length > 1 ? "these" : "this") + ". The cost is shown before anything is made"; },
      when: function (sc) { return !!sc.listen && sc.items.some(function (m) { return !!m.listen; }); } }
  ];
  /* Text a Markdown file can be made of: a markdown page, or a folder holding markdown. */
  /* What can go in One file (annals.combine): text, html, PDFs and images. Audio and video cannot. */
  var COMBINE_KINDS = ["md", "html", "text", "pdf", "image"];
  var COMBINE_FORMATS = [["md", "Markdown"], ["pdf", "PDF"], ["html", "Web page"]];
  /* the kinds of file a document holds: a listing row names them (held_kinds), a document
     page maps file -> kind (file_kinds); null when the row says neither (a folder source) */
  function heldKinds(m) {
    return m.held_kinds || (m.file_kinds ? Object.keys(m.file_kinds).map(function (f) { return m.file_kinds[f]; }) : null);
  }
  function canCombine(m) {
    var held = heldKinds(m);
    if (held) return held.some(function (k) { return COMBINE_KINDS.indexOf(k) >= 0; });
    return COMBINE_KINDS.indexOf(m.kind) >= 0 || m.kind === "folder";
  }
  function holdsMarkdown(m) { var held = heldKinds(m); return held ? held.indexOf("md") >= 0 : hasText(m); }
  function hasText(m) { return m.kind === "md" || (m.has_markdown === undefined ? m.kind === "folder" : !!m.has_markdown); }
  function scopeLabel(sc) {
    if (sc.kind === "doc") return sc.doc.title || sc.doc.id;
    var n = sc.items.length, of = sc.total;
    if (sc.kind === "list") return n === 1 ? "1 document" : n + " documents";
    return n === of ? (of === 1 ? "1 document" : "all " + of + " documents") : n + " of " + of + " documents";
  }
  /* The result buttons for a scope that may change (a group's picks): each opens its sheet
     on the scope as it is when pressed. `getScope` is called again at every press. */
  /* `resolve(sc)` (optional) answers a promise of the full scope, for a pick whose rows lack
     what the sheets need (the main list's): then all three buttons are offered and each
     press first fetches the picked documents, the button pending meanwhile. */
  /* The results that apply to the pick `getScope()` gives, as actions for a bar (each opens
     its sheet; `run(from)` is given the control it was opened from, a bar button or More). */
  function resultActions(getScope, resolve) {
    var sc0 = getScope();
    return RESULTS.filter(function (r) { return (!READER || r.id === "file") && (resolve || r.when(sc0)); }).map(function (r) {
      return { id: r.id, section: "do", label: r.label, icon: r.icon, result: true, hint: r.hint(sc0), run: function (from) {
        if (from && from.getAttribute("aria-busy") === "true") return;
        var sc = getScope();
        if (!sc.items.length) return toast("Pick at least one document");
        function open(full) {
          if (!r.when(full)) return toast(r.id === "file" ? "None of these has files that can be put in one file" : "None of these can be spoken");
          taskSheet({ title: r.title, scope: scopeLabel(full), hint: r.hint(full), body: r.body(full), returnTo: from });
        }
        if (!resolve || r.id === "share") return open(sc);
        if (from) from.setAttribute("aria-busy", "true");
        resolve(sc).then(open).catch(failToast)
          .then(function () { if (from) from.removeAttribute("aria-busy"); });
      } };
    });
  }

  /* -------- the bar under a pick: one for a group and for the main list -------------------- */
  /* Its nodes last as long as the page, and update() changes them in place, so a screen reader
     hears the count change and a focused button keeps focus. o: scope() the pick, resolve(sc)
     (see resultActions), results (false: no Share, One file, Listen, as in the bin; or the
     ids of those to offer), pinned
     (always on the bar, first: the bin's Restore, its most used and undoable), actions
     (the reader's order decides bar or More), onAll(on), onClear(), allLabel, and state() -> {n, checked, indeterminate, text}.
     A pinned action or one of the actions with an `offered()` is offered only while that
     holds (redrawBars() once it may have changed). */
  function pickBar(o) {
    var allBox = h("input", { type: "checkbox", "aria-label": o.allLabel, onchange: function () { o.onAll(allBox.checked); } });
    var count = h("span", { class: "sel-count", role: "status" });
    var clear = h("button", { class: "btn link", type: "button", onclick: function () { o.onClear(); } }, ["Clear"]);
    var el = h("div", { class: "selbar", role: "toolbar", "aria-label": "Act on the picked documents" }, [
      h("div", { class: "sel-row" }, [h("label", { class: "sel-all" }, [allBox, " All"]), count, clear]),
      h("div", { class: "sel-actions" })
    ]);
    var offered = o.results === false ? [] : resultActions(o.scope, o.resolve).filter(function (a) { return !Array.isArray(o.results) || o.results.indexOf(a.id) >= 0; });
    var acts = el.querySelector(".sel-actions"), cands = offered.concat(o.actions || []);
    var pinned = o.pinned || [];
    function offeredNow(a) { return !a.offered || a.offered(); }
    function draw() {
      var pins = pinned.filter(offeredNow), split = splitBar(cands.filter(offeredNow), pins.length);
      acts.innerHTML = "";
      pins.concat(split.bar).map(barButton).concat([actionMenu(split.menu)]).forEach(function (c) { if (c) acts.appendChild(c); });
    }
    draw();
    liveBars.push({ el: acts, draw: draw });
    var dock = dockUndoToast(el);
    function update() {
      var st = o.state();
      dock();
      allBox.checked = st.checked; allBox.indeterminate = st.indeterminate;
      if (count.textContent !== st.text) count.textContent = st.text;
      clear.hidden = !st.n;
    }
    return { el: el, update: update };
  }

  /* -------- Add to group…: make a group of the picked documents, or add them to one --- */
  /* The only way groups are made by hand (POST /groups, POST /groups/{gid}/docs). `sc` is the
     pick. o.intro: why the sheet is open when it was not asked for by name; o.links: the sheet
     was opened by Share, so once the group exists it becomes that group's Share; o.from: the
     group the pick is in, left out of the choices; o.onDone(group) runs when it is done. */
  var TITLE_MORE = " and ";
  function dfltGroupTitle(items) {
    var first = ((items[0] && (items[0].title || items[0].id)) || "Group").slice(0, TITLE_SUGGEST_MAX);
    return items.length > 1 ? first + TITLE_MORE + (items.length - 1) + " more" : first;
  }
  /* the form for a new group: Enter makes it, and the suggested name is selected to type over */
  function newGroupForm(items, make) {
    var title = h("input", { type: "text", value: dfltGroupTitle(items), autocomplete: "off", maxlength: String(GROUP_TITLE_MAX), "aria-label": "Name of the new group", class: "add-title" });
    title.addEventListener("focus", function () { title.select(); });
    var btn = h("button", { class: "btn primary", type: "submit" }, [h("span", { class: "lbl" }, ["Make the group"])]);
    var form = h("form", { class: "add-new", onsubmit: function (e) {
      e.preventDefault();
      if (!title.value.trim()) return toast("Give the group a name");
      make(title.value, btn);
    } }, [h("h4", null, ["A new group"]), h("label", { class: "add-label" }, ["Name ", title]), btn]);
    return form;
  }
  /* the groups there are, to add to: a filter when there are many, and "Show more" */
  function existingGroupList(ids, from, add, openLinks) {
    var box = h("div", { class: "add-existing-wrap" }, [h("p", { class: "muted" }, ["Loading groups…"])]);
    api("/groups").then(function (r) {
      var all = (r.groups || []).filter(function (g) { return g.id !== from; });
      var shown = LIST_PAGE, filter = null, list = h("div", { class: "add-existing" });
      function draw() {
        var nd = filter ? filter.value.trim().toLowerCase() : "";
        var gs = all.filter(function (g) { return !nd || (g.title || g.id).toLowerCase().indexOf(nd) >= 0; });
        list.innerHTML = "";
        gs.slice(0, shown).forEach(function (g) {
          var has = ids.every(function (id) { return g.docs.indexOf(id) >= 0; });
          /* a group that has them all needs no POST: for Share it is the way to its links */
          var live = !has || !!openLinks;
          var b = h("button", { class: "btn add-pick", type: "button", "aria-disabled": live ? null : "true", onclick: function () {
            if (!live) return;
            if (has) openLinks(g); else add(g.id, b);
          } }, [h("span", { class: "lbl" }, [g.title || g.id]), h("span", { class: "muted" }, [has ? (openLinks ? " · has these: share it" : " · already has these") : " · " + g.docs.length])]);
          list.appendChild(b);
        });
        if (gs.length > shown) list.appendChild(h("button", { class: "btn more", type: "button", onclick: function () { shown += LIST_PAGE; draw(); } }, ["Show " + Math.min(LIST_PAGE, gs.length - shown) + " more of " + (gs.length - shown)]));
        if (!gs.length) list.appendChild(h("p", { class: "muted" }, [all.length ? "None match." : "No other groups yet."]));
      }
      box.innerHTML = "";
      if (all.length > FACET_FILTER_AT) {
        filter = h("input", { type: "search", class: "add-filter", placeholder: "Find a group", autocomplete: "off", "aria-label": "Find a group", oninput: function () { shown = LIST_PAGE; draw(); } });
        box.appendChild(filter);
      }
      box.appendChild(list);
      draw();
    }).catch(function (e) { box.innerHTML = ""; box.appendChild(h("p", { class: "err" }, [String(e.message || e)])); });
    return box;
  }
  function addToGroupBody(sc, o) {
    o = o || {};
    var ids = sc.items.map(function (m) { return m.id; });
    var wrap = h("div", { class: "add-group" });
    var note = h("div", { class: "add-status", role: "status" });   /* mounted empty, so setting its text is announced */
    var problem = h("div", { class: "err add-error", role: "alert" });   /* in the sheet: a toast sits behind it */
    var choices = [];   /* what is put away once it is done */
    var busy = false;
    function done(g, verb) {
      lastList = null;
      choices.forEach(function (el) { el.hidden = true; });
      var n = g.docs.length + (g.docs.length === 1 ? " document" : " documents");
      note.innerHTML = "";
      if (o.links) {
        note.appendChild(h("p", null, [verb + " “" + (g.title || g.id) + "” (" + n + "); its links are below."]));
        wrap.appendChild(shareBody({ kind: "group", group: g, ref: g.id, items: sc.items, total: g.docs.length, listen: null }));
      } else {
        note.appendChild(h("p", null, [verb + " “" + (g.title || g.id) + "” (" + n + "). "]));
        note.appendChild(sheetLink(BASE + "/g/" + g.id, "Open the group", "btn primary add-open"));
      }
      if (o.onDone) o.onDone(g);
    }
    function send(path, body, verb, btn) {
      if (busy) return;
      busy = true; btn.setAttribute("aria-busy", "true"); problem.textContent = "";
      api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
        .then(function (g) { done(g, verb); })
        .catch(function (e) { if (e.message !== "login") problem.textContent = "That did not work: " + (e.message || e); })
        .then(function () { busy = false; btn.removeAttribute("aria-busy"); });
    }
    var intro = o.intro ? h("p", { class: "muted" }, [o.intro]) : null;
    var form = newGroupForm(sc.items, function (title, btn) { send("/groups", { title: title, docs: ids }, "Made", btn); });
    var heading = h("h4", null, ["Or add to a group you have"]);
    var existing = existingGroupList(ids, o.from, function (gid, btn) { send("/groups/" + gid + "/docs", { docs: ids }, "Added to", btn); },
      o.links ? function (g) { done(g, "Using"); } : null);
    choices = [intro, form, heading, existing].filter(Boolean);
    [intro, problem, note, form, heading, existing].forEach(function (el) { if (el) wrap.appendChild(el); });
    return wrap;
  }
  /* The "Add to group…" row of a More menu, acting on the pick `getScope()` gives. */
  function addToGroupAction(getScope, o) {
    return { id: "group", section: "manage", label: "Add to group…", hint: "Make a group of these documents, or add them to one", icon: "link", run: function (returnTo) {
      var sc = getScope();
      if (!sc.items.length) return toast("Pick at least one document");
      taskSheet({ title: "Add to group", scope: scopeLabel(sc), body: addToGroupBody(sc, o), returnTo: returnTo });
    } };
  }

  /* "Download originals (.zip)": the pick's files as published, one folder per document, the
     one form of "Download the original file" for several (annals.originals). The size is
     asked first and shown before anything is sent; a pick over the cap is refused here with
     the cap in the message. A plain link starts the download: the server streams the zip. */
  function originalsAction(getScope) {
    return { id: "original", section: "download", label: "Download originals (.zip)", hint: "Every picked document's files as one .zip, a folder for each", icon: "download", run: function (returnTo) {
      var sc = getScope();
      if (!sc.items.length) return toast("Pick at least one document");
      var q = sc.items.map(function (m) { return "doc=" + encodeURIComponent(m.id); }).join("&");
      return api("/originals/info?" + q).then(function (info) {
        if (!info.files) return toast("None of these has a file to download");
        var url = API + "/originals.zip?" + q;
        taskSheet({ title: "Download originals", scope: scopeLabel(sc), returnTo: returnTo, body: h("div", null, [
          h("p", null, [docsWord(info.docs) + ", " + (info.files === 1 ? "1 file" : info.files + " files") + ", " + info.text + " in all, with a folder for each document."]),
          h("a", { class: "btn primary", href: url, download: "" }, ["Download .zip (" + info.text + ")"])
        ]) });
      }).catch(failToast);
    } };
  }

  /* -------- bulk actions: every single-item action, on a pick --------------------------- */
  /* The rule: what can be done to one
     document can be done to a pick, in one request (POST /bulk/*, annals.bulk) and one Undo.
     Friction follows danger, not count: an action one Undo takes back, over documents that
     are shown, acts at once and offers Undo (undo-toast, vendored under ui/vendor/undo-toast/,
     see scripts/vendor-undo-toast.sh); one that reaches documents not shown asks first, with
     the count; Delete forever always asks, and above undo-toast's threshold the count must be
     typed. The tier comes from undo-toast's advise(), never from a table here. */
  var undoToastReady;
  function withUndoToast() {
    undoToastReady = undoToastReady || (window.UndoToast ? Promise.resolve() : (function () {
      document.head.appendChild(h("link", { rel: "stylesheet", href: UI + "/vendor/undo-toast/styles.css" }));
      return loadScript("vendor/undo-toast/undo-toast.global.js");
    })()).then(function () { window.UndoToast.mountUndoToast(); return window.UndoToast; });
    undoToastReady.catch(function () { undoToastReady = null; });
    return undoToastReady;
  }
  /* After an action Undo can take back: the toast with Undo, or a plain line if it cannot load */
  /* context: an undo-toast preset name or a context object (never a made-up name: it throws) */
  function offerUndo(message, undo, context) {
    return withUndoToast().then(function (U) {
      try { U.offerUndo({ message: message, undo: undo, context: context || "bulk-move-to-trash" }); }
      catch (e) { console.error("undo offer refused", e); toast(message); }
    }, function () { toast(message); });
  }
  var RESTORE_UNDO = { reversal: "compensating", cost: "low", takesAway: false, verb: "Restore" };
  var BULK_MAX = 500;   /* annals.bulk.MAX_BULK_ITEMS: the server refuses a larger pick whole */
  function tooMany(n) { if (n <= BULK_MAX) return false; toast("Up to " + BULK_MAX + " documents at a time. Pick fewer.", ERROR_TOAST_MS); return true; }
  /* advise() for an action on `n` documents, or a stand-in that asks for anything risky
     when the library cannot load (never silently skips a confirmation) */
  function adviseFor(preset, ctx) {
    return withUndoToast().then(function (U) { return U.advise(preset, ctx); }).catch(function () {
      var irreversible = ctx.reversal === "none" || preset === "delete-permanently";
      return { surface: irreversible ? "confirm" : "toast", typeToConfirm: irreversible && (ctx.count || 1) > 10, confirmLabel: null };
    });
  }
  /* The toast sits above a docked bar (the pick bar, sticky at the bottom) through
     undo-toast's --undo-toast-dock; its DOM build has no useBottomDock yet
     (thorwhalen/undo-toast#15), so the bar reports its own height while it is shown. */
  function dockUndoToast(bar) {
    function set() {
      if (!bar.isConnected) {   /* the page changed: the bar is gone for good */
        window.removeEventListener("scroll", set); window.removeEventListener("resize", set);
        if (ro) ro.disconnect();
      }
      var r = bar.isConnected && !bar.hidden ? bar.getBoundingClientRect() : null;
      var h2 = r && r.height && r.bottom >= window.innerHeight - 2 ? Math.round(window.innerHeight - r.top) : 0;
      document.documentElement.style.setProperty("--undo-toast-dock", h2 + "px");
    }
    var ro = window.ResizeObserver ? new ResizeObserver(set) : null;
    if (ro) ro.observe(bar);
    window.addEventListener("scroll", set, { passive: true });
    window.addEventListener("resize", set);
    return set;
  }
  function docsWord(n) { return n === 1 ? "1 document" : n + " documents"; }
  function refusedNote(out) { var k = (out.refused || []).length; return k ? " " + k + " could not be changed." : ""; }

  /* A confirmation: what will happen, to how many, the button saying it with the count, and,
     when `typeCount` is set, a field where the count must be typed before the button works.
     run() does the work; the sheet stays, pending, until it answers. */
  function confirmSheet(o) {
    var go = h("button", { class: "btn " + (o.danger ? "danger" : "primary"), type: "button" }, [o.label]);
    var field = null, cancel = h("button", { class: "btn", type: "button", onclick: function () { closeSheet(); } }, ["Cancel"]);
    if (o.typeCount) {
      field = h("input", { type: "text", inputmode: "numeric", autocomplete: "off", "aria-label": "Type " + o.typeCount + " to confirm", class: "type-count" });
      field.addEventListener("input", sync);
    }
    function sync() { var ok = !field || field.value.trim() === String(o.typeCount); go.disabled = !ok; go.setAttribute("aria-disabled", String(!ok)); }
    go.addEventListener("click", function () {
      if (go.disabled || isPending(go)) return;
      pending(go, true);
      o.run().then(function () { closeSheet(); }).catch(function (e) { pending(go, false); failToast(e); });
    });
    var body = h("div", { class: "confirm" }, [
      h("p", null, [o.message]),
      field ? h("label", { class: "type-count-row" }, [h("span", null, ["Type " + o.typeCount + " to confirm"]), field]) : null,
      h("div", { class: "toolbar" }, [go, cancel])
    ]);
    sync();
    var el = taskSheet({ title: o.title, scope: o.scope, body: body, returnTo: o.returnTo });
    /* a held Enter must never confirm something that cannot be undone */
    (field || (o.danger ? cancel : go)).focus();
    return el;
  }

  /* Tags on a pick: add one to each, or remove one from each, in one step and one Undo.
     Each tag on any of them is listed with how many have it, ticked (all), dashed (some) or
     not; a tap changes what Apply will do. The writes add or remove that tag per document
     (annals.bulk.edit_tags), never a whole list read earlier. */
  function tagsBody(sc, o) {
    var items = sc.items, n = items.length, staged = {};   /* lower-cased tag -> {name, to: "all"|"none"} */
    var have = {};   /* lower -> {name, count} */
    items.forEach(function (m) { (o.tagsOf(m) || []).forEach(function (t) { var k = t.toLowerCase(); (have[k] = have[k] || { name: t, count: 0 }).count++; }); });
    var list = h("div", { class: "tagset" }), apply = h("button", { class: "btn primary", type: "button" }, ["Apply"]);
    var listId = "bulk-tag-names-" + Math.random().toString(36).slice(2), datalist = h("datalist", { id: listId });
    var input = h("input", { type: "text", list: listId, placeholder: "Add a tag to all " + n, "aria-label": "Add a tag to all " + n, autocomplete: "off", enterkeyhint: "done", maxlength: "64" });
    function state(k) { return staged[k] ? staged[k].to : !have[k] ? "none" : have[k].count === n ? "all" : "some"; }
    function draw() {
      list.innerHTML = "";
      var keys = Object.keys(have).concat(Object.keys(staged).filter(function (k) { return !have[k]; }))
        .sort(function (a, b) { return a.localeCompare(b); });
      if (!keys.length) list.appendChild(h("p", { class: "muted" }, ["None of these has a tag yet."]));
      keys.forEach(function (k) {
        var name = (have[k] || staged[k]).name, st = state(k), was = have[k] ? have[k].count : 0;
        var box = h("input", { type: "checkbox", "aria-label": name });
        box.checked = st === "all"; box.indeterminate = st === "some";
        box.addEventListener("change", function () {
          /* from some: all, then none, then back to as it was; otherwise all <-> none */
          var orig = !have[k] ? "none" : have[k].count === n ? "all" : "some";
          var next = st === "some" ? "all" : st === "all" ? "none" : orig === "some" ? "some" : "all";
          if (staged[k] && next === orig) delete staged[k]; else staged[k] = { name: name, to: next };
          if (staged[k] && staged[k].to === "none" && !have[k]) delete staged[k];
          draw();
        });
        var now = st === "all" ? n : st === "none" ? 0 : was;
        var count = staged[k] ? " · " + was + " of " + n + " now, " + now + " after Apply" : " · " + was + " of " + n;
        list.appendChild(h("label", { class: "check tag-row" + (staged[k] ? " changed" : "") }, [box, " ", h("span", { class: "tag-name" }, [name]), h("span", { class: "muted" }, [count])]));
      });
      var changes = Object.keys(staged).length;
      apply.disabled = !changes;
      apply.textContent = changes ? "Apply to " + docsWord(n) : "Apply";
    }
    var form = h("form", { class: "tag-add", onsubmit: function (e) {
      e.preventDefault();
      var t = input.value.replace(/\s+/g, " ").trim();
      if (!t) return;   /* Apply is pressed, never implied by a keyboard's Done */
      var k = t.toLowerCase();
      if (state(k) !== "all") staged[k] = { name: have[k] ? have[k].name : t, to: "all" };
      if (have[k] && have[k].count === n) delete staged[k];
      input.value = ""; draw();
    } }, [input, h("button", { class: "btn", type: "submit" }, ["Add"])]);
    input.addEventListener("focus", function () {
      tagNames().then(function (names) { datalist.innerHTML = ""; names.forEach(function (x) { datalist.appendChild(h("option", { value: x })); }); });
    }, { once: true });
    /* closed with changes not applied: say so, rather than drop them without a word */
    o.pending = function () { var k = Object.keys(staged).length; return k && !applied ? k : 0; };
    var applied = false;
    apply.addEventListener("click", function () {
      if (apply.disabled || isPending(apply)) return;
      var adds = [], drops = [];
      Object.keys(staged).forEach(function (k) { (staged[k].to === "all" ? adds : drops).push(staged[k].name); });
      var ops = items.map(function (m) { return { key: "published:" + m.id, add: adds, remove: drops }; });
      pending(apply, true);
      bulkTags(ops).then(function (out) {
        applied = true;
        closeSheet();
        o.onDone();
        var changed = out.done.filter(function (d) { return d.added.length || d.removed.length; }).length;
        var what = adds.length === 1 && !drops.length ? "Tagged " + docsWord(changed) + " “" + adds[0] + "”"
          : drops.length === 1 && !adds.length ? "Removed “" + drops[0] + "” from " + docsWord(changed)
          : "Changed tags on " + docsWord(changed);
        offerUndo(what + refusedNote(out), function () {
          /* takes back only what each document gained or lost */
          return bulkTags(out.done.filter(function (d) { return d.added.length || d.removed.length; })
            .map(function (d) { return { key: d.key, add: d.removed, remove: d.added }; }))
            .then(function (back) { o.onDone(); if (back.refused.length) throw new Error(back.refused.length + " not taken back"); });
        }, "add-to-collection");
      }).catch(function (e) { pending(apply, false); failToast(e); });
    });
    draw();
    return h("div", { class: "tags-bulk" }, [
      o.unseen ? h("p", { class: "notice" }, [o.unseen + " of these " + n + " are not shown in the list now."]) : null,
      form, datalist, list, h("div", { class: "toolbar" }, [apply])
    ]);
  }
  function bulkTags(ops) { return bulkCall("tags", { ops: ops }); }
  function bulkCall(verb, body) {
    return api("/bulk/" + verb, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (out) { lastList = null; tagNamesReady = null; return out; });
  }
  /* A bulk action on a list's picks, planned by acture's planSelection (#217): it resolves
     the picks, leaves out those the action does not apply to, counts those the list does not
     show, and decides whether to ask first by the fleet's rule (one Undo takes it all back in
     place: go at once, unless some picks are not shown; it cannot be undone: always ask). One
     bulk action at a time per list (spec.lockBox): a double tap sends one request.
     spec: action (an acture SelectionAction, or a function of the library that makes one),
     picks (pickModel), shown() the ids the list shows now, noun, ask(plan, go, returnTo) the
     confirmation in the page's words, offer(undoOffer, outcome) the Undo in the page's words,
     nothing() what to say when no pick applies, none what to say when nothing was done,
     after(outcome) once it ran. */
  function planPicks(spec, returnTo) {
    var m = spec.picks, n = m.count(), box = spec.lockBox || {};
    if (!n) { toast("Pick at least one " + (spec.noun || "document")); return Promise.resolve(); }
    if (tooMany(n)) return Promise.resolve();
    if (box.lock && box.lock.busy) return Promise.resolve();
    var offered = null;
    return viewStateLib().then(function (Z) {
      box.lock = box.lock || Z.createSelectionLock();
      var action = typeof spec.action === "function" ? spec.action(Z) : spec.action;
      return Z.planSelection(action, undefined, m.selection(), {
        resolve: function (sel) { return sel.ids.map(function (id) { return m.row(id) || { id: id }; }); },
        shown: spec.shown, lock: box.lock,
        offer: spec.offer ? function (off) { offered = off; } : undefined
      });
    }).then(function (plan) {
      if (!plan.targets.length) return toast(spec.nothing ? spec.nothing(plan) : "None of them can be changed");
      function go() {
        return plan.go().then(function (out) {
          if (!out) return null;   /* another bulk action on this list is running */
          if (out.status === "stale") { toast("The picks changed since: look again and try again", ERROR_TOAST_MS); return out; }
          if (spec.after) spec.after(out);
          if (!out.done.length && out.failed.length) {
            /* the server refused each one (binned in another tab, say): no use trying again */
            if (out.failed.every(function (f) { return f.error === "refused"; })) {
              if (!spec.saysRefusals) toast("None of them could be changed", ERROR_TOAST_MS);
              return out;
            }
            if (spec.none) { toast(spec.none, ERROR_TOAST_MS); return out; }
            /* the call itself failed: its error, and a confirmation stays open to try again */
            throw new Error(out.failed[0].error);
          }
          if (offered && spec.offer) spec.offer(offered, out);
          return out;
        });
      }
      if (!plan.confirm) return go();
      spec.ask(plan, go, returnTo);
    }).catch(failToast);
  }
  /* What an Undo from acture says back: the items changed since are left as they are */
  function undoing(off) {
    return function () {
      return off.undo().then(function (rep) {
        if (rep && rep.conflicts) toast(rep.conflicts + (rep.conflicts === 1 ? " was" : " were") + " changed since, and left as it is now", ERROR_TOAST_MS);
      });
    };
  }
  /* what a bulk call refused, as an acture outcome's failed items */
  function refusedOf(targets, out) {
    var done = {};
    (out.done || []).forEach(function (id) { done[id] = true; });
    return targets.filter(function (t) { return !done[t.id]; }).map(function (t) { return { item: t, error: "refused" }; });
  }
  function doneOf(targets, out) {
    var done = {};
    (out.done || []).forEach(function (id) { done[id] = true; });
    return targets.filter(function (t) { return done[t.id]; });
  }
  function idsOf(items) { return items.map(function (m) { return m.id; }); }
  /* Move to bin, as an acture SelectionAction: one Undo (restore) takes it all back */
  function binAction(afterRemove) {
    return { id: "annals.selection.moveToBin", title: "Move to bin", reversal: "compensating",
      verb: function (n) { return "Move " + n + " to bin"; },
      done: function (n) { return "Moved " + docsWord(n) + " to the bin."; },
      run: function (targets) {
        return bulkCall("trash", { ids: idsOf(targets) }).then(function (out) {
          afterRemove(out.done.concat(out.already || []));   /* already binned (another tab): gone from the list too */
          return { done: doneOf(targets, out), failed: refusedOf(targets, out), undo: function () {
            return bulkCall("restore", { ids: out.done }).then(function (back) { afterRemove(); if (back.refused.length) throw new Error(back.refused.length + " not restored"); });
          } };
        });
      } };
  }
  /* o: picks (pickModel), shown() the ids the list shows, lockBox, noun; tagsOf(doc) -> its
     tags now; unseen() -> how many picked are not shown; onDone() after a change (redraw);
     afterRemove(ids) once documents left the list (clear the picks, reload; a list that was
     left drops those ids from its record). Both are the view's
     own: it ignores them once another page is on screen (an Undo pressed later, elsewhere,
     still undoes; it just does not redraw a page that is gone). */
  function bulkActions(getScope, o) {
    function picked() {
      var sc = getScope();
      if (!sc.items.length) { toast("Pick at least one document"); return null; }
      return tooMany(sc.items.length) ? null : sc;
    }
    var tags = { id: "tags", section: "manage", label: "Tags…", hint: "Add a tag to each, or remove one from each", icon: "tag", run: function (returnTo) {
      var sc = picked(); if (!sc) return;
      var opts = { tagsOf: o.tagsOf, unseen: o.unseen ? o.unseen() : 0, onDone: o.onDone };
      taskSheet({ title: "Tags", scope: docsWord(sc.items.length), body: tagsBody(sc, opts), returnTo: returnTo,
        onClose: function () { var k = opts.pending(); if (k) toast("Tag changes not applied", ERROR_TOAST_MS); } });
    } };
    var bin = { section: "manage", label: "Move to bin", hint: "Undo, or restore them from the bin", icon: "trash", danger: true, run: function (returnTo) {
      return planPicks({
        action: binAction(function (ids) { o.afterRemove(ids); }), picks: o.picks, shown: o.shown, lockBox: o.lockBox, noun: o.noun,
        offer: function (off, out) { offerUndo(off.message + refusedNote({ refused: out.failed }), undoing(off)); },
        /* reversible in one step: it asks only when some are not shown, and says so */
        ask: function (plan, go, back) {
          var n = plan.targets.length;
          confirmSheet({ title: "Move to bin", scope: docsWord(n), returnTo: back, danger: true,
            message: "Move " + docsWord(n) + " to the bin? " + plan.hidden + " of them are not shown in the list now. You can undo, or restore them from the bin.",
            label: "Move " + n + " to bin", run: go });
        }
      }, returnTo);
    } };
    return [tags, bin];
  }
  /* In the bin: Restore (Undo moves them back) and Delete forever (always asks; the count
     typed above undo-toast's threshold). The ids sent are the ones the person confirmed.
     o: picks, shown, lockBox, afterRemove. */
  function binActions(o) {
    var restore = { section: "manage", label: "Restore", hint: "Take them out of the bin", icon: "restore", run: function (returnTo) {
      return planPicks({
        action: { id: "annals.selection.restore", title: "Restore", reversal: "compensating",
          verb: function (n) { return "Restore " + n; },
          done: function (n) { return "Restored " + docsWord(n) + "."; },
          run: function (targets) {
            return bulkCall("restore", { ids: idsOf(targets) }).then(function (out) {
              o.afterRemove(out.done.concat(out.already || []));   /* Undo takes back only out.done */
              return { done: doneOf(targets, out), failed: refusedOf(targets, out), undo: function () {
                return bulkCall("trash", { ids: out.done }).then(function () { o.afterRemove(); });
              } };
            });
          } },
        picks: o.picks, shown: o.shown, lockBox: o.lockBox,
        offer: function (off, out) { offerUndo(off.message + refusedNote({ refused: out.failed }), undoing(off), RESTORE_UNDO); },
        ask: function (plan, go, back) {
          var n = plan.targets.length;
          confirmSheet({ title: "Restore", scope: docsWord(n), returnTo: back,
            message: "Restore " + docsWord(n) + "? " + plan.hidden + " of them are not shown in the list now. You can undo.",
            label: "Restore " + n, run: go });
        }
      }, returnTo);
    } };
    var purge = { section: "manage", label: "Delete forever…", hint: "Cannot be undone", icon: "trash", danger: true, run: function (returnTo) {
      return planPicks({
        action: { id: "annals.selection.deleteForever", title: "Delete forever", reversal: "none",
          verb: function (n) { return "Delete " + docsWord(n) + " forever"; },
          done: function (n) { return "Deleted " + docsWord(n) + " forever."; },
          run: function (targets) {
            return bulkCall("purge", { ids: idsOf(targets) }).then(function (out) {
              o.afterRemove(out.done);
              toast("Deleted " + docsWord(out.done.length) + " forever." + refusedNote(out), ERROR_TOAST_MS);
              return { done: doneOf(targets, out), failed: refusedOf(targets, out), undo: null };
            });
          } },
        picks: o.picks, shown: o.shown, lockBox: o.lockBox, saysRefusals: true,   /* its own toast counts them */
        ask: function (plan, go, back) { confirmPurge(plan.targets, back, o.afterRemove, plan.hidden, go); }
      }, returnTo);
    } };
    return [restore, purge];
  }
  /* Delete forever: always asks, naming what is not shown, and the titles when they are few.
     go(): the planned run (the picks); without it, the items given are deleted (a row's own). */
  var PURGE_NAMES_UP_TO = 5;
  function confirmPurge(items, returnTo, after, unseen, go) {
    var n = items.length, list = items.map(function (m) { return m.id; });
    function name(m) { return "“" + (m.title || m.id) + "”"; }
    adviseFor("delete-permanently", { count: n, verb: "Delete {count} {document|documents} forever" }).then(function (a) {
      var label = a.confirmLabel || "Delete " + docsWord(n) + " forever";
      var what = n === 1 ? name(items[0]) + " will be deleted"
        : docsWord(n) + (n <= PURGE_NAMES_UP_TO ? " (" + items.map(name).join(", ") + ")" : "") + " will be deleted";
      confirmSheet({ title: "Delete forever", scope: n === 1 ? (items[0].title || items[0].id) : docsWord(n), returnTo: returnTo, danger: true,
        message: what + " for good, with their files and tags." + (unseen ? " " + unseen + " of them are not shown in the list now." : "") + " This cannot be undone.",
        label: label, typeCount: a.typeToConfirm || unseen ? n : null,
        run: go || function () {
          return bulkCall("purge", { ids: list }).then(function (out) { after(out.done); toast("Deleted " + docsWord(out.done.length) + " forever." + refusedNote(out), ERROR_TOAST_MS); });
        } });
    });
  }

  /* One sheet at a time, over the page: from the bottom on a phone, a drawer on a wide
     screen. Opening it is a history entry on the same address, so Back closes it (and
     only it); Esc, the scrim and its own Back do the same. */
  var openSheet = null, skipNextPop = false;
  function dropSheet() {
    var s = openSheet;
    if (!s) return null;
    openSheet = null;
    s.el.remove(); s.scrim.remove();
    document.removeEventListener("keydown", s.onKey, true);
    document.documentElement.classList.remove("sheet-open");
    app.inert = false;
    return s;
  }
  /* closes the sheet; `fromHistory` when Back already left its entry. Closed any other way,
     the sheet's entry is stepped back over without drawing the page again, so its ticks,
     scroll and focus stay as they were. */
  function closeSheet(fromHistory) {
    var s = dropSheet();
    if (!s) return false;
    if (s.onClose) s.onClose();
    if (!fromHistory && (history.state || {}).sheet) { skipNextPop = true; history.back(); }
    if (s.returnTo && s.returnTo.isConnected) s.returnTo.focus();
    return true;
  }
  /* An entry left marked as a sheet's with no sheet on screen (a reload, or Forward into
     it) sits on top of the same page's own entry: step back onto that one, quietly, so the
     next Back leaves the page instead of drawing it again. */
  function forgetStaleSheet() {
    if ((history.state || {}).sheet && !openSheet) { skipNextPop = true; history.back(); }
  }
  /* leaves the sheet for another view, in place of the sheet's entry: Back then returns
     to the page the sheet was opened over, and the new view's own Back names that page */
  function leaveSheetTo(path) {
    var had = !!dropSheet() && (history.state || {}).sheet;
    if (!had) return go(path);
    history.replaceState({ from: location.pathname + location.search, fromLabel: typeof viewLabel === "function" ? viewLabel() : viewLabel }, "", path);
    route();
  }
  function sheetLink(path, text, cls) {
    return h("a", { href: path, class: cls || null, onclick: function (e) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); leaveSheetTo(path); } }, [text]);
  }
  function taskSheet(o) {
    var replacing = !!dropSheet();
    var id = "sheet-" + Math.random().toString(36).slice(2);
    var el = h("section", { class: "sheet", role: "dialog", "aria-modal": "true", "aria-labelledby": id }, [
      h("div", { class: "sheet-head" }, [
        h("button", { class: "btn link sheet-back", type: "button", onclick: function () { closeSheet(); } }, ["‹ Back"]),
        h("h3", { id: id }, [o.title, h("span", { class: "sheet-scope" }, [" · " + o.scope])])
      ]),
      o.hint ? h("p", { class: "muted sheet-hint" }, [o.hint]) : null,
      h("div", { class: "sheet-body" }, [o.body])
    ]);
    var scrim = h("div", { class: "sheet-scrim", onclick: function () { closeSheet(); } });
    function onKey(e) { if (e.key === "Escape") { e.preventDefault(); closeSheet(); } }
    /* Cmd/Ctrl+Z inside a sheet never reaches the undo toast's page hotkey: it would undo an
       earlier action behind the sheet. A text field still undoes its own typing. */
    el.addEventListener("keydown", function (e) { if ((e.metaKey || e.ctrlKey) && (e.key === "z" || e.key === "Z")) e.stopPropagation(); });
    openSheet = { el: el, scrim: scrim, onKey: onKey, returnTo: o.returnTo, onClose: o.onClose };
    document.body.appendChild(scrim); document.body.appendChild(el);
    document.documentElement.classList.add("sheet-open");
    app.inert = true;   /* aria-modal means it: focus and taps stay in the sheet */
    document.addEventListener("keydown", onKey, true);
    if (!replacing) history.pushState(Object.assign({}, history.state, { sheet: true }), "");
    el.querySelector(".sheet-back").focus();
    return el;
  }

  /* -------- a group: tick documents, then act on them ------------------------------- */
  function groupView(gid) {
    page("Group", mainNav("published"), [h("p", { class: "muted" }, ["Loading…"])]);
    var openedAt = routeSeq;
    function stillHere() { return openedAt === routeSeq; }   /* not left while it loaded */
    /* the ticks are drawn with the shared selection toolkit, loaded alongside; without it the
       group is still shown, and its buttons act on all of it */
    Promise.all([api("/groups/" + gid), viewStateLib().catch(function () { return null; })]).then(function (res) {
      if (!stillHere()) return;
      var g = res[0], items = (g.items || []).filter(function (m) { return !m.in_trash; });
      var noTicks = !res[1];
      if (noTicks) toast("Ticking needs a part of the page that did not load: reload to try again", ERROR_TOAST_MS);
      /* the ticks: a Selection, not kept (a group's page starts with none ticked) */
      var picks = pickModel({ slim: function (m) { return m; } });
      /* in the group's order, whatever order they were ticked in */
      function pickedItems() { return items.filter(function (m) { return picks.has(m.id); }); }
      function scope() {
        var p = pickedItems();
        return { kind: "group", group: g, ref: g.id, items: p.length ? p : items, total: items.length, listen: g.listen || null };
      }
      var boxes = [], here = location.pathname;
      /* redraw after a bulk action or its Undo, only while this group is still the page */
      function againIfHere() { lastList = null; if (location.pathname === here && !openSheet) groupView(gid); }
      function update() {
        boxes.forEach(function (b) { var on = picks.has(b.m.id); b.input.checked = on; b.row.classList.toggle("picked", on); });
        if (bar) bar.update();
      }
      var rows = items.map(function (m) {
        var input = h("input", { type: "checkbox", "aria-label": "Pick “" + (m.title || m.id) + "”", onchange: function () { picks.set([m], input.checked); update(); } });
        input.disabled = noTicks;
        var row = h("div", { class: "pick-row" }, [h("label", { class: "pick" }, [input]), h("div", { class: "pick-body" }, [inlineItem(m)])]);
        boxes.push({ m: m, input: input, row: row });
        return row;
      });
      var allIds = function () { return items.map(function (m) { return m.id; }); };
      var bar = items.length ? pickBar({
        scope: scope, allLabel: "Pick all documents",
        actions: [COPY_ADDRESS()].concat(READER ? [] : [originalsAction(scope), addToGroupAction(scope, { from: g.id, onDone: function () { picks.clear(); update(); } })].concat(
          /* Tags and Move to bin act on what is ticked, never on the whole group by default */
          bulkActions(function () { var p = pickedItems(); return { kind: "group", group: g, items: p, total: items.length }; },
            { picks: picks, shown: allIds, lockBox: {}, tagsOf: function (m) { return m.tags || []; }, onDone: againIfHere, afterRemove: againIfHere }))),
        onAll: function (on) { if (!noTicks) { picks.clear(); if (on) picks.set(items, true); } update(); },
        onClear: function () { picks.clear(); update(); },
        state: function () {
          var n = picks.count();
          return { n: n, checked: n === items.length && n > 0, indeterminate: n > 0 && n < items.length,
            text: n ? n + " of " + items.length + " picked" : "All " + items.length + (items.length === 1 ? " document" : " documents") };
        }
      }) : null;
      page(g.title, mainNav("published"), [
        backLink(BASE + "/", sourceTitle("published")),
        h("div", { class: "doc-head" }, [titleHead(g.title || g.id, READER ? null : "/groups/" + g.id), h("div", { class: "meta" }, [h("span", { class: "kind group" }, ["group"]), h("span", null, [items.length + " documents"]), h("span", null, [when(g.created)])]),
          madeBy(g.sessions)]),
        items.length ? h("p", { class: "muted pick-help" }, ["Tick documents to act on some of them; with none ticked, the buttons below act on all of them."]) : null,
        h("div", { class: "list picklist" }, items.length ? rows : [h("div", { class: "empty" }, ["This group has no documents (they may be in the bin)."])]),
        bar ? bar.el : null
      ]);
      update();
    }).catch(function (e) { if (stillHere()) page("Not found", mainNav(""), [h("div", { class: "empty" }, [String(e.message || e)])]); });
  }

  /* -------- Share: one link for a person, or a link per document ------------------- */
  /* Both are one share (POST /shares) of what is picked; "a link per document" is a share
     of each document's pages only, listed one link each (annals.notebook), with no
     password since a notebook cannot type one. Nothing is revoked behind the owner's back:
     each press makes a new share, and the ones made before stay listed, each revocable. */
  var NOTEBOOK_URL = "https://notebooklm.google.com/";
  var LINK_MODES = [["one", "One link", "for a person"], ["each", "A link per document", "for a notebook"]];
  var LINK_EXPIRY = {
    one: [["1d", "1 day"], ["7d", "7 days"], ["30d", "30 days"], ["never", "Never"], ["date", "On a date…"]],
    each: [["1d", "1 day"], ["7d", "7 days"], ["30d", "30 days"]]
  };
  var LINK_DFLT_EXPIRY = { one: "7d", each: "1d" };
  function isSourceable(m) { return m.kind === "md" || m.kind === "html" || m.kind === "folder"; }
  function segmented(choices, value, onPick, label) {
    var seg = h("div", { class: "seg seg-wide", role: "group", "aria-label": label || null }, choices.map(function (c) {
      return h("button", { class: "btn", type: "button", "aria-pressed": String(String(c[0]) === String(value)), "data-value": String(c[0]), onclick: function () {
        [].forEach.call(seg.children, function (b) { b.setAttribute("aria-pressed", String(b.getAttribute("data-value") === String(c[0]))); });
        onPick(c[0]);
      } }, [h("span", { class: "seg-main" }, [c[1]]), c[2] ? h("span", { class: "seg-sub" }, [c[2]]) : null]);
    }));
    return seg;
  }
  /* The owner's own agents read the private address through the annals command, so a link
     made only for them is a public copy nobody needed: say so where links are made, and
     copy what to hand them (the page, or the picked documents' addresses, one per line). */
  function agentNote(sc) {
    var whole = sc.kind === "doc" || sc.items.length === sc.total;
    var addresses = whole ? [location.origin + location.pathname]
      : sc.items.map(function (m) { return location.origin + BASE + "/d/" + m.id; });
    var label = addresses.length === 1 ? "Copy the address" : "Copy " + addresses.length + " addresses";
    return h("div", { class: "agent-note" }, [
      h("p", { class: "muted" }, ["Your own agents need no link: give them the private address and they read it with ", h("code", null, ["annals aggregate"]), "."]),
      copyButton(function () { return addresses.join("\n"); }, { label: label, name: label })
    ]);
  }
  function shareBody(sc) {
    /* a share has one root, a document or a group: a pick from the whole list has neither, so
       it is offered its group first, and the link is made from the group's own page */
    if (sc.kind === "list") return addToGroupBody(sc, { links: true, onDone: sc.onDone, intro: "A link is made for one document or one group, so a group is made of these documents first. Name it, or add them to a group you have; then its links are made here." });
    var ref = sc.ref;
    var mode = readPref("linkmode:" + sc.kind, sc.kind === "doc" ? "one" : "each");
    if (mode !== "one" && mode !== "each") mode = "one";
    var wrap = h("div", { class: "links-body" });
    var opts = h("div", { class: "share-opts" });
    var result = h("div", { class: "share-result", "aria-live": "polite" });
    var made = h("details", { class: "made-links" }, [h("summary", null, ["Shares you made for " + (sc.kind === "doc" ? "this" : "this group")])]);
    var madeList = h("div");
    made.appendChild(madeList);
    var redraw = existingShares(ref, madeList, made);
    var picks = [];   /* a document's files and linked pages, when it has a choice of them */
    var expSel, expDate, pw, fbBox, discussBox;
    var make = h("button", { class: "btn primary", type: "button", onclick: makeLinks }, [h("span", { class: "lbl" }, [""])]);
    function usable() { return mode === "each" ? sc.items.filter(isSourceable) : sc.items; }
    function drawOpts() {
      opts.innerHTML = ""; result.innerHTML = ""; picks = [];
      var choices = LINK_EXPIRY[mode];
      expSel = h("select", { "aria-label": "Expires" }, choices.map(function (c) { var o = h("option", { value: c[0] }, [c[1]]); if (c[0] === LINK_DFLT_EXPIRY[mode]) o.selected = true; return o; }));
      expDate = h("input", { type: "date", "aria-label": "Until", hidden: "" });
      expSel.addEventListener("change", function () { expDate.hidden = expSel.value !== "date"; });
      opts.appendChild(h("label", null, ["Expires ", expSel, " ", expDate]));
      if (mode === "one") {
        /* a password the owner hands on, not one of theirs: plain text, kept out of managers */
        pw = h("input", { type: "text", placeholder: "No password", autocomplete: "off", spellcheck: "false", "data-1p-ignore": "", "data-lpignore": "true", "aria-label": "Password (optional)" });
        opts.appendChild(h("label", null, ["Password ", pw, " ", h("button", { class: "btn link", type: "button", onclick: function () { pw.value = newPassword(); } }, ["Generate"])]));
        /* readers highlight and comment (annals.feedback); their own comments only, unless shared */
        var fb = checkRow(["Collect feedback ", h("span", { class: "muted" }, ["(readers can highlight and comment)"])], readPref("sharefeedback", "") === "1");
        var dis = checkRow(["Reviewers see each other's comments"], readPref("sharediscuss", "") === "1", { disabled: !fb.input.checked });
        fbBox = fb.input; discussBox = dis.input;
        /* a locked page cannot open inside the comment viewer (annals.share.make_share) */
        function lockFor(fbOn) { pw.disabled = fbOn; if (fbOn) pw.value = ""; pw.placeholder = fbOn ? "No password on a feedback link" : "No password"; }
        fbBox.addEventListener("change", function () { discussBox.disabled = !fbBox.checked; lockFor(fbBox.checked); writePref("sharefeedback", fbBox.checked ? "1" : ""); });
        lockFor(fbBox.checked);
        discussBox.addEventListener("change", function () { writePref("sharediscuss", discussBox.checked ? "1" : ""); });
        dis.el.classList.add("indent");
        opts.appendChild(fb.el);
        opts.appendChild(dis.el);
        if (sc.kind === "doc") opts.appendChild(docIncludes(sc.doc.id, picks));
      } else {
        pw = null; fbBox = discussBox = null;
        opts.appendChild(h("p", { class: "muted" }, ["No password: a notebook cannot type one. Paste the links into the notebook's Website source, and each becomes its own source."]));
        var others = sc.items.filter(function (m) { return !isSourceable(m); });
        if (others.length) opts.appendChild(h("p", { class: "muted" }, [others.length + (others.length === 1 ? " is" : " are") + " not a page (" +
          others.map(function (m) { return m.kind; }).filter(function (k, i, a) { return a.indexOf(k) === i; }).join(", ") + ") and get" + (others.length === 1 ? "s" : "") + " no link: a notebook takes those only as uploads."]));
      }
      var n = usable().length;
      make.lastChild.textContent = mode === "one" ? "Make the link" : "Make " + n + (n === 1 ? " link" : " links");
    }
    /* "Share it anyway" answers one refusal (a document tagged private, or one that looks like
       it holds a key: the server names which, in `allow`): it resends exactly
       the request refused, and a change to the choices takes it away (the form no longer
       shows what it would share) */
    function dropAnyway() { var b = result.querySelector(".share-anyway"); if (b) b.remove(); }
    opts.addEventListener("change", dropAnyway);
    opts.addEventListener("input", dropAnyway);
    function makeLinks() {
      if (isPending(make)) return;
      if (!usable().length) return toast("None of these is a page a notebook can read");
      var exp = expSel.value === "date" ? expDate.value : expSel.value;
      if (expSel.value === "date" && !exp) return toast("Pick a date");
      var body = { ref: ref, expires: exp };
      if (sc.kind === "group") body.include = usable().map(function (m) { return m.id; });
      else if (picks.length) body.include = picks.filter(function (p) { return p.input.checked; }).map(function (p) { return p.value; });
      var sentPw = pw ? pw.value : "";   /* what the share is locked with, whatever the field holds later */
      if (sentPw) body.password = sentPw;
      if (fbBox && fbBox.checked) { body.feedback = true; body.discuss = !!discussBox.checked; }
      var forNotebook = mode === "each";
      if (forNotebook) { body.files = "sources"; body.title = (sc.kind === "doc" ? sc.doc.title : sc.group.title) + " (a link per document)"; }
      send(body, sentPw, forNotebook);
    }
    function send(body, sentPw, forNotebook) {
      if (isPending(make)) return;
      pending(make, true);
      result.innerHTML = "";
      result.appendChild(h("p", { class: "muted", role: "status" }, [forNotebook ? "Making the links…" : "Making the link…"]));
      var share = null;
      api("/shares", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
        .then(function (s) { share = s; return forNotebook ? api("/shares/" + encodeURIComponent(s.token) + "/sources") : null; })
        .then(function (out) {
          result.innerHTML = ""; if (forNotebook) drawEach(share, out); else drawOne(share, sentPw); redraw();
          if (share.unchecked) result.appendChild(h("p", { class: "muted share-unchecked" }, [share.unchecked.charAt(0).toUpperCase() + share.unchecked.slice(1) + "."]));
        })
        .catch(function (e) {
          if (share) api("/shares/" + encodeURIComponent(share.token), { method: "DELETE" }).catch(function () {});   /* never leave a link nobody was shown */
          result.innerHTML = "";
          result.appendChild(h("p", { class: "err", role: "alert" }, ["Could not make " + (forNotebook ? "the links" : "the link") + ": " + (e.reason || e.message || e)]));   /* the button below is the way on: no word of what a program sends */
          if (e.status === 409 && e.allow && !body[e.allow]) {   /* sharing it takes a deliberate tap */
            var anyway = {}; anyway[e.allow] = true;
            result.appendChild(h("button", { type: "button", class: "btn share-anyway", onclick: function () { send(Object.assign({}, body, anyway), sentPw, forNotebook); } }, ["Share it anyway"]));
          }
        })
        .then(function () { pending(make, false); });
    }
    function drawOne(s, sentPw) {
      var url = absUrl(s.url);
      if (!url) return result.appendChild(h("p", { class: "err" }, ["The link is made, but this server has no public share address (ANNALS_SHARE_BASE_URL), so nobody can open it yet."]));
      var fbUrl = s.links && s.links.feedback ? absUrl(s.links.feedback) : "";
      /* no copy here on its own: it would run after the network wait, which iOS refuses */
      if (fbUrl) {
        result.appendChild(copyField(fbUrl, { name: "Feedback link", copyName: "Copy the feedback link", copied: "Link copied" }));
        result.appendChild(h("p", { class: "muted" }, ["Anyone with it can read " + (sc.kind === "doc" ? "this document" : "these documents") + ", highlight passages and comment, without an account. " +
          (s.feedback && s.feedback.discuss ? "Reviewers see and answer each other's comments." : "Each reviewer sees only their own comments; you see them all.") +
          " Comments are saved as they are typed, so nothing is lost · " + shareSummary(s)]));
      } else {
        result.appendChild(copyField(url, { name: "Share link", copyName: "Copy the share link", copied: "Link copied" }));
        result.appendChild(h("p", { class: "muted" }, ["Anyone with it can open " + (sc.kind === "doc" ? "this document" : "these documents") + " without an account · " + shareSummary(s)]));
      }
      if (sentPw) {
        result.appendChild(h("p", { class: "muted" }, ["Send the password separately:"]));
        result.appendChild(copyField(sentPw, { name: "Password", copyName: "Copy the password", copied: "Password copied" }));
      }
      /* the same link as one file (annals.share_page): text for an agent, a PDF with the images */
      var base = url.replace(/\/?$/, "/");
      result.appendChild(h("details", { class: "share-forms" }, [
        h("summary", null, [fbUrl ? "The page itself, as Markdown or PDF" : "Same link as Markdown or PDF"]),
        fbUrl ? copyField(url, { name: "Page link, with no comment panel", copyName: "Copy the page link", copied: "Link copied" }) : null,
        h("p", { class: "muted" }, ["The link above opens the text itself, so a person or NotebookLM can read it. Markdown suits an agent; the PDF keeps the images."]),
        copyField(base + "share.md", { name: "Markdown link", copyName: "Copy the Markdown link", copied: "Markdown link copied" }),
        copyField(base + "share.pdf", { name: "PDF link", copyName: "Copy the PDF link", copied: "PDF link copied" })
      ]));
      result.appendChild(turnOff(s, "Turn this link off", "Link turned off."));
      result.querySelector(".copy-btn").focus();
    }
    function drawEach(s, out) {
      var urls = out.sources.map(function (x) { return absUrl(x.url); });
      if (!urls.length) return result.appendChild(h("p", { class: "err", role: "alert" }, ["None of these has a page a notebook can read."]));
      var text = urls.join("\n");
      var raw = h("textarea", { class: "combine-text", readonly: "", rows: String(Math.min(urls.length, 8)), spellcheck: "false", "aria-label": "One link per line" }, [text]);
      var asText = h("details", { class: "links-as-text" }, [h("summary", null, ["All links as text"]), raw]);
      var n = urls.length, nLinks = n + (n === 1 ? " link" : " links");
      result.appendChild(h("p", { role: "status" }, [nLinks + ", one per document" + (s.expires ? ", until " + until(s.expires) : "") + "."]));
      result.appendChild(h("div", { class: "toolbar combine-actions" }, [
        copyButton(text, { label: n === 1 ? "Copy the link" : "Copy all " + n + " links", primary: true, copied: nLinks + " copied", field: function () { asText.open = true; return raw; } }),
        h("a", { class: "btn", href: NOTEBOOK_URL, target: "_blank", rel: "noopener" }, [icon("open"), h("span", { class: "lbl" }, ["Open NotebookLM"])])
      ]));
      result.appendChild(h("ol", { class: "link-list" }, out.sources.map(function (x, i) {
        return h("li", null, [h("div", { class: "link-title" }, [x.title]), copyField(urls[i], { name: "Link to " + x.title, copyName: "Copy the link to " + x.title, copied: "Link copied" })]);
      })));
      result.appendChild(asText);
      (out.skipped || []).forEach(function (x) { result.appendChild(h("p", { class: "muted" }, ["“" + (x.title || x.doc) + "” has no page (only " + x.kinds.join(", ") + "), so it has no link."])); });
      result.appendChild(h("p", { class: "muted" }, ["A notebook keeps its own copy once a link is added, so turning the links off afterwards does not remove its sources."]));
      result.appendChild(turnOff(s, "Turn these links off", "Links turned off. Sources already in a notebook stay there."));
    }
    function turnOff(s, label, done) {
      var off = h("button", { class: "btn danger", type: "button", onclick: function () {
        if (isPending(off)) return;
        pending(off, true);
        api("/shares/" + encodeURIComponent(s.token), { method: "DELETE" }).then(function () {
          result.innerHTML = "";
          result.appendChild(h("p", { role: "status" }, [done]));
          redraw();
        }).catch(function (e) { pending(off, false); toast(String(e.message || e)); });
      } }, [label]);
      return h("div", { class: "toolbar" }, [off]);
    }
    wrap.appendChild(agentNote(sc));
    wrap.appendChild(segmented(LINK_MODES, mode, function (v) { mode = v; writePref("linkmode:" + sc.kind, v); drawOpts(); }, "What kind of links"));
    wrap.appendChild(opts);
    wrap.appendChild(h("div", { class: "toolbar" }, [make]));
    wrap.appendChild(result);
    wrap.appendChild(made);
    drawOpts();
    return wrap;
  }
  /* "What's included": a document's files and the annals pages it links to, folded; by
     default every file the page shows goes, and no linked page. */
  function docIncludes(id, picks) {
    var box = h("details", { class: "includes" }, [h("summary", null, ["What's included"])]);
    var inner = h("div", { class: "share-picks" }, [h("p", { class: "muted" }, ["Loading…"])]);
    box.appendChild(inner);
    function selectBy(test) { picks.forEach(function (p) { if (!p.input.disabled) p.input.checked = test(p); }); }
    api("/docs/" + id + "/shareable").then(function (r) {
      inner.innerHTML = "";
      var files = r.files || [];
      if (files.length > 1) {
        inner.appendChild(h("h4", null, ["Files"]));
        inner.appendChild(h("div", { class: "toolbar" }, [h("span", { class: "muted" }, ["Select:"]),
          h("button", { class: "btn link", type: "button", onclick: function () { selectBy(function (p) { return p.file; }); } }, ["All files"]),
          h("button", { class: "btn link", type: "button", onclick: function () { selectBy(function (p) { return p.referenced; }); } }, ["What the page shows"]),
          h("button", { class: "btn link", type: "button", onclick: function () { selectBy(function () { return false; }); } }, ["None"])]));
        files.forEach(function (f) {
          var row = checkRow([kindBadge(f.kind), " " + f.rel, f.main ? h("span", { class: "muted" }, [" (the page)"]) : f.referenced ? h("span", { class: "tag" }, ["on the page"]) : null,
            f.size ? h("span", { class: "muted" }, [" " + size(f.size)]) : null], true, { disabled: f.main, value: f.rel });
          picks.push({ input: row.input, value: f.rel, referenced: f.referenced || f.main, file: true });
          inner.appendChild(row.el);
        });
      }
      if ((r.pages || []).length) {
        inner.appendChild(h("h4", null, ["Pages it links to (each with what it shows)"]));
        inner.appendChild(h("p", { class: "muted" }, ["Unchecked, a link to one of these shows as “link not shared”."]));
        r.pages.forEach(function (pg) {
          var row = checkRow([kindBadge(pg.kind), " " + (pg.title || pg.id)], false, { value: pg.id });
          picks.push({ input: row.input, value: pg.id, referenced: false, file: false });
          inner.appendChild(row.el);
        });
      }
      if (!inner.children.length) inner.appendChild(h("p", { class: "muted" }, ["Just the page: it has no other files."]));
    }).catch(function (e) { inner.innerHTML = ""; inner.appendChild(h("p", { class: "err" }, [String(e.message || e)])); });
    return box;
  }

  /* -------- One file: the text as one Markdown file -------------------------------- */
  function fileBody(sc) {
    if (sc.kind === "doc" && sc.doc.kind === "md") return docFileBody(sc.doc, sc.ctx);
    var without = sc.items.filter(function (m) { return !canCombine(m); }).length;
    var url = sc.kind === "shared" ? API + "/aggregate" : aggregateUrl(sc, sc.items);
    var first = !sc.items.length || sc.items.some(holdsMarkdown) ? "md" : "pdf";
    return h("div", null, [combinePanel(url, first), without ? h("p", { class: "muted" }, [without + (without === 1 ? " has" : " have") + " nothing that can be put in one file (audio and video cannot) and " + (without === 1 ? "is" : "are") + " left out."]) : null]);
  }
  /* The owner's one-file url for a pick: GET /aggregate takes a group and/or documents. */
  function aggregateUrl(sc, docs) {
    var q = (sc.group ? ["group=" + encodeURIComponent(sc.group.id)] : []).concat(docs.map(function (m) { return "doc=" + encodeURIComponent(m.id); }));
    return API + "/aggregate?" + q.join("&");
  }
  function docFileBody(m, ctx) {
    var wrap = h("section", { class: "combine-panel" });
    var raw = h("textarea", { class: "combine-text", readonly: "", rows: "10", spellcheck: "false", "aria-label": "The Markdown text" }, [""]);
    var text = typeof m.text === "string" ? m.text : null;
    var copy = copyButton(function () { return text; }, { label: "Copy Markdown", primary: true, field: raw, copied: "Markdown copied" });
    var acts = [copy];
    if (ctx && ctx.exportUrl) {
      acts.push(h("button", { class: "btn", type: "button", onclick: function () { return saveDownload(ctx.exportUrl("md", m.main), "Markdown"); } }, [icon("file"), h("span", { class: "lbl" }, ["Download .md"])]));
      acts.push(h("button", { class: "btn", type: "button", onclick: function () { return saveDownload(ctx.exportUrl("pdf", m.main), "PDF"); } }, [icon("download"), h("span", { class: "lbl" }, ["Download PDF"])]));
    }
    wrap.appendChild(h("div", { class: "toolbar combine-actions" }, acts));
    wrap.appendChild(raw);
    function show(t) { text = t; raw.value = t; }
    if (text !== null) show(text);
    else { raw.value = "Loading…"; fetch(rawUrl(m.id, m.main), { credentials: "same-origin" }).then(function (r) { if (!r.ok) throw new Error(r.statusText); return r.text(); }).then(show).catch(function (e) { raw.value = "Could not read it: " + (e.message || e); }); }
    return wrap;
  }

  /* -------- Listen: a review of one document, or of several ------------------------ */
  function listenBody(sc) {
    var spoken = sc.items.filter(function (m) { return !!m.listen && !isCombined(m); });
    if (!spoken.length) spoken = sc.items.filter(function (m) { return !!m.listen; });
    if (sc.kind === "doc" || spoken.length === 1) return listenPanel(spoken[0], spoken[0].listen);
    return groupListen(sc, spoken);
  }
  /* a document made by putting several together for one review: it counts as those */
  function isCombined(m) { return (m.tags || []).indexOf("combined") >= 0; }
  function isCurrent(m) { return m.listen.state === "done" && !m.listen.stale; }
  function groupListen(sc, spoken) {
    var wrap = h("section", { class: "listen-panel" });
    var current = spoken.filter(isCurrent), missing = spoken.filter(function (m) { return !isCurrent(m) && ["queued", "running", "waiting"].indexOf(m.listen.state) < 0; });
    var n = spoken.length, choices = (sc.listen && sc.listen.choices) || spoken[0].listen.choices;
    var limits = (sc.listen && sc.listen.limits) || spoken[0].listen.limits;
    var mode = missing.length ? "all" : "each", minutes = choices[1] ? choices[1].minutes : choices[0].minutes;
    var skipped = sc.items.length - n;
    var down = spoken.map(function (m) { return m.listen.down; }).filter(Boolean)[0];
    if (down) wrap.appendChild(downNote(down));
    wrap.appendChild(h("p", null, [current.length ? current.length + " of " + n + (current.length === 1 ? " has" : " have") + " a current review." : "None of these " + n + " has a review yet.",
      skipped ? " " + skipped + " cannot be spoken and " + (skipped === 1 ? "is" : "are") + " left out." : ""]));
    var modeSeg = segmented([["all", "One review of all " + n, "covers them together"], ["each", "One each", missing.length ? "makes " + missing.length + ", reuses " + (n - missing.length) : "all made already"]], mode, function (v) { mode = v; draw(); }, "What kind of review");
    var lenSeg = reviewOptions(choices, limits, minutes, "", function () { minutes = lenSeg.minutes(); draw(); });
    var cost = h("p", { class: "muted" });
    var start = h("button", { class: "btn primary", type: "button", onclick: ask }, [""]);
    var status = h("div", { "aria-live": "polite" });
    var rows = h("ul", { class: "review-rows" });
    function draw() {
      var spend = mode === "all" ? 1 : missing.length;
      var chars = spend * lenSeg.characters();
      var kept = mode === "each" ? n - missing.length : 0;
      cost.textContent = spend ? "About " + chars.toLocaleString() + " characters of voice, plus " + (spend === 1 ? "one Claude call" : spend + " Claude calls") + ". Nothing is spent until you press Make it." +
        (kept ? " The " + kept + " with a review already keep " + (kept === 1 ? "it" : "theirs") + " as " + (kept === 1 ? "it is" : "they are") + "; to remake one, open it and use Listen there." : "") : "Every one already has a current review: play them below.";
      start.textContent = mode === "all" ? "Make it" : spend ? "Make " + spend + (spend === 1 ? " review" : " reviews") : "Nothing to make";
      start.hidden = !spend;
      start.disabled = !lenSeg.valid();
      lenSeg.hidden = !spend;
    }
    function drawRows() {
      rows.innerHTML = "";
      spoken.forEach(function (m) {
        var s = m.listen, state = isCurrent(m) ? sheetLink(BASE + "/d/" + s.overview, "▶ Play its review") : s.state === "done" ? h("span", { class: "muted" }, ["its review is older than the document"]) :
          s.state === "queued" || s.state === "running" ? h("span", { class: "muted" }, ["being made"]) : s.state === "waiting" ? h("span", { class: "muted" }, ["waiting for listening to work"]) : s.state === "failed" ? h("span", { class: "err" }, ["the last try failed"]) : h("span", { class: "muted" }, ["no review"]);
        rows.appendChild(h("li", null, [h("span", { class: "grow" }, [m.title || m.id]), " ", state]));
      });
    }
    function ask() {
      if (isPending(start) || !lenSeg.valid()) return;
      pending(start, true);
      status.innerHTML = "";
      status.appendChild(h("p", { class: "muted", role: "status" }, ["Asking…"]));
      var done;
      if (mode === "all") {
        var body = lenSeg.body({ docs: spoken.map(function (m) { return m.id; }) });
        if (sc.group) body.group = sc.group.id;
        done = api("/overviews", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
          .then(function (out) {
            var s = out.listen || {}, where = out.doc ? sheetLink(BASE + "/d/" + out.doc, "their combined document") : "their combined document";
            status.innerHTML = "";
            if (s.state === "done" && s.overview) {
              status.appendChild(h("p", { role: "status" }, ["One review of all " + n + " already exists (" + s.minutes + " min). ", sheetLink(BASE + "/d/" + s.overview, "▶ Play it", "btn primary")]));
            } else {
              status.appendChild(h("p", { role: "status" }, [(s.state === "waiting" ? "One " + (s.minutes || minutes) + " minute review of all " + n + " is waiting, and will be made once listening works again. It will be on " : "Preparing one " + (s.minutes || minutes) + " minute review of all " + n + ". It takes about 2 minutes, and you can leave. It will be on "), where, out.doc ? (sc.group ? ", now in this group." : ".") : (sc.group ? ", which is made when the review starts and joins this group." : ", which is made when the review starts.")]));
            }
            start.hidden = true; modeSeg.hidden = true; lenSeg.hidden = true; cost.hidden = true;
          });
      } else {
        var queue = missing.slice(), asked = 0;
        done = (function next() {
          var m = queue.shift();
          if (!m) return Promise.resolve();
          return api("/docs/" + encodeURIComponent(m.id) + "/overview", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(lenSeg.body()) })
            .then(function (s) { m.listen = s; asked += 1; drawRows(); return next(); });
        })().then(function () {
          status.innerHTML = "";
          status.appendChild(h("p", { role: "status" }, [asked + (asked === 1 ? " review" : " reviews") + " asked for. " + (down ? "They wait, and are made once listening works again" : "Each takes about 2 minutes") + "; the documents show ▶ review when theirs is ready."]));
          missing = []; start.hidden = true; lenSeg.hidden = true; cost.hidden = true;
        });
      }
      done.catch(function (e) {
        status.innerHTML = "";
        status.appendChild(h("p", { class: "err", role: "alert" }, ["Could not ask for it: " + (e.message || e)]));
        drawRows();
      }).then(function () { pending(start, false); });
    }
    wrap.appendChild(modeSeg); wrap.appendChild(lenSeg); wrap.appendChild(cost); wrap.appendChild(h("div", { class: "toolbar" }, [start])); wrap.appendChild(status); wrap.appendChild(rows);
    draw(); drawRows();
    return wrap;
  }

  /* -------- a spoken review of one document (annals.overview) ------------------- */
  /* The options of a review, the same in both sheets: a length (the buttons' 3, 5, 7, or any
     whole number in the server's range) and, on demand, instructions in the reader's own words.
     Both go to the overview maker as they are (#174). o.onChange() runs on every change;
     .minutes() and .instructions() read them. Defaults: the given length, no instructions. */
  function reviewOptions(choices, limits, minutes, instructions, onChange) {
    var lim = limits || { min_minutes: choices[0].minutes, max_minutes: choices[choices.length - 1].minutes, characters_per_minute: choices[0].characters / choices[0].minutes, max_instructions: 1000 };
    var picked = minutes, wrap = h("div", { class: "review-options" });
    var own = h("input", { type: "number", inputmode: "numeric", min: String(lim.min_minutes), max: String(lim.max_minutes), step: "1", value: String(picked), "aria-label": "Length in minutes (" + lim.min_minutes + " to " + lim.max_minutes + ")" });
    var seg = h("div", { class: "seg", role: "group", "aria-label": "Length" }, choices.map(function (c) {
      return h("button", { class: "btn", type: "button", "data-value": String(c.minutes), onclick: function () { pick(c.minutes); own.value = String(c.minutes); } }, [c.minutes + " min"]);
    }));
    function mark() { [].forEach.call(seg.children, function (b) { b.setAttribute("aria-pressed", String(+b.getAttribute("data-value") === picked)); }); }
    function pick(v) { picked = v; mark(); onChange(); }
    own.addEventListener("input", function () {
      var v = Math.round(+own.value);
      if (own.value !== "" && v >= lim.min_minutes && v <= lim.max_minutes) pick(v); else onChange();
    });
    var text = h("textarea", { rows: "3", maxlength: String(lim.max_instructions), placeholder: "e.g. focus on the costs; for someone new to this; skip the history", "aria-label": "Instructions for this review" }, [instructions || ""]);
    text.addEventListener("input", onChange);
    var box = h("label", { class: "review-instructions", hidden: !instructions }, [h("span", { class: "muted" }, ["Instructions (optional): what to focus on, the tone, what to skip, who it is for"]), text]);
    var reveal = h("button", { class: "btn linkish", type: "button", hidden: !!instructions, onclick: function () { box.hidden = false; reveal.hidden = true; text.focus(); } }, ["+ Add instructions"]);
    mark();
    wrap.appendChild(h("div", { class: "review-length" }, [seg, h("span", { class: "muted" }, ["or"]), own, h("span", { class: "muted" }, ["min"])]));
    wrap.appendChild(reveal); wrap.appendChild(box);
    wrap.minutes = function () { return picked; };
    wrap.instructions = function () { return text.value.trim(); };
    wrap.valid = function () { var v = +own.value; return own.value !== "" && v === Math.round(v) && v >= lim.min_minutes && v <= lim.max_minutes; };
    wrap.characters = function () { return picked * lim.characters_per_minute; };
    wrap.body = function (extra) { var b = Object.assign({ minutes: picked }, extra || {}); var t = wrap.instructions(); if (t) b.instructions = t; return b; };
    return wrap;
  }
  function optionsSaid(s) { return s.minutes + " minute" + (s.instructions ? " review (" + s.instructions + ")" : " review"); }
  var LISTEN_POLL_MS = 5000, LISTEN_MAX_MISSES = 5, LISTEN_WAITING_POLL_MS = 60000;
  /* When the overview maker cannot work until someone acts (overview.maker_down): what is
     wrong and what to do, in one line, so nobody presses a Try again that cannot work. */
  function issueLabel(url) {
    var m = /^https:\/\/github\.com\/[^/]+\/([^/]+)\/(?:issues|pull)\/(\d+)/.exec(url);
    return m ? m[1] + "#" + m[2] : url;
  }
  function downNote(d) {
    var parts = ["Listening is off" + (d.since ? " since " + when(d.since) : "") + ": " + String(d.reason).replace(/[.\s]+$/, "") + ". "];
    if (d.link && /^https?:\/\//.test(d.link)) parts.push("What to do: ", h("a", { href: d.link, target: "_blank", rel: "noopener" }, [issueLabel(d.link)]), ". ");
    parts.push("What you ask for waits, and is made once it works again.");
    return h("p", { class: "down", role: "status" }, parts);
  }
  function listenPanel(m, first) {
    var wrap = h("section", { class: "listen-panel", "aria-label": "Spoken review" });
    var url = "/docs/" + encodeURIComponent(m.id) + "/overview";
    var misses = 0;
    function show(s, note, another) {
      m.listen = s;  /* so reopening the panel shows this, not what the page loaded with */
      wrap.innerHTML = "";
      wrap.setAttribute("aria-busy", String(s.state === "queued" || s.state === "running"));
      /* the review made before this request is kept: playable while the new one is not there */
      if (s.previous) wrap.appendChild(h("p", null, [sheetLink(BASE + "/d/" + s.previous, "▶ Play the earlier review")]));
      if (s.state === "queued" || s.state === "running") {
        wrap.appendChild(h("p", { role: "status" }, ["Preparing your " + optionsSaid(s) + ". This takes about 2 minutes, and you can leave this page."]));
        if (s.ignored) wrap.appendChild(h("p", { class: "muted" }, ["One is being made already, so the " + optionsSaid(s.ignored) + " you asked for was not taken. Ask again once this one is ready."]));
        setTimeout(function () {
          if (!wrap.isConnected) return;
          api(url).then(function (next) { misses = 0; show(next); }).catch(function (e) {
            misses += 1;
            if (misses < LISTEN_MAX_MISSES) return show(s, "Could not check on it. Trying again.");
            wrap.setAttribute("aria-busy", "false");
            wrap.innerHTML = "";
            wrap.appendChild(h("p", { class: "err", role: "alert" }, ["Stopped checking on it: " + (e.message || e) + ". Reload this page to look again."]));
          });
        }, LISTEN_POLL_MS);
        if (note) wrap.appendChild(h("p", { class: "muted" }, [note]));
        return;
      }
      if (s.state === "done") wrap.appendChild(h("p", null, [sheetLink(BASE + "/d/" + s.overview, "▶ Play the review", "btn primary"), " " + optionsSaid(s) + ".", s.stale ? " This document has changed since it was made." : ""]));
      if (s.state === "done" && !s.stale && !note && !another) {  /* current: another one is a choice, behind one press */
        wrap.appendChild(h("button", { class: "btn linkish", type: "button", onclick: function () { show(s, null, true); } }, ["Make another, with another length or instructions"]));
        return;
      }
      if (s.down) wrap.appendChild(downNote(s.down));
      if (s.state === "waiting") {  /* already asked for: nothing to press until it works */
        wrap.appendChild(h("p", { class: "muted" }, ["Your " + optionsSaid(s) + " is waiting, and will be made " + (s.down ? "once listening works again." : "as soon as it can be.")]));
        setTimeout(function () { if (wrap.isConnected) api(url).then(show).catch(function () {}); }, LISTEN_WAITING_POLL_MS);
        return;
      }
      if (s.state === "failed") wrap.appendChild(h("p", { class: "err", role: "alert" }, ["That did not work: " + (s.error || "no reason given")]));
      if (note) wrap.appendChild(h("p", { class: "err", role: "alert" }, [note]));
      var cost = h("p", { class: "muted" });
      var start;
      function unchanged() {  /* a current review with these very options: asking again makes nothing */
        return s.state === "done" && !s.stale && opts.minutes() === s.minutes && opts.instructions() === (s.instructions || "");
      }
      function drawCost() {
        cost.textContent = !opts.valid() ? "Pick a whole number of minutes" + (s.limits ? " from " + s.limits.min_minutes + " to " + s.limits.max_minutes : "") + "."
          : unchanged() ? "This review exists already: change the length or the instructions to make another."
          : "About " + opts.characters().toLocaleString() + " characters of voice, plus one Claude call. Your voice service bills by the character." + (s.state === "done" ? " The review you have stays; the new one is added beside it." : "");
        if (start) start.disabled = !opts.valid() || unchanged();
      }
      var opts = reviewOptions(s.choices, s.limits, s.minutes, s.instructions, drawCost);
      start = h("button", { class: "btn" + (s.state === "done" ? "" : " primary"), type: "button", onclick: function () {
        if (isPending(start) || !opts.valid() || unchanged()) return;
        pending(start, true); start.textContent = "Asking…";
        api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(opts.body()) })
          .then(function (next) { show(next); })
          .catch(function (e) { show(s, "Could not ask for it: " + (e.message || e)); });
      } }, [s.down ? "Make it once listening works" : s.state === "done" ? "Make a new one" : "Make it"]);
      drawCost();
      wrap.appendChild(opts); wrap.appendChild(cost); wrap.appendChild(start);
    }
    show(first);
    return wrap;
  }
  /* One file: the pick as Markdown (shown, to copy), PDF or a web page (made once, then saved
     or opened from memory, so a download is not a second job). The server says what it left
     out and why (X-Annals-Skipped); nothing is stored. */
  function combinePanel(url, first) {
    var wrap = h("section", { class: "combine-panel", "aria-label": "One file" });
    var body = h("div", { "aria-live": "polite" });
    var token = 0, blobUrl = null;
    wrap.appendChild(segmented(COMBINE_FORMATS.map(function (f) { return [f[0], f[1]]; }), first, show, "Which kind of file"));
    wrap.appendChild(body);
    function withFormat(f) { return url + (url.indexOf("?") < 0 ? "?" : "&") + "format=" + f; }
    function label(f) { return COMBINE_FORMATS.filter(function (x) { return x[0] === f; })[0][1]; }
    function skippedNote(r) {
      var raw = r.headers.get("X-Annals-Skipped");
      if (!raw) return null;
      var info; try { info = JSON.parse(decodeURIComponent(raw)); } catch (e) { return null; }
      var shown = (info.listed || []).slice(0, 5), more = info.n - shown.length;
      return h("details", { class: "muted", open: "" }, [h("summary", null, [info.n + (info.n === 1 ? " file" : " files") + " left out"]),
        h("ul", null, shown.map(function (x) { return h("li", null, [x.label + ": " + x.reason]); }).concat(more > 0 ? [h("li", null, ["and " + more + " more"])] : []))]);
    }
    function show(f) {
      var mine = ++token;
      if (blobUrl) { URL.revokeObjectURL(blobUrl); blobUrl = null; }
      body.innerHTML = ""; body.setAttribute("aria-busy", "true");
      var status = h("p", { class: "muted" }, [f === "pdf" ? "Making the PDF…" : "Combining the files…"]);
      body.appendChild(status);
      function fail(e) {
        if (mine !== token || e.message === "login") return;
        body.removeAttribute("aria-busy");
        status.className = "err"; status.textContent = "Could not combine them: " + (e.message || e);
      }
      fetch(withFormat(f), { credentials: "same-origin" }).then(function (r) {
        if (r.status === 401) { if (SHARE) location.reload(); else toLogin(); throw new Error("login"); }
        if (!r.ok) return r.json().catch(function () { return {}; }).then(function (b) { throw new Error(b.detail || r.statusText); });
        var n = +(r.headers.get("X-Annals-Sections") || 0);
        var name = ((r.headers.get("Content-Disposition") || "").match(/filename="([^"]+)"/) || [])[1] || "combined." + f;
        return (f === "md" ? r.text() : r.blob()).then(function (data) {
          if (mine !== token) return;
          body.removeAttribute("aria-busy");
          var bytes = f === "md" ? new Blob([data]).size : data.size;
          status.textContent = n + (n === 1 ? " file, " : " files, ") + size(bytes) + (f === "pdf" ? ", with a bookmark for each file" : ", with a table of contents") + ". Made just now, not saved anywhere.";
          var left = skippedNote(r);
          if (left) body.appendChild(left);
          if (f === "md") draw(data, name); else drawFile(f, data, name);
        });
      }).catch(fail);
    }
    function draw(text, name) {
      var raw = h("textarea", { class: "combine-text", readonly: "", rows: "10", spellcheck: "false", "aria-label": "The combined Markdown" }, [text]);
      body.appendChild(h("div", { class: "toolbar combine-actions" }, [
        copyButton(text, { label: "Copy Markdown", primary: true, field: raw, copied: "Markdown copied" }),
        h("a", { class: "btn", href: downloadUrl(withFormat("md")), download: name }, [icon("download"), h("span", { class: "lbl" }, ["Download .md"])]),
        h("a", { class: "btn", href: withFormat("md"), target: "_blank", rel: "noopener" }, [icon("open"), h("span", { class: "lbl" }, ["Open as text"])])
      ]));
      body.appendChild(raw);
    }
    function drawFile(f, blob, name) {
      blobUrl = URL.createObjectURL(blob);
      body.appendChild(h("div", { class: "toolbar combine-actions" }, [
        h("a", { class: "btn primary", href: blobUrl, download: name }, [icon("download"), h("span", { class: "lbl" }, ["Download " + (f === "pdf" ? "PDF" : ".html")])]),
        /* a web page opens from the server, whose headers sandbox it; a blob url would not */
        h("a", { class: "btn", href: f === "html" ? withFormat("html") : blobUrl, target: "_blank", rel: "noopener" }, [icon("open"), h("span", { class: "lbl" }, ["Open " + label(f).toLowerCase()])])
      ]));
    }
    show(first);
    return wrap;
  }

  /* -------- share links: the owner's list, and the recipient's root ------------------ */
  function pending(btn, on) {
    btn.setAttribute("aria-busy", String(on));
    if (on) btn.setAttribute("aria-disabled", "true"); else btn.removeAttribute("aria-disabled");
  }
  function isPending(btn) { return btn.getAttribute("aria-busy") === "true"; }
  /* A share is made by the owner's API (POST /shares) and served by annals.share_api;
     the dialog only chooses what goes in it. Defaults are the safe ones: every file the
     page shows, a link that ends in 7 days, no password unless one is typed. */
  var PW_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789";
  function newPassword(n) {
    var a = new Uint32Array(n || 12), out = "";
    window.crypto.getRandomValues(a);
    a.forEach(function (x, i) { out += (i && i % 4 === 0 ? "-" : "") + PW_ALPHABET[x % PW_ALPHABET.length]; });
    return out;
  }
  /* A moment to come, as a date: "Oct 30, 14:00" (when() reads the past). */
  function until(iso) {
    var d = new Date(iso), now = new Date();
    return d.toLocaleDateString([], { month: "short", day: "numeric", year: d.getFullYear() !== now.getFullYear() ? "numeric" : undefined }) +
      ", " + d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }
  function absUrl(u) { return u ? new URL(u, location.href).href : null; }
  /* the link a share's readers are given: its feedback link when it collects feedback */
  function handOver(s) { return absUrl((s.links && s.links.feedback) || s.url); }
  function shareSummary(s) {
    var bits = [s.expires ? "expires " + until(s.expires) : "never expires"];
    if (s.protected) bits.push("password");
    if (s.feedback) bits.push((s.feedback.discuss ? "comments, shared" : "comments") + (typeof s.comments === "number" ? ": " + s.comments : ""));
    var n = 0; Object.keys(s.docs || {}).forEach(function (d) { n += (s.docs[d] || []).length; });
    if (n) bits.push(n + (n === 1 ? " file" : " files"));
    if (s.revoked) bits = ["revoked " + when(s.revoked)];
    else if (s.active === false) bits = ["expired " + until(s.expires)];
    else if (s.closed) bits = ["closed: private now, or made from a page in the bin, or the tags cannot be read"];
    return bits.join(" · ");
  }
  function shareRow(s, onChange) {
    var live = !s.revoked && s.active !== false;
    return h("li", { class: "share-row" + (live ? "" : " dead") }, [
      h("div", { class: "grow" }, [h("div", null, [s.title || s.token]), h("div", { class: "meta" }, [ageEl(s.created), h("span", null, [shareSummary(s)])])]),
      live && s.url ? copyField(handOver(s), { name: "Link to " + (s.title || "this share"), copyName: "Copy the link to " + (s.title || "this share"), copied: "Link copied", cls: "row-link" }) : null,
      live ? h("button", { class: "btn danger", onclick: function (e) {
        confirmSheet({ title: "Turn off link", scope: s.title || s.token, returnTo: e.currentTarget, danger: true,
          message: "Whoever has this link loses access at once. This cannot be undone: a new link would have a new address.",
          label: "Turn off link",
          run: function () { return api("/shares/" + encodeURIComponent(s.token), { method: "DELETE" }).then(function () { toast("Link turned off"); onChange(); }); } });
      } }, ["Revoke"]) : null
    ]);
  }
  /* The live links made for `ref`, each revocable; `fold` (a <details>) is hidden while
     there are none and counts them when there are. */
  function existingShares(ref, box, fold) {
    function draw() {
      api("/shares?ref=" + encodeURIComponent(ref)).then(function (b) {
        box.innerHTML = "";
        if (fold) { fold.hidden = !b.shares.length; var sum = fold.querySelector("summary"); sum.textContent = sum.textContent.replace(/ \(\d+\)$/, "") + " (" + b.shares.length + ")"; }
        if (!b.shares.length) return;
        box.appendChild(h("ul", { class: "share-list" }, b.shares.map(function (s) { return shareRow(s, draw); })));
      }).catch(function () { box.innerHTML = ""; if (fold) fold.hidden = true; });
    }
    draw();
    return draw;
  }
  function checkRow(label, checked, opts) {
    opts = opts || {};
    var box = h("input", { type: "checkbox", checked: checked ? "" : null, disabled: opts.disabled ? "" : null, value: opts.value });
    return { input: box, el: h("label", { class: "check" }, [box, " "].concat(label)) };
  }
  function sharesView() {
    var all = new URLSearchParams(location.search).get("all") === "1";
    page("Shares", mainNav("shares"), [h("p", { class: "muted" }, ["Loading…"])]);
    api("/shares" + (all ? "?all=1" : "")).then(function (b) {
      var list = b.shares || [];
      page("Shares", mainNav("shares"), [
        h("div", { class: "doc-head" }, [h("h2", null, ["Shares you made"]), h("p", { class: "muted" }, ["Public links to a document or to some of a group's documents. To make another, open it and press Share."])]),
        b.linkable ? null : h("div", { class: "notice" }, ["This server has no public share address (ANNALS_SHARE_BASE_URL): these links cannot be opened yet."]),
        h("div", { class: "toolbar" }, [link(BASE + "/shares" + (all ? "" : "?all=1"), all ? "Only live links" : "Show revoked and expired too", "btn")]),
        list.length ? h("ul", { class: "share-list" }, list.map(function (s) {
          var row = shareRow(s, sharesView);
          var href = BASE + (s.root.kind === "group" ? "/g/" : "/d/") + s.root.id;
          row.firstChild.firstChild.replaceWith(h("div", null, [link(href, s.title || s.root.id)]));
          return row;
        })) : h("div", { class: "empty" }, [all ? "No shares yet." : "No live shares. Press Share on a document or a group to make one."])
      ]);
    }).catch(function (e) { page("Shares", mainNav("shares"), [h("div", { class: "empty" }, [String(e.message || e)])]); });
  }

  /* The recipient: one line saying what this is, and the share's documents. */
  function shareNotice() {
    return h("div", { class: "notice share-notice" }, ["Shared with you" + (SHARE.expires ? " · this link works until " + until(SHARE.expires) : "")]);
  }
  function shareRootView() {
    page(NAME, [], [h("p", { class: "muted" }, ["Loading…"])]);
    api("/share").then(function (s) {
      page(s.title, [], [shareNotice(),
        h("div", { class: "doc-head" }, [h("h2", null, [s.title]), h("div", { class: "meta" }, [h("span", { class: "kind group" }, ["shared"]), h("span", null, [s.docs.length + (s.docs.length === 1 ? " document" : " documents")])])]),
        (function () { var r = resultActions(function () { return { kind: "shared", items: s.docs, total: s.docs.length }; }); return r.length ? actionBar({ results: r }) : null; })(),
        h("div", { class: "list" }, s.docs.length ? s.docs.map(inlineItem) : [h("div", { class: "empty" }, ["Nothing here any more."])])
      ]);
    }).catch(function (e) { page(NAME, [], [h("div", { class: "empty" }, [String(e.message || e)])]); });
  }

  /* -------- answers: a published page sends its result back ------------------------- */
  /* The page is in a sandboxed frame with no login, so it asks this one: {annals: "answer",
     id, about, text} from the frame on screen is kept with the document (annals.answers),
     and the frame is told {annals: "answer-kept", id, ok}. A toast says that it happened,
     since it is kept under the reader's login. A share and a room keep none. One at a time
     and so many per view: a page's script may not write without end. */
  var ANSWER = { toastMs: 4000, textMax: 20000, perView: 20 };   /* textMax: annals.answers.MAX_TEXT_LEN */
  window.addEventListener("message", function (e) {
    var m = e.data;
    if (!m || m.annals !== "answer" || !e.source || SHARE || READER) return;
    var frames = document.querySelectorAll("iframe.frame"), from = null;
    for (var i = 0; i < frames.length; i++) if (frames[i].contentWindow === e.source) from = frames[i];
    var to = from && from.answers;
    if (!to) return;
    function reply(ok, why) { try { e.source.postMessage({ annals: "answer-kept", id: m.id, ok: ok, error: why }, "*"); } catch (_) { /* the frame is gone */ } }
    if (!ANSWERS) return reply(false, "answers are not kept here");
    if (typeof m.text !== "string" || m.text.length > ANSWER.textMax) return reply(false, "an answer is a text of at most " + ANSWER.textMax + " characters");
    if (to.busy) return reply(false, "one answer at a time");
    if (to.sent >= ANSWER.perView) return reply(false, "too many answers from one page");
    to.busy = true; to.sent++;
    /* not api(): a page's script must not be able to send this one to the login page */
    fetch(API + "/docs/" + encodeURIComponent(to.doc) + "/answers", {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: m.id, about: m.about, text: m.text, version: to.version })
    }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (b) { if (!r.ok || !b.id) throw new Error(typeof b.detail === "string" ? b.detail : "not kept"); }); })
      .then(function () { to.busy = false; reply(true); if (!to.said) { to.said = true; toast("This page sent its answer; it is kept with the document", ANSWER.toastMs); } })
      .catch(function (err) { to.busy = false; reply(false, String(err.message || err)); });
  });

  /* -------- audio: every spoken overview, and what you have heard of each ----------- */
  /* annals.listening keeps, per reader and document, the seconds heard (a union of spans,
     so a replay counts once), the listens to the end, where playback stopped and the
     reader's own "done" mark, on the server, so it follows them to every device. The page
     sends what was played: a framed overview tells it through annals.media's relay
     (postMessage from the frame), a plain audio file through its own element. */
  var LISTEN = {
    flushEveryS: 15,   /* send once this many new seconds were heard */
    resumeMinS: 5      /* a stop earlier than this is not worth picking up from */
  };
  var STATUS_LABEL = { not_started: "Not started", started: "In progress", done: "Done" };
  var MARK_AT_ONCE = 6;   /* Mark done on a pick: this many requests at a time */
  var listener = null;   /* the tracker of the document on screen, or null */

  function clock(s) { s = Math.max(0, Math.round(s || 0)); var m = Math.floor(s / 60), r = s % 60; return m + ":" + (r < 10 ? "0" : "") + r; }
  function listeningUrl(id) { return API + "/listening/" + encodeURIComponent(id); }
  /* The listening API without the page's login redirect: progress is never worth leaving
     the audio for. Resolves to null when the host keeps no progress (404). */
  function listeningCall(id, opts) {
    return fetch(listeningUrl(id), Object.assign({ credentials: "same-origin" }, opts || {})).then(function (r) {
      if (r.status === 404 && !(opts && opts.method)) return null;
      if (!r.ok) throw new Error(r.statusText || "not saved");
      return r.json();
    });
  }
  function rangesOf(tr) { var out = []; for (var i = 0; tr && i < tr.length; i++) out.push([tr.start(i), tr.end(i)]); return out; }
  function total(spans) { return spans.reduce(function (n, s) { return n + Math.max(0, s[1] - s[0]); }, 0); }
  /* One document's player, reported as samples {why, t, d, playing, ended, played} (seconds;
     played: what the element itself says it played), sent to the server every so often.
     Whatever was played is sent whole each time: the server keeps the union, so a resend or
     a retry adds nothing twice, and nothing heard while events were held back is lost. */
  function listenTracker(docId, onSaved) {
    var played = [], sentS = 0, duration = null, position = null, moved = false, ends = [], stopped = false, everPlayed = false;
    var busy = false, again = false;   /* one report in flight at a time, so the last one drawn is the last one sent */
    function playId() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 8); }
    var play = playId();
    function sample(s) {
      if (stopped || typeof s.t !== "number" || !isFinite(s.t)) return;
      if (typeof s.d === "number" && isFinite(s.d) && s.d > 0) duration = s.d;
      if (Array.isArray(s.played)) played = s.played.filter(function (r) { return Array.isArray(r) && r.length === 2 && isFinite(r[0]) && isFinite(r[1]); });
      if (s.playing || total(played) > 0) everPlayed = true;
      /* where it stopped is only worth saving once something played or was sought: a page
         that only loaded its audio (at 0:00) must not wipe the place another device left */
      if (total(played) > sentS || (s.why === "seeked" && everPlayed)) { position = s.t; moved = true; }
      if (s.why === "ended") { ends.push(play); play = playId(); flush(); }
      else if (s.why === "pause" || total(played) - sentS >= LISTEN.flushEveryS) flush();
    }
    function flush(leaving) {
      if (!moved && !ends.length) return Promise.resolve();
      if (busy && !leaving) { again = true; return Promise.resolve(); }   /* sent when the current one is back; each report carries the whole played range */
      busy = true;
      var body = { spans: played.slice(0, 500), duration: duration };
      if (moved) body.position = position;
      var end = ends[0], heard = total(played);
      if (end) body.ended = end;
      moved = false;
      return listeningCall(docId, { method: "POST", keepalive: !!leaving, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
        .then(function (rec) {
          sentS = Math.max(sentS, heard);
          if (end && ends[0] === end) ends.shift();
          if (rec && onSaved && !stopped) onSaved(rec);
          return ends.length > 0;   /* another play ended meanwhile */
        }, function () { if (body.position !== undefined) moved = true; return false; })  /* sent again next time */
        .catch(function () { return false; })
        .then(function (more) {
          busy = false;
          if (more || again) { again = false; flush(leaving); }
        });
    }
    return {
      sample: sample, flush: flush, frame: null,
      hasPlayed: function () { return everPlayed; },
      discard: function () { stopped = true; moved = false; ends = []; },
      stop: function () { if (!stopped) { flush(true); stopped = true; } }
    };
  }
  function stopListening() { if (listener) { listener.stop(); listener = null; } }
  window.addEventListener("message", function (e) {
    var m = e.data;
    if (!listener || !listener.frame || !m || m.annals !== "media" || e.source !== listener.frame.contentWindow) return;
    listener.sample(m);
  });
  document.addEventListener("visibilitychange", function () { if (document.visibilityState === "hidden" && listener) listener.flush(true); });
  window.addEventListener("pagehide", function () { if (listener) listener.flush(true); });

  function progressBar(pct, label) {
    return h("div", { class: "heard", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(pct), "aria-label": label || "Heard" },
      [h("div", { class: "heard-fill", style: "width:" + pct + "%" })]);
  }
  function heardWords(L) {
    var parts = [STATUS_LABEL[L.status] || L.status];
    if (L.percent) parts.push(L.percent + "% heard");
    if (L.listens) parts.push(L.listens === 1 ? "heard to the end once" : "heard to the end " + L.listens + " times");
    if (L.status === "started" && L.position >= LISTEN.resumeMinS) parts.push("stopped at " + clock(L.position) + (L.duration ? " of " + clock(L.duration) : ""));
    else if (L.duration) parts.push(clock(L.duration) + " long");
    return parts.join(" · ");
  }
  /* "Done" from the page: the reader's own mark, set or cleared, saved at once. */
  function markButton(id, L, onSaved) {
    var done = L.status === "done";
    var btn = h("button", { class: "btn mark", "aria-pressed": String(done), title: done ? "Mark as not heard yet" : "Mark as heard",
      onclick: function () {
        if (isPending(btn)) return;
        pending(btn, true);
        listeningCall(id, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ done: !done }) })
          .then(function (rec) { toast(rec.status === "done" ? "Marked as heard" : "Marked as not heard yet"); onSaved(rec); })
          .catch(function (e) { pending(btn, false); toast("Not saved: " + (e.message || e), 4000); });
      } }, [done ? "✓ Done" : "Mark done"]);
    return btn;
  }

  /* On a document that plays audio: what you have heard of it, the mark, and Start over.
     Playback picks up where it stopped, on any device, unless it has already started here. */
  function listeningPanel(m, body) {
    var frame = body.querySelector("iframe.frame"), el = frame ? null : body.querySelector("audio, video");
    if (!frame && !el) return null;
    var wrap = h("section", { class: "listening", "aria-label": "What you have heard", hidden: "" });
    var t = listenTracker(m.id, function (rec) { draw(rec, false); });
    t.frame = frame;
    var frameReady = !frame, whenReady = null;
    /* the frame's relay hears a "start at" only once the frame has loaded (it cannot be
       asked: a sandboxed frame's document is never readable from here) */
    if (frame) frame.addEventListener("load", function () { frameReady = true; if (whenReady) whenReady(); }, { once: true });
    if (el) ["play", "pause", "seeking", "seeked", "ended", "timeupdate", "loadedmetadata"].forEach(function (name) {
      el.addEventListener(name, function () { t.sample({ why: name, t: el.currentTime, d: el.duration, playing: !el.paused && !el.ended, ended: el.ended, played: rangesOf(el.played) }); });
    });
    /* this page's tracker from now on, once the page holding the panel is on screen (page()
       stops the previous one); a panel left behind by a quick move on never takes over */
    Promise.resolve().then(function () { if (wrap.isConnected) { stopListening(); listener = t; } });
    function seek(at) {
      if (frame) { try { frame.contentWindow.postMessage({ annals: "media-cmd", seek: at }, "*"); } catch (e) { /* frame gone */ } }
      else if (el) el.currentTime = at;   /* held until the audio has data or plays (media-seek.js) */
    }
    function draw(L, arriving) {
      wrap.innerHTML = ""; wrap.hidden = false;
      wrap.appendChild(progressBar(L.percent));
      var resume = arriving && !t.hasPlayed() && L.status === "started" && L.position >= LISTEN.resumeMinS && (!L.duration || L.position < L.duration - LISTEN.resumeMinS);
      wrap.appendChild(h("div", { class: "listening-row" }, [
        h("p", { class: "meta grow", role: "status" }, [heardWords(L)]),
        resume ? h("button", { class: "btn", title: "Play from the beginning instead", onclick: function (e) { seek(0); e.currentTarget.remove(); toast("Starts from the beginning"); } }, ["Start over"]) : null,
        markButton(m.id, L, function (rec) { draw(rec, false); }),
        L.percent || L.listens || L.status !== "not_started" ? h("button", { class: "btn link", title: "Forget what you heard of this", onclick: function (e) {
          var b = e.currentTarget; if (isPending(b)) return; pending(b, true);
          /* the player still holds what it played; reload it, so nothing heard before is sent again */
          t.discard();
          listeningCall(m.id, { method: "DELETE" }).then(function () { toast("Progress cleared"); route(); }).catch(function (er) { pending(b, false); toast("Not cleared: " + (er.message || er), 4000); });
        } }, ["Reset"]) : null
      ]));
      if (resume) seek(L.position);
    }
    listeningCall(m.id).then(function (L) {
      if (!L || !wrap.isConnected) return;
      if (frameReady) draw(L, true); else whenReady = function () { draw(L, true); };
    }).catch(function () { /* progress unavailable: the audio still plays */ });
    return wrap;
  }

  /* -------- saved views: @zodal/ui's view-state store, vendored ------------------------ */
  /* A list's saved views (a name for a search and a filter, beside the system views) live in
     one section of the reader's settings (/prefs), so they follow the reader to every device.
     The store is @zodal/ui's createViewStateStore (vendor/zodal-view-state.min.js, rebuilt by
     misc/vendor/build.sh), over a provider that keeps only the saved views: the search and
     filter on screen are the page's address (the URL), so writing them on every change would
     keep nothing a reload does not already have.
     Every change reads the server's list first and is made on a store hydrated from it, then
     written whole: so a tab left open since yesterday adds to what another device saved
     instead of writing its old list over it, and a write the server refuses rejects (and the
     list drawn is the server's again). `fields(z)` is the list's schema (the columns a view
     filters on). Resolves to {list(), change(fn)}: fn(store) makes the change on the store
     (it may throw: nothing is written then); change resolves once the server has it. Rejects
     when the script cannot load (the list then simply has no saved views). */
  function savedViewStore(section, fields) {
    return viewStateLib().then(function (Z) {
      var collection = Z.defineCollection(Z.z.object(fields(Z.z)));
      /* only what a saved view needs: the section has a size cap (annals.prefs) */
      function slim(v) { return { id: v.id, name: v.name, globalFilter: v.globalFilter || "", columnFilters: v.columnFilters || [] }; }
      /* this section only: the page's other settings keep their own copy (saveSetting) */
      function read() { return api("/prefs").then(function (all) { return ((all[section] || {}).savedViews) || []; }); }
      /* a store over `list` as the server has it; its writes go to the server, each only
         when the list changed, and written() waits for all of them */
      function over(list) {
        var sent = JSON.stringify(list.map(slim)), writes = [];
        function upsert(rec) {
          var views = (rec.savedViews || []).map(slim), json = JSON.stringify(views);
          if (json === sent) return Promise.resolve();
          sent = json;
          var w = (views.length
            ? api("/prefs/" + section, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ savedViews: views }) })
            : api("/prefs/" + section, { method: "DELETE" }));
          writes.push(w);
          return w;
        }
        var provider = {
          getOne: function (key) { return list.length ? Promise.resolve({ id: key, savedViews: list }) : Promise.reject(new Error("no saved views yet")); },
          upsert: upsert, create: upsert, update: function (key, rec) { return upsert(rec); }
        };
        var store = Z.createViewStateStore(collection, provider, { key: section, onError: function () { /* written() says */ } });
        return store.hydrate().then(function () { return { store: store, written: function () { return Promise.all(writes); } }; });
      }
      function friendly(e) {
        if (e.status === 422) return new Error("Too many saved views, or one with a very long search: delete one first");
        return new Error("The view was not saved: " + (e.message || e));
      }
      var current = null, queue = Promise.resolve();
      return read().then(over).then(function (first) {
        current = first.store;
        return {
          list: function () { return current.get().savedViews; },
          /* one change at a time, so two close together (an Undo while a rename saves) both land */
          change: function (fn) {
            var done = queue.then(function () {
              return read().then(over).then(function (f) {
                try { fn(f.store); } catch (e) {
                  /* the change no longer applies (the view was deleted on another device, or
                     its name taken there): draw the list as the server has it */
                  current = f.store;
                  if (e && e.said) throw e;   /* a refusal that says why itself */
                  throw new Error("That view was changed on another device: the list is as it is there now");
                }
                return f.written().then(function () { current = f.store; }, function (e) {
                  /* refused: draw the server's list again, not the one that was not kept */
                  return read().then(over).then(function (back) { current = back.store; }, function () {}).then(function () { throw friendly(e); });
                });
              });
            });
            queue = done.catch(function () {});
            return done;
          }
        };
      });
    });
  }

  /* BASE/audio: every spoken overview, searchable, filtered by what you have heard. The
     status buttons are the system views, a reader's saved views sit beside them, and Select
     picks overviews to act on together (as in the document list: picks kept across Back,
     a reload and a filter change). */
  function audioView() {
    var params = new URLSearchParams(location.search);
    var state = { q: params.get("q") || "", status: STATUS_LABEL[params.get("status")] ? params.get("status") : "" };
    var rows = null, tracked = true, failed = null, unmade = [], down = null, poll = null;
    var back = history.state || {}, canSelect = !READER;
    /* the picks: the list's Selection (pickModel), kept across Back, a reload and a filter
       change, as the document list keeps its own */
    var picks = pickModel({ persist: canSelect, onPage: function () { return onPage(); }, refresh: function () { load(); }, turnOff: function () { afterGroup(); } });
    var selecting = canSelect && picks.on(), shownRows = [];
    var picksOff = false;   /* the toolkit did not load: the list is drawn without its picks */
    var views = null;   /* the saved views (savedViewStore), once loaded (prefs kept on this server only) */
    var viewsEl = h("div", { class: "saved-views", role: "group", "aria-label": "Saved views", hidden: "" });
    var viewTools = h("div", { class: "view-tools" });
    var downEl = h("div", { "aria-live": "polite" });
    var seg = h("div", { class: "seg status-filter", role: "group", "aria-label": "Show" });
    var unmadeEl = h("section", { class: "unmade", "aria-label": "Asked for, not made yet", "aria-live": "polite" });
    var countEl = h("span", { class: "count" });
    var listEl = h("div", { class: "list audio-list", "aria-busy": "true" }, [h("p", { class: "muted" }, ["Loading…"])]);
    /* a draw once the toolkit is there: only while this list is still the page */
    var openedAt = routeSeq;
    function onPage() { return listEl.isConnected && openedAt === routeSeq; }
    function renderLater() { if (onPage()) render(); }
    function urlFor() {
      var u = new URLSearchParams();
      if (state.q) u.set("q", state.q);
      if (state.status) u.set("status", state.status);
      var qs = u.toString();
      return location.pathname + (qs ? "?" + qs : "");
    }
    function matches(r) {
      var hay = ((r.title || "") + " " + (r.tags || []).join(" ") + " " + (r.excerpt || "")).toLowerCase();
      return state.q.toLowerCase().split(/\s+/).filter(Boolean).every(function (w) { return hay.indexOf(w) >= 0; });
    }
    function render() {
      if ((selecting || picks.count()) && !picksOff && !picksReady(renderLater, function () { selecting = false; picksOff = true; syncSelectBtn(); }, onPage)) return;
      var focused = focusedIn();
      shownRows = [];
      dropGonePicks();
      renderList();
      renderViews();   /* after renderList: the saved views need the rows it drew from */
      /* only a control that went away (a view deleted) lost the focus: the nearest takes it */
      if (focused && !focused.within.contains(document.activeElement)) refocus(focused);
      if (bar) { bar.el.hidden = !selecting; bar.update(); }
    }
    /* the status buttons, the views and the view tools are kept and updated in place on every
       render (a press, a poll while an overview is made, a view saved), matched by their
       data-status, data-view or data-tool (#234): a keyboard or a screen reader resting on one
       stays on it and is not told it again; only one that went away hands the focus on. */
    function keyed(box, attr, items) {
      var had = {}, wanted = {};
      items.forEach(function (it) { wanted[it.key] = true; });
      /* the ones gone go first, so a deletion moves no other (moving one takes its focus) */
      [].slice.call(box.children).forEach(function (el) {
        if (el.hasAttribute(attr) && wanted[el.getAttribute(attr)]) had[el.getAttribute(attr)] = el;
        else el.remove();
      });
      items.forEach(function (it, i) {
        var el = had[it.key];
        if (el && el.tagName.toLowerCase() === (it.tag || "button")) delete had[it.key];
        else {
          var attrs = Object.assign({}, it.attrs);
          attrs[attr] = it.key;
          el = h(it.tag || "button", attrs, []);
        }
        if (el.textContent !== it.label) el.textContent = it.label;
        if (it.pressed !== undefined) el.setAttribute("aria-pressed", String(!!it.pressed));
        el.onclick = it.onclick || null;   /* the newest closure: the old one held old state */
        if (box.children[i] !== el) box.insertBefore(el, box.children[i] || null);
      });
      Object.keys(had).forEach(function (k) { had[k].remove(); });
      while (box.children.length > items.length) box.lastChild.remove();
    }
    function focusedIn() {
      var a = document.activeElement, where = [[seg, "data-status"], [viewsEl, "data-view"], [viewTools, "data-tool"]];
      for (var i = 0; a && i < where.length; i++) {
        if (where[i][0].contains(a) && a.hasAttribute(where[i][1])) return { within: where[i][0], attr: where[i][1], value: a.getAttribute(where[i][1]) };
      }
      return null;
    }
    /* a full listing is every overview there is: picks of ones since binned go */
    function dropGonePicks() { if (rows) picks.keepOnly(rows.map(function (r) { return r.id; })); }
    function renderList() {
      renderUnmade();
      listEl.innerHTML = "";
      listEl.setAttribute("aria-busy", String(rows === null && !failed));
      if (failed) { listEl.appendChild(h("p", { class: "err" }, [failed])); return; }
      if (rows === null) { listEl.appendChild(h("p", { class: "muted" }, ["Loading…"])); return; }
      var found = rows.filter(matches), counts = { "": found.length };
      found.forEach(function (r) { counts[r.listening.status] = (counts[r.listening.status] || 0) + 1; });
      seg.hidden = !tracked;
      keyed(seg, "data-status", [""].concat(Object.keys(STATUS_LABEL)).map(function (s) {
        return { key: s, attrs: { class: "btn" }, pressed: state.status === s,
          label: (s ? STATUS_LABEL[s] : "All") + " " + (counts[s] || 0),
          onclick: function () {
            if (state.status === s) return;
            state.status = s; history.pushState(history.state, "", urlFor()); render();
          } };
      }));
      var shown = found.filter(function (r) { return !state.status || r.listening.status === state.status; });
      countEl.textContent = shown.length + (shown.length === 1 ? " overview" : " overviews");
      shownRows = shown;
      if (!shown.length) { listEl.appendChild(emptyState()); return; }
      shown.forEach(function (r) { listEl.appendChild(selecting ? pickRow(r) : audioRow(r)); });
    }

    /* -- saved views: what is on screen is the search and the status (the URL); a saved view
       is pressed when it is exactly that (the search in any case, as it matches), so a change
       by hand simply leaves it */
    function statusOf(v) { var f = (v.columnFilters || []).filter(function (c) { return c.id === "status"; })[0]; return f && STATUS_LABEL[f.value] ? String(f.value) : ""; }
    function fieldsOf(q, status) { return { globalFilter: q, columnFilters: status ? [{ id: "status", value: status }] : [] }; }
    function isShown(v) { return (v.globalFilter || "").toLowerCase() === state.q.toLowerCase() && statusOf(v) === state.status; }
    function savedList() { return views ? views.list() : []; }
    function shownView() { return savedList().filter(isShown)[0] || null; }
    function showView(q, status, push) {
      state.q = q; state.status = STATUS_LABEL[status] ? status : "";
      search.value = state.q;
      if (push) history.pushState(history.state, "", urlFor()); else history.replaceState(history.state, "", urlFor());
      render();
    }
    function applyView(v) { showView(v.globalFilter || "", statusOf(v), true); }
    function refocus(f) {
      var all = f.within.querySelectorAll("button[" + f.attr + "]");   /* not the view's name, a span */
      var again = [].filter.call(all, function (b) { return b.getAttribute(f.attr) === f.value; })[0]
        || all[0] || seg.querySelector("[data-status]");   /* gone (a view deleted): the nearest control */
      if (again) again.focus({ preventScroll: true });   /* a poll must not scroll the reader back up */
    }
    /* the saved views, a wrapping row right under the status buttons (so none is ever out of
       sight), and what can be done to the one shown (or Save view) under them; while one is
       shown, the status it holds is outlined, not filled. Drawn once the list is there. */
    function renderViews() {
      var ready = rows !== null && !failed, list = ready ? savedList() : [], on = ready ? shownView() : null;
      seg.classList.toggle("view-on", !!on);
      viewsEl.hidden = !list.length;
      keyed(viewsEl, "data-view", list.map(function (v) {
        return { key: v.id, attrs: { class: "btn chip-btn", type: "button" }, pressed: v === on, label: v.name,
          onclick: function () { if (v !== on) applyView(v); } };
      }));
      var tools = [];
      if (views && ready && on) {
        tools = [
          { key: "name", tag: "span", attrs: { class: "muted" }, label: "“" + on.name + "”:" },
          { key: "rename", attrs: { class: "btn link", type: "button" }, label: "Rename", onclick: function (e) {
            var id = on.id;
            nameSheet("Rename the view", on.name, e.currentTarget, function (s, name) { s.renameSavedView(id, name); }, id);
          } },
          { key: "delete", attrs: { class: "btn link", type: "button" }, label: "Delete view", onclick: function () { deleteView(on); } }
        ];
      } else if (views && ready && state.q) {   /* a status alone is a system view already */
        tools = [{ key: "save", attrs: { class: "btn link", type: "button" }, label: "Save view", onclick: function (e) {
          var fields = fieldsOf(state.q, state.status);
          nameSheet("Save this view", state.q, e.currentTarget, function (s, name) { s.set(fields); s.saveView(name); s.leaveSavedView(); });
        } }];
      }
      keyed(viewTools, "data-tool", tools);
      viewTools.hidden = !tools.length;
    }
    /* two views that show the same: the search (in any case, as it matches) and the status */
    function sameFilters(a, b) {
      return (a.globalFilter || "").toLowerCase() === (b.globalFilter || "").toLowerCase() && statusOf(a) === statusOf(b);
    }
    function deleteView(v) {
      views.change(function (s) { s.deleteSavedView(v.id); }).then(function () {
        if (listEl.isConnected) render();
        offerUndo("Deleted the view “" + v.name + "”", function () {
          return views.change(function (s) {
            /* a view of that name saved meanwhile (here or on another device, where it may
               even get the deleted one's id back, ids being made from names) is not doubled */
            var list = s.get().savedViews, taken = list.some(function (x) { return x.id === v.id; });
            var named = list.filter(function (x) { return x.name.toLowerCase() === v.name.toLowerCase(); })[0];
            if (named && sameFilters(named, v)) {   /* the very view is back: nothing failed (#234) */
              throw Object.assign(new Error("“" + v.name + "” is already there"), { said: true, back: true });
            }
            if (named) {
              throw Object.assign(new Error("A view is called “" + v.name + "” again: the deleted one was not brought back"), { said: true });
            }
            s.set({ globalFilter: v.globalFilter || "", columnFilters: v.columnFilters || [] });
            s.saveView(v.name, taken ? {} : { id: v.id }); s.leaveSavedView();
          }).then(function () { if (listEl.isConnected) render(); }, function (e) {
            if (e && e.back) toast(e.message); else toast(String(e.message || e), ERROR_TOAST_MS);
            if (listEl.isConnected) render();
          });
        }, "remove-item");
      }, function (e) { toast(String(e.message || e), ERROR_TOAST_MS); if (listEl.isConnected) render(); });
    }
    /* a sheet asking for a name: `done(store, name)` makes the change (views.change), and the
       list is drawn again once the server has it; a refusal says why and keeps the sheet */
    function nameSheet(title, value, returnTo, done, ownId) {
      var input = h("input", { type: "text", maxlength: "60", autocomplete: "off", "aria-label": "Name of the view", value: value, class: "add-title", enterkeyhint: "done",
        oninput: function () { sayTaken(null); } });
      var taken = h("p", { class: "err", id: "view-name-taken", role: "alert", hidden: "" });
      /* two chips of one name could not be told apart: say so in the sheet, which stays */
      var said = 0;   /* the latest call: an older one's late write is dropped (#234) */
      function sayTaken(name) {
        var mine = ++said;
        taken.textContent = "";   /* emptied first, and written in a later task, so the same words are announced again */
        taken.hidden = !name;
        if (!name) { input.removeAttribute("aria-describedby"); return; }
        input.setAttribute("aria-describedby", taken.id);
        /* two frames on, so the emptied alert is likely to have reached the accessibility tree
           first (not checked with every screen reader: at worst the words are not said again) */
        requestAnimationFrame(function () { requestAnimationFrame(function () {
          if (mine === said && !taken.hidden) taken.textContent = "A view is already called “" + name + "”: choose another name";
        }); });
      }
      function clash(list, name) { return list.some(function (v) { return v.id !== ownId && v.name.toLowerCase() === name.toLowerCase(); }); }
      var save = h("button", { class: "btn primary", type: "submit" }, ["Save"]);
      var form = h("form", { class: "add-new", onsubmit: function (e) {
        e.preventDefault();
        var name = input.value.trim();
        if (!name) { input.focus(); return; }
        if (clash(savedList(), name)) { sayTaken(name); input.focus(); return; }   /* as this tab knows them */
        if (isPending(save)) return;
        pending(save, true);
        views.change(function (s) {
          if (clash(s.get().savedViews, name)) throw Object.assign(new Error(name), { said: true, taken: name });   /* saved meanwhile elsewhere */
          done(s, name);
        }).then(function () {
          closeSheet(); if (listEl.isConnected) render();
        }, function (err) {
          pending(save, false);
          if (err && err.taken) { sayTaken(err.taken); input.focus(); } else toast(String(err.message || err), ERROR_TOAST_MS);
          if (listEl.isConnected) render();
        });
      } }, [h("label", { class: "add-label" }, ["Name ", input]), save, taken]);
      taskSheet({ title: title, scope: "Audio", body: form, returnTo: returnTo });
      input.focus(); input.select();
    }

    /* -- picks */
    function audioScope() { var p = picks.rows(); return { kind: "list", items: p, total: p.length, listen: null, onDone: afterGroup }; }
    function shownIds() { return shownRows.map(function (r) { return r.id; }); }
    function unseenPicks() { var s = {}; shownRows.forEach(function (r) { s[r.id] = true; }); return picks.rows().filter(function (r) { return !s[r.id]; }).length; }
    function afterGroup() {
      selecting = false;
      if (!onPage()) { picks.offLeft(); return; }   /* left: the view on screen goes off (#246) */
      picks.setOn(false); syncSelectBtn(); render();
    }
    function afterRemove(ids) { if (!onPage()) { picks.dropLeft(ids); return; } picks.clear(); load(); }
    function reload() { if (onPage()) load(); }
    function tagsOf(m) { var r = (rows || []).filter(function (x) { return x.id === m.id; })[0]; return (r || m).tags || []; }
    function overviewsWord(n) { return n === 1 ? "1 overview" : n + " overviews"; }
    var lockBox = {};   /* one bulk action at a time on this list */
    /* Mark as heard (or not) for each pick: one PATCH each, as the row's own button does, a
       few at a time (each one rewrites the reader's listening file on the server), and one
       Undo that puts back each one's own mark before (set, cleared, or none), except on one
       whose mark changed since (compare-and-set: left as it is). acture's liftToSelection. */
    function markAction(done) {
      function byId() { var o = {}; (rows || []).forEach(function (r) { o[r.id] = r; }); return o; }
      function patch(id, value) {
        return listeningCall(id, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ done: value }) })
          .then(function (rec) { var r = byId()[id]; if (r) r.listening = rec; return rec; });
      }
      function action(Z) {
        return Z.liftToSelection({
          id: done ? "annals.audio.markHeard" : "annals.audio.markNotHeard", title: done ? "Mark done" : "Mark not done",
          reversal: "compensating", policyContext: { reversal: "compensating", cost: "low", takesAway: false },
          verb: function (n) { return (done ? "Mark " : "Clear the mark on ") + overviewsWord(n) + (done ? " as heard" : ""); },
          done: function (n) { return (done ? "Marked " : "Cleared the mark on ") + overviewsWord(n) + (done ? " as heard." : "."); },
          appliesTo: function (m) {
            var r = byId()[m.id];
            if (!r) return "not in the list";
            return (r.listening.status === "done") !== done || (done ? "heard already" : "not marked as heard");
          },
          runItem: function (m) {
            var before = byId()[m.id].listening.done;
            return patch(m.id, done).then(function (rec) {
              var set = rec.done;
              return function () {
                var now = byId()[m.id];
                if (now && now.listening.done !== set) return "conflict";
                return patch(m.id, before === undefined ? null : before).then(function () {});
              };
            });
          }
        }, { concurrency: MARK_AT_ONCE });
      }
      return { id: done ? "heard" : "unheard", section: "manage", icon: done ? "check" : "restore",
        offered: function () { return tracked; },   /* nothing is heard where listening is not kept */
        label: done ? "Mark done" : "Mark not done", bar: done ? "Done" : null, hint: done ? "Mark each as heard" : "Mark each as not heard yet: what you heard stays", run: function (returnTo) {
          if (!tracked) return toast("Listening progress is not kept here");
          return planPicks({
            action: action, noun: "overview", lockBox: lockBox, picks: picks, shown: shownIds,
            nothing: function () { return done ? "All of them are marked as heard already" : "None of them is marked as heard"; },
            after: function () { if (listEl.isConnected) render(); },
            offer: function (off, out) {
              var missed = out.failed.length;
              var undo = undoing(off);   /* one redraw once all are back, not one per overview */
              offerUndo(off.message + (missed ? " " + missed + " not saved." : ""), function () {
                return undo().then(function () { if (listEl.isConnected) render(); }, function (e) { if (listEl.isConnected) render(); throw e; });
              }, { reversal: "compensating", cost: "low", takesAway: false, count: off.count });
            },
            none: "Not saved: try again",
            ask: function (plan, go, back) {
              confirmSheet({ title: done ? "Mark done" : "Mark not done", scope: overviewsWord(plan.targets.length), returnTo: back,
                message: plan.confirm.question, label: plan.confirm.confirmLabel, run: go });
            }
          }, returnTo);
        } };
    }
    /* Share, One file and the rest need what a listing row lacks: fetched when pressed */
    function resolvePick(sc) {
      return Promise.all(sc.items.map(function (m) { return api("/docs/" + m.id); })).then(function (metas) {
        return { kind: "list", items: metas, total: metas.length, listen: null };
      });
    }
    /* Mark done is this tab's own action: on the bar, as the bin pins Restore */
    var bar = canSelect ? pickBar({
      scope: audioScope, resolve: resolvePick, results: ["share", "file"], allLabel: "Pick all shown overviews",
      pinned: [markAction(true)],
      actions: [markAction(false), originalsAction(audioScope), addToGroupAction(audioScope, { onDone: afterGroup })]
        .concat(bulkActions(audioScope, { picks: picks, shown: shownIds, lockBox: lockBox, noun: "overview", tagsOf: tagsOf, unseen: unseenPicks, onDone: reload, afterRemove: afterRemove })),
      onAll: function (on) { picks.set(shownRows, on); render(); },
      onClear: function () { picks.clear(); render(); },
      state: function () { return pickState(picks, shownRows, "overviews"); }
    }) : null;
    /* a Select tap waiting for the toolkit asks for this state; a second tap meanwhile
       asks for the other one, and the first is not carried out when the toolkit comes */
    var wanted = null;
    function setSelecting(on) {
      wanted = on;
      withPicks(on, function () {
        if (wanted !== on) return;
        wanted = null;
        selecting = on; picksOff = false; picks.setOn(on); syncSelectBtn(); render();
      }, onPage, function () { var mine = wanted === on; if (mine) wanted = null; return mine; });
    }
    var selectBtn = canSelect ? h("button", { class: "btn select-btn", type: "button", "aria-pressed": String(selecting), onclick: function () { setSelecting(!(wanted === null ? selecting : wanted)); } }, ["Select"]) : null;
    function syncSelectBtn() { if (selectBtn) selectBtn.setAttribute("aria-pressed", String(selecting)); }
    function pickRow(r) {
      var title = (r.title || r.id).replace(/^Listen:\s*/, "");
      return pickRowEl(picks, r, audioCard(r), title, function () { bar.update(); });
    }
    /* What was asked for and is not in the list: being made, or failed with why and a retry.
       Without it an overview that failed simply never shows up, with no word of why. */
    function renderUnmade() {
      downEl.innerHTML = "";
      if (down) downEl.appendChild(downNote(down));
      unmadeEl.innerHTML = "";
      var shown = state.status === "started" || state.status === "done" ? [] : unmade.filter(matches);
      unmadeEl.hidden = !shown.length;
      if (!shown.length) return;
      unmadeEl.appendChild(h("h3", null, ["Not made yet"]));
      shown.forEach(function (u) { unmadeEl.appendChild(unmadeRow(u)); });
    }
    /* One line of title, one of state: what happened, when it was last tried, and why behind
       a toggle (opened below it), with Try again beside the text rather than under it. No Try
       again while the maker is down: it cannot work, and what waits is made once it does. */
    function unmadeRow(u) {
      var href = u.doc ? BASE + "/d/" + u.doc : u.combine && u.combine.group ? BASE + "/g/" + u.combine.group : null, making = u.state === "queued" || u.state === "running";
      var waiting = u.state === "waiting";
      var link = href ? h("a", { class: "title", href: href, onclick: function (e) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); go(href); } }, [u.title]) : h("span", { class: "title" }, [u.title]);
      var why = h("p", { class: "why", hidden: true }, [u.error || ""]);
      var whyBtn = u.error && !making && !(waiting && down) ? h("button", { class: "btn link", type: "button", "aria-expanded": "false", onclick: function () {
        var open = whyBtn.getAttribute("aria-expanded") !== "true";
        whyBtn.setAttribute("aria-expanded", String(open)); why.hidden = !open;
      } }, ["Why"]) : null;
      var tried = u.finished || u.requested;
      var line = h("p", { class: "meta" }, [
        h("span", { class: making || waiting ? "muted" : "err" }, [making ? "Being made (" + u.minutes + " min), about 2 minutes" : waiting ? "Waiting (" + u.minutes + " min)" + (down ? " for listening to work" : "") : "Did not work"]),
        tried ? h("span", { title: until(tried) }, [(making || waiting ? "asked " : "tried ") + when(tried)]) : null,
        whyBtn,
        u.created ? h("span", { class: "muted", title: until(u.created) }, ["document from " + when(u.created)]) : null
      ]);
      var text = h("div", { class: "unmade-text" }, [link, line, why]);
      if (making || waiting) return h("div", { class: "unmade-row" }, [text]);
      if (down) return h("div", { class: "unmade-row failed" }, [text]);
      var retry = h("button", { class: "btn", type: "button", onclick: function () {
        if (isPending(retry)) return;
        pending(retry, true);
        var ask = u.combine ? api("/overviews", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ docs: u.combine.docs, group: u.combine.group || undefined, minutes: u.minutes }) }).then(function (out) { return out.listen; })
          : api("/docs/" + encodeURIComponent(u.doc) + "/overview", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ minutes: u.minutes }) });
        ask.then(function (s) { Object.assign(u, s, { requested: new Date().toISOString(), finished: null }); render(); watch(); })
          .catch(function (e) { pending(retry, false); toast("Could not ask again: " + (e.message || e)); });
      } }, ["Try again"]);
      return h("div", { class: "unmade-row failed" }, [text, retry]);
    }
    /* While one is being made, look again now and then, so it moves into the list when ready. */
    function watch() {
      var making = unmade.some(function (u) { return u.state === "queued" || u.state === "running"; });
      if (poll || !(making || unmade.some(function (u) { return u.state === "waiting"; }))) return;
      poll = setTimeout(function () {
        poll = null;
        if (!unmadeEl.isConnected) return;
        load().catch(function () { watch(); });  /* a missed look: try again at the next tick */
      }, making ? LISTEN_POLL_MS : LISTEN_WAITING_POLL_MS);  /* waiting: only to notice it was made */
    }
    function load() {
      return api("/audio").then(function (res) {
        var was = tracked;
        rows = res.docs || []; tracked = res.tracked !== false; unmade = res.unmade || []; down = res.down || null;
        if (tracked !== was) redrawBars();   /* the marks are offered only where listening is kept */
        if (!onPage()) return;   /* a left view's late answer draws nothing (#245) */
        render(); watch();
      });
    }
    function emptyState() {
      if (!rows.length) return h("div", { class: "empty" }, ["No spoken overviews yet. On a document, choose Listen to make one."]);
      var ways = [];
      if (state.status) ways.push(h("button", { class: "btn", onclick: function () { state.status = ""; history.replaceState(history.state, "", urlFor()); render(); } }, ["Show all"]));
      if (state.q) ways.push(h("button", { class: "btn", onclick: function () { search.value = ""; state.q = ""; history.replaceState(history.state, "", urlFor()); render(); } }, ["Clear the search"]));
      var what = state.status ? STATUS_LABEL[state.status].toLowerCase() + " " : "";
      return h("div", { class: "empty" }, [h("p", null, ["No " + what + "overviews" + (state.q ? " match “" + state.q + "”" : "") + "."]), h("div", { class: "toolbar center" }, ways)]);
    }
    function audioCard(r) {
      var L = r.listening, href = BASE + "/d/" + r.id;
      var title = (r.title || r.id).replace(/^Listen:\s*/, "");
      return h("a", { class: "card audio-card", href: href, onclick: function (e) { if (e.metaKey || e.ctrlKey) return; e.preventDefault(); go(href); } }, [
        h("p", { class: "title" }, [title]),
        h("div", { class: "meta" }, [
          tracked ? h("span", { class: "status " + L.status }, [STATUS_LABEL[L.status]]) : null,
          L.duration ? h("span", null, [clock(L.duration)]) : null,
          L.percent && L.status !== "done" ? h("span", null, [L.percent + "% heard"]) : null,
          L.listens ? h("span", { title: "Heard to the end" }, [L.listens + "× to the end"]) : null,
          ageEl(r.created)
        ]),
        tracked ? progressBar(L.percent, "Heard of " + title) : null
      ]);
    }
    function audioRow(r) {
      return h("div", { class: "audio-row" }, [audioCard(r), tracked ? markButton(r.id, r.listening, function (rec) { r.listening = rec; render(); }) : null]);
    }
    var timer;
    var search = h("input", { type: "search", placeholder: "Search the overviews", value: state.q, autocomplete: "off", "aria-label": "Search the overviews",
      oninput: function (e) { state.q = e.target.value.trim(); clearTimeout(timer); timer = setTimeout(function () { history.replaceState(history.state, "", urlFor()); render(); }, 120); } });
    page("Audio", mainNav("audio"), [
      h("h2", { class: "scope-title" }, ["Audio"]),
      downEl,
      h("div", { class: "controls" }, [search, selectBtn]),
      unmadeEl,
      seg,
      viewsEl,
      viewTools,
      h("div", { class: "row", style: "margin-bottom:8px" }, [countEl]),
      listEl,
      bar ? bar.el : null
    ]);
    viewLabel = function () { return "Audio" + (location.search ? ", filtered" : ""); };
    load().catch(function (e) { failed = String(e.message || e); render(); });
    if (prefsLive()) {
      savedViewStore("audio-views", function (z) { return { id: z.string(), title: z.string(), status: z.enum(Object.keys(STATUS_LABEL)) }; })
        .then(function (s) { views = s; if (listEl.isConnected) render(); })
        .catch(function (e) { console.warn("saved views unavailable", e); });
    }
  }

  /* -------- one file of a folder source (a ledger) ----------------------------------- */
  function itemView(source, id) {
    var key = source + ":" + id, back = scopeHref(source);
    page(basename(id), mainNav(source), [h("p", { class: "muted", "aria-busy": "true" }, ["Loading…"])]);
    itemsProvider().then(function (p) { return viaStore(p.getOne(key)); }).then(function (it) {
      var body = h("div", { class: "doc-body" });
      var ictx = itemCtx(it);
      ictx.onDrawn = refreshHighlights;
      var tools = renderFile(ictx, it.id, it.kind, body);
      if (canHighlight()) tools.actions.push(HIGHLIGHTS_ACTION);
      var meta = h("div", { class: "meta" }, [
        h("span", { class: "src" }, [sourceTitle(it.source)]), kindBadge(it.kind),
        h("span", { title: when(it.time) }, ["updated " + age(it.time)]),
        it.session ? link(back + "?session=" + encodeURIComponent(it.session), it.session) : null,
        it.size ? h("span", null, [size(it.size)]) : null,
        it.id.indexOf("/") >= 0 ? h("span", { class: "muted" }, [it.id]) : null
      ]);
      page(it.title || basename(id), mainNav(source), [
        backLink(back, sourceTitle(source)),
        h("div", { class: "doc-head" }, [h("h2", null, [it.title || it.id]), meta, READER ? null : tagEditor(key, it.tags, back)]),
        actionBar({ view: tools.view, actions: [COPY_ADDRESS()].concat(tools.actions) }),
        body
      ]);
      if (canHighlight()) keepHighlights(function () { return { id: key, title: it.title || basename(id), url: "i/" + encodeURIComponent(source) + "/" + encPath(id) }; }, body, it.kind, ".doc-head h2");
    }).catch(function (e) { page("Not found", mainNav(source), [h("div", { class: "empty" }, [String(e.message || e), h("p", null, [link(back, "Back to " + sourceTitle(source))])])]); });
  }

  /* -------- router ------------------------------------------------------------------ */
  /* one per navigation: a view keeps the value it was opened with, and is no longer the
     page once another route() began, even while its element is still attached (the next
     view may still be waiting for /sources) */
  var routeSeq = 0;
  function route() {
    var seq = ++routeSeq;
    var path = location.pathname.indexOf(BASE) === 0 ? location.pathname.slice(BASE.length) : location.pathname;
    var parts = path.split("/").filter(Boolean).map(decode); // ["d", id]
    var kind = parts[0], arg = parts[1];
    if (!(kind === "d" && arg === notedDoc)) notedDoc = null;   /* left the document: a later visit counts */
    if (SHARE) {
      if (kind === "d" && arg) return docView(arg, new URLSearchParams(location.search).get("f"));
      if (SHARE.root.kind === "doc") return docView(SHARE.root.id, new URLSearchParams(location.search).get("f"));
      return shareRootView();
    }
    return sources().then(function (list) {
      if (seq !== routeSeq) return;   /* another navigation began meanwhile: it draws the page */
      knownSources = list;
      if (kind === "d" && arg) return docView(arg, new URLSearchParams(location.search).get("f"));
      if (kind === "g" && arg) return groupView(arg);
      if (kind === "i" && arg && parts.length > 2) return itemView(arg, parts.slice(2).join("/"));
      if (kind === "s" && arg) return listView(arg);
      if (kind === "all") return listView("all");
      if (kind === "trash") return listView("trash");
      if (kind === "shares") return sharesView();
      if (kind === "audio") return audioView();
      if (kind === "highlights") return highlightsView();
      if (kind === "settings" && prefsLive()) return settingsView();
      return listView("published");
    });
  }
  // Back closes an expanded table (tables.js) before it changes the view.
  window.addEventListener("popstate", function () {
    if (skipNextPop) { skipNextPop = false; return; }
    if (closeSheet(true)) return;
    forgetStaleSheet();
    if (!(window.annalsTables && window.annalsTables.closeOnBack())) route();
  });
  forgetStaleSheet();
  route();
  loadPrefs();
})();
