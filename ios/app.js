// Views and user actions for iPhone and iPad. Mirrors client/window.py.
import { ENDPOINT } from "./config.js";
import { choose, confirm, h, icon, onHold, onSwipe, prompt } from "./dom.js";
import { choosePicture, decode, encode } from "./images.js";
import { Session, VERSION } from "./protocol.js";
import { State } from "./state.js";
import { Call, loadSdk } from "./voice.js";

const ERRORS = {
  build_required: "This server does not accept phones yet. Try again later.",
  mobile_closed: "Sign-in on phones is not open yet. Try again later.",
  registration_closed: "New accounts cannot be created on phones right now. You can still log in.",
  dm_unavailable: "Direct messages are only available in the Windows app for now.",
  voice_full: "This voice channel already has eight participants.",
  voice_busy: "Leave your current voice channel first.",
  voice_unavailable: "Voice is unavailable. Try again later.",
  signed_out: "An operator ended this session. You can log in again.",
  banned: "This account is suspended. Contact the server operator.",
  rate_limited: "Too many requests. Wait a moment and try again.",
  update_required: "This version is no longer supported. Close SuperApp and open it again to update.",
  login: "Incorrect username or password.",
  registration: "Could not create your account. Try a different username.",
  in_use: "Could not log in. If SuperApp is open on another device, log out there first.",
  network: "Connection lost. Check your internet connection and try again.",
  expired: "Your session expired. Please log in again.",
  unauthorized: "Your session expired. Please log in again.",
  forbidden: "You don’t have permission to do that.",
  invalid_data: "Check the details and try again.",
  unknown_user: "Could not find a unique match for that username.",
  self: "Choose someone other than yourself.",
  conflict: "That request or name already exists.",
  already_member: "This user is already a member.",
  wrong_state: "This request has already been handled.",
  protocol: "The server sent an unexpected response.",
  send: "Could not send your message. Please try again.",
  unavailable: "The service is temporarily unavailable. Please try again.",
};
const ROLES = { owner: "Owner", admin: "Administrator", member: "Member" };
const CHATS = ["dm", "channel", "global"];
const THEMES = [["clean", "Clean"], ["filled", "Filled"], ["outlined", "Outlined"]]; // same keys as client/widgets.py
const SESSION_MS = 24 * 60 * 60 * 1000;
const REJOIN_MS = 2 * 60 * 1000; // how long a dropped call waits for the connection
const RETRY = [0, 3, 6, 10, 15, 15, 20, 20];

const app = document.querySelector("#app");
const toasts = document.querySelector("#toast");
const wide = matchMedia("(min-width: 820px)");

let session = null; // live connection
let account = null; // sign-in details, in memory only, to resume after iOS suspends the app
let state = null;
let online = false;
let retries = 0;
let retryTimer, poll, reader, refreshTimer, toastTimer;
let side = null; // server whose channels fill the sidebar
let opened = false; // phone layout: is a page covering the sidebar?
let depth = 0;
let view = {}; // elements of the current page
let drafts = new Map();
let editing = null;
let sending = false;
let pendingRead = false;
let lastRead = {};
let pictures = new Map(); // "user:name" or "space:id" -> [revision, data URL]
let fetching = new Set();
let shown = ""; // last rendered snapshot
let voice = null;
let joining = null;
let rejoin = null; // the call to return to after a lost connection
const call = new Call(voiceEvent, () => session?.submit("voice_leave"));

const settings = {
  read(key, fallback) {
    try {
      return JSON.parse(localStorage.getItem("superapp." + key)) ?? fallback;
    } catch {
      return fallback;
    }
  },
  write(key, value) {
    try {
      localStorage.setItem("superapp." + key, JSON.stringify(value));
    } catch { /* Private browsing. The choice lasts until the app closes. */ }
  },
};

/* ---------- Connection ---------- */

function connect() {
  clearTimeout(retryTimer);
  const current = (session = new Session(ENDPOINT, (event, info) => {
    if (session === current) receive(event, info);
  }));
  current.open(account.user, account.password, account.register);
}

function receive(event, info) {
  if (event === "closed") disconnected(info);
  else if (event === "ready") ready(info);
  else if (event === "reply") reply(info);
  else if (event === "denied") denied(info);
  else {
    if (info.event === "changed") reloadChanged(info);
    refreshTimer ??= setTimeout(() => {
      refreshTimer = null;
      session?.submit("sync");
    }, 1000);
  }
}

function ready(info) {
  account.register = false;
  online = true;
  retries = 0;
  const first = !state;
  if (first) {
    state = new State(account.user);
    history.replaceState({ depth: 0 }, "");
  }
  state.stale = true;
  sending = pendingRead = false;
  if (editing) editing.saving = false;
  fetching.clear();
  clearInterval(poll);
  clearInterval(reader);
  poll = setInterval(() => session?.submit("sync"), 20000);
  reader = setInterval(markVisible, 450);
  if (first) {
    app.className = "";
    app.replaceChildren(h("nav", { class: "nav", "aria-label": "Conversations" }), h("main", { class: "page" }));
  }
  shown = "";
  applySnapshot(info);
  if (!first && state.stream && !state.loaded) load();
  if (rejoin) returnToVoice();
}

function disconnected({ code, registered }) {
  online = false;
  session = null;
  if (registered && account) account.register = false;
  clearInterval(poll);
  clearInterval(reader);
  clearTimeout(refreshTimer);
  refreshTimer = null;
  const channel = voice?.channel ?? joining;
  if (channel) rejoin ??= { channel, deaf: voice?.deaf, until: Date.now() + REJOIN_MS };
  joining = null;
  call.hangUp(false, true);
  const resumable = state && account && Date.now() < account.until && ["network", "in_use", "rate_limited"].includes(code);
  if (!resumable || (code !== "network" && retries >= RETRY.length)) return signedOut(code);
  if (sending) toast("Connection lost while sending. Check the conversation before sending again.");
  banner();
  // iOS stops background work, so wait for the app to return to the screen.
  if (document.hidden) return;
  const wait = Math.max(RETRY[Math.min(retries, RETRY.length - 1)], code === "rate_limited" ? 15 : 0);
  retries += 1;
  clearTimeout(retryTimer);
  retryTimer = setTimeout(connect, wait * 1000);
}

