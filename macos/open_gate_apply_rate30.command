#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): the open gate with 29.97p as well as 23.98p and 25p: the read-only check, then L5, L16, M19, J19, S16, all in ONE USB session.
# UNTESTED ON AN A7R V. WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock; so does a restart of the camera core. Whether the power switch alone does on the A7R V is not known.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V open gate apply rate30 - kit $VERSION"
echo "==== A7R V open gate apply rate30, kit $VERSION: a7r5_apply.py apply --rate30 (d6073c00a612); check d6750d80 L5 d21a90b0 L16 e22dfe6c M19 fa7a8376 J19 e29f47e6 S16 7feb50ce ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply apply --rate30 "$@"
rc=$?
echo "(A7R V open gate apply rate30, kit $VERSION, finished)"
exit $rc
