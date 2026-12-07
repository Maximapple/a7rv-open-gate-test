#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): 9-ratio De-Squeeze Display native menu (D36 + D37, dsqmenu_a7r5_v1, leaf 1085 + borrowed Angle rows).
# OFFLINE-EMULATED ONLY — NOT YET TESTED ON PHYSICAL HARDWARE. 100% volatile RAM-only; a cold boot (battery out 10s) returns to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V De-Squeeze Menu Apply (dsqmenu) - kit $VERSION"
echo "==== A7R V De-Squeeze Menu Apply, kit $VERSION: a7r5_apply.py dsqmenu (D36+D37 a1632c62) ===="
echo "A7R V open gate test kit $VERSION - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply dsqmenu "$@"
rc=$?
echo "(A7R V De-Squeeze Menu Apply, kit $VERSION, finished)"
exit $rc