function resume() {
  if (document.hidden || !state || !account) return;
  call.wake();
  if (session) return session.check();
  retries = 0;
  connect();
}

function signedOut(code) {
  const { user = "", register = false } = account || {};
  account = null;
  clearTimeout(retryTimer);
  document.querySelectorAll("dialog").forEach((dialog) => dialog.close());
  if (depth) history.go(-depth);
  state = editing = voice = joining = rejoin = null;
  side = null;
  opened = false;
  view = {};
  drafts = new Map();
  pictures = new Map();
  lastRead = {};
  if (code) loginView(code === "in_use" ? false : register, ERRORS[code] || "Could not connect to the server.", user);
  else loginView();
}

function logOut() {
  const old = session;
  session = null;
  online = false;
  clearInterval(poll);
  clearInterval(reader);
  call.hangUp(false, true);
  old?.close();
  signedOut();
}

// Send a user action, or explain why nothing happened.
function act(op, data = {}, context = {}) {
  if (!online) {
    toast("Reconnecting. Try again in a moment.");
    return false;
  }
  session.submit(op, data, context);
  return true;
}

/* ---------- Replies ---------- */

function reply(info) {
  const { op, data } = info;
  const current = info.generation === state.generation;
  if (op === "sync") applySnapshot(data);
  else if (op === "history" || op === "global_history") {
    if ("changed" in info) {
      if (current) {
        state.changed(info.changed, data.posts);
        renderPosts();
      }
    } else if (state.history(info.generation, data, info.older)) renderPosts(info.older);
  } else if (op === "send" || op === "global_send") {
    sending = false;
    if (drafts.get(info.key) === info.draft) drafts.delete(info.key);
    if (current) {
      if (!editing && view.input?.value === info.draft) setInput("");
      view.pinned = true;
      load();
    }
    updateComposer();
  } else if (op === "edit" || op === "delete") {
    if (current) {
      if (op === "edit" && editing?.id === info.editing) stopEditing();
      reloadChanged(data);
    }
    session.submit("sync");
  } else if (op === "mark_read") {
    pendingRead = false;
    lastRead[info.stream] = info.id;
    if ((state.unread[info.stream]?.[1] || 0) <= info.id) {
      delete state.unread[info.stream];
      update();
    }
  } else if (op === "get_avatars") {
    info.names.forEach((name) => fetching.delete("user:" + name));
    for (const [name, [revision, image]] of Object.entries(data.avatars)) savePicture("user:" + name, revision, image);
    paint();
  } else if (op === "get_icon") {
    fetching.delete("space:" + info.space);
    if (data.icon) savePicture("space:" + info.space, data.icon_version, data.icon);
    paint();
  } else if (op === "voice_join") {
    if (joining) call.join(data);
    else session.submit("voice_leave");
  } else {
    if (info.done) toast(info.done);
    session.submit("sync");
  }
}

function denied(info) {
  const { op, code } = info;
  if (op === "get_avatars" || op === "get_icon") return;
  if (op === "mark_read") {
    pendingRead = false;
    return;
  }
  if (op === "send" || op === "global_send") {
    sending = false;
    updateComposer();
  }
  if (op === "edit" && editing) {
    editing.saving = false;
    updateComposer();
  }
  if (op === "voice_join") {
    joining = rejoin = null;
    call.hangUp(false, true);
  }
  if (op !== "sync") toast(ERRORS[code] || "Could not complete that action.", true);
  if (code === "forbidden") session.submit("sync");
}

function applySnapshot(data) {
  const requests = state.requests;
  const unread = state.unread;
  const known = state.links.length + state.spaces.length + state.invites.length > 0 || Object.keys(unread).length > 0;
  const kept = state.update(data);
  if (!kept && !wide.matches && opened) {
    opened = false;
    if (depth) history.go(-depth);
  }
  if (side && !state.spaces.some((s) => s.id === side)) side = null;
  if (voice && !voiceChannel()) call.hangUp();
  if (known) {
    const visible = atEnd() ? state.stream : "";
    const fresh = Object.entries(state.unread).some(([key, [, last]]) =>
      !key.startsWith("dm:") && key !== visible && last > (unread[key]?.[1] || 0));
    if ([...state.requests].some((key) => !requests.has(key))) toast("New friend request or invitation");
    else if (fresh) toast("New message");
  }
  if (state.spaces.some((s) => s.voice_channels?.length)) loadSdk().catch(() => {});
  const signature = JSON.stringify([state.links, state.invites, state.spaces, state.unread, state.avatars]);
  if (signature !== shown || !kept) update();
  shown = signature;
  if (state.stream && state.loaded &&
      (state.stale || state.unread[state.stream]?.[1] > (state.posts.at(-1)?.id || 0))) load();
}

/* ---------- Navigation ---------- */

function navigate(page, target = {}) {
  stopEditing();
  state.select(page, target);
  const space = state.space;
  if (space) side = space.kind === "server" ? space.id : null;
  if (!wide.matches && (!opened || page === "members")) history.pushState({ depth: ++depth }, "");
  opened = true;
  render();
}

function goBack() {
  if (depth) history.back();
  else stepBack();
}

function stepBack() {
  if (state.page === "members") {
    const channel = state.target.back;
    state.select("channel", { channel });
  } else opened = false;
  document.activeElement?.blur();
  stopEditing();
  render();
}

addEventListener("popstate", (event) => {
  const forward = (event.state?.depth || 0) > depth;
  depth = event.state?.depth || 0;
  if (!state || opened === forward) return;
  // Safari has already animated its own edge swipe. Do not slide a second time.
  const animated = event.hasUAVisualTransition;
  if (animated) app.classList.add("dragging");
  if (forward) {
    opened = true;
    render();
  } else stepBack();
  if (animated) {
    void app.offsetWidth;
    app.classList.remove("dragging");
  }
});

