"""Local, file-selective commits and reviewed fast-forward pushes to dev-build."""
import hashlib
from pathlib import Path
import subprocess

from tools.panel_release import HIDDEN, Notice, REPO, env

BRANCH = "dev-build"
ORIGIN = f"https://github.com/{REPO}.git"
TRACKING = "refs/remotes/origin/" + BRANCH
LIMIT = 8 * 1024 * 1024


def git(root: Path, *args: str, data: bytes | None = None, diff: bool = False) -> str:
    """Run literal pathspecs without a shell, credential prompts or raw error logging."""
    options = {k: v for k, v in env().items() if not k.startswith("GIT_")}
    options.update(GIT_LITERAL_PATHSPECS="1", GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never",
                   GIT_NO_REPLACE_OBJECTS="1")
    result = subprocess.run(["git", *args], input=data, cwd=root, capture_output=True,
                            timeout=90, env=options, creationflags=HIDDEN)
    if result.returncode and not (diff and result.returncode == 1):
        reason = {"push": "Push not confirmed. Check GitHub access and refresh before retrying.",
                  "fetch": "Could not fetch dev-build. Check GitHub access and your connection.",
                  "commit": "Commit failed. Check Git author settings, signing and repository hooks.",
                  "add": "Could not prepare the selected files. Refresh and check the Git index."}
        raise Notice(reason.get(args[0], "Git command failed. Check the repository and refresh."))
    return result.stdout.decode("utf-8", "replace").rstrip("\n")


def check(root: Path) -> str:
    """Reject other workspaces, branches, remotes and unfinished Git operations."""
    if not (root / ".git").exists() or Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root.resolve():
        raise Notice("Choose the project root containing .git.")
    if git(root, "branch", "--show-current") != BRANCH:
        raise Notice("Switch to dev-build first. No branch was changed.")
    if (git(root, "remote", "get-url", "--all", "origin") != ORIGIN or
            git(root, "remote", "get-url", "--push", "--all", "origin") != ORIGIN):
        raise Notice("Expected the project's GitHub origin for both fetch and push.")
    folder = Path(git(root, "rev-parse", "--absolute-git-dir"))
    if any((folder / name).exists() for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
                                                "rebase-merge", "rebase-apply", "sequencer", "index.lock")):
        raise Notice("Complete the current Git operation outside the panel, then refresh.")
    return git(root, "rev-parse", "HEAD")


def fingerprint(root: Path, name: str, code: str) -> tuple[str, str]:
    """Identify reviewed working files and block partial staging, secrets and special files."""
    path = root / name
    lower = path.name.casefold()
    if (lower.startswith(".env") or lower in ("users.json", "runtime.json", "infisical.json", "id_ed25519",
                                             "id_rsa", "credentials.json", "secrets.json")
            or lower.endswith((".key", ".pem", ".pfx", ".dpapi", ".dump", ".s4bak", ".exe", ".log"))):
        return "", "Private or generated file"
    if code != "??" and code[0] != " " and code[1] != " ":
        return "", "Partially staged or conflicted"
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        return "", "External or linked file"
    if not path.exists():
        return "deleted", ""
    if not path.is_file() or path.stat().st_size > LIMIT:
        return "", "Directory or large file"
    return hashlib.sha256(path.read_bytes()).hexdigest(), ""


def snapshot(root: Path) -> dict:
    """List tracked and new files including both sides of moves as separate paths."""
    head = check(root)
    raw = git(root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all")
    files = {}
    for entry in raw.split("\0"):
        if not entry:
            continue
        code, name = entry[:2], entry[3:]
        stamp, reason = fingerprint(root, name, code)
        if name in files:
            reason = "Multiple index states"
        files[name] = (code, stamp, reason)
    return dict(head=head, files=files)


def preview(root: Path, name: str, row: tuple) -> str:
    """Show a bounded plain-text preview, including untracked files."""
    code, stamp, reason = row
    if reason:
        return reason
    if fingerprint(root, name, code) != (stamp, ""):
        return "File changed. Refresh to review it."
    options = ("diff", "--no-color", "--no-ext-diff", "--no-textconv")
    if code == "??":
        text = git(root, *options, "--no-index", "--", "/dev/null", name, diff=True)
    else:
        text = git(root, *options, "HEAD", "--", name)
    return text[:100000] + ("\n… Preview truncated" if len(text) > 100000 else "")


def paths(names: list[str]) -> bytes:
    """Pass exact paths via stdin including Unicode, spaces and brackets."""
    return ("\0".join(names) + "\0").encode()


def commit(root: Path, task: dict) -> str:
    """Commit selected working files only. Leave unrelated staged content intact."""
    message = task["message"].strip()
    selected = task["selected"]
    current = snapshot(root)
    if not selected or not message:
        raise Notice("Select files and enter a commit message.")
    if task["head"] != current["head"] or any(
            row[2] or current["files"].get(name) != row for name, row in selected.items()):
        raise Notice("Files or HEAD changed. Refresh and review before committing.")
    new = [name for name, row in selected.items() if row[0] == "??"]
    pathspec = ("--pathspec-from-file=-", "--pathspec-file-nul")
    if new:
        git(root, "add", "--intent-to-add", *pathspec, data=paths(new))
    try:
        git(root, "commit", "--only", "-m", message, *pathspec, data=paths(list(selected)))
    except Exception:
        if new and git(root, "rev-parse", "HEAD") == current["head"]:
            git(root, "restore", "--staged", *pathspec, data=paths(new))
        raise
    return git(root, "rev-parse", "HEAD")


def outgoing(root: Path) -> dict:
    """Fetch without merging and show every commit that a push would send."""
    head = check(root)
    git(root, "fetch", "--no-tags", "--no-recurse-submodules", "origin", f"refs/heads/{BRANCH}:{TRACKING}")
    base = git(root, "rev-parse", TRACKING)
    if git(root, "rev-list", "--count", head + ".." + base) != "0":
        raise Notice("GitHub has changes. Integrate them locally before pushing.")
    summary = git(root, "log", "--format=%h  %s", base + ".." + head)
    return dict(head=head, base=base, summary=summary)


def perform(root: Path, task: dict) -> dict:
    """Keep commit and push independent with a fresh check of the approved range."""
    kind = task["kind"]
    if kind == "commit":
        sha = commit(root, task)
        return {"message": f"Local commit {sha[:10]} created. Nothing pushed."}
    if kind == "review":
        return outgoing(root)
    if kind == "push":
        review = outgoing(root)
        if not review["summary"] or review != task["approved"] or check(root) != review["head"]:
            raise Notice("Commit range changed. Review the push again.")
        git(root, "push", "--no-follow-tags", "--recurse-submodules=no", "origin",
            review["head"] + ":refs/heads/" + BRANCH)
        return {"message": f"Published {review['head'][:10]} to origin/dev-build."}
    if kind == "status":
        return snapshot(root)
    raise Notice("Unknown Git action.")
