# Mobile sign-in without a PC

The owner chose independent phone access and approved a local build of step 1 on 2026-12-31. The server code was deployed the same day. See the [handoff](../AGENTSNOTES.md) for current status. Both phone switches are off until the operator opens them under **Users** in the panel.

## Step 1. Sign in and register on the phone

1. The phone sends the same `create_user`, `veus` and `set_user` as today, plus `client_type: "mobile"`. Action names, order and replies stay the same. No database change.
2. Mobile logins skip the Windows file proof and use their own minimum version. Requests without the field follow the existing Windows rules unchanged, including the file check.
3. Pin the client type, version and account to the authentication attempt before checking credentials. Reject unknown types and changes between steps, including an omitted field after a mobile first step. Preserve the server-side mobile flag through token renewal. Use the same account checks, bans, socket binding, limits and 24-hour ceiling as Windows.
4. For mobile requests require exactly one WebSocket Origin matching `https://vps-5510.onecom-cloud.one` or `https://nord-chat.no`. Reject missing, null, duplicate and mismatched origins. The origin has no path. Enforce this at the service even when the PWA hides controls. [RFC 6455 section 10.1](https://www.rfc-editor.org/rfc/rfc6455#section-10.1) describes the browser protection and limitations.
5. Allow only heartbeat, renewal, joining global chat, friends, groups, servers, text and voice channels and the profile operations needed for those screens. Check channel membership on each request. Deny DM history, sends, edits, deletion, read receipts, Signal key operations and administrative actions. Filter DM counters and events from sync and pushes. Deny future actions until explicitly reviewed. The owner asked for voice on phones on 2026-12-31. Phones follow the same membership, role and seat rules as Windows.
6. Keep shared account and IP login throttles across both client types. Before password hashing, apply a separate mobile registration budget. Start with a burst of three attempts per IP and refill one every 20 minutes. Retain those opaque buckets for the full refill period instead of the current five-minute sweep. Test shared networks and adjust using aggregate rejection counts. In-memory budgets reset on restart. See [OWASP login throttling](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#login-throttling).
7. Give the operator separate switches for mobile login and registration, both off by default. Require login to be enabled for registration. Only expose these controls through the SSH panel. Do not enable mobile automatically when publishing Windows releases.

### What this means for security

Keep the [Windows file check](../server4/docs/websocket-access.md#automatic-windows-release-check) on the Windows path. It checks a release artifact and cannot prove which program is running.

With a mobile path, any program can claim to be a phone and reach what a phone can reach, given a valid account. Neither the origin nor a JavaScript version proves the client is official. Accept this tradeoff explicitly before enabling mobile access.

### Reconnecting

The owner chose to keep the password in page memory for at most 24 hours, so the app signs in again by itself after a screen lock or app switch. Neither the password nor the session token is written to storage. If iOS closes the page, the user signs in again. Defer persistent device credentials until revocation and recovery are designed.

One active device per account stays the rule. A phone login is refused while the PC is connected.

## Step 2. Direct messages on the phone

Separate project and approval. In step 1 a phone-only user has no DMs, and Windows friends cannot send DMs to them, because both accounts need an enrolled Signal device. The apps should say so clearly.

Each account can publish one immutable key bundle today. Phone and PC on the same account therefore need multi-device support, with a database and protocol change. Investigate libsignal support and recovery before enrolling any Safari identity. [WebKit storage policy](https://webkit.org/blog/14403/updates-to-storage-policy/) allows eviction of site data. Do not rely on browser storage as the sole copy of an irreplaceable key. Keep plaintext DMs disabled.

## Implementation

| Part | Where |
| --- | --- |
| Client type, origin, version and switches, pinned per login attempt | `Session.admit` in `server4/server_manager.py` |
| Allowlist after login, also after renewal | `MOBILE_OPS` and `mobile_allowed`. New operations are closed to phones by default |
| Filtered sync and private events | `mobile_snapshot`, `refresh(private=True)` in `social_manager.py` |
| Registration budget, grouped by /64 for IPv6 | `mobile_register` bucket. Slow buckets are kept until full |
| Switches | `~/.config/server4/mobile-policy.json`, separate from the Windows release policy |
| Origin and minimum version | `mobile_origin`, `mobile_extra_origins` and `minimum_mobile_version` in `server4/config.json` |

`create_user` now also refuses blank, padded, unprintable and overlong names and any casing of `global` or another reserved name for every client. The [access review](../server4/docs/websocket-access.md#entry-points) lists all name rules. Before this, only the official clients refused `global`, and such an account hides the global history.

Replies added for phones: `mobile_closed` and `registration_closed`. Forbidden operations return `forbidden`.

## Tests before rollout

- Windows logins without a valid proof are still rejected. Mobile sockets are denied every DM and Signal operation on the server.
- Switches off, wrong origin, old mobile version, banned account, duplicate login, registration limit and password guessing.
- Two phone-only accounts on real iPhones against an isolated database: register, friends, groups, channels, global chat, lock screen and return.

## Work split and rollout

1. Built by Claude, including Safari and the panel. An independent review by Codex remains.
2. Test both the verified Windows path and the mobile path against disposable PostgreSQL. Include type switching, token renewal, stale socket cleanup, operator revocation and failed origin checks.
3. After separate rollout approval, install with both switches off. Test existing accounts first, then open registration after checking denial rates. No schema migration is proposed.
4. To roll back, disable registration and login, revoke active mobile sessions through the panel, then verify desktop login and reject a new mobile attempt. Keep the Windows release policy unchanged.
