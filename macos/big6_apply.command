#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): Sony's HOME function on the movie custom keys, so a key opens the Big 6 Home Screen (G37, big6_a7r5_v1).
# Then MENU > Setup > Custom Key (movie), any key (C3 as well: this kit has no C-key routine) > HOME.
# Built and emulated (30/30 on the A7R V's own firmware); NOT RUN ON AN A7R V yet. The same three bytes work on an A7 IV (confirmed in full).
# Writes TEMPORARY bytes into the camera's main-processor memory (one step). A cold boot (battery out for 10 seconds) returns it to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V Big 6 Home Screen - kit $VERSION"
echo "==== A7R V Big 6 Home Screen, kit $VERSION: a7r5_apply.py --big6-only (95c2e4a77f4f); G37 147e44be ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply --big6-only "$@"
rc=$?
echo "(A7R V Big 6 Home Screen, kit $VERSION, finished)"
exit $rc
