# Server 4 backlog

## Next development tasks

- [ ] Capture get_id in a dispatcher test. The sync handler is currently awaited.
- [ ] Confirm the expected pull_chat_history response. The mapped
      pull_group_chat_history function is absent.
- [ ] Test login, invalid packets, disconnect cleanup, group-to-DM transitions,
      history ordering and delivery failure with a known client or fixtures.
- [ ] Confirm offline message behavior before changing when messages are logged.

## Before any production use

- [ ] Provision an isolated test database and validate schema and CRUD there.
- [ ] Rotate JWT and DB secrets, remove embedded defaults and review legacy
      users.json and the unused test_db helper. Coordinate session migration.
- [ ] Verify permission enforcement, including kill_server, and review logging.
- [ ] Verify TLS termination and external routing. The listener itself uses ws.
