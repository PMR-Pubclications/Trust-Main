#!/usr/bin/env python3
"""Runs the text-to-speech installer for this operating system, then verifies the tools Annon-Voice needs."""
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    if sys.platform.startswith("linux"):
        cmd = ["bash", str(HERE / "install_linux.sh")]
    elif sys.platform == "darwin":
        cmd = ["bash", str(HERE / "install_macos.sh")]
    elif sys.platform == "win32":
        cmd = ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(HERE / "install_windows.ps1")]
    else:
        print(f"Unsupported platform: {sys.platform}")
        return 1
    if "--verify-only" not in sys.argv and subprocess.run(cmd).returncode != 0:
        print("Installer failed.")
        return 1
    speech = [t for t in ("espeak-ng", "say", "spd-say") if shutil.which(t)] or (["SAPI"] if sys.platform == "win32" else [])
    ocr = shutil.which("tesseract")
    print(f"speech engine: {', '.join(speech) or 'MISSING'}\nOCR (tesseract): {ocr or 'MISSING'}")
    return 0 if speech and (ocr or sys.platform == "win32") else 1


if __name__ == "__main__":
    sys.exit(main())
