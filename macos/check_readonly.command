#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# A7R V (firmware 4.00): read-only check of the open-gate sites and the panel types. Verdict READY / NOT READY.
# READ-ONLY: nothing in the camera's memory or settings is changed. Extra options are passed on, e.g.  --dry-run  --selftest
VERSION="0.4"
printf '\033]0;%s\007' "A7R V open gate check readonly - kit $VERSION"
echo "==== A7R V open gate check readonly, kit $VERSION: a7r5_run.py check; check d6750d80 ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
case " $* " in
  *" --dry-run "*|*" --selftest "*) "$PWD/run.sh" run check "$@"; rc=$?; echo "(A7R V open gate check readonly, kit $VERSION, finished)"; exit $rc ;;
esac
read -r -p "Firmware version shown in the camera's menu (Setup, Version), e.g. 4.00: " FWV
echo "The results go to windows/camera_private (newest folder). Zip that folder and send it back."
"$PWD/run.sh" run check --go --firmware-shown "$FWV" "$@"
rc=$?
echo "(A7R V open gate check readonly, kit $VERSION, finished)"
exit $rc
