// Small DOM helpers. User content is only ever inserted as text.

// Properties with the same name take booleans, so these must be set as attributes.
const ATTRIBUTES = ["autocapitalize", "autocorrect", "role", "spellcheck"];

export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node && !ATTRIBUTES.includes(key)) node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

const PATHS = {
  mic: "M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0z M5 10v1a7 7 0 0 0 14 0v-1 M12 18v4 M9 22h6",
  listen: "M3 17v-5a9 9 0 0 1 18 0v5 M3 14h4v7H5q-2 0-2-2z M21 14h-4v7h2q2 0 2-2z",
  leave: "M2 13Q12 3 22 13l-2 4-5-2v-3q-3-1-6 0v3l-5 2z",
  back: "M15 5l-7 7 7 7",
  send: "M12 19V5 M6 11l6-6 6 6",
  more: "M5 12h.01 M12 12h.01 M19 12h.01",
  people: "M16 20v-1a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v1 M9.5 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z M21 20v-1a4 4 0 0 0-3-3.8 M16 4.2a3.5 3.5 0 0 1 0 6.6",
  gear: "M4 7h10 M18 7h2 M16 5v4 M4 17h2 M10 17h10 M8 15v4",
  down: "M12 5v14 M6 13l6 6 6-6",
};

export function icon(name, off = false) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", off ? "icon off" : "icon");
  for (const d of off ? [PATHS[name], "M3 3L21 21"] : [PATHS[name]]) {
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

function modal(build) {
  return new Promise((resolve) => {
    const dialog = h("dialog", { class: "modal" });
    let answer = null;
    const finish = (value) => {
      answer = value;
      dialog.close();
    };
    build(dialog, finish);
    // Lifting the finger after a long press must not count as a tap outside.
    let pressed = false;
    dialog.addEventListener("pointerdown", (event) => (pressed = event.target === dialog));
    dialog.addEventListener("click", (event) => event.target === dialog && pressed && finish(null));
    dialog.addEventListener("close", () => {
      dialog.remove();
      resolve(answer);
    });
    document.body.append(dialog);
    dialog.showModal();
  });
}

// iOS-style action sheet. items: [value, label, danger]
export const choose = (title, items) => modal((dialog, finish) => {
  dialog.classList.add("sheet");
  dialog.setAttribute("aria-label", title);
  dialog.append(
    h("div", { class: "sheet-group" }, h("p", { class: "sheet-title" }, title),
      items.map(([value, text, danger]) => h("button", { class: danger ? "danger" : "", onclick: () => finish(value) }, text))),
    h("button", { class: "sheet-cancel", onclick: () => finish(null) }, "Cancel"));
});

export const confirm = (title, detail, action, preview, danger = true) => modal((dialog, finish) => {
  dialog.append(h("h2", {}, title), detail && h("p", { class: "muted" }, detail), preview,
    h("div", { class: "row" },
      h("button", { autofocus: true, onclick: () => finish(null) }, "Cancel"),
      h("button", { class: danger ? "destructive" : "primary", onclick: () => finish(true) }, action)));
});

export const prompt = (title, action, { value = "", limit = 64, username = false } = {}) => modal((dialog, finish) => {
  const input = h("input", { value, maxLength: limit, autofocus: true, "aria-label": title, enterkeyhint: "done",
    autocapitalize: username ? "none" : "sentences", autocomplete: "off",
    autocorrect: username ? "off" : "on", spellcheck: username ? "false" : "true" });
  dialog.append(h("form", { onsubmit: (event) => {
    event.preventDefault();
    if (input.value.trim()) finish(input.value.trim());
  } }, h("h2", {}, title), input,
  h("div", { class: "row" },
    h("button", { type: "button", onclick: () => finish(null) }, "Cancel"),
    h("button", { class: "primary" }, action))));
});

// Follow a one-finger horizontal swipe. allow() returns 1 for rightward, -1 for leftward or 0 to ignore it.
// Vertical movement is left to the browser, so lists keep their native scrolling.
export function onSwipe(node, { allow, move, end }) {
  node.addEventListener("touchstart", (event) => {
    if (event.touches.length !== 1) return;
    const { clientX: startX, clientY: startY } = event.touches[0];
    const direction = allow(event);
    if (!direction) return;
    // A refresh can replace the touched element, which then receives events that no longer bubble.
    const target = event.target;
    let active = false, distance = 0, speed = 0, lastX = startX, lastTime = event.timeStamp;
    const stop = () => {
      target.removeEventListener("touchmove", step);
      target.removeEventListener("touchend", lift);
      target.removeEventListener("touchcancel", cancel);
    };
    const finish = (done) => {
      stop();
      if (active) end(done);
    };
    const step = (event) => {
      if (event.touches.length !== 1) return finish(false);
      const { clientX, clientY } = event.touches[0];
      const along = (clientX - startX) * direction, across = Math.abs(clientY - startY);
      if (!active) {
        if (Math.hypot(along, across) < 10) return;
        if (along < across * 1.3) return stop();
        active = true;
      }
      if (event.cancelable) event.preventDefault();
      speed = ((clientX - lastX) * direction) / Math.max(1, event.timeStamp - lastTime);
      [lastX, lastTime, distance] = [clientX, event.timeStamp, Math.max(0, along)];
      move(distance);
    };
    // A quick flick or a third of the width completes the move. A pause before lifting is not a flick.
    const lift = (event) => {
      const flick = event.timeStamp - lastTime < 100 ? speed : 0;
      finish(flick > 0.4 || (flick > -0.4 && distance > node.clientWidth / 3));
    };
    const cancel = () => finish(false);
    target.addEventListener("touchmove", step, { passive: false });
    target.addEventListener("touchend", lift);
    target.addEventListener("touchcancel", cancel);
  }, { passive: true });
}

// Long press opens message actions, as iOS has no right click. Mouse users keep right click.
// The touched class highlights the element until the finger lifts or starts scrolling.
export function onHold(node, action) {
  let timer, x, y, fired;
  const stop = () => {
    clearTimeout(timer);
    node.classList.remove("touched");
  };
  node.addEventListener("touchstart", (event) => {
    stop();
    fired = false;
    if (event.touches.length !== 1) return;
    node.classList.add("touched");
    ({ clientX: x, clientY: y } = event.touches[0]);
    timer = setTimeout(() => {
      fired = true;
      action();
    }, 450);
  }, { passive: true });
  node.addEventListener("touchmove", (event) => {
    const touch = event.touches[0];
    if (Math.hypot(touch.clientX - x, touch.clientY - y) > 10) stop();
  }, { passive: true });
  node.addEventListener("touchend", (event) => {
    stop();
    // Otherwise lifting the finger taps whatever the sheet placed underneath it.
    if (fired) event.preventDefault();
  });
  node.addEventListener("touchcancel", stop);
  node.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    // Android and desktop browsers. A pending touch hold would open it twice.
    if (event.pointerType !== "touch") action();
  });
}