// Swipe right from a page to the menu, and left to return to the last page. The panes follow the finger.
onSwipe(app, {
  allow: (event) => {
    const x = event.touches[0].clientX;
    // The outer edges belong to Safari's own back and forward gestures.
    if (!state || wide.matches || x < 24 || x > innerWidth - 24 || event.target.closest("input, textarea")) return 0;
    return opened ? 1 : -1;
  },
  move: (distance) => {
    // Members returns to its chat, not to the menu, so there is no pane to reveal.
    if (!state || (opened && state.page === "members")) return;
    const width = app.clientWidth, moved = Math.min(distance / width, 1);
    const shown = opened ? 1 - moved : moved;
    app.classList.add("dragging");
    app.querySelector(".page").style.transform = `translateX(${(1 - shown) * 100}%)`;
    app.querySelector(".nav").style.transform = `translateX(${shown * -22}%)`;
  },
  end: (done) => {
    app.classList.remove("dragging");
    for (const pane of app.querySelectorAll(".nav, .page")) pane.style.transform = "";
    if (!done || !state) return;
    if (!opened) reopen();
    else {
      // history.back() answers later. Start the transition now so the page does not bounce.
      if (state.page !== "members") app.classList.remove("opened");
      goBack();
    }
  },
});

function reopen() {
  history.pushState({ depth: ++depth }, "");
  opened = true;
  render();
}

// Replacing an element under a finger swallows the tap or stops the scroll, so background updates wait.
let touching = false, waiting = false, scrolled = 0, updateTimer;
function lifted() {
  touching = false;
  if (waiting) setTimeout(update, 60);
}
addEventListener("touchstart", ({ target }) => {
  touching = true;
  // Listen on the target. Pointer events are cancelled as soon as scrolling starts.
  const lift = (event) => {
    target.removeEventListener("touchend", lift);
    target.removeEventListener("touchcancel", lift);
    if (!event.touches.length) lifted();
  };
  target.addEventListener("touchend", lift);
  target.addEventListener("touchcancel", lift);
}, { capture: true, passive: true });
addEventListener("pointerdown", (event) => event.pointerType !== "touch" && (touching = true), true);
for (const type of ["pointerup", "pointercancel"]) {
  addEventListener(type, (event) => event.pointerType !== "touch" && lifted(), true);
}
addEventListener("scroll", () => (scrolled = performance.now()), { capture: true, passive: true });

function update() {
  clearTimeout(updateTimer);
  waiting = touching;
  if (touching) return;
  // Let a list finish gliding after the finger lifts.
  if (performance.now() - scrolled < 150) updateTimer = setTimeout(update, 160);
  else render();
}

const channelKeys = (space) => space.channels.map((c) => "channel:" + c.id);

function render() {
  if (!state) return;
  app.classList.toggle("opened", opened);
  renderNav();
  renderPage();
  banner();
  paint();
}

function badge(keys) {
  const count = state.count(keys);
  return count ? h("span", { class: "badge", "aria-label": `${count} unread` }, count > 99 ? "99+" : String(count)) : null;
}

function row(text, action, { selected, keys = [], lead, trail } = {}) {
  return h("button", { class: selected ? "item selected" : "item", onclick: action },
    lead, h("span", { class: "grow" }, text), trail, badge(keys));
}

function renderNav() {
  const nav = app.querySelector(".nav");
  const lists = [".rail", ".side-list"];
  const offsets = lists.map((list) => nav.querySelector(list)?.scrollTop || 0);
  const groups = state.spaces.filter((s) => s.kind === "group");
  const groupKeys = groups.flatMap(channelKeys);
  const homeKeys = ["global", ...groupKeys];
  const server = state.spaces.find((s) => s.id === side);

  const tile = (text, name, active, keys, action, picture) => h("button", {
    class: active ? "tile active" : "tile", onclick: action, "aria-label": name, "aria-current": active ? "true" : null },
  h("span", { class: "face", "data-picture": picture || null }, text), state.count(keys) ? h("span", { class: "dot" }) : null);

  const rail = h("div", { class: "rail" },
    tile("S4", "Home", !server, homeKeys, () => openSide(null)),
    state.spaces.filter((s) => s.kind === "server").map((s) => tile(s.name.slice(0, 2).toUpperCase(), s.name, s === server,
      channelKeys(s), () => openSide(s), s.icon_version ? "space:" + s.id : null)),
    h("button", { class: "tile", "aria-label": "Create server", onclick: () => ask("create", "name", "New server", { kind: "server" }) }, "+"));

  nav.replaceChildren(h("div", { class: "columns" }, rail, h("div", { class: "side" },
    h("header", {}, h("h1", {}, server ? server.name : "SuperApp"),
      server && server.role !== "member" && "icon_version" in server &&
        h("button", { class: "round", "aria-label": "Server settings", onclick: () => spaceOptions(server) }, icon("more"))),
    h("div", { class: "side-list" }, server ? serverList(server) : homeList(groupKeys)))),
    accountPanel());
  lists.forEach((list, i) => (nav.querySelector(list).scrollTop = offsets[i]));
  const total = state.count([...homeKeys, ...state.spaces.flatMap(channelKeys)].filter((key, i, all) => all.indexOf(key) === i));
  document.title = total ? `(${total}) SuperApp` : "SuperApp";
}

function openSide(space) {
  side = space ? space.id : null;
  if (wide.matches) navigate(space ? "channel" : "friends", space ? { channel: space.channels[0].id } : {});
  else render();
}

function homeList(groupKeys) {
  const requests = state.requests.size;
  const at = (page) => ({ selected: wide.matches && state.page === page });
  return [
    row("Friends", () => navigate("friends"), at("friends")),
    row("Requests", () => navigate("requests"), { ...at("requests"),
      trail: requests ? h("span", { class: "badge" }, String(requests)) : null }),
    row("#  Global chat", () => navigate("global"), { ...at("global"), keys: ["global"] }),
    row("Group chats", () => navigate("groups"), { ...at("groups"), keys: groupKeys }),
    h("h2", { class: "section" }, "Direct messages"),
    h("p", { class: "muted pad" }, ERRORS.dm_unavailable),
  ];
}

