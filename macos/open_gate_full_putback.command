#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): put back open_gate_full_apply: O38, S17, J20, M20, L17, C17, R6, all in ONE USB session.
# A cold boot (battery out for 10 seconds) does the same.
VERSION="0.4"
printf '\033]0;%s\007' "A7R V open gate full put back - kit $VERSION"
echo "==== A7R V open gate full put back, kit $VERSION: a7r5_apply.py putback --full-window --dsq (42885d9cbc4b); O38 0e3100a1 S17 447c7cb9 J20 0d081f79 M20 9b1be301 L17 0ba305d0 C17 beb98619 R6 465bfdfa ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply putback --full-window --dsq "$@"
rc=$?
echo "(A7R V open gate full put back, kit $VERSION, finished)"
exit $rc
