// Run from the repository root: node --test ios/test/ios.test.js  (Node 22 or newer, no packages)
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { Session, VERSION, result, unpack } from "../protocol.js";
import { State } from "../state.js";
import { onSwipe } from "../dom.js";
import { Call } from "../voice.js";

const bytes = (data, tag) => new TextEncoder().encode(JSON.stringify({ data: [data, tag] }) + "\n").buffer;
const snapshot = { links: [], invites: [], spaces: [], unread: {}, avatars: {} };
const life = { token: "session", expires_in: 3600, final: false };
const original = globalThis.WebSocket;
let sockets;

// Answers like Server 4. Tests override single actions.
function serve(overrides = {}) {
  const replies = { veus: "1", create_user: "1", set_user: life, renew_token: { ...life, token: "renewed" }, ping: "pong",
    join_group_chat: "join_group_chat->success", message_group: "Sent message to global",
    social: { ok: true, result: snapshot }, ...overrides };
  sockets = [];
  globalThis.WebSocket = class {
    static OPEN = 1;
    readyState = 1;
    sent = [];
    constructor() {
      sockets.push(this);
      queueMicrotask(() => this.onmessage({ data: bytes("bootstrap", "join_protocol") }));
    }
    send(raw) {
      const packet = JSON.parse(raw);
      this.sent.push(packet);
      const reply = replies[packet.action];
      const value = typeof reply === "function" ? reply(packet) : reply;
      if (value !== undefined) queueMicrotask(() => this.onmessage({ data: bytes(value, packet.tag) }));
    }
    close(reason = "") {
      this.readyState = 3;
      queueMicrotask(() => this.onclose({ reason }));
    }
  };
}

async function open(register = false) {
  const events = [];
  const session = new Session("wss://test/ws", (event, info) => events.push([event, info]));
  await session.open("Maya", "pw", register);
  return { session, events, sent: sockets[0].sent };
}
const settle = () => new Promise((resolve) => setImmediate(resolve));

test("pushes during initial sync wait until the session is ready", async () => {
  serve({ social: () => {
    for (const tag of ["social_event", "chat"]) {
      sockets[0].onmessage({ data: bytes({ event: "changed" }, tag) });
    }
    return { ok: true, result: snapshot };
  } });
  const { events, session } = await open();
  assert.deepEqual(events.map(([name]) => name), ["ready", "social_event"]);
  session.close();
});

test("deafen cancels an unmute waiting for microphone permission", async () => {
  const calls = [];
  let grant;
  const localParticipant = { setMicrophoneEnabled: async enabled => {
    calls.push(enabled);
    if (enabled && !grant) await new Promise(resolve => { grant = resolve; });
  } };
  globalThis.document = { createElement: () => ({}), body: { append() {} } };
  const call = new Call(() => {}, () => {});
  delete globalThis.document;
  Object.assign(call, { connected: true, muted: true, deaf: false,
    room: { localParticipant, remoteParticipants: new Map() } });
  const pending = call.toggleMic();
  await call.toggleDeafen();
  grant();
  await pending;
  assert.deepEqual(calls, [true, false]);
  assert.ok(call.muted && call.deaf);
  await call.toggleDeafen();
  await call.toggleMic();
  await call.toggleDeafen();
  assert.ok(call.deaf && call.muted);
});

test("the call reports a lost microphone, blocked sound and reconnecting", async () => {
  const events = [];
  let locks = 0, plays = 0;
  globalThis.document = { createElement: () => ({}), body: { append() {} } };
  const call = new Call((event, info) => events.push([event, info]), () => {});
  delete globalThis.document;
  const { navigator } = globalThis;
  Object.defineProperty(globalThis, "navigator", { configurable: true,
    value: { wakeLock: { request: async () => (locks++, { released: false, release: async () => {} }) } } });
  const room = { state: "connected", canPlaybackAudio: false, remoteParticipants: new Map(),
    localParticipant: { name: "Maya", isMicrophoneEnabled: true }, startAudio: async () => { plays++; room.canPlaybackAudio = true; } };
  try {
    call.wake();
    assert.equal(locks + plays, 0);
    Object.assign(call, { connected: true, muted: false, deaf: false, room });
    call.wake();
    await settle();
    assert.deepEqual([locks, plays, events.at(-1)[1].blocked, events.at(-1)[1].muted], [1, 1, false, false]);
    call.wake();
    await settle();
    assert.equal(locks, 1); // Still held. iOS releases it when the app is hidden.
    call.lock.released = true;
    room.state = "reconnecting";
    room.localParticipant.isMicrophoneEnabled = false;
    call.wake();
    await settle();
    assert.equal(locks, 2);
    const { muted, people, reconnecting } = events.at(-1)[1];
    assert.deepEqual([muted, people[0].muted, reconnecting], [true, true, true]);
  } finally {
    Object.defineProperty(globalThis, "navigator", { configurable: true, value: navigator });
  }
});

