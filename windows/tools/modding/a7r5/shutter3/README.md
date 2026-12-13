# shutterangle3_a7r5_v1 — Sony ILCE-7RM5 (A7R V) Firmware 4.00

**Status:** `OFFLINE-EMULATED ONLY — not yet tested on physical hardware.`

RAM-only cinema shutter angle implementation for Sony A7R V 4.00 (`appFw.so` SHA-256 `41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7`), ported from the hardware-verified A7 IV 6.02 `shutterangle3` implementation with all Step 2/3a/3b fixes baked in:

1. **Pre-remap key interception (`0x01EC7580` -> `0x017FB9A4`):** intercepts physical `C1` (`0x02150000`) / `_OFF` / `_REPEAT` *before* custom-key remap (`0x017FB9A4`), clearing both `buf_key` (`[x29,#0x1f8]`) and `out_key` (`[x29,#0x80]`) to `KEY_NONE` (`0x20000001`) when active in Movie/S&Q Manual/Tv, while passing Stills and non-C1 keys straight through.
2. **Dial/button wrap handling (`0x02775248`):** omits any `cbnz w2` bypass (A7R V dial/button wrap callers `0x01b7027c`, `0x01b76080`, `0x02325cf8`, `0x02326f60` pass `w2=1`), while keeping all 3 internal LR bypass checks (`0x01C9DB30`, `0x01B66908`, `0x01B669C8`).
3. **Exact A7R V `.uxc` raw `"${v1}"` format IDs:** `0x0200A0C2` (OSD View/LV1/LV2/LV3) and `0x0200A0B3` (FooterTouch), never `0x0200A252` (`"${v1}.${v2}"`), paired with `OSD_HALIGN_CENTER` (`0x02066026`) and dual-plane `MpWidget` (`[x0,#0x208] == 5`) suppression.
4. **Lock-free mode gating (`0x028C0AE8` / `0x028CCDB0`):** active in `15` (Movie S), `16` (Movie M), `20` (S&Q S), `21` (S&Q M), `27` (Movie Flex when `0x028CCDB0 == 2`), `28` (S&Q Flex when `0x028CCDB0 == 2`).
5. **FPS & sync coverage:** Movie File Formats `ff=5..12` (`0x028AAD10` + `0x028AAD60` stride `0x28`) and S&Q rates `0..15` (`0x028ABF58`), hooked across UI setters (`0x0260A1E4`, `0x0260A690`, `0x026CB000`) and property sync handlers (`0x02C9D4DC`, `0x02C95A60..0x02C95D90`).
6. **Volatile RAM-only state (`0x08E83800..0x08E83900`):** zero flash/NVRAM (`Backup_write`) writes; a cold boot returns the camera to stock.

## Cinema Pro A7R V Disjoint Reservation Table

Checked against `origin/master`, `origin/pr9` (`H36..38`, `K19..20`, `Q19..20`), and all `fork/feat/*` branches (through `fork/feat/wave5-a7rv` base `5000`):

| Part | Design(s) | Prefix / Levels | RX Cave (`appFw.so` dead `.rela.dyn`) | RW `.bss` State |
|---|---|---|---|---|
| Part 1 (this commit) | `shutterangle3_a7r5_v1` | `SA` (`SA36..38`, `5136..5138`) | `0x016B0020..0x016B2020` | `0x08E83800..0x08E83900` |
| Part 2 (reserved) | `camid` + `camid_bkclamp` | `CI` (`5236..5238`), `CK` (`5336..5338`) | `0x016B4010..0x016B8010` | `0x08E83A00..0x08E83B00` |
| Part 3 (reserved) | `cineei2` + `ceiiso` + `bkclamp3` | `CE` (`5436..5438`), `CB` (`5536..5538`), `BK` (`5636..5638`) | `0x016BC020..0x016C2020` | `0x08E83C00..0x08E83D00` |

## Rebuild & Emulate

```bash
A7RV_FW=/path/to/0700_part_image/dev python windows/tools/modding/a7r5/shutter3/build_shutter3_a7r5.py
```
