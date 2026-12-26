/* The admin page: forms that save in place, and photos made small before they are sent. */
(() => {
  "use strict";

  const post = async (address, body) => (await fetch(address, { method: "POST", body })).json();

  // ── Notes, email and questions ───────────────────────────────────────────

  const showComingUp = (section, questions) => {
    section.querySelector(".coming-up").replaceChildren(...questions.map(question => {
      const item = document.createElement("li");
      item.textContent = question;
      return item;
    }));
  };

  // Writing questions takes a minute or two, so look every few seconds until they are there.
  const waitForQuestions = async section => {
    if (!section.dataset.comingUp || section.querySelector(".coming-up li")) return;
    const { questions } = await (await fetch(section.dataset.comingUp)).json();
    showComingUp(section, questions);
    setTimeout(() => waitForQuestions(section), 5000);
  };

  const showAnswer = (section, answer) => {
    if (answer.question) section.querySelector("blockquote").textContent = answer.question;
    if ("why_not" in answer) section.querySelector(".why-not").textContent = answer.why_not;
    if ("can_change" in answer) section.querySelector("[data-another]").hidden = !answer.can_change;
    if (answer.next && section.querySelector(".next")) section.querySelector(".next").textContent = answer.next;
    if (answer.questions) showComingUp(section, answer.questions);
    if (answer.writing) showComingUp(section, []);
    waitForQuestions(section);
  };

  /* Sends something, with a word about how it went. */
  const tell = async (section, button, status, address, body) => {
    button.disabled = true;
    status.textContent = "One moment…";
    try {
      const answer = await post(address, body);
      status.textContent = answer.message;
      showAnswer(section, answer);
      return true;
    } catch (error) {
      status.textContent = "That didn't work. Please try again.";
      return false;
    } finally {
      button.disabled = false;
    }
  };

  document.querySelectorAll(".person").forEach(section => {
    const form = section.querySelector("form"), outcome = section.querySelector(".outcome");
    const [another, sendNow] = ["[data-another]", "[data-send-now]"].map(which => section.querySelector(which));
    waitForQuestions(section);
    form.addEventListener("submit", event => {
      event.preventDefault();
      tell(section, form.querySelector(".save"), form.querySelector(".saved"), form.action, new FormData(form));
    });
    another.addEventListener("click", () => tell(section, another, outcome, another.dataset.another, new FormData()));
    if (sendNow) sendNow.addEventListener("click", () => {
      const body = new FormData(), address = form.elements.email.value.trim();
      if (address && !window.confirm(`Send the current question to ${address} right now?`)) return;
      body.set("email", address);
      tell(section, sendNow, outcome, sendNow.dataset.sendNow, body);
    });
    section.querySelectorAll(".talk").forEach(talk => listenTo(section, talk));
    section.querySelectorAll("[data-story]").forEach(story => {
      const buttons = [...story.querySelectorAll("[data-to]")], play = story.querySelector("[data-play]");
      buttons.forEach(button => button.addEventListener("click", async () => {
        const deletes = button.dataset.to === "start-over", { name } = story.dataset;
        if (deletes && !window.confirm(`Delete this story so ${name} can tell it again?`)) return;
        const status = section.querySelector("[data-for=stories]");
        if (await tell(section, button, status, story.dataset.story + button.dataset.to, new FormData())) {
          buttons.forEach(other => { other.hidden = other === button; });
          play.hidden = deletes;
          story.querySelector("audio")?.pause();
        }
      }));
    });
  });

  document.querySelectorAll(".device").forEach(form => form.addEventListener("submit", async event => {
    event.preventDefault();
    const status = form.querySelector(".saved");
    try { status.textContent = (await post(form.action, new FormData(form))).message; }
    catch (error) { status.textContent = "That didn't work. Please try again."; }
  }));

  // ── Talking instead of typing ────────────────────────────────────────────

  let talking = null;           // one at a time, on the whole page

  /* The same recorder as Gramma's and Grandpa's. The server keeps what is said as soon as it
     is over, so nobody has to press Save after half an hour of talking. */
  function listenTo(section, talk) {
    const { Voice } = window;
    const button = talk.querySelector(".microphone"), label = button.querySelector("span");
    const undo = talk.querySelector(".undo"), live = talk.querySelector(".live"), status = talk.querySelector("[role=status]");
    const box = section.querySelector(`[name=${talk.dataset.field}]`);
    const words = new Voice.Words(live), invitation = label.textContent;
    let state = "ready", since = 0, microphone = null, recording = null, before = null, saved = box.value;

    const show = (next, message = "") => {
      [state, since] = [talk.dataset.state = next, Date.now()];
      label.textContent = { asking: "One moment…", listening: "I'm listening. Tap here when you're done.",
                            saving: "Writing it down…" }[next] || (before === null ? invitation : "Tap here to add more");
      button.disabled = next === "asking" || next === "saving";
      live.hidden = next !== "listening" && next !== "saving";
      undo.hidden = next !== "ready" || before === null;
      status.textContent = message;
      talking = next === "ready" ? null : talk;
      document.querySelectorAll(".microphone").forEach(other => { if (other !== button) other.disabled = Boolean(talking); });
    };

    const closeMicrophone = () => {
      if (microphone) microphone.close();
      microphone = null;
    };

    const stop = () => {
      closeMicrophone();
      show("saving");
      recording.finish();
    };

    const isSaved = now => {
      closeMicrophone();
      recording = null;
      words.clear();
      if (!now.added) return show("ready", "I didn't hear anything that time. Try again, a little closer!");
      before = box.value;
      // What they typed and did not save yet stays where it is.
      const between = talk.dataset.field === "about" ? "\n\n" : "\n";
      box.value = box.value === saved ? now.box : [box.value.trimEnd(), now.added].filter(Boolean).join(between);
      saved = now.box;
      box.scrollTop = box.scrollHeight;
      show("ready", now.unfinished
        ? "Got it, but the connection was bad and some words are missing. The sound is kept."
        : "Got it! It's saved, and new questions are on their way. You can fix any words above and press Save.");
      showComingUp(section, []);
      setTimeout(() => waitForQuestions(section), 5000);
    };

    const start = async () => {
      show("asking");
      try {
        microphone = await Voice.open(document.body.dataset.microphone, chunk => {
          if (!recording) return;
          recording.add(chunk);
          button.style.setProperty("--voice", Voice.loudness(chunk));
        }, () => { if (state === "listening") stop(); });
      } catch (error) {
        console.error(error);
        return show("ready", {
          NotAllowedError: "The microphone is turned off for this page. Allow it in the browser's settings for this site.",
          NotFoundError: "There is no microphone on this device." }[error.name] || "The microphone didn't start. Please try again.");
      }
      words.clear();
      recording = new Voice.Recording(talk.dataset.listen, { field: talk.dataset.field }, (from, passages) => {
        const news = words.draw(from, passages);
        if (news) live.scrollTop = live.scrollHeight;
        return news;
      }, isSaved);
      show("listening", "Take your time, I'm all ears!");
    };

    button.addEventListener("click", () => {
      if (Date.now() - since < 1000) return;        // a double tap
      if (state === "listening") stop();
      else if (state === "ready") start();
    });

    undo.addEventListener("click", async () => {
      const body = new FormData();
      body.set("field", talk.dataset.field);
      body.set("text", before);
      undo.disabled = true;
      try {
        await post(talk.dataset.notes, body);
        [box.value, saved, before] = [before, before, null];
        show("ready", "No problem! I took out the last part.");
      } catch (error) {
        status.textContent = "That didn't work. Please try again.";
      }
      undo.disabled = false;
    });

    // Saved by hand: from here on, that is what the server has.
    section.querySelector("form").addEventListener("submit", () => {
      [saved, before] = [box.value.trim(), null];
      if (state === "ready") show("ready");
    });

    setInterval(() => {
      if (state === "listening") {
        const troubled = recording.trouble || !recording.connected;
        recording.troubleSince = troubled ? recording.troubleSince || Date.now() : 0;
        const minutes = Math.floor((Date.now() - since) / 60000), quiet = Date.now() - (recording.wordsAt || since) > 8000;
        status.textContent = troubled && Date.now() - recording.troubleSince > 3000
          ? "Keep going! I can still hear you, and your words will catch up."
          : !recording.wordsAt && quiet ? "I can't hear you yet. Try moving a little closer."
          : `Take your time, I'm all ears!${minutes ? ` ${minutes} min so far.` : ""}`;
      } else if (state === "saving" && Date.now() - since > 15000) {
        status.textContent = "This is taking a little longer. Please leave this page open.";
      }
    }, 1000);

    document.addEventListener("visibilitychange", () => {
      if (document.hidden || state !== "listening") return;
      const { length } = recording.chunks;          // a phone that was locked stops the microphone
      microphone.resume();
      setTimeout(() => { if (state === "listening" && recording.chunks.length === length) stop(); }, 2500);
    });

    window.addEventListener("beforeunload", event => { if (talking === talk) event.preventDefault(); });
  }

  // ── Photos ───────────────────────────────────────────────────────────────

  const LONGEST_SIDE = 900;         // sharp enough for a row of photos on any screen
  const AT_ONCE = 4;                // on their way to the server at the same time
  const PAUSES = [1, 3, 10, 30];    // seconds before trying again: a phone's connection comes and goes

  const [photos, count, add, bar, progress, carryOn] =
    ["photos", "count", "add", "bar", "progress", "carry-on"].map(id => document.getElementById(id));
  const canvas = document.createElement("canvas");      // one for all of them: a phone has little room
  let left = [];                    // still to go when the connection was lost

  /* Drawing the photo again makes it small and upright, turns an iPhone's HEIC into a JPEG,
     and leaves out the hidden details, such as where it was taken. */
  const shrink = async file => {
    const image = new Image();
    image.src = URL.createObjectURL(file);
    try { await image.decode(); } finally { URL.revokeObjectURL(image.src); }
    const scale = Math.min(1, LONGEST_SIDE / Math.max(image.naturalWidth, image.naturalHeight));
    canvas.width = Math.round(image.naturalWidth * scale);
    canvas.height = Math.round(image.naturalHeight * scale);
    canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
    const shape = canvas.width / canvas.height;
    const jpeg = await new Promise(done => canvas.toBlob(done, "image/jpeg", 0.82));
    if (!jpeg) throw new Error("This photo could not be drawn");
    return { jpeg, shape };
  };

  const send = async ({ jpeg, shape }) => {
    for (const pause of [...PAUSES, 0]) {
      try {
        return await post(`${photos.dataset.add}?shape=${shape}`, jpeg);
      } catch (error) {
        if (!pause) throw error;
        await new Promise(done => setTimeout(done, pause * 1000));
      }
    }
  };

  const hang = photo => {
    const figure = document.createElement("figure"), image = new Image(), remove = document.createElement("button");
    figure.dataset.id = photo.id;
    image.loading = "lazy";
    image.style.aspectRatio = photo.shape;
    image.src = photo.src;
    image.alt = "";
    remove.type = "button";
    remove.textContent = "×";
    remove.setAttribute("aria-label", "Remove this photo");
    figure.append(image, remove);
    photos.prepend(figure);
    count.textContent = photos.children.length;
  };

  /* A whole batch. The photos are made small one at a time, which is all a phone has the
     memory for, while the ones before are on their way. */
  const addAll = async files => {
    const toGo = new Set(files), sending = new Set(), unreadable = [];
    let added = 0, lost = false;
    const show = () => {
      bar.value = files.length - toGo.size;
      progress.textContent = `Adding photos: ${bar.value} of ${files.length}. Keep this page open.`;
    };
    bar.max = files.length;
    bar.hidden = false;
    add.disabled = carryOn.hidden = true;
    const awake = await navigator.wakeLock?.request("screen").catch(() => null);

    for (const file of files) {
      show();
      const small = await shrink(file).catch(() => null);
      if (small) {
        const upload = send(small).then(photo => {
          toGo.delete(file);
          if (photo.new) added += 1, hang(photo);
        }, () => { lost = true; }).finally(() => { sending.delete(upload); show(); });
        sending.add(upload);
      } else {
        toGo.delete(file);
        unreadable.push(file.name);
      }
      if (sending.size === AT_ONCE) await Promise.race(sending);
      if (lost) break;
    }
    await Promise.all(sending);

    const known = files.length - added - unreadable.length - toGo.size;
    progress.textContent = [
      added ? `Added ${added}.` : "Nothing new.",
      known && `${known} ${known === 1 ? "was" : "were"} already here.`,
      unreadable.length && `${unreadable.length} couldn't be opened here (${unreadable.slice(0, 3).join(", ")}${
        unreadable.length > 3 ? "…" : ""}). Try adding them from your phone.`,
      toGo.size && `The connection was lost with ${toGo.size} to go.`
    ].filter(Boolean).join(" ");
    left = [...toGo];
    carryOn.hidden = !left.length;
    bar.hidden = true;
    add.disabled = false;
    awake?.release();
  };

  add.addEventListener("click", () => { add.value = ""; });      // so the same photos can be picked again
  add.addEventListener("change", () => { if (add.files.length) addAll([...add.files]); });
  carryOn.addEventListener("click", () => addAll(left));
  window.addEventListener("beforeunload", event => { if (add.disabled) event.preventDefault(); });

  photos.addEventListener("click", async event => {
    const figure = event.target.closest("button") && event.target.closest("figure");
    if (!figure || !confirm("Remove this photo from their pages?")) return;
    await post(`${photos.dataset.add}/${figure.dataset.id}/remove`);
    figure.remove();
    count.textContent = photos.children.length || "";
  });
})();
