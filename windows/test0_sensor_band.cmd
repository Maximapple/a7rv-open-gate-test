@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V open gate test0 sensor band - kit %VERSION%
rem A7R V (firmware 4.00): TEST 0 (run this FIRST, from a cold boot, SteadyShot OFF): only the sensor's window registers at full height, everything else stock. EXPECTED in Movie: a normal 16:9 picture framed about 9% HIGHER than stock (more above, less below). The same framing as stock: the sensor keeps its 16:9 band. Then one read-only session.
rem UNTESTED ON AN A7R V. WRITES into the camera's memory (not firmware, not settings). A cold boot (battery out for 10 seconds) returns it to stock; so does a restart of the camera core. Whether the power switch alone does on the A7R V is not known.
cd /d "%~dp0"
echo ==== A7R V open gate test0 sensor band, kit %VERSION%: a7r5_apply.py test0 --movie-check (dd2168c6b751); check d6750d80 B5 2f4dd5a2 ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" test0 --movie-check %*
echo.
echo (A7R V open gate test0 sensor band, kit %VERSION%, finished)
pause
