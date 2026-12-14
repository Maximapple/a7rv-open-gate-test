@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
rem A7R V (firmware 4.00): Put back Native 17^3 User 3D-LUT (UA38+LC38).
rem OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== A7R V Put Back Native 17^3 User 3D-LUT (OFFLINE-EMULATED ONLY) ====
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" --user-3dlut-putback %*
pause
