"""Sign a Windows update on the release machine. Never package this module."""
import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import win32crypt

from client import __version__
from client.updates import MANIFEST, Release, verify


def sign(minimum: str) -> None:
    """Use the Windows user's existing DPAPI-protected key and verify before export."""
    folder = Path(__file__).resolve().parents[1] / "dist"
    exe = folder / f"SuperApp-{__version__}.exe"
    key_path = Path(os.environ["LOCALAPPDATA"]) / "SuperAppSigning" / "release.dpapi"
    key = Ed25519PrivateKey.from_private_bytes(
        win32crypt.CryptUnprotectData(key_path.read_bytes(), None, None, None, 1)[1])
    release = Release(__version__, minimum, exe.stat().st_size, hashlib.sha256(exe.read_bytes()).hexdigest())
    signature = key.sign(release.signed_data()).hex()
    raw = json.dumps(dict(asdict(release), signature=signature), indent=2).encode()
    if not verify(raw).matches(exe):
        raise SystemExit("Release verification failed.")
    (folder / MANIFEST).write_bytes(raw)
    print(folder / MANIFEST)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--minimum", help="Must match the deployed server's minimum client version")
    args = parser.parse_args()
    config = json.loads((Path(__file__).resolve().parents[1] / "server4/config.json").read_text())
    sign(args.minimum or config["minimum_client_version"])
