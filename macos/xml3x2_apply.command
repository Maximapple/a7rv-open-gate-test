#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): xml3x2_a7r5_v1 (X19) — scoped 3:2 NRT XML sidecar + Long-GOP AVC level fix.
# OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V xml3x2 (offline-emulated) - kit $VERSION"
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply xml3x2 "$@"
rc=$?
echo "(A7R V xml3x2, kit $VERSION, finished)"
exit $rc
