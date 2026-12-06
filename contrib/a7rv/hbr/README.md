# Higher Bitrates (`hbr_a7r5_v1` / `og_highbitrate_a7r5_v1`, steps `H19` / `H20`)

Status: **OFFLINE-EMULATED ONLY — not yet tested on physical ILCE-7RM5 (4.00).** Volatile RAM only.
Ported from the hardware-proven ZV-E1 `og_highbitrate_zv_v1` design (ZV-E1 PR `#38`: `140M -> 299.5 Mbps` actual video bitrate, 0 decode errors).

## What It Does
RAM-only, data-only step (**160 `av-cam.bin` data sites, 0 code sites**, 43 `av-cam.bin` guards + 1 `libmpr.so` ELF guard) that raises the bitrate and codec level of all **40 4K Long-GOP movie profiles** (XAVC HS 4K and XAVC S 4K at **23.98p**, **25p**, and **29.97p**) on the Sony A7R V (`ILCE-7RM5`, firmware `4.00`):
- **16 high-tier profiles** (`qc` 21, 24, 26 — stock `97M` / `140M` / `200M`): raised to **300.0 Mbps** (`339.97M max`, `340.0M buf`), Level 6.1 (AVC `0x3d`, HEVC `0xb7`).
- **24 mid/low-tier profiles** (`qc` 32, 33, 34, 36, 39, 41 — stock `33M`–`70M`): raised to **200.0 Mbps** (AVC `200M max / 200M buf` Level 6.0 `0x3c`; HEVC `204M max / 204M buf` Level 6.0 `0xb4`).

## Compatibility & Stacking
- Works standalone on stock firmware **or** stacked on top of `3840x2560` open gate (`L19` / `N19` / `I19` / `M19` / `J19`) — **0 overlapping sites**.
- **Guards `width == 3840`** (`+0x04`, 2 B) on profile key 3 (`0x3a56e4`), cleanly refusing with 0 writes if another mod changes profile width.
- Use a fast SD card (V60 / V90) for sustained ~300 Mbps writes.

## Usage
```bash
python windows/tools/camera_tests/CT6_memory_read_check/a7r5_apply.py hbr
python windows/tools/camera_tests/CT6_memory_read_check/a7r5_apply.py hbr-putback
# Or combined with 3840x2560 open gate:
python windows/tools/camera_tests/CT6_memory_read_check/a7r5_apply.py apply --hbr
```
Or use `macos/hbr_{apply,putback}.command`, `linux/hbr_{apply,putback}.sh`, or `windows/hbr_{apply,putback}.cmd`. A cold boot (10-second battery pull) also returns all sites to stock.

## Verification
- **OFFLINE-EMULATED ONLY — not yet tested on physical ILCE-7RM5 (4.00)** in `emulation_result_hbr.txt` (reproducible with `A7RV_FW_DIR=/path/to/0700_part_image/dev python -I -B contrib/a7rv/hbr/build_hbr.py --verify-only`):
  - **A1:** All 40 4K Long-GOP profiles verified against ILCE-7RM5 4.00 `av-cam.bin`, 0 overlaps with `ogfile2560_hs_s_a7r5_v1/v2/v3` (`N19`/`L19`/`M19`) or `ogfilesi2560_a7r5_v1/v2` (`I19`/`J19`).
  - **B1–B3:** Compiled `libJit_a7r5_H19.so` / `libJit_a7r5_H20.so` apply (160 sites, 0 `libmpr.so` writes), re-apply no-op, bit-exact putback on stock, `L19+I19`, and `M19+J19` memory, `width=5760` conflict refusal + all `204/204` guard/site 1-bit flips refused (`0` writes), and `pread64` pass-1 refusal + post-write readback mismatch rollback (`apply` & `putback`).