function serverList(server) {
  const manager = server.role !== "member";
  return [
    h("h2", { class: "section" }, "Text channels"),
    server.channels.map((c) => row("#  " + c.name, () => navigate("channel", { channel: c.id }), {
      selected: wide.matches && state.target.channel === c.id, keys: ["channel:" + c.id] })),
    manager && h("button", { class: "add", onclick: () => ask("channel", "name", "New channel", { space: server.id }) }, "+  Channel"),
    server.voice_channels && h("h2", { class: "section" }, "Voice channels"),
    server.voice_channels?.map((c) => [
      row(c.name, () => joinVoice(c.id), { selected: voice?.channel === c.id, lead: icon("listen"),
        trail: h("span", { class: "muted" }, joining === c.id ? "Joining…" : `${c.people.length}/8`) }),
      c.people.map((name) => h("p", { class: "seat" }, name)),
    ]),
    manager && server.voice_channels &&
      h("button", { class: "add", onclick: () => ask("voice_create", "name", "New voice channel", { space: server.id }) }, "+  Voice channel"),
  ];
}

function accountPanel() {
  const person = h("div", { class: "me" }, avatar(state.user, online), h("span", { class: "grow name" }, state.user));
  const cog = h("button", { class: "round", "aria-label": "Settings", onclick: () => navigate("settings") }, icon("gear"));
  if (!voice) {
    person.append(cog);
    return h("footer", {}, person);
  }
  const space = state.spaces.find((s) => s.id === voice.space);
  person.append(...voiceButtons("round"), cog);
  return h("footer", { class: "in-call" },
    h("div", { class: "call" },
      h("button", { class: "grow plain", onclick: () => (voice.blocked ? call.unblock() : joinVoice(voice.channel)) },
        h("strong", { class: voice.blocked || voice.reconnecting ? "" : "good" },
          voice.reconnecting ? "Reconnecting…" : voice.blocked ? "Tap to turn on sound" : "Voice connected"),
        h("span", { class: "muted" }, `${voiceChannel()?.name || ""} / ${space?.name || ""}`)),
      h("button", { class: "round red", "aria-label": "Leave voice", onclick: () => call.hangUp() }, icon("leave"))),
    person);
}

function banner() {
  app.classList.toggle("offline", !online);
}

/* ---------- Pages ---------- */

function renderPage() {
  const key = state.page + JSON.stringify(state.target);
  const page = app.querySelector(".page");
  if (CHATS.includes(state.page)) {
    if (view.generation !== state.generation) chatPage(page, key);
    renderHeader();
    renderPosts();
    return;
  }
  const scroll = view.key === key ? page.querySelector(".content")?.scrollTop : 0;
  const pages = { friends: friendsPage, requests: friendsPage, groups: groupsPage, members: membersPage,
    settings: settingsPage, voice: voicePage };
  const [title, action, content] = pages[state.page]();
  view = { key };
  page.replaceChildren(h("header", {}, backButton(), h("h1", { class: "grow" }, title), action),
    h("div", { class: "content" }, content));
  page.querySelector(".content").scrollTop = scroll || 0;
}

const backButton = () => h("button", { class: "round back", "aria-label": "Back", onclick: goBack }, icon("back"));

function card(name, detail, buttons = [], { online: present, picture = true, good } = {}) {
  return h("div", { class: "card" },
    picture ? avatar(name, present) : h("span", { class: "avatar" }, name.slice(0, 1).toUpperCase()),
    h("div", { class: "grow" }, h("strong", {}, name), detail && h("span", { class: good ? "good" : "muted" }, detail)),
    h("div", { class: "buttons" }, buttons.map(([text, action, style]) => h("button", { class: style || "", onclick: action }, text))));
}

const empty = (text) => h("p", { class: "muted empty" }, text);

function friendsPage() {
  const requests = state.page === "requests";
  const add = h("button", { class: "primary small", onclick: () => ask("request", "user", "Add friend", {}, "Friend request sent") }, "+  Add friend");
  const cards = requests ? state.invites.map((i) => card(i.name, "Invited by " + i.inviter, [
    ["Decline", () => act("decline", { space: i.id })], ["Join", () => act("join", { space: i.id }), "primary"]], { picture: false })) : [];
  for (const { name, accepted, outgoing, online: present } of state.links) {
    if (accepted === requests) continue;
    if (accepted) {
      cards.push(card(name, present ? "Online" : "Offline", [
        ["Remove", () => sure("Remove this friend?", "", "Remove", "unfriend", { user: name }), "danger"]],
        { online: present, good: present }));
    } else if (outgoing) {
      cards.push(card(name, "Friend request sent", [["Cancel request", () => act("cancel", { user: name })]]));
    } else {
      cards.push(card(name, "Wants to be your friend", [
        ["Decline", () => act("reject", { user: name })], ["Accept", () => act("accept", { user: name }), "primary"]]));
    }
  }
  return [requests ? "Requests" : "Friends", add,
    cards.length ? cards : empty(requests ? "No pending requests." : "Add a friend using their username.")];
}

function groupsPage() {
  const groups = state.spaces.filter((s) => s.kind === "group");
  return ["Group chats",
    h("button", { class: "primary small", onclick: () => ask("create", "name", "New group chat", { kind: "group" }) }, "+  New"),
    groups.length ? groups.map((g) => h("button", { class: "card", onclick: () => navigate("channel", { channel: g.channels[0].id }) },
      h("span", { class: "avatar" }, g.name.slice(0, 1).toUpperCase()),
      h("div", { class: "grow" }, h("strong", {}, g.name),
        h("span", { class: "muted" }, `${g.members.length === 1 ? "1 member" : g.members.length + " members"}  ·  ${ROLES[g.role]}`)),
      badge(channelKeys(g)))) : empty("Create a group chat or accept an invitation in Requests.")];
}

