#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path


ENGINEER_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = ENGINEER_DIR.parent.resolve()
INTEGRITY_PATH = ENGINEER_DIR / "integrity.json"
PROTECTED_FILES = (
    "bot_context.json",
    "policy.json",
    "baseline.json",
    "engineer_defense.py",
    "repository_audit.py",
    "engineering_bot.py",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65_536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    files: dict[str, str] = {}
    for relative_path in PROTECTED_FILES:
        target = ENGINEER_DIR / relative_path
        if target.is_symlink() or not target.is_file():
            raise FileNotFoundError(f"Protected Engineer file is missing or symlinked: {relative_path}")
        resolved = target.resolve(strict=True)
        if PROJECT_ROOT not in resolved.parents:
            raise PermissionError(f"Protected Engineer path escaped the repository: {relative_path}")
        files[relative_path] = sha256_file(resolved)

    content = json.dumps({"schema_version": 1, "files": files}, indent=2) + "\n"
    if INTEGRITY_PATH.is_symlink():
        raise PermissionError("Refusing to replace a symlinked integrity manifest.")
    descriptor, temp_name = tempfile.mkstemp(prefix=".integrity-", suffix=".tmp", dir=ENGINEER_DIR)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(temp_path, INTEGRITY_PATH)
    finally:
        if temp_path.exists():
            temp_path.unlink()
    print(sha256_file(INTEGRITY_PATH))


if __name__ == "__main__":
    main()
