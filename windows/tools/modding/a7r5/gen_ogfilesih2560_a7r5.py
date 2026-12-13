#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Based on Arcane Lantern's work (https://github.com/ArcaneLantern): the level 19/20 MP format of helper/readcheck.c and
# ogfilesih2560p1_v1 (XAVC S-I 4K recorded as HEVC, I pictures only, at 3840x2560).
"""Generate ogfilesih2560_a7r5_v1 design JSON and expected_mp_ogfilesih2560_a7r5_v1.h for A7R V 4.00 (OH19 / OH20).

XAVC S-I 4K (23.98p and 25p) recorded as HEVC all-intra (M=1, N=1, Nd=1) at 3840x2560,
applied on top of ogfile2560_hs_s_a7r5_v2 (L19) or _v3 (M19) in place of AVC S-I I19/J19.
OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Usage:
  python -I gen_ogfilesih2560_a7r5.py [<av-cam.bin> <libmpr.so>]
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1]
DESIGN_OUT = TOOLS / "modding/designs/ogfilesih2560_a7r5_v1.json"
HEADER_OUT = TOOLS / "camera_tests/CT6_memory_read_check/helper/expected_mp_ogfilesih2560_a7r5_v1.h"

EXPECTED_AVCAM_SHA256 = "640740f3bbd7e20cf49be3288f496415b1d045020c5b9a46ea77fb187699ab04"
EXPECTED_LIBMPR_SHA256 = "ba1aa289a142c2d0b41d0864a57a0d72a2c796de89c5caf215ebaf124143e9af"

# libmpr.so (segment 0: 0x0..0x2e82a4)
LIBMPR_SITES = [
    (0x2D1730, "00000000000f7008", "01000000000f000a",
     "g_videoParamComb row 9 (XAVC S-I 4K): codec 0 (AVC) -> 1 (HEVC) and 3840x2160 -> 3840x2560; intra=1, 4:2:2 10-bit kept"),
    (0x2D9988, "7600", "6c00",
     "MP4 track config 0x2229bc, jump table entry 8 (row 9): 0x222bbc (avc1) -> 0x222b94 (hvc1, 4:2:2 10-bit -> 0x222a80)"),
]
LIBMPR_GUARDS = [
    (0x0, 16, "7f454c46020101030000000000000000", "libmpr.so ELF header"),
    (0x2D1738, 16, "01000000010000000100000001000000", "g_videoParamComb row 9 flags (4:2:2 10-bit intra)"),
    (0x2D9978, 16, "0000100017001c00230065006c007100", "MP4 track config jump table entries 0..7"),
    (0x2D998A, 10, "790007007c0083000000", "MP4 track config jump table entries 9..13"),
]

# av-cam.bin descriptors 113, 114, 116, 117 (25p/23.98p S-I 4K) + dormant 5760x3240 profiles 100901, 101000
AVCAM_SITES = [
    # Descriptor #113 (25p, qc 13, key 105205 -> 100901)
    (0x390EE4, "18000000", "0e000000", "descriptor #113 (25p qc 13): format 0x18 (XAVCS_MP4_I) -> 0xe (HEVC_MP4)"),
    (0x390F08, "00000000f59a0100ffffffff00000000", "01000000258a0100ffffffff01000000",
     "descriptor #113: +0x24 0->1, key 105205->100901, +0x30 0->1"),
    (0x390F20, "08000000", "06000000", "descriptor #113: +0x3c (CreateCh +0x68) 8->6"),
    (0x390F5C, "020000000000000f7008010201000004", "020001000000000f000a010202010004",
     "descriptor #113: EncCdMode 0->1, 3840x2160->3840x2560, CodecType 1->2 (HEVC), PredMode 0->1"),
    # Descriptor #114 (23.98p, qc 14, key 105206 -> 101000)
    (0x390F74, "18000000", "0e000000", "descriptor #114 (23.98p qc 14): format 0x18 -> 0xe"),
    (0x390F98, "00000000f69a0100ffffffff00000000", "01000000888a0100ffffffff01000000",
     "descriptor #114: +0x24 0->1, key 105206->101000, +0x30 0->1"),
    (0x390FB0, "08000000", "06000000", "descriptor #114: +0x3c (CreateCh +0x68) 8->6"),
    (0x390FEC, "020000000000000f7008010201000004", "020001000000000f000a010202010004",
     "descriptor #114: EncCdMode 0->1, 3840x2160->3840x2560, CodecType 1->2 (HEVC), PredMode 0->1"),
    # Descriptor #116 (25p, qc 18, key 105208 -> 100901)
    (0x391094, "18000000", "0e000000", "descriptor #116 (25p qc 18): format 0x18 -> 0xe"),
    (0x3910B8, "00000000f89a0100ffffffff00000000", "01000000258a0100ffffffff01000000",
     "descriptor #116: +0x24 0->1, key 105208->100901, +0x30 0->1"),
    (0x3910D0, "07000000", "06000000", "descriptor #116: +0x3c (CreateCh +0x68) 7->6"),
    (0x39110C, "020000000000000f7008010201000004", "020001000000000f000a010202010004",
     "descriptor #116: EncCdMode 0->1, 3840x2160->3840x2560, CodecType 1->2 (HEVC), PredMode 0->1"),
    # Descriptor #117 (23.98p, qc 19, key 105209 -> 101000)
    (0x391124, "18000000", "0e000000", "descriptor #117 (23.98p qc 19): format 0x18 -> 0xe"),
    (0x391148, "00000000f99a0100ffffffff00000000", "01000000888a0100ffffffff01000000",
     "descriptor #117: +0x24 0->1, key 105209->101000, +0x30 0->1"),
    (0x391160, "07000000", "06000000", "descriptor #117: +0x3c (CreateCh +0x68) 7->6"),
    (0x39119C, "020000000000000f7008010201000004", "020001000000000f000a010202010004",
     "descriptor #117: EncCdMode 0->1, 3840x2160->3840x2560, CodecType 1->2 (HEVC), PredMode 0->1"),
    # Dormant profile 100901 (25p 5760x3240 HEVC 4:2:2 10-bit -> 3840x2560 M=1 N=1)
    (0x3C25E8, "8016a80c", "000f000a", "profile 100901: raster +0x04 5760x3240 -> 3840x2560"),
    (0x3C2618, "80160000a80c0000", "000f0000000a0000", "profile 100901: raster +0x34 -> 3840x2560"),
    (0x3C2630, "c021", "8016", "profile 100901: +0x4c 8640 -> 5760 (1.5x width)"),
    (0x3C263A, "6006", "0005", "profile 100901: +0x56 first-core rows 1632 -> 1280"),
    (0x3C266E, "8016a80c", "000f000a", "profile 100901: raster +0x8a -> 3840x2560"),
    (0x3C267B, "0318001800", "0101000100", "profile 100901: M 3->1, N/Nd 24/24->1/1 (I pictures only)"),
    # Dormant profile 101000 (23.98p 5760x3240 HEVC 4:2:2 10-bit -> 3840x2560 M=1 N=1)
    (0x3C26E8, "8016a80c", "000f000a", "profile 101000: raster +0x04 5760x3240 -> 3840x2560"),
    (0x3C2718, "80160000a80c0000", "000f0000000a0000", "profile 101000: raster +0x34 -> 3840x2560"),
    (0x3C2730, "c021", "8016", "profile 101000: +0x4c 8640 -> 5760 (1.5x width)"),
    (0x3C273A, "6006", "0005", "profile 101000: +0x56 first-core rows 1632 -> 1280"),
    (0x3C276E, "8016a80c", "000f000a", "profile 101000: raster +0x8a -> 3840x2560"),
    (0x3C277B, "0318001800", "0101000100", "profile 101000: M 3->1, N/Nd 24/24->1/1 (I pictures only)"),
]

AVCAM_GUARDS = [
    (0x38CEB4, 16, "00060000020600000406000006060000", "av-cam.bin unit_types row 0"),
    (0x38CEF4, 16, "8604000074040000770400007a040000", "av-cam.bin unit_types row 4 (intra 4K/8K blocks)"),
    (0x3C2604, 8, "258a0100ffffffff", "profile 100901 key"),
    (0x3C2704, 8, "888a0100ffffffff", "profile 101000 key"),
]


def _find_fw(cli_av: str | None, cli_lm: str | None) -> tuple[Path | None, Path | None]:
    if cli_av and cli_lm:
        return Path(cli_av), Path(cli_lm)
    av_cands, lm_cands = [], []
    if os.environ.get("A7RV_AVCAM"):
        av_cands.append(Path(os.environ["A7RV_AVCAM"]))
    if os.environ.get("A7RV_LIBMPR"):
        lm_cands.append(Path(os.environ["A7RV_LIBMPR"]))
    if os.environ.get("A7RV_FW"):
        fw = Path(os.environ["A7RV_FW"])
        av_cands.extend([fw / "nflasha3_unpacked/av-cam.bin", fw / "nflasha3/av-cam.bin", fw / "av-cam.bin"])
        lm_cands.extend([fw / "nflasha15_unpacked/lib/libmpr.so", fw / "nflasha15/lib/libmpr.so", fw / "libmpr.so"])
    av_cands.extend([
        TOOLS.parent / "work/extracted/a7r5_400/0700_part_image/dev/nflasha3_unpacked/av-cam.bin",
        TOOLS / "work/extracted/a7r5_400/0700_part_image/dev/nflasha3/av-cam.bin",
    ])
    lm_cands.extend([
        TOOLS.parent / "work/extracted/a7r5_400/0700_part_image/dev/nflasha15_unpacked/lib/libmpr.so",
        TOOLS / "work/extracted/a7r5_400/0700_part_image/dev/nflasha15/lib/libmpr.so",
    ])
    av = next((p for p in av_cands if p.is_file()), None)
    lm = next((p for p in lm_cands if p.is_file()), None)
    return av, lm


def verify_tables(av_path: Path | None, lm_path: Path | None) -> None:
    for entries in (LIBMPR_SITES, LIBMPR_GUARDS, AVCAM_SITES, AVCAM_GUARDS):
        for e in entries:
            off = e[0]
            if len(e) == 4 and isinstance(e[1], str):
                old_b, new_b = bytes.fromhex(e[1]), bytes.fromhex(e[2])
                assert 1 <= len(old_b) <= 16 and len(old_b) == len(new_b) and old_b != new_b
            else:
                ln, exp_b = e[1], bytes.fromhex(e[2])
                assert 1 <= ln <= 16 and len(exp_b) == ln

    if av_path is not None:
        av = av_path.read_bytes()
        assert hashlib.sha256(av).hexdigest() == EXPECTED_AVCAM_SHA256
        for off, old_h, _, note in AVCAM_SITES:
            b = bytes.fromhex(old_h)
            assert av[off:off + len(b)] == b, f"av-cam site {off:#x} mismatch ({note})"
        for off, ln, exp_h, note in AVCAM_GUARDS:
            assert av[off:off + ln] == bytes.fromhex(exp_h), f"av-cam guard {off:#x} mismatch ({note})"
    if lm_path is not None:
        lm = lm_path.read_bytes()
        assert hashlib.sha256(lm).hexdigest() == EXPECTED_LIBMPR_SHA256
        for off, old_h, _, note in LIBMPR_SITES:
            b = bytes.fromhex(old_h)
            assert lm[off:off + len(b)] == b, f"libmpr site {off:#x} mismatch ({note})"
        for off, ln, exp_h, note in LIBMPR_GUARDS:
            assert lm[off:off + ln] == bytes.fromhex(exp_h), f"libmpr guard {off:#x} mismatch ({note})"


def hx16(b: bytes) -> str:
    padded = list(b) + [0] * (16 - len(b))
    return ", ".join(f"0x{x:02x}" for x in padded)


def write_outputs() -> None:
    patches = [
        {
            "binary": "libmpr.so",
            "file_off": f"0x{off:x}",
            "va": f"0x{off:x}",
            "old": old_h,
            "new": new_h,
            "note": note,
            "code": False,
        }
        for off, old_h, new_h, note in LIBMPR_SITES
    ] + [
        {
            "binary": "av-cam.bin",
            "file_off": f"0x{off:x}",
            "va": f"0xffffffc0{0x01000000 + off:08x}",
            "old": old_h,
            "new": new_h,
            "note": note,
            "code": False,
        }
        for off, old_h, new_h, note in AVCAM_SITES
    ]
    design = {
        "schema_version": 1,
        "design": "ogfilesih2560_a7r5_v1",
        "build": "a7r5_400",
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "title": "XAVC S-I 4K recorded as HEVC all-intra (M=1, N=1) at 3840x2560 (23.98p and 25p)",
        "kind": "mp",
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical hardware",
        "goes_with": "ogfile2560_hs_s_a7r5_v2 (L19) or _v3 (M19), in place of AVC S-I I19/J19",
        "artifact_sha256": {
            "av-cam.bin": EXPECTED_AVCAM_SHA256,
            "libmpr.so": EXPECTED_LIBMPR_SHA256,
        },
        "persistent_writes": False,
        "patches": patches,
        "summary": {
            "libmpr.so": {"sites": len(LIBMPR_SITES), "bytes": sum(len(bytes.fromhex(s[1])) for s in LIBMPR_SITES), "code_sites": 0},
            "av-cam.bin": {"sites": len(AVCAM_SITES), "bytes": sum(len(bytes.fromhex(s[1])) for s in AVCAM_SITES), "code_sites": 0},
        },
    }
    DESIGN_OUT.parent.mkdir(parents=True, exist_ok=True)
    with DESIGN_OUT.open("w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(design, indent=1) + "\n")

    av_rows = sorted(
        [(off, len(bytes.fromhex(o)), 1, bytes.fromhex(o), bytes.fromhex(n)) for off, o, n, _ in AVCAM_SITES]
        + [(off, ln, 0, bytes.fromhex(e), b"") for off, ln, e, _ in AVCAM_GUARDS],
        key=lambda x: x[0],
    )
    lm_rows = sorted(
        [(off, len(bytes.fromhex(o)), 1, bytes.fromhex(o), bytes.fromhex(n)) for off, o, n, _ in LIBMPR_SITES]
        + [(off, ln, 0, bytes.fromhex(e), b"") for off, ln, e, _ in LIBMPR_GUARDS],
        key=lambda x: x[0],
    )
    av_first = av_rows[0][0] & ~0xFFF
    av_last = (max(off + ln for off, ln, _, _, _ in av_rows) + 0xFFF) & ~0xFFF
    av_span = av_last - av_first

    hdr = [
        "/* SPDX-License-Identifier: GPL-3.0-only */",
        "/* Generated by modding/a7r5/gen_ogfilesih2560_a7r5.py (A7R V 4.00). Do not edit. */",
        f"/* av-cam.bin {EXPECTED_AVCAM_SHA256[:16]}..., libmpr.so {EXPECTED_LIBMPR_SHA256[:16]}... (4.00). kind 1: site; kind 0: guard. */",
        "/* OFFLINE-EMULATED ONLY — not yet tested on physical hardware. */",
        '#define MP_DESIGN "ogfilesih2560_a7r5_v1"',
        f"#define MP_AV_FIRST 0x{av_first:x}UL                 /* file offset of the first page read of av-cam.bin */",
        f"#define MP_AV_BYTES 0x{av_span:x}UL                  /* whole pages: every entry of mp_av lies inside */",
        "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
        "static const struct mp_site mp_av[] = {      /* av-cam.bin: file offsets */",
    ]
    for off, ln, kind, st, ch in av_rows:
        hdr.append(f"    {{ 0x{off:x}, {ln}, {kind}, {{ {hx16(st)} }}, {{ {hx16(ch)} }} }},")
    hdr.append("};")
    hdr.append("static const struct mp_site mp_lm[] = {      /* libmpr.so: file offsets */")
    for off, ln, kind, st, ch in lm_rows:
        hdr.append(f"    {{ 0x{off:x}, {ln}, {kind}, {{ {hx16(st)} }}, {{ {hx16(ch)} }} }},")
    hdr.append("};")
    with HEADER_OUT.open("w", encoding="utf8", newline="\n") as f:
        f.write("\n".join(hdr) + "\n")


def main() -> None:
    av, lm = _find_fw(sys.argv[1], sys.argv[2]) if len(sys.argv) >= 3 else _find_fw(None, None)
    verify_tables(av, lm)
    write_outputs()
    print(f"Wrote {DESIGN_OUT.name} and {HEADER_OUT.name} (av={av is not None}, lm={lm is not None})")


if __name__ == "__main__":
    main()