function membersPage() {
  const space = state.space;
  const { id, role } = space;
  const managing = role !== "member";
  const content = [];
  if (managing) {
    content.push(h("button", { class: "primary", onclick: () => ask("invite", "user", "Invite by username", { space: id }, "Invitation sent") }, "+  Invite by username"));
    content.push(...space.pending.map((name) => card(name, "Invited", [["Revoke invite", () => act("revoke", { user: name, space: id })]])));
  }
  const sections = space.kind === "group" ? [["", "Members"]] : [["owner", "Owner"], ["admin", "Administrators"], ["member", "Members"]];
  for (const [rank, title] of sections) {
    const people = space.members.filter((m) => !rank || m.role === rank)
      .sort((a, b) => b.online - a.online || a.name.localeCompare(b.name, undefined, { sensitivity: "base" }));
    if (!people.length) continue;
    content.push(h("h2", { class: "section" }, `${title}  ·  ${people.length}`));
    content.push(...people.map((m) => {
      const options = [];
      if (role === "owner" && m.role !== "owner") options.push(m.role === "member" ? ["promote", "Make admin"] : ["demote", "Make member"]);
      if ((role === "owner" && m.role !== "owner") || (role === "admin" && m.role === "member")) options.push(["remove", "Remove from " + space.kind, true]);
      return h("div", { class: "card slim" }, avatar(m.name, m.online),
        h("div", { class: "grow" }, h("strong", {}, m.name), h("span", { class: "muted" }, ROLES[m.role])),
        options.length ? h("button", { class: "round", "aria-label": "Manage " + m.name, onclick: async () => {
          const op = await choose(m.name, options);
          if (op === "remove") sure("Remove this member?", "", "Remove", op, { space: id, user: m.name });
          else if (op) act(op, { space: id, user: m.name });
        } }, icon("more")) : null);
    }));
  }
  if (role !== "owner") content.push(h("button", { class: "danger", onclick: () => sure("Leave this conversation?", "", "Leave", "leave", { space: id }) }, "Leave"));
  const options = space.kind === "group" && role === "owner"
    ? h("button", { class: "round", "aria-label": "Rename group", onclick: () => rename(id, space, "Rename group") }, icon("more")) : null;
  return ["Members", options, content];
}

function settingsPage() {
  const toggle = (key, text, fallback) => h("label", { class: "card toggle" }, h("span", { class: "grow" }, text),
    h("input", { type: "checkbox", role: "switch", checked: settings.read(key, fallback), onchange: (event) => settings.write(key, event.target.checked) }));
  const own = state.user in state.avatars;
  return ["Settings", null, [
    card(state.user, "", [["Log out", logOut, "danger"]], { online }),
    h("div", { class: "card stack" }, h("strong", {}, "Profile picture"),
      h("span", { class: "muted" }, state.supportsAvatars ? "Visible to friends and shared group and server members."
        : "Profile uploads are unavailable on this connection."),
      h("div", { class: "row" },
        own && h("button", { onclick: () => sure("Remove profile picture?", "", "Remove", "set_avatar", { icon: null }) }, "Remove"),
        h("button", { class: "primary", disabled: !state.supportsAvatars, onclick: () => choosePhoto() }, "Choose picture"))),
    h("button", { class: "card", onclick: chooseTheme }, h("span", { class: "grow" }, "Message box theme"),
      h("span", { class: "muted" }, THEMES.find(([key]) => key === messageTheme())[1])),
    toggle("compact", "Compact messages", false),
    toggle("time", "Show timestamps", true),
    h("p", { class: "muted note" }, "Messages arrive while SuperApp is open. Calls can end when the screen locks. Direct messages are only available in the Windows app for now."),
    oldIcon() && h("p", { class: "muted note" }, "Is the top of the screen blurred? Remove SuperApp from your Home Screen, open the link in Safari and add it again."),
    h("p", { class: "muted note" }, `SuperApp for iOS ${VERSION}`),
  ]];
}

// iOS keeps the status bar style from when the icon was added. Only the old one leaves a safe area above an installed app.
const oldIcon = () => navigator.standalone === true && innerHeight > innerWidth
  && parseFloat(getComputedStyle(document.querySelector("#status-edge")).scrollMarginTop) > 0;

// Ignore a stored value this version does not know.
function messageTheme() {
  const theme = settings.read("message_theme", "clean");
  return THEMES.some(([key]) => key === theme) ? theme : "clean";
}

async function chooseTheme() {
  const theme = await choose("Message box theme", THEMES);
  if (!theme) return;
  settings.write("message_theme", theme);
  if (state) render();
}

/* ---------- Conversations ---------- */

function chatPage(page, key) {
  const input = h("textarea", { rows: 1, maxLength: 4000, placeholder: "Write a message…", "aria-label": "Message", value: drafts.get(key) || "",
    oninput: () => {
      if (!editing) drafts.set(key, input.value);
      updateComposer();
    },
    onkeydown: (event) => {
      if (event.key === "Escape" && editing) stopEditing();
      // Hardware keyboards send with Return. The on-screen Return key starts a new line.
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing && matchMedia("(hover: hover) and (pointer: fine)").matches) {
        event.preventDefault();
        submit();
      }
    } });
  // Keep the keyboard open after tapping Send.
  const send = h("button", { class: "send primary", "aria-label": "Send", onmousedown: (event) => event.preventDefault(), onclick: submit }, icon("send"));
  const older = h("button", { class: "older", hidden: true, onclick: () => load(true) }, "Load older messages");
  const posts = h("div", { class: "posts" });
  const timeline = h("div", { class: "timeline", onscroll: () => {
    view.pinned = atBottom();
    jump.hidden = view.pinned;
  } }, older, posts);
  const jump = h("button", { class: "round jump", hidden: true, "aria-label": "Jump to latest", onclick: () => toEnd() }, icon("down"));
  const edit = h("div", { class: "editing", hidden: true }, h("span", { class: "grow" }, "Editing message"),
    h("button", { class: "plain", onclick: () => stopEditing() }, "Cancel"));
  const composer = h("div", { class: "composer" }, edit, h("div", { class: "field" }, input, send));
  page.replaceChildren(h("header", {}), h("div", { class: "scroller" }, timeline, jump), composer);
  view.observer?.disconnect();
  view = { key, generation: state.generation, input, send, older, posts, timeline, edit, pinned: true, signature: "" };
  // The keyboard and long drafts shrink the timeline. Stay on the latest message.
  view.observer = new ResizeObserver(() => view.pinned && toEnd());
  view.observer.observe(timeline);
  updateComposer();
  if (wide.matches && matchMedia("(hover: hover) and (pointer: fine)").matches) input.focus();
  load();
}

