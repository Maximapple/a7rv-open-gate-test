# RAM-Only Live Exposure Waveform V2 (`waveform2_a7rv_v1`) — Sony ILCE-7RM5 4.00

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**
> **Scope:** Strictly 100% RAM-only. Zero flash writes, zero `/setting`, zero `Backup.bin`, zero UXC edits.
> **CP execution:** `wfm2_cp_ram.bin` (`2,864 B`) is linked directly into `cpapp-b.bin`'s `.text` RX (`XN=0`) pure-zero tail at `0x00BEF3C0..0x00BEFEF0` (64-byte aligned window `0x00BEF3C0..0x00BEFF00`, 28 B clear after `hdmi32_pro`'s trailing guard `0x00BEF3A4`, 64 B clear before `ddxbase`'s leading guard `0x00BEFF30`). **No `wfm2_cp_mmu_stub` and no `XN=1 -> XN=0` MMU unlock is required or written.**

## Source Attribution
- Ported from `hearts-ace/sony-a7r5-custom-firmware` (`firmware/r5/waveform/`) and adapted to the RAM-only architecture of `waveform2_a7iv_v1`.
- Flash-only pieces (UXC string banks, `appFw.so` `PH[28..29]` rebuild, `.rela.dyn` menu swaps, `ASP2`, `DCAL`, `LensWB`, cold-boot loader) are completely excluded.

## Disjoint Zero Caves (0 Overlap Verified on This Branch)
| Side | Region | Size | Stock Zero / Literal Refs |
|---|---|---|---|
| CP code (`.text` RX, `XN=0`) | `0x00BEF3C0..0x00BEFF30` (used `0x00BEF3C0..0x00BEFEF0`) | 2,928 B free (2,864 B used) | 0 nonzero, 0 literal refs |
| CP RW state | `0x00126000..0x00127000` | 4,096 B | 0 nonzero, 0 literal refs |
| AP `PH[0]` relays | `0x0500FBC0..0x0500FC10` | 80 B | Inside 1,097 B pure-zero RX tail (`0x0500FBB7..0x05010000`) |

Disjoint from `hdmi32` (`0x00BEF1F0..0x00BEF240` incl. guards), `hdmi32_pro` (`0x00BEF290..0x00BEF3A4` incl. guards), `ddxbase` (`0x00BEFF30..0x00BF0000`), `desqueeze_af_a7r5` (`0x0012852C..0x00128618`, `0x00129924..0x00129A0A`), `ibisroll`, `lensaf`, `cineei` (`0x050BCE30`), `shutterangle3`, `aspect-markers` (`0x05010048`/`0x05020048`), `nrmenu` (`0x05056428`/`0x05066428`), `lcdfill` (`0x00C8B7E0`), and upstream `hearts-ace` aux veneers (`0x00BEF1E0..0x00BEF220`).

> **Unmerged sibling note:** Disjoint from `maximapple.hdmi32` / `hdmi32_pro` (incl. guards and 64-byte DMA cache lines). Unmerged branch `origin/feat/wave3-video-a7rv` also puts `desqueeze_af` up to `0x00BEF638`, which would still need relocation if that branch is merged.

## A7R V 4.00 Key Difference vs A7 IV 6.02
- On A7R V 4.00, `lcd_disp` (`0x02146210`) is the **5-column** table (`x1 == 30`) and `evf_disp` (`0x02156E64`) is the **8-column** table (`w1 == 5`) — reversed relative to A7 IV 6.02.
- `opd_publish` (`0x002EE810`) uses `r5` (controller) and `r4` (displaced byte) with `current_completed` at `ctrl + 0x1C8`.

## Build & Verify
```bash
A7RV_CPAPP_B=/path/to/cpapp-b.bin A7RV_APPFW_SO=/path/to/appFw.so A7RV_SENCORE_SO=/path/to/libsencore.so \
  python3 contrib/a7rv/waveform2_ram/build_waveform2_ram_a7rv.py
A7RV_CPAPP_B=/path/to/cpapp-b.bin A7RV_APPFW_SO=/path/to/appFw.so \
  python3 contrib/a7rv/waveform2_ram/emu_waveform2_ram_a7rv.py
A7RV_CPAPP_B=/path/to/cpapp-b.bin A7RV_APPFW_SO=/path/to/appFw.so \
  pytest -q tests/test_waveform2_ram_a7rv.py
```

## Honest Hardware Caveats
- `libJit_a7rv_wfm2_{apply,putback}.so` has **not** yet been loaded over USB on a physical ILCE-7RM5; CP `.text` RX tail execution at `0x00BEF3C0`, `mmap(PROT_RWX)` + `/proc/self/mem` relay patching, and `dc cvau`/`ic ivau` cache maintenance are offline-emulated only.
- On the CP side, `libJit` writes bytes via `sen_dma_transfer`; verify live CP instruction-cache coherence on first hardware test run.
- No UI menu entry exists in RAM-only mode (control via volatile RAM words `enable_waveform` and `enable_level_hist` in `wfm2_ap_env`).
