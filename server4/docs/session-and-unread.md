# Sessions, unread state and traffic limits

## Setup

Install the root requirements into the Server 4 environment. Before starting, provision exactly 32 random bytes in `~/.config/server4/positions.key` as the Ubuntu service account, mode 0600, outside the deployment tree. Keep a protected recovery copy separately from database backups. Never overwrite a deployed key. The loader checks ownership, length and mode. A different valid key makes old indexes unreachable. JWT signing still uses Infisical EU.

[Migration 002](../migrations/002_unread.sql) creates the tables. Its two shared cutoffs start existing history as read. Apply migrations and grants through the [panel](../README.md#migrations). Retain the key when rolling back server code.

## Session lifecycle

The five-minute `join_protocol` JWT belongs to one socket. Send `veus` or `create_user` with credentials and `client_version`, then `set_user` on that socket with the same username and credentials. A successful second response contains `token`, `expires_in` in seconds and `final`. Replace the bootstrap credential immediately. The server checks current socket ownership, expiration and identity before dispatch. A verified signature is cached per token, while expiry is checked every time. Argon2 runs in two worker threads, so logins do not stop other clients.

`renew_token` is a transport control handled before the business action maps. Send an empty list with the current JWT. A successful response has the same fields as setup. Rotation moves the live profile to a new key without a second active token or a permanent blacklist. The desktop serializes renewal with normal commands and pings. It renews five minutes before a normal one-hour expiry. A final token covers the remaining portion of the 24-hour session and requires login on expiry.

## Reading and notifications

`social.sync` adds `unread`. Each entry maps `global`, `dm:<username>` or `channel:<id>` to `[incoming_count, newest_incoming_id]`. Zero counts are omitted. Only accepted friendships and joined channels are included. Server and group totals are computed locally. Newly accessible conversations can include messages since the migration cutoff.

Send `social` with `{"op":"mark_read","channel":42,"id":123}`. Replace `channel` with `user` for a friend or `"global":true` for the subscribed global chat. The server validates membership and the supplied message ID, then advances only the caller's position under a transaction lock. Active desktop windows acknowledge the latest loaded row at the bottom. Background sync never acknowledges a hidden view. After an acknowledgement the desktop clears its own count without another sync. Notifications are generic and desktop delivery is opt-in while running.

[read_positions.py](../read_positions.py) uses a keyed HMAC index over the account and conversation, and AES-256-GCM with a random nonce and the index as associated data for the position. Repeated writes to an index are linkable. Neither raw identifier is stored in the new table. This protects cursor storage only. Existing chat bodies, profiles, old backups and Nginx access logs retain their earlier storage behavior.

## Traffic limits

[traffic.py](../traffic.py) uses per-process token buckets. Each row gives the initial burst and sustained refill.

| Scope | Burst | Refill |
| --- | ---: | ---: |
| Authenticated account | 30 | 5/s |
| Account `ping` and `renew_token` | 10 | 1/s |
| IP packets | 300 | 100/s |
| IP connection attempts | 30 | 1/s |
| IP credential attempts | 20 | 1/s |
| Username credential attempts | 6 | 6/min |
| Same, from a network that has signed in to that account | 6 | 6/min |
| Wrong passwords per account from other networks | 60 | 60/day |
| Messages sent, edited or deleted per account | 15 | 1/s |
| History pages per account | 20 | 2/s |
| New accounts per IP, all clients | 10 | 1 per 10 min |
| New phone accounts per IP, counted in the limit above too | 3 | 1 per 20 min |
| `create`, `channel`, `voice_create`, `invite` and `request` per account | 30 | 1 per 20 s |

The listener allows at most 40 simultaneous sessions per IP and 100 total, with a 64 KiB inbound message limit. `ping` and `renew_token` have their own bucket, so a busy chat cannot end the session. The server reads the next request as soon as it has answered the previous one. Account or login excess returns `rate_limited`. Connection and packet excess can close with code 1008. IPv6 addresses in the same /64 count as one IP. A connection has 30 seconds to start signing in. Networks that have signed in to an account keep their own login allowance until restart, so guesses from elsewhere cannot lock the owner out there. PostgreSQL ends application queries after 10 seconds and idle transactions after 30. The proxy must overwrite `X-Real-IP`. Only loopback peers are trusted. Rate counters use HMAC identifiers with a per-process random secret. Idle buckets expire after five minutes on the next sweep. Counters reset on restart. These controls run after the WebSocket upgrade. Floods that saturate the network or proxy require upstream controls.
