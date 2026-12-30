"""Operator tasks. No Git writes, server installs or automatic publication."""
from dataclasses import dataclass
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile
from urllib.request import urlopen

from client.updates import MANIFEST, REPO, asset_url, read_metadata, verify, version
from run_server import BASE, PYTHON
from tools.panel_ssh import request, ssh_args

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Notice(Exception):
    """A fixed, public operator message that contains no command output."""


def remote(task: dict) -> dict:
    """Run a fixed catalog or backup command via the authenticated SSH connection."""
    source = Path(__file__).with_name("panel_backups.py").read_bytes()
    data = b"TASK = " + ascii(task).encode("ascii") + bytes([10]) + source
    reply = subprocess.run(ssh_args(f"exec {PYTHON} -"), input=data, capture_output=True,
                           creationflags=HIDDEN, timeout=1100 if task["kind"] in ("backup", "verify", "apply", "prune") else 25,
                           check=True)
    result = json.loads(reply.stdout)
    if "error" in result:
        messages = {"changed": "The reviewed state changed. Refresh and review again.",
                    "backup_failed": "Backup creation or verification failed. No SQL was applied.",
                    "mismatch": "Blocked. Check migration numbering, installed SQL hashes and supported SQL format.",
                    "unconfirmed": "Could not confirm migration and grants. Check Migrations and Backups before retrying."}
        raise Notice(messages.get(result["error"], "Check Ubuntu permissions, available space, key and database."))
    return result


def sql_source(archive: zipfile.ZipFile) -> dict:
    """Pin migration and grant text to the exact build or deployment snapshot."""
    def read(name: str) -> str:
        """Normalize checkout line endings before comparison with installed files."""
        return archive.read(name).decode("utf-8-sig").replace("\r\n", "\n")

    # The base folder holds tables for empty databases, never a pending migration.
    names = [n for n in archive.namelist() if re.fullmatch(r"server4/migrations/[^/]+\.sql", n)]
    if "tools/social_grants.sql" not in archive.namelist() or not names:
        raise Notice("Missing migrations or tools/social_grants.sql. Rebuild from a complete project.")
    return {"files": {Path(n).name: read(n) for n in names}, "grants": read("tools/social_grants.sql")}


def migration_files(folder: Path) -> dict:
    """Normalize Git line endings before comparing migration files."""
    return {p.name: hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in (folder / "server4/migrations").glob("*.sql")}


def warnings(files: dict, local: dict, live: dict) -> list[str]:
    """Distinguish pending migrations from installed file changes and local-only edits."""
    issues = []
    numbers = [int(name.split("_")[0]) for name in files if re.fullmatch(r"[0-9]+_.+\.sql", name)]
    ids, db = set(numbers), set(live["ids"])
    if not ids or len(ids) != len(files):
        issues.append("Missing, duplicate or invalid migration IDs in the release.")
    if ids - db:
        issues.append("Not applied to server4_dev: " + ", ".join(str(i) for i in sorted(ids - db)))
    if db - ids:
        issues.append("Database has extra migrations: " + ", ".join(str(i) for i in sorted(db - ids)))
    for other, label in ((live["files"], "Installed server"), (local, "Local working folder")):
        changed = [name for name in sorted(set(files) | set(other)) if files.get(name) != other.get(name)]
        if changed:
            issues.append(label + " differs from release: " + ", ".join(changed))
    return issues


def env() -> dict:
    """Keep GUI packaging variables out of the Git and Python subprocesses."""
    values = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "PYTHON", "QT_"))}
    return dict(values, PYINSTALLER_RESET_ENVIRONMENT="1", GIT_TERMINAL_PROMPT="0",
                GCM_INTERACTIVE="never", GIT_NO_REPLACE_OBJECTS="1")


def github(path: str, method: str = "GET", body: object = None, missing: bool = False) -> object:
    """Use Git Credential Manager only for the pinned repository and never follow redirects."""
    auth = subprocess.run(["git", "credential", "fill"], input=f"protocol=https\nhost=github.com\npath={REPO}.git\n\n",
                          capture_output=True, text=True, timeout=25, env=env(), creationflags=HIDDEN)
    token = next((s[9:] for s in auth.stdout.splitlines() if s.startswith("password=")), "")
    if auth.returncode or not token:
        raise Notice("GitHub sign-in required. Check Git Credential Manager on this PC.")
    upload = isinstance(body, bytes)
    headers = {"Authorization": "Bearer " + token, "User-Agent": "Server4-Operator",
               "Accept": "application/vnd.github+json",
               "Content-Type": "application/octet-stream" if upload else "application/json"}
    conn = http.client.HTTPSConnection("uploads.github.com" if upload else "api.github.com", timeout=160)
    try:
        raw = body if upload or body is None else json.dumps(body).encode()
        conn.request(method, "/repos/" + REPO + path, raw, headers)
        response = conn.getresponse()
        if missing and response.status == 404:
            return None
        if not 200 <= response.status < 300:
            raise Notice(f"GitHub HTTP {response.status}. Check permissions, existing versions and drafts.")
        return json.load(response)
    finally:
        conn.close()


