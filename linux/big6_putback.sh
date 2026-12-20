#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): put back the Big 6 Home Screen step (G38, big6_a7r5_v1): HOME leaves the movie custom-key lists.
# Set the key back to another function first. A cold boot (battery out for 10 seconds) does the same.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V Big 6 put back - kit $VERSION"
echo "==== A7R V Big 6 put back, kit $VERSION: a7r5_apply.py --big6-putback (d6073c00a612); G38 a2d9445b ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply --big6-putback "$@"
rc=$?
echo "(A7R V Big 6 put back, kit $VERSION, finished)"
exit $rc
