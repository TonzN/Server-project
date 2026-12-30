"""Compile the pinned libsignal Python extension for the Windows desktop client."""
import os
from pathlib import Path
import shutil
import subprocess
import sys


def build() -> None:
    """Use the current interpreter and an isolated Cargo target directory."""
    try:
        from protoc import PROTOC_EXE
    except ImportError as exc:
        raise RuntimeError("Install client/requirements.txt with the Python running this build.") from exc

    client = Path(__file__).resolve().parent
    target = client.parent / "build" / "signal-target"
    # setup-python and virtual environments put their script launchers in different places.
    protoc = Path(PROTOC_EXE)
    if not protoc.is_file():
        raise RuntimeError(f"Missing bundled compiler at {protoc}. Reinstall protoc-wheel-0.")
    environment = dict(os.environ, PROTOC=str(protoc), PYO3_PYTHON=sys.executable,
                       CARGO_TARGET_DIR=str(target), CARGO_NET_GIT_FETCH_WITH_CLI="true")
    subprocess.run(["cargo", "+1.98.1", "build", "--release", "--locked",
                    "--manifest-path", str(client / "native" / "Cargo.toml")],
                   env=environment, check=True)
    shutil.copyfile(target / "release" / "superapp_signal.dll", client / "superapp_signal.pyd")


if __name__ == "__main__":
    build()
