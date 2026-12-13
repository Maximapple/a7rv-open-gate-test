#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build, pack, and emulate camid_a7r5_v1 (CI36-38) + camid_bkclamp_a7r5_v1 (CK36-38) for Sony ILCE-7RM5 (A7R V) 4.00.

Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

100% volatile RAM-only (zero flash, NVRAM, or Backup.bin writes). A cold boot (battery out 10s) restores stock.
Disjoint Cinema Pro Part 2 reservations (strictly disjoint from Part 1 SA and Part 3 CE/CB/BK):
  - Level prefixes: CI (5200: CI36/CI37/CI38), CK (5300: CK36/CK37/CK38)
  - RX cave (camid_bkclamp_a7r5_v1): 0x016B4010..0x016B8010 (dead .rela.dyn R_AARCH64_ABS64 records)
  - RW .bss slots (camid_bkclamp_a7r5_v1): 0x08E83A00..0x08E83B00 (SLOT_A +0x000, SLOT_B +0x008)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
import unicorn as uc_mod
import unicorn.arm64_const as A

HERE = Path(__file__).resolve().parent
MODDING_A7R5 = HERE.parent
MODDING = MODDING_A7R5.parent
TOOLS = MODDING.parent
ROOT = TOOLS.parent.parent
CT6 = TOOLS / "camera_tests" / "CT6_memory_read_check"
HELPER = CT6 / "helper"
HELPER_A7R5 = CT6 / "helper_a7r5"
DESIGNS = MODDING / "designs"

PB_C = HELPER / "readcheck.c"
PB_H_CAMID = HELPER / "expected_pb_camid_a7r5_v1.h"
PB_H_BK = HELPER / "expected_pb_camid_bkclamp_a7r5_v1.h"

APPFW_SHA256 = "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"
BUILD_TAG = "a7r5_400"

# ELF segment mapping constants (A7R V 4.00 appFw.so)
FOFF = 0x10000
FIRST_LOAD_END = 0x500FB70
DATA_VA_START = 0x5020048
RELA_DYN_OFF = 0x00010298

# Part 2 disjoint reservations (must match tests/test_collision_audit_a7rv.py)
PART2_RX_BASE = 0x016B4010
PART2_RX_LIMIT = 0x016B8010
PART2_RW_BASE = 0x08E83A00
PART2_RW_LIMIT = 0x08E83B00

# ---- camid_a7r5_v1 (CI36..38) anchors ----
NAME_CAMID = "camid_a7r5_v1"
COLUMN = 16  # ILCE-7RM5 product column (verified via MenuUtility + feature_manager + dsqmenu/big6)
SRC = 1
LEAF = 0x58893D8
LEAF_WORDS = 0x3A
ITEM_WORDS = 0x2C
REC_WORDS = 0x44
REC_STRIDE = 0x80
HALF = 16

ITEM_KEYS = {
    0xDA: "Cam ID + Reel# Settings",
    0xDB: "Camera ID",
    0xDC: "Reel Number",
    0xDD: "Camera Position",
}
REC_KEYS = {
    0xD9: "File Name Format",
    0xDB: "Camera ID",
    0xDD: "Camera Position",
}

PID_FN_FORMAT = 0x5C7
PRED_TABLE = 0x5557088
PRED_FN = 0x29051BC
ARRAY = 0x4A24C18
ARRAY_N = 5
SITE_SUPPORT = 0x4A24C19

VFN_TABLE = 0x5060E08
REC1_INH_FN = 0x1C3A5A4
REC1_INH_SITE = 0x1C3A5C0  # ldrb w20, [x0, #0x16] -> mov w20, #0
INH_GETTER = 0x28AC55C
STATE_BSS = 0x7F1EA76      # [0x7F1EA60 + 0x16]

# MenuUtility / feature_manager product-column verification anchors
ADDR_FEAT_MGR_UPDATE = 0x17FFBC0
ADDR_GET_PROD_ENUM = 0x28A06CC
ADDR_MENU_GET_COL = 0x1BCCEC4
ADDR_LEAF_VIS = 0x1BE0D7C
ADDR_ITEM_VIS = 0x1BE0E8C
ADDR_REC_VIS = 0x1BE1290
ADDR_REC_LOCKOUT_CHK = 0x1B543E8

# Skip both paths writing 0 (UNSETTLED) to property 0x35dd (BKID 0x02cf1895)
SKIP_REEL_SITES = (
    (0x33BE640, bytes.fromhex("61010054"), bytes.fromhex("0b000014"),
     "skip 0x35dd=0 UNSETTLED setter 1 (b.ne -> b #0x33be66c)",
     [(0x33BE62C, 16), (0x33BE644, 16), (0x33BEC3C, 4), (0x33BEC54, 4)]),
    (0x33C43C8, bytes.fromhex("c1010054"), bytes.fromhex("0e000014"),
     "skip 0x35dd=0 UNSETTLED setter 2 (b.ne -> b #0x33c4400)",
     [(0x33C43B4, 16), (0x33C43CC, 16), (0x33C4B90, 4), (0x33C4BC0, 4)]),
)

# ---- camid_bkclamp_a7r5_v1 (CK36..38) anchors ----
NAME_BK = "camid_bkclamp_a7r5_v1"
STUB = 0x16DB040
STUB_GOT = 0x598CE78
STUB_PAGE = 0x598C000
GOT_LO12 = 0xE78

THREAD_COPY = 0x35B884C
THREAD_TAIL = 0x35B8888
THREAD_CALL = 0x35B8898
THREAD_RET = 0x35B889C
WRAPPER = 0x35B88D8
WRAPPER_TAIL = 0x35B88E4
WRAPPER_RETS = (
    0x2FFBEA8,
    0x3012758,
    0x301330C,
    0x3025A5C,
    0x3025DD0,
)
DIRECT_SITES = (
    0x35B8A40, 0x35B8B84, 0x35B8B98, 0x35B8BF4, 0x35B8C50,
    0x35B9084, 0x35B9144, 0x35B9844, 0x35B9858, 0x35B986C,
    0x35B98B4, 0x35B98C8, 0x35BA540, 0x35BA868,
)

# Every persistent BKID unlocked or touched by Cam ID + Reel# on A7R V 4.00:
BKID_UPDATE_REQUIRED = 0x02CF1895  # 1B: 0=UNSETTLED, 1=RUNNING, 2=OFF(stock), 3=ON -> clamp !=2 to 2
BKID_NAMING          = 0x02CF029C  # 1B: 0=STANDARD(stock), 1=CamID+Reel# -> clamp !=0 to 0
BKID_CAMERA_ID       = 0x02CF1703  # 1B: 0..25 (A..Z), stock=0 ('A') -> clamp !=0 to 0
BKID_CAMERA_POS      = 0x02CF1704  # 1B: 0..2  (C/L/R), stock=0 ('C') -> clamp !=0 to 0
BKID_REC_AFTER       = 0x02CF18B0  # 1B: 0=stock -> clamp !=0 to 0
BKID_REEL            = 0x02CF1894  # 4B: u32 1..9999, stock=1 -> clamp !=1 to 1

SLOT_A_OFF = 0x000
SLOT_B_OFF = 0x008
PART2_RW_PAGE = PART2_RW_BASE & ~0xFFF
SLOT_A_LO12 = (PART2_RW_BASE & 0xFFF) + SLOT_A_OFF
SLOT_B_LO12 = (PART2_RW_BASE & 0xFFF) + SLOT_B_OFF
SLOT_A = PART2_RW_BASE + SLOT_A_OFF
SLOT_B = PART2_RW_BASE + SLOT_B_OFF

CAVE_START = PART2_RX_BASE
# 17 dead .rela.dyn ABS64 records * 24B = 408B (padded to 16B = 416B? No, must be multiple of 24B AND 16B: 18*24=432 = 27*16!)
CAVE_N_RELA = 18
CAVE_SIZE = CAVE_N_RELA * 24  # 432 bytes = 27 * 16 bytes, strictly inside 0x016B4010..0x016B8010

X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")
W = lambda n: getattr(A, f"UC_ARM64_REG_W{n}")


