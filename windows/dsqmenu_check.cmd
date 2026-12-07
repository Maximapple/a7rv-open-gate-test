@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V De-Squeeze Menu Check (dsqmenu) - kit %VERSION%
rem A7R V (firmware 4.00): read-only check D36 for De-Squeeze Display native menu (dsqmenu_a7r5_v1).
rem OFFLINE-EMULATED ONLY — NOT YET TESTED ON PHYSICAL HARDWARE. Checks sites, guards, labels, ptrs, RB-trees and block; writes nothing.
cd /d "%~dp0"
echo ==== A7R V De-Squeeze Menu Check, kit %VERSION%: a7r5_apply.py dsqmenu-check (D36 a1632c62) ====
echo A7R V open gate test kit %VERSION% - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" dsqmenu-check %*
echo.
echo (A7R V De-Squeeze Menu Check, kit %VERSION%, finished)
pause
