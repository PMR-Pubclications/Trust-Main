from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Literal, Protocol

Division = Literal["police", "fire", "ems", "municipal_logistics"]
OperateMode = Literal["drive", "fly", "pilot"]


class AuthError(PermissionError):
    """Raised when a caller fails authentication or replay checks."""


@dataclass(frozen=True)
class PersonnelCredential:
    user_id: str
    active_status: str                 # "active", "suspended", "expired", "revoked"
    division: Division
    allowed_modes: tuple[OperateMode, ...]
    clearance_level: int
    assigned_vehicles: tuple[str, ...]
    expires_at: int


class CredentialStore(Protocol):
    """Read-only credential boundary (no raw PII or signing secrets exposed)."""
    def get_credential(self, user_id: str) -> PersonnelCredential | None: ...


class NonceReplayCache:
    """Bounded TTL cache to reject replayed request_ids."""

    def __init__(self, ttl_seconds: int = 120, max_entries: int = 10_000) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._seen: dict[str, int] = {}

    def check_and_record(self, request_id: str, now_ts: int) -> None:
        expired_keys = [k for k, exp in self._seen.items() if exp <= now_ts]
        for k in expired_keys:
            del self._seen[k]

        if request_id in self._seen:
            raise AuthError("replay_detected")

        if len(self._seen) >= self.max_entries:
            oldest_key = next(iter(self._seen))
            del self._seen[oldest_key]

        self._seen[request_id] = now_ts + self.ttl_seconds


def sign_request_payload(payload_bytes: bytes, caller_key: bytes) -> str:
    return hmac.new(caller_key, payload_bytes, hashlib.sha256).hexdigest()


def verify_caller_auth(
    raw_body: bytes,
    caller_id: str,
    timestamp_s: int,
    signature_hex: str,
    caller_keys: dict[str, bytes],
    now_ts: int,
    max_skew_s: int = 30,
) -> None:
    """Authenticate Quartermaster using per-caller HMAC over raw body + timestamp."""
    if abs(now_ts - timestamp_s) > max_skew_s:
        raise AuthError("request_timestamp_skew")

    key = caller_keys.get(caller_id)
    if not key:
        raise AuthError("unknown_caller")

    signing_input = f"{caller_id}:{timestamp_s}:".encode("utf-8") + raw_body
    expected = hmac.new(key, signing_input, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature_hex):
        raise AuthError("invalid_caller_signature")


def canonical_attestation_bytes(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


class LibrarianAttestationService:
    def __init__(
        self,
        store: CredentialStore,
        caller_keys: dict[str, bytes],
        attestation_secret: bytes,
        replay_cache: NonceReplayCache | None = None,
        max_skew_s: int = 30,
    ) -> None:
        self.store = store
        self.caller_keys = caller_keys
        self.attestation_secret = attestation_secret
        self.replay_cache = replay_cache or NonceReplayCache()
        self.max_skew_s = max_skew_s

    def handle_attestation_request(
        self,
        raw_body: bytes,
        caller_id: str,
        timestamp_s: int,
        caller_signature_hex: str,
        now_ts: int | None = None,
    ) -> dict:
        now = int(time.time()) if now_ts is None else now_ts

        verify_caller_auth(
            raw_body=raw_body,
            caller_id=caller_id,
            timestamp_s=timestamp_s,
            signature_hex=caller_signature_hex,
            caller_keys=self.caller_keys,
            now_ts=now,
            max_skew_s=self.max_skew_s,
        )

        req = json.loads(raw_body.decode("utf-8"))
        request_id = str(req["request_id"])
        user_id = str(req["user_id"])
        issued_at = int(req["issued_at"])

        if abs(now - issued_at) > self.max_skew_s:
            raise AuthError("request_expired_or_skewed")

        self.replay_cache.check_and_record(request_id, now)

        cred = self.store.get_credential(user_id)
        if cred is None:
            payload = {
                "request_id": request_id,
                "user_id": user_id,
                "credential_valid": False,
                "active_status": "not_found",
                "division": req.get("division", "municipal_logistics"),
                "allowed_modes": [],
                "clearance_level": 0,
                "assigned_vehicles": [],
                "expires_at": 0,
            }
        else:
            valid = cred.active_status == "active" and cred.expires_at > now
            payload = {
                "request_id": request_id,
                "user_id": cred.user_id,
                "credential_valid": valid,
                "active_status": cred.active_status,
                "division": cred.division,
                "allowed_modes": list(cred.allowed_modes),
                "clearance_level": cred.clearance_level,
                "assigned_vehicles": list(cred.assigned_vehicles),
                "expires_at": cred.expires_at,
            }

        payload["signature_hex"] = hmac.new(
            self.attestation_secret,
            canonical_attestation_bytes({k: v for k, v in payload.items() if k != "signature_hex"}),
            hashlib.sha256,
        ).hexdigest()
        return payload


class InMemoryCredentialStore:
    """Example read-only store for local tests; replace with DB/vault-backed reader."""

    def __init__(self, records: dict[str, PersonnelCredential]) -> None:
        self._records = records

    def get_credential(self, user_id: str) -> PersonnelCredential | None:
        return self._records.get(user_id)


if __name__ == "__main__":
    caller_secret = secrets.token_bytes(32)
    attestation_secret = secrets.token_bytes(32)
    now = int(time.time())

    store = InMemoryCredentialStore({
        "op-402": PersonnelCredential(
            user_id="op-402",
            active_status="active",
            division="police",
            allowed_modes=("drive",),
            clearance_level=3,
            assigned_vehicles=("veh-pd-12",),
            expires_at=now + 3600,
        )
    })
    service = LibrarianAttestationService(
        store=store,
        caller_keys={"quartermaster": caller_secret},
        attestation_secret=attestation_secret,
    )

    body = json.dumps({
        "request_id": "req-001",
        "user_id": "op-402",
        "vehicle_id": "veh-pd-12",
        "division": "police",
        "mode": "drive",
        "min_clearance": 2,
        "issued_at": now,
    }, sort_keys=True).encode("utf-8")

    sig = sign_request_payload(f"quartermaster:{now}:".encode("utf-8") + body, caller_secret)
    response = service.handle_attestation_request(body, "quartermaster", now, sig, now_ts=now)
    print(json.dumps(response, indent=2))
