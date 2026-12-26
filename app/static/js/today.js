/*
  Today's question: one button, their voice in, their words on the screen.

  Two rules shape this file.
  - A story is never lost. See voice.js, which does the listening.
  - There is nothing to learn. One big button does the talking, it always says what it will
    do, and a second tap by accident does nothing. The two small ones under it are for
    second thoughts, and whatever they do can be taken back.

  Written for old iPads too, so no recent JavaScript.
*/
(function () {
  "use strict";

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
  var words = new window.Voice.Words(live);
  var story = JSON.parse(page.dataset.told);    // what days.told_so_far says about it
  var canPutBack = story.put_back;  // they have just undone something, or deleted the story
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
  var THANK_YOU = "Thank you, " + page.dataset.name + "! It's in your Storybook. See you soon!";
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
    window.seen("tapped");
    setTimeout(function () {
      if (state === "asking") say("If a box pops up, tap “Allow”.");
    }, 700);
    window.Voice.open(page.dataset.microphone, hear, function () {
      if (state === "listening") stop();
    }).then(function (opened) {
      microphone = opened;
      words.clear();
      recording = new window.Voice.Recording(page.dataset.listen, { day: page.dataset.day }, draw, saved);
      show("listening", LISTENING);
      window.seen("started");
    }, function (error) {
      console.error(error);
      window.seen("failed", error.name + ": " + (error.message || ""));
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

  function closeMicrophone() {
    if (microphone) microphone.close();
    microphone = null;
  }

  function hear(chunk) {
    if (!recording) return;
    recording.add(chunk);
    // The ring around the microphone grows with their voice, so they can see it works.
    button.style.setProperty("--voice", window.Voice.loudness(chunk));
  }

  function draw(from, passages) {
    var news = words.draw(from, passages);
    if (news) {
      hint.hidden = true;
      box.scrollTop = box.scrollHeight;
    }
    return news;
  }

  function saved(now) {
    var heard = now.parts.length > story.parts.length;
    var fixing = fixNext;
    closeMicrophone();
    recording = null;
    fixNext = false;
    window.seen(heard ? "saved" : "nothing");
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
    words.clear();
    told.textContent = "";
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
    var text = window.wordsIn(told), before = state;
    show("editing");
    window.openEditor({
      text: text, parts: story.parts,
      title: text ? "Fix the words" : "Type your story",
      help: text ? "Tap a word to change it. Then tap Save." : document.querySelector(".card").textContent
    }, function (now) {
      canPutBack = false;
      tellAgain(now, now.story ? (text ? CHANGED : THANK_YOU) : "");
    }, function () {
      show(before, before === "saved" ? THANK_YOU : "");
    });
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
      if (microphone) microphone.resume();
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

  show(page.dataset.state, page.dataset.state === "saved" ? THANK_YOU : canPutBack ? "All clear! Tell it again whenever you're ready." : "");
})();
