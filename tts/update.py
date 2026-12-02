#!/usr/bin/env python3
"""Keeps the Annon-Voice speech/OCR packages current, installed inside this repository (tts/vendor).

  python3 tts/update.py            upgrade everything to the latest available versions
  python3 tts/update.py --verify   only report what is installed and runnable

Packages come from the operating system's own package source (apt / Homebrew / winget) and PyPI,
so every run pulls the latest release. tts/vendor is local to the checkout and not committed;
voice_reader.py puts tts/vendor/bin and tts/vendor/python on its search paths automatically.
"""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "vendor"
BIN = VENDOR / "bin"
PYDIR = VENDOR / "python"
MANIFEST = json.loads((HERE / "packages.json").read_text(encoding="utf-8"))


def sh(*cmd: str, check: bool = True, cwd=None) -> subprocess.CompletedProcess:
    r = subprocess.run(list(cmd), capture_output=True, text=True, cwd=cwd)
    if check and r.returncode != 0:
        raise SystemExit(f"FAILED: {' '.join(cmd)}\n{(r.stdout + r.stderr)[-1500:]}")
    return r


def update_python() -> None:
    PYDIR.mkdir(parents=True, exist_ok=True)
    sh(sys.executable, "-m", "pip", "install", "--upgrade", "--quiet", "--target", str(PYDIR), *MANIFEST["python"])


    for pkg in MANIFEST.get("python_optional", []):
        r = sh(sys.executable, "-m", "pip", "install", "--upgrade", "--quiet", "--target", str(PYDIR), pkg, check=False)
        if r.returncode != 0:
            print(f"optional package {pkg} could not be installed (continuing)")


def python_versions() -> Dict[str, str]:
    r = sh(sys.executable, "-m", "pip", "list", "--path", str(PYDIR), "--format", "json", check=False)
    try:
        return {p["name"]: p["version"] for p in json.loads(r.stdout)}
    except ValueError:
        return {}


# ---- Linux: download the .debs (plus missing dependencies) and unpack them into the repo, no root needed ----
def update_linux() -> None:
    conf = MANIFEST["linux"]
    if os.geteuid() == 0:
        sh("apt-get", "update", "-qq", check=False)
    cache, root = VENDOR / "cache", VENDOR / "linux"
    for d in (cache, root):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    deps = sh("apt-cache", "depends", "--recurse", "--no-recommends", "--no-suggests", "--no-conflicts",
              "--no-breaks", "--no-replaces", "--no-enhances", *conf["apt"]).stdout.splitlines()
    wanted = set(conf["apt"])
    for line in deps:
        name = line.strip()
        if line and not line.startswith(" ") and not name.startswith("<"):
            installed = sh("dpkg-query", "-W", "-f=${Status}", name, check=False).stdout
            if "install ok installed" not in installed:
                wanted.add(name)
    for name in sorted(wanted):
        sh("apt-get", "download", name, cwd=cache)
    for deb in sorted(cache.glob("*.deb")):
        sh("dpkg", "-x", str(deb), str(root))
    shutil.rmtree(cache, ignore_errors=True)
    write_linux_shims(root, conf["binaries"])


def write_linux_shims(root: Path, names: List[str]) -> None:
    BIN.mkdir(parents=True, exist_ok=True)
    libs = ":".join(str(p) for p in (root / "usr/lib/x86_64-linux-gnu", root / "usr/lib", root / "lib/x86_64-linux-gnu") if p.exists())
    lib = root / "usr/lib/x86_64-linux-gnu"
    espeak_data = next((str(d) for d in (lib / "espeak-ng-data", lib) if (d / "phontab").exists()), str(lib))
    tess = next(iter(sorted(root.glob("usr/share/tesseract-ocr/*/tessdata"))), None)
    for name in names:
        real = root / "usr/bin" / name
        if not real.exists():
            continue
        shim = BIN / name
        shim.write_text(
            "#!/bin/sh\n"
            f'export LD_LIBRARY_PATH="{libs}${{LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}}"\n'
            f'export ESPEAK_DATA_PATH="{espeak_data}"\n'
            + (f'export TESSDATA_PREFIX="{tess}"\n' if tess else "")
            + f'exec "{real}" "$@"\n'
        )
        shim.chmod(0o755)


# ---- macOS: Homebrew upgrade, then link the binaries into the repo ----
def update_macos() -> None:
    if not shutil.which("brew"):
        raise SystemExit("Homebrew is required on macOS: https://brew.sh")
    conf = MANIFEST["macos"]
    sh("brew", "update", "--quiet", check=False)
    for formula in conf["brew"]:
        sh("brew", "upgrade", formula, check=False)
        sh("brew", "install", formula)
    BIN.mkdir(parents=True, exist_ok=True)
    for name in conf["binaries"]:
        found = shutil.which(name)
        if found:
            link = BIN / name
            link.unlink(missing_ok=True)
            link.symlink_to(found)


# ---- Windows: winget into tts\vendor\windows, with .cmd shims ----
def update_windows() -> None:
    if not shutil.which("winget"):
        raise SystemExit("winget is required (Windows 10 1809+ / 11).")
    BIN.mkdir(parents=True, exist_ok=True)
    for pkg in MANIFEST["windows"]["winget"]:
        target = VENDOR / "windows" / pkg["id"]
        common = ["--id", pkg["id"], "-e", "--accept-source-agreements", "--accept-package-agreements", "--silent"]
        up = sh("winget", "upgrade", *common, "--location", str(target), check=False)
        if up.returncode != 0:
            sh("winget", "install", *common, "--location", str(target))
        exe = next(iter(target.rglob(pkg["exe"])), None) if target.exists() else None
        exe = exe or next((Path(p) for p in (shutil.which(pkg["exe"]),) if p), None)
        if exe:
            (BIN / (Path(pkg["exe"]).stem + ".cmd")).write_text(f'@echo off\r\n"{exe}" %*\r\n')


def binary_versions() -> Dict[str, str]:
    env = dict(os.environ, PATH=str(BIN) + os.pathsep + os.environ.get("PATH", ""))
    out = {}
    for name, args in (("espeak-ng", ["--version"]), ("tesseract", ["--version"])):
        exe = shutil.which(name, path=env["PATH"])
        if not exe:
            out[name] = "MISSING"
            continue
        r = subprocess.run([exe, *args], capture_output=True, text=True, env=env)
        m = re.search(r"\d+(\.\d+)+", r.stdout + r.stderr)
        out[name] = (m.group(0) if m else "unknown") + (" (repo-local)" if str(BIN) in exe else " (system)")
    if sys.platform == "darwin" or sys.platform == "win32":
        out["os speech"] = "say" if sys.platform == "darwin" else "Windows SAPI"
    return out


def main() -> int:
    verify = "--verify" in sys.argv
    if not verify:
        system = {"linux": update_linux, "darwin": update_macos, "win32": update_windows}.get(
            "linux" if sys.platform.startswith("linux") else sys.platform)
        if not system:
            print(f"Unsupported platform: {sys.platform}")
            return 1
        update_python()
        system()
    report = {
        "os": platform.platform(),
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python_packages": python_versions(),
        "binaries": binary_versions(),
    }
    VENDOR.mkdir(exist_ok=True)
    (VENDOR / "versions.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    missing = [k for k, v in report["binaries"].items() if v == "MISSING"]
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
