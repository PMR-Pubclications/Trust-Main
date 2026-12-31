"""Engineer bot internal self-defense wrapper for Trust-Main."""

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
class DefensePolicy:
    allowed_roots: tuple[Path, ...]
    allowed_hosts: tuple[str, ...]
    allowed_commands: tuple[tuple[str, ...], ...]
    max_steps: int = 25
    max_payload_bytes: int = 262_144
    command_timeout_sec: float = 15.0
    fail_closed: bool = True
    secret_patterns: tuple[re.Pattern[str], ...] = (
        re.compile(r"(?i)(token|secret|password|api[_-]?key|bearer)\s*[:=]\s*['\"]?[\w\-./+]{8,}"),
        re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{10,}\b"),
    )


@dataclass
class AuditTrail:
    bot_name: str = "engineer"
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


class EngineerDefenseGuard:
    """Enforces internal boundaries, input normalization, and fail-closed checks."""

    CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b-\u200f\u202a-\u202e]")

    def __init__(self, policy: DefensePolicy) -> None:
        self.policy = policy
        self.audit = AuditTrail()

    def scrub_text(self, value: str) -> str:
        """Removes hidden/control characters and masks secret-like strings."""
        cleaned = self.CONTROL_CHARS.sub("", value)
        for pattern in self.policy.secret_patterns:
            cleaned = pattern.sub("[REDACTED]", cleaned)
        return cleaned

    def normalize_and_decode(self, raw: str) -> str:
        """Decodes common encodings and normalizes text before boundary checks."""
        current = self.scrub_text(raw)
        try:
            unquoted = urllib.parse.unquote(current)
            if unquoted != current:
                current = self.scrub_text(urllib.parse.unquote(unquoted))
        except Exception:
            if self.policy.fail_closed:
                raise PermissionError("URL decode inspection failed")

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
            raise RuntimeError("Engineer bot step budget exceeded; halting")

    def resolve_safe_path(self, target: str | Path) -> Path:
        """Ensures file targets stay inside approved roots without symlink escape."""
        self.check_budget()
        candidate_str = self.normalize_and_decode(str(target)).split(" | decoded:", 1)[0]
        candidate = Path(candidate_str)

        absolute_candidate = candidate if candidate.is_absolute() else Path.cwd() / candidate
        current = Path(absolute_candidate.anchor)
        for part in absolute_candidate.parts[1:]:
            current /= part
            if current.is_symlink():
                self.audit.record("path_boundary", "deny", f"symlink rejected: {self.scrub_text(str(target))}")
                raise PermissionError("Symlink targets are blocked by policy")

        resolved = candidate.resolve(strict=False)
        for root in self.policy.allowed_roots:
            allowed_root = root.resolve(strict=False)
            if resolved == allowed_root or allowed_root in resolved.parents:
                self.audit.record("path_boundary", "allow", str(resolved))
                return resolved

        self.audit.record("path_boundary", "deny", f"outside allowed roots: {resolved}")
        raise PermissionError(f"Path outside allowed workspace roots: {resolved}")

    def validate_host(self, url_or_host: str) -> str:
        """Validates target host against policy allowlist after normalization."""
        self.check_budget()
        normalized = self.normalize_and_decode(url_or_host)
        parsed = urllib.parse.urlparse(normalized if "://" in normalized else f"https://{normalized}")
        host = (parsed.hostname or "").lower()
        try:
            port = parsed.port
        except ValueError:
            port = -1
        if (
            parsed.scheme != "https"
            or parsed.username is not None
            or parsed.password is not None
            or port not in (None, 443)
            or host not in {h.lower() for h in self.policy.allowed_hosts}
        ):
            self.audit.record("egress_boundary", "deny", f"blocked host: {self.scrub_text(host)}")
            raise PermissionError(f"Host not in allowlist: {host}")
        self.audit.record("egress_boundary", "allow", host)
        return host

    def run_guarded_command(self, args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        """Executes only explicitly allowlisted argv arrays with timeouts and no shell."""
        self.check_budget()
        safe_cwd = self.resolve_safe_path(cwd)
        normalized_args = [self.normalize_and_decode(a).split(" | decoded:", 1)[0] for a in args]

        matched_prefix = next(
            (prefix for prefix in self.policy.allowed_commands if tuple(normalized_args[: len(prefix)]) == prefix),
            None,
        )
        if not matched_prefix:
            self.audit.record("command_boundary", "deny", f"blocked argv: {self.scrub_text(' '.join(normalized_args))}")
            raise PermissionError("Command not in policy allowlist")

        try:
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
        except Exception as exc:
            self.audit.record("command_boundary", "halt", self.scrub_text(str(exc)))
            if self.policy.fail_closed:
                raise
            raise

    @staticmethod
    def sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def export_audit_json(self) -> str:
        sanitized_events = [
            {**ev, "detail": self.scrub_text(str(ev.get("detail", "")))} for ev in self.audit.events
        ]
        return json.dumps(sanitized_events, indent=2)


def run_engineer_task(guard: EngineerDefenseGuard, task_fn: Callable[[EngineerDefenseGuard], Any]) -> Any:
    """Wraps a multi-use bot task so failures fail closed and emit sanitized audit logs."""
    try:
        return task_fn(guard)
    except Exception as exc:
        guard.audit.record("task_lifecycle", "fail_closed", guard.scrub_text(str(exc)))
        if guard.policy.fail_closed:
            return {"status": "halted", "audit": json.loads(guard.export_audit_json())}
        raise
