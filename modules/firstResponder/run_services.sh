#!/usr/bin/env bash
# Starts the firstResponder daemon and the EMS, fire and police services (each independent).
set -e
MODULES="$( cd "$( dirname "${BASH_SOURCE[0]}" )/.." && pwd )"

python3 "$MODULES/firstResponder/src/first_responder_daemon.py" &
sleep 1
for svc in ems/ems_service.py fire/fire_service.py police/police_service.py; do
    (cd "$MODULES/$(dirname "$svc")" && python3 "$(basename "$svc")") &
done
wait
