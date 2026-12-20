@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V Shutter Angle - kit %VERSION%
rem A7R V (firmware 4.00): Shutter Angle mode (SA37, shutterangle3_a7r5_v1). OFFLINE-EMULATED ONLY -- not yet tested on physical hardware.
rem Active in Movie/S&Q S, M, Flex Manual Tv; C1 toggles ON/OFF. Volatile RAM-only state; cold boot (battery out 10s) returns to stock.
cd /d "%~dp0"
echo ==== A7R V Shutter Angle, kit %VERSION%: a7r5_apply.py shutter (OFFLINE-EMULATED ONLY); SA37 ac4bc091 ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" shutter %*
echo.
echo (A7R V Shutter Angle, kit %VERSION%, finished)
pause
