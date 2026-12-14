#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): apply RED Log3G10 + RWG (LG16 + RW16).
# OFFLINE-EMULATED ONLY -- not yet tested on physical hardware. WRITES into the camera's volatile memory (Gamma LUTs: 100% volatile RAM; Table A: 0x02a4000d in coprocessor RAM, run putback to restore).
VERSION="0.3"
printf '\033]0;%s\007' "A7R V red-curves - kit $VERSION"
echo "==== A7R V red-curves, kit $VERSION: a7r5_apply.py red-curves (4c49a51e5bfb); LG16 b039a691; RW16 3d8e11c7 ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply red-curves "$@"
rc=$?
echo "(A7R V red-curves, kit $VERSION, finished)"
exit $rc
