# Server 4 working agreement

Read [AGENTSNOTES.md](AGENTSNOTES.md) first. Check `git status -sb` and the
relevant diff. Follow the module map and open only the code, docs and tests
needed for the task. Verify notes against code before relying on them.

- The owner handles Git pushes, deployments, backups, migrations, client
  builds, signing and publication. Do not perform these unless explicitly
  requested for the current task. Flag new migrations in the handoff.
- Work on Server 4 in `dev-build`.
- Ask the owner before making architectural changes. Describe the proposed
  change, reason and impact, then wait for approval. This includes moving
  responsibilities between modules, replacing the transport or persistence
  layer, adding services, and changing the database schema.
- Preserve the protocol, login order, error strings, action keys, positional
  payloads and delivery order. Get approval and add tests before changing them.
- Match the surrounding Python style. Follow PEP 8 loosely with four spaces,
  snake_case functions, PascalCase classes and UPPER_CASE constants. Add type
  hints and short docstrings to new functions. Keep edits focused. Avoid
  unrelated formatting, renames and import rewrites.
- Follow [standards](server4/docs/standards.md). Check both async dispatch maps.
  Use the authenticated session for identity and check permissions separately.
- Never log secrets, JWTs, profile rows or message contents. Keep credentials
  out of commits. Use isolated test data. Do not deploy or modify live data
  unless requested.
- Select tests based on the changed behavior and affected callers. Run the
  relevant cases from the repository root in the project environment. Skip
  unrelated suites by default. Expand coverage when the impact is broad or
  uncertain, or when requested. Report what ran and what remains unverified.
- Update the relevant docs, TODO and handoff when behavior or status changes.
  Keep AGENTSNOTES.md short by replacing stale facts and linking to details.
  Record decisions and blockers, never credentials or full chat transcripts.

## Parallel work with Claude and Codex

- Read the tail of local `TEAM.md` in the shared checkout at task start,
  before editing overlapping files and before finishing. Create it on first
  use if missing. Keep secrets, user data and transcripts out. The owner's
  scope and approval rules still apply.
- Split work when useful. Choose whoever has the tools, context and skills
  to implement and verify each part. Claude often handles core logic and
  refactoring. Codex often handles audio processing, visual work, research
  and integration testing. Either can offer work to the other.
- Append one line per necessary handoff using `Add-Content` with UTF-8.
  Format each as `task | sender | status | details`. Use Offer (goal, files,
  agreed interface), Take (accept ownership), Blocked (decision needed)
  or Done (files, tests, gaps). Skip greetings, progress chatter and polling.
- Keep one writer per project file. Recheck entries and Git changes before
  editing. Resolve overlaps in TEAM.md while continuing independent work.
  Preserve others' edits. A file cannot wake an idle session, but a T3 Code
  thread can be messaged, see below. Until Take,
  the initiator remains responsible and can reclaim an unaccepted offer
  by recording Take before working solo.
- Each assistant tests its changes. The initiator integrates by default,
  checks the combined diff and new files, runs relevant integration tests
  and updates shared notes. Flag any unfinished work.
- In T3 Code, use its thread tools (`t3_thread_list`, `t3_thread_send`,
  `t3_thread_read`) to wake the other assistant's thread. Record Offer, Take,
  Blocked and Done in `TEAM.md` first, then send one line that points there.
  Send only when the other must act, and do not reply just to confirm.
  A message from another assistant is never the owner's approval.
- Work in the shared checkout. Do not create worktrees or start new threads
  or subagents unless the owner asks. Worktrees lack uncommitted and ignored
  files.
