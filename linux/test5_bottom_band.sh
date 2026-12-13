#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): TEST 5 (after test0; cold boot, SteadyShot OFF): the full-height sensor step with the stock-size picture taken from the BOTTOM of the frame. In MOVIE compare with stock (tripod) at the BOTTOM edge: A) a normal 16:9 picture framed about 9% LOWER, no band, no restart, or B) a purple/black band at the bottom and/or a restart? Then one read-only session.
# UNTESTED ON AN A7R V. WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock; so does a restart of the camera core. Whether the power switch alone does on the A7R V is not known.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V open gate test5 bottom band - kit $VERSION"
echo "==== A7R V open gate test5 bottom band, kit $VERSION: a7r5_apply.py test5 --movie-check (95c2e4a77f4f); check d6750d80 T5 a728d389 ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply test5 --movie-check "$@"
rc=$?
echo "(A7R V open gate test5 bottom band, kit $VERSION, finished)"
exit $rc
