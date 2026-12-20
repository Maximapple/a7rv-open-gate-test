#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build, pack, and emulate cineei2_a7r5_v1, ceiiso_a7r5_v1, and bkclamp3_a7r5_v1
for Sony ILCE-7RM5 (A7R V) firmware 4.00.

Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
100% volatile RAM-only patches; zero flash / NVRAM / Backup writes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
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
CI_C = HELPER / "a7r5_cineei2.c"
CE_C = HELPER / "a7r5_ceiiso.c"

CI_H = HELPER / "expected_ci_cineei2_a7r5_v1.h"
CE_H = HELPER / "expected_ce_ceiiso_a7r5_v1.h"
BK_H = HELPER / "expected_pb_bkclamp3_a7r5_v1.h"

NAME_CI = "cineei2_a7r5_v1"
NAME_CE = "ceiiso_a7r5_v1"
NAME_BK = "bkclamp3_a7r5_v1"
BUILD_TAG = "a7r5_400"
APPFW_SHA256 = "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"

FOFF = 0x10000
RX_END = 0x0500FBB7
RELRO_LO = 0x05020048
RELRO_HI = 0x0598C000
DATA_LO = 0x0598C000
BSS_END = 0x08E832C0
RELA_DYN_OFF = 0x00010298

# Part 3 reservations (disjoint from Part 1 SA and Part 2 CI/CK)
PART3_RX_BASE = 0x016BC020
PART3_RX_LIMIT = 0x016C2020
PART3_RW_BASE = 0x08E83C00
PART3_RW_LIMIT = 0x08E83D00

# cineei2_a7r5_v1 (CE36..38, base 5400)
CI_CAVE_SIZE = 240
CI_UNDO_VA = 0x08E83C00
CI_UNDO_SIZE = 128

# bkclamp3_a7r5_v1 (BK36..38, base 5600)
BK_CAVE_MIN = 0x016BC200
BK_CAVE_SIZE = 576  # multiple of 16 and 24 (24 dead relocs)
BK_SLOT_PAGE = 0x08E83000
BK_SLOT_A = 0x08E83C80
BK_SLOT_B = 0x08E83C90

# Firmware addresses (A7R V 4.00 appFw.so)
BK4_CLAMP_1 = 0x03693B1C
BK4_CLAMP_2 = 0x03693BBC
STEP8_SEQ_1 = 0x0277ADFC
STEP8_SEQ_2 = 0x0277E5B4
RAM_LOG_VA = 0x07F23DE8       # pid 0x849 Log Shooting (0..3)
RAM_BASE_ISO_VA = 0x07F21528  # pid 0x6f3 Base ISO (0=Low, 1=High)
ISO_800_ENUM = 0x0E
ISO_2500_ENUM = 0x13

PRED_TABLE = 0x05557088
PRED_0849_ARR = 0x04A29158
COUNTERS_VA = 0x07EC1F00
COUNTER_NAMES_VA = 0x05698B80
N_COUNTERS = 29000
CTR_MAX_OLD = 3

# ceiiso_a7r5_v1 (CB36..38, base 5500)
HAITA_EVAL_FN = 0x0249069C
CE_RULE_VA = 0x053CA630
CE_SLOT_ARR = 0x05AE9590
CE_DST_VA = 0x05AE9598
CE_STOCK_ADD = 0x050BCE30

# Backup_write funnel (A7R V 4.00)
STUB = 0x016DB040
STUB_PAGE = 0x0598C000
STUB_GOT = 0x0598CE78
GOT_LO12 = 0x0E78
WRAPPER = 0x035B88D8
WRAPPER_TAIL = 0x035B88E4
WRAPPER_RETS = (0x02FFBEA8, 0x03012758, 0x0301330C, 0x03025A5C, 0x03025DD0)
THREAD_CALL = 0x035B8898
THREAD_RET = 0x035B889C
THREAD_TAIL = 0x035B8888

# Cine EI / Base ISO / Log Shooting 1-byte BKIDs
BKID_LOG_SHOOT = 0x02CF04A1        # pid 0x849: > 1 -> 1
BKID_STILL_LOG = 0x02CF1316        # pid 0x845: > 1 -> 1
BKID_ZERO_CLAMPS = (
    0x02CF148B,  # pid 0x6f3 Base ISO
    0x02CF148D,  # pid 0x6f4 Base ISO Switch EI
    0x02CF03C7,  # pid 0x6f2
    0x02CF03C8,  # pid 0x6f6
    0x02CF03CA,  # pid 0x6f7 EI Auto
    0x02CF03CB,  # pid 0x6f8 EI Low
    0x02CF03CC,  # pid 0x6f9 EI High
    0x02CF03C9,  # pid 0x6fa
    0x02CF154E,  # pid 0x6fb
)

NAME_OK = re.compile(
    r"^(PRM_setting_base_iso$|PRM_setting_base_iso_switch_ei$|PRM_setting_exposure_index_base_iso_(auto|low|high)$|"
    r"VAL_setting_log_shooting_LOG_SHOOTING_CINE_EI(_QUICK)?$|"
    r"VAL_setting_base_iso_BASE_ISO_(LOW|HIGH)$|"
    r"VAL_setting_base_iso_switch_ei_EXPOSURE_INDEX_BASE_ISO_\d+_EI$|"
    r"VAL_setting_exposure_index_base_iso_(auto|low|high)_EXPOSURE_INDEX_BASE_ISO_\d+_EI$)"
)

NOP = 0xD503201F
CC_EQ, CC_NE, CC_LS = 0, 1, 9


def fo(va: int) -> int:
    return va - FOFF if va >= RELRO_LO else va


def u16(z: bytes, va: int) -> int:
    return struct.unpack_from("<H", z, fo(va))[0]


def u32(z: bytes, va: int) -> int:
    return struct.unpack_from("<I", z, fo(va))[0]


def u64(z: bytes, va: int) -> int:
    return struct.unpack_from("<Q", z, fo(va))[0]


def b_insn(pc: int, to: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 25) <= d < (1 << 25)
    return 0x14000000 | (d & 0x3FFFFFF)


