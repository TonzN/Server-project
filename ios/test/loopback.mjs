// Run explicitly against an empty disposable Server 4 fixture only.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { Session } from "../protocol.js";

const url = process.argv[2];
assert.match(url || "", /^ws:\/\/127\.0\.0\.1:\d+$/);
// Browsers add this header themselves. The server only accepts phones from its mobile_origin.
const Socket = globalThis.WebSocket;
globalThis.WebSocket = class extends Socket {
  constructor(target) {
    super(target, { headers: { Origin: "https://vps-5510.onecom-cloud.one" } });
  }
};
const password = randomUUID();
const sessions = [];

async function connect(user, register) {
  let ready = false;
  let reply;
  const session = new Session(url, (event, info) => {
    if (event === "ready") ready = true;
    if (event === "reply") reply = info.data;
    if (event === "closed" || event === "denied") throw new Error(info.code);
  });
  sessions.push(session);
  await session.open(user, password, register);
  assert.ok(ready);
  return async (op, data) => {
    reply = null;
    session.submit(op, data);
    await session.tail;
    assert.ok(reply, op);
    return reply;
  };
}

try {
  const a = await connect("ada", true);
  const b = await connect("bob", true);
  await a("request", { user: "bob" });
  await b("accept", { user: "ada" });
  assert.ok((await a("sync")).links.some(f => f.accepted && f.name === "bob"));
  const sent = await a("global_send", { body: "global fixture" });
  assert.ok(sent.id && (await b("global_history")).posts.some(p => p.id === sent.id));
  for (const kind of ["group", "server"]) {
    await a("create", { kind, name: kind + " fixture" });
    const space = (await a("sync")).spaces.find(s => s.kind === kind);
    await a("invite", { space: space.id, user: "bob" });
    await b("join", { space: space.id });
    const channel = space.channels[0].id;
    const { id } = await b("send", { channel, body: "fixture" });
    await b("edit", { channel, id, body: "edited fixture" });
    assert.ok((await a("history", { channel })).posts.some(p => p.id === id && p.edited));
    await b("delete", { channel, id });
    assert.ok(!(await a("history", { channel })).posts.some(p => p.id === id));
  }
  sessions[0].close();
  await new Promise(resolve => setTimeout(resolve, 500));
  const again = await connect("ada", false);
  assert.equal((await again("sync")).spaces.length, 2);
  console.log("Passed registration, login, friends, global, group and server chat.");
} finally {
  for (const session of sessions) session.close();
}