function renderHeader() {
  const space = state.space;
  let title = "#  Global chat", detail = "Everyone on this server";
  let people = null;
  if (state.page === "dm") {
    title = state.target.user;
    detail = state.links.find((f) => f.name === title)?.online ? "Online" : "Offline";
  } else if (space) {
    const count = space.members.length === 1 ? "1 member" : `${space.members.length} members`;
    title = space.kind === "server" ? "#  " + space.channels.find((c) => c.id === state.target.channel).name : space.name;
    detail = space.kind === "server" ? `${space.name}  ·  ${count}` : count;
    people = h("button", { class: "round", "aria-label": "Members",
      onclick: () => navigate("members", { space: space.id, back: state.target.channel }) }, icon("people"));
  }
  app.querySelector(".page header").replaceChildren(backButton(),
    h("div", { class: "grow titles" }, h("h1", {}, title), h("span", { class: detail === "Online" ? "good" : "muted" }, detail)), people || "");
}

// Global timestamps have no zone and more digits than every browser accepts.
const when = (sent) => new Date(sent.replace(/(\.\d{3})\d+/, "$1"));

function renderPosts(older = false) {
  if (!view.posts) return;
  const { timeline, posts } = view;
  const compact = settings.read("compact", false), timed = settings.read("time", true), theme = messageTheme();
  const signature = JSON.stringify([state.posts, state.more, state.loaded, compact, timed, theme, editing?.id]);
  if (signature === view.signature) return;
  view.signature = signature;
  const offset = timeline.scrollHeight - timeline.scrollTop;
  const top = timeline.scrollTop;
  const nodes = [];
  let last = null;
  for (const post of state.posts) {
    if (post.deleted) continue;
    const date = when(post.sent);
    if (!last || date.toDateString() !== last.date.toDateString()) {
      nodes.push(h("p", { class: "day" }, date.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })));
      last = null;
    }
    const follows = last?.author === post.author && date - last.date < 300000;
    nodes.push(message(post, date, follows, timed));
    last = { author: post.author, date };
  }
  if (!nodes.length) nodes.push(empty(state.loaded ? "No messages yet. Start the conversation!" : "Loading…"));
  posts.className = `posts ${theme}${compact ? " compact" : ""}`;
  posts.replaceChildren(...nodes);
  view.older.hidden = !state.more;
  if (older) timeline.scrollTop = timeline.scrollHeight - offset;
  else if (view.pinned) toEnd();
  else if (timeline.scrollTop !== top) timeline.scrollTop = top; // Assigning stops a glide on iOS.
  paint();
}

function message(post, date, follows, timed) {
  const mine = post.author === state.user;
  const time = date.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const node = h("article", { class: ["post", follows && "follows", editing?.id === post.id && "active"].filter(Boolean).join(" ") },
    follows ? h("span", { class: "gutter" }) : avatar(post.author),
    h("div", { class: "grow" },
      !follows && h("div", { class: "meta" }, h("strong", {}, post.author), timed && h("time", { dateTime: post.sent }, time)),
      h("p", { class: "body" }, post.body, post.edited ? h("small", {}, " (edited)") : null)),
    h("button", { class: "hidden-action", onclick: () => messageMenu(post) }, "Message actions"));
  onHold(node, () => messageMenu(post, node));
  if (mine) node.classList.add("mine");
  return node;
}

async function messageMenu(post, node) {
  const generation = state.generation;
  const mine = post.author === state.user;
  node?.classList.add("held");
  const choice = await choose(post.author, [["copy", "Copy text"], ...(mine ? [["edit", "Edit message"], ["delete", "Delete message", true]] : [])]);
  node?.classList.remove("held");
  if (!choice || !state || state.generation !== generation) return;
  if (choice === "copy") {
    navigator.clipboard?.writeText(post.body).then(() => toast("Copied"), () => toast("Could not copy that message.", true));
  } else if (choice === "edit") {
    editing = { id: post.id, body: post.body, generation };
    setInput(post.body);
    updateComposer();
    renderPosts();
    view.input.focus();
  } else {
    const preview = h("blockquote", {}, h("strong", {}, post.author), h("p", {}, post.body));
    const yes = await confirm("Delete message?", "This will remove the message for everyone. You can’t undo this.", "Delete", preview);
    if (yes && state?.generation === generation) act("delete", { ...destination(), id: post.id }, { generation });
  }
}

const destination = () => (state.page === "global" ? { global: true } : state.target);

function submit() {
  const text = view.input.value;
  if (!text.trim() || sending || editing?.saving) return;
  if (editing) {
    if (text.trim() === editing.body) return stopEditing();
    if (act("edit", { ...destination(), id: editing.id, body: text.trim() }, { generation: editing.generation, editing: editing.id })) {
      editing.saving = true;
    }
  } else {
    sending = act(state.page === "global" ? "global_send" : "send", { ...state.target, body: text },
      { generation: state.generation, draft: text, key: view.key });
  }
  updateComposer();
}

function stopEditing() {
  if (!editing) return;
  editing = null;
  if (!view.input) return;
  setInput(drafts.get(view.key) || "");
  updateComposer();
  renderPosts();
}

function setInput(text) {
  view.input.value = text;
}

function updateComposer() {
  if (!view.input) return;
  view.edit.hidden = !editing;
  view.input.readOnly = Boolean(editing?.saving);
  view.send.disabled = sending || Boolean(editing?.saving) || !view.input.value.trim();
  view.input.style.height = "auto";
  view.input.style.height = Math.min(view.input.scrollHeight, 132) + "px";
}

function load(older = false) {
  const data = { ...state.target };
  if (older && state.posts.length) data.before = state.posts[0].id;
  session?.submit(state.page === "global" ? "global_history" : "history", data, { generation: state.generation, older });
}

// Fetch an edited row again even when it is older than the newest page.
function reloadChanged({ id, public: shared }) {
  if (!CHATS.includes(state.page) || (state.page === "global") !== shared || !state.posts.some((p) => p.id === id)) return;
  session?.submit(shared ? "global_history" : "history", { ...state.target, before: id + 1 }, { generation: state.generation, changed: id });
}

const atBottom = () => view.timeline.scrollHeight - view.timeline.scrollTop - view.timeline.clientHeight < 8;

