#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): put back ddxcopy_a7r5_v1 and ddxbase_a7r5_v1 (Z17/Y17/E17/D17).
VERSION="0.3"
printf '\033]0;%s\007' "A7R V ddxbase putback - kit $VERSION"
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply ddxbase-putback "$@"
rc=$?
echo "(A7R V ddxbase putback, kit $VERSION, finished)"
exit $rc
