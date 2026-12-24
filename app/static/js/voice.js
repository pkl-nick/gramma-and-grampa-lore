/*
  Their voice in, their words out. Used by the question page (today.js) and by the admin page
  (family.js), so both hear, reconnect and save in the same way.

  A recording is never lost: every sound stays in the page until the server says it is saved.
  When the connection drops we keep recording, connect again, and send whatever the server
  does not have yet.

  Written for old iPads too, so no recent JavaScript.
*/
window.Voice = (function () {
  "use strict";

  var RATE = 24000;               // what the transcription takes: 16-bit mono, 24 kHz
  var CHUNK = 2400;               // sent every tenth of a second
  var CHUNK_BYTES = CHUNK * 2;


  // ── The microphone ───────────────────────────────────────────────────────

  /* Asks for the microphone. `onEnded` is called when it is taken away: unplugged, or a
     phone call. Gives something to resume() after a pause and to close(). */
  function open(worklet, onChunk, onEnded) {
    var Context = window.AudioContext || window.webkitAudioContext;
    if (!Context || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      return Promise.reject({ name: "NotSupportedError" });
    }
    // Made inside the tap itself, or an iPad keeps it silent.
    var context = makeContext(Context);
    var stream, source;
    return navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, noiseSuppression: true, autoGainControl: true }
    }).then(function (allowed) {
      stream = allowed;
      try {
        source = context.createMediaStreamSource(stream);
      } catch (e) {               // Firefox only takes the microphone's own rate
        context.close();
        context = new Context();
        source = context.createMediaStreamSource(stream);
      }
      stream.getAudioTracks()[0].onended = onEnded;
      return Promise.all([context.resume(), context.audioWorklet &&
                          context.audioWorklet.addModule(worklet)]);
    }).then(function () {
      var toChunks = chunker(context.sampleRate, onChunk);
      var tap;
      if (context.audioWorklet) {
        tap = new AudioWorkletNode(context, "microphone");
        tap.port.onmessage = function (event) { toChunks(event.data); };
      } else {
        tap = context.createScriptProcessor(4096, 1, 1);
        tap.onaudioprocess = function (event) { toChunks(event.inputBuffer.getChannelData(0)); };
      }
      source.connect(tap);
      tap.connect(context.destination);       // silent, but without it some browsers stop
      return microphone(context, stream, tap);
    }).catch(function (error) {
      if (stream) stream.getTracks().forEach(function (track) { track.stop(); });
      context.close();
      throw error;
    });
  }

  function microphone(context, stream, tap) {
    var wakeLock = null, closed = false;

    /* Keeps the screen on while they talk, where the browser can. */
    function keepAwake() {
      if (!navigator.wakeLock) return;
      navigator.wakeLock.request("screen").then(function (lock) {
        if (closed) lock.release();
        else wakeLock = lock;
      }, function () {});
    }

    keepAwake();
    return {
      tap: tap,                     // or an old iPad throws it away while it is in use
      resume: function () { context.resume(); keepAwake(); },
      close: function () {
        closed = true;
        stream.getTracks().forEach(function (track) { track.stop(); });
        context.close();
        if (wakeLock) wakeLock.release();
      }
    };
  }

  function makeContext(Context) {
    try { return new Context({ sampleRate: RATE }); } catch (e) { return new Context(); }
  }

  /* Turns samples at any rate into 16-bit chunks at 24 kHz. Each new sample is the
     average of the stretch of old ones it covers. */
  function chunker(rate, onChunk) {
    var step = rate / RATE, sum = 0, covered = 0;
    var chunk = new Int16Array(CHUNK), filled = 0;
    return function (samples) {
      for (var i = 0; i < samples.length; i++) {
        var rest = 1;
        while (rest >= step - covered) {
          var part = step - covered;
          var value = Math.max(-1, Math.min(1, (sum + samples[i] * part) / step));
          chunk[filled++] = value * 32767;
          if (filled === CHUNK) {
            onChunk(chunk);
            chunk = new Int16Array(CHUNK);
            filled = 0;
          }
          rest -= part;
          sum = covered = 0;
        }
        sum += samples[i] * rest;
        covered += rest;
      }
    };
  }

  /* From 0 to 1, for something on the screen that moves with their voice. */
  function loudness(chunk) {
    var sum = 0;
    for (var i = 0; i < CHUNK; i++) sum += chunk[i] * chunk[i];
    return Math.min(1, Math.sqrt(sum / CHUNK) / 5000).toFixed(2);
  }


  // ── The recording, and the connection that may come and go ───────────────

  /* `hello` is what the server has to know about it. `onWords(from, passages)` returns
     whether there was anything new, and `onSaved` gets what the server made of it. */
  function Recording(address, hello, onWords, onSaved) {
    this.address = address;
    this.hello = hello;
    this.onWords = onWords;
    this.onSaved = onSaved;
    this.id = Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
    this.chunks = [];
    this.sent = 0;                    // chunks the server has
    this.connected = this.trouble = this.finished = this.over = false;
    this.troubleSince = this.wordsAt = 0;
    this.connect();
  }

  Recording.prototype.connect = function () {
    var self = this;
    var socket = this.socket = new WebSocket(location.origin.replace("http", "ws") + this.address);
    socket.onopen = function () {
      var hello = { recording: self.id, bytes: self.chunks.length * CHUNK_BYTES };
      for (var name in self.hello) hello[name] = self.hello[name];
      socket.send(JSON.stringify(hello));
    };
    socket.onmessage = function (event) { self.receive(JSON.parse(event.data)); };
    socket.onclose = function () {
      self.connected = false;
      if (!self.over) setTimeout(function () { self.connect(); }, 1000);
    };
  };

  Recording.prototype.receive = function (message) {
    if (message.type === "ready") {
      this.connected = true;
      this.sent = message.received / CHUNK_BYTES;
      this.flush();
    } else if (message.type === "words") {
      this.trouble = message.trouble;
      if (this.onWords(message.from, message.passages)) this.wordsAt = Date.now();
    } else if (message.type === "saved") {
      this.over = true;
      this.socket.close();
      this.onSaved(message);
    }
  };

  Recording.prototype.add = function (chunk) {
    this.chunks.push(chunk);
    this.flush();
  };

  Recording.prototype.finish = function () {
    this.finished = true;
    this.flush();
  };

  Recording.prototype.flush = function () {
    if (!this.connected) return;
    while (this.sent < this.chunks.length) this.socket.send(this.chunks[this.sent++]);
    if (this.finished) this.socket.send("done");
  };


  // ── Their words ──────────────────────────────────────────────────────────

  /* Keeps `live` showing the words as they come in, and change. */
  function Words(live) {
    var spans = [];                     // one for each passage

    this.clear = function () {
      live.textContent = "";
      spans = [];
    };

    this.draw = draw;

    /* Shows the passages from `from` on. Returns whether any words are new. */
    function draw(from, passages) {
      var news = false;
      passages.forEach(function (passage, n) {
        var span = spans[from + n];
        if (!span || span.paragraph !== passage.paragraph) {
          spans.splice(from + n).forEach(takeAway);
          span = document.createElement("span");
          span.paragraph = passage.paragraph;
          var paragraph = live.lastElementChild;
          if (!paragraph || passage.paragraph) paragraph = live.appendChild(document.createElement("p"));
          paragraph.appendChild(document.createTextNode(" "));
          spans.push(paragraph.appendChild(span));
        }
        var shown = span.textContent;
        if (passage.text !== shown) {
          news = true;
          if (passage.text.indexOf(shown) === 0) {
            var fresh = span.appendChild(document.createElement("span"));
            fresh.className = "fresh";
            fresh.textContent = passage.text.slice(shown.length);
          } else {
            span.textContent = passage.text;
          }
        }
        span.className = passage.final ? "final" : "";
      });
      return news;
    }

    function takeAway(span) {
      var paragraph = span.parentNode;
      paragraph.removeChild(span);
      if (!paragraph.firstElementChild) live.removeChild(paragraph);
    }
  }


  return { open: open, loudness: loudness, Recording: Recording, Words: Words };
})();
