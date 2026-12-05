"""TheQuarterMaster ignition gatekeeper & self-defense wrapper for Navigator."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class QuarterMasterPolicy:
    allowed_roots: tuple[Path, ...]
    allowed_hosts: tuple[str, ...]
    protected_files: tuple[Path, ...] = ()
    expected_hashes: dict[str, str] = field(default_factory=dict)
    max_steps: int = 15
    max_credential_age_sec: float = 10.0
    fail_closed: bool = True
    secret_patterns: tuple[re.Pattern[str], ...] = (
        re.compile(r"(?i)(token|secret|password|api[_-]?key|signature|nonce)\s*[:=]\s*['\"]?[\w\-./+]{8,}"),
        re.compile(r"\b(ghp_|github_pat_)[A-Za-z0-9_]{10,}\b"),
    )


@dataclass
class QuarterMasterAuditLog:
    bot_name: str = "TheQuarterMaster"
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


@dataclass(frozen=True)
class IgnitionCredentialBundle:
    """Dual-source credential payload evaluated before Navigator enables vehicle start."""

    vehicle_id: str
    operator_id: str
    installation_epoch: str
    challenge_nonce: str
    issued_at_ts: float
    # Trust-Shell registration state
    shell_credential_digest: str
    shell_app_invalidated: bool
    # Trust-Main signed attestation state
    main_credential_digest: str
    main_signature_valid: bool
    main_app_invalidated: bool


class QuarterMasterDefenseGuard:
    """Hardens TheQuarterMaster and enforces dual-source Trust-Shell + Trust-Main ignition lock."""

    CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\u200b-\u200f\u202a-\u202e]")
    SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]{3,64}$")

    def __init__(self, policy: QuarterMasterPolicy) -> None:
        self.policy = policy
        self.audit = QuarterMasterAuditLog()
        self._consumed_nonces: set[str] = set()

    def scrub_text(self, value: str) -> str:
        cleaned = self.CONTROL_CHARS.sub("", value)
        for pattern in self.policy.secret_patterns:
            cleaned = pattern.sub("[REDACTED]", cleaned)
        return cleaned

    def sanitize_input(self, raw: str) -> str:
        current = self.scrub_text(raw)
        try:
            unquoted = urllib.parse.unquote(current)
            if unquoted != current:
                current = self.scrub_text(urllib.parse.unquote(unquoted))
        except Exception:
            self.audit.record("input_shield", "deny", "malformed URL encoding")
            raise PermissionError("Malformed input rejected by TheQuarterMaster")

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
            self.audit.record("execution_budget", "deny", "max_steps exceeded; ignition locked")
            raise RuntimeError("TheQuarterMaster step budget exceeded; failing closed")

    @staticmethod
    def sha256_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def verify_protected_integrity(self) -> None:
        """Verifies QuarterMaster policy/code hashes before evaluating ignition state."""
        self.check_budget()
        for target in self.policy.protected_files:
            resolved = target.resolve(strict=False)
            if target.is_symlink() or not resolved.exists() or not resolved.is_file():
                self.audit.record("self_integrity", "deny", f"protected file missing/symlinked: {resolved}")
                raise PermissionError(f"Protected file check failed: {resolved}")

            expected = self.policy.expected_hashes.get(str(target)) or self.policy.expected_hashes.get(str(resolved))
            if expected:
                actual = self.sha256_file(resolved)
                if actual.lower() != expected.lower():
                    self.audit.record("self_integrity", "deny", f"hash mismatch on {resolved}")
                    raise PermissionError(f"Integrity mismatch detected on {resolved}")
                self.audit.record("self_integrity", "allow", f"verified {resolved}")

    def validate_host(self, url_or_host: str) -> str:
        """Restricts outbound Trust-Shell / Trust-Main API calls to allowlisted hosts only."""
        self.check_budget()
        normalized = self.sanitize_input(url_or_host)
        parsed = urllib.parse.urlparse(normalized if "://" in normalized else f"https://{normalized}")
        host = (parsed.hostname or "").lower()
        if host not in {h.lower() for h in self.policy.allowed_hosts}:
            self.audit.record("egress_boundary", "deny", f"blocked host: {self.scrub_text(host)}")
            raise PermissionError(f"Host not in TheQuarterMaster allowlist: {host}")
        self.audit.record("egress_boundary", "allow", host)
        return host

    def verify_ignition_gate(self, bundle: IgnitionCredentialBundle, *, now_ts: float | None = None) -> bool:
        """Returns True ONLY if Trust-Shell and Trust-Main credentials match; otherwise locks ignition."""
        self.check_budget()
        current_ts = time.time() if now_ts is None else now_ts

        # 1. Validate identifier formats to block control-char / injection smuggling
        for label, val in (
            ("vehicle_id", bundle.vehicle_id),
            ("operator_id", bundle.operator_id),
            ("installation_epoch", bundle.installation_epoch),
            ("challenge_nonce", bundle.challenge_nonce),
        ):
            cleaned = self.sanitize_input(val).split(" | decoded:", 1)[0]
            if cleaned != val or not self.SAFE_ID.fullmatch(cleaned):
                self.audit.record("ignition_gate", "lock", f"invalid {label} format")
                raise PermissionError(f"Invalid {label}; vehicle start blocked")

        # 2. Enforce app-level burn/invalidation across both sources
        if bundle.shell_app_invalidated or bundle.main_app_invalidated:
            self.audit.record("ignition_gate", "lock", "app invalidated; reinstall required")
            raise PermissionError("App installation invalidated; vehicle start blocked")

        # 3. Enforce single-use nonce and strict freshness window against replay attacks
        if bundle.challenge_nonce in self._consumed_nonces:
            self.audit.record("ignition_gate", "lock", "replayed challenge nonce detected")
            raise PermissionError("Replayed challenge nonce; vehicle start blocked")

        age = current_ts - bundle.issued_at_ts
        if age < -2.0 or age > self.policy.max_credential_age_sec:
            self.audit.record("ignition_gate", "lock", f"stale or future credential age={round(age, 2)}s")
            raise PermissionError("Expired or invalid credential timestamp; vehicle start blocked")

        # 4. Require valid Trust-Main cryptographic signature AND constant-time digest match
        if not bundle.main_signature_valid:
            self.audit.record("ignition_gate", "lock", "Trust-Main signature invalid")
            raise PermissionError("Trust-Main signature verification failed; vehicle start blocked")

        if not bundle.shell_credential_digest or not hmac.compare_digest(
            bundle.shell_credential_digest.strip().lower(),
            bundle.main_credential_digest.strip().lower(),
        ):
            self.audit.record("ignition_gate", "lock", "Trust-Shell and Trust-Main credential mismatch")
            raise PermissionError("Credential mismatch between Trust-Shell and Trust-Main; vehicle start blocked")

        self._consumed_nonces.add(bundle.challenge_nonce)
        self.audit.record(
            "ignition_gate",
            "unlock",
            f"vehicle={bundle.vehicle_id} operator={bundle.operator_id} epoch={bundle.installation_epoch}",
        )
        return True

    def export_audit_json(self) -> str:
        sanitized = [{**ev, "detail": self.scrub_text(str(ev.get("detail", "")))} for ev in self.audit.events]
        return json.dumps(sanitized, indent=2)


def authorize_vehicle_start(
    guard: QuarterMasterDefenseGuard,
    bundle: IgnitionCredentialBundle,
    *,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Fail-closed entrypoint for Navigator's C++ hardware bridge ignition check."""
    try:
        guard.verify_protected_integrity()
        unlocked = guard.verify_ignition_gate(bundle, now_ts=now_ts)
        if not unlocked:
            raise PermissionError("Ignition gate returned non-true state")
        return {
            "ignition_permitted": True,
            "state": "IGNITION_UNLOCKED",
            "vehicle_id": bundle.vehicle_id,
            "audit": json.loads(guard.export_audit_json()),
        }
    except Exception as exc:
        guard.audit.record("ignition_lifecycle", "fail_closed_lock", guard.scrub_text(str(exc)))
        return {
            "ignition_permitted": False,
            "state": "IGNITION_LOCKED",
            "reason": guard.scrub_text(str(exc)),
            "audit": json.loads(guard.export_audit_json()),
        }
