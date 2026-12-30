// Navigation and ordered message state, independent of the UI. Mirrors client/state.py.

export class State {
  constructor(user) {
    this.user = user;
    this.links = [];
    this.invites = [];
    this.spaces = [];
    this.unread = {};
    this.avatars = {};
    this.generation = 0;
    this.select("friends");
  }

  // Invalidate late replies and clear the previous conversation.
  select(page, target = {}) {
    this.generation += 1;
    Object.assign(this, { page, target, posts: [], more: false, loaded: false });
  }

  // The server's key for the current conversation.
  get stream() {
    if (this.page === "global") return "global";
    if (this.page === "dm") return "dm:" + this.target.user;
    if (this.page === "channel") return "channel:" + this.target.channel;
    return "";
  }

  get space() {
    if (this.page === "members" || this.page === "voice") {
      return this.spaces.find((s) => s.id === this.target.space);
    }
    return this.spaces.find((s) => s.channels.some((c) => c.id === this.target.channel));
  }

  // Incoming invitations and friend requests, without treating presence as an event.
  get requests() {
    return new Set([
      ...this.invites.map((i) => "space:" + i.id),
      ...this.links.filter((f) => !f.accepted && !f.outgoing).map((f) => "friend:" + f.name),
    ]);
  }

  // Apply a snapshot. Returns false when access to the open conversation is gone.
  update(data) {
    this.unread = data.unread || {};
    this.avatars = data.avatars || {};
    this.supportsAvatars = "avatars" in data;
    this.links = data.links;
    this.invites = data.invites;
    this.spaces = data.spaces;
    const lostFriend = this.page === "dm" && !this.links.some((f) => f.accepted && f.name === this.target.user);
    const lostSpace = ["channel", "members", "voice"].includes(this.page) && !this.space;
    if (!lostFriend && !lostSpace) return true;
    this.select("friends");
    return false;
  }

  count(keys) {
    return keys.reduce((sum, key) => sum + (this.unread[key]?.[0] || 0), 0);
  }

  // Merge pages by ID and ignore replies to a previous conversation.
  history(generation, data, older) {
    if (generation !== this.generation) return false;
    const rows = data.posts;
    this.loaded = true;
    // After a reconnect, drop cached rows so edits and deletions made meanwhile show up.
    if (this.stale && !older) this.posts = [];
    this.stale = false;
    if (older || !this.posts.length || (rows.length && rows[0].id > this.posts.at(-1).id)) {
      if (!older) this.posts = [];
      this.more = data.more;
    }
    const merged = new Map([...this.posts, ...rows].map((post) => [post.id, post]));
    this.posts = [...merged.values()].sort((a, b) => a.id - b.id);
    return true;
  }

  // Replace or drop one row after an edit or deletion.
  changed(id, rows) {
    const fresh = new Map(rows.map((post) => [post.id, post]));
    this.posts = this.posts.filter((p) => p.id !== id || fresh.has(id)).map((p) => fresh.get(p.id) || p);
  }
}