function atEnd() {
  return Boolean(state?.stream && view.timeline && (opened || wide.matches) && !document.hidden && atBottom());
}

function toEnd() {
  view.timeline.scrollTop = view.timeline.scrollHeight;
}

function markVisible() {
  if (!online || pendingRead || !atEnd() || !state.posts.length) return;
  const stream = state.stream, id = state.posts.at(-1).id;
  if (!(stream in state.unread) || (lastRead[stream] || 0) >= id) return;
  pendingRead = true;
  session.submit("mark_read", { ...destination(), id }, { stream, id });
}

/* ---------- Pictures ---------- */

function avatar(name, present) {
  return h("span", { class: "avatar", "data-picture": "user:" + name, "aria-hidden": "true" }, name.slice(0, 2).toUpperCase(),
    present === undefined ? null : h("i", { class: present ? "presence on" : "presence" }));
}

function revision(key) {
  const [kind, id] = [key.slice(0, key.indexOf(":")), key.slice(key.indexOf(":") + 1)];
  return kind === "user" ? state.avatars[id] : state.spaces.find((s) => s.id === Number(id))?.icon_version;
}

function savePicture(key, version, image) {
  if (revision(key) !== version) return;
  try {
    pictures.set(key, [version, decode(image)]);
  } catch { /* Keep the initials. */ }
}

// Show cached pictures, and fetch the visible missing ones in small batches.
function paint() {
  if (!state) return;
  for (const [key, [version]] of pictures) if (revision(key) !== version) pictures.delete(key);
  const names = new Set();
  for (const node of app.querySelectorAll("[data-picture]")) {
    const key = node.dataset.picture, picture = pictures.get(key);
    node.style.backgroundImage = picture ? `url(${picture[1]})` : "";
    node.classList.toggle("photo", Boolean(picture));
    if (picture || !revision(key) || fetching.has(key) || !online) continue;
    if (key.startsWith("user:")) names.add(key.slice(5));
    else {
      fetching.add(key);
      session.submit("get_icon", { space: Number(key.slice(6)) }, { space: Number(key.slice(6)) });
    }
  }
  const batch = [...names].slice(0, 12);
  if (!batch.length) return;
  batch.forEach((name) => fetching.add("user:" + name));
  session.submit("get_avatars", { names: batch }, { names: batch });
}

async function choosePhoto(space = null) {
  const current = state;
  const file = await choosePicture();
  if (!file || state !== current) return;
  let encoded;
  try {
    encoded = await encode(file);
  } catch {
    return toast("Choose a valid photo or image.", true);
  }
  const preview = h("img", { class: space ? "preview square" : "preview", alt: "Preview", src: decode(encoded) });
  const yes = await confirm(space ? "Use this server image?" : "Use this picture?", space ? "Everyone in the server will see it."
    : "Friends and people in your groups and servers will see it.", "Save", preview, false);
  if (yes && state === current) act(space ? "set_icon" : "set_avatar", space ? { space: space.id, icon: encoded } : { icon: encoded });
}

/* ---------- Actions ---------- */

async function ask(op, key, title, values = {}, done = "") {
  const current = state;
  const username = key === "user";
  const text = await prompt(title, username ? "Send" : "Create", { username, limit: username ? 200 : 64 });
  if (text && state === current) act(op, { ...values, [key]: text }, { done });
}

async function sure(title, detail, action, op, values) {
  const current = state;
  if (await confirm(title, detail, action) && state === current) act(op, values);
}

async function rename(space, target, title, channel = false) {
  const current = state;
  const name = await prompt(title, "Save", { value: target.name });
  if (!name || name === target.name || state !== current) return;
  act(channel ? "rename_channel" : "rename_space", channel ? { space, channel: target.id, name } : { space, name });
}

async function spaceOptions(space) {
  const owner = space.role === "owner";
  const choice = await choose(space.name, [...(owner ? [["rename", "Rename server"], ["image", "Choose server image"]] : []),
    ["channel", "Rename a channel"], ...(owner && space.icon_version ? [["clear", "Remove server image", true]] : [])]);
  if (choice === "rename") rename(space.id, space, "Rename server");
  else if (choice === "image") choosePhoto(space);
  else if (choice === "clear") sure("Remove server image?", "", "Remove", "set_icon", { space: space.id, icon: null });
  else if (choice === "channel") {
    const id = await choose("Rename a channel", space.channels.map((c) => [c.id, "#  " + c.name]));
    if (id) rename(space.id, space.channels.find((c) => c.id === id), "Rename channel", true);
  }
}

/* ---------- Voice ---------- */

const voiceChannel = () => state?.spaces.find((s) => s.id === voice?.space)?.voice_channels?.find((c) => c.id === voice.channel);

async function joinVoice(channel) {
  if (voice?.channel === channel) return navigate("voice", { space: voice.space });
  if (voice) return toast(ERRORS.voice_busy, true);
  if (joining || !online) return;
  joining = channel;
  call.prepare();
  render();
  try {
    await loadSdk();
  } catch {
    joining = rejoin = null;
    leaveVoicePage();
    render();
    return toast(ERRORS.voice_unavailable, true);
  }
  if (joining === channel && !act("voice_join", { channel })) {
    joining = null;
    call.hangUp(false, true);
  }
}

// The server frees the seat when the chat connection drops, so ask for a new one. Always muted.
function returnToVoice() {
  const known = state.spaces.some((s) => s.voice_channels?.some((c) => c.id === rejoin.channel));
  if (known && Date.now() < rejoin.until) return joinVoice(rejoin.channel);
  rejoin = null;
  leaveVoicePage();
  render();
  toast("The call ended while you were away.");
}

function leaveVoicePage() {
  if (state?.page !== "voice") return;
  if (wide.matches) navigate("channel", { channel: state.space.channels[0].id });
  else goBack();
}

