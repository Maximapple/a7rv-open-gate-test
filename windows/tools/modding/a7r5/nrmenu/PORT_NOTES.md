# nrmenu_a7r5_v1 Port Notes (ILCE-7RM5 / A7R V 4.00)

> **Status:** OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

## Summary

`nrmenu_a7r5_v1` ports the v2 async/cache-safe Video NR native menu + Custom Key item + 2560p playback classifier patches (`NR36` check / `NR37` apply / `NR38` putback) to the Sony ILCE-7RM5 (A7R V) firmware `4.00`.

- **Architecture (v2 async):**
  - `nr_cond()` returns `1` (wired at `[leaf + 0x74]` = `0x585d4c0`, verified in `appFw.so` `MenuUtility::vt(256)` -> `vt(351)`).
  - `nr_avail()` and `nr_get()` perform zero DMA, DMM, or `/dev/mem` calls (returning `!shooting()` and cached `d->active` / `d->staged`).
  - `nr_commit()` uses `appFw.so` `_Z9dmm_allocjPj`, `_Z8dmm_freej`, and `sen_dma_transfer` via `dlsym` to read/write only the verified 64-byte coprocessor NR cache line `0x01f39f00` (`cpapp-b.bin`).
  - `sysmode()` null-guards the pointer returned by `APPFW_SYSTEM_MODE` (`0x28a3c28`).
  - `label_make()` installs runtime labels (`Stock NR`, `NR Off`, `NR+LIM Off`, `3DNR Off`, `Spatial Off`) via `libObj.so` `ResourceManager` into row text + help slots (`0x3f83f88..0x3f84190`).

## Firmware 4.00 Anchors & SHA-256 Pins

- `appFw.so`: `41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7` (`RW_DELTA = 0x10000`)
  - `APPFW_DLSYM = 0x16dac90`, `APPFW_SYSTEM_MODE = 0x28a3c28`
  - Video NR leaf `0x43f` (1087) @ `0x585d44c`, group/mid `1068` @ `0x3fb4780`, rows `0xcce..0xcd2` @ `0x3f83f80` (`+0x64` `col16`), per-row inhibit relocs @ `0x5066428..0x5066448`
  - Custom Key Tab 0 Shooting group `0x3efe6a8` (`gid=0x34`, count `13 -> 14` @ `0x3efe6b0`), free slot 13 @ `0x3eff520`, `col16` @ `0x3eff604` (`kt in {8, 9, 0xd, 0xe, 0xf, 0x13}`)
  - Donor `mid 121` (`col16=0`) events `0x21600db` / `0x21600dc` remapped in `0x75460a0` (`121 -> 1068`)
  - 2560p playback classifiers: `0x2493c24..0x2493c30`, `0x2dbf978`, `0x2dbf980`
- `libObj.so`: `0d0be8f1e48b3c74330f9afab698ac352b3c2a922f7231ffc836591529a9fdf9`
  - `sys_getInstance = 0x170acc`, `mktext = 0x12005c`, `impl = 0x2d2160`
- `cpapp-b.bin`: `3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8`
  - `LINE_NRV = 0x01f39f00` word `+2` (`0x01f39f08`, byte `+2` = `0x00010000` -> `CamNrv` `0x37e7a8`)
  - `LINE_NRS = 0x01f39f00` word `+0` (`0x01f39f00`, byte `+1` = `0x00000100` -> `CamNrOnOff` `0x37436e`, byte `+3` = `0x01000000` -> `S_LIM28_ONOFF`)
  - Adjacent untouched words `+1` (`0x01f39f04`) and `+3` (`0x01f39f0c`) guarded `== 0`.

## Emulation & Test Coverage

- `CamNrv` (`0x37e5a8`) and `CamNrs` (`0x374264`) verified in Thumb-2 Unicorn against real `cpapp-b.bin` for all 5 states.
- `MenuUtility::vt(256, kt, 0x3eff520)` -> `vt(351)` -> `nr_cond` verified in AArch64 Unicorn against real `appFw.so` for stills (`0x8, 0x9, 0xd`) and movie (`0xe, 0xf, 0x13`) key types.
- `2560p` playback classifiers (`0x2493c24`, `0x2493c30`, `0x2dbf964`) verified in AArch64 Unicorn before and after patching.
- `libJit_a7r5_NR{36,37,38}.so` verified in AArch64 Unicorn `_emu_a7rv` PB process model (READY -> DONE -> APPLIED -> idempotent -> putback -> READY, guard refusal, rollback).