def resolve_appfw(explicit: Optional[str] = None) -> Path:
    candidates: List[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("A7RV_APPFW"):
        candidates.append(Path(os.environ["A7RV_APPFW"]))
    if os.environ.get("A7RV_FW"):
        fw = Path(os.environ["A7RV_FW"])
        candidates.append(fw / "nflasha15_unpacked/lib/appFw.so")
        candidates.append(fw / "lib/appFw.so")
        candidates.append(fw / "appFw.so")
    for c in candidates:
        if c.is_file():
            return c
    raise FileNotFoundError("A7R V 4.00 appFw.so not found; pass --appfw or set A7RV_APPFW / A7RV_FW")


def hx(b: bytes, n: int = 16) -> str:
    return ", ".join(f"0x{b[i]:02x}" if i < len(b) else "0x00" for i in range(n))


def parse_rela_dyn(z: bytes) -> Dict[int, Tuple[int, int]]:
    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    shstr = z[secs[si][4]:secs[si][4] + secs[si][5]]
    nm = lambda idx: shstr[idx:shstr.index(b"\0", idx)].decode("ascii", "replace")
    rela = next(s for s in secs if nm(s[0]) == ".rela.dyn")
    rel: Dict[int, Tuple[int, int]] = {}
    for o in range(rela[4], rela[4] + rela[5], 24):
        off, info, add = struct.unpack_from("<QQq", z, o)
        typ = info & 0xFFFFFFFF
        if typ:
            rel[off] = (typ, add)
    return rel


def u32(z: bytes, off: int) -> int:
    return struct.unpack_from("<I", z, off)[0]


def adrp(rd: int, pc: int, page: int) -> int:
    assert page % 0x1000 == 0
    imm = (page >> 12) - (pc >> 12)
    assert -(1 << 20) <= imm < (1 << 20)
    return 0x90000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | rd


def adr(rd: int, pc: int, to: int) -> int:
    d = to - pc
    assert -(1 << 20) <= d < (1 << 20)
    return 0x10000000 | ((d & 3) << 29) | (((d >> 2) & 0x7FFFF) << 5) | rd


def b_insn(pc: int, to: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 25) <= d < (1 << 25)
    return 0x14000000 | (d & 0x3FFFFFF)


def bcond(pc: int, to: int, cond: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0x54000000 | ((d & 0x7FFFF) << 5) | cond


def cbz(rt: int, pc: int, to: int, is64: bool = True) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return (0xB4000000 if is64 else 0x34000000) | ((d & 0x7FFFF) << 5) | rt


def tbnz64(rt: int, bit: int, pc: int, to: int) -> int:
    d = (to - pc) // 4
    assert 0 <= bit < 64 and (to - pc) % 4 == 0 and -(1 << 13) <= d < (1 << 13)
    b5 = (bit >> 5) & 1
    b40 = bit & 0x1F
    return 0x37000000 | (b5 << 31) | (b40 << 19) | ((d & 0x3FFF) << 5) | rt


def movz_w(rd: int, imm: int) -> int:
    assert 0 <= imm < 0x10000
    return 0x52800000 | (imm << 5) | rd


def movk_w16(rd: int, imm: int) -> int:
    assert 0 <= imm < 0x10000
    return 0x72A00000 | (imm << 5) | rd


def movk_x32(rd: int, imm: int) -> int:
    assert 0 <= imm < 0x10000
    return 0xF2C00000 | (imm << 5) | rd


def format_pb_header(
    comment: str,
    design: str,
    pb_build: str,
    s0: List[Tuple[int, int, int, bytes, bytes, str]],
    ds: List[Tuple[int, int, int, bytes, bytes, str]],
    ds_foff: List[int],
) -> str:
    h = [
        f"/* {comment} */",
        f'#define PB_DESIGN "{design}"',
        '#define PB_LIB "appFw.so"',
        f'#define PB_BUILD "{pb_build}"',
        f"#define PB_N_S0 {len(s0)}",
        f"#define PB_N_DS {len(ds)}",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        "static const struct pb_site pb_s0[PB_N_S0] = {",
    ]
    for off, n, k, st, ch, note in s0:
        h.append(f"    {{ 0x{off:08x}, {n}, {k}, {{ {hx(st)} }}, {{ {hx(ch)} }} }}, /* {note} */")
    h.append("};")
    if ds:
        h.append(f"static const struct pb_site pb_ds[{len(ds)}] = {{")
        for off, n, k, st, ch, note in ds:
            h.append(f"    {{ 0x{off:08x}, {n}, {k}, {{ {hx(st)} }}, {{ {hx(ch)} }} }}, /* {note} */")
        h.append("};")
        h.append(f"static const volatile u32 pb_ds_foff[{len(ds)}] = {{")
        h.append("    " + ", ".join(f"0x{f:x}" for f in ds_foff))
        h.append("};")
    else:
        h += [
            "static const struct pb_site pb_ds[1] = {",
            "    { 0, 0, 0, { 0 }, { 0 } },",
            "};",
            "static const volatile u32 pb_ds_foff[1] = { 0 };",
        ]
    h += [
        "static const struct pb_ptr pb_ptr[1] = {",
        "    { 0, 0, 0, 0 },",
        "};",
        "static const volatile struct pb_treev pb_trees[1] = {",
        "    { 0, 0, 0, 0 },",
        "};",
        "#define PB_BLOCK_BYTES 0UL",
        "static const u8 pb_block[1] = {",
        "    0,",
        "};",
    ]
    return "\n".join(h) + "\n"


def _guard_ds_span(z: bytes, rel: Dict[int, Tuple[int, int]], lo: int, hi: int, skip: List[Tuple[int, int]]) -> List[Tuple[int, int, int, bytes]]:
    """Split [lo, hi) in appFw.so data segment around relocated pointers and write sites (PB supports non-relocated kind=0 guards)."""
    out: List[Tuple[int, int, int, bytes]] = []
    pos = lo
    rels = sorted(r for r in rel if lo - 7 <= r < hi)
    for a, b in skip:
        assert all(r >= b or r + 8 <= a for r in rels), f"reloc overlaps skip {a:#x}..{b:#x}"
    cuts = sorted([(a, b, "skip") for a, b in skip] + [(r, r + 8, "rel") for r in rels])
    for a, b, _kind in cuts:
        if b <= lo or a >= hi:
            continue
        ca = max(a, lo)
        cb = min(b, hi)
        if pos < ca:
            p = pos
            while p < ca:
                step = min(16, ca - p)
                out.append((p, step, 0, z[p - FOFF:p - FOFF + step]))
                p += step
        pos = max(pos, cb)
    while pos < hi:
        step = min(16, hi - pos)
        out.append((pos, step, 0, z[pos - FOFF:pos - FOFF + step]))
        pos += step
    return out


def build_camid_artifacts(z: bytes) -> Tuple[str, dict]:
    assert hashlib.sha256(z).hexdigest() == APPFW_SHA256
    rel = parse_rela_dyn(z)
    fo = lambda va: va if va < DATA_VA_START else va - FOFF
    rd16 = lambda va: struct.unpack_from("<H", z, fo(va))[0]
    rd32 = lambda va: struct.unpack_from("<I", z, fo(va))[0]
    rd64 = lambda va: struct.unpack_from("<Q", z, fo(va))[0]

    # 1. Verify Leaf File Settings and hidden menu items (column 16)
    n_items = rd32(LEAF + 0x64)
    assert n_items == 8 and rd16(LEAF + LEAF_WORDS + 2 * COLUMN) == 1, "Leaf File Settings col 16 mismatch"
    items: Dict[int, int] = {}
    for k in range(n_items):
        ent = LEAF + 0x70 + 16 * k
        assert rel.get(ent + 8, (0, 0))[0] == 1027
        items[rd64(ent)] = rel[ent + 8][1]
    assert sorted(items) == list(range(0xD7, 0xDF))

    hidden = [k for k, p in items.items() if rd16(p + ITEM_WORDS + 2 * COLUMN) == 0]
    assert sorted(hidden) == sorted(ITEM_KEYS), [hex(k) for k in hidden]
    item_sites: List[Tuple[int, str]] = []
    for key in sorted(ITEM_KEYS):
        p = items[key]
        va = p + ITEM_WORDS + 2 * COLUMN
        assert rd16(va) == 0 and rd16(p + ITEM_WORDS + 2 * SRC) == 1
        assert all(r not in rel for r in range(va - 7, va + 2))
        item_sites.append((va, f"item {key:#x} {ITEM_KEYS[key]}"))

    # 2. Verify hidden choice records in .rodata (col 16 = 0, col 1 = 1)
    rec_sites: List[Tuple[int, str, int, int]] = []
    for key, p in sorted(items.items()):
        cnt = rd32(p + 0x54)
        arr = rel[p + 0x58][1] if cnt else 0
        for j in range(cnt):
            rec = arr + REC_STRIDE * j
            assert rec + REC_STRIDE <= FIRST_LOAD_END
            site = rec + REC_WORDS + 2 * COLUMN
            if rd16(site) == 0 and rd16(rec + REC_WORDS + 2 * SRC) == 1:
                assert key in REC_KEYS
                assert all(r not in rel for r in range(rec, rec + REC_STRIDE))
                rec_sites.append((site, f"{REC_KEYS[key]} {p:#x} rec {j} (opt {rd32(rec)})", key, j))
    per = {k: [j for (_, _, kk, j) in rec_sites if kk == k] for k in REC_KEYS}
    assert per[0xD9] == [1] and per[0xDB] == list(range(26)) and per[0xDD] == [0, 1, 2], per
    assert len(rec_sites) == 30

    # 3. Verify support table entry + PRED_FN + ARRAY for property 0x5c7
    fnf = items[0xD9]
    fnf_arr = rel[fnf + 0x58][1]
    assert rd32(fnf + 0x64) == PID_FN_FORMAT and rd32(fnf + 0x54) == ARRAY_N
    ent = PRED_TABLE + 24 * PID_FN_FORMAT
    assert rel.get(ent) == (1027, PRED_FN)
    assert rel.get(ent + 8) == (1027, ARRAY)
    assert rd64(ent + 16) == ARRAY_N and (ent + 16) not in rel
    assert z[ARRAY:ARRAY + ARRAY_N] == bytes([1, 0, 1, 1, 1])
    assert z[ARRAY + ARRAY_N:ARRAY + 8] == bytes(3)

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    ins = [(i.mnemonic, i.op_str) for i in md.disasm(z[PRED_FN:PRED_FN + 32], PRED_FN)]
    assert ins == [
        ("cmp", "w0, w2"),
        ("mvn", "w3, w0"),
        ("cset", "w2, lt"),
        ("ands", "w3, w2, w3, lsr #31"),
        ("b.eq", "#0x29051d4"),
        ("ldrb", "w3, [x1, w0, sxtw]"),
        ("mov", "w0, w3"),
        ("ret", ""),
    ], ins

    # 4. Verify REC1_INH_FN (VFN_TABLE[0x284] -> 0x1c3a5a4) and inhibit bypass at 0x1c3a5c0
    fn_idx = rd32(fnf_arr + REC_STRIDE + 0x74) & 0xFFFF
    assert rel.get(VFN_TABLE + 8 * fn_idx) == (1027, REC1_INH_FN)
    ins_inh = [(i.mnemonic, i.op_str) for i in md.disasm(z[REC1_INH_FN:REC1_INH_FN + 0x38], REC1_INH_FN)]
    assert any(m == "bl" and o == f"#{INH_GETTER:#x}" for m, o in ins_inh)
    assert any(m == "ldrb" and o == "w20, [x0, #0x16]" for m, o in ins_inh)
    inh_old = bytes.fromhex("14584039")  # ldrb w20, [x0, #0x16]
    inh_new = bytes.fromhex("14008052")  # mov w20, #0
    assert z[REC1_INH_SITE:REC1_INH_SITE + 4] == inh_old

    # 5. Build pb_s0 (34 sites: 2 UNSETTLED skip branches + 1 inhibit bypass + 1 support byte + 30 rodata choice words)
    patches = []
    s0_entries: List[Tuple[int, int, int, bytes, bytes, str]] = [
        (0x0, 16, 0, z[0:16], b"", "ELF header guard"),
        (PRED_FN, 16, 0, z[PRED_FN:PRED_FN + 16], b"", "PRED_FN guard 0"),
        (PRED_FN + 16, 16, 0, z[PRED_FN + 16:PRED_FN + 32], b"", "PRED_FN guard 1"),
        (0x1C3A5B0, 16, 0, z[0x1C3A5B0:0x1C3A5C0], b"", "REC1_INH_FN guard before"),
        (REC1_INH_SITE, 4, 1, inh_old, inh_new, "File Name Format rec 1 inhibit bypass (mov w20, #0)"),
        (0x1C3A5C4, 16, 0, z[0x1C3A5C4:0x1C3A5D4], b"", "REC1_INH_FN guard after"),
    ]
    patches.append(dict(
        binary="appFw.so", kind="code", file_off=hex(REC1_INH_SITE), va=hex(REC1_INH_SITE),
        old=inh_old.hex(), new=inh_new.hex(), code=True,
        note="File Name Format rec 1 inhibit fn 0x1c3a5a4: ldrb w20,[x0,#0x16] -> mov w20,#0",
    ))

    assert rd32(0x33BEC3C) == 0x5286BBA0 and rd32(0x33BEC54) == 0xB900D3BF
    assert rd32(0x33C4B90) == 0x5286BBA0 and rd32(0x33C4BC0) == 0xB9135BBF
    for va, old, new, note, guards in SKIP_REEL_SITES:
        assert z[va:va + 4] == old
        s0_entries.append((va, 4, 1, old, new, note))
        patches.append(dict(
            binary="appFw.so", kind="code", file_off=hex(va), va=hex(va),
            old=old.hex(), new=new.hex(), code=True, note=note,
        ))
        for gva, gn in guards:
            s0_entries.append((gva, gn, 0, z[gva:gva + gn], b"", "skip guard"))

    s0_entries += [
        (ARRAY, 1, 0, bytes([1]), b"", "support array choice 0"),
        (SITE_SUPPORT, 1, 1, bytes([0]), bytes([1]), "support array choice 1 (Cam ID + Reel#) 0 -> 1"),
        (ARRAY + 2, 3, 0, bytes([1, 1, 1]), b"", "support array choices 2..4"),
    ]
    patches.append(dict(
        binary="appFw.so", kind="rodata", file_off=hex(SITE_SUPPORT), va=hex(SITE_SUPPORT),
        old="00", new="01", code=False, note="support array of property 0x5c7 choice 1 (Cam ID + Reel#)",
    ))

    for va, what, _, _ in rec_sites:
        patches.append(dict(
            binary="appFw.so", kind="rodata", file_off=hex(va), va=hex(va),
            old="0000", new="0100", code=False, note=what,
        ))
        s0_entries.append((va - 6, 6, 0, z[va - 6:va], b"", "guard before"))
        s0_entries.append((va, 2, 1, b"\0\0", b"\1\0", what[:60]))
        s0_entries.append((va + 2, 8, 0, z[va + 2:va + 10], b"", "guard after"))

    s0_entries.sort(key=lambda e: e[0])
    for a, b in zip(s0_entries, s0_entries[1:]):
        assert a[0] + a[1] <= b[0], f"s0 overlap: {a[0]:#x}+{a[1]} and {b[0]:#x}"
    assert all(va + n <= FIRST_LOAD_END for va, n, *_ in s0_entries)
    for v, n, k, st, ch, _ in s0_entries:
        assert z[v:v + n] == st

    # 6. Build pb_ds (4 menu item col-16 words + guards on LEAF, items, PRED_TABLE[0x5c7])
    ds_entries: List[Tuple[int, int, int, bytes, bytes, str]] = []
    skip_ds = [(va, va + 2) for va, _ in item_sites]
    for va, what in item_sites:
        patches.append(dict(
            binary="appFw.so", kind="data", file_off=hex(fo(va)), va=hex(va),
            old="0000", new="0100", code=False, note=what,
        ))
        ds_entries.append((va, 2, 1, b"\0\0", b"\1\0", what[:60]))
    for a, b in [(LEAF + LEAF_WORDS, LEAF + 0x68)] + [(va - HALF, va + HALF) for va, _ in item_sites] + [(ent + 16, ent + 24)]:
        ds_entries += [(v, n, k, st, b"", "ds guard") for v, n, k, st in _guard_ds_span(z, rel, a, b, skip_ds)]

    seen_ds = {}
    for e in ds_entries:
        k = (e[0], e[1])
        if k in seen_ds:
            assert seen_ds[k][:4] == e[:4]
            continue
        seen_ds[k] = e
    ds_entries = sorted(seen_ds.values(), key=lambda e: e[0])
    for a, b in zip(ds_entries, ds_entries[1:]):
        assert a[0] + a[1] <= b[0], f"ds overlap: {a[0]:#x}+{a[1]} and {b[0]:#x}"
    for v, n, k, st, _ch, _ in ds_entries:
        assert z[fo(v):fo(v) + n] == st
        assert all(r not in rel for r in range(v - 7, v + n))
    ds_foff = [fo(v) for v, *_ in ds_entries]

    n_sites = sum(1 for e in s0_entries if e[2] == 1) + sum(1 for e in ds_entries if e[2] == 1)
    assert n_sites == 38 and len(patches) == 38, (n_sites, len(patches))

    design_obj = {
        "design": NAME_CAMID,
        "build": BUILD_TAG,
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "title": "A7R V 4.00: show Camera ID, Reel Number, Camera Position, Cam ID + Reel# Settings and the Cam ID + Reel# file name format + skip both 0x35dd UNSETTLED reel-scan handlers (v2, OFFLINE-EMULATED ONLY)",
        "generated_by": "windows/tools/modding/a7r5/camid/build_camid_a7r5.py",
        "library": "appFw.so",
        "levels": ["CI36", "CI37", "CI38"],
        "level_base": 5200,
        "appFw_sha256": APPFW_SHA256,
        "persistent_writes": False,
        "class_column": {"column": COLUMN, "copied_from_column": SRC, "leaf_descriptor": hex(LEAF)},
        "support": {"property": hex(PID_FN_FORMAT), "table_entry": hex(ent), "function": hex(PRED_FN), "array": hex(ARRAY), "site": hex(SITE_SUPPORT)},
        "inhibit_bypass": {"site": hex(REC1_INH_SITE), "fn": hex(REC1_INH_FN), "vfn_table": hex(VFN_TABLE), "getter": hex(INH_GETTER), "stock_state_bss": hex(STATE_BSS)},
        "not_checked": [
            "on a physical A7R V camera (OFFLINE-EMULATED ONLY)",
            "live clip naming output and hardware Backup.bin behavior across power cycles",
        ],
        "patches": patches,
    }
    pb_build = hashlib.md5(json.dumps(design_obj, indent=2, sort_keys=False).encode("utf-8")).hexdigest()
    design_obj["pb_build"] = pb_build

    h_text = format_pb_header(
        f"Generated by build_camid_a7r5.py ({NAME_CAMID}, A7R V 4.00; OFFLINE-EMULATED ONLY). 38 sites (34 seg0 + 4 data).",
        NAME_CAMID, pb_build, s0_entries, ds_entries, ds_foff,
    )
    return h_text, design_obj


def island_camid_bkclamp(base: int) -> List[int]:
    """Assemble AArch64 Backup_write clamp island for all 6 persistent CamID/Reel/Auto-Naming BKIDs."""
    CC_EQ, CC_NE = 0, 1
    w: List[int] = []
    fix: List[Tuple[int, str, Optional[int], Optional[int], Optional[int]]] = []
    lab: Dict[str, int] = {}

    def pc() -> int:
        return base + 4 * len(w)

    def br(name: str, cond: Optional[int], rt: Optional[int] = None, tb_bit: Optional[int] = None) -> None:
        fix.append((len(w), name, cond, rt, tb_bit))
        w.append(0)

    # Guard NULL x2
    br("END", None, 2)                                          # cbz x2, END

    # 1. BKID 0x02cf1895 (UPDATE_REQUIRED_XAVCS_FILE_NAME_REEL_NUMBER, 1B): != 2 -> 2 (OFF)
    w.append(movz_w(15, BKID_UPDATE_REQUIRED & 0xFFFF))
    w.append(movk_w16(15, BKID_UPDATE_REQUIRED >> 16))
    w.append(0x6B00001F | (15 << 16) | (1 << 5))                # cmp w1, w15
    br("CHK_NAMING", CC_NE)
    w.append(0x39400000 | (2 << 5) | 14)                        # ldrb w14, [x2]
    w.append(0x71000800 | (14 << 5) | 31)                       # cmp w14, #2
    br("END", CC_EQ)
    w.append(movz_w(16, 2))                                     # mov w16, #2 (u8)
    br("CHECK_CALLER", None)

    # 2..5: 1-byte BKIDs clamped != 0 -> 0 (NAMING, CAMERA_ID, CAMERA_POS, REC_AFTER)
    u8_zero_bkids = [
        ("CHK_NAMING", BKID_NAMING, "CHK_CAMID"),
        ("CHK_CAMID", BKID_CAMERA_ID, "CHK_CAMPOS"),
        ("CHK_CAMPOS", BKID_CAMERA_POS, "CHK_RECAFTER"),
        ("CHK_RECAFTER", BKID_REC_AFTER, "CHK_REEL"),
    ]
    for cur_lab, bkid, nxt_lab in u8_zero_bkids:
        lab[cur_lab] = len(w)
        w.append(movz_w(15, bkid & 0xFFFF))
        w.append(movk_w16(15, bkid >> 16))
        w.append(0x6B00001F | (15 << 16) | (1 << 5))            # cmp w1, w15
        br(nxt_lab, CC_NE)
        w.append(0x39400000 | (2 << 5) | 14)                    # ldrb w14, [x2]
        br("END", None, 14)                                     # cbz x14/w14 (use 32-bit? wait: ldrb zero-extends!)
        w.append(movz_w(16, 0))                                 # mov w16, #0 (u8)
        br("CHECK_CALLER", None)

    # 6. BKID 0x02cf1894 (XAVCS_FILE_NAME_REEL_NUMBER, 4B u32): != 1 -> 1
    lab["CHK_REEL"] = len(w)
    w.append(movz_w(15, BKID_REEL & 0xFFFF))
    w.append(movk_w16(15, BKID_REEL >> 16))
    w.append(0x6B00001F | (15 << 16) | (1 << 5))                # cmp w1, w15
    br("END", CC_NE)
    w.append(0xB9400000 | (2 << 5) | 14)                        # ldr w14, [x2]
    w.append(0x71000400 | (14 << 5) | 31)                       # cmp w14, #1
    br("END", CC_EQ)
    w.append(movz_w(16, 1))                                     # mov w16, #1
    w.append(movk_x32(16, 1))                                   # movk x16, #1, lsl #32 (u32 flag)

    # Caller verification via adr x15, .
    lab["CHECK_CALLER"] = len(w)
    link = base + 4 * len(w)
    w.append(adr(15, pc(), pc()))                               # adr x15, .
    w.append(movz_w(17, link & 0xFFFF))
    w.append(movk_w16(17, link >> 16))
    w.append(0xCB000000 | (17 << 16) | (15 << 5) | 15)          # sub x15, x15, x17  (appFw base)
    w.append(0xCB000000 | (15 << 16) | (30 << 5) | 14)          # sub x14, x30, x15  (caller ret off)
    for wret in WRAPPER_RETS:
        w.append(movz_w(17, wret & 0xFFFF))
        w.append(movk_w16(17, wret >> 16))
        w.append(0xEB00001F | (17 << 16) | (14 << 5))           # cmp x14, x17
        br("SLOTA", CC_EQ)
    w.append(movz_w(17, THREAD_RET & 0xFFFF))
    w.append(movk_w16(17, THREAD_RET >> 16))
    w.append(0xEB00001F | (17 << 16) | (14 << 5))               # cmp x14, x17
    br("END", CC_NE)
    w.append(adrp(17, pc(), PART2_RW_PAGE))
    w.append(0x91000000 | (SLOT_B_LO12 << 10) | (17 << 5) | 17)  # add x17, x17, #SLOT_B_LO12
    br("COPY", None)

    lab["SLOTA"] = len(w)
    w.append(adrp(17, pc(), PART2_RW_PAGE))
    w.append(0x91000000 | (SLOT_A_LO12 << 10) | (17 << 5) | 17)  # add x17, x17, #SLOT_A_LO12

    # Copy 8B into [x17], clamping low 8b or low 32b without touching [x2]
    lab["COPY"] = len(w)
    w.append(0xF9400000 | (2 << 5) | 14)                        # ldr x14, [x2]
    br("COPY_U32", None, 16, 32)                                # tbnz x16, #32, COPY_U32
    w.append(0xD348FC00 | (14 << 5) | 14)                       # lsr x14, x14, #8
    w.append(0xD378DC00 | (14 << 5) | 14)                       # lsl x14, x14, #8
    w.append(0xAA100000 | (14 << 5) | 14)                       # orr x14, x14, x16
    br("STORE", None)

    lab["COPY_U32"] = len(w)
    w.append(0xD360FC00 | (14 << 5) | 14)                       # lsr x14, x14, #32
    w.append(0xD3607C00 | (14 << 5) | 14)                       # lsl x14, x14, #32
    w.append(0x2A1003F0)                                        # mov w16, w16 (clear upper 32b)
    w.append(0xAA100000 | (14 << 5) | 14)                       # orr x14, x14, x16

    lab["STORE"] = len(w)
    w.append(0xF9000000 | (17 << 5) | 14)                       # str x14, [x17]
    w.append(0xAA1103E2)                                        # mov x2, x17

    lab["END"] = len(w)
    w.append(adrp(16, pc(), STUB_PAGE))
    w.append(b_insn(pc(), STUB + 4))

    for k, name, cond, rt, tb_bit in fix:
        to = base + 4 * lab[name]
        if tb_bit is not None:
            w[k] = tbnz64(rt, tb_bit, base + 4 * k, to)
        elif cond is None and rt is not None:
            w[k] = cbz(rt, base + 4 * k, to, is64=True)
        elif cond is None:
            w[k] = b_insn(base + 4 * k, to)
        else:
            w[k] = bcond(base + 4 * k, to, cond)
    return w


def build_bkclamp_artifacts(z: bytes) -> Tuple[str, dict]:
    assert hashlib.sha256(z).hexdigest() == APPFW_SHA256

    # 1. Verify Backup_write PLT stub, GOT, and callers
    assert u32(z, STUB) == adrp(16, STUB, STUB_PAGE)
    assert u32(z, STUB + 4) == (0xF9400000 | ((GOT_LO12 // 8) << 10) | (16 << 5) | 17)
    assert u32(z, STUB + 8) == (0x91000000 | (GOT_LO12 << 10) | (16 << 5) | 16)
    assert u32(z, STUB + 12) == 0xD61F0220

    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    shstr = z[secs[si][4]:secs[si][4] + secs[si][5]]
    nm = lambda idx: shstr[idx:shstr.index(b"\0", idx)].decode("ascii", "replace")
    by = {nm(s[0]): s for s in secs}
    dsym, dstr = by[".dynsym"], by[".dynstr"]
    slot_sym = None
    for rn in (".rela.plt", ".rela.dyn"):
        r = by[rn]
        for k in range(r[5] // 24):
            off, info, _ = struct.unpack_from("<QQq", z, r[4] + 24 * k)
            if off == STUB_GOT and (info & 0xFFFFFFFF) in (0x402, 0x401):
                p = dstr[4] + struct.unpack_from("<I", z, dsym[4] + (info >> 32) * 24)[0]
                slot_sym = z[p:z.index(b"\0", p)].decode()
    assert slot_sym == "Backup_write", slot_sym

    text = by[".text"]
    calls, tails, wcalls = [], [], []
    for off in range(text[3], text[3] + text[5], 4):
        w = u32(z, off)
        if w >> 26 in (0b100101, 0b000101):
            tgt = off + ((((w & 0x3FFFFFF) ^ 0x2000000) - 0x2000000) * 4)
            if tgt == STUB:
                (calls if w >> 26 == 0b100101 else tails).append(off)
            elif tgt == WRAPPER and w >> 26 == 0b100101:
                wcalls.append(off)
    assert calls == sorted((THREAD_CALL,) + DIRECT_SITES), [hex(x) for x in calls]
    assert tails == [WRAPPER_TAIL], [hex(x) for x in tails]
    assert wcalls == sorted(r - 4 for r in WRAPPER_RETS), [hex(x) for x in wcalls]
    assert [u32(z, WRAPPER + 4 * k) for k in range(4)] == [0xAA0103E2, 0x2A0003E1, 0x53107C00, b_insn(WRAPPER_TAIL, STUB)]
    assert [u32(z, THREAD_TAIL + 4 * k) for k in range(5)] == [0x910143A2, 0xB85E0C41, 0x91002042, 0x53107C20, b_insn(THREAD_CALL, STUB) | 0x80000000]
    assert (u32(z, THREAD_COPY), u32(z, THREAD_COPY + 4), u32(z, THREAD_COPY + 8)) == (0xA9401424, 0xD1004042, 0xA90317A4)

    # 2. Verify Part 2 RX cave and RW .bss slots
    rela = by[".rela.dyn"]
    assert rela[3] <= CAVE_START and CAVE_START + CAVE_SIZE <= PART2_RX_LIMIT <= rela[3] + rela[5]
    assert (CAVE_START - rela[3]) % 24 == 0 and CAVE_SIZE % 24 == 0
    assert all(u32(z, CAVE_START + 8 + 24 * k) == 0x101 for k in range(CAVE_N_RELA))

    words = island_camid_bkclamp(CAVE_START)
    assert len(words) * 4 <= CAVE_SIZE, f"island {len(words)*4}B > {CAVE_SIZE}B"
    old = z[CAVE_START:CAVE_START + CAVE_SIZE]
    area = bytearray(old)
    for i, x in enumerate(words):
        area[4 * i:4 * i + 4] = struct.pack("<I", x)

    # 3. Capstone safety audit on the island
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    dis = list(md.disasm(bytes(area[:4 * len(words)]), CAVE_START))
    assert len(dis) == len(words)
    assert dis[-1].mnemonic == "b" and dis[-1].op_str == f"#0x{STUB + 4:x}"
    assert dis[-2].mnemonic == "adrp" and dis[-2].op_str == f"x16, #0x{STUB_PAGE:x}"
    stores = [d for d in dis if d.mnemonic.startswith("st")]
    assert len(stores) == 1 and stores[0].mnemonic == "str" and stores[0].op_str == "x14, [x17]"
    assert not any(d.mnemonic in ("bl", "blr", "br", "ret", "svc", "msr", "mrs", "stp", "ldp") for d in dis)
    for d in dis:
        if d.mnemonic not in ("str", "b", "b.eq", "b.ne", "cbz", "tbnz", "cmp"):
            allowed = ("x14", "w14", "x15", "w15", "x16", "w16", "x17", "w17")
            if d.mnemonic == "mov" and d.op_str == "x2, x17":
                pass
            else:
                assert d.op_str.split(",")[0].strip() in allowed, f"{d.address:#x} {d.mnemonic} {d.op_str}"
        if d.mnemonic in ("str", "ldr", "ldrb"):
            assert "sp" not in d.op_str

    sites, patches = [], []
    for o in range(0, CAVE_SIZE, 16):
        n = min(16, CAVE_SIZE - o)
        s, cn = old[o:o + n], bytes(area[o:o + n])
        sites.append((CAVE_START + o, n, 1 if s != cn else 0, s, cn if s != cn else b"", "camid_bkclamp cave chunk"))
        if s != cn:
            patches.append(dict(
                binary="appFw.so", kind="S-cave", file_off=hex(CAVE_START + o), va=hex(CAVE_START + o),
                old=s.hex(), new=cn.hex(), code=True, note="camid_bkclamp chunk (dead .rela.dyn ABS64 records)",
            ))

    hook_new = b_insn(STUB, CAVE_START)
    so, sn = z[STUB:STUB + 4], struct.pack("<I", hook_new)
    sites.append((STUB, 4, 1, so, sn, "hook Backup_write PLT stub"))
    patches.append(dict(
        binary="appFw.so", kind="S-hook", file_off=hex(STUB), va=hex(STUB),
        old=so.hex(), new=sn.hex(), code=True, note="hook_camid_bkclamp_backup_write_stub",
    ))

    guards = [
        (0, 16, 0, z[0:16], b"", "ELF header guard"),
        (STUB + 4, 12, 0, z[STUB + 4:STUB + 16], b"", "Backup_write PLT tail guard"),
        (STUB + 16, 16, 0, z[STUB + 16:STUB + 32], b"", "post-PLT guard"),
        (THREAD_TAIL, 16, 0, z[THREAD_TAIL:THREAD_TAIL + 16], b"", "THREAD_TAIL guard"),
        (THREAD_CALL, 4, 0, z[THREAD_CALL:THREAD_CALL + 4], b"", "THREAD_CALL guard"),
        (WRAPPER, 16, 0, z[WRAPPER:WRAPPER + 16], b"", "WRAPPER guard"),
    ]
    allsites = guards + sites

    design_obj = {
        "design": NAME_BK,
        "build": BUILD_TAG,
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "title": "Backup-only clamp for Cam ID + Reel# (OFFLINE-EMULATED ONLY, NOT YET RUN ON PHYSICAL HARDWARE): clamps all 6 persistent CamID/Reel/Naming BKIDs (0x02cf1895, 0x02cf029c, 0x02cf1703, 0x02cf1704, 0x02cf18b0, 0x02cf1894) to safe stock values before Backup_write while leaving live RAM untouched",
        "generated_by": "windows/tools/modding/a7r5/camid/build_camid_a7r5.py",
        "library": "appFw.so",
        "levels": ["CK36", "CK37", "CK38"],
        "level_base": 5300,
        "appFw_sha256": APPFW_SHA256,
        "persistent_writes": False,
        "hooks": [hex(STUB)],
        "rx_cave": hex(CAVE_START),
        "rx_cave_size": CAVE_SIZE,
        "rx_code_bytes": 4 * len(words),
        "window": [hex(CAVE_START), hex(CAVE_START + CAVE_SIZE)],
        "rw_state": hex(PART2_RW_BASE),
        "rw_state_size": PART2_RW_LIMIT - PART2_RW_BASE,
        "slots": [hex(SLOT_A), hex(SLOT_B)],
        "bkids": [hex(BKID_UPDATE_REQUIRED), hex(BKID_NAMING), hex(BKID_CAMERA_ID), hex(BKID_CAMERA_POS), hex(BKID_REC_AFTER), hex(BKID_REEL)],
        "callers": [hex(x) for x in WRAPPER_RETS + (THREAD_RET,)],
        "not_checked": ["on a physical A7R V camera (OFFLINE-EMULATED ONLY)"],
        "patches": patches,
    }
    pb_build = hashlib.md5(json.dumps(design_obj, indent=2, sort_keys=False).encode("utf-8")).hexdigest()
    design_obj["pb_build"] = pb_build

    h_text = format_pb_header(
        f"Generated by build_camid_a7r5.py ({NAME_BK}, A7R V 4.00; OFFLINE-EMULATED ONLY). {len(words)*4}/{CAVE_SIZE}B cave.",
        NAME_BK, pb_build, allsites, [], [],
    )
    return h_text, design_obj


def compile_helpers() -> Dict[str, Path]:
    out: Dict[str, Path] = {}
    base_flags = [
        sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu",
        "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so",
        "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s",
        "-Wl,-z,max-page-size=4096", "-Wl,--build-id=none",
    ]
    for pfx, hdr in (("CI", PB_H_CAMID), ("CK", PB_H_BK)):
        for lvl in (36, 37, 38):
            step = f"{pfx}{lvl}"
            so = HELPER_A7R5 / f"libJit_a7r5_{step}.so"
            subprocess.run(
                base_flags + [
                    f"-DLEVEL={lvl}",
                    "-DPB_MAX=256",
                    f'-DPB_H="{hdr.name}"',
                    "-I", str(HELPER),
                    str(PB_C),
                    "-o", str(so),
                ],
                check=True,
            )
            assert so.stat().st_size <= 65520, f"{so.name} size {so.stat().st_size} > 65520"
            out[step] = so
    return out


def emulate_elf_lifecycle(z: bytes, helpers: Dict[str, Path]) -> List[str]:
    sys.path.insert(0, str(ROOT / "tests"))
    import _emu_a7rv as E

    lines = ["=== AArch64 ELF Helper Lifecycle & Rollback Emulation (CI36..38 & CK36..38) ==="]
    for pfx, hdr_path in (("CK", PB_H_BK), ("CI", PB_H_CAMID)):
        pb = E.parse_pb(hdr_path)
        libs = {lvl: helpers[f"{pfx}{lvl}"].read_bytes() for lvl in (36, 37, 38)}
        base_proc = E.pb_model(z, pb)
        proc = E.pb_model(z, pb)

        r36, t36 = E.run_pb(libs[36], proc)
        assert not r36.violations and E.verdict(t36) == "READY", f"{pfx}36 failed: {t36[-300:]}"

        r37, t37 = E.run_pb(libs[37], proc)
        assert not r37.violations and E.outcome(t37) == "DONE", f"{pfx}37 failed: {t37[-300:]}"
        assert E.pb_state(proc, pb) == {"target"}
        r37b, t37b = E.run_pb(libs[37], proc)
        assert not r37b.violations and E.outcome(t37b) == "NOTHING TO DO"

        r36a, t36a = E.run_pb(libs[36], proc)
        assert not r36a.violations and E.verdict(t36a) == "APPLIED"

        r38, t38 = E.run_pb(libs[38], proc)
        assert not r38.violations and E.outcome(t38) == "DONE", f"{pfx}38 failed: {t38[-300:]}"
        assert E.pb_state(proc, pb) == {"stock"}
        assert proc.diff_pages(base_proc) == []
        r38b, t38b = E.run_pb(libs[38], proc)
        assert not r38b.violations and E.outcome(t38b) == "NOTHING TO DO"

        g0_off, _, _, g0_stock, _ = pb["s0"][0]
        bad_guard = E.pb_model(z, pb)
        bad_guard.write(E.APP + g0_off, bytes([g0_stock[0] ^ 0xFF]))
        r_ref, t_ref = E.run_pb(libs[37], bad_guard)
        assert not r_ref.violations and E.outcome(t_ref) == "NOTHING WRITTEN"
        bad_guard.write(E.APP + g0_off, bytes([g0_stock[0]]))
        assert bad_guard.diff_pages(base_proc) == []

        if pb["ds"]:
            bad_ds = E.pb_model(z, pb)
            ds_off, _, _, ds_stock, _ = next(e for e in pb["ds"] if e[2] == 0)
            bad_ds.write(E.APP + ds_off, bytes([ds_stock[0] ^ 0xFF]))
            r_ds, t_ds = E.run_pb(libs[37], bad_ds)
            assert not r_ds.violations and E.outcome(t_ds) == "NOTHING WRITTEN"
            bad_ds.write(E.APP + ds_off, bytes([ds_stock[0]]))
            assert bad_ds.diff_pages(base_proc) == []

        rb_proc = E.pb_model(z, pb)
        r_rb, t_rb = E.run_pb(libs[37], rb_proc, lose_write=min(4, len(pb["s0"])))
        assert not r_rb.violations and E.outcome(t_rb) == "NOT DONE (everything put back)"
        assert rb_proc.diff_pages(base_proc) == []

        # Putback rollback on lost write
        rb_pb_proc = E.pb_model(z, pb)
        E.run_pb(libs[37], rb_pb_proc)
        r_rbu, t_rbu = E.run_pb(libs[38], rb_pb_proc, lose_write=min(4, len(pb["s0"])))
        assert not r_rbu.violations and E.outcome(t_rbu) == "NOT DONE (everything put back)"
        assert E.pb_state(rb_pb_proc, pb) == {"target"}

        n_sites = sum(1 for e in pb["s0"] if e[2] == 1) + sum(1 for e in pb["ds"] if e[2] == 1)
        lines.append(f"  [PASS] {pfx}36/37/38 lifecycle, guard refusals, and mid-write rollbacks ({n_sites} sites)")
    return lines


def _setup_appfw_uc(z: bytes, patch_headers: List[Path]):
    sys.path.insert(0, str(ROOT / "tests"))
    import _emu_a7rv as E

    proc = E.Proc(z)
    for hp in patch_headers:
        pb = E.parse_pb(hp)
        for off, n, kind, _st, ch in pb["s0"]:
            if kind == 1:
                assert proc.write(E.APP + off, ch)
        for off, n, kind, _st, ch in pb["ds"]:
            if kind == 1:
                assert proc.write(E.APP + off, ch)

    mu = uc_mod.Uc(uc_mod.UC_ARCH_ARM64, uc_mod.UC_MODE_ARM)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, 3 << 20)
    # Map entire appFw image lazily or fully up to mend (0x8e84000)
    img_len = (proc.top + 0xFFF) & ~0xFFF
    mu.mem_map(E.APP, img_len)
    mu.mem_write(E.APP, proc.image[:img_len])
    for pg, buf in proc.over.items():
        if E.APP <= pg < E.APP + img_len:
            mu.mem_write(pg, bytes(buf))

    stack_base = 0x7E000000
    mu.mem_map(stack_base, 0x100000)
    sentinel = 0x7F000000
    mu.mem_map(sentinel, 0x1000)
    mu.mem_write(sentinel, b"\xC0\x03\x5F\xD6" * 0x400)
    return mu, sentinel, stack_base + 0xF0000, E.APP


def emulate_appfw(z: bytes) -> List[str]:
    lines = ["=== Real A7R V 4.00 appFw.so Unicorn Functional Emulation ==="]

    def call_fn(mu, sentinel, sp, addr, x0=0, x1=0, x2=0, x3=0, x4=0, lr=None, stop=None):
        mu.reg_write(A.UC_ARM64_REG_SP, sp)
        mu.reg_write(A.UC_ARM64_REG_LR, sentinel if lr is None else lr)
        mu.reg_write(X(0), x0)
        mu.reg_write(X(1), x1)
        mu.reg_write(X(2), x2)
        mu.reg_write(X(3), x3)
        mu.reg_write(X(4), x4)
        mu.emu_start(addr, sentinel if stop is None else stop, count=200_000)
        return mu.reg_read(X(0))

    # Stub lock/unlock helpers (0x2e7d208, 0x2e7cee4) so real appFw functions run cleanly
    def install_lock_stubs(mu, base):
        for fn_va in (0x2E7D208, 0x2E7CEE4):
            mu.mem_write(base + fn_va, b"\xC0\x03\x5F\xD6")

    # 1. Verify MenuUtility product-column resolution + UI visibility on stock vs CI37
    for label, hdrs, expect_vis, expect_inh in (
        ("stock", [], 0, 1),
        ("CI37", [PB_H_CAMID], 1, 0),
    ):
        mu, sentinel, sp, base = _setup_appfw_uc(z, hdrs)
        install_lock_stubs(mu, base)
        # Set product enum at 0x7effa98 = 2 (ILCE-7RM5) and call feature_manager::update_product_model()
        mu.mem_write(base + 0x7EFFA98, struct.pack("<I", 2))
        call_fn(mu, sentinel, sp, base + ADDR_FEAT_MGR_UPDATE)
        assert struct.unpack("<I", mu.mem_read(base + 0x598E7A8, 4))[0] == 23
        col = call_fn(mu, sentinel, sp, base + ADDR_MENU_GET_COL)
        assert col == COLUMN, f"Expected column {COLUMN}, got {col}"

        # Leaf File Settings visibility (0x58893d8) -> always 1
        assert call_fn(mu, sentinel, sp, base + ADDR_LEAF_VIS, x0=base + LEAF) == 1

        # 4 hidden menu items (0xda, 0xdb, 0xdc, 0xdd)
        for va in (0x58A9180, 0x58729F8, 0x586F420, 0x589C7C0):
            vis = call_fn(mu, sentinel, sp, base + ADDR_ITEM_VIS, x0=base + va)
            assert vis == expect_vis, f"{label} item {va:#x} vis={vis} != {expect_vis}"

        # Visible stock items (0xd7, 0xd8, 0xd9, 0xde) remain 1
        for va in (0x588EBB0, 0x58A3530, 0x588EAF0, 0x5894680):
            assert call_fn(mu, sentinel, sp, base + ADDR_ITEM_VIS, x0=base + va) == 1

        # 30 choice records (0xd9 rec 1, 0xdb rec 0..25, 0xdd rec 0..2)
        assert call_fn(mu, sentinel, sp, base + ADDR_REC_VIS, x0=base + 0x3FAA080) == expect_vis
        for j in range(26):
            assert call_fn(mu, sentinel, sp, base + ADDR_REC_VIS, x0=base + 0x3F8EE80 + 0x80 * j) == expect_vis
        for j in range(3):
            assert call_fn(mu, sentinel, sp, base + ADDR_REC_VIS, x0=base + 0x3FA6080 + 0x80 * j) == expect_vis

        # PRED_FN(1, ARRAY, 5)
        sup = call_fn(mu, sentinel, sp, base + PRED_FN, x0=1, x1=base + ARRAY, x2=ARRAY_N)
        assert sup == expect_vis, f"{label} PRED_FN(1)={sup}"

        # REC1_INH_FN with stock STATE_BSS = 1
        mu.mem_write(base + STATE_BSS, b"\x01")
        inh = call_fn(mu, sentinel, sp, base + REC1_INH_FN)
        assert inh == expect_inh, f"{label} REC1_INH_FN={inh}"

    lines.append("  [PASS] MenuUtility col 16 + UI visibility (4 items, 30 choices, PRED_FN, REC1_INH_FN) stock vs CI37")

    # 2. Verify reel-scan UNSETTLED skip branches (handlers 1 & 2) + Movie REC lockout check
    for label, hdrs, expect_skip in (("stock", [], False), ("CI37", [PB_H_CAMID], True)):
        mu, sentinel, sp, base = _setup_appfw_uc(z, hdrs)
        # Handler 1: 0x33be63c..0x33be66c (x20 points to scratch struct with +0x3c=1, +0x40=0)
        obj1 = base + 0x8E00000
        mu.mem_write(obj1 + 0x3C, struct.pack("<II", 1, 0))
        mu.reg_write(X(20), obj1)
        mu.reg_write(X(29), sp - 0x400)
        mu.reg_write(W(0), 1)
        # Stop at either 0x33be66c (skipped) or 0x33be650 (entered UNSETTLED condition)
        # Actually run from 0x33be63c until 0x33be650 or 0x33be66c
        mu.emu_start(base + 0x33BE63C, base + 0x33BE66C, count=30)
        pc1 = mu.reg_read(A.UC_ARM64_REG_PC) - base
        if expect_skip:
            assert pc1 == 0x33BE66C, f"{label} handler1 pc={pc1:#x}"
        else:
            # In stock, cmp w0,#1; b.ne -> falls through since w0=1; then loads [x20,#0x40]=0 != 1 -> b.ne 0x33be66c!
            # Test with [x20,#0x40]=1, [x20,#0x10]=0, [x20,#0x1d8]=0 -> stock reaches 0x33bec10 (UNSETTLED)!
            mu.mem_write(obj1 + 0x40, struct.pack("<I", 1))
            mu.mem_write(obj1 + 0x10, struct.pack("<I", 0))
            mu.mem_write(obj1 + 0x1D8, struct.pack("<I", 0))
            mu.reg_write(W(0), 1)
            mu.emu_start(base + 0x33BE63C, base + 0x33BEC10, count=30)
            assert mu.reg_read(A.UC_ARM64_REG_PC) - base == 0x33BEC10

        # With CI37 applied AND [x20,#0x40]=1, [x20,#0x10]=0, [x20,#0x1d8]=0, CI37 MUST still skip to 0x33be66c!
        if expect_skip:
            mu.mem_write(obj1 + 0x40, struct.pack("<I", 1))
            mu.mem_write(obj1 + 0x10, struct.pack("<I", 0))
            mu.mem_write(obj1 + 0x1D8, struct.pack("<I", 0))
            mu.reg_write(W(0), 1)
            mu.emu_start(base + 0x33BE63C, base + 0x33BE66C, count=30)
            assert mu.reg_read(A.UC_ARM64_REG_PC) - base == 0x33BE66C

        # Handler 2: 0x33c43c0..0x33c4400
        obj2 = base + 0x8E01000
        mu.mem_write(obj2 + 0x1804, struct.pack("<II", 1, 1))
        mu.mem_write(obj2 + 0x17E8, struct.pack("<I", 0))
        mu.mem_write(obj2 + 0x1C, struct.pack("<I", 0))
        mu.mem_write(obj2 + 0x1800, struct.pack("<I", 0))
        mu.reg_write(X(28), obj2)
        mu.reg_write(X(29), sp - 0x400)
        if expect_skip:
            mu.emu_start(base + 0x33C43C0, base + 0x33C4400, count=30)
            assert mu.reg_read(A.UC_ARM64_REG_PC) - base == 0x33C4400
        else:
            mu.emu_start(base + 0x33C43C0, base + 0x33C4B74, count=30)
            assert mu.reg_read(A.UC_ARM64_REG_PC) - base == 0x33C4B74

    lines.append("  [PASS] Reel-scan UNSETTLED handlers 1 & 2 enter setter on stock, skip cleanly on CI37")

    # 3. Verify live hooked Backup_write clamp (CK37) in real appFw.so across ALL 6 callers & ALL 6 BKIDs
    mu, sentinel, sp, base = _setup_appfw_uc(z, [PB_H_BK])
    backup_fn = base + 0x7000000
    payload_addr = base + 0x7010000
    mu.mem_write(base + STUB_GOT, struct.pack("<Q", backup_fn))
    mu.mem_write(backup_fn, b"\xC0\x03\x5F\xD6")

    seen: List[Tuple[int, int, Optional[bytes]]] = []

    def on_backup(u, _a, _s, _):
        w1 = u.reg_read(W(1))
        x2 = u.reg_read(X(2))
        pl = bytes(u.mem_read(x2, 8)) if x2 else None
        seen.append((w1, x2, pl))
        u.reg_write(X(0), 0)

    mu.hook_add(uc_mod.UC_HOOK_CODE, on_backup, begin=backup_fn, end=backup_fn)

    def invoke_bw(bkid: int, orig: Optional[bytes], ret_off: int):
        seen.clear()
        if orig is not None:
            mu.mem_write(payload_addr, orig)
        mu.reg_write(A.UC_ARM64_REG_SP, sp)
        mu.reg_write(X(0), bkid >> 16)
        mu.reg_write(X(1), bkid)
        mu.reg_write(X(2), payload_addr if orig is not None else 0)
        mu.reg_write(A.UC_ARM64_REG_LR, base + ret_off)
        mu.emu_start(base + STUB, base + ret_off, count=200)
        assert mu.reg_read(A.UC_ARM64_REG_PC) == base + ret_off
        assert len(seen) == 1
        assert mu.reg_read(X(16)) == base + STUB_GOT
        assert mu.reg_read(X(17)) == backup_fn
        after = bytes(mu.mem_read(payload_addr, 8)) if orig is not None else None
        return seen[0][0], seen[0][1], seen[0][2], after

    hi7 = bytes.fromhex("11223344556677")
    hi4 = bytes.fromhex("AABBCCDD")
    callers = [(r, SLOT_A) for r in WRAPPER_RETS] + [(THREAD_RET, SLOT_B)]
    for caller, slot_va in callers:
        # 1) UPDATE_REQUIRED (0x02cf1895): 0,1,3 -> 2 (OFF); 2 -> unchanged
        for bval, exp_clamp in ((0, True), (1, True), (3, True), (2, False)):
            orig = bytes([bval]) + hi7
            w1, x2s, pls, after = invoke_bw(BKID_UPDATE_REQUIRED, orig, caller)
            assert after == orig and w1 == BKID_UPDATE_REQUIRED
            assert (x2s, pls) == ((base + slot_va, bytes([2]) + hi7) if exp_clamp else (payload_addr, orig))

        # 2..5) NAMING, CAMERA_ID, CAMERA_POS, REC_AFTER: != 0 -> 0; 0 -> unchanged
        for bkid in (BKID_NAMING, BKID_CAMERA_ID, BKID_CAMERA_POS, BKID_REC_AFTER):
            for bval, exp_clamp in ((1, True), (25, True), (0, False)):
                orig = bytes([bval]) + hi7
                w1, x2s, pls, after = invoke_bw(bkid, orig, caller)
                assert after == orig and w1 == bkid
                assert (x2s, pls) == ((base + slot_va, bytes([0]) + hi7) if exp_clamp else (payload_addr, orig))

        # 6) REEL_NUMBER (0x02cf1894, u32): != 1 -> 1; 1 -> unchanged
        for uval, exp_clamp in ((0, True), (42, True), (9999, True), (1, False)):
            orig = struct.pack("<I", uval) + hi4
            w1, x2s, pls, after = invoke_bw(BKID_REEL, orig, caller)
            assert after == orig and w1 == BKID_REEL
            assert (x2s, pls) == ((base + slot_va, struct.pack("<I", 1) + hi4) if exp_clamp else (payload_addr, orig))

    # Unknown caller, unrelated BKID (0x02cf029b XAVCS_FILE_NUMBER, etc.), NULL payload pass unchanged
    orig = bytes([1]) + hi7
    assert invoke_bw(BKID_UPDATE_REQUIRED, orig, 0x1234560)[1:3] == (payload_addr, orig)
    assert invoke_bw(0x02CF029B, orig, WRAPPER_RETS[0])[1:3] == (payload_addr, orig)
    assert invoke_bw(BKID_UPDATE_REQUIRED, None, WRAPPER_RETS[0])[1:3] == (0, None)

    lines.append("  [PASS] Live Backup_write clamp (6 callers x 6 BKIDs + pass-throughs, live RAM unmutated)")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--appfw", help="Path to A7R V 4.00 appFw.so")
    ap.add_argument("--no-emu", action="store_true", help="Skip Unicorn emulation")
    args = ap.parse_args()

    appfw_path = resolve_appfw(args.appfw)
    z = appfw_path.read_bytes()

    h_camid, des_camid = build_camid_artifacts(z)
    h_bk, des_bk = build_bkclamp_artifacts(z)

    PB_H_CAMID.write_text(h_camid, encoding="utf-8")
    PB_H_BK.write_text(h_bk, encoding="utf-8")
    for des in (des_camid, des_bk):
        txt = json.dumps(des, indent=2) + "\n"
        (HERE / f"{des['design']}.json").write_text(txt, encoding="utf-8")
        (DESIGNS / f"{des['design']}.json").write_text(txt, encoding="utf-8")

    helpers = compile_helpers()
    summary = [
        f"Built {NAME_CAMID} (pb_build={des_camid['pb_build']}) and {NAME_BK} (pb_build={des_bk['pb_build']})",
    ]
    for step, so in sorted(helpers.items()):
        sha = hashlib.sha256(so.read_bytes()).hexdigest()
        summary.append(f"  {step}: {so.name} ({so.stat().st_size} bytes) sha256={sha}")

    if not args.no_emu:
        summary.extend(emulate_elf_lifecycle(z, helpers))
        summary.extend(emulate_appfw(z))

    emu_log = HERE / "emulation_result_camid_a7r5.txt"
    emu_log.write_text("\n".join(summary) + "\n", encoding="utf-8")
    print("\n".join(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
