/*
  A plain sheet of paper with their words on it. Tap in it, change a name, tap Save.

  openEditor({text, parts, title, help}, onSaved, onClosed) works for any page that includes
  editor.html. Written for old iPads too, so no recent JavaScript.
*/
(function () {
  "use strict";

  var form = document.getElementById("editor");
  var title = form.querySelector("h2");
  var note = form.querySelector("[role=status]");
  var save = form.querySelector(".save");
  var back = form.querySelector("[type=button]");
  var paper = form.querySelector("textarea");
  var opened = null;

  window.openEditor = function (story, onSaved, onClosed) {
    opened = { story: story, onSaved: onSaved, onClosed: onClosed };
    title.textContent = story.title;
    note.textContent = story.help;
    paper.value = story.text;
    save.disabled = false;
    form.hidden = false;
    document.documentElement.classList.add("editing");
    form.scrollTop = 0;
    paper.focus();
    paper.setSelectionRange(0, 0);
    paper.scrollTop = 0;
  };

  function close() {
    form.hidden = true;
    document.documentElement.classList.remove("editing");
    opened = null;
  }

  function hasChanged() {
    return opened && paper.value !== opened.story.text;
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (!opened || save.disabled) return;
    save.disabled = true;
    note.textContent = "One moment…";
    window.changeStory(form.dataset.words, { text: paper.value, parts: opened.story.parts }).then(function (told) {
      var onSaved = opened.onSaved;
      close();
      onSaved(told);
    }).catch(function (error) {
      console.error(error);
      save.disabled = false;
      note.textContent = "That didn't save. Your words are still here. Please tap Save again.";
    });
  });

  back.addEventListener("click", function () {
    if (hasChanged() && !window.confirm("Go back without saving what you changed?")) return;
    var onClosed = opened.onClosed;
    close();
    if (onClosed) onClosed();
  });

  window.addEventListener("beforeunload", function (event) {
    if (hasChanged()) {
      event.preventDefault();
      event.returnValue = "";
    }
  });

  /* Sends a change, and gives what the story is now. */
  window.changeStory = function (address, change) {
    return fetch(address, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(change || {})
    }).then(function (response) {
      if (!response.ok) throw new Error("The server answered " + response.status);
      return response.json();
    });
  };

  /* The words as they are on the page. */
  window.wordsIn = function (element) {
    return [].map.call(element.querySelectorAll("p"), function (p) { return p.textContent; }).join("\n\n");
  };

  // In the Storybook, where there is nothing but the story and two buttons.
  var again = document.getElementById("again");
  if (again) again.addEventListener("click", function () {
    if (!window.confirm("Delete this story and tell it again? Your question will come right back up.")) return;
    again.disabled = true;
    window.changeStory(again.dataset.startOver).then(function () {
      location.href = again.dataset.question;
    }, function (error) {
      console.error(error);
      again.disabled = false;
      document.getElementById("trouble").textContent = "That didn't work. Please try again.";
    });
  });

  var fix = document.getElementById("fix-story");
  if (fix) fix.addEventListener("click", function () {
    window.openEditor({
      text: window.wordsIn(document.getElementById("words")), parts: JSON.parse(fix.dataset.parts),
      title: "Fix the words", help: "Tap a word to change it. Then tap Save."
    }, function () { location.reload(); });
  });
})();
