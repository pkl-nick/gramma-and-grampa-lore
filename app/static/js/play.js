/* Plays a story in their own voice: any button with data-play, on the admin page and in the chat. */
(() => {
  "use strict";

  const players = new Map();        // button -> its player

  const playerFor = button => {
    const player = document.createElement("audio");
    player.controls = true;
    player.src = button.dataset.play;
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
    if (player.paused) player.play().catch(() => {});       // what went wrong comes as an "error"
    else player.pause();
  });
})();
