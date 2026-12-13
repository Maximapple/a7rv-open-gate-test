# Cine EI / Cine EI Quick / Dual Base ISO (`cineei2_a7r5_v1` + `ceiiso_a7r5_v1` + `bkclamp3_a7r5_v1`) — ILCE-7RM5 (A7R V) 4.00

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

This Cinema Pro Part 3 feature unlocks Sony's `Log Shooting` (`Cine EI Quick` / `Cine EI`) and `Base ISO` (`800` / `2500`, `Switch EI`) on the ILCE-7RM5 (`appFw.so` SHA-256 `41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7`), entirely volatile in RAM with zero persistent flash/NVRAM/Backup writes.

## Components (Disjoint Part 3 Reservations)

| Design | Levels | Prefix / Base | Purpose |
|---|---|---|---|
| `bkclamp3_a7r5_v1` | `BK36`, `BK37`, `BK38` | `BK` (`5600`) | Intercepts `Backup_write` at `STUB+4` (`0x016DB044`, chaining cleanly after `CK37` at `STUB+0` `0x016DB040`) via `.rela.dyn` RX cave `0x016BC200..0x016BC440` and RW `.bss` slots `0x08E83C80` / `0x08E83C90`, clamping all 11 Cine EI / Base ISO BKIDs back to stock defaults in a scratch copy before flash commit without mutating live camera RAM |
| `ceiiso_a7r5_v1` | `CB36`, `CB37`, `CB38` | `CB` (`5500`) | Clears HAITA rule `0x053CA630` (`0x3dc -> 0x5c6`) `slot[1]` (`0x05AE9598 := 0`, stock `lo + 0x050BCE30`) to unblock Cine EI ISO sensitivity lock |
| `cineei2_a7r5_v1` | `CE36`, `CE37`, `CE38` | `CE` (`5400`) | RX cave `0x016BC020..0x016BC110` with `bk4_clamp_1` / `bk4_clamp_2` (`0x03693B1C`, `0x03693BBC`) and `step8_seq_1` / `step8_seq_2` (`0x0277ADFC`, `0x0277E5B4`: forces ISO enum `0x0E` = `800` / `0x13` = `2500` when Log Shooting >= 2), 23 column-16 (`ILCE-7RM5`) UI visibility bytes (`Leaf 0x269`, `Item 0x26a`, `Item 0x26b`, `Item 0x49d`), 2 `PRED[0x849]` support bytes, 76 selective HAITA counters (`1..3 -> old - 1`), and checksummed undo record at `0x08E83C00..0x08E83C80` |

- **Order**: Always apply `BK37` (`bkclamp3_a7r5_v1`) + `CB37` (`ceiiso_a7r5_v1`) **before** `CE37` (`cineei2_a7r5_v1`), and put back `CE38` -> `CB38` -> `BK38`. If combining with Camera ID + Reel# (`camid`), apply `CK37` (`camid`) before `BK37` (`cineei`), and put back `BK38` (`cineei`) before `CK38` (`camid`).
- **Reversibility**: Level 38 (`CE38`) clamps live `Log Shooting` (`0x07F23DE8`) `<= 1` and `Base ISO` (`0x07F21528`) `-> 0` before restoring hooks/counters/UI/cave/undo; a cold boot (battery out 10s) restores stock. Flash-backed `Backup` values remain stock because `bkclamp3_a7r5_v1` clamps `0x02CF04A1`, `0x02CF1316`, `0x02CF148B`, `0x02CF148D`, `0x02CF03C7`, `0x02CF03C8`, `0x02CF03CA`, `0x02CF03CB`, `0x02CF03CC`, `0x02CF03C9`, and `0x02CF154E`.

## Build & Offline Verification

Reproduce headers, JSON designs, ELF `.so` libraries (`libJit_a7r5_{BK,CB,CE}{36,37,38}.so`), and Unicorn emulation:

```bash
A7RV_FW=/path/to/0700_part_image/dev python3 build_cineei_a7r5.py --test
```

Verified offline against `appFw.so` (`41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7`) in [emulation_result_cineei_a7r5.txt](emulation_result_cineei_a7r5.txt). Never tested on physical A7R V hardware.
