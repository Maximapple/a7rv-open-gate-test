#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): Read-only check of Video NR native menu + Custom Key + 2560p PB (NR36, nrmenu_a7r5_v1).
# OFFLINE-EMULATED ONLY — not yet tested on physical hardware. Nothing is written.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V Video NR Menu Check - kit $VERSION"
echo "==== A7R V Video NR Menu Check, kit $VERSION: a7r5_apply.py nrmenu-check (f93af54725cc); NR36 f8a88ce6 ===="
echo "OFFLINE-EMULATED ONLY — not yet tested on physical hardware."
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply nrmenu-check "$@"
rc=$?
echo "(A7R V Video NR Menu Check, kit $VERSION, finished)"
exit $rc
