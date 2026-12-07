#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): put back De-Squeeze Display native menu (D38, dsqmenu_a7r5_v1).
# Restores appFw.so leaf 1085, option rows, pointers and GROUP_CONTAINER RB-trees. A cold boot also returns to stock.
VERSION="0.3"
printf '\033]0;%s\007' "A7R V De-Squeeze Menu Putback (dsqmenu) - kit $VERSION"
echo "==== A7R V De-Squeeze Menu Putback, kit $VERSION: a7r5_apply.py dsqmenu-putback (D38 a1632c62) ===="
echo "A7R V open gate test kit $VERSION - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
"$PWD/run.sh" apply dsqmenu-putback "$@"
rc=$?
echo "(A7R V De-Squeeze Menu Putback, kit $VERSION, finished)"
exit $rc
