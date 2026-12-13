@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V Lens AF bypass put back - kit %VERSION%
rem A7R V (firmware 4.00): Put back Erlla Method 05 non-Sony lens AF filter bypass (LA17, lens_af_bypass_a7r5_v1).
rem OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== A7R V Lens AF bypass put back, kit %VERSION%: a7r5_apply.py --lens-af-bypass-putback; LA17 21fcbe53 (OFFLINE-EMULATED ONLY) ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" --lens-af-bypass-putback %*
echo.
echo (A7R V Lens AF bypass put back, kit %VERSION%, finished)
pause
