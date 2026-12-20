@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V open gate 60p put back - kit %VERSION%
rem A7R V (firmware 4.00): put back open_gate_60p_apply: Q20, K20, O38, S17, J20, h20, o20, M20, L17, m6, C17, R6, all in ONE USB session.
rem A cold boot (battery out for 10 seconds; the power switch alone is not enough) does the same.
cd /d "%~dp0"
echo ==== A7R V open gate 60p put back, kit %VERSION%: a7r5_apply.py putback --full-window --dsq --xmlmeta --codeclevel --og60 --hs422 (d6073c00a612); Q20 acede564 K20 dceb1813 O38 0e3100a1 S17 447c7cb9 J20 0d081f79 h20 d93953b9 o20 5e7843ce M20 9b1be301 L17 0ba305d0 m6 6debd7ed C17 beb98619 R6 465bfdfa ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" putback --full-window --dsq --xmlmeta --codeclevel --og60 --hs422 %*
echo.
echo (A7R V open gate 60p put back, kit %VERSION%, finished)
pause
