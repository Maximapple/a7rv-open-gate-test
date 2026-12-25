#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): put every step back to stock: S17, J20, M20, L17, L6 (steps that find stock say NOTHING TO DO; J20 and M20 put back whichever encoder steps were applied).
# UNTESTED ON AN A7R V. WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock; so does a restart of the camera core. Whether the power switch alone does on the A7R V is not known.
VERSION="0.4"
printf '\033]0;%s\007' "A7R V open gate putback - kit $VERSION"
echo "==== A7R V open gate putback, kit $VERSION: a7r5_apply.py putback (42885d9cbc4b); S17 447c7cb9 J20 0d081f79 M20 9b1be301 L17 0ba305d0 L6 eb1ba6cc ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply putback "$@"
rc=$?
echo "(A7R V open gate putback, kit $VERSION, finished)"
exit $rc
