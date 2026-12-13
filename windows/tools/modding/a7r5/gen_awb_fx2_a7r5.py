#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Based on Arcane Lantern's work (https://github.com/ArcaneLantern): the level 16/17 word-step format of helper/readcheck.c.
"""Generate awb_fx2_a7r5_v1 design JSON and expected_words_awb_fx2_a7r5_v1.h for A7R V 4.00 (AW16 / AW17).

FX2-style AWB Priority tuning in cpapp-b.bin (+0x930 White -> +97, +0x931 Ambience -> -1),
0 B cave, 0 B flash/settings writes, volatile coprocessor RAM only (cold boot restores stock).
OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Usage:
  python -I gen_awb_fx2_a7r5.py [<cpapp-b.bin 4.00>]
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1]
DESIGN_OUT = TOOLS / "modding/designs/awb_fx2_a7r5_v1.json"
HEADER_OUT = TOOLS / "camera_tests/CT6_memory_read_check/helper/expected_words_awb_fx2_a7r5_v1.h"

BASE = 0x108000
EXPECTED_CPAPP_SHA256 = "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8"

# Consumer at 0x24ade8..0x24ae12 (A7 IV 0x23a92c..0x23a956 shifted by +0x104bc):
# Write 0x24adfc first so 0x24adfe briefly holds dead `ldrb.w r0, [r6, #0x161]` (r0 overwritten at 0x24ae22 / 0x24ae80).
# Level 17 putback reverses order: 0x24ae04, 0x24adf8, 0x24adfc.
SITES_SPEC = [
    (0x0024ADFC, "301996f8", "610196f8",
     "second half of White mov.w r1, #0x61 (written first; 0x24adfe briefly holds dead ldrb.w r0, [r6, #0x161])"),
    (0x0024ADF8, "09d196f8", "09d14ff0",
     "bne 0x24ae0e + first half of White mov.w r1, #0x61 (+97)"),
    (0x0024AE04, "96f83119", "4ff0ff01",
     "Ambience ldrb.w r1, [r6, #0x931] -> mov.w r1, #0xff (-1)"),
]

GUARDS_SPEC = [
    (0x0024ADE8, 16, "bbf1010fcdf81c80059307d0bbf1020f",
     "AWB priority compare prologue before White branch (cl_off=40..55)"),
    (0x0024AE00, 4, "323906e0",
     "untouched tail of ldrb.w r3, [r6, #0x932] and b 0x24ae12 (cl_off=0..3)"),
    (0x0024AE08, 16, "96f8333901e000210023d9f804b0f27c",
     "AWB priority epilogue after Ambience branch (cl_off=8..23)"),
]


def _find_cpapp(cli_arg: str | None) -> Path | None:
    if cli_arg:
        p = Path(cli_arg)
        if not p.is_file():
            raise SystemExit(f"cpapp-b.bin not found: {p}")
        return p
    cands = []
    if os.environ.get("A7RV_CPAPP"):
        cands.append(Path(os.environ["A7RV_CPAPP"]))
    if os.environ.get("A7RV_CPAPP_B"):
        cands.append(Path(os.environ["A7RV_CPAPP_B"]))
    if os.environ.get("A7RV_FW"):
        fw = Path(os.environ["A7RV_FW"])
        cands.extend([fw / "nflasha8_unpacked/cpapp-b.bin", fw / "nflasha8/cpapp-b.bin", fw / "cpapp-b.bin"])
    cands.extend([
        TOOLS.parent / "work/extracted/a7r5_400/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin",
        TOOLS / "work/extracted/a7r5_400/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin",
        TOOLS / "work/extracted/a7r5_400/0700_part_image/dev/nflasha8/cpapp-b.bin",
    ])
    return next((p for p in cands if p.is_file()), None)


def verify_layout_and_binary(cp_path: Path | None) -> None:
    covered = set()
    for addr, old_hex, new_hex, note in SITES_SPEC:
        assert addr % 4 == 0, f"unaligned site {addr:#x}"
        assert (addr & 63) <= 60, f"site crosses cache line: {addr:#x}"
        assert len(old_hex) == 8 and len(new_hex) == 8 and old_hex != new_hex, note
        for b in range(addr, addr + 4):
            assert b not in covered
            covered.add(b)
    for addr, ln, exp_hex, note in GUARDS_SPEC:
        assert len(exp_hex) == ln * 2 and 1 <= ln <= 16, note
        assert (addr & 63) + ln <= 64, f"guard crosses cache line: {addr:#x} len={ln}"
        for b in range(addr, addr + ln):
            assert b not in covered, f"guard overlaps site at {b:#x}"

    if cp_path is None:
        return
    raw = cp_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != EXPECTED_CPAPP_SHA256:
        raise SystemExit(f"cpapp-b.bin SHA-256 mismatch: got {sha}, expected {EXPECTED_CPAPP_SHA256}")
    for addr, old_hex, _, note in SITES_SPEC:
        got = raw[addr - BASE:addr - BASE + 4].hex()
        if got != old_hex:
            raise SystemExit(f"Site mismatch at {addr:#x} ({note}): got {got}, expected {old_hex}")
    for addr, ln, exp_hex, note in GUARDS_SPEC:
        got = raw[addr - BASE:addr - BASE + ln].hex()
        if got != exp_hex:
            raise SystemExit(f"Guard mismatch at {addr:#x} ({note}): got {got}, expected {exp_hex}")


def hx4(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def hx16(b: bytes) -> str:
    padded = list(b) + [0] * (16 - len(b))
    return ", ".join(f"0x{x:02x}" for x in padded)


def write_outputs() -> None:
    design = {
        "schema_version": 1,
        "design": "awb_fx2_a7r5_v1",
        "build": "a7r5_400",
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "title": "FX2-style AWB Priority tuning (White +97, Ambience -1, cpapp-b.bin consumer; volatile DMA RAM only)",
        "kind": "ram_words",
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical hardware",
        "artifact": "cpapp-b.bin, RAM only (load base 0x108000)",
        "cpapp_sha256": EXPECTED_CPAPP_SHA256,
        "persistent_writes": False,
        "cave_bytes": 0,
        "apply_order": [f"0x{a:x}" for a, *_ in SITES_SPEC],
        "putback_order": [f"0x{a:x}" for a, *_ in reversed(SITES_SPEC)],
        "sites": [
            {
                "ram_address": f"0x{addr:x}",
                "file_off": f"0x{addr - BASE:x}",
                "len": 4,
                "old": old_hex,
                "new": new_hex,
                "note": note,
            }
            for addr, old_hex, new_hex, note in SITES_SPEC
        ],
        "guards": [
            {
                "ram_address": f"0x{addr:x}",
                "file_off": f"0x{addr - BASE:x}",
                "len": ln,
                "bytes": exp_hex,
                "note": note,
            }
            for addr, ln, exp_hex, note in GUARDS_SPEC
        ],
        "summary": {
            "sites": len(SITES_SPEC),
            "bytes": len(SITES_SPEC) * 4,
            "consumer": "0x24ade8..0x24ae12 (fp=0 Standard untouched; fp=1 Ambience -1; fp=2 White +97)",
        },
    }
    DESIGN_OUT.parent.mkdir(parents=True, exist_ok=True)
    with DESIGN_OUT.open("w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(design, indent=1) + "\n")

    hdr = [
        "/* SPDX-License-Identifier: GPL-3.0-only */",
        "/* Generated by modding/a7r5/gen_awb_fx2_a7r5.py. Do not edit. */",
        f"/* cpapp-b.bin {EXPECTED_CPAPP_SHA256[:16]}... (ILCE-7RM5 / A7R V, firmware 4.00, load base 0x108000). */",
        "/* OFFLINE-EMULATED ONLY — not yet tested on physical hardware. */",
        '#define WORDS_DESIGN "awb_fx2_a7r5_v1"',
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "static const struct ram_word ram_words[] = {",
    ]
    for addr, old_hex, new_hex, note in SITES_SPEC:
        hdr.append(f"    {{ 0x{addr:x}, {{ {hx4(bytes.fromhex(old_hex))} }}, {{ {hx4(bytes.fromhex(new_hex))} }} }}, /* {note} */")
    hdr.extend([
        "};",
        "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
        "static const struct ram_guard ram_guards[] = {",
    ])
    for addr, ln, exp_hex, note in GUARDS_SPEC:
        hdr.append(f"    {{ 0x{addr:x}, {ln}, {{ {hx16(bytes.fromhex(exp_hex))} }} }}, /* {note} */")
    hdr.append("};")
    with HEADER_OUT.open("w", encoding="utf8", newline="\n") as f:
        f.write("\n".join(hdr) + "\n")


def main() -> None:
    cp_path = _find_cpapp(sys.argv[1] if len(sys.argv) > 1 else None)
    verify_layout_and_binary(cp_path)
    write_outputs()
    print(f"Wrote {DESIGN_OUT.name} and {HEADER_OUT.name} (cpapp verified={cp_path is not None})")


if __name__ == "__main__":
    main()
