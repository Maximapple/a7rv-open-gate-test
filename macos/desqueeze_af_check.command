#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): check (read-only) AF / Tracking box fix desqueeze_af_a7r5_v1 (Q49, f1b3dde0). Nothing is written.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V AF / Tracking box fix check - kit $VERSION"
echo "==== A7R V AF / Tracking box fix check, kit $VERSION: a7r5_apply.py desqueeze-af-check; Q49 f1b3dde0 ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply desqueeze-af-check "$@"
rc=$?
echo "(A7R V AF / Tracking box fix check, kit $VERSION, finished)"
exit $rc
