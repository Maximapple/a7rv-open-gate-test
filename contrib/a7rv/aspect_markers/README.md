# A7R V Full 16-Option Movie Aspect Markers (`aspect16_a7rv_v1` + `aspect_bkclamp_a7rv_v1`)

**OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

100% volatile RAM-only `appFw.so` step modules (zero flash, NAND, `Backup.bin`, or `sdboot-loader` writes; battery pull for 10 seconds restores 100% stock).

## Stock Parity Audit (ILCE-7RM5 / A7R V firmware 4.00)

- **Variable Shutter (`HIGH_RES_SS`, `sid=0x614`, `BKID 0x02CF02E0` / `0x02CF02E1`):** **ALREADY 100% ENABLED IN STOCK A7R V 4.00** (`0x3F53280` options + `0x5848A78` item active across shooting modes). No Variable Shutter modification is needed or applied.
- **Movie Aspect Markers (`sid=0x64A`, `BKID_APP_SETTING_CENTER = 0x02CF031D`, `BKID_APP_MR_SETTING_CENTER = 0x02CF031E`):** A7R V 4.00 natively defines all **16 options (`val = 0..15`)** (`0x3F7D080`, column `16` = A7R V), with 15/16 enabled stock and only **`row[8]` (`val = 15`, `16:9`)** gated via `col16=0`, `cond_idx=0x162`, `inh[0x51f]` (`[ASP_obj+0x24]`), and guard branch `0x026D599C`. OSD functions `0x02E74AA0` & `0x02E76D10` already support `val = 15`.

## Steps

| Step | Design | Sites | Notes |
|---|---|---|---|
| `AB36` / `AB37` / `AB38` | `aspect_bkclamp_a7rv_v1` | Cave `0x016C5008..0x016C5128` (dead `.rela.dyn` ABS64) + `0x035B8898` (`THREAD_CALL`) & `0x035B88D8` (`WRAPPER`), RW `.bss` slots `0x08E70100` / `0x08E70108` | Applied FIRST (`AB37`), put back LAST (`AB38`). Leaves `Backup_write@PLT` (`0x016DB040..+0x10`) untouched so it chains cleanly into existing `STUB+0/+4/+8` hooks (`camid`, `bkclamp3`, `lutclamp`). Clamps `0x02CF031D`/`0x02CF031E` `val >= 15` to `0` (`Off`) before `Backup.bin`. |
| `AS36` / `AS37` / `AS38` | `aspect16_a7rv_v1` | `0x01C2E348` (`14904039 -> 14644039`), `0x026D599C` (`81030054 -> 1c000014`), `0x03F7D4B0` (`62010000 -> 00000000`), `0x03F7D4E4` (`0000 -> 0100`) | Unlocks `val=15` (`16:9`), completing 16/16 Aspect Marker options in RAM while inheriting `4:3` live availability. |
