"""Copy the explicit shared module set and build an architecture-neutral zeroconf."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
SHARED = ROOT / "build/shared"
MODULES = {"apple", "autotime", "calibration", "catalog", "download", "engine", "finder", "headless",
           "movie_timing", "movie_refs", "listen", "speech_timing", "os_provider", "remote", "settings", "subtitles"}
VERSION = "0.146.0"
WHEEL = ROOT / "build/wheels" / f"zeroconf-{VERSION}-py3-none-any.whl"


def python_files():
    SHARED.mkdir(parents=True, exist_ok=True)
    files = {f"{name}.py" for name in MODULES}
    extras = {path.name for path in SHARED.iterdir()} - files
    if extras:
        raise SystemExit("Unexpected files in build/shared. Inspect these before a clean build.")
    for filename in files:
        source = ROOT.parent / "sync" / filename
        if source.is_symlink():
            raise SystemExit("Refusing to package a symlink")
        data = source.read_bytes()
        target = SHARED / filename
        if target.is_symlink():
            raise SystemExit("Unexpected link in build/shared")
        if not target.exists() or target.read_bytes() != data:
            target.write_bytes(data)


def check_pure(wheel):
    with ZipFile(wheel) as archive:
        if not any(s == "zeroconf/__init__.py" for s in archive.namelist()):
            raise SystemExit("Missing zeroconf")
        if any(s.endswith((".so", ".dylib", ".pyd", ".dll")) for s in archive.namelist()):
            raise SystemExit("A native host wheel cannot be used on an Android TV")


def zeroconf():
    WHEEL.parent.mkdir(parents=True, exist_ok=True)
    if not WHEEL.exists():
        with tempfile.TemporaryDirectory(dir=WHEEL.parent) as temp:
            subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--no-binary",
                            "zeroconf", "--no-cache-dir", f"zeroconf=={VERSION}", "-w", temp],
                           check=True, env=dict(os.environ, SKIP_CYTHON="1"))
            (built,) = Path(temp).glob("zeroconf-*.whl")
            check_pure(built)
            if built.name != WHEEL.name:
                subprocess.run([sys.executable, "-m", "wheel", "tags", "--python-tag", "py3",
                                "--abi-tag", "none", "--platform-tag", "any", built], check=True)
            (Path(temp) / WHEEL.name).replace(WHEEL)
    check_pure(WHEEL)


if __name__ == "__main__":
    if sys.version_info[:2] != (3, 11):
        raise SystemExit("Use Python 3.11 for both ARM ABIs.")
    python_files()
    zeroconf()
