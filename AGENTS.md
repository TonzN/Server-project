# Server 4 working agreement

Read [AGENTSNOTES.md](AGENTSNOTES.md) first. Check `git status -sb` and the
relevant diff. Follow the module map and open only the code, docs and tests
needed for the task. Verify notes against code before relying on them.

- The owner handles Git pushes, deployments, backups, migrations, client
  builds, signing and publication. Do not perform these unless explicitly
  requested for the current task. Flag new migrations in the handoff.
- Work on Server 4 in `dev-build`. Keep Server 3 and its Ubuntu checkout intact.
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
