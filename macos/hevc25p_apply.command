#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): XAVC S 4K 4:2:2 10-bit records HEVC (XAVC HS) instead of AVC (H37, hevc25p_a7r5_v1).
# For a camera set to PAL, where Sony's XAVC HS 4K is 50p only: XAVC S 4K 25p 4:2:2 then records HEVC 25p. On an open gate: 3840x2560.
# Ran on an A7R V 4.00 set to PAL (2026-12-09); emulated 23/23 first. The same change works on an FX2 set to PAL.
# Writes TEMPORARY bytes into the camera's main-processor memory (one step). A cold boot (battery out for 10 seconds) returns it to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V HEVC 25p - kit $VERSION"
echo "==== A7R V HEVC 25p, kit $VERSION: a7r5_apply.py hevc25p (d6073c00a612); H37 a5b620f3 ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply hevc25p "$@"
rc=$?
echo "(A7R V HEVC 25p, kit $VERSION, finished)"
exit $rc
