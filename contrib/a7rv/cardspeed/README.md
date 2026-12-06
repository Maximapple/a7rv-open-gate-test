# Full Card-Speed Check Off (`cardspeed_off_a7r5_v1`, steps `K36` / `K37` / `K38`)

Status: **OFFLINE-EMULATED ONLY — not yet tested on physical ILCE-7RM5 (4.00).** Volatile RAM only.

## What It Does
Disables card-speed class enforcement (`Class 10`, `V30`, `V60`, `V90`, `VPG200`, `VPG400`) inside `libmpr.so` (`RateCheck::GetMediaTransferRateInh` at `0x105d54`, 604 bytes):
- `0x105e94`: `600200b9` (`str w0, [x19]`) -> `1f2003d5` (`nop`) — skips low-tier inhibit store (`0x800` / `0x1000`).
- `0x105f34`: `600200b9` (`str w0, [x19]`) -> `1f2003d5` (`nop`) — skips high-tier inhibit store (`0x2000` / `0x4000` / `0x8000`).
- **Safety:** Settings missing from Sony's rate tables still store `0x400` (`0x105dd8`, `0x105fa8`) and remain refused.
- **Disjoint from Wave 1 `cardspeed400_a7r5_v1`:** `K36`–`K38` guard the full 636-byte `0x105d34..0x105fb0` range and only touch `0x105e94` and `0x105f34`; if `cardspeed400` (`0x105f14` / `0x105f24`) is already applied, `K37` detects the mismatch in the guard and refuses with 0 writes.

## Usage
```bash
python windows/tools/camera_tests/CT6_memory_read_check/a7r5_apply.py cardspeed-check
python windows/tools/camera_tests/CT6_memory_read_check/a7r5_apply.py cardspeed
python windows/tools/camera_tests/CT6_memory_read_check/a7r5_apply.py cardspeed-putback
# Or combined with open gate:
python windows/tools/camera_tests/CT6_memory_read_check/a7r5_apply.py apply --cardspeed
```
Or use `macos/cardspeed_{check,apply,putback}.command`, `linux/cardspeed_{check,apply,putback}.sh`, or `windows/cardspeed_{check,apply,putback}.cmd`. A cold boot (10-second battery pull) returns `libmpr.so` to stock.

## Verification
- **OFFLINE-EMULATED ONLY — not yet tested on physical ILCE-7RM5 (4.00)** in `emulation_result_cardspeed.txt`:
  - `K36` (`READY` / `APPLIED` / `NOT READY`), `K37` (`DONE`, `NOTHING TO DO`, `pwrite64` rollback, 8 guard/env/`cardspeed400`-conflict refusals), `K38` (reverse-order restore), and end-to-end Unicorn ARM64 execution of `RateCheck::GetMediaTransferRateInh`.
