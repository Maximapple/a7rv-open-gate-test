#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): apply clean 3:2 HDMI hdmi32_a7r5_v1 (h44, 2a090f94; OFFLINE-EMULATED ONLY). Volatile RAM only.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V HDMI 3:2 apply - kit $VERSION"
echo "==== A7R V HDMI 3:2 apply, kit $VERSION: a7r5_apply.py hdmi32; h44 2a090f94 ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply hdmi32 "$@"
rc=$?
echo "(A7R V HDMI 3:2 apply, kit $VERSION, finished)"
exit $rc
