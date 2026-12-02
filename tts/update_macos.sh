#!/usr/bin/env bash
# Updates the speech/OCR packages to the latest versions, linked into the repo (tts/vendor).
set -euo pipefail
exec python3 "$(dirname "$0")/update.py" "$@"
