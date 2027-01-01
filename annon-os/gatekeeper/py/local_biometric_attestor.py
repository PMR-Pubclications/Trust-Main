import base64
import hashlib
import json
import time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def build_signed_attestation(
    unit_privkey: Ed25519PrivateKey,
    unit_id: str,
    agency_id: str,
    agent_id: str,
    onboarding_epoch: int,
    local_biometric_match: bool,
    local_card_match: bool,
    purpose: str = "checkin",
    now_unix: int | None = None,
    ttl_seconds: int = 120,
) -> dict:
    """Builds a local TrustShell attestation without exporting any biometric data."""
    now = int(time.time()) if now_unix is None else now_unix
    payload = {
        "version": 1,
        "purpose": purpose,
        "unit_id": unit_id,
        "agency_id": agency_id,
        "agent_id": agent_id,
        "onboarding_epoch": onboarding_epoch,
        "local_auth_ok": bool(local_biometric_match and local_card_match),
        "issued_at_unix": now,
        "expires_at_unix": now + ttl_seconds,
    }
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    sig_b64 = base64.b64encode(unit_privkey.sign(canonical)).decode("ascii")
    return {
        "payload": payload,
        "payload_sha256": digest,
        "unit_sig_b64": sig_b64,
    }


def wipe_local_trustshell_vault(vault_paths: list[str]) -> None:
    """Overwrites and removes local TrustShell biometric/session files on termination."""
    import os

    for path in vault_paths:
        if not os.path.exists(path):
            continue
        size = os.path.getsize(path)
        with open(path, "r+b") as fh:
            fh.seek(0)
            fh.write(os.urandom(max(size, 64)))
            fh.flush()
            os.fsync(fh.fileno())
        os.remove(path)
