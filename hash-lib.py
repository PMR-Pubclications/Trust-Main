import hashlib
import hmac
import json
import time
from dataclasses import dataclass


@dataclass
class ReplayStore:
    """In-memory stand-in for an atomic store (Redis SET NX / DB unique constraint)."""
    seen_jti: set[str]

    def consume_once(self, jti: str, now: int) -> bool:
        # In production, enforce TTL expiry and row-level locking/atomicity in your DB.
        if jti in self.seen_jti:
            return False
        self.seen_jti.add(jti)
        return True


def canonical_bytes(obj: dict) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")


def compute_receipt_hash(receipt_without_hash: dict) -> str:
    return hashlib.sha256(canonical_bytes(receipt_without_hash)).hexdigest()


def verify_handoff_token(
    token: dict,
    expected_to_bot: str,
    required_scope: str,
    pinned_keys: dict[str, bytes],
    replay_store: ReplayStore,
    expected_prev_receipt_hash: str | None = None,
    skew_seconds: int = 5,
    now: int | None = None,
) -> tuple[bool, str]:
    now = int(time.time()) if now is None else now

    # 1. Structural & routing checks
    required = {"jti", "actor", "from_bot", "to_bot", "scope", "iat", "exp", "prev_receipt_hash", "sig"}
    if not required.issubset(token.keys()):
        return False, "missing_fields"
    if token["to_bot"] != expected_to_bot:
        return False, "wrong_target_bot"
    if required_scope not in token["scope"]:
        return False, "scope_denied"

    # 2. TTL & clock-skew checks
    iat = int(token["iat"])
    exp = int(token["exp"])
    if iat > now + skew_seconds:
        return False, "token_not_yet_valid"
    if exp <= now - skew_seconds:
        return False, "token_expired"

    # 3. Chain continuity check (if this hop expects a prior receipt)
    if expected_prev_receipt_hash is not None and token["prev_receipt_hash"] != expected_prev_receipt_hash:
        return False, "receipt_chain_mismatch"

    # 4. Signature verification against pinned sender key
    sender_key = pinned_keys.get(token["from_bot"])
    if not sender_key:
        return False, "unknown_sender_key"

    payload = {k: v for k, v in token.items() if k != "sig"}
    expected_sig = hmac.new(sender_key, canonical_bytes(payload), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, token["sig"]):
        return False, "invalid_signature"

    # 5. Single-use jti consumption (atomic in real deployments)
    if not replay_store.consume_once(token["jti"], now):
        return False, "replayed_jti"

    return True, "ok"


def verify_receipt_chain(receipts: list[dict], genesis_hash: str = "GENESIS") -> tuple[bool, str]:
    prev_hash = genesis_hash
    for idx, r in enumerate(receipts):
        if r.get("prev_hash") != prev_hash:
            return False, f"broken_link_at_{idx}"

        body = {k: v for k, v in r.items() if k not in {"receipt_hash", "bot_sig"}}
        recomputed = compute_receipt_hash(body)
        if r.get("receipt_hash") != recomputed:
            return False, f"hash_mismatch_at_{idx}"

        prev_hash = recomputed
    return True, "chain_valid"
