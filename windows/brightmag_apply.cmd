@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V Bright Monitoring Focus Magnifier - kit %VERSION%
rem A7R V (firmware 4.00): unlock Focus Magnifier during Bright Monitoring (F37, brightmag_a7r5_v1).
rem OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE.
rem Writes TEMPORARY bytes into appFw.so in main-processor memory (one step). A cold boot (battery out for 10 seconds) returns it to stock.
cd /d "%~dp0"
echo ==== A7R V Bright Monitoring Focus Magnifier, kit %VERSION%: a7r5_apply.py brightmag; F37 646d8e3f ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" brightmag %*
echo.
echo (A7R V Bright Monitoring Focus Magnifier, kit %VERSION%, finished)
pause
