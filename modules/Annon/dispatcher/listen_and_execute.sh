#!/usr/bin/env bash
# Executes one spoken command through the universal vocabulary. Called by listener.py with the command as $1.
set -e
ROOT="$( cd "$( dirname "${BASH_SOURCE[0]}" )/../../.." && pwd )"
[ -n "$1" ] || { echo "usage: $0 \"spoken command\"" >&2; exit 2; }
exec python3 "$ROOT/voice_universal.py" say "$@"
