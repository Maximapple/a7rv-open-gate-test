@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V ddxbase (offline-emulated) - kit %VERSION%
rem A7R V (firmware 4.00): ddxbase_a7r5_v1 + ddxcopy_a7r5_v1 (D16/E16/Y16/Z16) - open-gate BASE defect-map redirect + shifter.
rem OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" ddxbase %*
echo.
echo (A7R V ddxbase, kit %VERSION%, finished)
pause
