#!/usr/bin/env bash
# Trust-Main: Fire Module Build Script. Installs dependencies and compiles the fire impact report.
set -e
cd "$(dirname "${BASH_SOURCE[0]}")"

if [ -f "requirements.txt" ]; then
    python3 -m pip install -r requirements.txt --quiet
fi
python3 fire_compiler.py
