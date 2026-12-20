#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): the open gate with the real-rows sensor step (the first scaler makes 4336x2560): the read-only check, then R5, L16, L19, I19, S16, all in ONE USB session. Only after the default apply has worked.
# UNTESTED ON AN A7R V. WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock; so does a restart of the camera core. Whether the power switch alone does on the A7R V is not known.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V open gate apply real rows - kit $VERSION"
echo "==== A7R V open gate apply real rows, kit $VERSION: a7r5_apply.py apply --real-rows (d6073c00a612); check d6750d80 R5 de14e987 L16 e22dfe6c L19 21fad849 I19 54520a7e S16 7feb50ce ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply apply --real-rows "$@"
rc=$?
echo "(A7R V open gate apply real rows, kit $VERSION, finished)"
exit $rc
