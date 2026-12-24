/* The family page: forms that save in place, and photos made small before they are sent. */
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

  document.querySelectorAll(".person").forEach(section => {
    waitForQuestions(section);
    section.querySelectorAll("form").forEach(form => form.addEventListener("submit", async event => {
      event.preventDefault();
      const button = form.querySelector("button"), status = form.querySelector("[role=status]");
      button.disabled = true;
      status.textContent = "One moment…";
      try {
        const answer = await post(form.action, new FormData(form));
        status.textContent = answer.message;
        if (answer.question) form.querySelector("blockquote").textContent = answer.question;
        if (answer.can_change === false) button.hidden = true;
        if (answer.questions) showComingUp(section, answer.questions);
        if (answer.writing) showComingUp(section, []);
        waitForQuestions(section);
      } catch (error) {
        status.textContent = "That didn't work. Please try again.";
      }
      button.disabled = false;
    }));
  });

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
