# Server 4 backlog

## Next development tasks

- [x] Resolve get_id, add group history and verify async routing for all actions.
- [x] Consolidate chat, account, room and response contracts and remove unused dependencies.
- [x] Exercise aborted logout, delayed cleanup, duplicate login and listener shutdown.
- [ ] Verify get_id and group history with the actual client. Review naming
      collisions across legacy group and DM queries before deployment.
- [x] Test WebSocket login, invalid packets, disconnect cleanup, direct messages,
      group delivery and offline handling.
- [x] Persist security_mode and use the receiving WebSocket for set_user.
      Registration and login are mandatory regression tests.
- [x] Test group-to-DM transitions, history ordering and send failures.
- [ ] Confirm offline message behavior before changing when messages are logged.

## Before any production use

- [x] Align PostgreSQL test tables with deployed column definitions and primary keys.
- [x] Prepare server4_dev and server4_app with empty tables and new credentials.
- [x] Remove tracked user fixtures, DB passwords and JWT keys from dev-build.
- [x] Require PostgreSQL admin and matching connection for graceful shutdown.
- [x] Test log privacy, permission changes and concurrent loopback clients.
- [x] Verify Infisical EU readback and disable temporary writer access (No Access).
- [ ] Schedule reader credential rotation and verify the replacement before revocation.
- [ ] Coordinate old shared DB password and JWT rotation with stable Server 3.
- [ ] Confirm external TLS and real-client routing. Nginx config was inspected only.
- [ ] Plan versioned migrations, username uniqueness, admin bootstrap and restore drills.
- [ ] Agree on limits, load targets, monitoring and release automation before rollout.
