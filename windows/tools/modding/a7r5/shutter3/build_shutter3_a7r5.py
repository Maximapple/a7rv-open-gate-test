#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Build, pack, and emulate shutterangle3_a7r5_v1 for Sony ILCE-7RM5 (A7R V) 4.00.

Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Ported from the hardware-verified A7 IV 6.02 shutterangle3 design (`9e5a59c`) with
all Step 2/3a/3b fixes baked in from day 1:
  - No `cbnz w2` bypass in `hook_set_shut_seq` (A7R V dial/button wrap callers at
    0x01b7027c, 0x01b76080, 0x02325cf8, 0x02326f60 pass w2=1); all 3 internal LR
    bypasses (`0x01c9db30`, `0x01b66908`, `0x01b669c8`) preserved.
  - Pre-remap hook at `ADDR_KEY_REMAP_BL` (`0x01ec7580` -> `0x017fb9a4`), never
    post-remap; clears BOTH `buf_key` (`[x29,#0x1f8]`) and `out_key` (`[x29,#0x80]`)
    to `KEY_NONE` (`0x20000001`) in Movie/S&Q Manual/Tv while passing Stills through.
  - Exact A7R V `.uxc` raw `"${v1}"` format IDs (`0x0200A0C2` OSD, `0x0200A0B3` Footer;
    never `0x0200A252` `"${v1}.${v2}"`), with `OSD_HALIGN_CENTER` (`0x02066026`).
  - Lock-free mode gating across A7R V `sysmode` (`15`=Movie S, `16`=Movie M, `20`=S&Q S,
    `21`=S&Q M, `27`=Movie Flex, `28`=S&Q Flex when `ADDR_GET_FLEX_TV_MANUAL` == 2).
  - Volatile RAM-only `.bss` state at `0x08E83800` (disjoint from all sibling branches
    and reserved Part 2/Part 3 ranges); zero `Backup_write` / flash persistence.
  - Disjoint RX code cave (`0x016B0020..0x016B2020`) in dead `.rela.dyn` R_AARCH64_ABS64
    records and level prefix `SA` (`SA36`/`SA37`/`SA38` -> levels `5136..5138`).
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
PB_H = HELPER / "expected_pb_shutterangle3_a7r5_v1.h"

NAME = "shutterangle3_a7r5_v1"
BUILD_TAG = "a7r5_400"
LEVEL_PREFIX = "SA"
LEVEL_NUMS = (36, 37, 38)
APPFW_SHA256 = "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"

# Disjoint memory reservations (verified against origin/master, origin/pr9, all fork/feat/*):
# Part 1 (this design, SA): RX 0x016B0020..0x016B2020, RW 0x08E83800..0x08E83900
# Part 2 (reserved CI/CK):  RX 0x016B4010..0x016B8010, RW 0x08E83A00..0x08E83B00
# Part 3 (reserved CE/CB/BK): RX 0x016BC020..0x016C2020, RW 0x08E83C00..0x08E83D00
RELA_DYN_OFF  = 0x00010298
RX_CAVE_BASE  = 0x016B0020
RX_CAVE_LIMIT = 0x016B2020
RW_STATE_BASE = 0x08E83800
RW_STATE_SIZE = 0x0100

OFF_MAGIC      = 0x00
OFF_ENABLED    = 0x04
OFF_ANGLE_IDX  = 0x08
OFF_GUARD      = 0x0C
OFF_LAST_FPS   = 0x10
OFF_TGT_NUMER  = 0x14
OFF_TGT_DENOM  = 0x18
OFF_ACT_NUMER  = 0x1C
OFF_ACT_DENOM  = 0x20
OFF_MODE_OK    = 0x24
OFF_TOGGLE_CNT = 0x28
OFF_APPLY_CNT  = 0x2C
OFF_LAST_KEY   = 0x30
OFF_OSD_CNT    = 0x34

STATE_MAGIC = 0x41375235  # 'A7R5'
DEFAULT_ANGLE_IDX = 6     # 180 deg
TOGGLE_KEY_C1        = 0x02150000
TOGGLE_KEY_C1_OFF    = 0x02150001
TOGGLE_KEY_C1_REPEAT = 0x02150002
KEY_NONE             = 0x20000001
KEY_CUR_SHUTTER      = 0x0399
OSD_SENTINEL         = 0x41
OSD_RAW_STR_PAT      = 0x0200A0C2  # "${v1}" in A7R V 4.00 .uxc
OSD_HALIGN_CENTER    = 0x02066026
OSD_FOOTER_PAT       = 0x0200A0B3  # "${v1}" in A7R V 4.00 .uxc

# Verified A7R V 4.00 firmware addresses (appFw.so)
ADDR_SET_SHUT_SEQ          = 0x02775248
RET_BYPASS_MODE_SYNC       = 0x01C9DB30
RET_BYPASS_ABS_A           = 0x01B66908
RET_BYPASS_ABS_B           = 0x01B669C8

ADDR_MOVIE_FPS_SYNC_A      = 0x0260A1E4
ADDR_FILE_FORMAT_SYNC      = 0x0260A690
ADDR_SQ_FPS_SYNC           = 0x026CB000
ADDR_SQ_FPS_SYNC_PROP      = 0x02C9D4DC
# Property-side Movie FPS sync slots (ff=5..10 and ff=12), stride 0x88 descending
MOVIE_FPS_PROP_SYNCS = (
    ("sync_mfps_ff12", 0x02C95A60),
    ("sync_mfps_ff10", 0x02C95AE8),
    ("sync_mfps_ff09", 0x02C95B70),
    ("sync_mfps_ff08", 0x02C95BF8),
    ("sync_mfps_ff07", 0x02C95C80),
    ("sync_mfps_ff06", 0x02C95D08),
    ("sync_mfps_ff05", 0x02C95D90),
)

ADDR_KEY_REMAP_BL          = 0x01EC7580
ADDR_KEY_REMAP_FN          = 0x017FB9A4

ADDR_OSD_FORMAT            = 0x023FE74C
ADDR_OSD_FORMAT_EPILOGUE   = 0x023FEBF8

ADDR_OSD_VIEW_MP           = 0x0187AD88
ADDR_OSD_VIEW_MP_JOIN      = 0x0187AE18
ADDR_OSD_LV1               = 0x021CF2D8
ADDR_OSD_LV1_JOIN          = 0x021CF264
ADDR_OSD_LV2               = 0x021D4B4C
ADDR_OSD_LV2_JOIN          = 0x021D4AD8
ADDR_OSD_LV3               = 0x021DB820
ADDR_OSD_LV3_JOIN          = 0x021DB7AC

ADDR_VIEW_MP_UPDATE        = 0x0187AE8C
ADDR_VIEW_MP_UPDATE_DRAW   = 0x0187AE94
ADDR_VIEW_MP_UPDATE_RET    = 0x0187AF3C

ADDR_MP_DESC_MODE_BL       = 0x0187B8C4
ADDR_MP_SYNC_MODE_BL       = 0x0187BA3C
ADDR_WIDGET_GET_MODE       = 0x016D9BD0
ADDR_WIDGET_SET_MODE       = 0x016DCBC0

ADDR_FOOTER_TOUCH_SHUTTER  = 0x02405360
ADDR_FOOTER_TOUCH_CONT     = 0x02405364

ADDR_BUILD_VALID_LIST      = 0x02DC3024
ADDR_SYSMODE_IS_SQ         = 0x02DBEFB0
ADDR_GET_EXP_MODE          = 0x028C0AE8
ADDR_GET_FLEX_TV_MANUAL    = 0x028CCDB0
ADDR_GET_CUR_SHUTTER       = 0x028A8338
ADDR_GET_LIMIT_MODE        = 0x028D69E0
ADDR_GET_FILE_FORMAT       = 0x028AAD10
ADDR_GET_MOVIE_FPS_SLOTS   = 0x028AAD60
ADDR_GET_SQ_FPS            = 0x028ABF58
ADDR_MODEL_NOTIFY          = 0x0252D80C
ADDR_LOCK_ACQUIRE          = 0x02E7D208
ADDR_LOCK_RELEASE          = 0x02E7CEE4
ADDR_CTRL_LOCK             = 0x02542A30
ADDR_CTRL_UNLOCK           = 0x02542A40
ADDR_OSD_TOKEN_SLOT        = 0x01834410
ADDR_OSD_TOKEN_SET_STR     = 0x01817BFC
ADDR_TOKEN_LIST_CLEAR      = 0x01817C44

ANGLES_MDEG = [
    360000, 300000, 270000, 240000, 216000, 210000, 180000, 172800, 150000,
    144000, 120000, 90000, 86400, 72000, 45000, 30000, 22500, 11250, 5600,
]

ANGLES_OSD = [
    "360\u00b0", "300\u00b0", "270\u00b0", "240\u00b0",
    "216\u00b0", "210\u00b0", "180\u00b0", "172.8\u00b0",
    "150\u00b0", "144\u00b0", "120\u00b0", "90\u00b0",
    "86.4\u00b0", "72\u00b0", "45\u00b0", "30\u00b0",
    "22.5\u00b0", "11.25\u00b0", "5.6\u00b0",
]

MOVIE_FPS_X100 = [5994, 5000, 2997, 2500, 2398, 11988, 10000, 2398, 2400]
SQ_FPS_LIST = [240, 200, 120, 100, 60, 50, 30, 25, 15, 12, 8, 6, 4, 3, 2, 1]

COND = {
    "eq": 0x0, "ne": 0x1, "hs": 0x2, "cs": 0x2, "lo": 0x3, "cc": 0x3,
    "mi": 0x4, "pl": 0x5, "vs": 0x6, "vc": 0x7, "hi": 0x8, "ls": 0x9,
    "ge": 0xA, "lt": 0xB, "gt": 0xC, "le": 0xD, "al": 0xE,
}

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
    raise FileNotFoundError(
        "A7R V 4.00 appFw.so not found; pass --appfw or set A7RV_APPFW / A7RV_FW"
    )


def _reg(name: str) -> Tuple[int, int]:
    if name in ("sp", "xzr"):
        return 31, 1
    if name in ("wsp", "wzr"):
        return 31, 0
    if name[0] in ("x", "X"):
        return int(name[1:]), 1
    if name[0] in ("w", "W"):
        return int(name[1:]), 0
    raise ValueError(f"bad reg {name}")