beforeEach(() => serve());
afterEach(() => (globalThis.WebSocket = original));

test("logs in in the server's order and switches to the session token", async () => {
  const { session, events, sent } = await open();
  assert.deepEqual(sent.map((p) => p.action), ["veus", "set_user", "join_group_chat", "social"]);
  assert.deepEqual(sent.map((p) => p.token), ["bootstrap", "bootstrap", "session", "session"]);
  assert.deepEqual(sent[0].data, { username: "Maya", password: "pw", client_version: VERSION, client_type: "mobile" });
  assert.equal(events[0][0], "ready");
  session.close();
});

for (const [name, replies, register, code] of [
  ["wrong password", { veus: "False" }, false, "login"], ["name taken", { create_user: "False" }, true, "registration"],
  ["desktop verification required", { veus: "build_required" }, false, "build_required"],
  ["duplicate login", { set_user: "False" }, false, "in_use"], ["banned", { set_user: "banned" }, false, "banned"],
  ["old version", { veus: "update_required" }, false, "update_required"], ["throttled", { veus: "rate_limited" }, false, "rate_limited"],
  ["phones closed", { veus: "mobile_closed" }, false, "mobile_closed"],
  ["registration closed", { create_user: "registration_closed" }, true, "registration_closed"],
]) {
  test("reports " + name, async () => {
    serve(replies);
    const { events } = await open(register);
    assert.equal(events.length, 1);
    assert.equal(events[0][0], "closed");
    assert.equal(events[0][1].code, code);
  });
}

test("private messages stay off the wire, including edits and read receipts", async () => {
  const { session, events } = await open();
  const count = sockets[0].sent.length;
  for (const op of ["send", "edit", "delete", "history", "mark_read"]) {
    session.submit(op, { user: "Leo", body: "fixture" });
    await settle();
    assert.deepEqual(events.at(-1), ["denied", { op, code: "dm_unavailable" }]);
  }
  assert.equal(sockets[0].sent.length, count);
  session.close();
});

test("older servers receive a single legacy global message", async () => {
  const { session, events } = await open();
  session.submit("global_send", { body: "fixture" });
  await settle();
  assert.equal(sockets[0].sent.at(-1).action, "message_group");
  assert.deepEqual(sockets[0].sent.at(-1).data, ["global", "fixture"]);
  assert.equal(events.at(-1)[0], "reply");
  session.close();
});

test("use structured global chat when advertised and never retry a failed send", async () => {
  serve({ social: ({ data }) => data.op === "sync"
    ? { ok: true, result: { ...snapshot, global_send: 1 } }
    : { ok: false, error: "unavailable" } });
  const { session, events } = await open();
  const count = sockets[0].sent.length;
  session.submit("global_send", { body: "fixture" });
  await settle();
  assert.equal(sockets[0].sent.length, count + 1);
  assert.equal(sockets[0].sent.at(-1).data.op, "global_send");
  assert.equal(events.at(-1)[1].code, "unavailable");
  session.close();
});

test("sends one request at a time and keeps pushes apart from replies", async () => {
  const held = [];
  serve({ social: (packet) => (packet.data.op === "sync" ? { ok: true, result: snapshot } : void held.push(packet)) });
  const { session, events } = await open();
  session.submit("send", { channel: 1, body: "one" }, { draft: "one" });
  session.submit("send", { channel: 1, body: "two" });
  await settle();
  assert.equal(held.length, 1);
  sockets[0].onmessage({ data: bytes({ event: "refresh" }, "social_event") });
  sockets[0].onmessage({ data: bytes({ ok: true, result: { id: 7 } }, held[0].tag) });
  await settle();
  assert.equal(held.length, 2);
  assert.deepEqual(events[1], ["social_event", { event: "refresh" }]);
  assert.deepEqual(events[2], ["reply", { draft: "one", op: "send", data: { id: 7 } }]);
  session.close();
});

