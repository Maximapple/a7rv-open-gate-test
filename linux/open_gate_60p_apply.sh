#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): the open gate at 4K 59.94p with the whole sensor (og60, hs422, on open_gate_full with xmlmeta and codeclevel): the read-only check, then R5, C16, m5, L16, L19, o19, h19, I19, S16, O37, K19, Q19, all in ONE USB session.
# Ran on an A7R V 4.00 (2026-12-16 / 17, NTSC): 3840x2560 XAVC HS 4K 4:2:2 10-bit 59.94p 200M, a 6 min 20 s take, no restart. A 3x3 read scaled 1.21x up: softer than the 24p open gate. 50p (PAL) not tested.
# BEFORE: in Movie set XAVC HS 4K, 59.94p, 4:2:2 10-bit, full frame, SteadyShot Off, Proxy Off; then the dial on Still, a cold boot, and this. Afterwards set Movie and change no setting there.
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds; the power switch alone is not enough) returns it to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V open gate 60p apply - kit $VERSION"
echo "==== A7R V open gate 60p apply, kit $VERSION: a7r5_apply.py apply --full-window --dsq --xmlmeta --codeclevel --og60 --hs422 (d6073c00a612); check d6750d80 R5 de14e987 C16 74b33bf6 m5 459eb1b8 L16 e22dfe6c L19 21fad849 o19 a2d0f2db h19 561a4479 I19 54520a7e S16 7feb50ce O37 0d8d747f K19 56f85b02 Q19 c4f22bd5 ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply apply --full-window --dsq --xmlmeta --codeclevel --og60 --hs422 "$@"
rc=$?
echo "(A7R V open gate 60p apply, kit $VERSION, finished)"
exit $rc
