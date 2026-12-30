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
    def test_upgrade_and_cleanup(self) -> None:
        """Exercise a failed batch, real backup, grant repair and approved deletion on fixtures."""
        project = Path(__file__).resolve().parents[1]
        source = {"files": {p.name: p.read_text() for p in (project / "server4/migrations").glob("*.sql")
                            if int(p.name.split("_")[0]) <= 6},
                  "grants": (project / "tools/social_grants.sql").read_text()}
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
                    db.psql("CREATE ROLE server4_app;\n" + (project / "tools/server4_schema.sql").read_text())
                    for name in sorted(source["files"])[:4]:
                        db.psql(source["files"][name])
                    invalid = dict(source, grants=source["grants"] + "\nGRANT SELECT ON missing_fixture TO server4_app;")
                    task = dict(kind="apply", source=invalid, approved=db.plan(invalid))
                    self.assertEqual(db.execute(task)["error"], "unconfirmed")
                    self.assertEqual(db.schema()["ids"], [1, 2, 3, 4])
                    approved = db.plan(source)
                    self.assertEqual(len(approved["pending"]), 2)
                    task = dict(kind="apply", source=source, approved=approved)
                    result = db.execute(task)
                    self.assertFalse(result["plan"]["grants_needed"])
                    self.assertEqual(result["plan"]["ids"], [1, 2, 3, 4, 5, 6])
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
                    preview = db.execute(dict(kind="preview_cleanup", days=30))
                    self.assertEqual([r[0] for r in preview["candidates"]], [old.name])
                    cleanup = dict(kind="prune", days=30, approved=preview["candidates"])
                    os.utime(old, (time.time(), time.time()))
                    self.assertEqual(db.execute(cleanup)["error"], "changed")
                    self.assertTrue(old.exists())
                    os.utime(old, (1, 1))
                    self.assertEqual(db.execute(cleanup)["removed"], 1)
                    self.assertTrue(legacy.exists())
                    self.assertEqual(len(list(db.ROOT.glob("*.s4bak"))), 3)
            finally:
                os.chdir(previous)
                os.umask(mask)
                run([*control, "-m", "immediate", "stop"], cwd=temp, check=True)
