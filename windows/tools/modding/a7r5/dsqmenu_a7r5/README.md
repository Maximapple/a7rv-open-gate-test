# dsqmenu_a7r5_v1 (ILCE-7RM5 / A7R V 4.00)

9-ratio De-Squeeze Display preview menu (`3:2`, `2:1`, `2.25:1`, `2.39:1`, `2.55:1`, `1.33V`, `1.5V`, `1.6V`, `1.7V`) for movie and stills modes on Sony A7R V (`4.00`).

> OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
> 100% volatile RAM-only (zero flash, NVRAM, or Backup writes).

- Host leaf: `1085` (`0x5848fb8`, setting `0x815`, group `1066`, hidden column `16`, rows `3273..3275`)
- Borrowed rows: `1646..1641` (`0x3f4e800..0x3f4e580`, Angle leaf `443`, group `431`, unique `cond_idx` and `inh_idx` slots)
- Steps (`a7r5_run.py` / `a7r5_apply.py`): `D36` (`libJit_a7r5_dsqmenu36.so`), `D37` (`libJit_a7r5_dsqmenu37.so`), `D38` (`libJit_a7r5_dsqmenu38.so`), `LEVELS["D"] = 4600` (`4636..4638`)
- Coprocessor `cpapp-b.bin`:
  - Movie: `A` (`0x1f0ea8`), `B` (`0x1f10a0`), `T0` (`0xe897d4`), `T1` (`0xe8984c`), `T2` (`0xe898c4`)
  - Stills: `SS` (`0x1f0e58`), `SF` (`0x1f0ebc`), `SFb` (`0x1f0ec0..0x1f0ec4`), `SK` (`0x1f1098`), `SJ` (`0x1f1090`), `ST0` (`0xe897bc`), `ST0b` (`0xe897c0`), `ST1` (`0xe89834`), `ST2` (`0xe898ac`)
- Offline build & verify:
  - `A7RV_FW_DEV=<unpacked/dev> python -B windows/tools/modding/a7r5/dsqmenu_a7r5/build_dsqmenu_a7r5.py`
