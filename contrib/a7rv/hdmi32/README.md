# A7R V (`ILCE-7RM5`, firmware `4.00`) Clean 3:2 HDMI & Cinema OSD (`hdmi32_a7r5_v1` / `hdmi32_pro_a7r5_v1`)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware (`ILCE-7RM5` 4.00). 100% volatile RAM only.**

## What this ports

1. **`hdmi32_a7r5_v1`** (`h43` check / `h44` apply / `h45` putback, `libJit_a7r5_hdmi43..45.so`):
   - Hooks the three `fit_fn` (`0x1f0e54`) callers (`0x1f1380` VDF HDMI OSD, `0x6a0b04` atomic 4B `b.w` `chunk 0x17` leaving `0x6a0b08` untouched with zero torn `bl`, `0x6a2120` output framing) and `calc_rect` (`0x1f1080`) in coprocessor `.text` tail cave (`0x00bef200`, `XN=0`).
   - Leaves `lcdfill_a7r5_v1` (`S16`/`S17`, `0x1f0ea8` + `0xe89794`/`0xe8980c`/`0xe89884`) and its guards (`0x1f0e54..0x1f0ee8`) completely untouched.
   - Enforces clean 3:2 pillarboxed output on 16:9 HDMI (`1620x1080` at 1080p, `3240x2160` at 2160p).
   - **No native de-squeeze on A7R V `4.00`**: `cpapp-b.bin` `4.00` does not implement `hdmi_desqueeze_ratio` or the 2.0x 4:3 centre crop (stock firmware ships with `de_squeeze_ratio == 0`), so no de-squeeze ratio hook is needed or present.

2. **`hdmi32_pro_a7r5_v1`** (`o46` check / `o47` apply / `o48` putback, `libJit_a7r5_hdmi46..48.so`):
   - Adds VDF HDMI OSD hook (`0x1f12b0`) and `chunk 0x17` hook (`0x6a0c0c`) in disjoint `XN=0` `.text` tail cave (`0x00bef2a0`, `< 0x00bf0000`, `<` Wave 1 `ddxbase_a7r5_v1` `0x00beff40`).
   - Preserves 3:2 Cinema/aspect framing OSD rectangles on HDMI without upscaling when `hdmi32_a7r5_v1` is applied or active drive mode (`DRV_GLOBAL = 0x0177565c`, `IMAGER + 0x534`) is `0x820`, `0x880`, `0x890`, `0x8c0`, or `0x8d0`.

## Build & Verify

```bash
A7RV_CPAPP_B=/path/to/cpapp-b.bin python3 -B windows/tools/modding/a7r5/gen_a7r5_hdmi32.py
A7RV_FW_DIR=/path/to/0700_part_image/dev python3 -m pytest tests/test_hdmi32_a7rv.py -v
```
