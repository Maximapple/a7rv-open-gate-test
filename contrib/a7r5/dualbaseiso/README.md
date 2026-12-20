# ILCE-7RM5 4.00 One-Button Dual Base ISO Toggle (`dualbaseiso_a7r5_v1`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware. ILCE-7RM5 `4.00` only.**

Volatile RAM-only patch for Sony ILCE-7RM5 firmware `4.00` (`appFw.so`, SHA-256 `41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7`). No flash, NAND, `Backup.bin`, or bootloader files are modified; a 10-second battery pull (cold boot) or putback (`q38`) restores stock behavior bit-for-bit.

## Behavior

- **Active mode**: Movie mode (`*appfw_system_mode() == 3`) when Cine EI is **not** active (`*get_log_shooting() not in (2, 3)`).
- **Triggers**:
  - Physical **Trash / Delete** button (`0x02030000` ON / OFF / REPEAT), or
  - Any Custom Key remapped to **Switch Base ISO** (`EVENT_FUNC_CUSTOM_BASE_ISO_SELECT_ON` `0x021A005C` / `_OFF` `0x021A005D`).
- **Toggle rule**: Reads current Movie/shared ISO property (`get_is_separate_movie_iso() ? *get_movie_iso_prop() : *get_iso_prop()`). If at Low Base ISO (`800`, enum `0x0E`), switches to High Base ISO (`2500`, enum `0x13`); otherwise switches to `800` (`0x0E`). Swallows trigger events with `KEY_NONE` (`0x20000001`).
  - **Base ISO provenance**: S-Log3 dual base ISO 800/2500 (0x0E/0x13). Matches cineei2_a7r5 (ISO_800_ENUM=0x0E, ISO_2500_ENUM=0x13) and Sony ILCE-7RM5 S-Log3 base ISO spec.
- **Pass-through**: Stills (`mode == 2`), Playback (`mode == 4`), and active Cine EI (`log_shooting in (2, 3)`) pass straight through untouched.
- **Zero-NVRAM guarantee**:
  - Skips `write_backup_shadow` (`0x01C6CE28` at `0x0262F930` and `0x0262F978`) while `state.in_toggle == 1`.
  - Chains into `Backup_write@PLT` at `0x016DB048` (`add x16, x16, #0xe78` -> `PLT+12`) to return `0` without writing `BKID_ISO` (`0x02CF032D`) or `BKID_MOVIE_ISO` (`0x02CF138C`) once toggled (`state.active == 1`).
- **Disjoint cave / RW state / PLT chain**:
  - RX cave: `0x016CF010..0x016CF810` (dead `.rela.dyn` `R_AARCH64_RELATIVE` `0x101` 0-addend records).
  - RW state: `0x08E82A00..0x08E82A40` (64 B inside `PT_LOAD[1]` zero-BSS).
  - Sibling chain: PLT+8 (`0x016db048`), non-overlapping write from camid (`PLT+0`), cine-ei (`PLT+4`, `0x016db044`), and aspect-markers (`TH=0x035b8898`); cave disjoint from camid (`0x016b4010`), cine-ei (`0x016bc020`), aspect-markers (`0x016c5008`).
  - **Strict LIFO ordering with `bkclamp3` (`cineei`):** `bkclamp3` carries a read-only `kind=0` guard over `0x016db048..0x016db050` (expecting stock bytes), whereas `dualbaseiso` does not guard `0x016db044`. Apply **`cineei` (`bkclamp3`) first, then `dualbaseiso` (`q37`)**; put back **`dualbaseiso` (`q38`) first, then `cineei-putback` (`bkclamp3`)**.
- **Pinned steps**: `libJit_a7r5_q36.so` (check), `libJit_a7r5_q37.so` (apply), `libJit_a7r5_q38.so` (putback).

## Verify

```sh
A7RV_APPFW=/path/to/appFw.so pytest tests/test_dualbaseiso_a7r5.py -q
A7RV_APPFW=/path/to/appFw.so python3 contrib/a7r5/dualbaseiso/build_dualbaseiso.py
```
