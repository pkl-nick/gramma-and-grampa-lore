/* Draws the usage plots on the admin page, from the numbers of services/usage.py. */
(() => {
  "use strict";

  const usage = document.getElementById("usage");
  const plots = usage.querySelector(".plots"), facts = usage.querySelector(".facts"), tables = usage.querySelector(".tables");
  const legend = usage.querySelector(".legend"), status = usage.querySelector("[role=status]");
  const days = document.getElementById("usage-days"), who = document.getElementById("usage-who");
  let asked = 0;

  const make = (tag, name, text) => {
    const element = document.createElement(tag);
    if (name) element.className = name;
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const sum = values => values.reduce((total, value) => total + value, 0);
  const short = value => String(Math.round(value * 10) / 10);

  /* The top of the scale: a round number that halves into another one. */
  const roundUp = most => {
    if (most <= 2) return 2;
    const ten = 10 ** Math.floor(Math.log10(most));
    return [1, 2, 4, 6, 8, 10].map(step => step * ten).find(top => top >= most && top % 2 === 0);
  };

  const pieces = (bar, top, side) => bar.values.map((value, person) => {
    const piece = make("i", `s${person}`);
    piece.style[side] = `${value / top * 100}%`;
    return value ? piece : null;
  }).filter(Boolean);

  const draw = (plot, people) => {
    const figure = make("figure", "plot"), heading = make("figcaption");
    heading.append(make("b", "", plot.title), make("span", "", plot.total), make("small", "", plot.about));
    const totals = plot.bars.map(bar => sum(bar.values)), most = Math.max(...totals), top = roundUp(most);
    const area = make("div", plot.sideways ? "area sideways" : "area"), tip = make("div", "tip");
    area.tabIndex = 0;
    area.setAttribute("role", "group");
    area.setAttribute("aria-label", `${plot.title}. Use the arrow keys to go through it.`);
    tip.setAttribute("role", "status");
    tip.hidden = true;

    if (!plot.sideways) for (const part of [1, .5, 0]) {
      const line = make("div", "line", short(top * part));
      line.style.bottom = `${part * 100}%`;
      area.append(line);
    }
    const bars = make("div", "bars");
    const bands = plot.bars.map((bar, index) => {
      const band = make("div", "band"), stack = make("div", "stack");
      stack.append(...pieces(bar, top, plot.sideways ? "width" : "height"));
      if (plot.sideways) {
        band.append(make("span", "name", bar.tick), stack);
        stack.append(make("span", "value", short(totals[index])));
      } else {
        band.append(stack);
        if (most && index === totals.indexOf(most)) {      // only the highest one gets its number
          const peak = make("span", "peak", short(most));
          peak.style.bottom = `${most / top * 100}%`;
          band.append(peak);
        }
      }
      bars.append(band);
      return band;
    });
    area.append(bars);
    if (!most) area.append(make("p", "empty", "Nothing yet"));

    let at = -1;
    const show = index => {
      if (at >= 0) bands[at].classList.remove("on");
      at = index;
      tip.hidden = at < 0;
      if (at < 0) return;
      const bar = plot.bars[at], band = bands[at];
      band.classList.add("on");
      tip.replaceChildren(make("small", "", bar.label), ...people.map((person, number) => {
        const row = make("div");
        row.append(make("i", `s${number}`), make("b", "", short(bar.values[number])),
                   ` ${plot.unit[bar.values[number] === 1 ? 0 : 1]} · ${person}`);
        return row;
      }));
      const room = area.clientWidth - tip.offsetWidth;
      const middle = plot.sideways ? area.clientWidth / 2 : band.offsetLeft + bars.offsetLeft + band.offsetWidth / 2;
      tip.style.left = `${Math.max(0, Math.min(room, middle - tip.offsetWidth / 2))}px`;
      tip.style.top = plot.sideways ? `${band.offsetTop - tip.offsetHeight - 4}px` : `${-tip.offsetHeight - 4}px`;
    };
    bands.forEach((band, index) => {
      band.addEventListener("pointerenter", () => show(index));
      band.addEventListener("pointerdown", () => show(index));
    });
    area.addEventListener("pointerleave", event => { if (event.pointerType === "mouse") show(-1); });
    area.addEventListener("blur", () => show(-1));
    area.addEventListener("focus", () => { if (at < 0 && area.matches(":focus-visible")) show(plot.from_start || plot.sideways ? 0 : bands.length - 1); });
    area.addEventListener("keydown", event => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (event.key === "Escape") show(-1);
      if (!step) return;
      event.preventDefault();
      show(Math.max(0, Math.min(bands.length - 1, at + step)));
    });
    area.append(tip);
    figure.append(heading, area);

    if (!plot.sideways) {
      const ticks = make("div", "ticks");
      ticks.append(...plot.bars.map(bar => make("span", "", bar.tick)));
      figure.append(ticks);
      /* As many labels as fit, always with the last day, or from midnight on. */
      const thin = () => {
        const each = ticks.clientWidth / plot.bars.length;
        const step = [1, 2, 3, 6, 7, 12, 14].find(count => count * each >= 54) || plot.bars.length;
        [...ticks.children].forEach((tick, index) => {
          tick.hidden = (plot.from_start ? index : plot.bars.length - 1 - index) % step !== 0;
        });
      };
      new ResizeObserver(thin).observe(ticks);
    }
    return figure;
  };

  const table = (plot, people) => {
    const box = make("table"), head = make("tr");
    box.append(make("caption", "", plot.title));
    head.append(...[plot.across, ...people].map(name => { const cell = make("th", "", name); cell.scope = "col"; return cell; }));
    box.append(head, ...plot.bars.filter(bar => sum(bar.values)).map(bar => {
      const row = make("tr"), name = make("th", "", bar.label);
      name.scope = "row";
      row.append(name, ...bar.values.map(value => make("td", "", short(value))));
      return row;
    }));
    return box;
  };

  const load = async () => {
    const mine = ++asked;
    usage.classList.add("waiting");
    try {
      const response = await fetch(`${usage.dataset.numbers}?days=${days.value}&who=${who.value}`);
      if (!response.ok) throw new Error(response.status);
      const numbers = await response.json();
      if (mine !== asked) return;
      facts.replaceChildren(...numbers.facts.map(fact => {
        const tile = make("div");
        tile.append(make("dt", "", fact.label), make("dd", "", fact.value));
        return tile;
      }));
      legend.replaceChildren(...numbers.people.map((person, number) => {
        const key = make("span", "", person);
        key.prepend(make("i", `s${number}`));
        return key;
      }));
      plots.replaceChildren(...numbers.plots.map(plot => draw(plot, numbers.people)));
      tables.replaceChildren(...numbers.plots.map(plot => table(plot, numbers.people)));
      status.textContent = "";
    } catch (error) {
      if (mine === asked) status.textContent = "The plots didn't load. Please try again.";
    }
    if (mine === asked) usage.classList.remove("waiting");
  };
  days.addEventListener("change", load);
  who.addEventListener("change", load);
  load();
})();
