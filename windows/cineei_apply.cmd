@echo off
rem SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
set "VERSION=0.3"
title A7R V Cine EI - kit %VERSION%
rem A7R V (firmware 4.00): Cine EI / Base ISO (BK37 bkclamp3_a7r5_v1 + CB37 ceiiso_a7r5_v1 + CE37 cineei2_a7r5_v1). OFFLINE-EMULATED ONLY -- not yet tested on physical hardware.
rem BK37 hooks Backup_write at STUB+4 in RAM before CB37 unblocks ISO sensitivity lock and CE37 enables Cine EI / Cine EI Quick / Base ISO (800 / 2500); cold boot (battery out 10s) returns to stock.
cd /d "%~dp0"
echo ==== A7R V Cine EI, kit %VERSION%: a7r5_apply.py cineei (OFFLINE-EMULATED ONLY); BK37 ee15934e + CB37 b20e710e + CE37 50ef69ea ====
echo A7R V open gate test kit %VERSION% (build 66325139acca2235db994f40a9a5ba96) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern
echo GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk.
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing: run setup.cmd first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -I -B "tools\camera_tests\CT6_memory_read_check\a7r5_apply.py" cineei %*
echo.
echo (A7R V Cine EI, kit %VERSION%, finished)
pause
