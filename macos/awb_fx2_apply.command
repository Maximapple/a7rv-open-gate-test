#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): FX2-style AWB Priority tuning (AW16, awb_fx2_a7r5_v1).
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# Writes TEMPORARY bytes into coprocessor RAM (3 words, 0 B cave). A cold boot (battery out for 10 seconds) returns it to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V AWB FX2 - kit $VERSION"
echo "==== A7R V AWB FX2, kit $VERSION: a7r5_apply.py --awb-only; AW16 f381250e (OFFLINE-EMULATED ONLY) ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply --awb-only "$@"
rc=$?
echo "(A7R V AWB FX2, kit $VERSION, finished)"
exit $rc
