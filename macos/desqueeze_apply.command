#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): De-Squeeze Display on the stock (16:9) gate (A37, dsqmenu_v7_a7r5_v3): MENU > Setup > Display Option > De-Squeeze Display, nine ratios.
# Cover the eye sensor once after picking a ratio: the rear screen then shows the picture unsqueezed (display only). With the open gate use open_gate_full_apply.
# Run on an A7R V 4.00. WRITES into the camera's memory (one step). A cold boot (battery out for 10 seconds) returns it to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V De-Squeeze - kit $VERSION"
echo "==== A7R V De-Squeeze, kit $VERSION: a7r5_apply.py dsq (d6073c00a612); A37 e2d5ff4d ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply dsq "$@"
rc=$?
echo "(A7R V De-Squeeze, kit $VERSION, finished)"
exit $rc
