from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass


@dataclass(frozen=True)
class TrustMainBridgeConfig:
    bridge_url: str = "http://127.0.0.1:8765/api/v1/bridge/wiring"
    shell_id: str = "trust-shell-ui"
    key_env: str = "TRUSTSHELL_BRIDGE_HMAC_KEY"
    timeout_s: float = 10.0


class TrustShellBridgeClient:
    """Thin UI-side bridge that ships wiring payloads to Trust-Main's backend."""

    def __init__(self, config: TrustMainBridgeConfig) -> None:
        self.config = config

    def submit_wiring(self, wiring_payload: dict) -> tuple[int, dict]:
        secret = os.environ.get(self.config.key_env, "").encode("utf-8")
        if not secret:
            return 503, {"ok": False, "error": f"missing_env:{self.config.key_env}"}

        envelope = {
            "source_repo": "Trust-Shell",
            "target_repo": "Trust-Main",
            "shell_id": self.config.shell_id,
            "nonce": str(uuid.uuid4()),
            "timestamp": int(time.time()),
            "payload": wiring_payload,
        }
        canonical = json.dumps(envelope, sort_keys=True, separators=(",", ":")).encode("utf-8")
        signature = hmac.new(secret, canonical, hashlib.sha256).hexdigest()

        req = urllib.request.Request(
            url=self.config.bridge_url,
            data=canonical,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Trust-Source": "Trust-Shell",
                "X-Trust-Shell-Id": self.config.shell_id,
                "X-Trust-Timestamp": str(envelope["timestamp"]),
                "X-Trust-Nonce": envelope["nonce"],
                "X-Trust-Signature": signature,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.config.timeout_s) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(body)
            except json.JSONDecodeError:
                parsed = {"ok": False, "error": body or "http_error"}
            return exc.code, parsed
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            return 502, {"ok": False, "error": f"bridge_unreachable:{type(exc).__name__}"}
