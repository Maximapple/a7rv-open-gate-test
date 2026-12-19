# lensaf_a7r5_v1 — Third-Party E-Mount Lens Filter Bypass (ILCE-7RM5 4.00)

> **Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Optional, strictly RAM-only coprocessor patch (`readcheck.c` LEVEL 16 apply / LEVEL 17 put back) that makes `cp_Mount_IsModelIdFiltered` always return `0` in volatile DMA RAM. Zero flash writes; cleared on battery pull / cold boot.

Reference: `xcsilent/a7iv-video-extensions` commit `ad4f4d63` (`feature=lens-af`).
Background: `Erlla/sony-a7m4-custom-firmware` (`methods/05-third-party-lens-af/`).

## Verified site (`cpapp-b.bin`, load base `0x108000`)

| Field | Value |
|---|---|
| Firmware | `ILCE-7RM5` `4.00` |
| `cpapp-b.bin` SHA-256 | `3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8` |
| Classifier VA (`UpdateModelIdFilter`) | `0xa6bca0` (2 callers) |
| Getter VA (`IsModelIdFiltered`) | `0xa6bce2` (12 callers) |
| Filter flag VA | `0x19ce5b1` |
| Config byte VA | `0x119e357` |
| Aligned 4-byte DMA site | `0xa6bce8` (file offset `0x963ce8`, mode `ldrb_at_plus6`) |
| Stock / Patched hex | `9c100078` -> `9c100020` |

## Built helpers

| Level | File | Size | SHA-256 |
|---|---|---:|---|
| 16 (apply) | `windows/tools/camera_tests/CT6_memory_read_check/helper_a7r5/libJit_a7r5_level16_lensaf_a7r5_v1.so` | 16384 | `617a6ac4e853708803b5e7ab8906f847e3037522aaab0fce3bd43d74573e7df3` |
| 17 (put back) | `windows/tools/camera_tests/CT6_memory_read_check/helper_a7r5/libJit_a7r5_level17_lensaf_a7r5_v1.so` | 16400 | `f0fe61790d9449ba9e659ae6f7ef81a9f1fd3337de9b326996d93cbc1a3c650a` |

## Scope and safety

- Single atomic 4-byte aligned DMA write, strictly within one 64-byte cache line.
- Non-overlapping bracketing guards verify exact firmware bytes before any write.
- Classifier (`UpdateModelIdFilter`) is untouched and continues recording the raw `model_id >= 0xC000 && (model_id & 0xFFF) != 0xFFF` classification in RAM.
- This bypasses Mechanism 1 (the numeric lens-ID compatibility filter) only. It does not remove separate category/capability/profile-based AF range gates.
- No physical AF speed, tracking, or burst claims are made until tested on real hardware.