class Asm:
    def __init__(self, base: int):
        self.base = base
        self.buf = bytearray()
        self.labels: Dict[str, int] = {}
        self.fixups: List[Tuple[int, str, str]] = []

    def pc(self) -> int:
        return self.base + len(self.buf)

    def emit(self, w: int):
        self.buf += struct.pack("<I", w & 0xFFFFFFFF)

    def align(self, n: int):
        while len(self.buf) % n:
            self.buf.append(0)

    def bytes_data(self, b: bytes):
        self.buf += b

    def label(self, name: str):
        assert name not in self.labels, f"duplicate label {name}"
        self.labels[name] = self.pc()

    def _ref(self, kind: str, target):
        if isinstance(target, int):
            return target
        self.fixups.append((len(self.buf), kind, target))
        return self.pc()

    def ret(self):
        self.emit(0xD65F03C0)

    def b(self, target):
        t = self._ref("b26", target)
        self.emit(0x14000000 | (((t - self.pc()) >> 2) & 0x3FFFFFF))

    def bl(self, target):
        t = self._ref("bl26", target)
        self.emit(0x94000000 | (((t - self.pc()) >> 2) & 0x3FFFFFF))

    def b_cond(self, cond: str, target):
        t = self._ref("b19", target)
        c = COND[cond]
        self.emit(0x54000000 | ((((t - self.pc()) >> 2) & 0x7FFFF) << 5) | c)

    def cbz(self, rt: str, target):
        rn, sf = _reg(rt)
        t = self._ref("b19", target)
        self.emit((sf << 31) | 0x34000000 | ((((t - self.pc()) >> 2) & 0x7FFFF) << 5) | rn)

    def cbnz(self, rt: str, target):
        rn, sf = _reg(rt)
        t = self._ref("b19", target)
        self.emit((sf << 31) | 0x35000000 | ((((t - self.pc()) >> 2) & 0x7FFFF) << 5) | rn)

    def adr(self, rd: str, target):
        rn, sf = _reg(rd)
        assert sf == 1
        t = self._ref("adr", target)
        delta = t - self.pc()
        immlo = delta & 3
        immhi = (delta >> 2) & 0x7FFFF
        self.emit(0x10000000 | (immlo << 29) | (immhi << 5) | rn)

    def adrp_add(self, rd: str, target_va: int):
        rn, sf = _reg(rd)
        assert sf == 1
        pc_page = self.pc() & ~0xFFF
        tgt_page = target_va & ~0xFFF
        page_delta = (tgt_page - pc_page) >> 12
        immlo = page_delta & 3
        immhi = (page_delta >> 2) & 0x7FFFF
        self.emit(0x90000000 | (immlo << 29) | (immhi << 5) | rn)
        self.add_imm(rd, rd, target_va & 0xFFF)

    def movz(self, rd: str, imm16: int, lsl: int = 0):
        rn, sf = _reg(rd)
        hw = lsl // 16
        self.emit((sf << 31) | 0x52800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rn)

    def movk(self, rd: str, imm16: int, lsl: int = 0):
        rn, sf = _reg(rd)
        hw = lsl // 16
        self.emit((sf << 31) | 0x72800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rn)

    def mov_imm(self, rd: str, val: int):
        _, sf = _reg(rd)
        val &= 0xFFFFFFFF if sf == 0 else 0xFFFFFFFFFFFFFFFF
        self.movz(rd, val & 0xFFFF, 0)
        for sh in (16, 32, 48):
            if sf == 0 and sh >= 32:
                break
            part = (val >> sh) & 0xFFFF
            if part:
                self.movk(rd, part, sh)

    def mov_reg(self, rd: str, rm: str):
        dn, sf = _reg(rd)
        mn, sf2 = _reg(rm)
        assert sf == sf2
        if dn == 31 or mn == 31:
            self.add_imm(rd, rm, 0)
        else:
            self.emit((sf << 31) | 0x2A0003E0 | (mn << 16) | dn)

    def add_imm(self, rd: str, rn: str, imm12: int):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        assert 0 <= imm12 < 4096
        self.emit((sf << 31) | 0x11000000 | (imm12 << 10) | (sn << 5) | dn)

    def sub_imm(self, rd: str, rn: str, imm12: int):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        assert 0 <= imm12 < 4096
        self.emit((sf << 31) | 0x51000000 | (imm12 << 10) | (sn << 5) | dn)

    def add_reg(self, rd: str, rn: str, rm: str, lsl: int = 0):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        mn, _ = _reg(rm)
        self.emit((sf << 31) | 0x0B000000 | (mn << 16) | (lsl << 10) | (sn << 5) | dn)

    def sub_reg(self, rd: str, rn: str, rm: str, lsl: int = 0):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        mn, _ = _reg(rm)
        self.emit((sf << 31) | 0x4B000000 | (mn << 16) | (lsl << 10) | (sn << 5) | dn)

    def add_uxtw(self, rd: str, rn: str, rm: str):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        mn, _ = _reg(rm)
        self.emit((sf << 31) | 0x0B204000 | (mn << 16) | (sn << 5) | dn)

    def lsl_imm(self, rd: str, rn: str, shift: int):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        assert sf == 1
        immr = (64 - shift) & 63
        imms = 63 - shift
        self.emit(0xD3400000 | (1 << 22) | (immr << 16) | (imms << 10) | (sn << 5) | dn)

    def lsr_imm(self, rd: str, rn: str, shift: int):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        assert sf == 1
        self.emit(0xD340FC00 | (1 << 22) | (shift << 16) | (sn << 5) | dn)

    def eor_imm1(self, rd: str, rn: str):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        assert sf == 0
        self.emit(0x52000000 | (sn << 5) | dn)

    def tst_low8(self, rn: str):
        sn, sf = _reg(rn)
        assert sf == 0
        self.emit(0x72001C00 | (sn << 5) | 31)

    def cmp_imm(self, rn: str, imm12: int):
        sn, sf = _reg(rn)
        assert 0 <= imm12 < 4096
        self.emit((sf << 31) | 0x7100001F | (imm12 << 10) | (sn << 5))

    def cmp_reg(self, rn: str, rm: str):
        sn, sf = _reg(rn)
        mn, sf2 = _reg(rm)
        assert sf == sf2
        self.emit((sf << 31) | 0x6B00001F | (mn << 16) | (sn << 5))

    def csel(self, rd: str, rn: str, rm: str, cond: str):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        mn, _ = _reg(rm)
        self.emit((sf << 31) | 0x1A800000 | (mn << 16) | (COND[cond] << 12) | (sn << 5) | dn)

    def mul(self, rd: str, rn: str, rm: str):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        mn, _ = _reg(rm)
        self.emit((sf << 31) | 0x1B007C00 | (mn << 16) | (sn << 5) | dn)

    def umull(self, xd: str, wn: str, wm: str):
        dn, sf = _reg(xd)
        sn, _ = _reg(wn)
        mn, _ = _reg(wm)
        assert sf == 1
        self.emit(0x9BA07C00 | (mn << 16) | (sn << 5) | dn)

    def udiv(self, rd: str, rn: str, rm: str):
        dn, sf = _reg(rd)
        sn, _ = _reg(rn)
        mn, _ = _reg(rm)
        self.emit((sf << 31) | 0x1AC00800 | (mn << 16) | (sn << 5) | dn)

    def ldr_uoff(self, rt: str, rn: str, byte_off: int):
        tn, sf = _reg(rt)
        sn, _ = _reg(rn)
        scale = 3 if sf else 2
        assert byte_off >= 0 and (byte_off & ((1 << scale) - 1)) == 0
        imm12 = byte_off >> scale
        assert imm12 < 4096
        self.emit(0xB9400000 | (sf << 30) | (imm12 << 10) | (sn << 5) | tn)

    def str_uoff(self, rt: str, rn: str, byte_off: int):
        tn, sf = _reg(rt)
        sn, _ = _reg(rn)
        scale = 3 if sf else 2
        assert byte_off >= 0 and (byte_off & ((1 << scale) - 1)) == 0
        imm12 = byte_off >> scale
        assert imm12 < 4096
        self.emit(0xB9000000 | (sf << 30) | (imm12 << 10) | (sn << 5) | tn)

    def ldrb_uoff(self, wt: str, rn: str, byte_off: int):
        tn, sf = _reg(wt)
        sn, _ = _reg(rn)
        assert sf == 0 and 0 <= byte_off < 4096
        self.emit(0x39400000 | (byte_off << 10) | (sn << 5) | tn)

    def strb_uoff(self, wt: str, rn: str, byte_off: int):
        tn, sf = _reg(wt)
        sn, _ = _reg(rn)
        assert sf == 0 and 0 <= byte_off < 4096
        self.emit(0x39000000 | (byte_off << 10) | (sn << 5) | tn)

    def ldrb_idx(self, wt: str, rn: str, wm: str):
        tn, _ = _reg(wt)
        sn, _ = _reg(rn)
        mn, _ = _reg(wm)
        self.emit(0x38604800 | (mn << 16) | (sn << 5) | tn)

    def ldrh_idx(self, wt: str, rn: str, wm: str):
        tn, _ = _reg(wt)
        sn, _ = _reg(rn)
        mn, _ = _reg(wm)
        self.emit(0x78605800 | (mn << 16) | (sn << 5) | tn)

    def ldr_w_idx(self, wt: str, rn: str, wm: str):
        tn, _ = _reg(wt)
        sn, _ = _reg(rn)
        mn, _ = _reg(wm)
        self.emit(0xB8605800 | (mn << 16) | (sn << 5) | tn)

    def ldr_x_idx(self, xt: str, rn: str, xm: str):
        tn, _ = _reg(xt)
        sn, _ = _reg(rn)
        mn, _ = _reg(xm)
        self.emit(0xF8607800 | (mn << 16) | (sn << 5) | tn)

    def stp_pre(self, rt1: str, rt2: str, rn: str, byte_off: int):
        t1, sf = _reg(rt1)
        t2, sf2 = _reg(rt2)
        sn, _ = _reg(rn)
        assert sf == sf2
        scale = 3 if sf else 2
        imm7 = byte_off >> scale
        assert -64 <= imm7 <= 63
        self.emit(0x29800000 | (sf << 31) | ((imm7 & 0x7F) << 15) | (t2 << 10) | (sn << 5) | t1)

    def ldp_post(self, rt1: str, rt2: str, rn: str, byte_off: int):
        t1, sf = _reg(rt1)
        t2, sf2 = _reg(rt2)
        sn, _ = _reg(rn)
        assert sf == sf2
        scale = 3 if sf else 2
        imm7 = byte_off >> scale
        assert -64 <= imm7 <= 63
        self.emit(0x28C00000 | (sf << 31) | ((imm7 & 0x7F) << 15) | (t2 << 10) | (sn << 5) | t1)

    def stp_uoff(self, rt1: str, rt2: str, rn: str, byte_off: int):
        t1, sf = _reg(rt1)
        t2, sf2 = _reg(rt2)
        sn, _ = _reg(rn)
        assert sf == sf2
        scale = 3 if sf else 2
        imm7 = byte_off >> scale
        assert -64 <= imm7 <= 63
        self.emit(0x29000000 | (sf << 31) | ((imm7 & 0x7F) << 15) | (t2 << 10) | (sn << 5) | t1)

    def ldp_uoff(self, rt1: str, rt2: str, rn: str, byte_off: int):
        t1, sf = _reg(rt1)
        t2, sf2 = _reg(rt2)
        sn, _ = _reg(rn)
        assert sf == sf2
        scale = 3 if sf else 2
        imm7 = byte_off >> scale
        assert -64 <= imm7 <= 63
        self.emit(0x29400000 | (sf << 31) | ((imm7 & 0x7F) << 15) | (t2 << 10) | (sn << 5) | t1)

    def finalize(self) -> bytes:
        for off, kind, lbl in self.fixups:
            pc = self.base + off
            tgt = self.labels[lbl]
            w = struct.unpack_from("<I", self.buf, off)[0]
            if kind in ("b26", "bl26"):
                w = (w & 0xFC000000) | (((tgt - pc) >> 2) & 0x3FFFFFF)
            elif kind == "b19":
                w = (w & 0xFF00001F) | ((((tgt - pc) >> 2) & 0x7FFFF) << 5)
            elif kind == "adr":
                d = tgt - pc
                w = (w & 0x9F00001F) | ((d & 3) << 29) | (((d >> 2) & 0x7FFFF) << 5)
            else:
                raise ValueError(kind)
            struct.pack_into("<I", self.buf, off, w)
        return bytes(self.buf)


def encode_b(from_va: int, to_va: int) -> bytes:
    return struct.pack("<I", 0x14000000 | (((to_va - from_va) >> 2) & 0x3FFFFFF))


def encode_bl(from_va: int, to_va: int) -> bytes:
    return struct.pack("<I", 0x94000000 | (((to_va - from_va) >> 2) & 0x3FFFFFF))


