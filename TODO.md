# Server 4 backlog

## Next development tasks

- [ ] Capture get_id in a dispatcher test. The sync handler is currently awaited.
- [ ] Confirm the expected pull_chat_history response. The mapped
      pull_group_chat_history function is absent.
- [x] Test WebSocket login, invalid packets, disconnect cleanup, direct messages,
      group delivery and offline handling.
- [x] Persist security_mode and use the receiving WebSocket for set_user.
      Registration and login are mandatory regression tests.
- [ ] Test group-to-DM transitions, history ordering and send failures.
- [ ] Confirm offline message behavior before changing when messages are logged.

## Before any production use

- [x] Test CRUD with an isolated PostgreSQL cluster and minimal test schema.
- [ ] Compare the fixture schema against the deployed schema.
- [ ] Rotate JWT and DB secrets, remove embedded defaults and review legacy
      users.json and the unused test_db helper. Coordinate session migration.
- [ ] Verify permission enforcement, including kill_server, and review logging.
- [ ] Verify TLS termination and external routing. The listener itself uses ws.
