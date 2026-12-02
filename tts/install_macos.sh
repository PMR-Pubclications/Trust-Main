#!/usr/bin/env bash
# Installs OCR and extra voices for Annon-Voice on macOS (the built-in `say` is the default speech engine).
set -euo pipefail
command -v brew >/dev/null || { echo "Install Homebrew first: https://brew.sh" >&2; exit 1; }
brew install espeak-ng tesseract portaudio
python3 -m pip install --user -r "$(dirname "$0")/requirements.txt"
