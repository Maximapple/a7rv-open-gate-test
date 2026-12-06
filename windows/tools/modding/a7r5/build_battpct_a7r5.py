#!/usr/bin/env python3
"""Generate battpct_a7r5_v1 design JSON, PB_H C header, and P36/P37/P38 ELF helpers for A7R V 4.00.

Unlocks third-party / non-InfoLITHIUM battery percentage display and skips repeated
caution popups (#0x462) by patching the 12 local NG-dependent percentage suppression
checks and 4 accepted-caution reads in appFw.so PT_LOAD[0] (volatile RAM only,
OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DESIGN_OUT = ROOT / "windows/tools/modding/designs/battpct_a7r5_v1.json"
CT6_DIR = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_DIR = CT6_DIR / "helper"
HELPER_A7R5_DIR = CT6_DIR / "helper_a7r5"
HEADER_OUT = HELPER_DIR / "expected_pb_battpct_a7r5_v1.h"

APPFW_SHA256 = "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"

# 16 sites in appFw.so PT_LOAD[0] (file offset == virtual address):
# - 12 percentage display sites (translator_battery_using, translator_battery_sub,
#   translator_battery_total_amount): force NG flag read -> mov wN, #0
# - 4 accepted-caution #0x462 read sites (after bl #0x28a7c08): force -> mov wN, #1
PATCHES = [
    ("PCT-using-1", 0x023DAF2C, "75804639", "15008052", "translator_battery_using::translate", "percentage_display: ldrb w21, [x3, #0x1a0] -> mov w21, #0"),
    ("PCT-using-2", 0x023DAFBC, "95224139", "15008052", "translator_battery_using::translate", "percentage_display: ldrb w21, [x20, #0x48] -> mov w21, #0"),
    ("PCT-sub-1", 0x023DB17C, "75804639", "15008052", "translator_battery_sub::translate", "percentage_display: ldrb w21, [x3, #0x1a0] -> mov w21, #0"),
    ("PCT-sub-2", 0x023DB1E8, "75204139", "15008052", "translator_battery_sub::translate", "percentage_display: ldrb w21, [x3, #0x48] -> mov w21, #0"),
    ("PCT-tot-1", 0x023DB44C, "80224139", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0x48] -> mov w0, #0"),
    ("PCT-tot-2", 0x023DB454, "80c24239", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0xb0] -> mov w0, #0"),
    ("PCT-tot-3", 0x023DB470, "80224139", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0x48] -> mov w0, #0"),
    ("PCT-tot-4", 0x023DB478, "81c24239", "01008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w1, [x20, #0xb0] -> mov w1, #0"),
    ("PCT-tot-5", 0x023DB4D4, "80224139", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0x48] -> mov w0, #0"),
    ("PCT-tot-6", 0x023DB538, "80224139", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0x48] -> mov w0, #0"),
    ("PCT-tot-7", 0x023DB634, "80224139", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0x48] -> mov w0, #0"),
    ("PCT-tot-8", 0x023DB644, "80c24239", "00008052", "translator_battery_total_amount::translate", "percentage_display: ldrb w0, [x20, #0xb0] -> mov w0, #0"),
    ("CTN-using", 0x01B6F2F8, "00004039", "20008052", "0x1b6f2cc", "using battery caution: ldrb w0, [x0] -> mov w0, #1"),
    ("CTN-sub", 0x01B6F36C, "00004039", "20008052", "0x1b6f340", "secondary battery caution: ldrb w0, [x0] -> mov w0, #1"),
    ("CTN-start-A", 0x020C96B8, "1c004039", "3c008052", "0x20c9698", "startup caution path A: ldrb w28, [x0] -> mov w28, #1"),
    ("CTN-start-B", 0x020C9B74, "1b004039", "3b008052", "0x20c9b58", "startup caution path B: ldrb w27, [x0] -> mov w27, #1"),
]

# Verification guards in appFw.so PT_LOAD[0] (strictly non-overlapping with PATCHES):
GUARDS = [
    (0x0000000, 16, bytes.fromhex("7f454c46020101030000000000000000"), "ELF64 header magic"),
    (0x1B6F2D4, 16, bytes.fromhex("f35301a9b3830091f40300aae00313aa"), "using battery caution pre-site guard"),
    (0x1B6F348, 16, bytes.fromhex("f35301a9b3830091f40300aae00313aa"), "secondary battery caution pre-site guard"),
    (0x20C96A0, 16, bytes.fromhex("e0d41f941c0040397c010034e00313aa"), "startup caution path A pre-site guard"),
    (0x20C9B5C, 16, bytes.fromhex("b1d31f941b0040391b010034e00313aa"), "startup caution path B pre-site guard"),
    (0x23DAF18, 16, bytes.fromhex("f40303aae1040054607841b9e0030035"), "translator_battery_using pre-site guard"),
    (0x23DB158, 16, bytes.fromhex("607841b9f35301a9f30301aaf51300f9"), "translator_battery_sub pre-site guard"),
    (0x23DB438, 16, bytes.fromhex("816a40b90000010b604a00b980008052"), "translator_battery_total_amount pre-site guard"),
]


def verify_layout_and_binary(appfw_path: Path | None) -> None:
    for go, gl, _, note in GUARDS:
        for pid, off, *_ in PATCHES:
            if go < off + 4 and off < go + gl:
                raise SystemExit(f"Guard 0x{go:x} ({note}) overlaps patch {pid} 0x{off:x}")
    if appfw_path is None:
        return
    raw = appfw_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != APPFW_SHA256:
        raise SystemExit(f"appFw.so SHA-256 mismatch: got {sha}, expected {APPFW_SHA256}")
    for off, length, expected, note in GUARDS:
        actual = raw[off:off + length]
        if actual != expected:
            raise SystemExit(f"Guard mismatch at 0x{off:x} ({note}): got {actual.hex()}, expected {expected.hex()}")
    for pid, off, old_h, _, _, _ in PATCHES:
        old_b = bytes.fromhex(old_h)
        actual = raw[off:off + len(old_b)]
        if actual != old_b:
            raise SystemExit(f"Site mismatch at 0x{off:x} ({pid}): got {actual.hex()}, expected {old_h}")


def fmt_c_bytes(data: bytes) -> str:
    padded = list(data) + [0] * (16 - len(data))
    return "{ " + ", ".join(f"0x{b:02x}" for b in padded) + " }"


def write_outputs(compile_so: bool = True) -> dict:
    design = {
        "schema_version": 1,
        "design": "battpct_a7r5_v1",
        "build": "a7r5_400",
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "title": "Non-InfoLITHIUM battery percentage and caution bypass (volatile RAM)",
        "status": "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE",
        "scope": "Local NG-dependent percentage suppression and four accepted-caution #0x462 reads only. No authentication, charging, temperature or shutdown patch.",
        "target_library": "appFw.so",
        "persistent_writes": False,
        "artifact_sha256": {
            "appFw.so": APPFW_SHA256,
        },
        "patches": [
            {
                "id": pid,
                "binary": "appFw.so",
                "kind": "code",
                "function": fn,
                "file_off": f"0x{off:x}",
                "va": f"0x{off:x}",
                "length": 4,
                "old": old_h,
                "new": new_h,
                "note": note,
            }
            for pid, off, old_h, new_h, fn, note in PATCHES
        ],
        "guards": [
            {
                "binary": "appFw.so",
                "file_off": f"0x{off:x}",
                "va": f"0x{off:x}",
                "length": length,
                "bytes": expected.hex(),
                "note": note,
            }
            for off, length, expected, note in GUARDS
        ],
    }
    build_id = hashlib.sha256(json.dumps(design, sort_keys=True).encode("utf-8")).hexdigest()[:32]
    design["build_id"] = build_id
    DESIGN_OUT.parent.mkdir(parents=True, exist_ok=True)
    DESIGN_OUT.write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")

    s0_entries = [
        f'    {{ 0x{off:x}, {length}, 0, {fmt_c_bytes(expected)}, {fmt_c_bytes(b"")} }}, /* {note} */'
        for off, length, expected, note in GUARDS
    ]
    for pid, off, old_h, new_h, _, _ in PATCHES:
        old_b = bytes.fromhex(old_h)
        new_b = bytes.fromhex(new_h)
        s0_entries.append(
            f"    {{ 0x{off:x}, {len(old_b)}, 1, {fmt_c_bytes(old_b)}, {fmt_c_bytes(new_b)} }}, /* {pid} */"
        )

    header = "\n".join([
        "/* Generated by windows/tools/modding/a7r5/build_battpct_a7r5.py. Do not edit. */",
        f"/* appFw.so {APPFW_SHA256[:16]}... (ILCE-7RM5 A7R V, firmware 4.00). */",
        '#define PB_DESIGN "battpct_a7r5_v1"',
        '#define PB_LIB "appFw.so"',
        f'#define PB_BUILD "{build_id}"',
        f"#define PB_N_S0 {len(s0_entries)}",
        "#define PB_N_DS 0",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        "#define PB_BLOCK_BYTES 0",
        "#define PB_MAX 32",
        f"static const struct pb_site pb_s0[{len(s0_entries)}] = {{",
        *s0_entries,
        "};",
        "static const struct pb_site pb_ds[1] = { { 0 } };",
        "static const u32 pb_ds_foff[1] = { 0 };",
        "static const struct pb_ptr pb_ptr[1] = { { 0 } };",
        "static const struct pb_treev pb_trees[1] = { { 0 } };",
        "static const u8 pb_block[1] = { 0 };",
        "",
    ])
    HEADER_OUT.write_text(header, encoding="utf8")

    pins = {}
    if compile_so:
        cc = [
            sys.executable,
            "-m",
            "ziglang",
            "cc",
            "-target",
            "aarch64-linux-gnu",
            "-std=gnu11",
            "-O1",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fPIC",
            "-shared",
            "-nostdlib",
            "-ffreestanding",
            "-fno-stack-protector",
            "-fno-builtin",
            "-fno-asynchronous-unwind-tables",
            "-Wl,-soname,libJit.so",
            "-Wl,--no-undefined",
            "-Wl,-z,now",
            "-g0",
            "-s",
            "-Wl,-z,max-page-size=4096",
        ]
        for lvl in (36, 37, 38):
            out = HELPER_A7R5_DIR / f"libJit_a7r5_P{lvl}.so"
            subprocess.run(
                cc + [f"-DLEVEL={lvl}", f'-DPB_H="{HEADER_PATH_NAME}"', "readcheck.c", "-o", str(out)],
                cwd=str(HELPER_DIR),
                check=True,
            )
            b = out.read_bytes()
            pins[f"P{lvl}"] = {"file": out.name, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b)}
    return {"build_id": build_id, "pins": pins}


HEADER_PATH_NAME = HEADER_OUT.name


def main() -> int:
    ap = argparse.ArgumentParser(description="Build battpct_a7r5_v1 design JSON, PB_H header, and P36/P37/P38 .so helpers.")
    ap.add_argument("--appfw", type=Path, default=None, help="Optional unpacked A7R V 4.00 appFw.so path for byte verification")
    ap.add_argument("--no-compile", action="store_true", help="Skip ziglang compilation of libJit_a7r5_P{36,37,38}.so")
    args = ap.parse_args()

    appfw_path = args.appfw or (Path(os.environ["A7RV_APPFW"]) if os.environ.get("A7RV_APPFW") else None)
    verify_layout_and_binary(appfw_path)
    res = write_outputs(compile_so=not args.no_compile)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
