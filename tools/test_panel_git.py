"""Test real Git operations using only a disposable local bare origin."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import panel_git as repo


class GitTests(unittest.TestCase):
    def setUp(self) -> None:
        """Create a private test project and a file-based origin."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        origin = self.root / "remote.git"
        self.run_git("init", "--bare", str(origin))
        self.root = self.root / "work"
        self.root.mkdir()
        self.run_git("init", "-b", "dev-build")
        self.run_git("config", "user.name", "Test")
        self.run_git("config", "user.email", "test@example.invalid")
        self.run_git("config", "commit.gpgsign", "false")
        self.run_git("remote", "add", "origin", origin.as_posix())
        self.write("a.txt", "base")
        self.write("b.txt", "base")
        self.run_git("add", ".")
        self.run_git("commit", "-m", "initial")
        self.run_git("push", "-u", "origin", "dev-build")
        local = patch.object(repo, "ORIGIN", origin.as_posix())
        local.start()
        self.addCleanup(local.stop)

    def run_git(self, *args: str) -> str:
        """Use literal paths and avoid real project changes."""
        return repo.git(self.root, *args)

    def write(self, path: str, value: str) -> None:
        """Change a fixture only."""
        (self.root / path).write_text(value, encoding="utf-8")

    def task(self, *names: str) -> dict:
        """Select a subset of reviewed paths."""
        data = repo.snapshot(self.root)
        return dict(kind="commit", head=data["head"], message="Endring og ny fil",
                    selected={name: data["files"][name] for name in names})

    def test_commit_and_push(self) -> None:
        """Selected changes stay local until the reviewed push and preserve unrelated staging."""
        filename = "ø [test] file.txt"
        self.write("a.txt", "local")
        self.write(filename, "new")
        self.write("b.txt", "preserved")
        self.run_git("add", "b.txt")
        task = self.task("a.txt", filename)
        self.assertIn("+new", repo.preview(self.root, filename, task["selected"][filename]))
        repo.perform(self.root, task)
        self.assertEqual(self.run_git("diff", "--cached", "--name-only"), "b.txt")
        review = repo.outgoing(self.root)
        self.assertIn(task["message"], review["summary"])
        self.assertNotEqual(review["base"], review["head"])
        repo.perform(self.root, dict(kind="push", approved=review))
        self.assertFalse(repo.outgoing(self.root)["summary"])

    def test_rejections(self) -> None:
        """Block stale selections, secrets, partial staging and unexpected branches."""
        self.write("a.txt", "first")
        task = self.task("a.txt")
        self.run_git("add", "a.txt")
        self.write("a.txt", "second")
        self.write(".env.local", "fixture")
        for selection in (task, self.task("a.txt"), self.task(".env.local")):
            with self.assertRaises(repo.Notice):
                repo.commit(self.root, selection)
        self.assertEqual(self.run_git("show", ":a.txt"), "first")
        self.run_git("switch", "-c", "other")
        with self.assertRaises(repo.Notice):
            repo.snapshot(self.root)

    def test_delete_and_stale_push(self) -> None:
        """A later commit requires a fresh review."""
        (self.root / "a.txt").unlink()
        repo.commit(self.root, self.task("a.txt"))
        review = repo.outgoing(self.root)
        self.write("b.txt", "change")
        repo.commit(self.root, self.task("b.txt"))
        with self.assertRaises(repo.Notice):
            repo.perform(self.root, dict(kind="push", approved=review))
        self.assertEqual(self.run_git("rev-parse", repo.TRACKING), review["base"])

    def test_view(self) -> None:
        """A file preview or a cancelled confirmation must not create a commit."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication, QLineEdit, QWidget
        from tools.panel_git_view import GitView, CHECKED
        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        parent.folder = QLineEdit(str(self.root))
        parent.pick = lambda: None
        view = GitView(parent)
        self.write("a.txt", "preview")
        view.display({"kind": "status"}, repo.snapshot(self.root))
        view.tree.setCurrentItem(view.tree.topLevelItem(0))
        self.assertIn("+preview", view.diff.toPlainText())
        view.select(CHECKED)
        view.message.setPlainText("example")
        self.assertTrue(view.save.isEnabled())
        items = []
        view.requested.connect(items.append)
        with patch("tools.panel_git_view.approve", return_value=False):
            view.save.click()
        self.assertFalse(items)
        app.processEvents()
