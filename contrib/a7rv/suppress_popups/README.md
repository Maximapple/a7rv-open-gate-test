# A7R V (`ILCE-7RM5`, firmware 4.00) — Erlla Method 13 (`suppress_popups`)

**STATUS: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

100% volatile RAM-only `appFw.so` patches (zero flash, NAND, `Backup.bin`, or `sdboot-loader` writes; a cold boot removes everything):

- **`hs10bit_a7rv_v1`** (levels `HS36` check / `HS37` apply / `HS38` put back; 31 sites, 124 bytes, caution `0x45c -> 0x4cf` `CAUTION_ID_NO_CAUTION_DISPLAY`):
  - Suppresses the XAVC HS 4:2:2 10bit playback compatibility caution across Rec Setting, File Format, caution getters `1..11`, and 18 `.rodata` option rows (`0x3fd2598..0x3fe5f18`).
  - **Takes effect immediately in RAM.**
- **`ntscpal_a7rv_v1`** (levels `NP36` check / `NP37` apply / `NP38` put back; 2 sites, 8 bytes, cautions `0x379` "Running on NTSC." / `0x381` "Running on PAL."):
  - Patches `cbz w21` -> `b` at `0x020c9974` and `0x020c9e80` in `rep_boot_controller::init`.
  - **Applies to warm standby/resume cycles only (not cold boot).**

Rebuild & compile (requires unpacked A7R V 4.00 `appFw.so` SHA-256 `41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7`):

```bash
python contrib/a7rv/suppress_popups/build_suppress_popups_a7rv.py --appfw /path/to/appFw.so --compile
```
