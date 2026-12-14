@echo off
title A7R V Aspect Markers Apply
rem Sony A7R V (firmware 4.00): unlock 16:9 Aspect Marker (val=15, 16/16 options; Variable Shutter already stock).
rem OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== A7R V Aspect Markers Apply (16 options, RAM-only) ====
echo OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" aspect-markers %*
echo.
pause
