"""Signed, opt-in Windows updates from the project's GitHub releases."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.request import Request, urlopen

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from client import __version__

REPO = "TonzN/Server-project"
RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=30"
PUBLIC_KEY = bytes.fromhex("fafcbee9143f79e2d11fb3835ee51e4aaae3be54820d44d06f824aee8148de7c")
MANIFEST = "SuperApp-Windows.json"
LIMIT = 150 * 1024 * 1024


def version(value: str) -> tuple[int, ...]:
    """Only accept three numeric components, including for filenames."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){2}", value):
        raise ValueError("Invalid version")
    return tuple(map(int, value.split(".")))


@dataclass(frozen=True)
class Release:
    version: str
    minimum: str
    size: int
    sha256: str

    @property
    def filename(self) -> str:
        """Derive the filename from the authenticated version."""
        return f"SuperApp-{self.version}.exe"

    def signed_data(self) -> bytes:
        """Bind the artifact to the application, version, size and minimum."""
        return f"SuperApp-Windows-v1|{self.version}|{self.minimum}|{self.size}|{self.sha256}".encode()

    def matches(self, path: Path) -> bool:
        """Verify a complete file before starting it."""
        if not path.is_file() or path.stat().st_size != self.size:
            return False
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(262144), b""):
                digest.update(chunk)
        return digest.hexdigest() == self.sha256


def verify(raw: bytes) -> Release:
    """Reject unsigned, invalid and oversized updates."""
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Invalid manifest")
    signature = bytes.fromhex(data.pop("signature", ""))
    release = Release(**data)
    if (version(release.minimum) > version(release.version)
            or type(release.size) is not int or not 0 < release.size <= LIMIT
            or not re.fullmatch("[a-f0-9]{64}", release.sha256)):
        raise ValueError("Invalid release")
    Ed25519PublicKey.from_public_bytes(PUBLIC_KEY).verify(signature, release.signed_data())
    return release


def asset_url(tag: str, filename: str) -> str:
    """Use a fixed repository and filenames, never URLs from metadata."""
    return f"https://github.com/{REPO}/releases/download/v{tag}/{filename}"


def read_metadata(url: str, limit: int) -> bytes:
    """Fetch bounded public metadata without any GitHub credentials."""
    with urlopen(Request(url, headers={"User-Agent": "SuperApp-desktop"}), timeout=6) as response:
        content = response.read(limit + 1)
    if len(content) > limit:
        raise ValueError("Oversized metadata")
    return content


def check() -> bytes | None:
    """Include public test releases. Never fetch an executable during discovery."""
    rows = json.loads(read_metadata(RELEASES, 2_000_000))
    candidates = []
    for row in rows:
        tag = row["tag_name"]
        if row["draft"] or not re.fullmatch(r"v[0-9]{1,6}(?:\.[0-9]{1,6}){2}", tag):
            continue
        names = {asset["name"] for asset in row["assets"] if asset["state"] == "uploaded"}
        if {MANIFEST, f"SuperApp-{tag[1:]}.exe"} <= names and version(tag[1:]) > version(__version__):
            candidates.append(tag[1:])
    if not candidates:
        return None
    newest = max(candidates, key=version)
    raw = read_metadata(asset_url(newest, MANIFEST), 4096)
    if verify(raw).version != newest:
        raise ValueError("Mismatched release")
    return raw


def cache() -> Path:
    """Store accepted versions under the current Windows user."""
    return Path(os.environ["LOCALAPPDATA"]) / "SuperApp" / "releases"


def install(raw: bytes) -> Path:
    """After explicit approval, stage a verified file and commit its manifest last."""
    release = verify(raw)
    if version(release.version) <= version(__version__):
        raise ValueError("Refusing an older build")
    folder = cache() / release.version
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / release.filename
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp) / "download.tmp"
        deadline = time.monotonic() + 240
        with urlopen(asset_url(release.version, release.filename), timeout=20) as src, stage.open("xb") as out:
            for chunk in iter(lambda: src.read(262144), b""):
                if out.tell() + len(chunk) > release.size or time.monotonic() > deadline:
                    raise ValueError("Unexpected download")
                out.write(chunk)
        if not release.matches(stage):
            raise ValueError("Download failed verification")
        staged_manifest = Path(temp) / MANIFEST
        staged_manifest.write_bytes(raw)
        if not release.matches(target):
            stage.replace(target)
        staged_manifest.replace(folder / MANIFEST)
    return target


def launch_installed() -> bool:
    """Use the highest verified accepted build. Keep the original EXE as fallback."""
    candidates = []
    for path in cache().glob("*/" + MANIFEST):
        try:
            if path.stat().st_size > 4096:
                continue
            release = verify(path.read_bytes())
            if path.parent.name == release.version and version(release.version) > version(__version__):
                candidates.append((version(release.version), release, path.parent / release.filename))
        except (OSError, ValueError, TypeError, InvalidSignature):
            continue
    for _, release, exe in sorted(candidates, reverse=True):
        try:
            if exe.is_symlink() or not release.matches(exe):
                continue
            subprocess.Popen([str(exe)], cwd=exe.parent,
                             env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
            return True
        except OSError:
            continue
    return False
