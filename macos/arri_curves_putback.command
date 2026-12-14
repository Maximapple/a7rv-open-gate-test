#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): put back stock S-Gamut3.Cine + S-Log3 (AW17 + LC17).
# OFFLINE-EMULATED ONLY -- not yet tested on physical hardware. WRITES into the camera's volatile memory (Gamma LUTs: 100% volatile RAM; Table A: 0x02a4000d in coprocessor RAM, run putback to restore).
VERSION="0.3"
printf '\033]0;%s\007' "A7R V arri-curves-putback - kit $VERSION"
echo "==== A7R V arri-curves-putback, kit $VERSION: a7r5_apply.py arri-curves-putback (4c49a51e5bfb); AW17 3661de14; LC17 57164c33 ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply arri-curves-putback "$@"
rc=$?
echo "(A7R V arri-curves-putback, kit $VERSION, finished)"
exit $rc
