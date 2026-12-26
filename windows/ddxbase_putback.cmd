@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V ddxbase putback - kit %VERSION%
rem A7R V (firmware 4.00): put back ddxcopy_a7r5_v1 and ddxbase_a7r5_v1 (Z17/Y17/E17/D17).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" ddxbase-putback %*
echo.
echo (A7R V ddxbase putback, kit %VERSION%, finished)
pause
