@echo off
title A7R V Aspect Markers Putback
rem Sony A7R V (firmware 4.00): put Aspect Markers (AS38) and Backup_write clamp (AB38) back to stock in RAM.
rem OFFLINE-EMULATED ONLY - not yet tested on physical hardware.
cd /d "%~dp0"
echo ==== A7R V Aspect Markers Putback ====
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" aspect-markers-putback %*
echo.
pause
