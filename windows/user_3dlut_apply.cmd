@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
rem A7R V (firmware 4.00): Native 17^3 User 3D-LUT (PPLUT1-4 + Display LUT + User1-16 .cube;
rem 100% volatile RAM-only LC37+UA37). OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
rem WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock.
cd /d "%~dp0"
echo ==== A7R V Native 17^3 User 3D-LUT (OFFLINE-EMULATED ONLY) ====
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" --user-3dlut-only %*
pause