def candidate(number: str) -> str:
    """Select the published branch head and prevent duplicate or downgraded releases."""
    parts = version(number)
    if number != ".".join(map(str, parts)) or max(parts) > 65535:
        raise Notice("Use three numbers between 0 and 65535, without leading zeros.")
    sha = github("/git/ref/heads/dev-build")["object"]["sha"]
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise Notice("Could not identify dev-build.")
    if github("/git/ref/tags/v" + number, missing=True):
        raise Notice("This tag already exists. Choose a new version.")
    page = 1
    while True:
        rows = github(f"/releases?per_page=100&page={page}")
        for row in rows:
            tag = row["tag_name"]
            if tag == "v" + number:
                raise Notice("This version already exists as a release or draft.")
            if not row["draft"] and re.fullmatch(r"v[0-9]{1,6}(?:\.[0-9]{1,6}){2}", tag):
                if parts <= version(tag[1:]):
                    raise Notice("Choose a higher version than the published releases, including test builds.")
        if len(rows) < 100:
            return sha
        page += 1


@dataclass(frozen=True)
class Build:
    folder: Path
    number: str
    minimum: str
    sha: str
    digest: str
    files: dict
    sql: dict | None = None


def build(project: Path, number: str, sha: str, requested: str = "") -> Build:
    """Build and sign only after explicit approval, without modifying the checkout."""
    python = project / ".venv/Scripts/python.exe"
    if not python.is_file():
        raise Notice("Select the trusted project folder containing .venv and Git history.")
    result = subprocess.run(["git", "archive", "--format=zip", sha, "client", "tools/build_client.py",
                             "tools/sign_client.py", "server4/config.json", "server4/migrations", "tools/social_grants.sql"],
                            cwd=project, env=env(), capture_output=True, creationflags=HIDDEN, timeout=60)
    if result.returncode:
        raise Notice("The pushed dev-build commit is missing locally. Fetch it in the selected project.")
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp)
        with zipfile.ZipFile(io.BytesIO(result.stdout)) as archive:
            sql = sql_source(archive)
            archive.extractall(stage)
        init = stage / "client/__init__.py"
        transport = stage / "client/transport.py"
        if not transport.is_file() or "build_proof(" not in transport.read_text(encoding="utf-8"):
            raise Notice("Push the client with automatic build verification before building.")
        code, count = re.subn(r'(?m)^__version__ = "[0-9.]+"$', f'__version__ = "{number}"',
                              init.read_text(encoding="utf-8"))
        if count != 1:
            raise Notice("The client version declaration could not be set safely.")
        init.write_text(code, encoding="utf-8")
        floor = json.loads((stage / "server4/config.json").read_text())["minimum_client_version"]
        minimum = requested or floor
        if not version(floor) <= version(minimum) <= version(number):
            raise Notice(f"Choose a minimum from {floor} through {number}.")
        for args, error in [
                (["client.build_signal"], "Signal build failed. Check Rust 1.98.1, MSVC and client requirements."),
                (["unittest", "discover", "-s", "client", "-t", "."], "Client tests failed."),
                (["tools.build_client"], "Windows build failed. Check PyInstaller and the project environment."),
                (["tools.sign_client", "--minimum", minimum], "Signing failed. Check the Windows account and DPAPI signing key.")]:
            process = subprocess.run([str(python), "-m", *args], cwd=stage, env=env(), capture_output=True,
                                     timeout=480, creationflags=HIDDEN)
            if process.returncode:
                raise Notice(error)
        output = stage / "dist"
        info = verify((output / MANIFEST).read_bytes())
        if info.version != number or info.minimum != minimum or not info.matches(output / info.filename):
            raise Notice("Output verification failed.")
        parent = Path(os.environ["LOCALAPPDATA"]) / "SuperAppOperator" / "builds"
        parent.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(dir=parent, prefix=number + "-"))
        for name in (info.filename, MANIFEST):
            shutil.copyfile(output / name, folder / name)
        return Build(folder, number, minimum, sha, info.sha256, migration_files(stage), sql)