test("a denial keeps the session, an unauthorized reply ends it", async () => {
  let error = "forbidden";
  serve({ social: (p) => (p.data.op === "sync" ? { ok: true, result: snapshot } : { ok: false, error }) });
  const { session, events } = await open();
  session.submit("invite", { space: 1, user: "Leo" });
  await settle();
  assert.deepEqual(events.at(-1), ["denied", { op: "invite", code: "forbidden" }]);
  error = "unauthorized";
  session.submit("invite", { space: 1, user: "Leo" });
  await settle();
  assert.equal(events.at(-1)[1].code, "unauthorized");
});

test("a drop reports once with the server's reason", async () => {
  const { events } = await open();
  sockets[0].close("signed_out");
  await settle();
  assert.deepEqual(events.slice(1).map(([event, info]) => [event, info.code]), [["closed", "signed_out"]]);
});

test("rejects malformed packets", () => {
  for (const raw of ["{}", "not json", '{"data":[1]}', '{"data":["x",5]}']) assert.throws(() => unpack(raw), { code: "protocol" });
  assert.throws(() => result("text"), { code: "protocol" });
  assert.throws(() => result({ ok: false, error: "conflict" }), { code: "conflict" });
});

test("ignores late history and leaves a conversation when access is revoked", () => {
  const state = new State("Maya");
  const space = { id: 1, kind: "server", channels: [{ id: 5 }] };
  assert.equal(state.update({ ...snapshot, spaces: [space] }), true);
  state.select("channel", { channel: 5 });
  assert.equal(state.stream, "channel:5");
  assert.equal(state.history(state.generation - 1, { posts: [{ id: 9 }], more: false }, false), false);
  state.history(state.generation, { posts: [{ id: 3 }, { id: 4 }], more: true }, false);
  state.history(state.generation, { posts: [{ id: 1 }, { id: 2 }], more: false }, true);
  assert.deepEqual(state.posts.map((p) => p.id), [1, 2, 3, 4]);
  state.changed(2, []);
  assert.deepEqual(state.posts.map((p) => p.id), [1, 3, 4]);
  assert.equal(state.update(snapshot), false);
  assert.equal(state.page, "friends");
});

test("swipes follow horizontal movement and leave vertical scrolling alone", () => {
  const swipe = (points, direction = 1) => {
    const node = Object.assign(new EventTarget(), { clientWidth: 390 });
    const log = [];
    onSwipe(node, { allow: () => direction, move: (distance) => log.push(distance), end: (done) => log.push(done) });
    let prevented = false;
    points.forEach(([x, y, time], i) => {
      const last = i === points.length - 1;
      const event = new Event(i === 0 ? "touchstart" : last ? "touchend" : "touchmove", { cancelable: true });
      Object.defineProperty(event, "timeStamp", { value: time });
      event.touches = last ? [] : [{ clientX: x, clientY: y }];
      node.dispatchEvent(event);
      prevented ||= event.defaultPrevented;
    });
    return { log, prevented };
  };
  // A slow drag past a third of the width.
  assert.deepEqual(swipe([[50, 300, 0], [120, 302, 200], [220, 305, 600], [220, 305, 900]]), { log: [70, 170, true], prevented: true });
  // A short drag that stops, and a short flick.
  assert.equal(swipe([[50, 300, 0], [90, 300, 300], [90, 300, 600]]).log.at(-1), false);
  assert.equal(swipe([[50, 300, 0], [90, 300, 40], [90, 300, 50]]).log.at(-1), true);
  // Flicking back cancels a long drag.
  assert.equal(swipe([[50, 300, 0], [300, 300, 300], [250, 300, 340], [250, 300, 350]]).log.at(-1), false);
  // Vertical, mostly vertical and wrong-way movement is never captured, even if it turns later.
  for (const points of [[[50, 300, 0], [52, 340, 50], [200, 345, 100], [200, 345, 110]], [[50, 300, 0], [80, 330, 50], [80, 330, 60]],
    [[200, 300, 0], [100, 300, 50], [100, 300, 60]]]) assert.deepEqual(swipe(points), { log: [], prevented: false });
  assert.equal(swipe([[200, 300, 0], [100, 300, 50], [100, 300, 60]], -1).log.at(-1), true);
});
