/* Plays a story in their own voice: any button with data-play, on the admin page and in the chat.
   With data-from and data-to it plays that part of it. The controls lead to the rest. */
(() => {
  "use strict";

  const players = new Map();        // button -> its player

  const playerFor = button => {
    const player = document.createElement("audio");
    player.controls = true;
    player.src = button.dataset.play;
    const from = Number(button.dataset.from || 0), to = Number(button.dataset.to || Infinity);
    let part = to < Infinity;           // still playing just the part
    if (from) player.currentTime = from;
    player.again = () => {              // the button, after the part has been heard
      if (!part && to < Infinity) {
        part = true;
        player.currentTime = from;
      }
    };
    player.addEventListener("timeupdate", () => {
      if (!part || player.currentTime < to) return;
      if (!player.paused && player.currentTime < to + 1) player.pause();
      part = false;                     // from here on, the controls play on
    });
    const label = () => { button.textContent = player.paused ? "▶ Play" : "❚❚ Pause"; };
    player.addEventListener("play", () => {
      players.forEach(other => { if (other !== player) other.pause(); });       // one voice at a time
      label();
    });
    player.addEventListener("pause", label);
    player.addEventListener("error", () => {
      players.delete(button);
      player.remove();
      button.textContent = "The recording didn't load. Try again.";
    });
    button.closest("[data-memory]").append(player);
    players.set(button, player);
    return player;
  };

  document.addEventListener("click", event => {
    const button = event.target.closest("[data-play]");
    if (!button) return;
    const player = players.get(button) || playerFor(button);
    if (player.paused) player.again();
    if (player.paused) player.play().catch(() => {});       // what went wrong comes as an "error"
    else player.pause();
  });
})();
