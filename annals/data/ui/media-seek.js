/* annals media seek guard: a seek on a paused element that has no data yet is held until play().
   On an iPhone (WebKit in its mobile mode), a paused media element loads its metadata and
   nothing more, so a seek made then (setting currentTime while readyState < HAVE_CURRENT_DATA)
   never lands: `seeking` stays true, the element plays nothing from there, and every later
   seek (a tapped transcript line, a skip button, a scrub) queues behind it and never lands
   either. A reload does not help when the page makes such a seek itself, as resuming from
   where the reader stopped does. An iPad (desktop-class mode) loads the data, so the same
   seek lands there. A seek made just before play() does land, so this holds the seek
   (currentTime reads it back at once, for the player's readout) and makes it right before
   play() starts the element, or as soon as the data arrives without one. The last seek
   held wins, so a line tapped before the first play beats a resume asked for earlier.
   Loaded by the annals page (index.html) and inlined into framed pages before the relay
   (annals.media), so it covers every player there: @zodal/speech, a page's own, a resume. */
(function () {
  "use strict";
  if (window.annalsMediaSeek) return;
  var proto = window.HTMLMediaElement && HTMLMediaElement.prototype;
  var time = proto && Object.getOwnPropertyDescriptor(proto, "currentTime");
  if (!time || !time.get || !time.set || typeof WeakMap !== "function") return;
  var HAVE_CURRENT_DATA = 2;
  var held = new WeakMap();   /* element -> the seconds to seek to once it can */

  function land(el) {
    if (!held.has(el)) return;
    var at = held.get(el);
    held.delete(el);
    time.set.call(el, at);
  }
  function mustHold(el) { return el.paused && el.readyState < HAVE_CURRENT_DATA; }

  Object.defineProperty(proto, "currentTime", {
    configurable: true, enumerable: time.enumerable,
    get: function () { return held.has(this) ? held.get(this) : time.get.call(this); },
    set: function (v) {
      if (mustHold(this) && typeof v === "number" && isFinite(v)) { held.set(this, v); return; }
      held.delete(this);
      time.set.call(this, v);
    }
  });
  var play = proto.play;
  proto.play = function () { land(this); return play.apply(this, arguments); };
  /* data that arrives on its own (a desktop browser, an iPad) lets the seek land without a play */
  ["loadeddata", "canplay"].forEach(function (name) {
    document.addEventListener(name, function (e) {
      var el = e.target;
      if (el instanceof HTMLMediaElement && el.readyState >= HAVE_CURRENT_DATA) land(el);
    }, true);
  });
  /* a new source starts afresh */
  document.addEventListener("emptied", function (e) { if (e.target instanceof HTMLMediaElement) held.delete(e.target); }, true);
  window.annalsMediaSeek = { held: function (el) { return held.has(el); } };
})();
