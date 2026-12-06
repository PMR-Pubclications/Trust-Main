"""Handyman cross-repository maintenance & self-defense wrapper for Trust-Main."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import subprocess
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class HandymanPolicy:
    allowed_roots: tuple[Path, ...]
    allowed_hosts: tuple[str, ...]
    allowed_commands: tuple[tuple[str, ...], ...]
    protected_files: tuple[Path, ...] = ()
    expected_hashes: dict[str, str] = field(default_factory=dict)
    fragment_patterns: tuple[re.Pattern[str], ...] = (
        re.compile(r"(?i)(?:^|/)(?:tmp_fragment|orphan_snip|scratch_)\w*$"),
        re.compile(r"(?i)\.bak$|\.orig$|\.tmp$"),
    )
    max_steps: int = 40
    max_payload_bytes: int = 262_144
    command_timeout_sec: float = 15.0
    dry_run: bool = False
    quarantine_before_delete: bool = True
    fail_closed: bool = True
    secret_patterns: tuple[re.Pattern[str], ...] = (
        re.compile(r"(?i)(token|secret|password|api[_-]?key|bearer)\s*[:=]\s*['\"]?[\w\-./+]{8,}"),
        re.compile(r"\b(ghp_|github_pat_)[A-Za-z0-9_]{10,}\b"),
    )


@dataclass
class HandymanAuditLog:
    bot_name: str = "Handyman"
    steps_used: int = 0
    events: list[dict[str, Any]] = field(default_factory=list)

    def record(self, category: str, decision: str, detail: str) -> None:
        self.events.append(
            {
                "ts": round(time.time(), 3),
                "bot": self.bot_name,
                "category": category,
                "decision": decision,
                "detail": detail,
            }
        )


@dataclass
class LearnedRepoModel:
    """Tracks observed repository structure dynamically without mutating security policy."""

    repo_name: str
    known_pipelines: set[str] = field(default_factory=set)
    required_files: set[str] = field(default_factory=set)
    observed_extensions: set[str] = field(default_factory=set)


class HandymanDefenseGuard:
    """Hardens Handyman during cross-repo conflict fixes, cleanup, learning, and file regeneration."""

    CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b-\u200f\u202a-\u202e]")

    def __init__(self, policy: HandymanPolicy) -> None:
        self.policy = policy
        self.audit = HandymanAuditLog()
        self.learned_repos: dict[str, LearnedRepoModel] = {}

    def scrub_text(self, value: str) -> str:
        cleaned = self.CONTROL_CHARS.sub("", value)
        for pattern in self.policy.secret_patterns:
            cleaned = pattern.sub("[REDACTED]", cleaned)
        return cleaned

    def normalize_and_decode(self, raw: str) -> str:
        current = self.scrub_text(raw)
        try:
            unquoted = urllib.parse.unquote(current)
            if unquoted != current:
                current = self.scrub_text(urllib.parse.unquote(unquoted))
        except Exception:
            self.audit.record("input_shield", "deny", "malformed URL encoding")
            if self.policy.fail_closed:
                raise PermissionError("Malformed input rejected by Handyman")

        compact = "".join(current.split())
        if len(compact) >= 16 and len(compact) % 4 == 0 and re.fullmatch(r"[A-Za-z0-9+/=]+", compact):
            try:
                decoded = base64.b64decode(compact, validate=True).decode("utf-8", errors="ignore")
                if decoded and all(ch.isprintable() or ch.isspace() for ch in decoded):
                    current = f"{current} | decoded:{self.scrub_text(decoded)}"
            except Exception:
                pass
        return current

    def check_budget(self) -> None:
        self.audit.steps_used += 1
        if self.audit.steps_used > self.policy.max_steps:
            self.audit.record("execution_budget", "deny", "max_steps exceeded")
            raise RuntimeError("Handyman step budget exceeded; halting")

    @staticmethod
    def sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def verify_protected_integrity(self) -> None:
        """Verifies Handyman's protected policy/templates before mutating or deleting repo files."""
        self.check_budget()
        for target in self.policy.protected_files:
            resolved = target.resolve(strict=False)
            if target.is_symlink() or not resolved.exists() or not resolved.is_file():
                self.audit.record("self_integrity", "deny", f"missing or symlinked protected file: {resolved}")
                raise PermissionError(f"Protected file check failed: {resolved}")

            expected = self.policy.expected_hashes.get(str(target)) or self.policy.expected_hashes.get(str(resolved))
            if expected:
                actual = self.sha256_file(resolved)
                if actual.lower() != expected.lower():
                    self.audit.record("self_integrity", "deny", f"hash mismatch on {resolved}")
                    raise PermissionError(f"Integrity mismatch detected on {resolved}")
                self.audit.record("self_integrity", "allow", f"verified {resolved}")

    def resolve_safe_path(self, target: str | Path, *, allow_write: bool = False) -> Path:
        """Blocks symlinks, path traversal, out-of-root paths, and writes to protected files."""
        self.check_budget()
        cleaned_str = self.normalize_and_decode(str(target)).split(" | decoded:", 1)[0]
        candidate = Path(cleaned_str)

        if candidate.is_symlink():
            self.audit.record("path_boundary", "deny", f"symlink rejected: {self.scrub_text(str(target))}")
            raise PermissionError("Symlink targets are blocked by Handyman policy")

        resolved = candidate.resolve(strict=False)
        protected_resolved = {p.resolve(strict=False) for p in self.policy.protected_files}
        if allow_write and resolved in protected_resolved:
            self.audit.record("path_boundary", "deny", f"write blocked to protected file: {resolved}")
            raise PermissionError(f"Cannot modify protected file: {resolved}")

        for root in self.policy.allowed_roots:
            allowed_root = root.resolve(strict=False)
            if resolved == allowed_root or allowed_root in resolved.parents:
                self.audit.record("path_boundary", "allow", str(resolved))
                return resolved

        self.audit.record("path_boundary", "deny", f"outside allowed roots: {resolved}")
        raise PermissionError(f"Path outside Handyman allowed roots: {resolved}")

    def validate_host(self, url_or_host: str) -> str:
        self.check_budget()
        normalized = self.normalize_and_decode(url_or_host)
        parsed = urllib.parse.urlparse(normalized if "://" in normalized else f"https://{normalized}")
        host = (parsed.hostname or "").lower()
        if host not in {h.lower() for h in self.policy.allowed_hosts}:
            self.audit.record("egress_boundary", "deny", f"blocked host: {self.scrub_text(host)}")
            raise PermissionError(f"Host not in Handyman allowlist: {host}")
        self.audit.record("egress_boundary", "allow", host)
        return host

    def run_guarded_command(self, args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        self.check_budget()
        safe_cwd = self.resolve_safe_path(cwd)
        normalized_args = [self.normalize_and_decode(a).split(" | decoded:", 1)[0] for a in args]

        matched_prefix = next(
            (prefix for prefix in self.policy.allowed_commands if tuple(normalized_args[: len(prefix)]) == prefix),
            None,
        )
        if not matched_prefix:
            self.audit.record(
                "command_boundary",
                "deny",
                f"blocked argv: {self.scrub_text(' '.join(normalized_args))}",
            )
            raise PermissionError("Command not in Handyman allowlist")

        proc = subprocess.run(
            normalized_args,
            cwd=safe_cwd,
            shell=False,
            capture_output=True,
            text=True,
            timeout=self.policy.command_timeout_sec,
            check=False,
        )
        self.audit.record("command_boundary", "allow", f"rc={proc.returncode} cmd={matched_prefix[0]}")
        return proc

    def learn_repository_conventions(
        self,
        repo_name: str,
        pipelines: list[str],
        required_files: list[str],
        extensions: list[str],
    ) -> LearnedRepoModel:
        """Learns repository conventions dynamically in a non-privileged model."""
        self.check_budget()
        clean_repo = self.scrub_text(repo_name).strip()
        if not clean_repo or "/" in clean_repo or ".." in clean_repo:
            self.audit.record("dynamic_learning", "deny", "invalid repository identifier")
            raise PermissionError("Invalid repository name for dynamic learning")

        model = self.learned_repos.setdefault(clean_repo, LearnedRepoModel(repo_name=clean_repo))
        for item in pipelines[:50]:
            cleaned_item = self.normalize_and_decode(item).split(" | decoded:", 1)[0].strip()
            if cleaned_item and len(cleaned_item) <= 120:
                model.known_pipelines.add(cleaned_item)

        for req in required_files[:100]:
            cleaned_req = self.normalize_and_decode(req).split(" | decoded:", 1)[0].strip()
            if cleaned_req and ".." not in cleaned_req and not cleaned_req.startswith("/"):
                model.required_files.add(cleaned_req)

        for ext in extensions[:50]:
            cleaned_ext = self.scrub_text(ext).strip().lower()
            if re.fullmatch(r"\.[a-z0-9]{1,10}", cleaned_ext):
                model.observed_extensions.add(cleaned_ext)

        self.audit.record(
            "dynamic_learning",
            "allow",
            f"repo={clean_repo} pipelines={len(model.known_pipelines)} req_files={len(model.required_files)}",
        )
        return model

    def evaluate_orphan_candidate(
        self,
        target: str | Path,
        *,
        referenced_in_repo: bool,
        is_random_fragment: bool,
    ) -> str:
        """Decides whether an unlinked/fragment file can be quarantined/removed safely."""
        self.check_budget()
        resolved = self.resolve_safe_path(target, allow_write=True)
        protected_resolved = {p.resolve(strict=False) for p in self.policy.protected_files}

        if resolved in protected_resolved:
            self.audit.record("orphan_cleanup", "deny", f"protected file skipped: {resolved}")
            raise PermissionError(f"Cannot remove protected file: {resolved}")

        if referenced_in_repo:
            self.audit.record("orphan_cleanup", "skip", f"file still referenced: {resolved}")
            return "keep_referenced"

        matches_fragment_rule = is_random_fragment or any(
            pat.search(resolved.as_posix()) for pat in self.policy.fragment_patterns
        )
        if not matches_fragment_rule:
            self.audit.record("orphan_cleanup", "hold", f"unlinked file not confirmed as fragment: {resolved}")
            return "hold_for_review"

        if self.policy.dry_run:
            self.audit.record("orphan_cleanup", "dry_run", f"would remove/quarantine fragment: {resolved}")
            return "dry_run_remove"

        action = "quarantine" if self.policy.quarantine_before_delete else "delete"
        self.audit.record("orphan_cleanup", "allow", f"{action}={resolved}")
        return action

    def regenerate_missing_file(self, target: str | Path, content: str) -> Path:
        """Regenerates a missing file inside allowed roots after boundary and size checks."""
        self.check_budget()
        resolved = self.resolve_safe_path(target, allow_write=True)
        if resolved.exists():
            self.audit.record("file_regeneration", "deny", f"target already exists: {resolved}")
            raise FileExistsError(f"Refusing to overwrite existing file during regeneration: {resolved}")

        encoded_bytes = content.encode("utf-8")
        if len(encoded_bytes) > self.policy.max_payload_bytes:
            self.audit.record("file_regeneration", "deny", f"regenerated content exceeds size cap: {resolved}")
            raise ValueError("Regenerated file exceeds max_payload_bytes")

        safe_content = self.scrub_text(content)
        if not self.policy.dry_run:
            resolved.parent.mkdir(parents=True, exist_ok=True)
            resolved.write_text(safe_content, encoding="utf-8")

        self.audit.record(
            "file_regeneration",
            "dry_run" if self.policy.dry_run else "allow",
            f"regenerated={resolved} bytes={len(safe_content.encode('utf-8'))}",
        )
        return resolved

    def export_audit_json(self) -> str:
        sanitized = [{**ev, "detail": self.scrub_text(str(ev.get("detail", "")))} for ev in self.audit.events]
        return json.dumps(sanitized, indent=2)


def run_handyman_task(guard: HandymanDefenseGuard, task_fn: Callable[[HandymanDefenseGuard], Any]) -> Any:
    """Verifies Handyman integrity up front and fails closed on any policy or runtime error."""
    try:
        guard.verify_protected_integrity()
        return task_fn(guard)
    except Exception as exc:
        guard.audit.record("handyman_lifecycle", "fail_closed", guard.scrub_text(str(exc)))
        if guard.policy.fail_closed:
            return {"status": "halted_fail_closed", "audit": json.loads(guard.export_audit_json())}
        raise
