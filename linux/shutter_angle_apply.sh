#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): Shutter Angle mode (SA37, shutterangle3_a7r5_v1). OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# Active in Movie/S&Q S, M, Flex Manual Tv; C1 toggles ON/OFF. Volatile RAM-only state; cold boot (battery out 10s) returns to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V Shutter Angle - kit $VERSION"
echo "==== A7R V Shutter Angle, kit $VERSION: a7r5_apply.py shutter (OFFLINE-EMULATED ONLY); SA37 ac4bc091 ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply shutter "$@"
rc=$?
echo "(A7R V Shutter Angle, kit $VERSION, finished)"
exit $rc