def build_cave() -> Tuple[bytes, Dict[str, int]]:
    a = Asm(RX_CAVE_BASE)

    a.label("tbl_angles_mdeg")
    for mdeg in ANGLES_MDEG:
        a.bytes_data(struct.pack("<I", mdeg))

    a.label("tbl_movie_fps_x100")
    for fps in MOVIE_FPS_X100:
        a.bytes_data(struct.pack("<H", fps))

    a.label("tbl_sq_fps")
    a.bytes_data(bytes(SQ_FPS_LIST))

    a.align(4)
    a.label("tbl_angles_osd")
    for s in ANGLES_OSD:
        raw = s.encode("utf-8")
        assert len(raw) < 12
        a.bytes_data(raw.ljust(12, b"\x00"))
    a.align(4)

    # --- fn_get_state() -> x0 = RW_STATE_BASE ---
    a.label("fn_get_state")
    a.adrp_add("x0", RW_STATE_BASE)
    a.ldr_uoff("w1", "x0", OFF_MAGIC)
    a.mov_imm("w2", STATE_MAGIC)
    a.cmp_reg("w1", "w2")
    a.b_cond("eq", "get_state_ok")
    a.str_uoff("w2", "x0", OFF_MAGIC)
    a.movz("w1", 1)
    a.str_uoff("w1", "x0", OFF_ENABLED)
    a.movz("w1", DEFAULT_ANGLE_IDX)
    a.str_uoff("w1", "x0", OFF_ANGLE_IDX)
    a.str_uoff("wzr", "x0", OFF_GUARD)
    a.str_uoff("wzr", "x0", OFF_OSD_CNT)
    a.label("get_state_ok")
    a.ret()

    # --- fn_is_movie_manual_tv_lockfree() -> w0 = 0/1 ---
    # A7R V 4.00 sysmode (0x028c0ae8):
    #   15 = Movie S (Tv), 16 = Movie M, 20 = S&Q S (Tv), 21 = S&Q M,
    #   27 = Movie Flex, 28 = S&Q Flex (active iff ADDR_GET_FLEX_TV_MANUAL 0x028ccdb0 == 2).
    a.label("fn_is_movie_manual_tv_lockfree")
    a.stp_pre("x29", "x30", "sp", -0x20)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.bl(ADDR_GET_EXP_MODE)
    a.ldr_uoff("w19", "x0", 0)
    a.bl(ADDR_GET_FLEX_TV_MANUAL)
    a.ldr_uoff("w20", "x0", 0)

    a.cmp_imm("w19", 15)
    a.b_cond("eq", "mtv_true")
    a.cmp_imm("w19", 16)
    a.b_cond("eq", "mtv_true")
    a.cmp_imm("w19", 20)
    a.b_cond("eq", "mtv_true")
    a.cmp_imm("w19", 21)
    a.b_cond("eq", "mtv_true")
    a.cmp_imm("w19", 27)
    a.b_cond("eq", "mtv_flex")
    a.cmp_imm("w19", 28)
    a.b_cond("ne", "mtv_false")
    a.label("mtv_flex")
    a.cmp_imm("w20", 2)
    a.b_cond("eq", "mtv_true")

    a.label("mtv_false")
    a.movz("w0", 0)
    a.b("mtv_done")
    a.label("mtv_true")
    a.movz("w0", 1)
    a.label("mtv_done")
    a.adrp_add("x1", RW_STATE_BASE)
    a.str_uoff("w0", "x1", OFF_MODE_OK)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x20)
    a.ret()

    # --- fn_get_fps_x100() -> w0 = fps_x100 ---
    # A7R V 4.00:
    # - S&Q (ADDR_SYSMODE_IS_SQ 0x02dbefb0): index into ADDR_GET_SQ_FPS (0x028abf58).
    # - Movie: ADDR_GET_FILE_FORMAT (0x028aad10) ->
    #     ff in 5..10: slot_off = (ff - 5) * 0x28 from ADDR_GET_MOVIE_FPS_SLOTS (0x028aad60)
    #     ff == 11:    fixed 23.98p (2398)
    #     ff == 12:    slot_off = 6 * 0x28 = 0xF0 from 0x028aad60 (0x028aae50)
    a.label("fn_get_fps_x100")
    a.stp_pre("x29", "x30", "sp", -0x40)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.stp_uoff("x21", "x22", "sp", 0x20)
    a.add_imm("x19", "x29", 0x30)
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_ACQUIRE)
    a.bl(ADDR_GET_EXP_MODE)
    a.ldr_uoff("w20", "x0", 0)
    a.bl(ADDR_GET_FILE_FORMAT)
    a.ldr_uoff("w21", "x0", 0)
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_RELEASE)

    a.mov_reg("w0", "w20")
    a.bl(ADDR_SYSMODE_IS_SQ)
    a.tst_low8("w0")
    a.b_cond("eq", "fps_is_movie")

    # S&Q path
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_ACQUIRE)
    a.bl(ADDR_GET_SQ_FPS)
    a.ldr_uoff("w20", "x0", 0)
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_RELEASE)
    a.cmp_imm("w20", 15)
    a.b_cond("hi", "fps_fallback_2398")
    a.adr("x1", "tbl_sq_fps")
    a.ldrb_idx("w0", "x1", "w20")
    a.movz("w1", 100)
    a.mul("w0", "w0", "w1")
    a.b("fps_done")

    # Movie path
    a.label("fps_is_movie")
    a.cmp_imm("w21", 11)
    a.b_cond("eq", "fps_fallback_2398")
    a.cmp_imm("w21", 12)
    a.b_cond("ne", "fps_check_5_10")
    a.movz("w21", 6)
    a.b("fps_read_slot")

    a.label("fps_check_5_10")
    a.sub_imm("w21", "w21", 5)
    a.cmp_imm("w21", 5)
    a.b_cond("hi", "fps_fallback_2398")

    a.label("fps_read_slot")
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_ACQUIRE)
    a.bl(ADDR_GET_MOVIE_FPS_SLOTS)
    a.movz("w1", 0x28)
    a.mul("w1", "w21", "w1")
    a.add_uxtw("x0", "x0", "w1")
    a.ldr_uoff("w20", "x0", 0)
    a.mov_reg("x0", "x19")
    a.bl(ADDR_LOCK_RELEASE)
    a.cmp_imm("w20", 8)
    a.b_cond("hi", "fps_fallback_2398")
    a.adr("x1", "tbl_movie_fps_x100")
    a.ldrh_idx("w0", "x1", "w20")
    a.b("fps_done")

    a.label("fps_fallback_2398")
    a.movz("w0", 2398)
    a.label("fps_done")
    a.ldp_uoff("x21", "x22", "sp", 0x20)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x40)
    a.ret()

    # --- fn_apply_shutter() ---
    a.label("fn_apply_shutter")
    a.stp_pre("x29", "x30", "sp", -0x70)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.stp_uoff("x21", "x22", "sp", 0x20)
    a.stp_uoff("x23", "x24", "sp", 0x30)
    a.stp_uoff("x25", "x26", "sp", 0x40)
    a.stp_uoff("x27", "x28", "sp", 0x50)
    a.sub_imm("sp", "sp", 0x490)

    a.bl("fn_get_state")
    a.mov_reg("x19", "x0")
    a.ldr_uoff("w0", "x19", OFF_GUARD)
    a.cbnz("w0", "apply_ret")
    a.ldr_uoff("w0", "x19", OFF_ENABLED)
    a.cbz("w0", "apply_ret")

    a.bl("fn_is_movie_manual_tv_lockfree")
    a.cbz("w0", "apply_ret")

    a.movz("w0", 1)
    a.str_uoff("w0", "x19", OFF_GUARD)

    a.bl("fn_get_fps_x100")
    a.mov_reg("w20", "w0")
    a.str_uoff("w20", "x19", OFF_LAST_FPS)
    a.ldr_uoff("w21", "x19", OFF_ANGLE_IDX)
    a.cmp_imm("w21", 18)
    a.b_cond("ls", "apply_idx_ok")
    a.movz("w21", DEFAULT_ANGLE_IDX)
    a.str_uoff("w21", "x19", OFF_ANGLE_IDX)
    a.label("apply_idx_ok")
    a.adr("x0", "tbl_angles_mdeg")
    a.ldr_w_idx("w21", "x0", "w21")
    a.movz("w0", 3600)
    a.umull("x22", "w20", "w0")

    a.lsr_imm("x0", "x21", 1)
    a.add_reg("x0", "x22", "x0")
    a.udiv("x0", "x0", "x21")
    a.movz("w1", 1)
    a.str_uoff("w1", "x19", OFF_TGT_NUMER)
    a.str_uoff("w0", "x19", OFF_TGT_DENOM)

    a.add_imm("x20", "sp", 0x470)
    a.mov_reg("x0", "x20")
    a.bl(ADDR_LOCK_ACQUIRE)
    a.bl(ADDR_GET_CUR_SHUTTER)
    a.ldp_uoff("x2", "x3", "x0", 0)
    a.str_uoff("x2", "sp", 0x440)
    a.str_uoff("x3", "sp", 0x448)
    a.ldp_uoff("x4", "x5", "x0", 0x10)
    a.str_uoff("x4", "sp", 0x450)
    a.str_uoff("x5", "sp", 0x458)
    a.ldr_uoff("w1", "x0", 0x20)
    a.str_uoff("w1", "sp", 0x460)
    a.ldr_uoff("w23", "x0", 0)
    a.ldr_uoff("w24", "x0", 4)
    a.bl(ADDR_GET_EXP_MODE)
    a.ldr_uoff("w25", "x0", 0)
    a.bl(ADDR_GET_LIMIT_MODE)
    a.ldr_uoff("w26", "x0", 0)
    a.mov_reg("x0", "x20")
    a.bl(ADDR_LOCK_RELEASE)

    a.movz("x27", 0)
    a.mov_imm("w0", 0xFFFF)
    a.cmp_reg("w23", "w0")
    a.b_cond("eq", "cur_norm_done")
    a.add_reg("w0", "w23", "w23", lsl=1)
    a.cmp_reg("w0", "w24")
    a.b_cond("hi", "cur_gt_third")
    a.lsl_imm("x0", "x23", 32)
    a.add_reg("x27", "x24", "x0")
    a.b("cur_norm_done")
    a.label("cur_gt_third")
    a.movz("w0", 10)
    a.umull("x0", "w23", "w0")
    a.udiv("x0", "x0", "w24")
    a.lsl_imm("x0", "x0", 32)
    a.add_imm("x27", "x0", 10)
    a.label("cur_norm_done")

    a.movz("w3", 0)
    a.movz("w4", 0)
    a.mov_reg("w1", "w25")
    a.mov_reg("w2", "w26")
    a.mov_reg("x8", "sp")
    a.add_imm("x0", "sp", 0x440)
    a.bl(ADDR_BUILD_VALID_LIST)

    a.ldr_uoff("x20", "sp", 8)
    a.cbz("x20", "apply_notify_and_clear")
    a.add_imm("x23", "sp", 0x158)
    a.movz("x24", 0)
    a.mov_imm("w25", 0xFFFFFFFF)
    a.movz("w26", 0)
    a.mov_imm("x10", 0x7FFFFFFFFFFFFFFF)
    a.movz("x11", 10000)
    a.mov_imm("x12", 0x7FFFFFFFFFFFFFFF)
    a.mov_imm("w13", 0xFFFFFFFF)
    a.lsr_imm("x14", "x27", 32)
    a.mov_reg("w15", "w27")

    a.label("scan_loop")
    a.ldr_x_idx("x0", "x23", "x24")
    a.cmp_reg("x0", "x27")
    a.b_cond("ne", "scan_not_cur")
    a.mov_reg("w25", "w24")
    a.label("scan_not_cur")
    a.lsr_imm("x1", "x0", 32)
    a.mov_reg("w2", "w0")
    a.mul("x3", "x1", "x22")
    a.mul("x4", "x2", "x21")
    a.cbz("x3", "scan_next")
    a.cbz("x4", "scan_next")
    a.cmp_reg("x3", "x4")
    a.csel("x5", "x3", "x4", "hs")
    a.csel("x6", "x4", "x3", "hs")
    a.mul("x5", "x5", "x11")
    a.udiv("x5", "x5", "x6")
    a.cmp_reg("x5", "x10")
    a.b_cond("hs", "scan_check_cur_near")
    a.mov_reg("x10", "x5")
    a.mov_reg("w26", "w24")
    a.str_uoff("w1", "x19", OFF_ACT_NUMER)
    a.str_uoff("w2", "x19", OFF_ACT_DENOM)

    a.label("scan_check_cur_near")
    a.mul("x3", "x1", "x15")
    a.mul("x4", "x2", "x14")
    a.cbz("x3", "scan_next")
    a.cbz("x4", "scan_next")
    a.cmp_reg("x3", "x4")
    a.csel("x5", "x3", "x4", "hs")
    a.csel("x6", "x4", "x3", "hs")
    a.mul("x5", "x5", "x11")
    a.udiv("x5", "x5", "x6")
    a.cmp_reg("x5", "x12")
    a.b_cond("hs", "scan_next")
    a.mov_reg("x12", "x5")
    a.mov_reg("w13", "w24")

    a.label("scan_next")
    a.add_imm("x24", "x24", 1)
    a.cmp_reg("x24", "x20")
    a.b_cond("lo", "scan_loop")

    a.cmp_imm("w25", 0)
    a.b_cond("ge", "apply_have_cur")
    a.mov_reg("w25", "w13")
    a.cmp_imm("w25", 0)
    a.b_cond("lt", "apply_notify_and_clear")
    a.label("apply_have_cur")
    a.sub_reg("w1", "w26", "w25")
    a.cbz("w1", "apply_notify_and_clear")
    a.mov_reg("x20", "x1")
    a.add_imm("x28", "sp", 0x468)
    a.str_uoff("xzr", "sp", 0x468)
    a.mov_reg("x0", "x28")
    a.bl(ADDR_CTRL_LOCK)
    a.mov_reg("x0", "x28")
    a.mov_reg("w1", "w20")
    a.movz("w2", 0)
    a.bl("tramp_set_shut_seq")
    a.mov_reg("x0", "x28")
    a.bl(ADDR_CTRL_UNLOCK)

    a.ldr_uoff("w0", "x19", OFF_APPLY_CNT)
    a.add_imm("w0", "w0", 1)
    a.str_uoff("w0", "x19", OFF_APPLY_CNT)

    a.label("apply_notify_and_clear")
    a.movz("w0", KEY_CUR_SHUTTER)
    a.bl(ADDR_MODEL_NOTIFY)
    a.str_uoff("wzr", "x19", OFF_GUARD)
    a.label("apply_ret")
    a.add_imm("sp", "sp", 0x490)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_uoff("x21", "x22", "sp", 0x20)
    a.ldp_uoff("x23", "x24", "sp", 0x30)
    a.ldp_uoff("x25", "x26", "sp", 0x40)
    a.ldp_uoff("x27", "x28", "sp", 0x50)
    a.ldp_post("x29", "x30", "sp", 0x70)
    a.ret()

    # =========================================================================
    # HOOK 1: ADDR_SET_SHUT_SEQ (0x02775248)
    # =========================================================================
    a.label("tramp_set_shut_seq")
    a.stp_pre("x29", "x30", "sp", -0x70)
    a.b(ADDR_SET_SHUT_SEQ + 4)

    a.label("hook_set_shut_seq")
    # Do NOT bypass on w2 != 0; A7R V dial/button callers (0x01b7027c, 0x01b76080,
    # 0x02325cf8, 0x02326f60) pass w2=1 wrap flag. Keep all 3 internal LR bypasses.
    a.adrp_add("x9", RET_BYPASS_MODE_SYNC)
    a.cmp_reg("x30", "x9")
    a.b_cond("eq", "tramp_set_shut_seq")
    a.adrp_add("x9", RET_BYPASS_ABS_A)
    a.cmp_reg("x30", "x9")
    a.b_cond("eq", "tramp_set_shut_seq")
    a.adrp_add("x9", RET_BYPASS_ABS_B)
    a.cmp_reg("x30", "x9")
    a.b_cond("eq", "tramp_set_shut_seq")

    a.adrp_add("x9", RW_STATE_BASE)
    a.ldr_uoff("w10", "x9", OFF_MAGIC)
    a.mov_imm("w11", STATE_MAGIC)
    a.cmp_reg("w10", "w11")
    a.b_cond("ne", "shut_seq_slow")
    a.ldr_uoff("w10", "x9", OFF_GUARD)
    a.cbnz("w10", "tramp_set_shut_seq")
    a.ldr_uoff("w10", "x9", OFF_ENABLED)
    a.cbz("w10", "tramp_set_shut_seq")

    a.label("shut_seq_slow")
    a.stp_pre("x29", "x30", "sp", -0x30)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.str_uoff("w2", "sp", 0x20)
    a.mov_reg("x19", "x0")
    a.mov_reg("w20", "w1")

    a.bl("fn_get_state")
    a.ldr_uoff("w1", "x0", OFF_GUARD)
    a.cbnz("w1", "shut_seq_restore_tramp")
    a.ldr_uoff("w1", "x0", OFF_ENABLED)
    a.cbz("w1", "shut_seq_restore_tramp")
    a.bl("fn_is_movie_manual_tv_lockfree")
    a.cbz("w0", "shut_seq_restore_tramp")

    a.bl("fn_get_state")
    a.ldr_uoff("w2", "x0", OFF_ANGLE_IDX)
    a.cmp_imm("w2", 18)
    a.b_cond("ls", "shut_seq_idx_ok")
    a.movz("w2", DEFAULT_ANGLE_IDX)
    a.label("shut_seq_idx_ok")
    a.cmp_imm("w20", 0)
    a.b_cond("lt", "shut_seq_slower")
    a.cmp_imm("w20", 18)
    a.b_cond("ls", "shut_seq_add_ok")
    a.movz("w20", 18)
    a.label("shut_seq_add_ok")
    a.add_reg("w2", "w2", "w20")
    a.cmp_imm("w2", 18)
    a.b_cond("ls", "shut_seq_store")
    a.movz("w2", 18)
    a.b("shut_seq_store")

    a.label("shut_seq_slower")
    a.sub_reg("w20", "wzr", "w20")
    a.cmp_imm("w20", 18)
    a.b_cond("ls", "shut_seq_sub_ok")
    a.movz("w20", 18)
    a.label("shut_seq_sub_ok")
    a.cmp_reg("w2", "w20")
    a.b_cond("lo", "shut_seq_zero")
    a.sub_reg("w2", "w2", "w20")
    a.b("shut_seq_store")
    a.label("shut_seq_zero")
    a.movz("w2", 0)

    a.label("shut_seq_store")
    a.str_uoff("w2", "x0", OFF_ANGLE_IDX)
    a.bl("fn_apply_shutter")
    a.movz("w0", 1)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x30)
    a.ret()

    a.label("shut_seq_restore_tramp")
    a.mov_reg("x0", "x19")
    a.mov_reg("w1", "w20")
    a.ldr_uoff("w2", "sp", 0x20)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x30)
    a.b("tramp_set_shut_seq")

    # =========================================================================
    # Shared post-sync helper + Sync Hooks (Movie FPS / FileFormat / S&Q FPS)
    # =========================================================================
    a.label("fn_sync_apply_tail")
    a.stp_pre("x29", "x30", "sp", -0x20)
    a.mov_reg("x29", "sp")
    a.str_uoff("w0", "sp", 0x10)
    a.bl("fn_get_state")
    a.ldr_uoff("w0", "x0", OFF_ENABLED)
    a.cbz("w0", "sync_tail_ret")
    a.bl("fn_apply_shutter")
    a.label("sync_tail_ret")
    a.ldr_uoff("w0", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x20)
    a.ret()

    sync_specs = [
        ("movie_fps_sync_a", ADDR_MOVIE_FPS_SYNC_A, -0x90),
        ("file_format_sync", ADDR_FILE_FORMAT_SYNC, -0x80),
        ("sq_fps_sync",      ADDR_SQ_FPS_SYNC,      -0x60),
        ("sq_fps_sync_prop", ADDR_SQ_FPS_SYNC_PROP, -0x60),
    ] + [(nm, va, -0x60) for nm, va in MOVIE_FPS_PROP_SYNCS]

    for nm, va, frame in sync_specs:
        a.label(f"tramp_{nm}")
        a.stp_pre("x29", "x30", "sp", frame)
        a.b(va + 4)

        a.label(f"hook_{nm}")
        a.stp_pre("x29", "x30", "sp", -0x20)
        a.mov_reg("x29", "sp")
        a.bl(f"tramp_{nm}")
        a.bl("fn_sync_apply_tail")
        a.ldp_post("x29", "x30", "sp", 0x20)
        a.ret()

    # =========================================================================
    # HOOK: ADDR_KEY_REMAP_BL (0x01ec7580, before bl 0x017fb9a4 pre-remap):
    # x0 = mgr+0x58, x1 = &[x29,#0x1f8] (&buf_key), x2 = &[x29,#0x80] (&out_key),
    # x3 = &[x29,#0x68] (&raw_key ptr), w4 = [x27,#0x430]
    # =========================================================================
    a.label("hook_key_remap")
    a.ldr_uoff("w9", "x1", 0)
    a.mov_imm("w10", TOGGLE_KEY_C1)
    a.sub_reg("w11", "w9", "w10")
    a.cmp_imm("w11", 2)
    a.b_cond("hi", "key_pass_fast")

    a.stp_pre("x29", "x30", "sp", -0x40)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.stp_uoff("x21", "x22", "sp", 0x20)
    a.str_uoff("w4", "sp", 0x30)
    a.str_uoff("w11", "sp", 0x34)
    a.mov_reg("x19", "x0")
    a.mov_reg("x20", "x1")
    a.mov_reg("x21", "x2")
    a.mov_reg("x22", "x3")

    a.bl("fn_is_movie_manual_tv_lockfree")
    a.cbz("w0", "key_pass_restore")

    a.ldr_uoff("w11", "sp", 0x34)
    a.cbnz("w11", "key_consumed")

    a.bl("fn_get_state")
    a.mov_imm("w3", TOGGLE_KEY_C1)
    a.str_uoff("w3", "x0", OFF_LAST_KEY)
    a.ldr_uoff("w1", "x0", OFF_ENABLED)
    a.eor_imm1("w1", "w1")
    a.str_uoff("w1", "x0", OFF_ENABLED)
    a.ldr_uoff("w2", "x0", OFF_TOGGLE_CNT)
    a.add_imm("w2", "w2", 1)
    a.str_uoff("w2", "x0", OFF_TOGGLE_CNT)
    a.cbz("w1", "key_toggled_off")
    a.bl("fn_apply_shutter")
    a.b("key_consumed")

    a.label("key_toggled_off")
    a.movz("w0", KEY_CUR_SHUTTER)
    a.bl(ADDR_MODEL_NOTIFY)

    a.label("key_consumed")
    a.mov_imm("w1", KEY_NONE)
    a.str_uoff("w1", "x20", 0)
    a.str_uoff("w1", "x21", 0)
    a.ldp_uoff("x21", "x22", "sp", 0x20)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x40)
    a.ret()

    a.label("key_pass_restore")
    a.mov_reg("x0", "x19")
    a.mov_reg("x1", "x20")
    a.mov_reg("x2", "x21")
    a.mov_reg("x3", "x22")
    a.ldr_uoff("w4", "sp", 0x30)
    a.ldp_uoff("x21", "x22", "sp", 0x20)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x40)
    a.label("key_pass_fast")
    a.b(ADDR_KEY_REMAP_FN)

    # =========================================================================
    # HOOK: ADDR_OSD_FORMAT (0x023fe74c) -- Lock-free + static string pointer
    # =========================================================================
    a.label("hook_osd_format")
    a.stp_pre("x29", "x30", "sp", -0x20)
    a.mov_reg("x29", "sp")
    a.str_uoff("x20", "sp", 0x10)

    a.strb_uoff("wzr", "x19", 0x43)
    a.bl("fn_get_state")
    a.mov_reg("x20", "x0")
    a.ldr_uoff("w0", "x20", OFF_ENABLED)
    a.cbz("w0", "osd_fmt_stock")
    a.bl("fn_is_movie_manual_tv_lockfree")
    a.cbz("w0", "osd_fmt_stock")

    a.ldr_uoff("w1", "x20", OFF_ANGLE_IDX)
    a.cmp_imm("w1", 18)
    a.b_cond("ls", "osd_idx_ok")
    a.movz("w1", DEFAULT_ANGLE_IDX)
    a.label("osd_idx_ok")
    a.adr("x2", "tbl_angles_osd")
    a.movz("w3", 12)
    a.mul("w1", "w1", "w3")
    a.add_uxtw("x20", "x2", "w1")

    a.add_imm("x0", "x19", 0x50)
    a.movz("w1", 0)
    a.bl(ADDR_OSD_TOKEN_SLOT)
    a.mov_reg("x1", "x20")
    a.bl(ADDR_OSD_TOKEN_SET_STR)

    a.adrp_add("x20", RW_STATE_BASE)
    a.ldr_uoff("w0", "x20", OFF_OSD_CNT)
    a.add_imm("w0", "w0", 1)
    a.str_uoff("w0", "x20", OFF_OSD_CNT)

    a.strb_uoff("wzr", "x19", 0x40)
    a.movz("w0", OSD_SENTINEL)
    a.strb_uoff("w0", "x19", 0x43)

    a.ldr_uoff("x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x20)
    a.b(ADDR_OSD_FORMAT_EPILOGUE)

    a.label("osd_fmt_stock")
    a.ldr_uoff("x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x20)
    a.ldrb_uoff("w0", "x19", 0x4D)
    a.b(ADDR_OSD_FORMAT + 4)

    # =========================================================================
    # HOOK: ADDR_OSD_VIEW_MP (0x0187ad88) -- raw "${v1}" + CENTER align
    # =========================================================================
    a.label("hook_osd_view_mp")
    a.ldrb_uoff("w0", "x20", 0x2BB)
    a.cmp_imm("w0", OSD_SENTINEL)
    a.b_cond("ne", "view_mp_stock")
    a.mov_imm("w1", OSD_HALIGN_CENTER)
    a.str_uoff("w1", "x19", 0x4C)
    a.mov_imm("w0", OSD_RAW_STR_PAT)
    a.b(ADDR_OSD_VIEW_MP_JOIN)
    a.label("view_mp_stock")
    a.ldrb_uoff("w0", "x20", 0x2C5)
    a.b(ADDR_OSD_VIEW_MP + 4)

    # =========================================================================
    # HOOKS: LiveView widgets 1/2/3
    # =========================================================================
    for lbl, va, join_va in (
        ("lv1", ADDR_OSD_LV1, ADDR_OSD_LV1_JOIN),
        ("lv2", ADDR_OSD_LV2, ADDR_OSD_LV2_JOIN),
        ("lv3", ADDR_OSD_LV3, ADDR_OSD_LV3_JOIN),
    ):
        a.label(f"hook_osd_{lbl}")
        a.ldrb_uoff("w0", "x29", 0x7B)
        a.cmp_imm("w0", OSD_SENTINEL)
        a.b_cond("ne", f"{lbl}_stock")
        a.mov_imm("w0", OSD_RAW_STR_PAT)
        a.b(join_va)
        a.label(f"{lbl}_stock")
        a.ldrb_uoff("w0", "x29", 0x85)
        a.b(va + 4)

    # =========================================================================
    # HOOK: ADDR_VIEW_MP_UPDATE (0x0187ae8c)
    # =========================================================================
    a.label("hook_view_mp_update")
    a.ldrb_uoff("w0", "x19", 0x2A4)
    a.cbz("w0", "view_mp_update_hide")
    a.ldrb_uoff("w0", "x19", 0x2B8)
    a.cbz("w0", "view_mp_update_draw")
    a.label("view_mp_update_hide")
    a.add_imm("x0", "x19", 0x5C0)
    a.movz("w1", 3)
    a.bl(ADDR_WIDGET_SET_MODE)
    a.b(ADDR_VIEW_MP_UPDATE_RET)
    a.label("view_mp_update_draw")
    a.b(ADDR_VIEW_MP_UPDATE_DRAW)

    # =========================================================================
    # HOOKS: ADDR_MP_DESC_MODE_BL (0x0187b8c4) & ADDR_MP_SYNC_MODE_BL (0x0187ba3c)
    # =========================================================================
    a.label("hook_mp_get_mode")
    a.ldr_uoff("w9", "x0", 0x208)
    a.cmp_imm("w9", 5)
    a.b_cond("ne", "mp_get_mode_stock")
    a.ldrb_uoff("w9", "x0", 0x2BB)
    a.cmp_imm("w9", OSD_SENTINEL)
    a.b_cond("ne", "mp_get_mode_stock")
    a.movz("w0", 3)
    a.ret()
    a.label("mp_get_mode_stock")
    a.b(ADDR_WIDGET_GET_MODE)

    # =========================================================================
    # HOOK: ADDR_FOOTER_TOUCH_SHUTTER (0x02405360) -- FooterTouch "< 180° >"
    # =========================================================================
    a.label("hook_footer_touch_shutter")
    a.stp_pre("x29", "x30", "sp", -0x30)
    a.mov_reg("x29", "sp")
    a.stp_uoff("x19", "x20", "sp", 0x10)
    a.stp_uoff("x21", "x4", "sp", 0x20)
    a.mov_reg("x19", "x1")
    a.mov_reg("x20", "x3")
    a.bl("fn_get_state")
    a.ldr_uoff("w0", "x0", OFF_ENABLED)
    a.cbz("w0", "footer_touch_stock")
    a.bl("fn_is_movie_manual_tv_lockfree")
    a.cbz("w0", "footer_touch_stock")
    a.bl("fn_get_state")
    a.ldr_uoff("w1", "x0", OFF_ANGLE_IDX)
    a.cmp_imm("w1", 18)
    a.b_cond("ls", "footer_idx_ok")
    a.movz("w1", DEFAULT_ANGLE_IDX)
    a.label("footer_idx_ok")
    a.adr("x2", "tbl_angles_osd")
    a.movz("w3", 12)
    a.mul("w1", "w1", "w3")
    a.add_uxtw("x21", "x2", "w1")
    a.mov_imm("w2", OSD_FOOTER_PAT)
    a.str_uoff("w2", "x19", 0x30)
    a.add_imm("x0", "x19", 0x58)
    a.bl(ADDR_TOKEN_LIST_CLEAR)
    a.add_imm("x0", "x19", 0x58)
    a.movz("w1", 0)
    a.bl(ADDR_OSD_TOKEN_SLOT)
    a.mov_reg("x1", "x21")
    a.bl(ADDR_OSD_TOKEN_SET_STR)
    a.ldp_uoff("x21", "x4", "sp", 0x20)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x30)
    a.ret()

    a.label("footer_touch_stock")
    a.mov_reg("x1", "x19")
    a.mov_reg("x3", "x20")
    a.ldp_uoff("x21", "x4", "sp", 0x20)
    a.ldp_uoff("x19", "x20", "sp", 0x10)
    a.ldp_post("x29", "x30", "sp", 0x30)
    a.stp_pre("x29", "x30", "sp", -0x20)
    a.b(ADDR_FOOTER_TOUCH_CONT)

    cave_bytes = a.finalize()
    assert len(cave_bytes) <= (RX_CAVE_LIMIT - RX_CAVE_BASE), (
        f"RX cave overflow: {len(cave_bytes)} > {RX_CAVE_LIMIT - RX_CAVE_BASE}"
    )
    return cave_bytes, a.labels


def build_artifacts(z: bytes):
    cave_bytes, labels = build_cave()
    cave_sz = (len(cave_bytes) + 15) & ~15
    assert RX_CAVE_BASE + cave_sz <= RX_CAVE_LIMIT
    assert (RX_CAVE_BASE - RELA_DYN_OFF) % 24 == 0
    for k in range((cave_sz + 23) // 24):
        assert struct.unpack_from("<I", z, RX_CAVE_BASE + 8 + 24 * k)[0] == 0x101

    cave_new = cave_bytes.ljust(cave_sz, b"\x00")
    cave_old = z[RX_CAVE_BASE:RX_CAVE_BASE + cave_sz]

    hook_specs = [
        ("hook_set_shut_seq",         ADDR_SET_SHUT_SEQ,         encode_b(ADDR_SET_SHUT_SEQ,         labels["hook_set_shut_seq"])),
        ("hook_movie_fps_sync_a",     ADDR_MOVIE_FPS_SYNC_A,     encode_b(ADDR_MOVIE_FPS_SYNC_A,     labels["hook_movie_fps_sync_a"])),
        ("hook_file_format_sync",     ADDR_FILE_FORMAT_SYNC,     encode_b(ADDR_FILE_FORMAT_SYNC,     labels["hook_file_format_sync"])),
        ("hook_sq_fps_sync",          ADDR_SQ_FPS_SYNC,          encode_b(ADDR_SQ_FPS_SYNC,          labels["hook_sq_fps_sync"])),
        ("hook_sq_fps_sync_prop",     ADDR_SQ_FPS_SYNC_PROP,     encode_b(ADDR_SQ_FPS_SYNC_PROP,     labels["hook_sq_fps_sync_prop"])),
    ] + [
        (f"hook_{nm}", va, encode_b(va, labels[f"hook_{nm}"])) for nm, va in MOVIE_FPS_PROP_SYNCS
    ] + [
        ("hook_key_remap_bl",         ADDR_KEY_REMAP_BL,         encode_bl(ADDR_KEY_REMAP_BL,        labels["hook_key_remap"])),
        ("hook_osd_format",           ADDR_OSD_FORMAT,           encode_b(ADDR_OSD_FORMAT,           labels["hook_osd_format"])),
        ("hook_osd_view_mp",          ADDR_OSD_VIEW_MP,          encode_b(ADDR_OSD_VIEW_MP,          labels["hook_osd_view_mp"])),
        ("hook_osd_lv1",              ADDR_OSD_LV1,              encode_b(ADDR_OSD_LV1,              labels["hook_osd_lv1"])),
        ("hook_osd_lv2",              ADDR_OSD_LV2,              encode_b(ADDR_OSD_LV2,              labels["hook_osd_lv2"])),
        ("hook_osd_lv3",              ADDR_OSD_LV3,              encode_b(ADDR_OSD_LV3,              labels["hook_osd_lv3"])),
        ("hook_view_mp_update",       ADDR_VIEW_MP_UPDATE,       encode_b(ADDR_VIEW_MP_UPDATE,       labels["hook_view_mp_update"])),
        ("hook_mp_desc_mode_bl",      ADDR_MP_DESC_MODE_BL,      encode_bl(ADDR_MP_DESC_MODE_BL,     labels["hook_mp_get_mode"])),
        ("hook_mp_sync_mode_bl",      ADDR_MP_SYNC_MODE_BL,      encode_bl(ADDR_MP_SYNC_MODE_BL,     labels["hook_mp_get_mode"])),
        ("hook_footer_touch_shutter", ADDR_FOOTER_TOUCH_SHUTTER, encode_b(ADDR_FOOTER_TOUCH_SHUTTER, labels["hook_footer_touch_shutter"])),
    ]

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    expected_mnem = {
        "hook_set_shut_seq":         ("stp", "x29, x30, [sp, #-0x70]!"),
        "hook_movie_fps_sync_a":     ("stp", "x29, x30, [sp, #-0x90]!"),
        "hook_file_format_sync":     ("stp", "x29, x30, [sp, #-0x80]!"),
        "hook_sq_fps_sync":          ("stp", "x29, x30, [sp, #-0x60]!"),
        "hook_sq_fps_sync_prop":     ("stp", "x29, x30, [sp, #-0x60]!"),
        "hook_key_remap_bl":         ("bl", "#0x17fb9a4"),
        "hook_osd_format":           ("ldrb", "w0, [x19, #0x4d]"),
        "hook_osd_view_mp":          ("ldrb", "w0, [x20, #0x2c5]"),
        "hook_osd_lv1":              ("ldrb", "w0, [x29, #0x85]"),
        "hook_osd_lv2":              ("ldrb", "w0, [x29, #0x85]"),
        "hook_osd_lv3":              ("ldrb", "w0, [x29, #0x85]"),
        "hook_view_mp_update":       ("ldrb", "w0, [x19, #0x2b8]"),
        "hook_mp_desc_mode_bl":      ("bl", "#0x16d9bd0"),
        "hook_mp_sync_mode_bl":      ("bl", "#0x16d9bd0"),
        "hook_footer_touch_shutter": ("stp", "x29, x30, [sp, #-0x20]!"),
    }
    for nm, _ in MOVIE_FPS_PROP_SYNCS:
        expected_mnem[f"hook_{nm}"] = ("stp", "x29, x30, [sp, #-0x60]!")

    sites = []
    patches = []
    sites.append((0, 16, 0, z[0:16], b""))
    for o in range(0, cave_sz, 16):
        n = min(16, cave_sz - o)
        s, c = cave_old[o:o + n], cave_new[o:o + n]
        sites.append((RX_CAVE_BASE + o, n, 1 if s != c else 0, s, c if s != c else b""))
        if s != c:
            patches.append({
                "binary": "appFw.so", "kind": "S-cave",
                "file_off": hex(RX_CAVE_BASE + o), "va": hex(RX_CAVE_BASE + o),
                "old": s.hex(), "new": c.hex(), "code": True,
                "note": "code area chunk (dead .rela.dyn ABS64 records)",
            })
    for name, va, new_b in hook_specs:
        old_b = z[va:va + 4]
        ins = list(md.disasm(old_b, va))
        assert len(ins) == 1 and (ins[0].mnemonic, ins[0].op_str) == expected_mnem[name], (
            f"unexpected insn at {name} (0x{va:08x}): {[(i.mnemonic, i.op_str) for i in ins]}"
        )
        sites.append((va, 4, 1, old_b, new_b))
        patches.append({
            "binary": "appFw.so", "kind": "hook",
            "file_off": hex(va), "va": hex(va),
            "old": old_b.hex(), "new": new_b.hex(), "code": True,
            "note": f"{name}: {ins[0].mnemonic} {ins[0].op_str}",
        })

    assert len(sites) <= 256, f"PB_MAX overflow: {len(sites)}"

    design_obj = {
        "schema_version": 1,
        "design": NAME,
        "build": BUILD_TAG,
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical hardware",
        "persistent_writes": False,
        "level_prefix": LEVEL_PREFIX,
        "levels": [f"{LEVEL_PREFIX}{n}" for n in LEVEL_NUMS],
        "appFw_sha256": APPFW_SHA256,
        "rx_cave": hex(RX_CAVE_BASE),
        "rx_cave_size": cave_sz,
        "rw_state": hex(RW_STATE_BASE),
        "rw_state_size": RW_STATE_SIZE,
        "labels": {k: hex(v) for k, v in labels.items()},
        "patches": patches,
    }
    pb_build = hashlib.md5(
        json.dumps(design_obj, indent=2, sort_keys=False).encode("utf-8")
    ).hexdigest()
    design_obj["pb_build"] = pb_build

    def fmt_b(b: bytes, n: int) -> str:
        return ", ".join(f"0x{b[i]:02x}" if i < len(b) else "0x00" for i in range(n))

    h_lines = [
        f"/* Generated by build_shutter3_a7r5.py ({NAME}, A7R V 4.00). */",
        f'#define PB_DESIGN "{NAME}"',
        '#define PB_LIB "appFw.so"',
        f'#define PB_BUILD "{pb_build}"',
        f"#define PB_N_S0 {len(sites)}",
        "#define PB_N_DS 0",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        "static const struct pb_site pb_s0[PB_N_S0] = {",
    ]
    for off, n, kind, sb, cb in sites:
        h_lines.append(f"    {{ 0x{off:08x}, {n}, {kind}, {{ {fmt_b(sb, 16)} }}, {{ {fmt_b(cb, 16)} }} }},")
    h_lines += [
        "};",
        "static const struct pb_site pb_ds[1] = {",
        "    { 0, 0, 0, { 0 }, { 0 } },",
        "};",
        "static const volatile u32 pb_ds_foff[1] = { 0 };",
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
    return cave_bytes, labels, sites, "\n".join(h_lines) + "\n", design_obj


def compile_helpers() -> Dict[int, Path]:
    out = {}
    base_flags = [
        sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu",
        "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so",
        "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s",
        "-Wl,-z,max-page-size=4096", "-Wl,--build-id=none",
    ]
    for lvl in LEVEL_NUMS:
        so = HELPER_A7R5 / f"libJit_a7r5_{LEVEL_PREFIX}{lvl}.so"
        subprocess.run(
            base_flags + [
                f"-DLEVEL={lvl}",
                "-DPB_MAX=256",
                f'-DPB_H="{PB_H.name}"',
                "-I", str(HELPER),
                str(PB_C),
                "-o", str(so),
            ],
            check=True,
        )
        assert so.stat().st_size <= 65520, f"{so.name} size {so.stat().st_size} > 65520"
        out[lvl] = so
    return out


def emulate_elf_lifecycle(z: bytes, helpers: Dict[int, Path]) -> List[str]:
    sys.path.insert(0, str(ROOT / "tests"))
    import _emu_a7rv as E

    lines = ["=== AArch64 ELF Helper Lifecycle & Rollback Emulation ==="]
    pb = E.parse_pb(PB_H)
    libs = {lvl: p.read_bytes() for lvl, p in helpers.items()}
    base_proc = E.pb_model(z, pb)
    proc = E.pb_model(z, pb)

    # 1. SA36 check on stock -> READY
    r36, t36 = E.run_pb(libs[36], proc)
    assert not r36.violations and E.verdict(t36) == "READY", f"SA36 failed: {t36[-300:]}"
    lines.append("  [PASS] SA36 read-only check: READY on stock appFw.so")

    # 2. SA37 apply -> DONE + idempotent NOTHING TO DO
    r37, t37 = E.run_pb(libs[37], proc)
    assert not r37.violations and E.outcome(t37) == "DONE", f"SA37 failed: {t37[-300:]}"
    assert E.pb_state(proc, pb) == {"target"}
    r37b, t37b = E.run_pb(libs[37], proc)
    assert not r37b.violations and E.outcome(t37b) == "NOTHING TO DO"
    lines.append(f"  [PASS] SA37 apply: DONE ({len(pb['s0'])} sites written cleanly, idempotent re-run OK)")

    # 3. SA36 on applied -> APPLIED
    r36a, t36a = E.run_pb(libs[36], proc)
    assert not r36a.violations and E.verdict(t36a) == "APPLIED"

    # 4. SA38 putback -> DONE (exact page-for-page restoration to stock) + idempotent
    r38, t38 = E.run_pb(libs[38], proc)
    assert not r38.violations and E.outcome(t38) == "DONE", f"SA38 failed: {t38[-300:]}"
    assert E.pb_state(proc, pb) == {"stock"}
    assert proc.diff_pages(base_proc) == []
    r38b, t38b = E.run_pb(libs[38], proc)
    assert not r38b.violations and E.outcome(t38b) == "NOTHING TO DO"
    lines.append("  [PASS] SA38 putback: DONE (exact page-for-page restoration to stock)")

    # 5. SA37 guard refusal (site 0 corrupted -> NOTHING WRITTEN)
    bad_guard = E.pb_model(z, pb)
    bad_guard.write(E.APP + 0, b"\xDE\xAD\xBE\xEF")
    r_ref, t_ref = E.run_pb(libs[37], bad_guard)
    assert not r_ref.violations and E.outcome(t_ref) == "NOTHING WRITTEN"
    lines.append("  [PASS] SA37 guard refusal: NOTHING WRITTEN on mismatched guard")

    # 6. Lost pwrite mid-apply -> full rollback to stock
    rb_proc = E.pb_model(z, pb)
    r_rb, t_rb = E.run_pb(libs[37], rb_proc, lose_write=4)
    assert not r_rb.violations and E.outcome(t_rb) == "NOT DONE (everything put back)"
    assert rb_proc.diff_pages(base_proc) == []
    lines.append("  [PASS] SA37 rollback: NOT DONE (everything put back) on mid-apply fault")

    return lines


def emulate_appfw(z: bytes, labels: Dict[str, int], sites) -> List[str]:
    lines = ["=== Real A7R V 4.00 appFw.so Unicorn Functional Emulation ==="]

    patched = bytearray(z)
    for off, n, kind, _sb, cb in sites:
        if kind == 1:
            patched[off:off + n] = cb[:n]

    mu = uc_mod.Uc(uc_mod.UC_ARCH_ARM64, uc_mod.UC_MODE_ARM)

    # Map PT_LOAD[0] (0x0..0x5010000) and rw data/bss pages (0x7EF0000..0x8E90000)
    mu.mem_map(0x00000000, 0x05010000, uc_mod.UC_PROT_ALL)
    mu.mem_write(0x00000000, bytes(patched[:0x05010000]))

    mu.mem_map(0x07EF0000, 0x00FA0000, uc_mod.UC_PROT_READ | uc_mod.UC_PROT_WRITE)
    mu.mem_map(0x0F000000, 0x00200000, uc_mod.UC_PROT_READ | uc_mod.UC_PROT_WRITE)  # stack
    mu.mem_map(0x10000000, 0x00100000, uc_mod.UC_PROT_READ | uc_mod.UC_PROT_WRITE)  # scratch objs
    mu.mem_map(0x12000000, 0x00010000, uc_mod.UC_PROT_ALL)  # STOP page

    SP_TOP = 0x0F1F0000
    STOP = 0x12000000

    def run_fn(va: int, x0=0, x1=0, x2=0, x3=0, x4=0, max_steps=200000) -> int:
        mu.reg_write(A.UC_ARM64_REG_SP, SP_TOP)
        mu.reg_write(A.UC_ARM64_REG_X30, STOP)
        mu.reg_write(X(0), x0)
        mu.reg_write(X(1), x1)
        mu.reg_write(X(2), x2)
        mu.reg_write(X(3), x3)
        mu.reg_write(X(4), x4)
        mu.emu_start(va, STOP, count=max_steps)
        return mu.reg_read(X(0))

    def read_ptr_from_getter(fn_va: int) -> int:
        return run_fn(fn_va)

    g_exp_mode = read_ptr_from_getter(ADDR_GET_EXP_MODE)
    g_flex_tv = read_ptr_from_getter(ADDR_GET_FLEX_TV_MANUAL)
    g_cur_shut = read_ptr_from_getter(ADDR_GET_CUR_SHUTTER)
    g_limit_mode = read_ptr_from_getter(ADDR_GET_LIMIT_MODE)
    g_file_fmt = read_ptr_from_getter(ADDR_GET_FILE_FORMAT)
    g_fps_slots = read_ptr_from_getter(ADDR_GET_MOVIE_FPS_SLOTS)
    g_sq_fps = read_ptr_from_getter(ADDR_GET_SQ_FPS)
    assert g_fps_slots - g_file_fmt == 0x50, f"unexpected fps slots offset {g_fps_slots - g_file_fmt:#x}"

    em_log = {
        "notify": [], "step_deltas": [], "key_fn_calls": [],
        "key_post_remap_codes": [], "key_buf": None, "key_out": None,
        "widget_modes": [], "footer_stock_calls": 0,
    }
    valid_list_pairs = []

    def set_cur_shutter(n: int, d: int, min_n: int = 1, min_d: int = 8000, max_n: int = 1, max_d: int = 4):
        mu.mem_write(g_cur_shut, struct.pack("<IIIIIIIII", n, d, 0, 0, min_n, min_d, max_n, max_d, 0))

    def step_cur_shutter(delta: int):
        nonlocal valid_list_pairs
        n, d = struct.unpack("<II", mu.mem_read(g_cur_shut, 8))
        if not valid_list_pairs:
            return
        cur_val = n / d
        idx = min(range(len(valid_list_pairs)), key=lambda i: abs((valid_list_pairs[i][0] / valid_list_pairs[i][1]) - cur_val))
        nxt = max(0, min(len(valid_list_pairs) - 1, idx + delta))
        nn, nd = valid_list_pairs[nxt]
        set_cur_shutter(nn, nd, *struct.unpack("<IIII", mu.mem_read(g_cur_shut + 0x10, 16)))

    sync_frame_pops = {
        ADDR_MOVIE_FPS_SYNC_A + 4: 0x90,
        ADDR_FILE_FORMAT_SYNC + 4: 0x80,
        ADDR_SQ_FPS_SYNC + 4:      0x60,
        ADDR_SQ_FPS_SYNC_PROP + 4: 0x60,
    }
    for _nm, va in MOVIE_FPS_PROP_SYNCS:
        sync_frame_pops[va + 4] = 0x60

    def hook_code(uc, addr, _sz, _ud):
        if addr in (ADDR_LOCK_ACQUIRE, ADDR_LOCK_RELEASE, ADDR_CTRL_LOCK, ADDR_CTRL_UNLOCK):
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == ADDR_MODEL_NOTIFY:
            em_log["notify"].append(uc.reg_read(W(0)))
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == ADDR_SET_SHUT_SEQ + 4:
            sp = uc.reg_read(A.UC_ARM64_REG_SP)
            uc.reg_write(A.UC_ARM64_REG_SP, sp + 0x70)
            delta = uc.reg_read(W(1))
            if delta >= 0x80000000:
                delta -= 0x100000000
            ring = uc.reg_read(W(2))
            em_log["step_deltas"].append((delta, ring))
            step_cur_shutter(delta)
            uc.reg_write(W(0), 1)
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == 0x016D95F0:  # memset@PLT
            dst, val, ln = uc.reg_read(X(0)), uc.reg_read(W(1)) & 0xFF, uc.reg_read(X(2))
            uc.mem_write(dst, bytes([val]) * ln)
            uc.reg_write(X(0), dst)
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == 0x016D9770:  # memcpy@PLT
            dst, src, ln = uc.reg_read(X(0)), uc.reg_read(X(1)), uc.reg_read(X(2))
            uc.mem_write(dst, bytes(uc.mem_read(src, ln)))
            uc.reg_write(X(0), dst)
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == 0x016DA2D0:  # snprintf@PLT used inside 0x01817bfc (x0=dst, x1=sz, x2="%s", x3=src)
            dst, sz, src = uc.reg_read(X(0)), uc.reg_read(X(1)), uc.reg_read(X(3))
            s = bytes(uc.mem_read(src, min(64, max(0, sz - 1)))).split(b"\x00", 1)[0]
            uc.mem_write(dst, s + b"\x00")
            uc.reg_write(X(0), len(s))
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr in (0x01817A5C,):  # token slot prep inside 0x01817bfc
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr in (0x017F9FE8, 0x017F8B8C, 0x017F8F78, 0x01802264, 0x01E97BC8, 0x01E97CFC, 0x01B2932C):
            if addr in (0x01E97CFC, 0x01B2932C):
                uc.reg_write(W(0), 0)
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == 0x017FA4C8:
            uc.reg_write(X(0), 0)
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr in (0x017FB8C8, 0x017FA43C):
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == 0x017F975C:
            # Custom-key lookup inside 0x017fb9a4: x1=out_ptr, x2=in_ptr(&buf_key)
            out_ptr = uc.reg_read(X(1))
            in_ptr = uc.reg_read(X(2))
            kc = struct.unpack("<I", uc.mem_read(in_ptr, 4))[0]
            em_log["key_fn_calls"].append(kc)
            uc.mem_write(out_ptr, struct.pack("<I", 0x02070001 if kc == TOGGLE_KEY_C1 else KEY_NONE))
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == 0x01EC670C:
            em_log["key_post_remap_codes"].append(struct.unpack("<I", uc.mem_read(uc.reg_read(X(1)) + 8, 4))[0])
            uc.reg_write(W(0), 0)
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == 0x01EC769C:
            x29_p = uc.reg_read(X(29))
            em_log["key_buf"] = struct.unpack("<I", uc.mem_read(x29_p + 0x1F8, 4))[0]
            em_log["key_out"] = struct.unpack("<I", uc.mem_read(x29_p + 0x80, 4))[0]
        elif addr in (RET_BYPASS_MODE_SYNC, RET_BYPASS_ABS_A, RET_BYPASS_ABS_B):
            uc.reg_write(A.UC_ARM64_REG_PC, STOP)
        elif addr in (ADDR_MP_DESC_MODE_BL + 4, ADDR_MP_SYNC_MODE_BL + 4):
            uc.reg_write(A.UC_ARM64_REG_PC, STOP)
        elif addr in sync_frame_pops:
            sp = uc.reg_read(A.UC_ARM64_REG_SP)
            uc.reg_write(A.UC_ARM64_REG_SP, sp + sync_frame_pops[addr])
            uc.reg_write(W(0), 1)
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == ADDR_WIDGET_GET_MODE:
            uc.reg_write(W(0), 0)
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == ADDR_WIDGET_SET_MODE:
            em_log["widget_modes"].append((uc.reg_read(X(0)), uc.reg_read(W(1))))
            uc.reg_write(A.UC_ARM64_REG_PC, uc.reg_read(A.UC_ARM64_REG_X30))
        elif addr == ADDR_OSD_FORMAT + 4:
            uc.reg_write(W(0), 0)
            uc.reg_write(A.UC_ARM64_REG_PC, STOP)
        elif addr == ADDR_OSD_FORMAT_EPILOGUE:
            uc.reg_write(A.UC_ARM64_REG_PC, STOP)
        elif addr in (ADDR_OSD_VIEW_MP + 4, ADDR_OSD_VIEW_MP_JOIN,
                      ADDR_OSD_LV1 + 4, ADDR_OSD_LV1_JOIN,
                      ADDR_OSD_LV2 + 4, ADDR_OSD_LV2_JOIN,
                      ADDR_OSD_LV3 + 4, ADDR_OSD_LV3_JOIN,
                      ADDR_VIEW_MP_UPDATE_DRAW, ADDR_VIEW_MP_UPDATE_RET):
            uc.reg_write(A.UC_ARM64_REG_PC, STOP)
        elif addr == ADDR_FOOTER_TOUCH_CONT:
            em_log["footer_stock_calls"] += 1
            sp = uc.reg_read(A.UC_ARM64_REG_SP)
            uc.reg_write(A.UC_ARM64_REG_SP, sp + 0x20)
            uc.reg_write(A.UC_ARM64_REG_PC, STOP)

    mu.hook_add(uc_mod.UC_HOOK_CODE, hook_code)

    # 1. Verify real ADDR_BUILD_VALID_LIST populates full Movie/S&Q shutter range
    def populate_valid_list(limit_mode: int = 0, w3: int = 0, w4: int = 0):
        nonlocal valid_list_pairs
        mu.mem_write(g_limit_mode, struct.pack("<I", limit_mode))
        cur_buf = 0x10001000
        out_buf = 0x10002000
        mu.mem_write(cur_buf, bytes(mu.mem_read(g_cur_shut, 0x24)))
        mu.mem_write(out_buf, b"\x00" * 0x400)
        mu.reg_write(X(8), out_buf)
        run_fn(ADDR_BUILD_VALID_LIST, x0=cur_buf, x1=16, x2=limit_mode, x3=w3, x4=w4)
        cnt = struct.unpack("<Q", mu.mem_read(out_buf + 8, 8))[0]
        valid_list_pairs = []
        for i in range(cnt):
            lo_den, hi_num = struct.unpack("<II", mu.mem_read(out_buf + 0x158 + i * 8, 8))
            if hi_num and lo_den:
                valid_list_pairs.append((hi_num, lo_den))
        return valid_list_pairs

    set_cur_shutter(1, 50, min_n=1, min_d=8000, max_n=1, max_d=4)
    pairs_24p = populate_valid_list(0, w3=1, w4=0)
    assert (1, 24) in pairs_24p and (1, 48) in pairs_24p
    pairs = populate_valid_list(0)
    assert len(pairs) > 20 and (1, 50) in pairs and (1, 100) in pairs and (1, 500) in pairs
    lines.append(f"  [PASS] BUILD_VALID_LIST: {len(pairs)} 1/3-EV speeds ({len(pairs_24p)} w/ 24p: includes 1/48, 1/50, 1/100, 1/500)")

    # 2. Verify lock-free mode gating across Stills/Movie/S&Q/Flex modes
    mode_cases = [
        (3, 0, 0),    # Still S
        (4, 0, 0),    # Still M
        (12, 0, 0),   # Movie Auto
        (13, 0, 0),   # Movie P
        (14, 0, 0),   # Movie A
        (15, 0, 1),   # Movie S (Tv)
        (16, 0, 1),   # Movie M
        (17, 0, 0),   # S&Q Auto
        (19, 0, 0),   # S&Q A
        (20, 0, 1),   # S&Q S (Tv)
        (21, 0, 1),   # S&Q M
        (27, 0, 0),   # Movie Flex Auto
        (27, 2, 1),   # Movie Flex Manual Tv (0x028ccdb0 == 2)
        (28, 1, 0),   # S&Q Flex non-manual
        (28, 2, 1),   # S&Q Flex Manual Tv
    ]
    for em, flx, exp in mode_cases:
        mu.mem_write(g_exp_mode, struct.pack("<I", em))
        mu.mem_write(g_flex_tv, struct.pack("<I", flx))
        got = run_fn(labels["fn_is_movie_manual_tv_lockfree"]) & 0xFFFFFFFF
        assert got == exp, f"mode=({em},{flx}): got {got} != {exp}"
    lines.append("  [PASS] lock-free mode gating verified across Still/Movie/S&Q/Flex modes")

    # 3. Verify FPS lookup across all File Formats (ff=5..12) and S&Q rates
    fps_cases = [
        (16, 5, 4, 0, 2398),    # ff=5 slot+0x00 -> 23.98p
        (16, 6, 0, 0, 5994),    # ff=6 slot+0x28 -> 59.94p
        (16, 7, 1, 0, 5000),    # ff=7 slot+0x50 -> 50p
        (16, 8, 2, 0, 2997),    # ff=8 slot+0x78 -> 29.97p
        (16, 9, 3, 0, 2500),    # ff=9 slot+0xa0 -> 25p
        (16, 10, 5, 0, 11988),  # ff=10 slot+0xc8 -> 119.88p
        (16, 10, 6, 0, 10000),  # ff=10 slot+0xc8 -> 100p
        (16, 11, 0, 0, 2398),   # ff=11 fixed 23.98p
        (16, 12, 8, 0, 2400),   # ff=12 slot+0xf0 -> 24.00p
        (21, 6, 4, 0, 24000),   # S&Q 240fps
        (21, 6, 4, 2, 12000),   # S&Q 120fps
        (21, 6, 4, 15, 100),    # S&Q 1fps
    ]
    for em, ff, rf, sq, exp_fps in fps_cases:
        mu.mem_write(g_exp_mode, struct.pack("<I", em))
        mu.mem_write(g_file_fmt, struct.pack("<I", ff))
        if 5 <= ff <= 10:
            slot_off = (ff - 5) * 0x28
            mu.mem_write(g_fps_slots + slot_off, struct.pack("<I", rf))
        elif ff == 12:
            mu.mem_write(g_fps_slots + 6 * 0x28, struct.pack("<I", rf))
        mu.mem_write(g_sq_fps, struct.pack("<I", sq))
        got_fps = run_fn(labels["fn_get_fps_x100"]) & 0xFFFFFFFF
        assert got_fps == exp_fps, f"ff={ff} rf={rf} sq={sq}: got {got_fps} != {exp_fps}"
    lines.append("  [PASS] FPS lookup verified across all File Formats (ff=5..12) and S&Q rates")

    # 4. End-to-end angle application, sync hooks, dial stepping (w2=0 and w2=1), 3 LR bypasses
    mu.mem_write(g_exp_mode, struct.pack("<I", 16))  # Movie M
    mu.mem_write(g_file_fmt, struct.pack("<I", 6))   # XAVC S 4K (ff=6, slot +0x28)
    mu.mem_write(g_fps_slots + 0x28, struct.pack("<I", 4))  # 23.98p
    set_cur_shutter(1, 30, min_n=1, min_d=8000, max_n=1, max_d=4)
    populate_valid_list()
    run_fn(ADDR_FILE_FORMAT_SYNC)
    assert struct.unpack("<II", mu.mem_read(g_cur_shut, 8)) == (1, 50)

    mu.mem_write(g_fps_slots + 0x28, struct.pack("<I", 0))  # 59.94p -> 1/125
    run_fn(ADDR_MOVIE_FPS_SYNC_A)
    assert struct.unpack("<II", mu.mem_read(g_cur_shut, 8)) == (1, 125)

    mu.mem_write(g_fps_slots + 0x28, struct.pack("<I", 6))  # 100p -> 1/200 via prop sync
    run_fn(0x02C95D08)
    assert struct.unpack("<II", mu.mem_read(g_cur_shut, 8)) == (1, 200)

    mu.mem_write(g_exp_mode, struct.pack("<I", 21))  # S&Q M
    mu.mem_write(g_sq_fps, struct.pack("<I", 0))     # 240fps -> 1/500
    run_fn(ADDR_SQ_FPS_SYNC)
    assert struct.unpack("<II", mu.mem_read(g_cur_shut, 8)) == (1, 500)

    mu.mem_write(g_exp_mode, struct.pack("<I", 16))
    mu.mem_write(g_fps_slots + 0x28, struct.pack("<I", 3))  # 25p -> 1/50
    run_fn(ADDR_SQ_FPS_SYNC_PROP)
    assert struct.unpack("<II", mu.mem_read(g_cur_shut, 8)) == (1, 50)

    run_fn(ADDR_SET_SHUT_SEQ, x0=0x10000100, x1=5, x2=0)  # idx 6 -> 11 (90 deg -> 1/100)
    assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ANGLE_IDX, 4))[0] == 11
    assert struct.unpack("<II", mu.mem_read(g_cur_shut, 8)) == (1, 100)

    run_fn(ADDR_SET_SHUT_SEQ, x0=0x10000100, x1=0xFFFFFFFF, x2=1)  # w2=1 wrap -> idx 10 (120 deg)
    assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ANGLE_IDX, 4))[0] == 10
    run_fn(ADDR_SET_SHUT_SEQ, x0=0x10000100, x1=1, x2=1)  # idx 10 -> 11 (90 deg -> 1/100)
    assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ANGLE_IDX, 4))[0] == 11
    assert struct.unpack("<II", mu.mem_read(g_cur_shut, 8)) == (1, 100)

    for bypass_lr in (RET_BYPASS_MODE_SYNC, RET_BYPASS_ABS_A, RET_BYPASS_ABS_B):
        before_deltas = len(em_log["step_deltas"])
        mu.reg_write(A.UC_ARM64_REG_SP, SP_TOP)
        mu.reg_write(A.UC_ARM64_REG_X30, bypass_lr)
        mu.reg_write(X(0), 0x10000100)
        mu.reg_write(W(1), 1)
        mu.reg_write(W(2), 0)
        mu.emu_start(ADDR_SET_SHUT_SEQ, STOP)
        assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ANGLE_IDX, 4))[0] == 11
        assert len(em_log["step_deltas"]) == before_deltas + 1
    lines.append("  [PASS] sync hooks (A/FF/SQ/prop) + w2=0/1 dial stepping + 3 LR bypasses verified")

    # 5. Real key dispatch (0x01ec7484..0x01ec76bc + 0x017fb9a4) C1 toggle + dual-plane OSD + FooterTouch
    key_evt = 0x10004000
    key_mgr = 0x10004200
    key_out_tmp = 0x10004800

    # Regression proof: stock 0x017fb9a4 remaps C1 -> 0x02070001 if not intercepted pre-remap
    mu.mem_write(key_mgr, b"\x00" * 0x500)
    mu.mem_write(key_evt, struct.pack("<IIIIII", 0, 0, TOGGLE_KEY_C1, TOGGLE_KEY_C1, TOGGLE_KEY_C1, 0))
    mu.mem_write(key_out_tmp, struct.pack("<I", KEY_NONE))
    run_fn(ADDR_KEY_REMAP_FN, x0=key_mgr + 0x58, x1=key_evt + 8, x2=key_out_tmp, x3=key_evt + 8)
    assert struct.unpack("<I", mu.mem_read(key_evt + 8, 4))[0] == 0x02070001

    def run_key_dispatch(kc: int):
        mu.mem_write(key_mgr, b"\x00" * 0x500)
        mu.mem_write(key_mgr + 0x430, struct.pack("<I", 2))
        mu.mem_write(key_evt, b"\x00" * 0x178)
        mu.mem_write(key_evt + 0x00, struct.pack("<I", 0))
        mu.mem_write(key_evt + 0x08, struct.pack("<I", kc))
        em_log["key_fn_calls"].clear()
        em_log["key_post_remap_codes"].clear()
        em_log["key_buf"] = None
        em_log["key_out"] = None
        run_fn(0x01EC7484, x0=key_mgr, x1=key_evt, x2=0, x3=0)
        return em_log["key_buf"], em_log["key_out"]

    run_key_dispatch(0x01010001)
    assert len(em_log["key_fn_calls"]) == 1 and em_log["key_post_remap_codes"] == [0x01010001]

    bk, ok = run_key_dispatch(TOGGLE_KEY_C1)
    assert bk == KEY_NONE and ok == KEY_NONE
    assert em_log["key_fn_calls"] == [] and em_log["key_post_remap_codes"] == []
    assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ENABLED, 4))[0] == 0

    for k_extra in (TOGGLE_KEY_C1_OFF, TOGGLE_KEY_C1_REPEAT):
        bk, ok = run_key_dispatch(k_extra)
        assert bk == KEY_NONE and ok == KEY_NONE
        assert em_log["key_fn_calls"] == [] and em_log["key_post_remap_codes"] == []

    bk, ok = run_key_dispatch(TOGGLE_KEY_C1)
    assert bk == KEY_NONE and ok == KEY_NONE
    assert em_log["key_fn_calls"] == [] and em_log["key_post_remap_codes"] == []
    assert struct.unpack("<I", mu.mem_read(RW_STATE_BASE + OFF_ENABLED, 4))[0] == 1

    # C1 in Still mode passes straight through to 0x017fb9a4 -> 0x02070001 -> 0x01ec670c
    mu.mem_write(g_exp_mode, struct.pack("<I", 4))
    run_key_dispatch(TOGGLE_KEY_C1)
    assert len(em_log["key_fn_calls"]) == 1 and em_log["key_post_remap_codes"] == [0x02070001]
    mu.mem_write(g_exp_mode, struct.pack("<I", 16))

    # OSD_FORMAT active -> sentinel 0x41 at [x19+0x43], [x19+0x40]=0, token0="90°"
    osd_obj = 0x10005000
    mu.mem_write(osd_obj, b"\x00" * 0x200)
    mu.mem_write(osd_obj + 0x40, b"\x01")
    mu.reg_write(A.UC_ARM64_REG_SP, SP_TOP)
    mu.reg_write(A.UC_ARM64_REG_X30, STOP)
    mu.reg_write(X(19), osd_obj)
    mu.emu_start(ADDR_OSD_FORMAT, STOP)
    assert mu.mem_read(osd_obj + 0x43, 1)[0] == OSD_SENTINEL
    assert mu.mem_read(osd_obj + 0x40, 1)[0] == 0
    s_txt = bytes(mu.mem_read(osd_obj + 0x50 + 4, 12)).split(b"\x00", 1)[0].decode("utf-8")
    assert s_txt == "90\u00b0", f"expected '90°', got {s_txt!r}"

    # View MP / MP desc / MP sync suppression + LV1-3 join + View MP update
    mp_obj = 0x10006000
    mu.mem_write(mp_obj, b"\x00" * 0x900)
    mu.mem_write(mp_obj + 0x208, struct.pack("<I", 5))
    mu.mem_write(mp_obj + 0x2BB, bytes([OSD_SENTINEL]))
    assert (run_fn(ADDR_MP_DESC_MODE_BL, x0=mp_obj) & 0xFFFFFFFF) == 3
    assert (run_fn(ADDR_MP_SYNC_MODE_BL, x0=mp_obj) & 0xFFFFFFFF) == 3
    mu.reg_write(A.UC_ARM64_REG_SP, SP_TOP)
    mu.reg_write(A.UC_ARM64_REG_X30, STOP)
    mu.reg_write(X(19), mp_obj + 0x798)
    mu.reg_write(X(20), mp_obj)
    mu.emu_start(ADDR_OSD_VIEW_MP, STOP)
    assert (mu.reg_read(W(0)) & 0xFFFFFFFF) == OSD_RAW_STR_PAT
    assert struct.unpack("<I", mu.mem_read(mp_obj + 0x798 + 0x4C, 4))[0] == OSD_HALIGN_CENTER

    for lv_va, lv_join in ((ADDR_OSD_LV1, ADDR_OSD_LV1_JOIN), (ADDR_OSD_LV2, ADDR_OSD_LV2_JOIN), (ADDR_OSD_LV3, ADDR_OSD_LV3_JOIN)):
        lv_frame_top = SP_TOP - 0x100
        mu.mem_write(lv_frame_top + 0x7B, bytes([OSD_SENTINEL]))
        mu.reg_write(A.UC_ARM64_REG_SP, lv_frame_top)
        mu.reg_write(A.UC_ARM64_REG_X29, lv_frame_top)
        mu.reg_write(A.UC_ARM64_REG_X30, STOP)
        mu.emu_start(lv_va, STOP)
        assert (mu.reg_read(W(0)) & 0xFFFFFFFF) == OSD_RAW_STR_PAT

    # Draw case when enabled and not suppressed
    mu.mem_write(mp_obj + 0x2A4, b"\x01")
    mu.mem_write(mp_obj + 0x2B8, b"\x00")
    mu.reg_write(A.UC_ARM64_REG_SP, SP_TOP)
    mu.reg_write(A.UC_ARM64_REG_X30, STOP)
    mu.reg_write(X(19), mp_obj)
    mu.emu_start(ADDR_VIEW_MP_UPDATE, STOP)
    assert em_log["widget_modes"] == []

    # Hide case when [mp_obj + 0x2B8] != 0 -> sets child widget (mp_obj + 0x5C0) mode to 3
    mu.mem_write(mp_obj + 0x2B8, b"\x01")
    mu.reg_write(A.UC_ARM64_REG_SP, SP_TOP)
    mu.reg_write(A.UC_ARM64_REG_X30, STOP)
    mu.reg_write(X(19), mp_obj)
    mu.emu_start(ADDR_VIEW_MP_UPDATE, STOP)
    assert em_log["widget_modes"][-1] == (mp_obj + 0x5C0, 3)

    # FooterTouch active ("${v1}" = 0x0200a0b3 + "90°") vs Still stock fallthrough
    footer_item = 0x10007000
    footer_shut = 0x10007400
    mu.mem_write(footer_item, b"\x00" * 0x200)
    mu.mem_write(footer_shut, struct.pack("<I", 1) + b"\x00" * 0x3C + struct.pack("<I", 100))
    run_fn(ADDR_FOOTER_TOUCH_SHUTTER, x1=footer_item, x3=footer_shut, x4=100)
    assert struct.unpack("<I", mu.mem_read(footer_item + 0x30, 4))[0] == OSD_FOOTER_PAT
    ft_txt = bytes(mu.mem_read(footer_item + 0x58 + 4, 12)).split(b"\x00", 1)[0].decode("utf-8")
    assert ft_txt == "90\u00b0", f"expected FooterTouch '90°', got {ft_txt!r}"

    mu.mem_write(g_exp_mode, struct.pack("<I", 4))
    before_ft = em_log["footer_stock_calls"]
    run_fn(ADDR_FOOTER_TOUCH_SHUTTER, x1=footer_item, x3=footer_shut, x4=100)
    assert em_log["footer_stock_calls"] == before_ft + 1

    lines.append("  [PASS] Real key dispatch (C1 buf_key/out_key clear + Still passthrough), OSD (${v1}), LV1-3, MP suppress, FooterTouch verified")
    return lines


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build and emulate shutterangle3_a7r5_v1 for A7R V 4.00")
    ap.add_argument("--appfw", help="Path to stock A7R V 4.00 appFw.so (or set A7RV_APPFW / A7RV_FW)")
    ap.add_argument("--skip-emu", action="store_true", help="Skip Unicorn emulation (build files only)")
    args = ap.parse_args(argv)

    appfw = resolve_appfw(args.appfw)
    z = appfw.read_bytes()
    sha = hashlib.sha256(z).hexdigest()
    assert sha == APPFW_SHA256, f"appFw.so SHA-256 mismatch: {sha} != {APPFW_SHA256}"

    cave_bytes, labels, sites, h_text, design_obj = build_artifacts(z)

    PB_H.write_text(h_text, encoding="utf-8")
    design_json = json.dumps(design_obj, indent=2, sort_keys=False) + "\n"
    (HERE / f"{NAME}.json").write_text(design_json, encoding="utf-8")
    (DESIGNS / f"{NAME}.json").write_text(design_json, encoding="utf-8")

    helpers = compile_helpers()
    summary = [
        f"Design: {NAME} (A7R V 4.00, appFw SHA-256 {APPFW_SHA256})",
        f"Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware",
        f"PB_BUILD: {design_obj['pb_build']}",
        f"RX cave: {hex(RX_CAVE_BASE)} ({len(cave_bytes)} bytes / {design_obj['rx_cave_size']} padded, {len(sites)} pb_s0 sites)",
        f"RW state: {hex(RW_STATE_BASE)} ({RW_STATE_SIZE} bytes volatile .bss)",
        "Helpers: " + ", ".join(f"SA{lvl}={p.name} ({p.stat().st_size} B)" for lvl, p in sorted(helpers.items())),
    ]

    if not args.skip_emu:
        summary.extend(emulate_elf_lifecycle(z, helpers))
        summary.extend(emulate_appfw(z, labels, sites))

    out_txt = "\n".join(summary) + "\n"
    (HERE / "emulation_result_shutterangle3_a7r5.txt").write_text(out_txt, encoding="utf-8")
    print(out_txt, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
