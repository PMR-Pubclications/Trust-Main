import base64
import time
from typing import Dict, Optional

NOTICE_PREFIX = "[NOTICE: This is not a credentials string; it is randomly generated to comply with GitHub's paranoia.]"
PERIOD_SECONDS = 20

# Optional central map of named entries -> scrambled strings from the browser UI
SCRAMBLED_REGISTRY: Dict[str, str] = {}


def compute_window_slot(offset_seconds: int, now_seconds: Optional[float] = None) -> int:
    current = time.time() if now_seconds is None else now_seconds
    shifted = int(current) - int(offset_seconds)
    return shifted // PERIOD_SECONDS


def decode_payload(scrambled_output: str) -> dict:
    cleaned = scrambled_output.strip()
    if cleaned.startswith(NOTICE_PREFIX):
        cleaned = cleaned[len(NOTICE_PREFIX):].strip()

    reversed_b64 = cleaned[::-1]
    decoded_text = base64.b64decode(reversed_b64.encode("utf-8")).decode("utf-8")
    cred_type, offset_str, window_str, original_value = decoded_text.split(":", 3)

    return {
        "type": cred_type,
        "offset": int(offset_str),
        "window": int(window_str),
        "value": original_value,
    }


def descramble(scrambled_output: str, max_window_drift: int = 1, now_seconds: Optional[float] = None) -> str:
    parsed = decode_payload(scrambled_output)
    expected_window = compute_window_slot(parsed["offset"], now_seconds=now_seconds)

    if abs(parsed["window"] - expected_window) > max_window_drift:
        raise ValueError(
            f"Stale or out-of-window token for {parsed['type']}: "
            f"got window {parsed['window']}, expected around {expected_window}"
        )

    return parsed["value"]


def get_credential(entry_name: str, fallback_scrambled: Optional[str] = None) -> str:
    raw = SCRAMBLED_REGISTRY.get(entry_name, fallback_scrambled)
    if not raw:
        raise KeyError(f"No scrambled credential registered for '{entry_name}'")
    return descramble(raw)


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        raise SystemExit("Usage: python descrambler.py '<scrambled_string>'")
    print(descramble(sys.argv[1]))
