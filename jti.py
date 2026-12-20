import threading
import time
import uuid
from dataclasses import dataclass, field


@dataclass
class AtomicTTLReplayStore:
    """Thread-safe TTL replay store.

    For multi-worker or multi-VPS deployments, replace this with an atomic
    primitive such as Redis `SET key 1 NX PX <ttl_ms>` or a DB unique index
    on `(to_bot, jti)` with a background/indexed `expires_at` cleanup.
    """
    _entries: dict[str, int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _key(self, to_bot: str, jti: str) -> str:
        return f"{to_bot}:{jti}"

    def consume_once(self, to_bot: str, jti: str, token_exp: int, skew_seconds: int = 5, now: int | None = None) -> bool:
        now = int(time.time()) if now is None else now
        ttl_until = max(token_exp + skew_seconds, now + 1)
        key = self._key(to_bot, jti)

        with self._lock:
            # Prune expired entries lazily so memory stays bounded.
            expired = [k for k, exp_ts in self._entries.items() if exp_ts <= now]
            for k in expired:
                del self._entries[k]

            if key in self._entries:
                return False

            self._entries[key] = ttl_until
            return True


def mint_jti() -> str:
    return str(uuid.uuid4())


def regenerate_handoff_token(
    previous_token: dict,
    new_prev_receipt_hash: str,
    signer_fn,
    ttl_seconds: int = 60,
    now: int | None = None,
) -> dict:
    """Mint a replacement handoff token with a new jti and fresh TTL."""
    now = int(time.time()) if now is None else now
    unsigned_payload = {
        "jti": mint_jti(),
        "actor": previous_token["actor"],
        "from_bot": previous_token["from_bot"],
        "to_bot": previous_token["to_bot"],
        "scope": list(previous_token["scope"]),
        "iat": now,
        "exp": now + ttl_seconds,
        "prev_receipt_hash": new_prev_receipt_hash,
    }
    unsigned_payload["sig"] = signer_fn(unsigned_payload)
    return unsigned_payload
