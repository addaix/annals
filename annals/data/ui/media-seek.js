/* annals media seek guard: on an iPhone, a seek on a paused element that has no data yet is held
   until the element plays.
   On an iPhone (WebKit in its mobile mode), a paused media element loads its metadata and
   nothing more, so a seek made then (setting currentTime while readyState < HAVE_CURRENT_DATA)
   never lands: `seeking` stays true, the element plays nothing from there, and every later
   seek (a tapped transcript line, a skip button, a scrub) queues behind it and never lands
   either. A reload does not help when the page makes such a seek itself, as resuming from
   where the reader stopped does. An iPad (desktop-class mode) and desktop browsers load the
   data, or fetch it for the seek, so the guard does nothing there: a held seek would never
   reach them, since it is the seek that makes desktop Safari fetch.
   A seek made once the element is playing lands, so a held seek is made as soon as the
   element plays (a script's play(), its own controls, the lock screen) or its data arrives.
   currentTime reads the held value at once, for the player's readout. The last seek wins, so
   a line tapped before the first play beats a resume asked for earlier. A held seek belongs
   to its source: load() or a new source drops it. An ended element is never held (the relay,
   media-progress.js, holds its play() until such a seek lands instead).
   Loaded by the annals page (index.html, the share viewer) and inlined into framed pages
   (annals.media), shared or not, so it covers every player there. */
(function () {
  "use strict";
  if (window.annalsMediaSeek) return;
  var off = { active: false, held: function () { return false; } };
  /* WebKit's mobile mode: every iPhone browser, and an iPad asking for mobile pages */
  var mobileWebKit = /\b(iPhone|iPod|iPad)\b/.test(navigator.userAgent || "");
  var proto = window.HTMLMediaElement && HTMLMediaElement.prototype;
  var time = proto && Object.getOwnPropertyDescriptor(proto, "currentTime");
  if (!mobileWebKit || !time || !time.get || !time.set || typeof WeakMap !== "function") {
    window.annalsMediaSeek = off;
    return;
  }
  var HAVE_CURRENT_DATA = 2;
  var LAND_ON = ["playing", "loadeddata", "canplay"];
  var held = new WeakMap();   /* element -> {at, src, land}: the seek to make once it can */

  function source(el) { return el.currentSrc || el.src || ""; }
  function drop(el) {
    var h = held.get(el);
    if (!h) return;
    held.delete(el);
    LAND_ON.forEach(function (name) { el.removeEventListener(name, h.land); });
  }
  /* make the held seek now, if it is still for this source */
  function land(el) {
    var h = held.get(el);
    if (!h) return;
    drop(el);
    if (h.src === source(el)) time.set.call(el, h.at);
  }
  function mustHold(el) { return el.paused && !el.ended && el.readyState < HAVE_CURRENT_DATA; }
  function hold(el, at) {
    drop(el);
    var h = { at: at, src: source(el), land: function () { if (!el.paused || el.readyState >= HAVE_CURRENT_DATA) land(el); } };
    held.set(el, h);
    LAND_ON.forEach(function (name) { el.addEventListener(name, h.land); });
  }
  function current(el) {
    var h = held.get(el);
    if (h && h.src !== source(el)) { drop(el); h = null; }
    return h;
  }

  Object.defineProperty(proto, "currentTime", {
    configurable: true, enumerable: time.enumerable,
    get: function () { var h = current(this); return h ? h.at : time.get.call(this); },
    set: function (v) {
      if (typeof v === "number" && isFinite(v) && mustHold(this)) { hold(this, v); return; }
      drop(this);
      time.set.call(this, v);
    }
  });
  if (typeof proto.fastSeek === "function") {
    var fastSeek = proto.fastSeek;
    proto.fastSeek = function (v) {
      if (typeof v === "number" && isFinite(v) && mustHold(this)) { hold(this, v); return; }
      drop(this);
      return fastSeek.apply(this, arguments);
    };
  }
  /* play first, then seek: a play() refused (no tap) leaves the element paused, and the seek
     stays held rather than being made on a paused element without data */
  var play = proto.play;
  proto.play = function () {
    var started = play.apply(this, arguments);
    if (!this.paused) land(this);
    return started;
  };
  var load = proto.load;
  proto.load = function () { drop(this); return load.apply(this, arguments); };
  window.annalsMediaSeek = { active: true, held: function (el) { return !!current(el); } };
})();
