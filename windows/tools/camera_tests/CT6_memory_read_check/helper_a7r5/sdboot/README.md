<!-- SPDX-License-Identifier: GPL-3.0-only -->
<!-- Based on Arcane Lantern's FX30 sdboot (https://github.com/ArcaneLantern). -->
# helper_a7r5/sdboot: ILCE-7RM5 (A7R V, firmware 4.00) start-up loader, build `a7r5boot_v1`

> **STATUS: OFFLINE-EMULATED ONLY — NOT YET RUN ON RAM-ONLY OR PHYSICAL HARDWARE (REQUIRES §5.6 RAM-ONLY RUN + §5.7 EXPLICIT OWNER GO-AHEAD).**
>
> Do **not** install onto any camera's flash (`/etc/a7r5boot`, `/etc/ld.so.preload`) until §5.6 (RAM-only run from `/tmp_wbshd/a7r5boot` via `SD1..SD17`, plan `SD50..SD57`/`SD60`, `SD30`) has run on a real ILCE-7RM5 4.00 and the owner gives explicit approval (§5.7) for that install.

## What is in this directory

| File | Role |
|---|---|
| `a7r5boot_hook.c` / `a7r5boot_hook.so` | Preload hook named in `/etc/ld.so.preload`. Freestanding AArch64 shared object (zero `DT_NEEDED`, zero imports). Reads `/sys/kernel/debug/suspend_stats`, atomically claims `/tmp_wbshd/a7r5boot.g<n>` via `O_CREAT \| O_EXCL`, double-forks, closes inherited fds, verifies every payload file in `/etc/a7r5boot` against its compiled-in SHA-256 manifest, and execs `a7r5boot_helper`. |
| `a7r5boot_helper.c` / `a7r5boot_helper` | Freestanding static AArch64 ELF (no `PT_INTERP`, no `PT_DYNAMIC`, so `/etc/ld.so.preload` is never loaded into it). Enforces `AGENTS.md` Rules A, B, C, D, and E before any step runs; reads `A7R5BOOT/SETTINGS.TXT` or `A7R5BOOT.TXT` directly from dual-slot block nodes (`/dev/mmcb1`, `/dev/mmcba`, `/dev/mmcb`, `/dev/mmcc1`, `/dev/mmcca`, `/dev/mmcc`, `O_RDONLY`, no `mount`); runs pinned step libraries; monitors `im.elf` for 60 s after the last step before clearing Rule B's attempt counter. |
| `a7r5boot_cp.c` / `a7r5boot_cp.so` | Coprocessor IPC shim (`soname libsencore.so`) providing `_Z9dmm_allocjPj`, `_Z8dmm_freej`, and `sen_dma_transfer` via A7R V 4.00 `libosal_uipc.so` queues (`0x0061003c`, `0x928a0770`) and `/dev/pcidma` ioctl `0x40185001`. |
| `a7r5boot_mp_gen.c` | Generated from `helper/readcheck.c` with `MP_EDITS`: levels 18–20 (`X60`, `X62`–`X68`) operating on `im.elf` via `/proc/<pid>/maps` and `/proc/<pid>/mem`, using `O_RDWR` without `O_SYNC` plus `pread64` kernel-view verification for `av-cam.bin`. |
| `a7r5boot_read_out_gen.c` | Generated from `helper_a7r5/a7r5read.c` with `OUT_EDITS`: `X61` read-only check reading `im.elf` maps and memory. |
| `a7r5boot_put.c` | Kit staging step (`SD1`–`SD17`): writes payload chunks to `/tmp_wbshd/a7r5boot/<name>.part`, reads back, compares, and renames atomically. RAM only. |
| `a7r5boot_ctl.c` | Kit control steps: `SD30` (RAM-only run now), `SD40` (flash install, preload removed first & written last), `SD41` (flash uninstall, unlinks `/etc/ld.so.preload` first), `SD42` (read-only status), `SD50`–`SD57` & `SD60` (RAM plan selection), `SD58` / `SD59` (create/remove `/etc/a7r5boot/off`). |
| `a7r5boot_sys.h`, `a7r5boot_out.h` | Freestanding AArch64 Linux syscall wrappers, SHA-256 implementation, and kit result framing. |
| `a7r5boot_manifest.h`, `a7r5boot_hookfile.h`, `a7r5boot_plans.h`, `a7r5boot_pins.json` | Build-generated manifest, hook record, compiled-in plan allowlist, and SHA-256 pins. |
| `libJit_a7r5_{L5,R5,C16,L16,S16}.so` | Copied byte-for-byte from `helper_a7r5/` and verified against `a7r5_run.py` pinned SHA-256s. |
| `libJit_a7r5_X60..X68.so`, `libJit_a7r5_SD1..SD60.so` | Built outside-`im.elf` step libraries and loader management steps. |
| `build_a7r5boot.py`, `update_runner.py`, `pins_for_runner.py` | Build script, `a7r5_run.py` pin updater, and pin/manifest verifier. |
| `emu/prepare_emu.py`, `emu/emu_a7r5boot.py`, `emu/emu_a7r5cp_diff.py`, `emu/emu_a7r5read_out.py` | Offline Unicorn AArch64 full-stack emulation harness covering `AGENTS.md` §5.1–§5.5. |
| `emu/RESULT_emu_a7r5boot.txt` | Recorded output of `emu_a7r5boot.py --save-result` (`OFFLINE-EMULATED ONLY`). |

