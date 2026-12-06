#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): disable temporal 3DNR (W16), spatial NR and LIM28 limiter (Z16) in cpapp-b.bin (< 0xbf0000).
# OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE.
# Writes TEMPORARY bytes into coprocessor memory. A cold boot (battery out for 10 seconds) returns it to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V NR Off All (+LIM28) - kit $VERSION"
echo "==== A7R V NR Off All (+LIM28), kit $VERSION: a7r5_apply.py nr-off --nr-off --lim28-off (W16, Z16) ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply nr-off --nr-off --lim28-off "$@"
rc=$?
echo "(A7R V NR Off All (+LIM28), kit $VERSION, finished)"
exit $rc
