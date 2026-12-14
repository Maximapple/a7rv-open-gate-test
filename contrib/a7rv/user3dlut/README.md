# A7R V (`ILCE-7RM5`, fw `4.00`) Native 17³ User 3D-LUT Unlock (`user3dlut`)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**
> **100% volatile RAM-only:** zero NAND/flash writes, zero `Backup.bin` writes, zero boot loaders. A cold boot (battery out 10 s) or `--user-3dlut-putback` restores stock memory cleanly.

## Architecture (Native CP ROM + Volatile AP Hooks)

Like A7S III `5.01`, A7R V `4.00` `cpapp-b.bin` already ships Sony's native CP Infra LUT handlers (`0x4154` `SetDisplayLut`, `0x4155` `SetUserLut`, `0x4157` `SetLutParam`, `0x4158` `ApplyLut`) and Task 160 VFX MLUT setters intact in ROM. Therefore **no coprocessor patch is needed** on A7R V `4.00`.

Two paired level-36/37/38 PB designs run in `appFw.so`:

1. **`lutclamp_a7rv_v1`** (`LC36` check, `LC37` apply, `LC38` put back)
   - Hooks `Backup_write@PLT + 8` (`0x016DB048`), chaining cleanly after `STUB+0..+4`.
   - Clamps non-volatile `Backup_write` payloads to volatile `.bss` scratch slots (`0x08E70010..0x08E70028`):
     - `0x02CF0053..0x02CF0054` (Picture Profile > 11 -> `0`)
     - 23 LUT / Log / PPLUT1–4 / Base ISO BKIDs (`!= 0 -> 0`: `0x02CF1302..0x02CF1307`, `0x02CF1312..0x02CF1313`, `0x02CF1315`, `0x02CF137C..0x02CF1383`, `0x02CF141E..0x02CF141F`, `0x02CF194F..0x02CF1952`; stops cleanly before `0x02CF1316`).
   - RX cave: `0x016C4000..0x016C4130` (`.rela.dyn` dead `ABS64` tail, 24 B-aligned).
2. **`user3dlut_ap_a7rv_v1`** (`UA36` check, `UA37` apply, `UA38` put back)
   - Redirects `/usr/data/lut` & `/usr/data/lut/AAA` to RAM disk `/tmp_wbshd/l` & `/tmp_wbshd/l/AAA` (`mount_lut -> mkdir`, `umount_lut -> return 0`).
   - Enables `PP_TABLE[12..15]` (`0x04A210E8 + 12`) and `SetDisplayLut` (`0x035525BC`, `cmp w0, #0xf`) for `PPLUT1..4`.
   - Flips the 9 LUT menu descriptors + 29 option table rows at col 16 (`0 -> 1`) while guarding `PictureProfile_opt[12..15]` (`1`).
   - Relocates 10 HAITA availability predicates (`PRED_TABLE` `0x05557088`, stride `24` B) to `<2`/`<3`/`<19` stubs in `0x016C41B0`, guarding PID `8075`.
   - Installs 7 UIPC/ISP `BL ap_uipc_trace` hooks (`PP4056`, `CL402F`, `ISO4029`, `DRO4010`, `SetLutParam 0x4157`, `SetDisplayLut 0x4154`, `Bulk4063`) compiled from [`a7rv_ap_lut_uipc.c`](ap/a7rv_ap_lut_uipc.c) into `0x016C4210..0x016C4878`.

## Verification

- [`lutclamp/gen_lutclamp_a7rv.py`](lutclamp/gen_lutclamp_a7rv.py) / [`lutclamp/emu_lutclamp_a7rv.py`](lutclamp/emu_lutclamp_a7rv.py)
- [`ap/gen_user3dlut_ap_a7rv.py`](ap/gen_user3dlut_ap_a7rv.py) / [`ap/emu_user3dlut_ap_a7rv.py`](ap/emu_user3dlut_ap_a7rv.py)
- `pytest tests/test_user3dlut_a7rv.py`