## Plans

All boot-time plans come strictly from `A7R5BOOT/SETTINGS.TXT` or `A7R5BOOT.TXT` (max 256 bytes, matched against the compiled-in allowlist in `a7r5boot_plans.h`; unrecognized or oversized files behave as absent):

- `check`: `X61` (read-only)
- `ogfull`: `R5 C16 L16 X62 X66 S16` (put-back: `X67 X63`) — matches `a7r5_apply.py --full-window`
- `ogfullnometa`: `R5 C16 L16 X65 X66 S16` (put-back: `X67 X63`) — matches `a7r5_apply.py --full-window --no-meta`
- `ogfullnoscreen`: `R5 C16 L16 X62 X66` (put-back: `X67 X63`) — matches `a7r5_apply.py --full-window --no-screen`
- `ogfullrate30`: `R5 C16 L16 X64 X68 S16` (put-back: `X67 X63`) — matches `a7r5_apply.py --full-window --rate30`
- `og2560`: `L5 L16 X62 X66 S16` (put-back: `X67 X63`) — matches `a7r5_apply.py`
- `og2560nometa`: `L5 L16 X65 X66 S16` (put-back: `X67 X63`) — matches `a7r5_apply.py --no-meta`
- `og2560rate30`: `L5 L16 X64 X68 S16` (put-back: `X67 X63`) — matches `a7r5_apply.py --rate30`
- `ogrealrows`: `R5 L16 X62 X66 S16` (put-back: `X67 X63`) — matches `a7r5_apply.py --real-rows`

## Offline Build and Verification

Point `A7R5_DEV` (or `A7RV_DEV`) at the unpacked ILCE-7RM5 4.00 firmware `0700_part_image/dev` tree:

```sh
A7R5_DEV=/path/to/0700_part_image/dev python3 -B build_a7r5boot.py
python3 -B pins_for_runner.py --check
A7R5_DEV=/path/to/0700_part_image/dev python3 -B emu/prepare_emu.py
A7R5_DEV=/path/to/0700_part_image/dev python3 -B emu/emu_a7r5boot.py --save-result
A7R5_DEV=/path/to/0700_part_image/dev python3 -B emu/emu_a7r5cp_diff.py
A7R5_DEV=/path/to/0700_part_image/dev python3 -B emu/emu_a7r5read_out.py
```

Again: **OFFLINE-EMULATED ONLY — NOT YET RUN ON RAM-ONLY OR PHYSICAL HARDWARE (REQUIRES §5.6 RAM-ONLY RUN + §5.7 EXPLICIT OWNER GO-AHEAD).**
