#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Based on Arcane Lantern's work (https://github.com/ArcaneLantern): the level 16/17 word-step format of helper/readcheck.c.
"""Generate lens_af_bypass_a7r5_v1 design JSON and expected_words_lens_af_bypass_a7r5_v1.h for A7R V 4.00 (LA16 / LA17).

Erlla Method 05 non-Sony lens AF capability filter bypass in cpapp-b.bin:
  - info7 entry 0x3f4d84 calls table lookup 0xa62efe -> setter 0xa6bca0 -> getter 0xa6bce2 -> filter 0xa6bcee.
  - Getter 0xa6bce2 normally loads flag byte [0x19ce5b1] (set when (lens_id >> 14) > 2 && (lens_id & 0xfff) != 0xfff).
  - Single 4-byte patch at 0xa6bce2 (`movw r0, #0xe5b1` -> `movs r0, #0; bx lr`) makes getter always return 0,
    disabling the 0x3f3 capability bitmask in 0xa6bcee without touching any other caller or flash setting.
0 B cave, 0 B flash/settings writes, volatile coprocessor RAM only (cold boot restores stock).
OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Usage:
  python -I gen_lens_af_bypass_a7r5.py [<cpapp-b.bin 4.00>]
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1]
DESIGN_OUT = TOOLS / "modding/designs/lens_af_bypass_a7r5_v1.json"
HEADER_OUT = TOOLS / "camera_tests/CT6_memory_read_check/helper/expected_words_lens_af_bypass_a7r5_v1.h"

BASE = 0x108000
EXPECTED_CPAPP_SHA256 = "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8"

# Single atomic 4-byte write inside cache line 0xa6bcc0..0xa6bcff (cl_off = 0x22..0x25).
SITES_SPEC = [
    (0x00A6BCE2, "4ef2b150", "00207047",
     "Erlla Method 05 filter getter 0xa6bce2: movw r0, #0xe5b1 -> movs r0, #0; bx lr"),
]

GUARDS_SPEC = [
    (0x00A6BCD2, 16, "022a88bf0123184000e0012008707047",
     "Erlla Method 05 filter setter tail ((lens_id >> 14) > 2) immediately before 0xa6bce2 (cl_off=18..33)"),
    (0x00A6BCE6, 16, "c0f29c1000787047014611f8012f4b78",
     "Erlla Method 05 getter tail + 0xa6bcee filter prologue immediately after 0xa6bce2 (cl_off=38..53)"),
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
        assert addr % 2 == 0, f"unaligned Thumb site {addr:#x}"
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
        "design": "lens_af_bypass_a7r5_v1",
        "build": "a7r5_400",
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "title": "Erlla Method 05 lens AF bypass (cpapp-b.bin single getter word 0xa6bce2 -> return 0; volatile DMA RAM only)",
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
            "classifier": "0xa6bca0 ((lens_id >> 14) > 2 && (lens_id & 0xfff) != 0xfff -> 0x19ce5b1)",
            "getter": "0xa6bce2 (patched to movs r0, #0; bx lr)",
            "filter": "0xa6bcee (0x3f3 capability bitmask when getter returns 1)",
            "info7": "0x3f4d84 (lookup 0xa62efe -> 0xa6bca0 -> 0xa6bce2 -> 0xa6bcee)",
        },
    }
    DESIGN_OUT.parent.mkdir(parents=True, exist_ok=True)
    with DESIGN_OUT.open("w", encoding="utf8", newline="\n") as f:
        f.write(json.dumps(design, indent=1) + "\n")

    hdr = [
        "/* SPDX-License-Identifier: GPL-3.0-only */",
        "/* Generated by modding/a7r5/gen_lens_af_bypass_a7r5.py. Do not edit. */",
        f"/* cpapp-b.bin {EXPECTED_CPAPP_SHA256[:16]}... (ILCE-7RM5 / A7R V, firmware 4.00, load base 0x108000). */",
        "/* OFFLINE-EMULATED ONLY — not yet tested on physical hardware. */",
        '#define WORDS_DESIGN "lens_af_bypass_a7r5_v1"',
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
