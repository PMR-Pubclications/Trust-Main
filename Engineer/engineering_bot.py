#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from engineer_defense import DefensePolicy, EngineerDefenseGuard
from repository_audit import (
    GitHubApiClient,
    RepositoryAuditError,
    RepositoryAuditor,
    RepositoryTarget,
    is_protected_path,
    path_is_safe,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENGINEER_DIR = PROJECT_ROOT / "Engineer"
INTEGRITY_FILE = ENGINEER_DIR / "integrity.json"
INTEGRITY_SHA_ENV = "ENGINEER_INTEGRITY_SHA256"
EXPECTED_REPOSITORIES = {
    "PMR-Pubclications/Trust-Main",
    "PMR-Pubclications/Trust-Shell",
    "PMR-Pubclications/AudioVideoEngine-CPP",
    "PMR-Pubclications/diagnostic",
    "PMR-Pubclications/MunicipalResources-",
    "PMR-Pubclications/Navigator",
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65_536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise RepositoryAuditError(f"Expected a JSON object in {path.name}.")
    return value


def _new_guard() -> EngineerDefenseGuard:
    return EngineerDefenseGuard(
        DefensePolicy(
            allowed_roots=(PROJECT_ROOT,),
            allowed_hosts=("api.github.com",),
            allowed_commands=(),
            max_steps=3_000,
            max_payload_bytes=8_388_608,
            command_timeout_sec=20,
        )
    )


def verify_integrity(expected_manifest_sha256: str, guard: EngineerDefenseGuard) -> dict[str, str]:
    expected = expected_manifest_sha256.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise PermissionError(f"{INTEGRITY_SHA_ENV} must contain a pinned SHA-256 digest.")
    if INTEGRITY_FILE.is_symlink() or _sha256_file(INTEGRITY_FILE) != expected:
        guard.audit.record("self_integrity", "deny", "integrity manifest hash mismatch")
        raise PermissionError("Engineer integrity manifest verification failed.")

    manifest = _load_json(INTEGRITY_FILE)
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise PermissionError("Engineer integrity manifest has no protected file hashes.")

    verified: dict[str, str] = {}
    for relative_path, expected_hash in files.items():
        if not isinstance(relative_path, str) or not relative_path or Path(relative_path).is_absolute():
            raise PermissionError("Engineer integrity manifest contains an invalid path.")
        target = ENGINEER_DIR / relative_path
        safe_target = guard.resolve_safe_path(target)
        inside_engineer = safe_target == ENGINEER_DIR.resolve() or ENGINEER_DIR.resolve() in safe_target.parents
        if (
            target.is_symlink()
            or not safe_target.is_file()
            or not inside_engineer
        ):
            guard.audit.record("self_integrity", "deny", f"invalid protected file: {relative_path}")
            raise PermissionError(f"Protected Engineer file is missing or unsafe: {relative_path}")
        actual_hash = _sha256_file(safe_target)
        if not isinstance(expected_hash, str) or actual_hash != expected_hash.lower():
            guard.audit.record("self_integrity", "deny", f"hash mismatch: {relative_path}")
            raise PermissionError(f"Engineer integrity check failed for {relative_path}.")
        verified[relative_path] = actual_hash
        guard.audit.record("self_integrity", "allow", f"verified {relative_path}")
    return verified


def load_scan_inputs(expected_manifest_sha256: str) -> tuple[dict[str, Any], dict[str, Any], EngineerDefenseGuard]:
    guard = _new_guard()
    verified = verify_integrity(expected_manifest_sha256, guard)
    if "policy.json" not in verified or "baseline.json" not in verified:
        raise PermissionError("Engineer policy and baseline must be covered by integrity checks.")

    policy = _load_json(ENGINEER_DIR / "policy.json")
    baseline = _load_json(ENGINEER_DIR / "baseline.json")
    if policy.get("schema_version") != 1:
        raise RepositoryAuditError("Unsupported Engineer policy schema version.")
    targets = policy.get("repositories")
    if not isinstance(targets, list) or not targets:
        raise RepositoryAuditError("Engineer policy has no repository allowlist.")
    if any(
        not isinstance(item, dict)
        or not isinstance(item.get("owner"), str)
        or not isinstance(item.get("name"), str)
        or not isinstance(item.get("default_branch"), str)
        for item in targets
    ):
        raise RepositoryAuditError("Engineer repository allowlist contains an invalid entry.")
    target_names = {f"{item['owner']}/{item['name']}" for item in targets}
    if target_names != EXPECTED_REPOSITORIES or len(target_names) != len(targets):
        raise RepositoryAuditError("Engineer repository allowlist differs from the approved six-repository scope.")
    if any(item["default_branch"] != "main" for item in targets):
        raise RepositoryAuditError("Engineer may scan only the approved main branches.")
    limits = policy.get("scan_limits", {})
    if not isinstance(limits, dict):
        raise RepositoryAuditError("Engineer scan limits are invalid.")
    numeric_limits = (
        ("max_repositories", 6),
        ("max_tree_entries", 20_000),
        ("max_source_files_per_repo", 1_200),
        ("max_file_bytes", 524_288),
        ("max_total_source_bytes_per_repo", 10_485_760),
        ("max_requests", 1_400),
        ("max_response_bytes", 8_388_608),
        ("request_timeout_seconds", 20),
        ("max_issues_created", 30),
        ("max_open_issues_read", 100),
    )
    for key, maximum in numeric_limits:
        value = limits.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= maximum:
            raise RepositoryAuditError(f"Engineer scan limit '{key}' is invalid.")
    if len(targets) > limits["max_repositories"]:
        raise RepositoryAuditError("Repository allowlist exceeds the configured cap.")
    for key in ("protected_globs", "protected_exclusions", "source_extensions", "malware_signatures", "github_alert_endpoints"):
        if not isinstance(policy.get(key), list):
            raise RepositoryAuditError(f"Engineer policy field '{key}' must be a list.")
    if any(not isinstance(item, str) for item in policy["protected_globs"] + policy["protected_exclusions"] + policy["source_extensions"]):
        raise RepositoryAuditError("Engineer path patterns and extensions must be strings.")
    if baseline.get("schema_version") != 1:
        raise RepositoryAuditError("Unsupported Engineer baseline schema version.")
    baseline_repositories = baseline.get("repositories")
    if not isinstance(baseline_repositories, dict) or set(baseline_repositories) != target_names:
        raise RepositoryAuditError("Engineer baseline does not match the approved repository scope.")
    for item in targets:
        repo = f"{item['owner']}/{item['name']}"
        entry = baseline_repositories.get(repo)
        if (
            not isinstance(entry, dict)
            or entry.get("default_branch") != item["default_branch"]
            or not isinstance(entry.get("reviewed_commit"), str)
            or not re.fullmatch(r"[0-9a-f]{40,64}", entry["reviewed_commit"])
            or not isinstance(entry.get("protected_files"), dict)
        ):
            raise RepositoryAuditError(f"Engineer baseline metadata is invalid for {repo}.")
        protected_files = entry["protected_files"]
        if any(
            not isinstance(path, str)
            or not path_is_safe(path)
            or not is_protected_path(
                path,
                policy["protected_globs"],
                policy["protected_exclusions"],
            )
            or not isinstance(blob_sha, str)
            or not re.fullmatch(r"[0-9a-f]{40,64}", blob_sha)
            for path, blob_sha in protected_files.items()
        ):
            raise RepositoryAuditError(f"Engineer protected-file baseline is invalid for {repo}.")
    if any(
        not isinstance(rule, dict)
        or not isinstance(rule.get("id"), str)
        or not isinstance(rule.get("severity"), str)
        or not isinstance(rule.get("pattern"), str)
        for rule in policy["malware_signatures"]
    ):
        raise RepositoryAuditError("Engineer malware signature policy is invalid.")
    return policy, baseline, guard


def _status(policy: dict[str, Any]) -> dict[str, Any]:
    return {
        "bot": "Engineer",
        "mode": "read-only repository inspection; issue creation only for findings",
        "repositories": [
            f"{item['owner']}/{item['name']}@{item['default_branch']}"
            for item in policy["repositories"]
        ],
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Standalone cross-repository Engineer security bot.")
    parser.add_argument("command", choices=("status", "scan", "audit", "ask"))
    parser.add_argument("--dry-run", action="store_true", help="Scan without opening GitHub issues.")
    parser.add_argument("--question", default="", help="Question text for the context brief.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    expected_hash = os.environ.get(INTEGRITY_SHA_ENV, "")
    policy, baseline, guard = load_scan_inputs(expected_hash)

    if args.command == "status":
        print(json.dumps(_status(policy), indent=2))
        return 0
    if args.command == "ask":
        context = _load_json(ENGINEER_DIR / "bot_context.json")
        result = {
            **_status(policy),
            "standing_decisions": context.get("standing_decisions", []),
            "question": (
                args.question.strip()
                or os.environ.get("ENGINEER_QUESTION", "").strip()
                or "Review current repository security status."
            ),
            "note": "This command produces context only; it does not invoke an external model.",
        }
        print(json.dumps(result, indent=2))
        return 0

    limits = policy["scan_limits"]
    api = GitHubApiClient(
        token=os.environ.get("ENGINEER_GITHUB_TOKEN", ""),
        repositories=[
            # API requests are limited to this fixed policy allowlist.
            RepositoryTarget(**item) for item in policy["repositories"]
        ],
        guard=guard,
        max_requests=limits["max_requests"],
        max_response_bytes=limits["max_response_bytes"],
        timeout_seconds=limits["request_timeout_seconds"],
    )
    result = RepositoryAuditor(policy, baseline, api, guard).scan(dry_run=args.dry_run)
    print(json.dumps(result, indent=2))
    return 2 if result["status"] != "complete" else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, PermissionError, RepositoryAuditError) as exc:
        print(
            json.dumps(
                {
                    "bot": "Engineer",
                    "status": "halted_fail_closed",
                    "error": str(exc),
                }
            ),
            file=sys.stderr,
        )
        raise SystemExit(2)
