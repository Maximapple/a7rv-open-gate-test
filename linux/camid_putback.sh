#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): Put back Camera ID + Reel# (CI38 camid_a7r5_v1 then CK38 camid_bkclamp_a7r5_v1).
VERSION="0.3"
printf '\033]0;%s\007' "A7R V Cam ID + Reel# Putback - kit $VERSION"
echo "==== A7R V Cam ID + Reel# Putback, kit $VERSION: a7r5_apply.py camid-putback; CI38 9975829c + CK38 80a0670f ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply camid-putback "$@"
rc=$?
echo "(A7R V Cam ID + Reel# Putback, kit $VERSION, finished)"
exit $rc
