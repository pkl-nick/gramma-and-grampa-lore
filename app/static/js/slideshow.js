/*
  The photos behind the page. They move along slowly by themselves, and the arrows, or a
  swipe, let the grandparents go through them at their own pace.

  Every row goes round in a circle: a photo that has gone out of sight on the left is put
  back at the other end. Written for old iPads too, so no recent JavaScript.
*/
(function () {
  "use strict";

  var EVERY = 9000;       // from one step to the next, when nobody touches anything
  var REST = 45000;       // after a tap, so that no photo slips away while they look at it

  var wall = document.querySelector(".collage");
  var arrows = document.querySelector(".arrows");
  var rows = [].slice.call(wall.children);
  var still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var touchedAt = 0;

  function width(photo) {
    return photo.getBoundingClientRect().width;
  }

  /* How far along its row a photo is, wherever the row has moved to. */
  function along(photo) {
    return photo.getBoundingClientRect().left - photo.parentNode.getBoundingClientRect().left;
  }

  /* How much wider than the screen a row is. */
  function over(row) {
    return [].reduce.call(row.children, function (sum, photo) { return sum + width(photo); }, 0) - wall.offsetWidth;
  }

  /* Whether a row is on the screen and has enough photos to go round without a gap. */
  function goesRound(row) {
    return over(row) > Math.max.apply(null, [].map.call(row.children, width));
  }

  /* A few photos may all fit on a computer and not on a phone. There they come by again. */
  function repeat(row) {
    var photos = [].slice.call(row.children);
    while (over(row) > 1 && !goesRound(row)) {
      photos.forEach(function (photo) { row.appendChild(photo.cloneNode(true)); });
    }
  }

  function place(row, x, seconds, delay) {
    row.style.transition = seconds && !still ?
      "transform " + seconds + "s " + (seconds < 1 ? "ease-out " : "ease-in-out ") + delay + "s" : "none";
    row.style.transform = "translateX(" + x + "px)";
  }

  /* One photo further, or one back. `row.lead` is the photo at the left edge, or on its
     way there, so a tap in the middle of a step carries on smoothly from where things are. */
  function step(back, seconds) {
    rows.filter(goesRound).forEach(function (row, n) {
      var x = row.getBoundingClientRect().left;
      var last = row.lastElementChild;
      if (back) {
        if (row.lead === row.firstElementChild) {
          row.insertBefore(last, row.lead);
          x -= width(last);
        }
        row.lead = row.lead.previousElementSibling;
      } else {
        // Tapped so fast that the row would run out: go straight to where it was heading.
        if (along(last) + width(last) - along(row.lead) - width(row.lead) < wall.offsetWidth) x = -along(row.lead);
        while (row.firstElementChild !== row.lead && x + width(row.firstElementChild) < 1) {
          x += width(row.firstElementChild);
          row.appendChild(row.firstElementChild);
        }
        row.lead = row.lead.nextElementSibling;
      }
      place(row, x, 0);
      row.getBoundingClientRect();                        // so it sets off from there
      place(row, -along(row.lead), seconds, n * seconds * 0.08);
      loadAhead(row);
    });
  }

  /* Photos are loaded before they come into view, on either side, and not all at once.
     On a phone only the top row is on the screen, so the others are not loaded at all. */
  function loadAhead(row) {
    if (row.offsetWidth) [].forEach.call(row.children, function (photo) {
      if (along(photo) < wall.offsetWidth * 2 || photo === row.lastElementChild) {
        photo.firstElementChild.loading = "eager";
      }
    });
  }

  /* Also when the screen is turned, which changes the size of the photos. */
  function settle() {
    rows.forEach(function (row) {
      repeat(row);
      place(row, goesRound(row) ? -along(row.lead) : 0, 0);
      loadAhead(row);
    });
    arrows.hidden = !goesRound(rows[0]);
  }

  rows.forEach(function (row) { row.lead = row.firstElementChild; });
  settle();
  window.addEventListener("resize", settle);

  setInterval(function () {
    var telling = /asking|listening|saving/.test(document.body.getAttribute("data-state"));
    if (!still && !telling && !document.hidden && Date.now() - touchedAt > REST) step(false, 2.2);
  }, EVERY);


  // ── At their own pace ────────────────────────────────────────────────────

  function turn(back) {
    touchedAt = Date.now();
    step(back, 0.4);
  }

  arrows.firstElementChild.addEventListener("click", function () { turn(true); });
  arrows.lastElementChild.addEventListener("click", function () { turn(false); });

  var startX, startY;
  wall.addEventListener("touchstart", function (event) {
    startX = event.touches[0].clientX;
    startY = event.touches[0].clientY;
  }, { passive: true });
  wall.addEventListener("touchend", function (event) {
    var x = event.changedTouches[0].clientX - startX, y = event.changedTouches[0].clientY - startY;
    if (Math.abs(x) > 40 && Math.abs(x) > 2 * Math.abs(y)) turn(x > 0);
  });
})();
