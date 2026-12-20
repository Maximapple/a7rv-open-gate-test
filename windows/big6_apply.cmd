@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V Big 6 Home Screen - kit %VERSION%
rem A7R V (firmware 4.00): Sony's HOME function on the movie custom keys, so a key opens the Big 6 Home Screen (G37, big6_a7r5_v1).
rem Then MENU > Setup > Custom Key (movie), any key (C3 as well: this kit has no C-key routine) > HOME.
rem Built and emulated (30/30 on the A7R V's own firmware); NOT RUN ON AN A7R V yet. The same three bytes work on an A7 IV (confirmed in full).
rem Writes TEMPORARY bytes into the camera's main-processor memory (one step). A cold boot (battery out for 10 seconds) returns it to stock.
cd /d "%~dp0"
echo ==== A7R V Big 6 Home Screen, kit %VERSION%: a7r5_apply.py --big6-only (d6073c00a612); G37 147e44be ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" --big6-only %*
echo.
echo (A7R V Big 6 Home Screen, kit %VERSION%, finished)
pause
