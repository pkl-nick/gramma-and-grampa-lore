/*
  The family's chat. Every question goes to the grandparent it is meant for, or to both, and
  each answers from their own stories: her take and his take. The conversation is kept in
  this page only, and sent along each time.
*/
(() => {
  "use strict";

  const people = JSON.parse(document.getElementById("people").textContent);   // the one this page is for comes first
  const talked = document.getElementById("talked");
  const form = document.querySelector("form");
  const paper = form.querySelector("textarea");
  const button = form.querySelector(".ask button");
  const starters = document.querySelector(".starters");
  const messages = [];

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
      for (const story of found.stories) {
        const memory = make(said, "div", "memory"), link = make(memory, "a", "", story.title);
        memory.dataset.memory = "";
        Object.assign(link, { href: story.address, target: "_blank", rel: "noopener" });
        make(link, "span", "", ` · ${story.day}`);
        if (story.voice) Object.assign(make(memory, "button", "", "▶ Play"), { type: "button" }).dataset.play = story.voice;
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

  /* Asks some of them, and offers to ask whoever is left. */
  const askThem = async (whom, takes, asked) => {
    button.disabled = true;
    takes.classList.toggle("two", takes.children.length + whom.length > 1);
    const answered = await Promise.all(whom.map(person => take(person, takes, asked)));
    button.disabled = false;
    return answered.every(Boolean);
  };

  const ask = async question => {
    if (!question || button.disabled) return;
    const chosen = new FormData(form).get("whom");
    const whom = chosen === "" ? people : people.filter(person => person.id === (chosen || people[0].id));
    starters.hidden = true;
    talked.querySelectorAll(".offer").forEach(other => other.remove());
    paper.value = "";
    grow();
    make(make(talked, "div", "said user"), "p", "", question);
    messages.push({ role: "user", text: question });
    const asked = messages.slice(), takes = make(talked, "div", "takes");
    const answered = await askThem(whom, takes, asked);
    if (!answered && !paper.value) paper.value = question;      // so it does not have to be typed again
    grow();
    people.filter(person => !whom.includes(person)).forEach(other => {
      const offer = make(takes.lastElementChild, "button", "offer", `Get ${other.name}'s take`);
      offer.type = "button";
      offer.addEventListener("click", () => {
        if (button.disabled) return;
        offer.remove();
        askThem([other], takes, asked);
      });
    });
    toTheEnd();
  };

  const grow = () => {
    paper.style.height = "";
    if (paper.scrollHeight > paper.offsetHeight) paper.style.height = `${paper.scrollHeight + 2}px`;
  };

  const showChoice = () => form.querySelectorAll(".whom label").forEach(
    label => label.classList.toggle("on", label.querySelector("input").checked));

  paper.addEventListener("input", grow);
  paper.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      ask(paper.value.trim());
    }
  });
  form.addEventListener("change", showChoice);
  form.addEventListener("submit", event => {
    event.preventDefault();
    ask(paper.value.trim());
  });
  starters.addEventListener("click", event => {
    if (event.target.tagName === "BUTTON") ask(event.target.textContent);
  });
  showChoice();
})();
