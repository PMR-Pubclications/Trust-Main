import base64
import hashlib
import json
import os
import sqlite3
import time
import uuid
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

ALLOWED_CAPABILITIES = {
    "voice_navigation",
    "screen_reader_bridge",
    "lidar_obstacle_audio",
    "sonar_haptic_alerts",
    "hands_free_commands",
}


def canonical_bytes(obj: dict) -> bytes:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def init_accessibility_db(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accessibility_grants (
                grant_id          TEXT PRIMARY KEY,
                source_repo       TEXT NOT NULL,
                unit_id           TEXT NOT NULL,
                user_id           TEXT NOT NULL,
                onboarding_epoch  INTEGER NOT NULL,
                nonce             TEXT NOT NULL,
                capabilities_json TEXT NOT NULL,
                status            TEXT NOT NULL, -- GRANTED | DENIED
                reason            TEXT NOT NULL,
                issued_at_unix    INTEGER NOT NULL,
                expires_at_unix   INTEGER NOT NULL,
                UNIQUE(source_repo, nonce)
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def issue_accessibility_handshake(
    db_path: str,
    source_repo: str,
    expected_os_repo: str,
    inquiry_envelope: dict,
    os_repo_pubkey_raw: bytes,
    broker_privkey: Ed25519PrivateKey,
    broker_key_id: str,
    now_unix: int | None = None,
    ttl_seconds: int = 3600,
) -> dict:
    now = int(time.time()) if now_unix is None else now_unix
    payload = inquiry_envelope.get("payload")
    sig_b64 = inquiry_envelope.get("sig_b64")

    if source_repo != expected_os_repo:
        return {"granted": False, "reason": "unexpected_os_repo"}
    if not isinstance(payload, dict) or not isinstance(sig_b64, str):
        return {"granted": False, "reason": "malformed_envelope"}

    required = {
        "version",
        "purpose",
        "source_repo",
        "target_repo",
        "unit_id",
        "user_id",
        "onboarding_epoch",
        "requested_capabilities",
        "nonce",
        "issued_at_unix",
        "expires_at_unix",
    }
    if not required.issubset(payload.keys()):
        return {"granted": False, "reason": "missing_fields"}
    if payload["version"] != 1 or payload["purpose"] != "annonos_accessibility_inquiry":
        return {"granted": False, "reason": "invalid_purpose"}
    if payload["source_repo"] != source_repo:
        return {"granted": False, "reason": "repo_spoof_mismatch"}
    if payload["issued_at_unix"] > now + 60 or now > payload["expires_at_unix"] + 60:
        return {"granted": False, "reason": "inquiry_expired_or_future"}

    requested = payload.get("requested_capabilities")
    if not isinstance(requested, list) or not requested:
        return {"granted": False, "reason": "empty_capabilities"}

    approved_caps = sorted(
        {c for c in requested if isinstance(c, str) and c in ALLOWED_CAPABILITIES}
    )
    if not approved_caps:
        return {"granted": False, "reason": "no_allowed_capabilities"}

    canonical = canonical_bytes(payload)
    digest = hashlib.sha256(canonical).hexdigest()
    if inquiry_envelope.get("payload_sha256") != digest:
        return {"granted": False, "reason": "digest_mismatch"}

    try:
        sig = base64.b64decode(sig_b64, validate=True)
        Ed25519PublicKey.from_public_bytes(os_repo_pubkey_raw).verify(sig, canonical)
    except (ValueError, InvalidSignature):
        return {"granted": False, "reason": "invalid_os_signature"}

    grant_id = str(uuid.uuid4())
    expires_at = now + ttl_seconds

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        dup = conn.execute(
            "SELECT 1 FROM accessibility_grants WHERE source_repo = ? AND nonce = ?",
            (source_repo, payload["nonce"]),
        ).fetchone()
        if dup is not None:
            conn.rollback()
            return {"granted": False, "reason": "replay_detected"}

        conn.execute(
            """
            INSERT INTO accessibility_grants (
                grant_id, source_repo, unit_id, user_id, onboarding_epoch,
                nonce, capabilities_json, status, reason, issued_at_unix, expires_at_unix
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'GRANTED', 'ok', ?, ?)
            """,
            (
                grant_id,
                source_repo,
                payload["unit_id"],
                payload["user_id"],
                int(payload["onboarding_epoch"]),
                payload["nonce"],
                json.dumps(approved_caps),
                now,
                expires_at,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    grant_payload = {
        "version": 1,
        "purpose": "trustmain_annonos_accessibility_grant",
        "grant_id": grant_id,
        "source_repo": source_repo,
        "unit_id": payload["unit_id"],
        "user_id": payload["user_id"],
        "onboarding_epoch": int(payload["onboarding_epoch"]),
        "approved_capabilities": approved_caps,
        "nonce": payload["nonce"],
        "issued_at_unix": now,
        "expires_at_unix": expires_at,
    }
    grant_canonical = canonical_bytes(grant_payload)
    grant_digest = hashlib.sha256(grant_canonical).hexdigest()
    grant_sig_b64 = base64.b64encode(broker_privkey.sign(grant_canonical)).decode("ascii")

    return {
        "granted": True,
        "reason": "ok",
        "envelope": {
            "payload": grant_payload,
            "payload_sha256": grant_digest,
            "broker_key_id": broker_key_id,
            "broker_sig_b64": grant_sig_b64,
        },
    }


def main() -> None:
    db_path = os.environ.get("ACCESSIBILITY_DB_PATH", "data/accessibility_grants.sqlite")
    expected_os_repo = os.environ.get("ANNONOS_REPO", "Tole1775/AnnonOS").strip()
    source_repo = os.environ["INQUIRY_SOURCE_REPO"].strip()
    inquiry_envelope = json.loads(os.environ["INQUIRY_ENVELOPE_JSON"])
    os_pubkey_raw = base64.b64decode(os.environ["ANNONOS_PUBKEY_B64"], validate=True)
    broker_key_id = os.environ.get("BROKER_KEY_ID", "ed25519:trustmain-broker-k1")
    broker_priv_raw = base64.b64decode(os.environ["BROKER_PRIVKEY_B64"], validate=True)
    broker_privkey = Ed25519PrivateKey.from_private_bytes(broker_priv_raw)

    init_accessibility_db(db_path)
    result = issue_accessibility_handshake(
        db_path=db_path,
        source_repo=source_repo,
        expected_os_repo=expected_os_repo,
        inquiry_envelope=inquiry_envelope,
        os_repo_pubkey_raw=os_pubkey_raw,
        broker_privkey=broker_privkey,
        broker_key_id=broker_key_id,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
