#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): THE OPEN GATE (after test0 and test5; cold boot, SteadyShot OFF): the read-only check, then L5, L16, L19, I19, S16, all in ONE USB session. True 3840x2560 XAVC HS / S / S-I 4K at 23.98p (25p PAL), the rear screen at 3:2. 29.97p is NOT set up (see open_gate_apply_rate30). 8K cannot record while it is applied.
# UNTESTED ON AN A7R V. WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock; so does a restart of the camera core. Whether the power switch alone does on the A7R V is not known.
VERSION="0.4"
printf '\033]0;%s\007' "A7R V open gate apply - kit $VERSION"
echo "==== A7R V open gate apply, kit $VERSION: a7r5_apply.py apply (42885d9cbc4b); check d6750d80 L5 d21a90b0 L16 e22dfe6c L19 21fad849 I19 54520a7e S16 7feb50ce ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply apply "$@"
rc=$?
echo "(A7R V open gate apply, kit $VERSION, finished)"
exit $rc
