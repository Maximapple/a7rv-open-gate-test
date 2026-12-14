#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): the open gate with the full-height sensor window and De-Squeeze Display: the read-only check, then R5, C16, L16, L19, I19, S16, O37, all in ONE USB session.
# Run on an A7R V 4.00: 3840x2560 with the whole 3:2 sensor, no band. De-Squeeze: MENU > Setup > Display Option > De-Squeeze Display; cover the eye sensor once after picking a ratio.
# WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V open gate full apply - kit $VERSION"
echo "==== A7R V open gate full apply, kit $VERSION: a7r5_apply.py apply --full-window --dsq (dd2168c6b751); check d6750d80 R5 de14e987 C16 74b33bf6 L16 e22dfe6c L19 21fad849 I19 54520a7e S16 7feb50ce O37 0d8d747f ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply apply --full-window --dsq "$@"
rc=$?
echo "(A7R V open gate full apply, kit $VERSION, finished)"
exit $rc
