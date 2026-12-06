@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V cardspeed400 - kit %VERSION%
rem A7R V (firmware 4.00): tiered V30/V60 safe card-speed cap (<= 400 Mbps allowed; >= 500M stay blocked) (c37, cardspeed400_a7r5_v1).
rem OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE.
rem Writes TEMPORARY bytes into libmpr.so in main-processor memory (one step). A cold boot (battery out for 10 seconds) returns it to stock.
cd /d "%~dp0"
echo ==== A7R V cardspeed400, kit %VERSION%: a7r5_apply.py --cardspeed400-only; c37 a9dbb8d4 ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" --cardspeed400-only %*
echo.
echo (A7R V cardspeed400, kit %VERSION%, finished)
pause
