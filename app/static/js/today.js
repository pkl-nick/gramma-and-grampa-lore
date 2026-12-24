/*
  Today's question: one button, their voice in, their words on the screen.

  Two rules shape this file.
  - A story is never lost. Every sound stays in this page until the server says the story
    is saved. When the connection drops we keep recording, connect again, and send
    whatever the server does not have yet.
  - There is nothing to learn. One big button does the talking, it always says what it will
    do, and a second tap by accident does nothing. The two small ones under it are for
    second thoughts, and whatever they do can be taken back.

  Written for old iPads too, so no recent JavaScript.
*/
(function () {
  "use strict";

  var RATE = 24000;               // what the transcription takes: 16-bit mono, 24 kHz
  var CHUNK = 2400;               // sent every tenth of a second
  var CHUNK_BYTES = CHUNK * 2;

  var page = document.body;
  var button = document.getElementById("talk");
  var label = document.getElementById("label");
  var note = document.getElementById("note");
  var box = document.getElementById("story");
  var hint = document.getElementById("hint");
  var told = document.getElementById("told");
  var live = document.getElementById("live");
  var undoButton = document.getElementById("undo");
  var fixButton = document.getElementById("fix");

  var microphone = null;
  var recording = null;
  var story = JSON.parse(page.dataset.told);    // what days.told_so_far says about it
  var canPutBack = false;         // they have just undone something
  var fixNext = false;            // they stopped talking to fix the words


  // ── What the screen says ─────────────────────────────────────────────────

  var LABELS = {
    ready: "Tap here and start talking!",
    editing: "One moment…",
    asking: "One moment…",
    listening: "I'm listening. Tap here when you're done.",
    saving: "Putting it in your Storybook…",
    saved: "Tap here to add more",
    blocked: "Tap here to try again"
  };
  var THANK_YOU = "Thank you, " + page.dataset.name + "! It's in your Storybook. See you tomorrow!";
  var CHANGED = "Got it! Your changes are in your Storybook.";
  var UNDONE = { recording: "No problem! I took out the last part.", edit: "No problem! The words are back the way they were." };
  var LISTENING = "Take your time, I'm all ears!";
  var CATCHING_UP = "Keep going! I can still hear you, and your words will catch up.";
  var TOO_QUIET = "I can't hear you yet. Try moving a little closer.";
  // For a pause in the middle of a story, one after the other.
  var NUDGES = ["Take your time. What happened next?", "Who else was there?", "What did it look like?",
                "What do you make of it now?", "Is there more to the story?"];

  var state, since;

  function show(next, message) {
    state = page.dataset.state = next;
    since = Date.now();
    label.textContent = LABELS[next];
    say(message || "");
    showTools();
  }

  function showTools() {
    var resting = state === "ready" || state === "saved" || state === "blocked";
    offer(undoButton, resting && (canPutBack ? "Put it back" :
      { recording: "Undo the last part", edit: "Undo my changes" }[story.undo]));
    offer(fixButton, state === "listening" ? "Stop and fix the words" :
      resting && !story.unfinished && (told.textContent ? "Fix the words" : "I'd rather type"));
  }

  function offer(tool, words) {
    tool.hidden = !words;
    tool.disabled = false;
    if (words) tool.textContent = words;
  }

  function say(message) {
    if (note.textContent !== message) note.textContent = message;
  }

  function secondsInState() {
    return (Date.now() - since) / 1000;
  }


  // ── The button ───────────────────────────────────────────────────────────

  button.addEventListener("click", function () {
    if (secondsInState() < 1.2) return;       // a double tap, or one meant for the last page
    if (state === "listening") stop();
    else if (state === "ready" || state === "saved" || state === "blocked") start();
  });

  function start() {
    canPutBack = false;
    show("asking");
    setTimeout(function () {
      if (state === "asking") say("If a box pops up, tap “Allow”.");
    }, 700);
    openMicrophone(hear).then(function (opened) {
      microphone = opened;
      recording = new Recording();
      live.textContent = "";
      spans = [];
      show("listening", LISTENING);
      keepAwake();
    }, function (error) {
      console.error(error);
      show("blocked", {
        NotAllowedError: "The microphone is turned off for this page. Someone in your family can help you turn it on.",
        NotFoundError: "I can't find a microphone. Someone in your family can help you connect one.",
        NotSupportedError: "I can't listen on this page. Please open it in Safari or Chrome."
      }[error.name] || "The microphone didn't start. Please try again.");
    });
  }

  function stop() {
    show("saving");
    closeMicrophone();
    recording.finish();
  }

  function saved(now) {
    var heard = now.parts.length > story.parts.length;
    var fixing = fixNext;
    closeMicrophone();
    recording = null;
    fixNext = false;
    if (heard) tellAgain(now, THANK_YOU);
    else tellAgain(now, "I didn't hear anything that time. Try again, a little closer!");
    if (fixing && now.story) {
      if (now.unfinished) say("Some of your words are still on their way. You can fix them in a few minutes.");
      else fix();
    }
  }

  /* Shows the story as it is now. */
  function tellAgain(now, message) {
    story = now;
    live.textContent = told.textContent = "";
    hint.hidden = Boolean(now.story);
    if (now.story) {
      now.story.split("\n\n").forEach(function (paragraph) {
        told.appendChild(document.createElement("p")).textContent = paragraph;
      });
    }
    box.scrollTop = 0;
    show(now.story ? "saved" : "ready", message);
  }


  // ── Second thoughts ──────────────────────────────────────────────────────

  undoButton.addEventListener("click", function () {
    if (undoButton.disabled || secondsInState() < 0.8) return;
    var what = story.undo, back = canPutBack;
    undoButton.disabled = fixButton.disabled = button.disabled = true;
    window.changeStory(back ? page.dataset.putBack : page.dataset.undo).then(function (now) {
      button.disabled = false;
      canPutBack = !back;
      tellAgain(now, back ? "It's back in your story!" : UNDONE[what]);
    }, function (error) {
      console.error(error);
      button.disabled = false;
      showTools();
      say("That didn't work. Please try again.");
    });
  });

  fixButton.addEventListener("click", function () {
    if (fixButton.disabled) return;
    if (state === "listening") {
      if (secondsInState() < 1.2) return;
      fixNext = true;
      stop();
    } else {
      fix();
    }
  });

  function fix() {
    var words = window.wordsIn(told), before = state;
    show("editing");
    window.openEditor({
      text: words, parts: story.parts,
      title: words ? "Fix the words" : "Type your story",
      help: words ? "Tap a word to change it. Then tap Save." : document.querySelector(".card").textContent
    }, function (now) {
      canPutBack = false;
      tellAgain(now, now.story ? (words ? CHANGED : THANK_YOU) : "");
    }, function () {
      show(before, before === "saved" ? THANK_YOU : "");
    });
  }


  // ── The microphone ───────────────────────────────────────────────────────

  function openMicrophone(onChunk) {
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
      stream.getAudioTracks()[0].onended = function () {
        if (state === "listening") stop();    // unplugged, or taken by a phone call
      };
      return Promise.all([context.resume(), context.audioWorklet &&
                          context.audioWorklet.addModule(page.dataset.microphone)]);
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
      return { context: context, tap: tap, stream: stream };
    }).catch(function (error) {
      if (stream) stream.getTracks().forEach(function (track) { track.stop(); });
      context.close();
      throw error;
    });
  }

  function makeContext(Context) {
    try { return new Context({ sampleRate: RATE }); } catch (e) { return new Context(); }
  }

  function closeMicrophone() {
    if (!microphone) return;
    microphone.stream.getTracks().forEach(function (track) { track.stop(); });
    microphone.context.close();
    microphone = null;
    if (wakeLock) wakeLock.release();
    wakeLock = null;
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

  function hear(chunk) {
    if (!recording) return;
    recording.add(chunk);
    // The ring around the microphone grows with their voice, so they can see it works.
    var sum = 0;
    for (var i = 0; i < CHUNK; i++) sum += chunk[i] * chunk[i];
    button.style.setProperty("--voice", Math.min(1, Math.sqrt(sum / CHUNK) / 5000).toFixed(2));
  }


  // ── The recording, and the connection that may come and go ───────────────

  function Recording() {
    this.id = Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
    this.chunks = [];
    this.sent = 0;                    // chunks the server has
    this.connected = this.trouble = this.finished = this.over = false;
    this.troubleSince = this.wordsAt = 0;
    this.connect();
  }

  Recording.prototype.connect = function () {
    var self = this;
    var socket = this.socket = new WebSocket(location.origin.replace("http", "ws") + page.dataset.listen);
    socket.onopen = function () {
      socket.send(JSON.stringify({ day: page.dataset.day, recording: self.id,
                                   bytes: self.chunks.length * CHUNK_BYTES }));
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
      if (draw(message.from, message.passages)) this.wordsAt = Date.now();
    } else if (message.type === "saved") {
      this.over = true;
      this.socket.close();
      saved(message);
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

  var spans = [];                     // one for each passage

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
    if (news) {
      hint.hidden = true;
      box.scrollTop = box.scrollHeight;
    }
    return news;
  }

  function takeAway(span) {
    var paragraph = span.parentNode;
    paragraph.removeChild(span);
    if (!paragraph.firstElementChild) live.removeChild(paragraph);
  }


  // ── Once a second ────────────────────────────────────────────────────────

  setInterval(function () {
    if (state === "listening") {
      var troubled = recording.trouble || !recording.connected;
      recording.troubleSince = troubled ? recording.troubleSince || Date.now() : 0;
      var quiet = (Date.now() - (recording.wordsAt || since)) / 1000;
      if (troubled && Date.now() - recording.troubleSince > 3000) say(CATCHING_UP);
      else if (!recording.wordsAt && quiet > 8) say(TOO_QUIET);
      else if (recording.wordsAt && quiet > 8) say(NUDGES[Math.floor((quiet - 8) / 12) % NUDGES.length]);
      else say(LISTENING);
    } else if (state === "saving" && secondsInState() > 20) {
      say("This is taking a little longer. Please leave this page open.");
    }
    freshen();
  }, 1000);


  // ── Coming back to the page ──────────────────────────────────────────────

  var openedOn = new Date().toDateString();
  var hiddenAt = 0;

  /* A page left open must not show yesterday's question. */
  function freshen() {
    var idle = state === "ready" || state === "saved" || state === "blocked";
    if (idle && !document.hidden && new Date().toDateString() !== openedOn) location.reload();
  }

  document.addEventListener("visibilitychange", function () {
    if (document.hidden) {
      hiddenAt = Date.now();
    } else if (state === "listening") {
      // The iPad was locked or showed another app, which stops the microphone.
      var before = recording.chunks.length;
      if (microphone) microphone.context.resume();
      keepAwake();
      setTimeout(function () {
        if (state === "listening" && recording.chunks.length === before) stop();
      }, 2500);
    } else if (state !== "saving" && state !== "editing" && Date.now() - hiddenAt > 30 * 60 * 1000) {
      location.reload();
    }
  });

  window.addEventListener("pageshow", function (event) {
    if (event.persisted) location.reload();   // brought back by the "back" button
  });

  var wakeLock = null;

  /* Keeps the screen on while they talk, where the browser can. */
  function keepAwake() {
    if (!navigator.wakeLock) return;
    navigator.wakeLock.request("screen").then(function (lock) { wakeLock = lock; }, function () {});
  }


  show(page.dataset.state, page.dataset.state === "saved" ? THANK_YOU : "");
})();
