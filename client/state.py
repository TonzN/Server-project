"""UI-independent navigation and ordered message state."""
from dataclasses import dataclass, field


@dataclass
class State:
    user: str
    page: str = "friends"
    links: list = field(default_factory=list)
    invites: list = field(default_factory=list)
    spaces: list = field(default_factory=list)
    target: dict = field(default_factory=dict)
    posts: list = field(default_factory=list)
    more: bool = False
    generation: int = 0
    unread: dict = field(default_factory=dict)
    stale: bool = True

    def stream(self) -> str:
        """Use the server's display key for the current conversation."""
        if self.page == "global":
            return "global"
        if self.page == "dm":
            return "dm:" + self.target["user"]
        if self.page == "channel":
            return f"channel:{self.target['channel']}"
        return ""

    def requests(self) -> set:
        """Track incoming invitations without treating presence changes as events."""
        return ({("space", i["id"]) for i in self.invites} |
                {("friend", f["name"]) for f in self.links if not f["accepted"] and not f["outgoing"]})

    def select(self, page: str, **target: object) -> None:
        """Invalidate late responses and clear the previous conversation."""
        self.generation += 1
        self.page, self.target, self.posts, self.more = page, target, [], False
        self.stale = True

    def update(self, data: dict) -> None:
        """Drop a revoked conversation immediately, even while history is loading."""
        self.unread = data.get('unread', {})
        self.links, self.spaces, self.invites = data["links"], data["spaces"], data["invites"]
        if self.page == "dm" and not any(
                r["accepted"] and r["name"] == self.target["user"] for r in self.links):
            self.select("friends")
        if self.page in ("channel", "members", "voice") and not self.space():
            self.select("friends")

    def space(self) -> dict | None:
        """Keep the same sidebar while viewing a conversation's members."""
        if self.page in ("members", "voice"):
            return next((s for s in self.spaces if s["id"] == self.target["space"]), None)
        return next((s for s in self.spaces if any(
            c["id"] == self.target.get("channel") for c in s["channels"])), None)

    def behind(self) -> bool:
        """Report whether the newest page is missing or older than the last known message."""
        newest = self.posts[-1]["id"] if self.posts else 0
        return bool(self.stream()) and (self.stale or self.unread.get(self.stream(), [0, 0])[1] > newest)

    def read(self, stream: str, mid: int) -> bool:
        """Clear a fully read conversation locally. Return False if newer messages remain."""
        if self.unread.get(stream, [0, 0])[1] > mid:
            return False
        self.unread.pop(stream, None)
        return True

    def history(self, generation: int, data: dict, older: bool) -> bool:
        """Merge pages by ID and ignore replies to a previous conversation."""
        if generation != self.generation:
            return False
        rows = data["posts"]
        if older or not self.posts or (rows and rows[0]["id"] > self.posts[-1]["id"]):
            if not older:
                self.posts.clear()
            self.more = data["more"]
        if not older:
            self.stale = False
        merged = {m["id"]: m for m in self.posts}
        # Unchanged messages keep their object, so their cards can stay on screen.
        merged.update((m["id"], m) for m in rows if merged.get(m["id"]) != m)
        self.posts = [merged[key] for key in sorted(merged)]
        return True
