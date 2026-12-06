#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): put back clean 3:2 HDMI hdmi32_a7r5_v1 (h45, c696c32a).
VERSION="0.3"
printf '\033]0;%s\007' "A7R V HDMI 3:2 putback - kit $VERSION"
echo "==== A7R V HDMI 3:2 putback, kit $VERSION: a7r5_apply.py hdmi32-putback; h45 c696c32a ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply hdmi32-putback "$@"
rc=$?
echo "(A7R V HDMI 3:2 putback, kit $VERSION, finished)"
exit $rc
