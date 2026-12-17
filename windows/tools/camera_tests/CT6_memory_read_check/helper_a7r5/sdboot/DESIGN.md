<!-- SPDX-License-Identifier: GPL-3.0-only -->
<!-- Based on Arcane Lantern's FX30 sdboot (https://github.com/ArcaneLantern). -->
# ILCE-7RM5 (A7R V, 4.00) Start-up Loader Design (`a7r5boot_v1`)

> **STATUS: OFFLINE-EMULATED ONLY — NOT YET RUN ON RAM-ONLY OR PHYSICAL HARDWARE (REQUIRES §5.6 RAM-ONLY RUN + §5.7 EXPLICIT OWNER GO-AHEAD).**

This design implements the ILCE-7RM5 firmware 4.00 (`31180_08.2025103103`) start-up loader (`helper_a7r5/sdboot`) constrained strictly by `AGENTS.md` §§1–6.

## 1. Architecture and Allowed Operations (`AGENTS.md` §1 & §2)

1. **`a7r5boot_hook.so`** (`/etc/a7r5boot/a7r5boot_hook.so`, loaded via `/etc/ld.so.preload`):
   - Freestanding AArch64 shared object with zero `DT_NEEDED` and zero undefined symbols.
   - Reads `/sys/kernel/debug/suspend_stats` (`0` on cold boot or unreadable, `>= 1` on suspend-resume).
   - Atomically claims `/tmp_wbshd/a7r5boot.g<n>` via `openat(..., O_WRONLY | O_CREAT | O_EXCL, 0600)`. All non-winning programs return at once.
   - The winning process double-forks, closes descriptors `0..1023`, opens `/dev/null` on `0/1/2`, calls `setsid()`, verifies every file in `/etc/a7r5boot` against the compiled-in SHA-256 manifest (`a7r5boot_manifest.h`), and execs `/etc/a7r5boot/a7r5boot_helper`.
   - Does **not** interpret `off`, counters, or the SD card (Rule E).

2. **`a7r5boot_helper`** (`/etc/a7r5boot/a7r5boot_helper`):
   - Freestanding **static** AArch64 ELF (`-static`, no `PT_INTERP`, no `PT_DYNAMIC`), so `/etc/ld.so.preload` is never loaded into it.
   - Guarded by atomic `O_CREAT | O_EXCL` on `/tmp_wbshd/a7r5boot.lock.<n>`. A second helper in the same boot triggers Rule C/D self-removal immediately before any step.
   - All permanent writes are strictly limited to:
     - Creating and deleting empty (0-byte) counter files `/etc/a7r5boot/nosd`, `/etc/a7r5boot/try1`, `/etc/a7r5boot/try2`.
     - Self-removal: `unlink("/etc/ld.so.preload")` **first** (with `fsync` of `/etc`), then deleting `/etc/a7r5boot/*` and `rmdir("/etc/a7r5boot")`.
   - All runtime logs, lock files, staged files, and step results go to `/tmp_wbshd/` (RAM disk).
   - Memory writes occur exclusively through pinned step libraries (`libJit_a7r5_*.so`) via `LD_PRELOAD` on `/bin/busybox true`, with `a7r5boot_cp.so` (`soname libsencore.so`) providing coprocessor transfers for steps that require `libsencore.so`.
   - `av-cam.bin` is mapped read-write through cached `/dev/mem` (`O_RDWR`, never `O_SYNC`), verified against `NR_pread64`.

## 2. Self-Removal and Counter Rules (`AGENTS.md` §3)

- **Counters are 0-byte empty files** (`/etc/a7r5boot/nosd`, `/etc/a7r5boot/try1`, `/etc/a7r5boot/try2`) created with `O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW` and verified with `lstat` (`S_IFREG`, `st_size == 0`) + `open(..., O_RDWR | O_NOFOLLOW)` + 0-byte `read`.
- **Rule C (every doubt ends in removal):** before any SD wait or step runs, `ctr_dir_healthy()` and `ctr_check()` inspect `/etc/a7r5boot` and `nosd`, `try1`, and `try2`. Any non-empty file, symlink, directory, unreadable/unwritable counter, unexpected counter name (e.g. `try3`), or `try2` without `try1` triggers immediate `self_remove()`.
- **Rule B (two crashes in a row):** checked before Rule A / SD access. Notes `try1` / `try2` before step 1; clears ONLY after `im.elf` stays alive with the same single PID for 60 s (`12 * 5 s`) after the last step. Finding both `try1` and `try2` triggers immediate `self_remove()` with zero steps.
- **Rule A (two cold boots in a row with no SD card):** first no-card cold boot creates empty `/etc/a7r5boot/nosd` and runs stock; second consecutive no-card cold boot removes the loader. Any cold boot with card present in either slot (with or without a settings file) clears `nosd` and runs stock.

