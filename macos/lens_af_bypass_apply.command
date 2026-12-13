#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): Erlla Method 05 non-Sony lens AF filter bypass (LA16, lens_af_bypass_a7r5_v1).
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# Writes TEMPORARY bytes into coprocessor RAM (1 word, 0 B cave). A cold boot (battery out for 10 seconds) returns it to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V Lens AF bypass - kit $VERSION"
echo "==== A7R V Lens AF bypass, kit $VERSION: a7r5_apply.py --lens-af-bypass-only; LA16 cf7006f4 (OFFLINE-EMULATED ONLY) ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply --lens-af-bypass-only "$@"
rc=$?
echo "(A7R V Lens AF bypass, kit $VERSION, finished)"
exit $rc
