#!/bin/bash
# Sony A7R V (firmware 4.00): unlock 16:9 Aspect Marker (val=15, 16/16 options; Variable Shutter already stock).
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# 100% volatile RAM-only appFw.so patch (zero flash, NAND, Backup.bin, or sdboot-loader writes).
echo "==== A7R V Aspect Markers Apply (16 options, RAM-only) ===="
echo "OFFLINE-EMULATED ONLY — not yet tested on physical hardware."
cd "$(dirname "$0")" || exit 1
exec "$PWD/run.sh" apply aspect-markers "$@"