def migration_review(project: Path, item: Build) -> list[str]:
    """Perform a fresh, read-only check at each publication boundary."""
    if not item.sql:
        raise Notice("Missing release SQL. Rebuild before publishing.")
    plan = remote({"kind": "plan", "source": item.sql})["plan"]
    if plan["pending"] or plan["grants_needed"]:
        raise Notice("Database changes are required. Review the release again.")
    return warnings(item.files, migration_files(project), remote({"kind": "schema"}))


def preflight(project: Path, item: Build) -> list[str]:
    """Re-read live migration status. An unavailable database never counts as clean."""
    if candidate(item.number) != item.sha:
        raise Notice("dev-build moved. Build and sign again from the latest commit.")
    policy = server_policy()
    if policy.get("file_check") != 1:
        raise Notice("Deploy Server 4 with automatic build verification before publishing.")
    if policy["enforced"] and version(item.minimum) < version(policy["minimum"]):
        raise Notice("The minimum cannot decrease after build verification is enabled.")
    if version(item.minimum) < version(policy["floor"]) or version(item.number) <= version(policy["release"]):
        raise Notice("Check the installed server floor and the last activated release. Build a newer version.")
    return migration_review(project, item)


def server_policy(**values: str) -> dict:
    """Read or activate login requirements through the existing private operator socket."""
    command = dict(action="activate_minimum" if values else "client_policy", **values)
    policy = request("status", command).get("policy", {})
    if not policy.get("ok"):
        raise Notice("Server 4 did not confirm the policy. Deploy the updated operator controls first.")
    return policy


def activate(item: Build) -> None:
    """Check both public assets without credentials before restricting new logins."""
    signed = verify(read_metadata(asset_url(item.number, MANIFEST), 4096))
    if (signed.version, signed.minimum, signed.sha256) != (item.number, item.minimum, item.digest):
        raise Notice("Published metadata differs from the reviewed release.")
    digest = hashlib.sha256()
    marker = hashlib.sha256(b"SuperApp-file-v1\0")
    size = 0
    with urlopen(asset_url(item.number, signed.filename), timeout=30) as response:
        for block in iter(lambda: response.read(1024 * 1024), b""):
            size += len(block)
            if size > signed.size:
                raise Notice("Unexpected public download size.")
            digest.update(block)
            marker.update(block)
    if size != signed.size or digest.hexdigest() != item.digest:
        raise Notice("Public download verification failed.")
    policy = server_policy(release=item.number, minimum=item.minimum, file_mark=marker.hexdigest())
    if (policy["minimum"] != item.minimum or policy["release"] != item.number
            or policy.get("file_check") != 1 or (item.minimum == item.number and not policy.get("enforced"))):
        raise Notice("Unexpected server policy.")


def publish(project: Path, item: Build, form: dict, approved: list[str]) -> str:
    """Upload to a draft and publish only after two successful digest checks."""
    issues = preflight(project, item)
    if issues != approved:
        raise Notice("Migration status changed. Review the release again.")
    raw = (item.folder / MANIFEST).read_bytes()
    release = verify(raw)
    exe = (item.folder / release.filename).read_bytes()
    if (release.version != item.number or release.minimum != item.minimum
            or release.sha256 != item.digest or release.size != len(exe)
            or hashlib.sha256(exe).hexdigest() != item.digest):
        raise Notice("The selected package changed. Rebuild before publishing.")
    tag = "v" + item.number
    preview = form["preview"]
    notes = form["notes"] + f"\n\nWindows x64 · Source dev-build {item.sha} · Version {item.number}\nSHA-256 {item.digest}"
    draft = github("/releases", "POST", dict(tag_name=tag, target_commitish=item.sha, name=form["title"],
                                            body=notes, draft=True, prerelease=preview))
    path = f"/releases/{int(draft['id'])}"
    try:
        for name, content in ((release.filename, exe), (MANIFEST, raw)):
            asset = github(path + "/assets?name=" + name, "POST", content)
            if asset.get("state") != "uploaded" or asset.get("digest") != "sha256:" + hashlib.sha256(content).hexdigest():
                raise Notice("Upload integrity check failed.")
        if github("/git/ref/heads/dev-build")["object"]["sha"] != item.sha:
            raise Notice("Source commit changed.")
        if migration_review(project, item) != approved:
            raise Notice("Migration state changed during upload. The release remains a draft.")
        result = github(path, "PATCH", dict(draft=False, prerelease=preview,
                                           make_latest="false" if preview else "true"))
        if result["draft"] or result["tag_name"] != tag:
            raise Notice("Publication could not be confirmed.")
    except Notice as error:
        raise Notice(f"{error} Check GitHub drafts before retrying.") from None
    except Exception:
        raise Notice("Publication not confirmed. Check Releases and drafts on GitHub before retrying.") from None
    return f"https://github.com/{REPO}/releases/tag/{tag}"
