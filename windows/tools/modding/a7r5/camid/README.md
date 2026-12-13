# Camera ID + Reel# (`camid_a7r5_v1` + `camid_bkclamp_a7r5_v1`) — ILCE-7RM5 (A7R V) 4.00

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

This Cinema Pro Part 2 feature unlocks Sony's `File Settings` -> `Cam ID + Reel# Settings` menu items and options (`0xda..0xdd`, `0xd9` choice `1`) on the ILCE-7RM5 (`appFw.so` SHA-256 `41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7`), entirely volatile in RAM with zero persistent flash/NVRAM/Backup writes.

## Components (Disjoint Part 2 Reservations)

| Design | Levels | Prefix / Base | Purpose |
|---|---|---|---|
| `camid_bkclamp_a7r5_v1` | `CK36`, `CK37`, `CK38` | `CK` (`5300`) | Intercepts `Backup_write` calls into `.rela.dyn` RX cave `0x016B4010..0x016B8010` using RW `.bss` slots at `0x08E83A00..0x08E83B00`, clamping all 6 CamID/Reel BKIDs back to stock defaults in a scratch copy before flash commit without mutating live camera RAM |
| `camid_a7r5_v1` | `CI36`, `CI37`, `CI38` | `CI` (`5200`) | Reveals `0xda` (`Cam ID + Reel# Settings`), `0xdb` (`Camera ID` A..Z), `0xdc` (`Reel Number`), `0xdd` (`Camera Position` C/L/R), `0xd9` choice `1` (`Cam ID + Reel#`), support bit (`PID=0x5C7`), un-greys `REC1_INH_FN`, and skips both reel-scan `UNSETTLED` setters (`0x33BE640`, `0x33C43C8`) |

- **Order**: Always apply `CK37` (`camid_bkclamp_a7r5_v1`) **before** `CI37` (`camid_a7r5_v1`), and put back `CI38` **before** `CK38`.
- **Reversibility**: A cold boot (battery out 10s) clears volatile RAM changes back to stock; flash-backed `Backup` values remain stock because `camid_bkclamp_a7r5_v1` clamps all 6 persistent BKIDs (`0x02CF1895`, `0x02CF029C`, `0x02CF1703`, `0x02CF1704`, `0x02CF18B0`, `0x02CF1894`).

## Build & Offline Verification

Reproduce headers, JSON designs, ELF `.so` libraries (`libJit_a7r5_{CI,CK}{36,37,38}.so`), and Unicorn emulation:

```bash
A7RV_FW=/path/to/0700_part_image/dev python3 build_camid_a7r5.py
```

Verified offline against `appFw.so` (`41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7`) in [emulation_result_camid_a7r5.txt](emulation_result_camid_a7r5.txt). Never tested on physical A7R V hardware.
