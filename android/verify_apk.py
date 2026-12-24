"""Check the actual archive, including nested Chaquopy ZIPs, before signing."""
import io
from pathlib import Path
import sys
from zipfile import ZipFile

from prepare import MODULES


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def audit(archive):
    require(archive.testzip() is None, "Corrupt ZIP member")
    for name in archive.namelist():
        if name.endswith("/"):
            continue
        require(not (name.endswith((".p12", ".jks", ".keystore", ".plist", ".env", ".key"))
                     or Path(name).name in {"config.json", "calibration.json", "associations.json", ".agent-jumps", ".agent-state"}),
                "Private application data found")
        if name.lower().endswith((".srt", ".ass", ".vtt")):
            require(name == "assets/test.srt", "Unexpected subtitle")
        require(Path(name).name != "direct_url.json", "Unexpected pip origin metadata")
        if not name.endswith(".imy"):
            data = archive.read(name)
            require(not any(x in data for x in (str(Path.home()).encode() + b"/", b"qa-test-value",
                        b"offline-fixture", b"banmu-release.p12", b"DirectSmoke")),
                    "Unexpected private build data or QA fixture in " + name)
        if name.endswith(".imy"):
            with ZipFile(io.BytesIO(archive.read(name))) as nested:
                audit(nested)


def main(apk):
    with ZipFile(apk) as z:
        audit(z)
        for license_path in (Path(__file__).resolve().parents[1] / "third_party/licenses").iterdir():
            if license_path.is_file() and not license_path.name.startswith("."):
                require(z.read("assets/licenses/" + license_path.name) == license_path.read_bytes(),
                        "License mismatch: " + license_path.name)
        require("assets/NOTICE-Subveil.txt" in z.namelist(), "Missing adapter license")
        require(z.read("assets/test.srt") == (Path(__file__).resolve().parents[1] /
                "assets/test.srt").read_bytes(), "Unexpected demo data")
        for abi in ("arm64-v8a", "armeabi-v7a"):
            require(f"lib/{abi}/libpython3.11.so" in z.namelist(), f"Missing interpreter for {abi}")
            require(f"assets/chaquopy/requirements-{abi}.imy" in z.namelist(), f"Missing {abi} libraries")
        with ZipFile(io.BytesIO(z.read("assets/chaquopy/app.imy"))) as app:
            allowed = MODULES | {"banmu_tv", "pydantic/__init__"}
            actual = {n.rsplit(".", 1)[0] for n in app.namelist() if not n.endswith("/")}
            require(actual == allowed, "Unexpected modules in application payload")
        with ZipFile(io.BytesIO(z.read("assets/chaquopy/requirements-common.imy"))) as common:
            for package in ("pyatv", "zeroconf", "certifi", "opencc", "requests"):
                require(any(n.startswith(package + "/") for n in common.namelist()), "Missing " + package)
    print("Verified Python 3.11, two ARM architectures, shared modules and library assets.")


if __name__ == "__main__":
    main(sys.argv[1])
