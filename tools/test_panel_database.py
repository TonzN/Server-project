"""Linux-only panel integration test in a disposable Unix-socket PostgreSQL cluster."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from tools import panel_backups as db


@unittest.skipUnless(os.name == "posix" and Path("/usr/lib/postgresql").is_dir(), "Needs Linux PostgreSQL")
class PanelDatabaseTests(unittest.TestCase):
    def recover(self, source: dict, binaries: Path, host: str) -> None:
        """Fail in the middle of a migration, lose data, then restore the archive made just before."""
        db.psql("""INSERT INTO users VALUES('ada','hash','00001','basic','normal'),('bob','hash','00002','basic','normal');
            INSERT INTO messages(sender,receiver,message) VALUES('ada','global','kept');
            INSERT INTO posts(author,peer,body) VALUES('00001','00002','kept');""")
        number = len(source["files"]) + 1
        broken = dict(source, files=dict(source["files"], **{f"{number:03d}_broken.sql": f"""BEGIN;
            INSERT INTO server4_migrations(version) VALUES ({number});
            CREATE TABLE half_done (id integer);
            ALTER TABLE missing_fixture ADD COLUMN value text;
            COMMIT;"""}))
        before = set(db.archives())
        result = db.execute(dict(kind="apply", source=broken, approved=db.plan(broken)))
        self.assertEqual(result, {"error": "unconfirmed"})
        self.assertEqual(db.schema()["ids"], list(range(1, number)))
        self.assertEqual(db.psql("SELECT to_regclass('half_done') IS NULL"), "t")
        self.assertEqual(db.psql("SELECT message FROM messages"), "kept")
        name, = set(db.archives()) - before
        db.psql("DELETE FROM posts; DELETE FROM messages; DELETE FROM users;")

        connect = ["-h", host, "-p", "55432", "-U", "tester"]
        subprocess.check_call([binaries / "createdb", *connect, "restored"])
        with db.opened(db.ROOT / name) as archive:
            subprocess.check_call([binaries / "pg_restore", *connect, "--exit-on-error", "--single-transaction",
                                   "-d", "restored"], stdin=archive)

        def query(sql: str) -> str:
            return subprocess.check_output([binaries / "psql", *connect, "-XqAt", "-v", "ON_ERROR_STOP=1",
                                            "-d", "restored", "-c", sql], text=True).strip()

        self.assertEqual(query("SELECT string_agg(username, ',' ORDER BY id) FROM users"), "ada,bob")
        self.assertEqual(query("SELECT body FROM posts"), "kept")
        self.assertEqual(query("SELECT max(version) FROM server4_migrations"), str(number - 1))
        self.assertEqual(query("SELECT " + db.privileges(source["grants"])), "t")
        # New rows must continue after the restored IDs.
        self.assertEqual(query("INSERT INTO messages(sender,receiver,message) VALUES('ada','global','new') "
                               "RETURNING message_id > (SELECT max(message_id) FROM messages)"), "t")

    def test_upgrade_and_cleanup(self) -> None:
        """Exercise a failed batch, real backup, grant repair and approved deletion on fixtures."""
        project = Path(__file__).resolve().parents[1]
        source = {"files": {p.name: p.read_text() for p in (project / "server4/migrations").glob("*.sql")},
                  "grants": (project / "tools/social_grants.sql").read_text()}
        # Rows created before migration 009 must keep their IDs.
        old_account = "INSERT INTO users VALUES('old','hash','00009','basic','normal');"
        with tempfile.TemporaryDirectory(dir="/tmp") as temp:
            root = Path(temp)
            binaries = max(Path("/usr/lib/postgresql").glob("*/bin/initdb"),
                           key=lambda path: int(path.parents[1].name)).parent
            run = subprocess.run
            run([binaries / "initdb", "-D", "db", "-U", "tester", "-A", "trust", "--no-sync",
                 "--no-locale", "-E", "UTF8"], cwd=temp, check=True, stdout=subprocess.DEVNULL)
            control = [binaries / "pg_ctl", "-D", "db", "-s", "-w"]
            run([*control, "-l", "db.log", "-o", f"-h '' -k {root} -p 55432 -F", "start"],
                cwd=temp, check=True)
            previous = Path.cwd()
            mask = os.umask(0o077)

            def isolated(args: list, **kwargs) -> subprocess.CompletedProcess:
                """Only allow unprivileged test binaries and the private socket."""
                if args[0] in (binaries / "psql", binaries / "pg_restore"):
                    return run(args, **kwargs)
                if args[0] == "pg_restore":
                    return run([binaries / "pg_restore", *args[1:]], **kwargs)
                self.assertEqual(args[:4], ["sudo", "-n", "-u", "postgres"])
                self.assertIn(args[4], ("psql", "pg_dump"))
                self.assertIn("server4_dev", args)
                params = ["postgres" if arg == "server4_dev" else arg for arg in args[5:]]
                return run([binaries / args[4], "-h", temp, "-p", "55432", "-U", "tester", *params], **kwargs)

            try:
                os.chdir(root)
                with patch.object(db, "ROOT", root / "archives"), patch.object(db, "KEY", root / "key"), \
                        patch.object(subprocess, "run", isolated):
                    db.psql("CREATE ROLE server4_app;\n" + (project / "server4/migrations/base/000_users_messages.sql").read_text())
                    for name in sorted(source["files"])[:4]:
                        db.psql(source["files"][name])
                    invalid = dict(source, grants=source["grants"] + "\nGRANT SELECT ON missing_fixture TO server4_app;")
                    task = dict(kind="apply", source=invalid, approved=db.plan(invalid))
                    self.assertEqual(db.execute(task)["error"], "unconfirmed")
                    self.assertEqual(db.schema()["ids"], [1, 2, 3, 4])
                    db.psql(old_account + old_account.replace("00009", "00010"))
                    task = dict(kind="apply", source=source, approved=db.plan(source))
                    self.assertEqual(db.execute(task)["error"], "unconfirmed")
                    self.assertEqual(db.schema()["ids"], [1, 2, 3, 4])
                    db.psql("DELETE FROM users WHERE id='00010';")
                    approved = db.plan(source)
                    self.assertEqual(len(approved["pending"]), len(source["files"]) - 4)
                    task = dict(kind="apply", source=source, approved=approved)
                    result = db.execute(task)
                    self.assertFalse(result["plan"]["grants_needed"])
                    self.assertEqual(result["plan"]["ids"], list(range(1, len(source["files"]) + 1)))
                    self.assertEqual(db.psql("SELECT id FROM users"), "00009")
                    db.psql("DELETE FROM users;")
                    self.assertEqual(db.execute(task)["error"], "changed")
                    db.psql("REVOKE UPDATE (name) ON channels FROM server4_app;")
                    task["approved"] = db.plan(source)
                    self.assertTrue(task["approved"]["grants_needed"])
                    self.assertFalse(db.execute(task)["plan"]["grants_needed"])
                    sample = db.ROOT / result["archive"]
                    legacy = db.ROOT / "old.dump"
                    legacy.touch()
                    old = db.ROOT / "server4_dev-20200101T000000Z-1234abcd.s4bak"
                    shutil.copyfile(sample, old)
                    os.utime(old, (1, 1))
                    self.recover(source, binaries, temp)
                    preview = db.execute(dict(kind="preview_cleanup", days=30))
                    self.assertEqual([r[0] for r in preview["candidates"]], [old.name])
                    cleanup = dict(kind="prune", days=30, approved=preview["candidates"])
                    os.utime(old, (time.time(), time.time()))
                    self.assertEqual(db.execute(cleanup)["error"], "changed")
                    self.assertTrue(old.exists())
                    os.utime(old, (1, 1))
                    self.assertEqual(db.execute(cleanup)["removed"], 1)
                    self.assertTrue(legacy.exists())
                    self.assertEqual(len(list(db.ROOT.glob("*.s4bak"))), 5)
            finally:
                os.chdir(previous)
                os.umask(mask)
                run([*control, "-m", "immediate", "stop"], cwd=temp, check=True)
