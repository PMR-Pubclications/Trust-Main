#!/usr/bin/env sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python3 -m pytest "$SCRIPT_DIR/test/test_librarian_suite.py" -v
