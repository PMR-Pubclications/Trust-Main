#!/usr/bin/env bash
# Updates the speech/OCR packages to the latest versions, installed inside the repo (tts/vendor).
set -euo pipefail
exec python3 "$(dirname "$0")/update.py" "$@"
