#!/usr/bin/env python3
"""Build nrmenu_a7r5_v1: freestanding v2 async PB_BLOCK, design JSON, PB_H header, and .so helpers for A7R V 4.00.

Requires ziglang (compile freestanding AArch64 code block and NR36/NR37/NR38 helpers) and pyelftools.
OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Usage:
  python build_nrmenu_a7r5.py [--appfw PATH] [--compile]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parents[5]
HERE = Path(__file__).resolve().parent
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
SRC = HERE / "nr_menu_a7r5.c"
PB_C = CT6 / "helper/readcheck.c"
DESIGN_OUT = ROOT / "windows/tools/modding/designs/nrmenu_a7r5_v1.json"
CONTRIB_DESIGN_OUT = HERE / "nrmenu_a7r5_v1.json"
HEADER_OUT = CT6 / "helper/expected_pb_nrmenu_a7r5_v1.h"

APPFW_SHA256 = "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"
CPAPP_SHA256 = "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8"
LIBOBJ_SHA256 = "0d0be8f1e48b3c74330f9afab698ac352b3c2a922f7231ffc836591529a9fdf9"
RW_DELTA = 0x10000

# Forbidden Sony setter/commit/getter/avail/cond targets & strings that must never appear inside PB_BLOCK:
FORBIDDEN_U32 = (0x01C5FE6C, 0x01C0F4CC, 0x01C82390, 0x01C96E48, 0x01C0F30C)
FORBIDDEN_STRINGS = (b"/dev/pcidma", b"/setting/mode", b"ld.so.preload")

# seg0 (PT_LOAD[0], file_off == VA) guards:
S0_GUARDS = [
    (0x0000000, 16, bytes.fromhex("7f454c46020101030000000000000000"), "ELF64 header magic"),
    (0x3EFE69C, 16, bytes.fromhex("07000000546400020900000034000000"), "Custom Key Tab 0 header & group 0x34 pre-guard"),
    (0x3EFE6B4,  8, bytes.fromhex("8305000001010000"),                 "Custom Key Tab 0 group 0x34 slot 0 data_idx 0x583"),
    (0x3F83FB4,  8, bytes.fromhex("0000000017080000"),                 "row 0 (0xcce) val 0 & setting 0x817 guard"),
    (0x3F84034,  8, bytes.fromhex("0100000017080000"),                 "row 1 (0xccf) val 1 & setting 0x817 guard"),
    (0x3F840B4,  8, bytes.fromhex("0200000017080000"),                 "row 2 (0xcd0) val 2 & setting 0x817 guard"),
    (0x3F84134,  8, bytes.fromhex("0300000017080000"),                 "row 3 (0xcd1) val 3 & setting 0x817 guard"),
    (0x3F841B4,  8, bytes.fromhex("0400000017080000"),                 "row 4 (0xcd2) val 4 & setting 0x817 guard"),
    (0x2493C14, 16, bytes.fromhex("00e001511fdc1f71e0879f1ac0035fd6"), "2560p fn1 pre-guard (is_fhd)"),
    (0x2493C34, 16, bytes.fromhex("e10982521f00016be0879f1ac0035fd6"), "2560p fn1 post-guard (is_6k)"),
    (0x2DBF968, 16, bytes.fromhex("e3df81522080437a2000805209010054"), "2560p fn2 pre-guard"),
    (0x2DBF97C,  4, bytes.fromhex("00e08152"),                         "2560p fn2 middle-guard (mov w0, #0xf00)"),
    (0x2DBF984, 16, bytes.fromhex("e0079f1a00080011c0035fd660008052"), "2560p fn2 post-guard"),
]

# seg0 patches: Custom Key Tab 0 group 0x34 slot 13 (data index 0x43f = 1087; disjoint from big6 slot 7 & dsqmenu)
# + rows 0xcce..0xcd2 col-16 + 2560p playback classifier
S0_PATCHES = [
    (0x3EFF520, "00000000", "3f040000", "custom-key Tab 0 group 0x34 slot 13: data index 0x43f (Video NR)"),
    (0x3EFF604, "0000",     "0101",     "custom-key Tab 0 group 0x34 slot 13: col-16 key types 8 & 9 (stills)"),
    (0x3EFF609, "00",       "01",       "custom-key Tab 0 group 0x34 slot 13: col-16 key type 0xd (stills)"),
    (0x3EFF60A, "0000",     "0101",     "custom-key Tab 0 group 0x34 slot 13: col-16 key types 0xe & 0xf (movie)"),
    (0x3EFF60F, "00",       "01",       "custom-key Tab 0 group 0x34 slot 13: col-16 key type 0x13 (movie)"),
    (0x3EFE6B0, "0d000000", "0e000000", "custom-key Tab 0 group 0x34 item count 13 -> 14 (written last)"),
    (0x3F83FE4, "0000",     "0100",     "row 0 (0xcce) +0x64 col-16 flag 0 -> 1"),
    (0x3F84064, "0000",     "0100",     "row 1 (0xccf) +0x64 col-16 flag 0 -> 1"),
    (0x3F840E4, "0000",     "0100",     "row 2 (0xcd0) +0x64 col-16 flag 0 -> 1"),
    (0x3F84164, "0000",     "0100",     "row 3 (0xcd1) +0x64 col-16 flag 0 -> 1"),
    (0x3F841E4, "0000",     "0100",     "row 4 (0xcd2) +0x64 col-16 flag 0 -> 1"),
    (0x2493C24, "1fc02171", "00c02151", "2560p fn1: cmp w0, #0x870 -> sub w0, w0, #0x870"),
    (0x2493C28, "e0179f1a", "1f400671", "2560p fn1: cset w0, eq -> cmp w0, #0x190"),
    (0x2493C2C, "c0035fd6", "fcffff17", "2560p fn1: ret -> b 0x2493c1c (cset w0, ls; ret)"),
    (0x2493C30, "00c42151", "00042851", "2560p fn1: sub w0, w0, #0x871 -> sub w0, w0, #0xa01"),
    (0x2DBF978, "5fc02171", "5f002871", "2560p fn2: cmp w2, #0x870 -> cmp w2, #0xa00"),
    (0x2DBF980, "2000407a", "2090407a", "2560p fn2: ccmp w1, w0, #0, eq -> ccmp w1, w0, #0, ls"),
]

# M-label slots in seg0 (kind = 2; written in RAM by label_make() on first menu open, restored to file bytes on putback)
S0_LABELS = [
    (0x3F83F88, "d0631c02", "row 0 (0xcce) +0x08 (text) -> Stock NR"),
    (0x3F83F90, "ce631c02", "row 0 (0xcce) +0x10 (help) -> Stock NR"),
    (0x3F84008, "d2631c02", "row 1 (0xccf) +0x08 (text) -> NR Off"),
    (0x3F84010, "ce631c02", "row 1 (0xccf) +0x10 (help) -> NR Off"),
    (0x3F84088, "d4631c02", "row 2 (0xcd0) +0x08 (text) -> NR+LIM Off"),
    (0x3F84090, "ce631c02", "row 2 (0xcd0) +0x10 (help) -> NR+LIM Off"),
    (0x3F84108, "d6631c02", "row 3 (0xcd1) +0x08 (text) -> 3DNR Off"),
    (0x3F84110, "ce631c02", "row 3 (0xcd1) +0x10 (help) -> 3DNR Off"),
    (0x3F84188, "d8631c02", "row 4 (0xcd2) +0x08 (text) -> Spatial Off"),
    (0x3F84190, "ce631c02", "row 4 (0xcd2) +0x10 (help) -> Spatial Off"),
]

# seg1 (PT_LOAD[1], file_off = VA - 0x10000): leaf 0x43f (1087, VA 0x585d44c)
DS_GUARDS = [
    (0x585D470, 4, bytes.fromhex("ed020000"),         "leaf 0x43f +0x24 menu page 0x2ed guard"),
    (0x585D4B0, 8, bytes.fromhex("ffffffff17080000"), "leaf 0x43f +0x64 setting 0x817 guard"),
]

DS_PATCHES = [
    (0x585D468, "0100002001000020", "db001602dc001602", "leaf 0x43f +0x1c press/release events 0x21600db/0x21600dc"),
    (0x585D474, "cf040000",         "d4000000",         "leaf 0x43f +0x28 key selector screen 0x4cf -> 0xd4"),
    (0x585D4A2, "000007000000",     "010005000000",     "leaf 0x43f +0x56 col-16 flag 0 -> 1 & +0x58 row count 7 -> 5"),
]

# Callback pointers in seg1: (va, old_target_in_appfw, sym_name, note)
PTR_SPECS = [
    (0x585D4C0, 0x01C5FE6C, "nr_cond",   "leaf 0x43f +0x74 cond (Custom Key vt(256)->vt(351))"),
    (0x585D4C8, 0x01C0F4CC, "nr_get",    "leaf 0x43f +0x7c getter"),
    (0x585D4D0, 0x01C82390, "nr_set",    "leaf 0x43f +0x84 setter"),
    (0x585D4D8, 0x01C96E48, "nr_commit", "leaf 0x43f +0x8c commit"),
    (0x585D4F8, 0x01C0F30C, "nr_avail",  "leaf 0x43f +0xac availability"),
    (0x5066428, 0x01C0F494, "nr_avail",  "row 0 (0xcce) inhibit"),
    (0x5066430, 0x01C0F45C, "nr_avail",  "row 1 (0xccf) inhibit"),
    (0x5066438, 0x01C0F424, "nr_avail",  "row 2 (0xcd0) inhibit"),
    (0x5066440, 0x01C0F3EC, "nr_avail",  "row 3 (0xcd1) inhibit"),
    (0x5066448, 0x01C0F3B4, "nr_avail",  "row 4 (0xcd2) inhibit"),
]

# event_container (0x75460a0): remap unused donor mid 121 (col16=0) events 0x21600db / 0x21600dc -> 1068
TREES = [
    (0x75460A0, 0x21600DB, 121, 1068, "event->group: press 0x21600db -> Video NR group 1068"),
    (0x75460A0, 0x21600DC, 121, 1068, "event->group: release 0x21600dc -> Video NR group 1068"),
]


def compile_block() -> tuple[bytes, dict[str, int]]:
    zig = [sys.executable, "-m", "ziglang"]
    lds = (
        "ENTRY(nr_get)\nSECTIONS {\n  . = 0;\n  .text : { *(.text.0hdr) *(.text*) *(.rodata*) }\n"
        "  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.data*) *(.bss*) *(.got*) }\n}\n"
    )
    cflags = [
        "-target", "aarch64-linux-gnu", "-Oz", "-ffreestanding", "-fno-builtin", "-fno-stack-protector",
        "-fPIE", "-fno-plt", "-ffixed-x18", "-mgeneral-regs-only", "-fno-asynchronous-unwind-tables",
        "-ffunction-sections", "-Wall", "-Wextra", "-Werror",
    ]

    def build_once(offs: dict[str, int]) -> tuple[bytes, dict[str, int]]:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            src = tdp / "nr_menu_a7r5.c"
            src.write_bytes(SRC.read_bytes())
            (tdp / "link.ld").write_text(lds, encoding="ascii")
            obj, elf = tdp / "m.o", tdp / "m.elf"
            defs = [
                f"-DNR_E_AVAIL={offs['nr_avail']}u",
                f"-DNR_E_GET={offs['nr_get']}u",
                f"-DNR_E_SET={offs['nr_set']}u",
                f"-DNR_E_COMMIT={offs['nr_commit']}u",
                f"-DNR_E_COND={offs['nr_cond']}u",
            ]
            subprocess.run(zig + ["cc"] + cflags + defs + ["-c", str(src), "-o", str(obj)], check=True)
            subprocess.run(
                zig + ["cc", "-target", "aarch64-linux-gnu", "-nostdlib", "-static", "-Wl,-e,nr_get", "-Wl,-T," + str(tdp / "link.ld"), str(obj), "-o", str(elf)],
                check=True,
            )
            ef = ELFFile(io.BytesIO(elf.read_bytes()))
            text = ef.get_section_by_name(".text")
            symtab = ef.get_section_by_name(".symtab")
            sym = {
                s.name: s["st_value"]
                for s in symtab.iter_symbols()
                if s.name in ("nr_avail", "nr_get", "nr_set", "nr_commit", "nr_cond")
            }
            return text.data(), sym

    _, s1 = build_once({k: 0 for k in ("nr_avail", "nr_get", "nr_set", "nr_commit", "nr_cond")})
    blob, sym = build_once(s1)
    assert all(sym[k] == s1[k] for k in ("nr_avail", "nr_get", "nr_set", "nr_commit", "nr_cond"))
    for fu in FORBIDDEN_U32:
        if struct.pack("<I", fu) in blob:
            raise SystemExit(f"Forbidden Sony callback 0x{fu:x} found inside compiled block")
    for fs in FORBIDDEN_STRINGS:
        if fs in blob:
            raise SystemExit(f"Forbidden string {fs!r} found inside compiled block")
    return blob, sym


def verify_disjoint_from_other_appfw_designs() -> None:
    ours = (
        [(va, va + len(bytes.fromhex(o)), hex(va)) for va, o, _, _ in S0_PATCHES]
        + [(va, va + 4, hex(va)) for va, _, _ in S0_LABELS]
        + [(va - RW_DELTA, va - RW_DELTA + len(bytes.fromhex(o)), hex(va)) for va, o, _, _ in DS_PATCHES]
        + [(va - RW_DELTA, va - RW_DELTA + 8, hex(va)) for va, *_ in PTR_SPECS]
    )
    for jf in sorted((ROOT / "windows/tools/modding/designs").glob("*.json")):
        if jf == DESIGN_OUT:
            continue
        other = json.loads(jf.read_text(encoding="utf8"))
        other_spans = []
        for key in ("patches", "s0_patches", "ds_patches", "label_slots"):
            for it in other.get(key, []):
                if not isinstance(it, dict):
                    continue
                if it.get("binary", "appFw.so") != "appFw.so":
                    continue
                if "file_off" not in it:
                    continue
                off = int(it["file_off"], 16)
                ln = len(bytes.fromhex(it["old"])) if isinstance(it.get("old"), str) else int(it.get("length", 4))
                other_spans.append((off, off + ln, jf.name))
        for os_, oe, ova in ours:
            for ds, de, name in other_spans:
                if os_ < de and ds < oe:
                    raise SystemExit(f"Range overlap between nrmenu {ova} and {name}")


def verify_against_appfw(appfw_path: Path | None) -> None:
    s0_patch_ranges = (
        [(va, va + len(bytes.fromhex(o)), n) for va, o, _, n in S0_PATCHES]
        + [(va, va + 4, n) for va, _, n in S0_LABELS]
    )
    for go, gl, _, gn in S0_GUARDS:
        for po, pe, pn in s0_patch_ranges:
            if go < pe and po < go + gl:
                raise SystemExit(f"seg0 guard {go:#x} ({gn}) overlaps {pn}")
    ds_patch_ranges = (
        [(va, va + len(bytes.fromhex(o)), n) for va, o, _, n in DS_PATCHES]
        + [(va, va + 8, n) for va, *_, n in PTR_SPECS]
    )
    for go, gl, _, gn in DS_GUARDS:
        for po, pe, pn in ds_patch_ranges:
            if go < pe and po < go + gl:
                raise SystemExit(f"seg1 guard {go:#x} ({gn}) overlaps {pn}")
    if appfw_path is None:
        return
    raw = appfw_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != APPFW_SHA256:
        raise SystemExit(f"appFw.so SHA-256 mismatch: got {sha}, expected {APPFW_SHA256}")
    ef = ELFFile(io.BytesIO(raw))
    rels = {}
    for rel in ef.get_section_by_name(".rela.dyn").iter_relocations():
        if rel["r_info_type"] == 1027:
            rels[rel["r_offset"]] = rel["r_addend"]
    for off, length, expected, note in S0_GUARDS:
        if raw[off:off + length] != expected:
            raise SystemExit(f"seg0 guard mismatch at {off:#x} ({note})")
    for va, old_h, _, note in S0_PATCHES:
        ob = bytes.fromhex(old_h)
        if raw[va:va + len(ob)] != ob:
            raise SystemExit(f"seg0 site mismatch at {va:#x} ({note})")
    for va, old_h, note in S0_LABELS:
        ob = bytes.fromhex(old_h)
        if raw[va:va + 4] != ob:
            raise SystemExit(f"label mismatch at {va:#x} ({note})")
    for va, length, expected, note in DS_GUARDS:
        fo = va - RW_DELTA
        if raw[fo:fo + length] != expected:
            raise SystemExit(f"seg1 guard mismatch at {va:#x} ({note})")
    for va, old_h, _, note in DS_PATCHES:
        fo, ob = va - RW_DELTA, bytes.fromhex(old_h)
        if raw[fo:fo + len(ob)] != ob:
            raise SystemExit(f"seg1 site mismatch at {va:#x} ({note})")
    for va, old_t, _, note in PTR_SPECS:
        got = rels.get(va)
        if got != old_t:
            raise SystemExit(f"ptr reloc mismatch at {va:#x} ({note}): got {got}, expected {old_t:#x}")


def fmt16(b: bytes) -> str:
    arr = list(b) + [0] * (16 - len(b))
    return "{ " + ", ".join(f"0x{x:02x}" for x in arr) + " }"


def write_outputs(blob: bytes, sym: dict[str, int]) -> str:
    design = {
        "schema_version": 1,
        "design": "nrmenu_a7r5_v1",
        "build": "a7r5_400",
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "title": "RAM-only Video NR native menu + Custom Key + 2560p playback classifier (v2 async, volatile RAM)",
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical hardware",
        "target_library": "appFw.so",
        "persistent_writes": False,
        "artifact_sha256": {
            "appFw.so": APPFW_SHA256,
            "libObj.so": LIBOBJ_SHA256,
            "cpapp-b.bin": CPAPP_SHA256,
        },
        "custom_key": {
            "tab": 0,
            "group_index": 1,
            "group_id": "0x34",
            "slot": 13,
            "data_index": "0x43f",
            "col_index": 16,
            "disjoint_from": ["big6_a7r5_v1 (slot 7 @ 0x3efee78)", "dsqmenu_v7_a7r5_v3 (0x3f0a6e8)"],
        },
        "coprocessor_lines": {
            "nrv_line": "0x1f39f00",
            "nrv_word_index": 2,
            "nrv_ram_address": "0x1f39f08",
            "nrs_line": "0x1f39f00",
            "nrs_word_index": 0,
            "nrs_ram_address": "0x1f39f00",
            "guarded_adjacent_words": [1, 3],
            "states": [
                {"alias": "0xcce", "label": "Stock NR",    "nrv": "0x00000000", "nrs": "0x00000000"},
                {"alias": "0xccf", "label": "NR Off",      "nrv": "0x00010000", "nrs": "0x00000100"},
                {"alias": "0xcd0", "label": "NR+LIM Off",  "nrv": "0x00010000", "nrs": "0x01000100"},
                {"alias": "0xcd1", "label": "3DNR Off",    "nrv": "0x00010000", "nrs": "0x00000000"},
                {"alias": "0xcd2", "label": "Spatial Off", "nrv": "0x00000000", "nrs": "0x00000100"},
            ],
        },
        "s0_guards": [
            {"file_off": f"0x{off:x}", "va": f"0x{off:x}", "length": length, "bytes": exp.hex(), "note": note}
            for off, length, exp, note in S0_GUARDS
        ],
        "s0_patches": [
            {"file_off": f"0x{va:x}", "va": f"0x{va:x}", "old": o, "new": n, "note": note}
            for va, o, n, note in S0_PATCHES
        ],
        "label_slots": [
            {"file_off": f"0x{va:x}", "va": f"0x{va:x}", "old": o, "note": note}
            for va, o, note in S0_LABELS
        ],
        "ds_guards": [
            {"file_off": f"0x{va - RW_DELTA:x}", "va": f"0x{va:x}", "length": length, "bytes": exp.hex(), "note": note}
            for va, length, exp, note in DS_GUARDS
        ],
        "ds_patches": [
            {"file_off": f"0x{va - RW_DELTA:x}", "va": f"0x{va:x}", "old": o, "new": n, "note": note}
            for va, o, n, note in DS_PATCHES
        ],
        "ptrs": [
            {"file_off": f"0x{va - RW_DELTA:x}", "va": f"0x{va:x}", "old_target": f"0x{ot:x}", "symbol": s, "block_off": f"0x{sym[s]:x}", "note": note}
            for va, ot, s, note in PTR_SPECS
        ],
        "trees": [
            {"container_va": f"0x{c:x}", "key": f"0x{k:x}", "old_group": old_g, "new_group": new_g, "note": note}
            for c, k, old_g, new_g, note in TREES
        ],
        "block": {
            "magic": "0x41354e52",
            "bytes": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
            "entries": {k: f"0x{sym[k]:x}" for k in ("nr_avail", "nr_get", "nr_set", "nr_commit", "nr_cond")},
            "image": blob.hex(),
        },
    }
    txt = json.dumps(design, indent=1) + "\n"
    build_id = hashlib.md5(txt.encode("utf8")).hexdigest()
    design["build_id"] = build_id
    txt = json.dumps(design, indent=1) + "\n"
    DESIGN_OUT.write_text(txt, encoding="utf8")
    CONTRIB_DESIGN_OUT.write_text(txt, encoding="utf8")

    s0_rows = [
        f"    {{ 0x{off:x}, {length}, 0, {fmt16(exp)}, {fmt16(b'')} }},"
        for off, length, exp, _ in S0_GUARDS
    ] + [
        f"    {{ 0x{va:x}, {len(bytes.fromhex(o))}, 1, {fmt16(bytes.fromhex(o))}, {fmt16(bytes.fromhex(n))} }},"
        for va, o, n, _ in S0_PATCHES
    ] + [
        f"    {{ 0x{va:x}, 4, 2, {fmt16(bytes.fromhex(o))}, {fmt16(b'')} }},"
        for va, o, _ in S0_LABELS
    ]

    ds_rows = [
        f"    {{ 0x{va:x}, {length}, 0, {fmt16(exp)}, {fmt16(b'')} }},"
        for va, length, exp, _ in DS_GUARDS
    ] + [
        f"    {{ 0x{va:x}, {len(bytes.fromhex(o))}, 1, {fmt16(bytes.fromhex(o))}, {fmt16(bytes.fromhex(n))} }},"
        for va, o, n, _ in DS_PATCHES
    ]
    ds_foff = [f"0x{va - RW_DELTA:x}" for va, *_ in DS_GUARDS] + [f"0x{va - RW_DELTA:x}" for va, *_ in DS_PATCHES]
    ptr_rows = [f"    {{ 0x{va:x}, 0x{va - RW_DELTA:x}, 0x{ot:x}, 0x{sym[s]:x} }}," for va, ot, s, _ in PTR_SPECS]
    tree_rows = [f"    {{ 0x{c:x}, {k}, {old_g}, {new_g} }}," for c, k, old_g, new_g, _ in TREES]
    blk_rows = [
        "    " + ", ".join(f"0x{b:02x}" for b in blob[i:i + 16]) + ","
        for i in range(0, len(blob), 16)
    ]

    hdr = "\n".join([
        "/* Generated by windows/tools/modding/a7r5/nrmenu/build_nrmenu_a7r5.py. Do not edit. */",
        "/* OFFLINE-EMULATED ONLY -- not yet tested on physical hardware. */",
        '#define PB_DESIGN "nrmenu_a7r5_v1"',
        '#define PB_LIB "appFw.so"',
        f'#define PB_BUILD "{build_id}"',
        f"#define PB_N_S0 {len(s0_rows)}",
        f"#define PB_N_DS {len(ds_rows)}",
        f"#define PB_N_PTR {len(ptr_rows)}",
        f"#define PB_N_TREE {len(tree_rows)}",
        "#define PB_MAX 64",
        f"static const struct pb_site pb_s0[{len(s0_rows)}] = {{",
        *s0_rows,
        "};",
        f"static const struct pb_site pb_ds[{len(ds_rows)}] = {{",
        *ds_rows,
        "};",
        f"static const volatile u32 pb_ds_foff[{len(ds_rows)}] = {{ " + ", ".join(ds_foff) + " };",
        f"static const struct pb_ptr pb_ptr[{len(ptr_rows)}] = {{",
        *ptr_rows,
        "};",
        f"static const volatile struct pb_treev pb_trees[{len(tree_rows)}] = {{",
        *tree_rows,
        "};",
        f"#define PB_BLOCK_BYTES {len(blob)}UL",
        f"static const u8 pb_block[{len(blob)}] = {{",
        *blk_rows,
        "};",
        "",
    ])
    HEADER_OUT.write_text(hdr, encoding="utf8")
    return build_id


def compile_libs() -> None:
    common = [
        sys.executable, "-m", "ziglang", "cc",
        "-target", "aarch64-linux-gnu", "-std=gnu11", "-O1",
        "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector",
        "-fno-builtin", "-fno-asynchronous-unwind-tables",
        "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now", "-Wl,-z,noexecstack",
        "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    for lvl in (36, 37, 38):
        out_so = CT6 / "helper_a7r5" / f"libJit_a7r5_NR{lvl}.so"
        subprocess.run(
            common + [
                f"-DLEVEL={lvl}",
                '-DPB_H="expected_pb_nrmenu_a7r5_v1.h"',
                "-I", str(CT6 / "helper"),
                str(PB_C),
                "-o", str(out_so),
            ],
            check=True,
        )
        sz = out_so.stat().st_size
        assert sz <= 65520, f"{out_so.name} exceeds 65520 B: {sz}"
        sha = hashlib.sha256(out_so.read_bytes()).hexdigest()
        print(f"{sha} {sz} {out_so.name}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build nrmenu_a7r5_v1 design JSON, PB_H header, and .so helpers.")
    ap.add_argument("--appfw", type=Path, default=None, help="Optional unpacked A7R V 4.00 appFw.so path")
    ap.add_argument("--compile", action="store_true", help="Compile libJit_a7r5_NR{36,37,38}.so")
    args = ap.parse_args()

    appfw_p = args.appfw or (Path(os.environ["A7RV_APPFW"]) if os.environ.get("A7RV_APPFW") else None)
    if appfw_p is None and os.environ.get("A7RV_FW"):
        cand = Path(os.environ["A7RV_FW"]) / "nflasha15_unpacked/lib/appFw.so"
        if cand.is_file():
            appfw_p = cand
    verify_disjoint_from_other_appfw_designs()
    verify_against_appfw(appfw_p)
    blob, sym = compile_block()
    build_id = write_outputs(blob, sym)
    print(f"Wrote {DESIGN_OUT.relative_to(ROOT)} and {HEADER_OUT.relative_to(ROOT)} (block={len(blob)} B, build_id={build_id})")
    if args.compile:
        compile_libs()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
