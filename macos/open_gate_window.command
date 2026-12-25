#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# The desktop window of this kit: the launchers' applies with buttons and boxes (desktop/README.md). Run setup.command first.
# Needs a Python with Tk 8.6 (python.org's installer has it).
VERSION="0.4"
printf '\033]0;%s\007' "A7R V window - kit $VERSION"
echo "==== A7R V window, kit $VERSION ===="
echo "A7R V open gate test kit $VERSION (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern"
echo "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."
cd "$(dirname "$0")" || exit 1
PY="$PWD/.venv/bin/python"
close() { echo; read -r -p "Press Return to close. "; exit "$1"; }
if [ ! -x "$PY" ]; then
  echo "Python environment missing: run setup.command first."
  close 1
fi
if ! "$PY" -I -c 'import tkinter' 2>/dev/null; then
  echo "This Python has no tkinter. Install Python from python.org, delete macos/.venv and run setup.command again."
  close 1
fi
"$PY" -I -B "$PWD/../desktop/open_gate_window.py"
