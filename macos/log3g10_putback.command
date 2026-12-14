#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): put back stock S-Log3 gamma LUTs (LG17).
# OFFLINE-EMULATED ONLY -- not yet tested on physical hardware. WRITES into the camera's volatile memory (Gamma LUTs: 100% volatile RAM; Table A: 0x02a4000d in coprocessor RAM, run putback to restore).
VERSION="0.3"
printf '\033]0;%s\007' "A7R V log3g10-putback - kit $VERSION"
echo "==== A7R V log3g10-putback, kit $VERSION: a7r5_apply.py log3g10-putback (4c49a51e5bfb); LG17 dc040287 ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply log3g10-putback "$@"
rc=$?
echo "(A7R V log3g10-putback, kit $VERSION, finished)"
exit $rc
