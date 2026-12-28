/*
  The family's chat. A conversation is with one grandparent or with both, chosen at the top
  before the first question, and stays that way until a new one is started. With both, each
  answers from their own stories: her take and his take, side by side. The conversation is
  kept in this page only, and sent along each time.
*/
(() => {
  "use strict";

  const people = JSON.parse(document.getElementById("people").textContent);   // the one this page is for comes first
  const talked = document.getElementById("talked");
  const form = document.querySelector("form");
  const paper = form.querySelector("textarea");
  const button = form.querySelector(".ask button");
  const starters = document.querySelector(".starters");
  const choice = document.querySelector(".whom");
  const chosen = document.querySelector(".chosen");
  const messages = [];
  let whom = people.slice(0, 1);        // whose takes this conversation is about

  const make = (parent, tag, className = "", text = "") => {
    const element = parent.appendChild(document.createElement(tag));
    element.className = className;
    element.textContent = text;
    return element;
  };

  const write = (said, text) => {
    said.querySelectorAll("p").forEach(paragraph => paragraph.remove());
    text.split(/\n{2,}/).forEach(paragraph => make(said, "p", "", paragraph));
  };

  const toTheEnd = () => window.scrollTo(0, document.body.scrollHeight);

  /* One grandparent's answer to what has been asked. Returns whether there was one. */
  const take = async (person, takes, asked) => {
    const said = make(takes, "div", "said assistant waiting");
    make(said, "h2", "", `${person.name}'s take`);
    write(said, `Looking through ${person.name}'s stories…`);
    toTheEnd();
    try {
      const response = await fetch(person.address, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages: asked })
      });
      const found = await response.json();
      if (found.error) throw found;
      write(said, found.answer);
      for (const passage of found.passages) {
        const memory = make(said, "div", "memory");
        memory.dataset.memory = "";
        make(memory, "blockquote", "", `“${passage.quote}”`);
        const link = make(memory, "a", "", passage.title);
        Object.assign(link, { href: passage.address, target: "_blank", rel: "noopener" });
        make(link, "span", "", ` · ${passage.day}`);
        if (passage.voice) {
          const play = Object.assign(make(memory, "button", "", "▶ Play"), { type: "button" });
          Object.assign(play.dataset, { play: passage.voice, from: passage.start, to: passage.end });
        }
      }
      messages.push({ role: "assistant", who: person.id, text: found.answer });
      return true;
    } catch (problem) {
      write(said, problem.error || "That didn't work. Please try again.");
      return false;
    } finally {
      said.classList.remove("waiting");
    }
  };

  const ask = async question => {
    if (!question || button.disabled) return;
    starters.hidden = true;
    settle();
    paper.value = "";
    grow();
    make(make(talked, "div", "said user"), "p", "", question);
    messages.push({ role: "user", text: question });
    const asked = messages.slice(), takes = make(talked, "div", whom.length > 1 ? "takes two" : "takes");
    button.disabled = true;
    const answered = await Promise.all(whom.map(person => take(person, takes, asked)));
    button.disabled = false;
    if (!answered.every(Boolean) && !paper.value) paper.value = question;      // so it does not have to be typed again
    grow();
    toTheEnd();
  };

  /* The conversation has begun, so whose takes it is about is settled. */
  const settle = () => {
    if (choice) choice.hidden = true;
    chosen.hidden = false;
    chosen.querySelector("strong").textContent =
      whom.length > 1 ? `${whom.map(person => person.name).join(" and ")}, each their own take` : `${whom[0].name}'s take`;
  };

  const grow = () => {
    paper.style.height = "";
    if (paper.scrollHeight > paper.offsetHeight) paper.style.height = `${paper.scrollHeight + 2}px`;
  };

  const choose = () => {
    if (!choice) return;
    const picked = choice.querySelector("input:checked").value;
    whom = picked ? people.filter(person => person.id === picked) : people;
    choice.querySelectorAll("label").forEach(label => label.classList.toggle("on", label.querySelector("input").checked));
  };

  paper.addEventListener("input", grow);
  paper.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      ask(paper.value.trim());
    }
  });
  if (choice) choice.addEventListener("change", choose);
  chosen.querySelector("button").addEventListener("click", () => {
    if (button.disabled) return;        // an answer is on its way
    talked.querySelectorAll("audio").forEach(player => player.pause());
    talked.replaceChildren(starters);
    messages.length = 0;
    starters.hidden = false;
    if (choice) choice.hidden = false;
    chosen.hidden = true;
    window.scrollTo(0, 0);
    paper.focus();
  });
  form.addEventListener("submit", event => {
    event.preventDefault();
    ask(paper.value.trim());
  });
  starters.addEventListener("click", event => {
    if (event.target.tagName === "BUTTON") ask(event.target.textContent);
  });
  choose();
})();
