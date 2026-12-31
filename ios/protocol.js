// Wire format and single-socket transport for Server 4. No DOM access.
// Mirrors client/contracts.py and client/transport.py.

// Phone release. The server checks it against minimum_mobile_version, not the Windows minimum.
export const VERSION = "0.1.0";

const REPLY_MS = 8000;
const PING_MS = 8000;
const CLOSE_CODES = ["signed_out", "banned", "rate_limited"];

export class ClientError extends Error {
  constructor(code) {
    super(code);
    this.code = code;
  }
}

export const packet = (action, data, token, tag) => JSON.stringify({ v: 1, action, data, token, tag });

// Server 4 sends JSON as binary frames.
export function unpack(raw) {
  let pair;
  try {
    pair = JSON.parse(typeof raw === "string" ? raw : new TextDecoder().decode(raw)).data;
  } catch {
    throw new ClientError("protocol");
  }
  if (!Array.isArray(pair) || pair.length !== 2 || typeof pair[1] !== "string") {
    throw new ClientError("protocol");
  }
  return pair;
}

const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

export function result(payload) {
  if (!isObject(payload)) throw new ClientError("protocol");
  if (payload.ok !== true) throw new ClientError(payload.error || "protocol");
  if (!isObject(payload.result)) throw new ClientError("protocol");
  return payload.result;
}

export class Session {
  // emit(event, info): ready, reply, denied, social_event, chat, closed.
  constructor(url, emit) {
    this.url = url;
    this.emit = emit;
    this.sequence = 0;
    this.token = "";
    this.pending = null;
    this.tail = Promise.resolve();
    this.ended = false;
  }

  async open(user, password, register = false) {
    try {
      await this.#connect();
      const credentials = { username: user, password, client_version: VERSION, client_type: "mobile" };
      if ((await this.#call(register ? "create_user" : "veus", credentials)) !== "1") {
        throw new ClientError(register ? "registration" : "login");
      }
      // From here the account exists, so a retry must log in instead of registering.
      this.registered = true;
      const setup = await this.#call("set_user", credentials);
      if (setup === "banned") throw new ClientError("banned");
      if (setup === "False") throw new ClientError("in_use");
      this.#rotate(setup);
      if ((await this.#call("join_group_chat", ["global"])) !== "join_group_chat->success") {
        throw new ClientError("global");
      }
      const snapshot = result(await this.#call("social", { op: "sync" }));
      this.structuredGlobal = snapshot.global_send === 1;
      if (this.ended) return;
      this.timer = setInterval(() => this.#beat(), PING_MS);
      this.emit("ready", snapshot);
      if (this.refreshAfterLogin) this.emit("social_event", { event: "refresh" });
    } catch (error) {
      this.#fail(error);
    }
  }

  // Queue one user action. Its context comes back with the reply.
  submit(op, data = {}, context = {}) {
    this.#queue(async () => {
      try {
        let value = {};
        // Never put a private draft on the wire without Signal support.
        if ("user" in data && ["send", "edit", "delete", "history", "mark_read"].includes(op)) {
          throw new ClientError("dm_unavailable");
        }
        if (op === "global_send" && !this.structuredGlobal) {
          const sent = await this.#call("message_group", ["global", data.body]);
          if (sent !== "Sent message to global") throw new ClientError("send");
        } else {
          value = result(await this.#call("social", { ...data, op }));
        }
        this.emit("reply", { ...context, op, data: value });
      } catch (error) {
        if (!(error instanceof ClientError) || ["unauthorized", "protocol", "network"].includes(error.code)) {
          throw error;
        }
        this.emit("denied", { ...context, op, code: error.code });
      }
    });
  }

  // iOS freezes background pages, so confirm the socket survived before trusting it.
  check() {
    if (!this.timer) return;
    this.#queue(() => this.#ping(4000));
  }

  close() {
    this.#end();
    this.socket?.close();
  }

  #connect() {
    return new Promise((resolve, reject) => {
      const socket = (this.socket = new WebSocket(this.url));
      socket.binaryType = "arraybuffer";
      const timer = setTimeout(() => reject(new ClientError("network")), REPLY_MS);
      this.greet = (value, tag) => {
        clearTimeout(timer);
        this.greet = null;
        if (tag !== "join_protocol" || !value) return reject(new ClientError("protocol"));
        this.token = value;
        resolve();
      };
      socket.onmessage = (event) => {
        if (this.ended) return;
        try {
          this.#receive(...unpack(event.data));
        } catch (error) {
          this.#fail(error);
        }
      };
      socket.onclose = (event) => {
        clearTimeout(timer);
        const error = new ClientError(CLOSE_CODES.includes(event.reason) ? event.reason : "network");
        reject(error);
        this.#fail(error);
      };
    });
  }

  #receive(value, tag) {
    if (this.greet) return this.greet(value, tag);
    if (tag === "social_event" || tag === "chat") {
      if (!this.timer) {
        this.refreshAfterLogin = true;
        return;
      }
      return this.emit(tag, tag === "social_event" && isObject(value) ? value : {});
    }
    const pending = this.pending;
    if (!pending || pending.tag !== tag) throw new ClientError("protocol");
    this.pending = null;
    clearTimeout(pending.timer);
    if (["build_required", "update_required", "rate_limited", "unauthorized", "mobile_closed", "registration_closed"].includes(value)) {
      pending.reject(new ClientError(value));
    } else {
      pending.resolve(value);
    }
  }

  #call(action, data, limit = REPLY_MS) {
    return new Promise((resolve, reject) => {
      if (this.ended || this.socket.readyState !== WebSocket.OPEN) return reject(new ClientError("network"));
      const tag = `ios-${++this.sequence}`;
      const timer = setTimeout(() => {
        this.pending = null;
        reject(new ClientError("network"));
      }, limit);
      this.pending = { tag, resolve, reject, timer };
      this.socket.send(packet(action, data, this.token, tag));
    });
  }

  // One outstanding request at a time, like the desktop client.
  #queue(task) {
    this.tail = this.tail.then(async () => {
      if (this.ended) return;
      try {
        await task();
      } catch (error) {
        this.#fail(error);
      }
    });
  }

  async #ping(limit) {
    try {
      if ((await this.#call("ping", [], limit)) !== "pong") throw new ClientError("expired");
    } catch (error) {
      // A throttled ping is retried on the next beat, well inside the server's 30 seconds.
      if (error.code !== "rate_limited") throw error;
    }
  }

  #beat() {
    this.#queue(async () => {
      if (Date.now() >= this.renewal) {
        if (this.final) throw new ClientError("expired");
        this.#rotate(await this.#call("renew_token", []));
      }
      await this.#ping(REPLY_MS);
    });
  }

  #rotate(reply) {
    if (!isObject(reply) || !reply.token) throw new ClientError("expired");
    const life = reply.expires_in;
    this.token = reply.token;
    this.final = Boolean(reply.final);
    this.renewal = Date.now() + 1000 * (this.final ? life : life - Math.min(300, life / 2));
  }

  #end() {
    this.ended = true;
    this.token = "";
    clearInterval(this.timer);
    clearTimeout(this.pending?.timer);
    const pending = this.pending;
    this.pending = null;
    pending?.reject(new ClientError("network"));
  }

  #fail(error) {
    if (this.ended) return;
    this.#end();
    this.socket?.close();
    this.emit("closed", { code: error instanceof ClientError ? error.code : "network", registered: this.registered });
  }
}