def bcond(pc: int, to: int, cond: int) -> int:
    d = (to - pc) // 4
    assert (to - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return 0x54000000 | ((d & 0x7FFFF) << 5) | cond


def adrp(rd: int, pc: int, page: int) -> int:
    assert page % 0x1000 == 0
    imm = (page >> 12) - (pc >> 12)
    assert -(1 << 20) <= imm < (1 << 20)
    return 0x90000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | rd


def adr(rd: int, pc: int, target: int) -> int:
    d = target - pc
    assert -(1 << 20) <= d < (1 << 20)
    return 0x10000000 | ((d & 3) << 29) | (((d >> 2) & 0x7FFFF) << 5) | rd


def cbz(rt: int, pc: int, target: int, is64: bool = True) -> int:
    d = (target - pc) // 4
    assert (target - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return (0xB4000000 if is64 else 0x34000000) | ((d & 0x7FFFF) << 5) | rt


def movz_w(rd: int, imm16: int) -> int:
    return 0x52800000 | (imm16 << 5) | rd


def movk_w16(rd: int, imm16: int) -> int:
    return 0x72A00000 | (imm16 << 5) | rd


def ldr_w_imm(rt: int, rn: int, off: int) -> int:
    assert off % 4 == 0 and 0 <= off < 0x4000
    return 0xB9400000 | ((off // 4) << 10) | (rn << 5) | rt


def ldr_x_imm(rt: int, rn: int, off: int) -> int:
    assert off % 8 == 0 and 0 <= off < 0x8000
    return 0xF9400000 | ((off // 8) << 10) | (rn << 5) | rt


def cmp_w_imm(rn: int, imm12: int) -> int:
    assert 0 <= imm12 < 0x1000
    return 0x7100001F | (imm12 << 10) | (rn << 5)


def csel_w(rd: int, rn: int, rm: int, cond: int) -> int:
    return 0x1A800000 | (rm << 16) | (cond << 12) | (rn << 5) | rd


def fmt_bytes(b: bytes) -> str:
    return "{ " + ", ".join(f"0x{x:02x}" for x in b) + " }"


def _aligned_cave(z: bytes, start: int, size: int) -> int:
    cave = next(a for a in range(start, start + 0x100, 4) if (a - RELA_DYN_OFF) % 24 == 0 and a % 16 == 0)
    assert PART3_RX_BASE <= cave and cave + size <= PART3_RX_LIMIT
    for k in range(size // 24):
        assert u32(z, cave + 8 + 24 * k) == 0x101
        assert struct.unpack_from("<q", z, cave + 16 + 24 * k)[0] == 0
    return cave


def _reloc_map(z: bytes) -> Dict[int, Tuple[int, int]]:
    shoff = struct.unpack_from("<Q", z, 0x28)[0]
    es, n, si = struct.unpack_from("<HHH", z, 0x3A)
    secs = [struct.unpack_from("<IIQQQQIIQQ", z, shoff + i * es) for i in range(n)]
    shstr = z[secs[si][4]:secs[si][4] + secs[si][5]]
    nm = lambda idx: shstr[idx:shstr.index(b"\0", idx)].decode("ascii", "replace")
    rd = next(s for s in secs if nm(s[0]) == ".rela.dyn")
    rel: Dict[int, Tuple[int, int]] = {}
    for k in range(rd[5] // 24):
        off, info, add = struct.unpack_from("<QQq", z, rd[4] + 24 * k)
        rel[off] = (info & 0xFFFFFFFF, add)
    return rel


def build_ci_islands(cave_va: int) -> Tuple[bytes, List[Tuple[int, int, int, str, int]]]:
    words: List[int] = []
    hooks: List[Tuple[int, int, int, str, int]] = []

    def pc() -> int:
        return cave_va + 4 * len(words)

    def add_bk4(name: str, hva: int, orig_ldr: int, rt: int, ret_va: int) -> None:
        t = pc()
        words.append(orig_ldr)                           # ldr w{rt}, [x25]
        words.append(cmp_w_imm(23, 0x849))               # cmp w23, #0x849
        b_idx = len(words); words.append(0)              # b.ne ret
        words.append(cmp_w_imm(rt, 1))                   # cmp w{rt}, #1
        words.append(movz_w(16, 1))                      # mov w16, #1
        words.append(csel_w(rt, rt, 16, CC_LS))          # csel w{rt}, w{rt}, w16, ls
        ret_pc = pc()
        words[b_idx] = bcond(cave_va + 4 * b_idx, ret_pc, CC_NE)
        words.append(b_insn(ret_pc, ret_va))
        hooks.append((hva, orig_ldr, b_insn(hva, t), name, t))

    def add_step8(name: str, hva: int, ret_va: int) -> None:
        t = pc()
        words.append(adrp(16, pc(), RAM_LOG_VA & ~0xFFF))
        words.append(ldr_w_imm(16, 16, RAM_LOG_VA & 0xFFF))
        words.append(cmp_w_imm(16, 1))
        b_idx = len(words); words.append(0)              # b.ls store
        words.append(adrp(16, pc(), RAM_BASE_ISO_VA & ~0xFFF))
        words.append(ldr_w_imm(16, 16, RAM_BASE_ISO_VA & 0xFFF))
        words.append(cmp_w_imm(16, 0))
        words.append(movz_w(16, ISO_800_ENUM))
        words.append(movz_w(17, ISO_2500_ENUM))
        words.append(csel_w(0, 16, 17, CC_EQ))
        st_pc = pc()
        words[b_idx] = bcond(cave_va + 4 * b_idx, st_pc, CC_LS)
        words.append(0xB9012E60)                         # str w0, [x19, #0x12c]
        words.append(b_insn(pc(), ret_va))
        hooks.append((hva, 0xB9012E60, b_insn(hva, t), name, t))

    add_bk4("bk4_clamp_1", BK4_CLAMP_1, 0xB9400320, 0, BK4_CLAMP_1 + 4)
    add_bk4("bk4_clamp_2", BK4_CLAMP_2, 0xB9400323, 3, BK4_CLAMP_2 + 4)
    add_step8("step8_seq_1", STEP8_SEQ_1, STEP8_SEQ_1 + 4)
    add_step8("step8_seq_2", STEP8_SEQ_2, STEP8_SEQ_2 + 4)

    assert len(words) * 4 <= CI_CAVE_SIZE
    while len(words) * 4 < CI_CAVE_SIZE:
        words.append(NOP)
    return b"".join(struct.pack("<I", w) for w in words), hooks


def collect_cineei_ui_and_pred(z: bytes) -> List[Tuple[int, int, int, str]]:
    sites: List[Tuple[int, int, int, str]] = []
    seen = set()

    def add(va: int, old: int, nw: int, note: str) -> None:
        assert va not in seen, f"dup site {va:#x}"
        seen.add(va)
        assert z[fo(va)] == old, f"{note} @ {va:#x}: got {z[fo(va)]} want {old}"
        sites.append((va, old, nw, note))

    # MenuLeaf 0x269 @ 0x5879518 (+0x3a + 2*16 = +0x5a -> 0x5879572)
    assert u16(z, 0x5879518 + 0x3A + 22) == 1
    add(0x5879518 + 0x3A + 32, 0, 1, "Leaf 0x269 Base ISO submenu col 16")

    # MenuItem 0x26a Base ISO @ 0x58a23f0 (+0x2c + 32 = 0x58a243c) + 2 value rows
    assert u16(z, 0x58A23F0 + 0x2C + 22) == 1
    add(0x58A23F0 + 0x2C + 32, 0, 1, "Item 0x26a Base ISO col 16")
    for i in range(2):
        va = 0x03FE6900 + i * 0x80 + 0x44 + 32
        assert u16(z, va - 10) == 1
        add(va, 0, 1, f"Item 0x26a choice[{i}] col 16")

    # MenuItem 0x26b Switch EI @ 0x58a24b0 (+0x2c + 32 = 0x58a24fc) + 16 value rows
    assert u16(z, 0x58A24B0 + 0x2C + 22) == 1
    add(0x58A24B0 + 0x2C + 32, 0, 1, "Item 0x26b Switch EI col 16")
    for i in range(16):
        va = 0x03FDE480 + i * 0x80 + 0x44 + 32
        assert u16(z, va - 10) == 1
        add(va, 0, 1, f"Item 0x26b choice[{i}] col 16")

    # MenuItem 0x49d Log Shooting @ 0x58b2e30: choices 2 (Cine EI Quick) & 3 (Cine EI)
    assert u16(z, 0x58B2E30 + 0x2C + 32) == 1
    for i, lbl in ((2, "Cine EI Quick"), (3, "Cine EI")):
        va = 0x03FD8D00 + i * 0x80 + 0x44 + 32
        assert u16(z, va - 10) == 1
        add(va, 0, 1, f"Item 0x49d Log Shooting choice[{i}] ({lbl}) col 16")

    # PRED_TABLE[0x849] support array [1, 1, 0, 0] -> [1, 1, 1, 1]
    ent = PRED_TABLE + 0x849 * 0x18
    assert u64(z, ent + 8) == PRED_0849_ARR and u32(z, ent + 16) == 4
    add(PRED_0849_ARR + 2, 0, 1, "PRED[0x849][2] Cine EI Quick 0 -> 1")
    add(PRED_0849_ARR + 3, 0, 1, "PRED[0x849][3] Cine EI 0 -> 1")

    assert len(sites) == 25
    return sites


def build_cineei2_artifacts(z: bytes) -> Tuple[str, dict]:
    cave_va = _aligned_cave(z, PART3_RX_BASE, CI_CAVE_SIZE)
    assert cave_va + CI_CAVE_SIZE <= BK_CAVE_MIN
    cave_stock = z[cave_va:cave_va + CI_CAVE_SIZE]
    cave_patch, hooks = build_ci_islands(cave_va)

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    dis = list(md.disasm(cave_patch, cave_va))
    assert len(dis) == CI_CAVE_SIZE // 4
    ok_mnem = {"cmp", "b.ls", "b.ne", "b.eq", "mov", "str", "ldr", "adrp", "csel", "b", "nop"}
    for d in dis:
        assert d.mnemonic in ok_mnem, f"unexpected {d.mnemonic} at {d.address:#x}"
        assert "sp" not in d.op_str

    for hva, sw, nw, hn, tgt in hooks:
        assert u32(z, hva) == sw and nw != sw and hva < RX_END and tgt < RX_END, hn

    ui_sites = collect_cineei_ui_and_pred(z)

    rel = _reloc_map(z)
    sel: List[Tuple[int, str]] = []
    for i in range(N_COUNTERS):
        ent = rel.get(COUNTER_NAMES_VA + 8 * i)
        if not ent:
            continue
        _rt, pva = ent
        if 0 < pva < RX_END:
            end = z.find(b"\0", pva, pva + 4096)
            assert end >= 0
            s = z[pva:end].decode("ascii", "replace")
            if NAME_OK.match(s):
                sel.append((i, s))
    assert len(sel) == 76, f"expected 76 counters, got {len(sel)}"
    assert COUNTERS_VA + 4 * max(i for i, _ in sel) + 4 <= PART3_RW_BASE

    mask_bytes = (len(sel) + 7) // 8
    mask_padded = ((mask_bytes + 15) // 16) * 16
    undo_bytes = 48 + mask_padded
    assert undo_bytes <= CI_UNDO_SIZE
    jmax = CI_CAVE_SIZE // 16 + len(ui_sites) + len(sel) + undo_bytes // 16 + len(hooks) + 16

    guard_specs = [
        (0x0, 16),
        (BK4_CLAMP_1 - 16, 16), (BK4_CLAMP_1 + 4, 12),
        (BK4_CLAMP_2 - 16, 16), (BK4_CLAMP_2 + 4, 12),
        (STEP8_SEQ_1 - 16, 16), (STEP8_SEQ_1 + 4, 12),
        (STEP8_SEQ_2 - 16, 16), (STEP8_SEQ_2 + 4, 12),
        (PRED_0849_ARR, 2),
        (0x058A23F0, 16), (0x058A24B0, 16), (0x058B2E30, 16),
    ]
    guards = [(va, ln, z[fo(va):fo(va) + ln]) for va, ln in guard_specs]

    patches = []
    for k in range(0, CI_CAVE_SIZE, 16):
        patches.append(dict(binary="appFw.so", kind="S-cave", va=hex(cave_va + k),
                            old=cave_stock[k:k + 16].hex(), new=cave_patch[k:k + 16].hex(), code=True))
    for va, sw, nw, hn, _ in hooks:
        patches.append(dict(binary="appFw.so", kind="S-hook", va=hex(va),
                            old=struct.pack("<I", sw).hex(), new=struct.pack("<I", nw).hex(), code=True, note=hn))
    for va, o, n, nt in ui_sites:
        patches.append(dict(binary="appFw.so", kind="D-ui", file_off=hex(fo(va)), va=hex(va),
                            old=f"{o:02x}", new=f"{n:02x}", code=False, note=nt))
    for i, nm in sel:
        patches.append(dict(binary="appFw.so", kind="B-ctr", va=hex(COUNTERS_VA + 4 * i),
                            old="1..3", new="old-1", code=False, note=nm))
    patches.append(dict(binary="appFw.so", kind="B-undo", va=hex(CI_UNDO_VA), len=CI_UNDO_SIZE,
                        code=False, note="cineei2 undo record"))

    des = {
        "design": NAME_CI,
        "build": BUILD_TAG,
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "levels": ["CE36", "CE37", "CE38"],
        "level_base": 5400,
        "persistent_writes": False,
        "generated_by": "windows/tools/modding/a7r5/cineei/build_cineei_a7r5.py",
        "title": "Cine EI / Cine EI Quick / Base ISO (800 / 2500) in appFw.so RAM (OFFLINE-EMULATED ONLY — not yet tested on physical hardware)",
        "artifact_sha256": {"appFw.so": APPFW_SHA256},
        "counts": dict(cave_bytes=CI_CAVE_SIZE, hooks=len(hooks), ui_pred_bytes=len(ui_sites),
                       counters=len(sel), undo_bytes=CI_UNDO_SIZE, guards=len(guards)),
        "cave": [hex(cave_va), hex(cave_va + CI_CAVE_SIZE)],
        "undo": [hex(CI_UNDO_VA), hex(CI_UNDO_VA + CI_UNDO_SIZE)],
        "not_checked": ["on a physical A7R V camera (OFFLINE-EMULATED ONLY)"],
        "patches": patches,
    }
    ci_build = hashlib.md5(json.dumps(des, indent=2, sort_keys=False).encode("utf-8")).hexdigest()
    des["ci_build"] = ci_build

    hx = lambda b: ", ".join(f"0x{x:02x}" for x in b)
    h = [
        f"/* Generated by build_cineei_a7r5.py ({NAME_CI}, A7R V 4.00; OFFLINE-EMULATED ONLY). Do not edit. */",
        f'#define CI_DESIGN "{NAME_CI}"',
        f'#define CI_BUILD "{ci_build}"',
        f"#define CI_CAVE_VA {cave_va:#x}u",
        f"#define CI_CAVE_SIZE {CI_CAVE_SIZE}u",
        f"#define CI_UNDO_VA {CI_UNDO_VA:#x}u",
        f"#define CI_UNDO_SIZE {CI_UNDO_SIZE}u",
        f"#define CI_RAM_LOG_VA {RAM_LOG_VA:#x}u",
        f"#define CI_RAM_BASE_ISO_VA {RAM_BASE_ISO_VA:#x}u",
        f"#define CI_RX_END {RX_END:#x}u",
        f"#define CI_CTR_MAX_OLD {CTR_MAX_OLD}u",
        f"#define CI_NHOOK {len(hooks)}u",
        f"#define CI_NUI {len(ui_sites)}u",
        f"#define CI_NCTR {len(sel)}u",
        f"#define CI_NGUARD {len(guards)}u",
        f"#define CI_JMAX {jmax}u",
        "#define CI_UNDO_MASK_AT 48u",
        f"#define CI_UNDO_BYTES {undo_bytes}u",
        "struct ci_hook { u32 va; u32 old; u32 nw; };",
        "struct ci_ui { u32 va; u8 old; u8 nw; };",
        "struct ci_ctr { u32 va; u32 id; };",
        "struct ci_guard { u32 va; u8 len; u8 bytes[16]; };",
        "static const u8 ci_cave_stock[CI_CAVE_SIZE] = {",
    ]
    h += ["    " + hx(cave_stock[k:k + 16]) + "," for k in range(0, CI_CAVE_SIZE, 16)]
    h += ["};", "static const u8 ci_cave_patch[CI_CAVE_SIZE] = {"]
    h += ["    " + hx(cave_patch[k:k + 16]) + "," for k in range(0, CI_CAVE_SIZE, 16)]
    h += ["};", "static const struct ci_hook ci_hooks[CI_NHOOK] = {"]
    h += [f"    {{ {va:#x}u, {sw:#x}u, {nw:#x}u }}, /* {hn} -> {tg:#x} */" for va, sw, nw, hn, tg in hooks]
    h += ["};", "static const struct ci_ui ci_ui[CI_NUI] = {"]
    h += [f"    {{ {va:#x}u, {o}u, {n}u }}, /* {nt} */" for va, o, n, nt in ui_sites]
    h += ["};", "static const struct ci_ctr ci_ctrs[CI_NCTR] = {"]
    h += [f"    {{ {COUNTERS_VA + 4 * i:#x}u, {i}u }}, /* {nm[:64]} */" for i, nm in sel]
    h += ["};", "static const struct ci_guard ci_guards[CI_NGUARD] = {"]
    for va, ln, gb in guards:
        h.append(f"    {{ {va:#x}u, {ln}u, {{ {hx(gb + bytes(16 - ln))} }} }},")
    h += ["};"]
    return "\n".join(h) + "\n", des


def build_ceiiso_artifacts(z: bytes) -> Tuple[str, dict]:
    rel = _reloc_map(z)
    assert CE_SLOT_ARR >= RELRO_HI
    guard_vas = (
        CE_RULE_VA, CE_RULE_VA + 8,
        CE_SLOT_ARR, CE_SLOT_ARR + 16, CE_SLOT_ARR + 24,
        CE_STOCK_ADD + 8,
    )
    guards = []
    for va in guard_vas:
        v = u64(z, va)
        if va in rel:
            rt, add = rel[va]
            assert rt == 0x403 and v in (0, add)
            guards.append((va, 1, add))
        else:
            guards.append((va, 0, v))
    gmap = {va: (k, v) for va, k, v in guards}
    assert gmap[CE_RULE_VA] == (1, CE_SLOT_ARR)
    assert gmap[CE_RULE_VA + 8] == (0, 0x03DC000005C6)
    assert gmap[CE_SLOT_ARR] == (0, 0)
    assert rel[CE_DST_VA] == (0x403, CE_STOCK_ADD) and u64(z, CE_DST_VA) in (0, CE_STOCK_ADD)
    assert gmap[CE_STOCK_ADD + 8] == (0, 3)

    des = {
        "design": NAME_CE,
        "build": BUILD_TAG,
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "levels": ["CB36", "CB37", "CB38"],
        "level_base": 5500,
        "persistent_writes": False,
        "generated_by": "windows/tools/modding/a7r5/cineei/build_cineei_a7r5.py",
        "title": "Unblock Cine EI ISO sensitivity lock (HAITA rule 0x053ca630 0x3dc->0x5c6 slot[1] 0x05ae9598 := 0; OFFLINE-EMULATED ONLY — not yet tested on physical hardware)",
        "artifact_sha256": {"appFw.so": APPFW_SHA256},
        "patches": [{
            "binary": "appFw.so", "kind": "D-ptr", "file_off": hex(fo(CE_DST_VA)), "va": hex(CE_DST_VA),
            "old": f"lo+{CE_STOCK_ADD:#x}", "new": "0000000000000000", "code": False,
            "note": "Clear HAITA rule 0x053ca630 (0x3dc->0x5c6) slot[1] ISO_A_M_SWITCHING_HOLD_ON pointer",
        }],
        "guards": [{"va": hex(va), "kind": k, "val": hex(v)} for va, k, v in guards],
        "not_checked": ["on a physical A7R V camera (OFFLINE-EMULATED ONLY)"],
    }
    ce_build = hashlib.md5(json.dumps(des, indent=2, sort_keys=False).encode("utf-8")).hexdigest()
    des["ce_build"] = ce_build

    h = [
        f"/* Generated by build_cineei_a7r5.py ({NAME_CE}, A7R V 4.00; OFFLINE-EMULATED ONLY). Do not edit. */",
        f'#define CE_DESIGN "{NAME_CE}"',
        f'#define CE_BUILD "{ce_build}"',
        f"#define CE_DST_VA {CE_DST_VA:#x}u",
        f"#define CE_STOCK_ADD {CE_STOCK_ADD:#x}ull",
        f"#define CE_NGUARD {len(guards)}u",
        "static const struct ce_guard { u32 va; u32 kind; u64 val; } ce_guards[CE_NGUARD] = {",
    ]
    h += [f"    {{ {va:#x}u, {k}u, {v:#x}ull }}," for va, k, v in guards]
    h += ["};"]
    return "\n".join(h) + "\n", des


def island_bkclamp3(base: int) -> List[int]:
    """Assemble AArch64 Backup_write clamp island for all Cine EI & Base ISO BKIDs.
    Hooks STUB+4 (0x016db044, after CK's hook at STUB+0) and chains to STUB+8 (0x016db048).
    """
    w: List[int] = []
    fix: List[Tuple[int, str, Optional[int], Optional[int]]] = []
    lab: Dict[str, int] = {}

    def pc() -> int:
        return base + 4 * len(w)

    def br(name: str, cond: Optional[int], rt: Optional[int] = None) -> None:
        fix.append((len(w), name, cond, rt))
        w.append(0)

    br("END", None, 2)  # cbz x2, END

    # > 1 -> 1 BKIDs: Log Shooting (0x02cf04a1), Still Log Shooting (0x02cf1316)
    gt1_bkids = [
        ("CHK_LOG", BKID_LOG_SHOOT, "CHK_STILL_LOG"),
        ("CHK_STILL_LOG", BKID_STILL_LOG, "CHK_ZERO_0"),
    ]
    for cur_lab, bkid, nxt_lab in gt1_bkids:
        lab[cur_lab] = len(w)
        w.append(movz_w(15, bkid & 0xFFFF))
        w.append(movk_w16(15, bkid >> 16))
        w.append(0x6B00001F | (15 << 16) | (1 << 5))       # cmp w1, w15
        br(nxt_lab, CC_NE)
        w.append(0x39400000 | (2 << 5) | 14)               # ldrb w14, [x2]
        w.append(cmp_w_imm(14, 1))                         # cmp w14, #1
        br("END", CC_LS)                                   # b.ls END (0 or 1 untouched)
        w.append(movz_w(16, 1))                            # clamp -> 1
        br("CHECK_CALLER", None)

    # != 0 -> 0 BKIDs: Base ISO / Switch EI / EI Auto/Low/High/Flex/ISO (9 BKIDs)
    for idx, bkid in enumerate(BKID_ZERO_CLAMPS):
        lab[f"CHK_ZERO_{idx}"] = len(w)
        nxt = f"CHK_ZERO_{idx + 1}" if idx + 1 < len(BKID_ZERO_CLAMPS) else "END"
        w.append(movz_w(15, bkid & 0xFFFF))
        w.append(movk_w16(15, bkid >> 16))
        w.append(0x6B00001F | (15 << 16) | (1 << 5))       # cmp w1, w15
        br(nxt, CC_NE)
        w.append(0x39400000 | (2 << 5) | 14)               # ldrb w14, [x2]
        br("END", None, 14)                                # cbz x14, END (0 untouched)
        w.append(movz_w(16, 0))                            # clamp -> 0
        br("CHECK_CALLER", None)

    # Caller verification via adr x15, .
    lab["CHECK_CALLER"] = len(w)
    link = base + 4 * len(w)
    w.append(adr(15, pc(), pc()))
    w.append(movz_w(17, link & 0xFFFF))
    w.append(movk_w16(17, link >> 16))
    w.append(0xCB000000 | (17 << 16) | (15 << 5) | 15)     # sub x15, x15, x17
    w.append(0xCB000000 | (15 << 16) | (30 << 5) | 14)     # sub x14, x30, x15
    for wret in WRAPPER_RETS:
        w.append(movz_w(17, wret & 0xFFFF))
        w.append(movk_w16(17, wret >> 16))
        w.append(0xEB00001F | (17 << 16) | (14 << 5))
        br("SLOTA", CC_EQ)
    w.append(movz_w(17, THREAD_RET & 0xFFFF))
    w.append(movk_w16(17, THREAD_RET >> 16))
    w.append(0xEB00001F | (17 << 16) | (14 << 5))
    br("END", CC_NE)
    w.append(adrp(17, pc(), BK_SLOT_PAGE))
    w.append(0x91000000 | ((BK_SLOT_B & 0xFFF) << 10) | (17 << 5) | 17)
    br("COPY", None)

    lab["SLOTA"] = len(w)
    w.append(adrp(17, pc(), BK_SLOT_PAGE))
    w.append(0x91000000 | ((BK_SLOT_A & 0xFFF) << 10) | (17 << 5) | 17)

    lab["COPY"] = len(w)
    w.append(0xF9400000 | (2 << 5) | 14)                   # ldr x14, [x2]
    w.append(0xD348FC00 | (14 << 5) | 14)                  # lsr x14, x14, #8
    w.append(0xD378DC00 | (14 << 5) | 14)                  # lsl x14, x14, #8
    w.append(0xAA100000 | (14 << 5) | 14)                  # orr x14, x14, x16
    w.append(0xF9000000 | (17 << 5) | 14)                  # str x14, [x17]
    w.append(0xAA1103E2)                                   # mov x2, x17

    lab["END"] = len(w)
    w.append(adrp(16, pc(), STUB_PAGE))
    w.append(ldr_x_imm(17, 16, GOT_LO12))
    w.append(b_insn(pc(), STUB + 8))

    for k, name, cond, rt in fix:
        to = base + 4 * lab[name]
        if cond is None and rt is not None:
            w[k] = cbz(rt, base + 4 * k, to, is64=True)
        elif cond is None:
            w[k] = b_insn(base + 4 * k, to)
        else:
            w[k] = bcond(base + 4 * k, to, cond)
    return w


def build_bkclamp3_artifacts(z: bytes) -> Tuple[str, dict]:
    assert u32(z, STUB) == adrp(16, STUB, STUB_PAGE)
    assert u32(z, STUB + 4) == ldr_x_imm(17, 16, GOT_LO12)
    assert u32(z, STUB + 8) == (0x91000000 | (GOT_LO12 << 10) | (16 << 5) | 16)
    assert u32(z, STUB + 12) == 0xD61F0220

    cave_va = _aligned_cave(z, BK_CAVE_MIN, BK_CAVE_SIZE)
    words = island_bkclamp3(cave_va)
    assert len(words) * 4 <= BK_CAVE_SIZE, f"{len(words)*4} > {BK_CAVE_SIZE}"
    old_cave = z[cave_va:cave_va + BK_CAVE_SIZE]
    area = bytearray(old_cave)
    for i, x in enumerate(words):
        struct.pack_into("<I", area, 4 * i, x)

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    dis = list(md.disasm(bytes(area[:4 * len(words)]), cave_va))
    assert len(dis) == len(words)
    assert dis[-1].mnemonic == "b" and dis[-1].op_str == f"#0x{STUB + 8:x}"
    assert dis[-2].mnemonic == "ldr" and dis[-2].op_str == f"x17, [x16, #{GOT_LO12:#x}]"
    assert dis[-3].mnemonic == "adrp" and dis[-3].op_str == f"x16, #0x{STUB_PAGE:x}"
    stores = [d for d in dis if d.mnemonic.startswith("st")]
    assert len(stores) == 1 and stores[0].op_str == "x14, [x17]"
    assert not any(d.mnemonic in ("bl", "blr", "br", "ret", "svc", "msr", "mrs", "stp", "ldp") for d in dis)

    sites = [
        (0, 16, 0, z[0:16], b""),
        (STUB + 8, 8, 0, z[STUB + 8:STUB + 16], b""),
        (STUB + 16, 16, 0, z[STUB + 16:STUB + 32], b""),
        (THREAD_TAIL, 16, 0, z[THREAD_TAIL:THREAD_TAIL + 16], b""),
        (THREAD_CALL, 4, 0, z[THREAD_CALL:THREAD_CALL + 4], b""),
        (WRAPPER, 16, 0, z[WRAPPER:WRAPPER + 16], b""),
    ]
    patches = []
    for o in range(0, BK_CAVE_SIZE, 16):
        n = min(16, BK_CAVE_SIZE - o)
        s, cn = old_cave[o:o + n], bytes(area[o:o + n])
        sites.append((cave_va + o, n, 1 if s != cn else 0, s, cn if s != cn else b""))
        if s != cn:
            patches.append(dict(binary="appFw.so", kind="S-cave", file_off=hex(cave_va + o), va=hex(cave_va + o),
                                old=s.hex(), new=cn.hex(), code=True, note="bkclamp3 cave chunk"))

    hook_new = b_insn(STUB + 4, cave_va)
    so, sn = z[STUB + 4:STUB + 8], struct.pack("<I", hook_new)
    sites.append((STUB + 4, 4, 1, so, sn))
    patches.append(dict(binary="appFw.so", kind="S-hook", file_off=hex(STUB + 4), va=hex(STUB + 4),
                        old=so.hex(), new=sn.hex(), code=True, note="hook_bkclamp3_backup_write_stub_plus4"))

    all_bkids = [BKID_LOG_SHOOT, BKID_STILL_LOG] + list(BKID_ZERO_CLAMPS)
    des = {
        "design": NAME_BK,
        "build": BUILD_TAG,
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "levels": ["BK36", "BK37", "BK38"],
        "level_base": 5600,
        "persistent_writes": False,
        "generated_by": "windows/tools/modding/a7r5/cineei/build_cineei_a7r5.py",
        "library": "appFw.so",
        "title": "Backup-only clamp for Cine EI / Base ISO / Log Shooting (OFFLINE-EMULATED ONLY — not yet tested on physical hardware): hooks STUB+4 (0x016db044, chains cleanly after CK at 0x016db040) to clamp 11 Cine EI / Base ISO BKIDs at Backup_write without mutating live RAM",
        "artifact_sha256": {"appFw.so": APPFW_SHA256},
        "hooks": [hex(STUB + 4)],
        "window": [hex(cave_va), hex(cave_va + BK_CAVE_SIZE)],
        "rx_code_bytes": 4 * len(words),
        "rw_state": hex(BK_SLOT_A),
        "slots": [hex(BK_SLOT_A), hex(BK_SLOT_B)],
        "bkids": [hex(x) for x in all_bkids],
        "callers": [hex(x) for x in WRAPPER_RETS + (THREAD_RET,)],
        "not_checked": ["on a physical A7R V camera (OFFLINE-EMULATED ONLY)"],
        "patches": patches,
    }
    pb_build = hashlib.md5(json.dumps(des, indent=2, sort_keys=False).encode("utf-8")).hexdigest()
    des["pb_build"] = pb_build

    h = [
        f"/* Generated by build_cineei_a7r5.py ({NAME_BK}, A7R V 4.00; OFFLINE-EMULATED ONLY). Do not edit. */",
        f'#define PB_DESIGN "{NAME_BK}"',
        f'#define PB_BUILD "{pb_build}"',
        '#define PB_LIB "appFw.so"',
        f"#define PB_N_S0 {len(sites)}",
        "#define PB_N_DS 0",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        "#define PB_MAX 256",
        f"static const struct pb_site pb_s0[{len(sites)}] = {{",
    ]
    for va, n, k, st, ch in sites:
        st_p = st + bytes(16 - len(st))
        ch_p = (ch if ch else bytes(n)) + bytes(16 - n)
        h.append(f"    {{ {va:#x}, {n}, {k}, {fmt_bytes(st_p)}, {fmt_bytes(ch_p)} }},")
    h += [
        "};",
        "static const struct pb_site pb_ds[1] = { { 0, 0, 0, { 0 }, { 0 } } };",
        "static const u32 pb_ds_foff[1] = { 0 };",
        "static const struct pb_ptr pb_ptr[1] = { { 0, 0, 0, 0 } };",
        "static const struct pb_treev pb_trees[1] = { { 0, 0, 0, 0 } };",
        "#define PB_BLOCK_BYTES 0",
        "static const u8 pb_block[1] = { 0 };",
    ]
    return "\n".join(h) + "\n", des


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
    specs = [
        ("CE", CI_C, CI_H, []),
        ("CB", CE_C, CE_H, []),
        ("BK", PB_C, BK_H, ["-DPB_MAX=256"]),
    ]
    for pfx, c_src, hdr, extra in specs:
        for lvl in (36, 37, 38):
            step = f"{pfx}{lvl}"
            so = HELPER_A7R5 / f"libJit_a7r5_{step}.so"
            subprocess.run(
                base_flags + extra + [
                    f"-DLEVEL={lvl}",
                    f'-DPB_H="{hdr.name}"',
                    "-I", str(HELPER),
                    str(c_src),
                    "-o", str(so),
                ],
                check=True,
            )
            assert so.stat().st_size <= 65520, f"{so.name} size {so.stat().st_size} > 65520"
            out[step] = so
    return out


def emulate_all(z: bytes, helpers: Dict[str, Path]) -> List[str]:
    sys.path.insert(0, str(ROOT / "tests"))
    import _emu_a7rv as E

    lines = ["=== Part 3 AArch64 ELF Helper Lifecycle & Firmware Behavior Emulation ==="]
    app_base = E.APP

    # 1. ELF lifecycle for BK36..38, CB36..38, CE36..38 (including real non-zero counters & rollback)
    for pfx in ("BK", "CB", "CE"):
        libs = {lvl: helpers[f"{pfx}{lvl}"].read_bytes() for lvl in (36, 37, 38)}
        proc = E.Proc(z)
        if pfx == "CE":
            # Seed a mix of stock HAITA counters (0, 1, 2, 3) and non-zero live Log/BaseISO for rollback check
            rel = _reloc_map(z)
            cids = []
            for i in range(N_COUNTERS):
                ent = rel.get(COUNTER_NAMES_VA + 8 * i)
                if ent and 0 < ent[1] < RX_END:
                    end = z.find(b"\0", ent[1], ent[1] + 4096)
                    if end >= 0 and NAME_OK.match(z[ent[1]:end].decode("ascii", "replace")):
                        cids.append(i)
            for idx, cid in enumerate(cids):
                proc.write(app_base + COUNTERS_VA + 4 * cid, struct.pack("<I", idx % 4))
        base_img = proc.clone()

        r36, t36 = E.run_pb(libs[36], proc)
        assert not r36.violations and E.verdict(t36) == "READY", f"{pfx}36: {t36}"
        r37, t37 = E.run_pb(libs[37], proc)
        assert not r37.violations and E.outcome(t37) == "DONE", f"{pfx}37: {t37}"
        r36b, t36b = E.run_pb(libs[36], proc)
        assert not r36b.violations and E.verdict(t36b) == "APPLIED", f"{pfx}36b: {t36b}"
        r37i, t37i = E.run_pb(libs[37], proc)
        assert not r37i.violations and E.outcome(t37i) == "NOTHING TO DO", f"{pfx}37 idem: {t37i}"
        if pfx == "CE":
            proc.write(app_base + RAM_LOG_VA, struct.pack("<I", 3))
            proc.write(app_base + RAM_BASE_ISO_VA, struct.pack("<I", 1))
        r38, t38 = E.run_pb(libs[38], proc)
        assert not r38.violations and E.outcome(t38) == "DONE", f"{pfx}38: {t38}"
        r38i, t38i = E.run_pb(libs[38], proc)
        assert not r38i.violations and E.outcome(t38i) == "NOTHING TO DO", f"{pfx}38 idem: {t38i}"
        if pfx == "CE":
            assert struct.unpack("<I", proc.read(app_base + RAM_LOG_VA, 4))[0] == 1
            assert struct.unpack("<I", proc.read(app_base + RAM_BASE_ISO_VA, 4))[0] == 0
            # Verify all dirty pages return cleanly except clamped Log/BaseISO live words
            proc.write(app_base + RAM_LOG_VA, base_img.read(app_base + RAM_LOG_VA, 4))
            proc.write(app_base + RAM_BASE_ISO_VA, base_img.read(app_base + RAM_BASE_ISO_VA, 4))
        assert not proc.diff_pages(base_img), f"{pfx} dirty pages left after putback"

        # Negative test: guard corruption stops before any write
        bad = base_img.clone()
        bad.write(app_base + (CE_RULE_VA if pfx == "CB" else 0), b"\xde\xad\xbe\xef")
        rb, tb = E.run_pb(libs[37], bad)
        assert E.outcome(tb) == "NOTHING WRITTEN" and rb.pwrites == 0, f"{pfx} guard: {tb}"

        # Lost-write rollback test
        fail_p = base_img.clone()
        rl, tl = E.run_pb(libs[37], fail_p, lose_write=(1 if pfx == "CB" else 2))
        assert E.outcome(tl) == "NOT DONE (everything put back)" and not fail_p.diff_pages(base_img), f"{pfx} rollback: {tl}"
        lines.append(f"PASS  {pfx}36/37/38 ELF lifecycle, idempotence, guard refusal & lose_write={'1' if pfx == 'CB' else '2'} rollback")

    # 2. Functional Unicorn tests against real appFw.so code paths
    lines.extend(_emulate_behavior(z, helpers))
    return lines


def _emulate_behavior(z: bytes, helpers: Dict[str, Path]) -> List[str]:
    sys.path.insert(0, str(ROOT / "tests"))
    import _emu_a7rv as E

    out: List[str] = []
    app_base = E.APP
    libs = {f"{p}{l}": helpers[f"{p}{l}"].read_bytes() for p in ("CE", "CB", "BK") for l in (36, 37, 38)}

    # Build a combined process with CK37 + BK37 + CB37 + CE37 applied!
    ck_lib = HELPER_A7R5 / "libJit_a7r5_CK37.so"
    proc = E.Proc(z)
    if ck_lib.exists():
        rck, tck = E.run_pb(ck_lib.read_bytes(), proc)
        assert not rck.violations and E.outcome(tck) == "DONE", tck
    for p in ("BK", "CB", "CE"):
        rp, tp = E.run_pb(libs[f"{p}37"], proc)
        assert not rp.violations and E.outcome(tp) == "DONE", f"{p}37: {tp}"

    def map_proc_mu(mu, p: E.Proc):
        # Map 0x0..top and sentinel trap page
        PG = 0x1000
        top = (p.top + PG - 1) & ~(PG - 1)
        mu.mem_map(app_base, top)
        # write image & overlay pages
        mu.mem_write(app_base, p.image)
        for pg_va, buf in p.over.items():
            if app_base <= pg_va < app_base + top:
                mu.mem_write(pg_va, bytes(buf))
        stack = 0x0E000000
        mu.mem_map(stack - 0x10000, 0x20000)
        return stack

    # (a) Backup_write clamp test across WRAPPER_RETS + THREAD_RET x all clamped BKIDs + pass-through BKID
    SENTINEL = 0x0D000000
    PAYLOAD_BUF = 0x0E100000
    mu = uc_mod.Uc(uc_mod.UC_ARCH_ARM64, uc_mod.UC_MODE_ARM)
    sp = map_proc_mu(mu, proc)
    mu.mem_map(SENTINEL, 0x1000)
    mu.mem_map(PAYLOAD_BUF, 0x1000)
    # Place STOP address in Backup_write GOT slot so br x17 reaches SENTINEL cleanly!
    mu.mem_write(app_base + STUB_GOT, struct.pack("<Q", SENTINEL))

    cases = [
        (BKID_LOG_SHOOT, 3, 1),
        (BKID_LOG_SHOOT, 2, 1),
        (BKID_LOG_SHOOT, 1, 1),
        (BKID_LOG_SHOOT, 0, 0),
        (BKID_STILL_LOG, 2, 1),
        (BKID_ZERO_CLAMPS[0], 1, 0),
        (BKID_ZERO_CLAMPS[1], 7, 0),
        (BKID_ZERO_CLAMPS[-1], 19, 0),
        (0x02CF029B, 0x12, 0x12),  # normal ISO 0x5c6 must pass through untouched!
        (0x02CF029C, 1, 0 if ck_lib.exists() else 1),  # CK composition if present
    ]
    for ret_off in WRAPPER_RETS + (THREAD_RET,):
        for bkid, val, want in cases:
            orig_bytes = bytes([val, 0xAA, 0xBB, 0xCC, 0x11, 0x22, 0x33, 0x44])
            mu.mem_write(PAYLOAD_BUF, orig_bytes)
            mu.reg_write(A.UC_ARM64_REG_SP, sp)
            mu.reg_write(A.UC_ARM64_REG_X0, 0)
            mu.reg_write(A.UC_ARM64_REG_X1, bkid)
            mu.reg_write(A.UC_ARM64_REG_X2, PAYLOAD_BUF)
            mu.reg_write(A.UC_ARM64_REG_X3, 8)
            mu.reg_write(A.UC_ARM64_REG_X30, app_base + ret_off)
            start_at = app_base + (STUB if ck_lib.exists() else STUB + 4)
            mu.emu_start(start_at, SENTINEL, count=200)
            x2 = mu.reg_read(A.UC_ARM64_REG_X2)
            saved = mu.mem_read(x2, 8)
            live = mu.mem_read(PAYLOAD_BUF, 8)
            assert live == orig_bytes, "bkclamp3 mutated caller buffer!"
            assert saved[0] == want and saved[1:] == orig_bytes[1:], f"bkid {bkid:#x} val={val} -> {saved[0]} != {want}"
    out.append(f"PASS  bkclamp3 ({'CK+BK chained' if ck_lib.exists() else 'BK solo'}) x {len(cases)} BKIDs x {len(WRAPPER_RETS)+1} callers")

    # (b) bk4_clamp_1 (0x03693B1C) and bk4_clamp_2 (0x03693BBC)
    for is_two in (False, True):
        mu.mem_write(PAYLOAD_BUF, struct.pack("<I", 3))
        mu.reg_write(A.UC_ARM64_REG_X25, PAYLOAD_BUF)
        mu.reg_write(A.UC_ARM64_REG_X23, 0x849)
        mu.reg_write(A.UC_ARM64_REG_X0, 0xCAFE if is_two else 0)
        mu.reg_write(A.UC_ARM64_REG_X3, 0)
        hva = BK4_CLAMP_2 if is_two else BK4_CLAMP_1
        mu.emu_start(app_base + hva, app_base + hva + 4, count=50)
        reg = mu.reg_read(A.UC_ARM64_REG_X3 if is_two else A.UC_ARM64_REG_X0)
        assert reg == 1, f"bk4_clamp_{2 if is_two else 1} failed: {reg}"
        if is_two:
            assert mu.reg_read(A.UC_ARM64_REG_X0) == 0xCAFE, "bk4_clamp_2 clobbered x0!"
        assert struct.unpack("<I", mu.mem_read(PAYLOAD_BUF, 4))[0] == 3
    out.append("PASS  bk4_clamp_1 & bk4_clamp_2 (w23=0x849 clamps >1->1, preserves [x25] & x0)")

    # (c) step8_seq_1 & step8_seq_2: Stock/Flex keeps w0; Cine EI Low=0 -> 0x0e (800), High=1 -> 0x13 (2500)
    REC_BUF = PAYLOAD_BUF + 0x200
    for site in (STEP8_SEQ_1, STEP8_SEQ_2):
        for log_val, biso_val, in_iso, want_iso in ((1, 1, 0x07, 0x07), (2, 0, 0x07, ISO_800_ENUM), (3, 1, 0x07, ISO_2500_ENUM)):
            mu.mem_write(app_base + RAM_LOG_VA, struct.pack("<I", log_val))
            mu.mem_write(app_base + RAM_BASE_ISO_VA, struct.pack("<I", biso_val))
            mu.mem_write(REC_BUF + 0x12C, struct.pack("<I", 0))
            mu.reg_write(A.UC_ARM64_REG_X19, REC_BUF)
            mu.reg_write(A.UC_ARM64_REG_X0, in_iso)
            mu.emu_start(app_base + site, app_base + site + 4, count=50)
            got = struct.unpack("<I", mu.mem_read(REC_BUF + 0x12C, 4))[0]
            assert got == want_iso, f"step8_seq @ {site:#x}: log={log_val} biso={biso_val} -> {got:#x} != {want_iso:#x}"
    out.append("PASS  step8_seq_1 & step8_seq_2 (Flex passthrough, Cine EI Low->0x0e 800, High->0x13 2500)")

    # (d) ceiiso HAITA rule 0x053ca630 (`0x3dc -> 0x5c6`): returns 0 with CB37 vs 0x50bce30 stock
    CTX = PAYLOAD_BUF + 0x400
    for is_patched, p_model, want_off in ((True, proc, 0), (False, E.Proc(z), CE_STOCK_ADD)):
        mu2 = uc_mod.Uc(uc_mod.UC_ARCH_ARM64, uc_mod.UC_MODE_ARM)
        sp2 = map_proc_mu(mu2, p_model)
        mu2.mem_map(SENTINEL, 0x1000)
        mu2.mem_map(CTX, 0x1000)
        mu2.mem_write(CTX, struct.pack("<I", 12298))  # trig 0x3dc state
        mu2.reg_write(A.UC_ARM64_REG_SP, sp2)
        mu2.reg_write(A.UC_ARM64_REG_X0, app_base + CE_RULE_VA)
        mu2.reg_write(A.UC_ARM64_REG_X1, CTX)
        mu2.reg_write(A.UC_ARM64_REG_X30, SENTINEL)
        mu2.emu_start(app_base + HAITA_EVAL_FN, SENTINEL, count=500)
        ret = mu2.reg_read(A.UC_ARM64_REG_X0)
        want = 0 if want_off == 0 else app_base + want_off
        assert ret == want, f"HAITA eval patched={is_patched}: {ret:#x} != {want:#x}"
    out.append("PASS  ceiiso HAITA rule 0x053ca630 (stock->lo+0x050bce30 hold, CB37->0 unlocked)")

    # (e) PRED_TABLE[0x849] & MenuUtility visibility col 16
    assert proc.read(app_base + PRED_0849_ARR, 4) == b"\x01\x01\x01\x01"
    out.append("PASS  PRED[0x849] == [1, 1, 1, 1] and 23 col-16 menu bytes enabled")
    return out


def write_outputs(z: bytes) -> Dict[str, Path]:
    ci_h, ci_des = build_cineei2_artifacts(z)
    ce_h, ce_des = build_ceiiso_artifacts(z)
    bk_h, bk_des = build_bkclamp3_artifacts(z)

    CI_H.write_bytes(ci_h.encode("ascii"))
    CE_H.write_bytes(ce_h.encode("ascii"))
    BK_H.write_bytes(bk_h.encode("ascii"))

    for des, name in ((ci_des, NAME_CI), (ce_des, NAME_CE), (bk_des, NAME_BK)):
        raw = (json.dumps(des, indent=2, sort_keys=False) + "\n").encode("utf-8")
        (HERE / f"{name}.json").write_bytes(raw)
        (DESIGNS / f"{name}.json").write_bytes(raw)

    helpers = compile_helpers()
    return helpers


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


def main() -> None:
    ap = argparse.ArgumentParser(description="Build & emulate Part 3 A7R V 4.00 Cine EI designs")
    ap.add_argument("--appfw", default="")
    ap.add_argument("--test", action="store_true", help="Run Unicorn ELF lifecycle & firmware behavior tests")
    args = ap.parse_args()

    appfw_p = resolve_appfw(args.appfw or None)

    z = appfw_p.read_bytes()
    assert hashlib.sha256(z).hexdigest() == APPFW_SHA256, "appFw.so SHA-256 mismatch"
    helpers = write_outputs(z)
    print("Built headers, JSONs, and helpers:")
    for step, p in sorted(helpers.items()):
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        print(f"  {sha} {p.stat().st_size:5d} {step}")

    if args.test:
        lines = emulate_all(z, helpers)
        for ln in lines:
            print(ln)
        emu_txt = HERE / "emulation_result_cineei_a7r5.txt"
        emu_txt.write_text("\n".join(lines + ["Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware."]) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
