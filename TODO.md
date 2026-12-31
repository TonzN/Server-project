# Server 4 backlog

## Next development tasks

- [x] Integrate the Safari PWA and test friends, global chat, groups and channels against isolated Server 4.
- [x] Publish the static Safari preview at /app/ and verify the WebSocket greeting after the Nginx reload.
- [x] Build [phone-only sign-in and registration](docs/mobile-login.md) locally, with server-side limits and panel switches off by default.
- [ ] Run the PostgreSQL suite (`phone_database`), deploy the server and panel, then publish ios/ at /app/. Open sign-in first, registration later.
- [ ] Test [the mobile preview](ios/README.md) on physical iPhone and iPad over HTTPS. Keep DMs disabled until encrypted multi-device support is approved.

- [x] Local [Signal DM preview](docs/signal-dms.md) with Rust/PyO3, protected Windows storage and safety numbers.
- [ ] Before client distribution, review licensing, prekey rotation, one-time prekeys, recovery and security. Test packaged clients on two PCs.

- [x] Review Server 4 WebSocket authorization and add regression tests for denied actions.
- [x] Prepare automatic release-file checks for the first mandatory release.
- [ ] Test a packaged Windows login and verify release activation before inviting testers.
- [x] Remove seven obsolete WebSocket actions for DM, presence and history. See [access rules](server4/docs/websocket-access.md).

- [x] Add inline edits, shared message previews, Unicode emoji, member presence, personal profile pictures, server icons and renaming.
- [x] Align the roster with the right edge and group server members by role. Prevent a temporary roster window on navigation.
- [x] Add reviewed database upgrades, grant repair and confirmed archive cleanup to the panel.
- [x] Add configurable signed minimum and post-publication activation for new logins.
- [x] Add server voice channels and muted audio controls with an eight-person limit.
- [x] Verified backup, migration 007, grants, Server 4 deployment and [LiveKit with TURN](ops/livekit/README.md). Synthetic audio passed with normal ICE and forced relay.
- [x] Select input and output devices and avoid the default communications device.
- [ ] Test real microphones on separate networks and the packaged client. Owner publishes and checks the login minimum.

- [x] Document the system paths and [control panel gallery](README.md#server-4-control-panel) with synthetic data.

- [x] Add selective local commits, diff previews and separate reviewed dev-build pushes.

- [x] Add encrypted backup creation, verification and GitHub publication with migration review.
- [ ] Arrange off-host backups and separate key recovery.
- [x] Rehearse a failed migration and archive restoration on isolated fixtures.
- [ ] Rehearse restoring a real server4_dev archive and signing in against it.

- [x] Add tested SSH deployment, account roles, bans and session termination.
- [x] Move message controls to a context menu and hide deleted posts.

- [x] Add SSH-gated operator views, current presence and VPS measurements.
- [x] Support editing and deleting owned messages with encrypted deletion references.

- [x] Install Server 4 under systemd and verify the Windows SSH control panel.

- [x] Deploy migration 001 and test two new PyQt clients over external WSS.
- [x] Add persistent friend requests, friendships, group and server invites,
      text channels, membership roles, direct messages and paged history.
- [x] Add unread counts, private notifications, JWT rotation and per-user/IP traffic limits.
- [ ] Review existing message and profile storage, proxy logs, backups and key recovery separately.
- [ ] Prioritize ownership transfer, moderation, blocking and reconnect.
- [ ] Decide how the new friend inbox should interoperate with legacy DMs.
- [x] Add signed, consent-based Windows updates and enforce client version 0.2.4.
- [x] Keep server and private group sidebars separate from the S4 home menu.
- [x] Verify the published 0.2.1 → 0.2.2 updater and cached Windows launch.
- [ ] Check native Windows notification display with notifications enabled on a test PC.
- [ ] Plan Authenticode signing, signing-key recovery and rotation.

- [x] Resolve get_id, add group history and verify async routing for all actions.
- [x] Consolidate chat, account, room and response contracts and remove unused dependencies.
- [x] Exercise aborted logout, delayed cleanup, duplicate login and listener shutdown.
- [x] Verify get_id and group history through the PyQt client request queue.
- [ ] Review naming collisions across legacy group and DM queries before deployment.
- [x] Test WebSocket login, invalid packets, disconnect cleanup, direct messages,
      group delivery and offline handling.
- [x] Persist security_mode and use the receiving WebSocket for set_user.
      Registration and login are mandatory regression tests.
- [x] Test group-to-DM transitions, history ordering and send failures.
- [x] Store global messages before delivery and report database failures to the sender.
- [x] Push without waiting for slow clients.
- [x] Performance step 1, local only. Removed the fixed pause between requests, moved Argon2 to threads, separated the keepalive limit, reduced client requests and reused message cards.
- [ ] Run the integration suite on Ubuntu, then deploy the server and publish a client with performance step 1.
- [ ] Load test 10, 50 and 100 clients against an isolated PostgreSQL, with EXPLAIN for unread, history and sync.
- [x] Assign account IDs and enforce unique usernames in PostgreSQL (migration 009 applied after verified backup). Rebuilt the panel and deployed 5d611ad with migrations 001-009 and grants verified.
- [x] Return structured replies for global sending. Login, join and ping keep their string replies.
- [ ] Remove message_group once the minimum client version supports global_send.
- [ ] Confirm offline message behavior for the retired DM handler.

## Before any production use

- [x] Align PostgreSQL test tables with deployed column definitions and primary keys.
- [x] Prepare server4_dev and server4_app with empty tables and new credentials.
- [x] Remove tracked user fixtures, DB passwords and JWT keys from dev-build.
- [x] Restrict service shutdown and account role changes to the SSH operator.
- [x] Test log privacy, permission changes and concurrent loopback clients.
- [x] Verify Infisical EU readback and disable temporary writer access (No Access).
- [ ] Schedule reader credential rotation and verify the replacement before revocation.
- [ ] Coordinate old shared DB password and JWT rotation with stable Server 3.
- [x] Confirm external TLS and real-client routing via /ws on 2026-12-29.
- [x] Owner confirmed the Windows release works with Server 4 on 2026-12-29.
      The automated PyQt test ran from source.
- [ ] Automate future migrations and plan admin bootstrap and restore drills.
- [ ] Agree on limits, load targets, monitoring and release automation before rollout.
