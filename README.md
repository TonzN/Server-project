# Super-server

[**Norsk guide for utvikling, testing og synkronisering**](ARBEIDSFLYT.md)

[SuperApp 0.2.0 – Windows-klient](client/README.md) · [Venner, private grupper og kanaler](server4/docs/phase4.md)

[Endringslogg 18.–28. desember 2026](server4/docs/2026-12-28.md) · [Dev blog — Getting back into global chat](blog/28-12-2026.md)

Development on `dev-build` targets **[Server 4](server4/README.md)**, a Python
WebSocket server for accounts, direct messages and group chat backed by PostgreSQL.
Server 3 remains the stable reference. Its dev-build copy requires
`SERVER3_DB_PASSWORD` and `SERVER3_JWT_SECRET` from the environment.
Keep user fixtures outside Git. See [Server 4 operations](server4/docs/drift.md).

From Windows, run `python run_server.py` to test local changes, sync them to
Ubuntu and start Server 4 over SSH. Stop the previous instance first. Keep the
terminal open and use Ctrl+C to stop. Use `python run_server.py --test` to
run the full suite without replacing or starting the installed server.
Use `python run_server.py --check` for an SSH and import check.

[Local setup and testing](server4/README.md) · [Roadmap](ROADMAP.md) ·
[Backlog](TODO.md) · [Agent instructions](AGENTS.md) · [Handoff](AGENTSNOTES.md)
