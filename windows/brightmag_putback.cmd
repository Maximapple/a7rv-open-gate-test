@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V Bright Monitoring Focus Magnifier put back - kit %VERSION%
rem A7R V (firmware 4.00): put back brightmag_a7r5_v1 (F38) - restore stock Bright Monitoring focus-magnifier exclusion.
cd /d "%~dp0"
echo ==== A7R V Bright Monitoring Focus Magnifier put back, kit %VERSION%: a7r5_apply.py brightmag-putback; F38 7599e25e ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" brightmag-putback %*
echo.
echo (A7R V Bright Monitoring Focus Magnifier put back, kit %VERSION%, finished)
pause