function voiceEvent(event, info) {
  if (event === "voice_mic") {
    toast(info.denied ? "Allow the microphone for this app in Settings to talk." : "Could not start the microphone.", true);
    return;
  }
  const first = !voice;
  joining = null;
  if (event === "voice_end") {
    voice = null;
    if (!state) return;
    if (online) rejoin = null;
    if (info.failed) toast(ERRORS.voice_unavailable, true);
    if (!rejoin) leaveVoicePage();
    return render();
  }
  voice = info;
  if (first && rejoin) {
    const { deaf } = rejoin;
    rejoin = null;
    toast("Back in the call. Your microphone is muted.");
    if (deaf) call.toggleDeafen();
    render();
  } else if (first && state) navigate("voice", { space: info.space });
  else update();
}

function voiceButtons(style) {
  const mic = voice.muted ? "Unmute" : "Mute", listen = voice.deaf ? "Listen" : "Deafen";
  return [
    h("button", { class: style, "aria-label": mic, disabled: voice.deaf, onclick: () => call.toggleMic() }, icon("mic", voice.muted)),
    h("button", { class: style, "aria-label": listen, onclick: () => call.toggleDeafen() }, icon("listen", voice.deaf)),
  ];
}

function voicePage() {
  if (!voice && rejoin) {
    const stop = () => { rejoin = null; leaveVoicePage(); render(); };
    return ["Voice", null, h("div", { class: "voice" }, empty("Reconnecting to the call…"),
      !joining && h("button", { onclick: stop }, "Leave"))];
  }
  if (!voice) return ["Voice", null, empty("This call has ended.")];
  return [voiceChannel()?.name || "Voice", null, h("div", { class: "voice" },
    voice.reconnecting && h("p", { class: "muted note" }, "Reconnecting…"),
    voice.blocked && h("button", { class: "primary", onclick: () => call.unblock() }, "Tap to turn on sound"),
    h("div", { class: "tiles" }, voice.people.map((p) => h("div", { class: p.speaking ? "speaker speaking" : "speaker" },
      avatar(p.name), h("strong", {}, p.name), h("span", { class: p.speaking ? "good" : "muted" }, p.muted ? "Muted" : p.speaking ? "Speaking" : "Listening")))),
    h("div", { class: "controls" }, voiceButtons("round large"),
      h("button", { class: "round large red", "aria-label": "Leave voice", onclick: () => call.hangUp() }, icon("leave"))))];
}

/* ---------- Sign in ---------- */

function loginView(register = null, error = "", user = "") {
  document.title = "SuperApp";
  app.className = "login";
  const brand = h("div", { class: "brand" }, h("img", { src: "icons/icon-192.png", alt: "", width: 44, height: 44 }), h("strong", {}, "SuperApp"));
  if (register === null) {
    // Only iOS Safari defines navigator.standalone. It is false until the app is on the Home Screen.
    const hint = navigator.standalone === false && h("p", { class: "muted hint" }, "To install, tap Share and then Add to Home Screen.");
    app.replaceChildren(h("div", { class: "form" }, brand, h("h1", {}, "Welcome to SuperApp"),
      h("p", { class: "muted" }, "Chat with friends, groups and communities."),
      h("button", { class: "primary", onclick: () => loginView(false) }, "Log in"),
      h("button", { onclick: () => loginView(true) }, "Create account"), hint));
    return;
  }
  const secret = (id, text, kind) => [h("label", { htmlFor: id }, text),
    h("input", { id, name: id, type: "password", autocomplete: kind, required: true, enterkeyhint: "go" })];
  const alert = h("p", { class: "error", role: "alert", hidden: !error }, error);
  const button = h("button", { class: "primary" }, register ? "Create account" : "Log in");
  const back = h("button", { type: "button", onclick: () => loginView() }, "Back");
  const form = h("form", { class: "form", onsubmit: (event) => {
    event.preventDefault();
    const name = form.username.value.trim(), password = form.password.value;
    const problem = !name || !password ? "Enter your username and password."
      : register && name === "global" ? "That username is reserved. Choose another one."
        : register && [...password].length < 4 ? "Use at least 4 characters in your password."
          : register && password !== form.confirm.value ? "Passwords do not match." : "";
    alert.textContent = problem;
    alert.hidden = !problem;
    if (problem || account) return;
    button.textContent = register ? "Creating account…" : "Logging in…";
    button.disabled = back.disabled = true;
    document.activeElement?.blur();
    account = { user: name, password, register, until: Date.now() + SESSION_MS };
    connect();
  } }, brand, h("h1", {}, register ? "Create your account" : "Welcome back"),
  h("label", { htmlFor: "username" }, "Username"),
  h("input", { id: "username", name: "username", value: user, maxLength: 200, autocomplete: "username", autocapitalize: "none",
    autocorrect: "off", spellcheck: "false", required: true, enterkeyhint: "next" }),
  secret("password", "Password", register ? "new-password" : "current-password"),
  register && secret("confirm", "Confirm password", "new-password"), alert, button, back);
  app.replaceChildren(form);
}

/* ---------- Screen ---------- */

function toast(text, error = false) {
  clearTimeout(toastTimer);
  toasts.textContent = text;
  toasts.className = error ? "show bad" : "show";
  toastTimer = setTimeout(() => (toasts.className = ""), error ? 5000 : 3000);
}

// iOS draws the keyboard over the page instead of resizing it, so follow the visible area.
function fit() {
  if (window.visualViewport.scale !== 1) return;
  const { height, offsetTop } = window.visualViewport;
  const keyboard = window.innerHeight - height > 120;
  // On the Home Screen iOS can report a height that is too short, which lifts the bottom row. --full corrects it.
  const full = navigator.standalone === true && !keyboard;
  document.documentElement.style.setProperty("--height", full ? "var(--full)" : height + "px");
  document.documentElement.style.setProperty("--top", full ? "0px" : offsetTop + "px");
  document.documentElement.classList.toggle("keyboard", keyboard);
  document.documentElement.classList.toggle("installed", navigator.standalone === true);
}
visualViewport.addEventListener("resize", fit);
visualViewport.addEventListener("scroll", fit);
wide.addEventListener("change", render);
document.addEventListener("visibilitychange", resume);
addEventListener("pageshow", (event) => event.persisted && resume());
addEventListener("online", () => state && !session && resume());
// Free the account for other devices when the app closes.
addEventListener("pagehide", (event) => !event.persisted && session?.close());

fit();
loginView();
