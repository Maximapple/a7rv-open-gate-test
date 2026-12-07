#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): read-only check D36 for De-Squeeze Display native menu (dsqmenu_a7r5_v1).
# OFFLINE-EMULATED ONLY — NOT YET TESTED ON PHYSICAL HARDWARE. Checks sites, guards, labels, ptrs, RB-trees and block; writes nothing.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V De-Squeeze Menu Check (dsqmenu) - kit $VERSION"
echo "==== A7R V De-Squeeze Menu Check, kit $VERSION: a7r5_apply.py dsqmenu-check (D36 a1632c62) ===="
echo "A7R V open gate test kit $VERSION - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply dsqmenu-check "$@"
rc=$?
echo "(A7R V De-Squeeze Menu Check, kit $VERSION, finished)"
exit $rc
