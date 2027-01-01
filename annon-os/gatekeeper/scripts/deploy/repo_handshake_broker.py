import base64
import hashlib
import json
import os
import sqlite3
import time
import urllib.error
import urllib.request
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

GITHUB_API = "https://api.github.com"


def canonical_bytes(obj: dict) -> bytes:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def load_trusted_repo_pubkeys(env_var: str = "TRUSTED_REPO_PUBKEYS_JSON") -> dict[str, bytes]:
    """Loads pinned Ed25519 public keys keyed by 'owner/repo' (raw 32-byte base64)."""
    raw = os.environ.get(env_var, "").strip()
    if not raw:
        raise RuntimeError(f"Missing {env_var}")
    parsed = json.loads(raw)
    keys: dict[str, bytes] = {}
    for repo, b64_key in parsed.items():
        key_bytes = base64.b64decode(b64_key, validate=True)
        if len(key_bytes) != 32:
            raise ValueError(f"Invalid Ed25519 key length for {repo}")
        keys[repo] = key_bytes
    return keys


def init_broker_db(db_path: str) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS seen_inquiries (
                inquiry_id       TEXT PRIMARY KEY,
                source_repo      TEXT NOT NULL,
                nonce            TEXT NOT NULL,
                payload_sha256   TEXT NOT NULL,
                status           TEXT NOT NULL, -- ACCEPTED | REJECTED
                reason           TEXT NOT NULL,
                created_at_unix  INTEGER NOT NULL,
                UNIQUE(source_repo, nonce)
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def github_get_json(url: str, token: str) -> list | dict:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "trustshell-repo-handshake-broker",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_open_inquiries(peer_repos: list[str], token: str, label: str = "trust-inquiry") -> list[tuple[str, dict]]:
    """Pulls JSON inquiry envelopes from open issues labeled 'trust-inquiry'."""
    results: list[tuple[str, dict]] = []
    for repo in peer_repos:
        url = f"{GITHUB_API}/repos/{repo}/issues?state=open&labels={label}&per_page=50"
        try:
            issues = github_get_json(url, token)
        except urllib.error.URLError as exc:
            print(f"[warn] failed polling {repo}: {exc}")
            continue
        if not isinstance(issues, list):
            continue
        for issue in issues:
            body = (issue.get("body") or "").strip()
            if not body:
                continue
            try:
                envelope = json.loads(body)
                if isinstance(envelope, dict):
                    results.append((repo, envelope))
            except json.JSONDecodeError:
                continue
    return results


def verify_and_issue_handshake(
    db_path: str,
    source_repo: str,
    envelope: dict,
    trusted_pubkeys: dict[str, bytes],
    broker_privkey: Ed25519PrivateKey,
    broker_key_id: str,
    btc_receiver: str,
    now_unix: int | None = None,
    ttl_seconds: int = 300,
) -> dict:
    now = int(time.time()) if now_unix is None else now_unix
    payload = envelope.get("payload")
    sig_b64 = envelope.get("sig_b64")

    if source_repo not in trusted_pubkeys:
        return {"accepted": False, "reason": "untrusted_repo", "source_repo": source_repo}
    if not isinstance(payload, dict) or not isinstance(sig_b64, str):
        return {"accepted": False, "reason": "malformed_envelope", "source_repo": source_repo}

    required = {
        "inquiry_id",
        "source_repo",
        "target_repo",
        "unit_id",
        "user_id",
        "municipality_id",
        "agency_id",
        "credential_ref",
        "nonce",
        "issued_at_unix",
        "expires_at_unix",
    }
    if not required.issubset(payload.keys()):
        return {"accepted": False, "reason": "missing_fields", "source_repo": source_repo}
    if payload["source_repo"] != source_repo:
        return {"accepted": False, "reason": "repo_spoof_mismatch", "source_repo": source_repo}
    if payload["issued_at_unix"] > now + 60 or now > payload["expires_at_unix"] + 60:
        return {"accepted": False, "reason": "inquiry_expired_or_future", "source_repo": source_repo}

    canonical = canonical_bytes(payload)
    digest = hashlib.sha256(canonical).hexdigest()
    if envelope.get("payload_sha256") != digest:
        return {"accepted": False, "reason": "digest_mismatch", "source_repo": source_repo}

    try:
        sig = base64.b64decode(sig_b64, validate=True)
        Ed25519PublicKey.from_public_bytes(trusted_pubkeys[source_repo]).verify(sig, canonical)
    except (ValueError, InvalidSignature):
        return {"accepted": False, "reason": "invalid_repo_signature", "source_repo": source_repo}

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT 1 FROM seen_inquiries WHERE inquiry_id = ? OR (source_repo = ? AND nonce = ?)",
            (payload["inquiry_id"], source_repo, payload["nonce"]),
        ).fetchone()
        if existing is not None:
            conn.rollback()
            return {"accepted": False, "reason": "replay_detected", "source_repo": source_repo}

        conn.execute(
            """
            INSERT INTO seen_inquiries (
                inquiry_id, source_repo, nonce, payload_sha256, status, reason, created_at_unix
            ) VALUES (?, ?, ?, ?, 'ACCEPTED', 'ok', ?)
            """,
            (payload["inquiry_id"], source_repo, payload["nonce"], digest, now),
        )
        conn.commit()
    finally:
        conn.close()

    handshake_payload = {
        "version": 1,
        "purpose": "trust_shell_btc_receipt_binding",
        "inquiry_id": payload["inquiry_id"],
        "source_repo": source_repo,
        "unit_id": payload["unit_id"],
        "user_id": payload["user_id"],
        "municipality_id": payload["municipality_id"],
        "agency_id": payload["agency_id"],
        "credential_ref": payload["credential_ref"],
        "cadence_months": 24,
        "target_usd_cents": 5000,
        "receiver_address": btc_receiver,
        "handshake_nonce": payload["nonce"],
        "issued_at_unix": now,
        "expires_at_unix": now + ttl_seconds,
    }
    hs_canonical = canonical_bytes(handshake_payload)
    hs_digest = hashlib.sha256(hs_canonical).hexdigest()
    hs_sig_b64 = base64.b64encode(broker_privkey.sign(hs_canonical)).decode("ascii")

    return {
        "accepted": True,
        "reason": "ok",
        "envelope": {
            "payload": handshake_payload,
            "payload_sha256": hs_digest,
            "broker_key_id": broker_key_id,
            "broker_sig_b64": hs_sig_b64,
        },
    }


def main() -> None:
    db_path = os.environ.get("BROKER_DB_PATH", "data/repo_handshake_broker.sqlite")
    token = os.environ["GITHUB_TOKEN"]
    peer_repos = [r.strip() for r in os.environ["PEER_REPOS"].split(",") if r.strip()]
    btc_receiver = os.environ["BTC_RECEIVER"].strip()
    broker_key_id = os.environ.get("BROKER_KEY_ID", "ed25519:trustmain-broker-k1")
    broker_priv_raw = base64.b64decode(os.environ["BROKER_PRIVKEY_B64"], validate=True)
    broker_privkey = Ed25519PrivateKey.from_private_bytes(broker_priv_raw)
    trusted_pubkeys = load_trusted_repo_pubkeys()

    init_broker_db(db_path)
    inquiries = fetch_open_inquiries(peer_repos, token)

    out = []
    for repo, envelope in inquiries:
        result = verify_and_issue_handshake(
            db_path=db_path,
            source_repo=repo,
            envelope=envelope,
            trusted_pubkeys=trusted_pubkeys,
            broker_privkey=broker_privkey,
            broker_key_id=broker_key_id,
            btc_receiver=btc_receiver,
        )
        out.append(result)

    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
