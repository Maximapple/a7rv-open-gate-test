@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V open gate putback - kit %VERSION%
rem A7R V (firmware 4.00): put every step back to stock: S17, J20, M20, L17, L6 (steps that find stock say NOTHING TO DO; J20 and M20 put back whichever encoder steps were applied).
rem UNTESTED ON AN A7R V. WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock; so does a restart of the camera core. Whether the power switch alone does on the A7R V is not known.
cd /d "%~dp0"
echo ==== A7R V open gate putback, kit %VERSION%: a7r5_apply.py putback (c86811f05824); S17 447c7cb9 J20 0d081f79 M20 9b1be301 L17 0ba305d0 L6 eb1ba6cc ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" putback %*
echo.
echo (A7R V open gate putback, kit %VERSION%, finished)
pause
