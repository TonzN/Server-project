"""Compile the pinned libsignal Python extension for the Windows desktop client."""
import os
from pathlib import Path
import shutil
import subprocess
import sys


def build() -> None:
    """Use the current interpreter and an isolated Cargo target directory."""
    client = Path(__file__).resolve().parent
    target = client.parent / "build" / "signal-target"
    protoc = Path(sys.executable).with_name("protoc.exe")
    if not protoc.is_file():
        raise RuntimeError("Install client/requirements.txt into the project virtual environment.")
    environment = dict(os.environ, PROTOC=str(protoc), PYO3_PYTHON=sys.executable,
                       CARGO_TARGET_DIR=str(target), CARGO_NET_GIT_FETCH_WITH_CLI="true")
    subprocess.run(["cargo", "+1.98.1", "build", "--release", "--locked",
                    "--manifest-path", str(client / "native" / "Cargo.toml")],
                   env=environment, check=True)
    shutil.copyfile(target / "release" / "superapp_signal.dll", client / "superapp_signal.pyd")


if __name__ == "__main__":
    build()
