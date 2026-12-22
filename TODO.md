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

- [x] Test CRUD with an isolated PostgreSQL cluster and minimal test schema.
- [ ] Compare the fixture schema against the deployed schema.
- [ ] Rotate JWT and DB secrets, remove embedded defaults and review legacy
      users.json. Coordinate session migration.
- [ ] Verify permission enforcement, including kill_server, and review logging.
- [ ] Verify TLS termination and external routing. The listener itself uses ws.
