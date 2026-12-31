from dataclasses import dataclass
import hashlib
import hmac
import json
import secrets
import time
from typing import Dict, List


@dataclass
class Fragment:
    packet_id: str
    chunk_index: int
    total_chunks: int
    root_hash: str
    payload: bytes
    tag: str


@dataclass
class AssemblyReceipt:
    packet_id: str
    root_hash: str
    receiver_nonce: str
    assembled_at: float
    signature: str


@dataclass
class HandshakeLease:
    packet_id: str
    root_hash: str
    epoch_id: int
    armed_at: float
    expires_at: float
    proof: str


def _hmac_hex(key: bytes, message: bytes) -> str:
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def split_packet(
    packet_id: str,
    ciphertext: bytes,
    transport_key: bytes,
    chunk_size: int = 64,
) -> tuple[str, List[Fragment]]:
    """Phase 1: Hash the full envelope, then slice into authenticated fragments."""
    root_hash = hashlib.sha256(ciphertext).hexdigest()
    chunks = [
        ciphertext[i : i + chunk_size] for i in range(0, len(ciphertext), chunk_size)
    ] or [b""]
    total = len(chunks)

    fragments: List[Fragment] = []
    for idx, part in enumerate(chunks):
        aad = f"{packet_id}:{idx}:{total}:{root_hash}".encode() + part
        tag = _hmac_hex(transport_key, aad)
        fragments.append(
            Fragment(
                packet_id=packet_id,
                chunk_index=idx,
                total_chunks=total,
                root_hash=root_hash,
                payload=part,
                tag=tag,
            )
        )
    return root_hash, fragments


class ReceiverAssembler:
    """Phase 2: Buffer verified fragments, check root digest, sign ASSEMBLED_OK."""

    def __init__(self, transport_key: bytes, receipt_key: bytes, max_chunks: int = 4096):
        self.transport_key = transport_key
        self.receipt_key = receipt_key
        self.max_chunks = max_chunks
        self._buffers: Dict[str, Dict[int, bytes]] = {}
        self._expected_totals: Dict[str, int] = {}
        self._root_hashes: Dict[str, str] = {}

    def ingest_fragment(self, frag: Fragment) -> AssemblyReceipt | None:
        if frag.total_chunks <= 0 or frag.total_chunks > self.max_chunks:
            raise ValueError("Invalid chunk count")

        aad = (
            f"{frag.packet_id}:{frag.chunk_index}:{frag.total_chunks}:{frag.root_hash}".encode()
            + frag.payload
        )
        expected_tag = _hmac_hex(self.transport_key, aad)
        if not hmac.compare_digest(expected_tag, frag.tag):
            return None  # Drop corrupted or unauthenticated fragment immediately.

        if frag.packet_id in self._root_hashes and self._root_hashes[frag.packet_id] != frag.root_hash:
            raise ValueError("Root hash mismatch within packet")

        self._root_hashes[frag.packet_id] = frag.root_hash
        self._expected_totals[frag.packet_id] = frag.total_chunks
        bucket = self._buffers.setdefault(frag.packet_id, {})
        bucket[frag.chunk_index] = frag.payload

        if len(bucket) < frag.total_chunks:
            return None

        reassembled = b"".join(bucket[i] for i in range(frag.total_chunks))
        actual_root = hashlib.sha256(reassembled).hexdigest()
        if actual_root != frag.root_hash:
            raise ValueError("Reassembled SHA-256 does not match root_hash")

        nonce = secrets.token_hex(16)
        now = time.time()
        payload = json.dumps(
            {
                "packet_id": frag.packet_id,
                "root_hash": actual_root,
                "receiver_nonce": nonce,
                "assembled_at": now,
            },
            separators=(",", ":"),
        ).encode()
        sig = _hmac_hex(self.receipt_key, payload)

        # Free staging buffer once committed.
        del self._buffers[frag.packet_id]
        return AssemblyReceipt(
            packet_id=frag.packet_id,
            root_hash=actual_root,
            receiver_nonce=nonce,
            assembled_at=now,
            signature=sig,
        )


def arm_handshake_lease(
    receipt: AssemblyReceipt,
    receipt_key: bytes,
    dept_key: bytes,
    ttl_seconds: float = 30.0,
    now: float | None = None,
) -> HandshakeLease:
    """Phase 3: Verify ASSEMBLED_OK, then arm the 30-second unlock/handshake window."""
    ts = time.time() if now is None else now
    payload = json.dumps(
        {
            "packet_id": receipt.packet_id,
            "root_hash": receipt.root_hash,
            "receiver_nonce": receipt.receiver_nonce,
            "assembled_at": receipt.assembled_at,
        },
        separators=(",", ":"),
    ).encode()
    expected_sig = _hmac_hex(receipt_key, payload)
    if not hmac.compare_digest(expected_sig, receipt.signature):
        raise PermissionError("Invalid ASSEMBLED_OK receipt signature")

    epoch_id = int(ts // ttl_seconds)
    expires_at = ts + ttl_seconds
    proof = _hmac_hex(
        dept_key,
        f"{receipt.packet_id}:{receipt.root_hash}:{receipt.receiver_nonce}:{epoch_id}:{expires_at}".encode(),
    )
    return HandshakeLease(
        packet_id=receipt.packet_id,
        root_hash=receipt.root_hash,
        epoch_id=epoch_id,
        armed_at=ts,
        expires_at=expires_at,
        proof=proof,
    )


def verify_handshake_lease(
    lease: HandshakeLease,
    expected_root_hash: str,
    receiver_nonce: str,
    dept_key: bytes,
    now: float | None = None,
) -> bool:
    ts = time.time() if now is None else now
    if ts > lease.expires_at or lease.root_hash != expected_root_hash:
        return False
    expected_proof = _hmac_hex(
        dept_key,
        f"{lease.packet_id}:{lease.root_hash}:{receiver_nonce}:{lease.epoch_id}:{lease.expires_at}".encode(),
    )
    return hmac.compare_digest(expected_proof, lease.proof)


if __name__ == "__main__":
    transport_key = secrets.token_bytes(32)
    receipt_key = secrets.token_bytes(32)
    dept_key = secrets.token_bytes(32)

    fake_sealed_envelope = b"ENCRYPTED_CASE_PACKET_BYTES_" * 10
    root_hash, frags = split_packet("CASE-2026-0042", fake_sealed_envelope, transport_key, chunk_size=32)

    receiver = ReceiverAssembler(transport_key, receipt_key)
    receipt = None
    # Simulate out-of-order trickle with no 30s clock running yet.
    for frag in reversed(frags):
        receipt = receiver.ingest_fragment(frag)

    assert receipt is not None
    lease = arm_handshake_lease(receipt, receipt_key, dept_key, ttl_seconds=30.0)
    print("Assembled & armed:", lease)
    print("Valid immediately:", verify_handshake_lease(lease, root_hash, receipt.receiver_nonce, dept_key))
    print(
        "Expired at +31s:",
        verify_handshake_lease(lease, root_hash, receipt.receiver_nonce, dept_key, now=lease.expires_at + 1.0),
    )
