#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): Read-only check for Cine EI / Base ISO (BK36 bkclamp3_a7r5_v1 + CB36 ceiiso_a7r5_v1 + CE36 cineei2_a7r5_v1). OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V Cine EI Check - kit $VERSION"
echo "==== A7R V Cine EI Check, kit $VERSION: a7r5_apply.py cineei-check (read-only); BK36 ee15934e + CB36 b20e710e + CE36 50ef69ea ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply cineei-check "$@"
rc=$?
echo "(A7R V Cine EI Check, kit $VERSION, finished)"
exit $rc
