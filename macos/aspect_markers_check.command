#!/bin/bash
# Sony A7R V (firmware 4.00): read-only check for 16:9 Aspect Marker (AS36) and Backup_write clamp (AB36).
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
echo "==== A7R V Aspect Markers Check (read-only) ===="
echo "OFFLINE-EMULATED ONLY — not yet tested on physical hardware."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply aspect-markers-check "$@"
