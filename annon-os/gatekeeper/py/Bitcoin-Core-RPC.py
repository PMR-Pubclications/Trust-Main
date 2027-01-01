import hashlib
import json
import sqlite3
import time
import urllib.request


def rpc_call(url: str, user: str, password: str, method: str, params: list):
    payload = json.dumps({
        "jsonrpc": "1.0",
        "id": "trust-shell",
        "method": method,
        "params": params,
    }).encode("utf-8")

    req = urllib.request.Request(url, data=payload, method="POST")
    token = f"{user}:{password}".encode("utf-8")
    import base64
    req.add_header("Authorization", "Basic " + base64.b64encode(token).decode("ascii"))
    req.add_header("Content-Type", "application/json")

    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("error"):
        raise RuntimeError(f"RPC error: {data['error']}")
    return data["result"]


def derive_handshake_address(
    rpc_url: str,
    rpc_user: str,
    rpc_pass: str,
    watch_descriptor: str,  # e.g. "wpkh([fp/84'/0'/0']xpub.../0/*)#checksum"
    child_index: int,
) -> str:
    # Bitcoin Core supports [start, end] range derivation on ranged descriptors
    addresses = rpc_call(
        rpc_url,
        rpc_user,
        rpc_pass,
        "deriveaddresses",
        [watch_descriptor, [child_index, child_index]],
    )
    if not addresses or len(addresses) != 1:
        raise ValueError("Expected exactly one derived address")
    return addresses[0]


def register_handshake_payment(
    db_path: str,
    rpc_url: str,
    rpc_user: str,
    rpc_pass: str,
    watch_descriptor: str,
    unit_id: str,
    user_id: str,
    credential_ref: str,
    handshake_sig: str,
    next_due_at_unix: int,
    target_usd_cents: int = 5000,
) -> dict:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")

        # Allocate a monotonic child index per watch-only descriptor
        desc_hash = hashlib.sha256(watch_descriptor.encode("utf-8")).hexdigest()[:16]
        row = conn.execute(
            "SELECT next_index FROM descriptor_cursors WHERE desc_hash = ?",
            (desc_hash,),
        ).fetchone()
        child_index = 0 if row is None else row[0]

        address = derive_handshake_address(
            rpc_url, rpc_user, rpc_pass, watch_descriptor, child_index
        )

        now = int(time.time())
        handshake_id = hashlib.sha256(
            f"{unit_id}:{user_id}:{desc_hash}:{child_index}:{now}".encode("utf-8")
        ).hexdigest()

        conn.execute(
            """
            INSERT INTO descriptor_cursors (desc_hash, next_index)
            VALUES (?, ?)
            ON CONFLICT(desc_hash) DO UPDATE SET next_index = excluded.next_index
            """,
            (desc_hash, child_index + 1),
        )

        conn.execute(
            """
            INSERT INTO payment_handshakes (
                handshake_id, unit_id, user_id, credential_ref, handshake_sig,
                address, derivation_path, created_at_unix, expires_at_unix,
                target_usd_cents, next_due_at_unix, state
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ARMED')
            """,
            (
                handshake_id,
                unit_id,
                user_id,
                credential_ref,
                handshake_sig,
                address,
                f"desc:{desc_hash}/index:{child_index}",
                now,
                now + 86400 * 60,  # e.g., 60-day active window around renewal
                target_usd_cents,
                next_due_at_unix,
            ),
        )

        conn.commit()
        return {"handshake_id": handshake_id, "index": child_index, "address": address}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
