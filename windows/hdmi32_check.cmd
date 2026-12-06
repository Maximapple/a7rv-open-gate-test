@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V HDMI 3:2 check - kit %VERSION%
rem A7R V (firmware 4.00): check (read-only) clean 3:2 HDMI hdmi32_a7r5_v1 (h43, 295dc1bd). Nothing is written.
cd /d "%~dp0"
echo ==== A7R V HDMI 3:2 check, kit %VERSION%: a7r5_apply.py hdmi32-check; h43 295dc1bd ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" hdmi32-check %*
echo.
echo (A7R V HDMI 3:2 check, kit %VERSION%, finished)
pause
