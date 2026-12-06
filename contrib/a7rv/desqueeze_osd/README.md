# A7R V (`ILCE-7RM5`, firmware `4.00`) AF / RemoteSend / Tracking Box Fix (`desqueeze_af_a7r5_v1`)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware (`ILCE-7RM5` 4.00). 100% volatile RAM only.**

## 1. `desqueeze_af_a7r5_v1` (`Q49` check / `Q50` apply / `Q51` putback)

Hooks three coprocessor AF/Tracking rectangle validation functions in `cpapp-b.bin` using an `XN=0` `.text` tail cave at `0x00bef460` (`pre-guard 0x00bef450`, strictly disjoint from `hdmi32` `0x00bef200..0x00bef280`, `hdmi32_pro` `0x00bef2a0..0x00bef440`, `lcdfill_a7r5_v1` `0xe89794/980c/9884`, and Wave 1 `ddxbase_a7r5_v1` `0x00beff40`):

- **`cpActAfWindow` (`0x128520`)**: relaxes vertical `Y/H` gate for open-gate / aspect overlays, adds Cinema 2b fallback box check, and allows 3:2 full-frame / pillarboxed HDMI overlays when `0x626d32` reports `8` (`HDMI`).
- **`cpActAfWindowRemoteSend` (`0x128e28`)**: relaxes vertical `Y/H` gate and adds Cinema 2b fallback box check for remote viewer AF boxes.
- **`cpActTrackingFrame` (`0x129934`)**: relaxes vertical `Y/H` gate, adds Cinema 2b fallback, and checks `0x626d32(r8 - 0x4d8) == 8` for HDMI 3:2 tracking overlays.

## 2. Why `anamorphic_17_18x` is NOT APPLICABLE on A7R V `4.00`

A7R V firmware `4.00` predates Sony's in-camera `SetDeSqueeze` / multi-ratio anamorphic de-squeeze feature:

- **`appFw.so`** has zero `SetDeSqueeze` symbols and exposes only `DE_SQUEEZE_DISP_OFF_1_0X`, `DE_SQUEEZE_DISP_1_3X`, and `DE_SQUEEZE_DISP_2_0X` menu tokens (with `de_squeeze_ratio == 0`; no `1.5x`, `1.6x`, `1.7x`, or `1.8x` entries exist).
- **`cpapp-b.bin`** has no `hdmi_desqueeze_ratio` scaling table (`45/104`, `15/44`, `3/8`) and no `2.0x` 4:3 centre crop branch.
- Accordingly, no `anamorphic_17_18x` patch or library is shipped or needed for `ILCE-7RM5` `4.00`.

## Build & Verify

```bash
A7RV_CPAPP_B=/path/to/cpapp-b.bin python3 -B windows/tools/modding/a7r5/gen_a7r5_desqueeze_osd.py
A7RV_FW_DIR=/path/to/0700_part_image/dev python3 -m pytest tests/test_desqueeze_osd_a7rv.py -v
```