## 3. Dual-Slot SD Card as Data Only (`AGENTS.md` §4)

- `a7r5boot_helper` never mounts any block device. It opens dual-slot nodes in order (`/dev/mmcb1`, `/dev/mmcba`, `/dev/mmcb`, `/dev/mmcc1`, `/dev/mmcca`, `/dev/mmcc`) with `O_RDONLY | O_NOFOLLOW` and parses MBR partitions plus FAT16, FAT32, or exFAT directory entries for `A7R5BOOT/SETTINGS.TXT` or `A7R5BOOT.TXT`.
- File size is capped at 256 bytes (`SD_FILE_CAP`), trimmed of ASCII whitespace, and matched strictly against the compiled-in `a7r5boot_plans[]` allowlist (`a7r5boot_plans.h`).
- Unrecognized, empty, missing, or oversized settings files behave identically to an absent file: no plan is applied and the loader stays installed.

## 4. Install / Reinstall / Uninstall Ordering (`SD40` & `SD41`)

- **`SD40` (`MODE_INSTALL`)**: refuses cold boots (`suspend_stats=0`) and foreign `/etc/ld.so.preload` lines. On install or reinstall, unlinks `/etc/ld.so.preload` (+ `.new`) and `fsync`s `/etc` **first**, clears any stale `nosd`/`try1`/`try2`, copies and SHA-256 verifies all payload files and `a7r5boot_hook.so`, `fsync`s `/etc/a7r5boot`, and atomically writes `/etc/ld.so.preload` **last** with `fsync` of `/etc`.
- **`SD41` (`MODE_UNINSTALL`)**: unlinks `/etc/ld.so.preload` (+ `.new`) and `fsync`s `/etc` **first**, then deletes `/etc/a7r5boot/*`, `/tmp_wbshd/a7r5boot/*`, and runtime marks.

## 5. Offline Verification Gates (`AGENTS.md` §5.1–§5.5)

All offline gates run inside `emu/emu_a7r5boot.py`, `emu/emu_a7r5cp_diff.py`, and `emu/emu_a7r5read_out.py` using Unicorn AArch64 and the real ILCE-7RM5 4.00 `/lib/ld-2.25.so`, `libc-2.25.so`, `/bin/busybox`, `startBTCore.sh`, `libosal_uipc.so`, `av-cam.bin`, `cpapp-b.bin`, and `libmpr.so`:

- **§5.1**: Exact SHA-256 verification of all 17 payload files and 32 kit steps (`SD1`–`SD17`, `SD30`, `SD40`–`SD42`, `SD50`–`SD60`), staging, `SD40` refusals/install/reinstall ordering, `SD42`, `SD58`/`SD59`, `SD41`, tampered payload rejection, truncated-hook hazard, all warm-boot plans (`ogfull`, `ogfullnometa`, `ogfullnoscreen`, `ogfullrate30`, `og2560`, `og2560nometa`, `og2560rate30`, `ogrealrows`, `check`) across both card slots, `LD_DEBUG=files` shadowing, multi-lib encoder put-back (`X67` + `X63`) on `fail_cache`, firmware/multi-`im.elf` refusals, and `SD30` RAM-only execution.
- **§5.2**: Storm test (`startBTCore.sh` + `/usr/bin/btproperty.elf` + shell pipelines + external binaries under `/etc/ld.so.preload` -> strictly 1 `a7r5boot_helper` exec, baseline output preserved).
- **§5.3**: Broken-claim test (`BROKEN_CLAIM` hook -> Rule C/D detects second helper, unlinks `/etc/ld.so.preload` first, deletes `/etc/a7r5boot/`, 0 coprocessor writes).
- **§5.4**: Power-on sequences for Rules A (both card slots), B, and C, card without file, unrecognized/oversized settings files, warm card-out put-back, PID-change/crash x2 self-removal, and damaged/unreadable/readonly/unwritable/unexpected counters.
- **§5.5**: Full syscall trace audit of all traced operations verifying zero operations outside `AGENTS.md` §1 (including non-`O_SYNC` `av-cam.bin` writes + `NR_pread64` verification).

**Next required gates before any flash install:** §5.6 (RAM-only run on real ILCE-7RM5 4.00 via `SD1`–`SD17`, plan `SD50`–`SD57`/`SD60`, `SD30`) and §5.7 (explicit owner approval).
