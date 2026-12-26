/* Tells the family what happened on a page: that it was opened, and how the microphone did.
   See services/visits.py. Nobody waits for it, and nothing depends on it.
   Written for old iPads too, so no recent JavaScript. */
window.seen = function (what, detail) {
  "use strict";
  try {
    var zone = "";
    try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { /* an old browser */ }
    var request = new XMLHttpRequest();
    request.open("POST", "/seen");
    request.setRequestHeader("Content-Type", "application/json");
    request.send(JSON.stringify({ what: what, detail: detail || "", page: document.documentElement.getAttribute("data-page"),
                                  zone: zone, touch: navigator.maxTouchPoints > 1 }));
  } catch (e) { /* never in the way of a story */ }
};
window.seen("opened");
