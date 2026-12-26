#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): ddxbase_a7r5_v1 + ddxcopy_a7r5_v1 (D16/E16/Y16/Z16) — open-gate BASE defect-map redirect + shifter.
# OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V ddxbase (offline-emulated) - kit $VERSION"
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply ddxbase "$@"
rc=$?
echo "(A7R V ddxbase, kit $VERSION, finished)"
exit $rc
