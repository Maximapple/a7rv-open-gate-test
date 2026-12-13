#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): Read-only check for Camera ID + Reel# (CK36 camid_bkclamp_a7r5_v1 + CI36 camid_a7r5_v1). OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V Cam ID + Reel# Check - kit $VERSION"
echo "==== A7R V Cam ID + Reel# Check, kit $VERSION: a7r5_apply.py camid-check (read-only); CK36 80a0670f + CI36 9975829c ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply camid-check "$@"
rc=$?
echo "(A7R V Cam ID + Reel# Check, kit $VERSION, finished)"
exit $rc
