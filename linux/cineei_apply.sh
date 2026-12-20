#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): Cine EI / Base ISO (BK37 bkclamp3_a7r5_v1 + CB37 ceiiso_a7r5_v1 + CE37 cineei2_a7r5_v1). OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
# BK37 hooks Backup_write at STUB+4 in RAM before CB37 unblocks ISO sensitivity lock and CE37 enables Cine EI / Cine EI Quick / Base ISO (800 / 2500); cold boot (battery out 10s) returns to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V Cine EI - kit $VERSION"
echo "==== A7R V Cine EI, kit $VERSION: a7r5_apply.py cineei (OFFLINE-EMULATED ONLY); BK37 ee15934e + CB37 b20e710e + CE37 50ef69ea ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply cineei "$@"
rc=$?
echo "(A7R V Cine EI, kit $VERSION, finished)"
exit $rc
