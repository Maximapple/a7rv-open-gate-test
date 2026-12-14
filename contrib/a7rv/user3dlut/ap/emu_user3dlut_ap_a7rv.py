# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""AArch64 + ARM32 Thumb-2 Unicorn real-binary verification for user3dlut_ap_a7rv_v1 (A7R V 4.00).

Verifies:
  1. PB ELF lifecycle (check READY -> apply DONE -> check APPLIED -> guard refusal -> rollback -> putback -> READY)
  2. RAM-only /tmp_wbshd/l redirect, mount_lut->mkdir, umount_lut->0, PP_TABLE[12..15], SetDisplayLut(12..15)
  3. 9 Menu + 29 MenuOpt col-16 enables + 4 PictureProfile[12..15] guards + 10 relocated HAITA predicates (<2, <3, <19)
  4. All 7 UIPC/ISP hooks (PP4056, CL402F, ISO4029, DRO4010, SetLutParam 0x4157, SetDisplayLut 0x4154, Bulk4063)
     across Photo pass-through and Movie PPLUT1..4
  5. Real A7R V cpapp-b.bin Thumb-2 Unicorn proof of native CP Infra 0x4154, 0x4155, 0x4157, 0x4158

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
"""
from __future__ import annotations

import hashlib
import io
import os
import struct
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM, UC_ARCH_ARM64, UC_HOOK_CODE, UC_MODE_ARM, UC_MODE_THUMB, Uc
from unicorn.arm64_const import *
from unicorn.arm_const import *

HERE = Path(__file__).resolve().parent
LUTCLAMP_DIR = HERE.parent / "lutclamp"
sys.path.insert(0, str(LUTCLAMP_DIR))
import emu_lutclamp_a7rv as E  # noqa: E402

REPO = HERE.parents[3]
HELPER_R5 = REPO / "windows" / "tools" / "camera_tests" / "CT6_memory_read_check" / "helper_a7r5"

HAITA_PIDS = (1438, 1439, 1440, 1683, 2068, 7820, 8076, 8077, 8078, 8079, 8075)
HAITA_TBL_VA = 0x05557088


def init_relocs_for_appfw(proc: E.SparseAppFw, raw: bytes) -> None:
    elf = ELFFile(io.BytesIO(raw))
    rela = elf.get_section_by_name(".rela.dyn")
    targets = {HAITA_TBL_VA + pid * 24 for pid in HAITA_PIDS}
    for rel in rela.iter_relocations():
        if rel["r_offset"] in targets:
            assert proc.write(E.APPFW_BASE + rel["r_offset"], struct.pack("<Q", E.APPFW_BASE + rel["r_addend"]))


def run_functional_suite(raw: bytes, applied_proc: E.SparseAppFw) -> None:
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    uc.mem_map(0x0, 0x08F00000)
    uc.mem_map(0x10000000, 0x40000)
    uc.mem_write(0x0, raw[0:E.RX_END])
    uc.mem_write(E.RW_VA, raw[E.RW_OFF:E.RW_OFF + E.RW_FSZ])

    for pa, pg in applied_proc.pages.items():
        va = pa - E.APPFW_BASE
        if 0 <= va < 0x08EA0000:
            uc.mem_write(va, bytes(pg))
    for pid in HAITA_PIDS:
        val = struct.unpack("<Q", applied_proc.read(E.APPFW_BASE + HAITA_TBL_VA + pid * 24, 8))[0]
        uc.mem_write(HAITA_TBL_VA + pid * 24, struct.pack("<Q", val - E.APPFW_BASE))

    STACK = 0x10028000
    STOP = 0x1003F000
    uc.mem_write(STOP, b"\xc0\x03\x5f\xd6")  # ret

    # 1. Verify RAM-only LUT strings, preserved UX_LAYER_AAA_VA ("AAA\0" for 0x182A984), AAA ADD updates, PP_TABLE[12..15], & Menu/Option col-16 flips
    assert bytes(uc.mem_read(0x04AF8F11, 18)) == b"\x00/tmp_wbshd/l/AAA\x00"
    assert bytes(uc.mem_read(0x04AF8F1F, 4)) == b"AAA\x00"
    assert bytes(uc.mem_read(0x04AF8F23, 14)) == b"/tmp_wbshd/l\x00\x00"
    for add_va in (0x30A268C, 0x30A26FC):
        assert struct.unpack("<I", uc.mem_read(add_va, 4))[0] == 0x913C4863
    assert list(uc.mem_read(0x04A210E8 + 12, 4)) == [1, 1, 1, 1]
    assert uc.mem_read(0x588D6BA, 2) == b"\x01\x00"
    assert uc.mem_read(0x583C33C, 2) == b"\x01\x00"
    assert uc.mem_read(0x3F42180 + 0x64, 2) == b"\x01\x00"

    mkdir_calls: list[tuple[str, int]] = []
    traced_uipc: list[tuple[int, bytes]] = []
    infra_msgs: list[tuple[int, int, bytes]] = []

    def rd_cstr(va: int) -> str:
        out = bytearray()
        while len(out) < 128:
            c = uc.mem_read(va + len(out), 1)[0]
            if c == 0:
                break
            out.append(c)
        return out.decode("ascii")

    def on_code(u, addr, size, _):
        if addr == 0x016DC5B0:  # mkdir@PLT
            mkdir_calls.append((rd_cstr(u.reg_read(UC_ARM64_REG_X0)), u.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF))
            u.reg_write(UC_ARM64_REG_X0, 0)
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_X30))
        elif addr == 0x0369448C:  # ap_uipc_trace(cmd_id, payload, sz)
            cmd = u.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF
            ptr = u.reg_read(UC_ARM64_REG_X1)
            sz = u.reg_read(UC_ARM64_REG_X2)
            traced_uipc.append((cmd, bytes(u.mem_read(ptr, min(sz, 0x958)))))
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_X30))
        elif addr == 0x0355882C:  # ap_infra_exec_wait(dest, msg, sz, ...)
            dest = u.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF
            ptr = u.reg_read(UC_ARM64_REG_X1)
            sz = u.reg_read(UC_ARM64_REG_X2)
            infra_msgs.append((dest, sz, bytes(u.mem_read(ptr, sz))))
            u.reg_write(UC_ARM64_REG_X0, 0)
            u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_X30))

    h = uc.hook_add(UC_HOOK_CODE, on_code)
    try:
        # 2. mount_lut / umount_lut
        uc.reg_write(UC_ARM64_REG_SP, STACK)
        uc.reg_write(UC_ARM64_REG_X30, STOP)
        uc.emu_start(0x030A284C, STOP, count=2000)
        assert uc.reg_read(UC_ARM64_REG_X0) == 0
        assert mkdir_calls == [("/tmp_wbshd/l", 0x1ED), ("/tmp_wbshd/l/AAA", 0x1ED)], mkdir_calls

        uc.reg_write(UC_ARM64_REG_SP, STACK)
        uc.reg_write(UC_ARM64_REG_X0, 99)
        uc.reg_write(UC_ARM64_REG_X30, STOP)
        uc.emu_start(0x030A289C, STOP, count=100)
        assert uc.reg_read(UC_ARM64_REG_X0) == 0

        # 3. HAITA availability predicates (10 relocated + 8075 stock always-avail)
        for pid, lim in ((1438, 2), (1439, 3), (1440, 3), (1683, 19), (2068, 2), (7820, 19), (8076, 19), (8079, 19)):
            fn = struct.unpack("<Q", uc.mem_read(HAITA_TBL_VA + pid * 24, 8))[0]
            for val in (0, lim - 1, lim, lim + 1):
                uc.reg_write(UC_ARM64_REG_X0, val)
                uc.reg_write(UC_ARM64_REG_X30, STOP)
                uc.emu_start(fn, STOP, count=100)
                got = uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF
                assert got == (1 if val < lim else 0), (pid, lim, val, got)

        # 4. SetDisplayLut(0x35525BC) cmp w0, #0xf check for PPLUT1..4 (12..15)
        PKT = 0x10010000
        for pp in (12, 13, 15):
            uc.mem_write(PKT, b"\x00" * 32)
            uc.reg_write(UC_ARM64_REG_X0, pp)
            uc.reg_write(UC_ARM64_REG_X1, 0)
            uc.reg_write(UC_ARM64_REG_X2, 1)
            uc.reg_write(UC_ARM64_REG_X3, 1)
            uc.reg_write(UC_ARM64_REG_X4, PKT)
            uc.reg_write(UC_ARM64_REG_X30, STOP)
            uc.emu_start(0x035525BC, STOP, count=100)
            assert list(uc.mem_read(PKT + 8, 5)) == [1, 1, 1, 1, 1], pp

        # 5. UIPC hooks helper
        def bl_target(call_va: int) -> int:
            w = struct.unpack("<I", uc.mem_read(call_va, 4))[0]
            imm = w & 0x3FFFFFF
            if imm & (1 << 25):
                imm -= 1 << 26
            return call_va + (imm << 2)

        def call_uipc_hook(call_va: int, cmd: int, data: bytes) -> bytes:
            uc.mem_write(PKT, data)
            uc.reg_write(UC_ARM64_REG_SP, STACK)
            uc.reg_write(UC_ARM64_REG_X0, cmd)
            uc.reg_write(UC_ARM64_REG_X1, PKT)
            uc.reg_write(UC_ARM64_REG_X2, len(data))
            uc.reg_write(UC_ARM64_REG_X30, STOP)
            uc.emu_start(bl_target(call_va), STOP, count=5000)
            return bytes(uc.mem_read(PKT, len(data)))

        # 5a. Photo mode -> pass-through untouched
        uc.mem_write(0x07F0BE38, struct.pack("<I", 0))   # g_still_movie_switch = Still
        uc.mem_write(0x07F14650, struct.pack("<I", 0))   # g_direct_rec = 0
        uc.mem_write(0x07F34BB0, struct.pack("<I", 0))   # g_shoot_mode = Still
        uc.mem_write(0x07F20840, struct.pack("<I", 12))  # g_picture_prof = PPLUT1
        uc.mem_write(0x07F1E4E8, struct.pack("<I", 0))   # g_log_shooting = 0
        out_cl = call_uipc_hook(0x0356150C, 0x402F, b"\x02\x00\x00\x00")
        assert out_cl[0] == 2
        out_dro = call_uipc_hook(0x03563DCC, 0x4010, b"\x03\x00\x00\x00")
        assert out_dro[0] == 3

        # 5b. Movie mode + PPLUT1 (PP=12, LogShooting=0) -> S-Log3 ISP + Base ISO 800 + CP 0x4154/0x4157
        uc.mem_write(0x07F0BE38, struct.pack("<I", 1))   # Movie/S&Q switch ON
        uc.mem_write(0x07F14650, struct.pack("<I", 1))   # direct_rec = 1
        uc.mem_write(0x07F34BB0, struct.pack("<I", 29))  # shoot_mode = Movie (bit 29 in 0x37FE0000)
        uc.mem_write(0x07F20050, struct.pack("<I", 14))  # g_iso = ISO 800
        uc.mem_write(0x07F60AB0, struct.pack("<I", 10))  # g_iso_min
        uc.mem_write(0x07F60B88, struct.pack("<I", 30))  # g_iso_max
        infra_msgs.clear()

        out_pp = call_uipc_hook(0x03560994, 0x4056, b"\x00" * 48)
        assert out_pp[46] == 1 and out_pp[18] == 12 and out_pp[0] == 11, out_pp[:20]
        sent_cmds = [(struct.unpack("<H", m[2:4])[0], m[8:]) for dest, _, m in infra_msgs if dest == 0x90030001]
        assert [c for c, _ in sent_cmds] == [0x4010, 0x402F, 0x4029, 0x4154, 0x4157], sent_cmds
        assert sent_cmds[1][1][0] == 0xFF and sent_cmds[2][1][3] == 20 and sent_cmds[2][1][4] == 41
        assert list(sent_cmds[3][1][:5]) == [1, 1, 1, 1, 1]
        assert sent_cmds[4][1][1] == 0

        assert call_uipc_hook(0x0356150C, 0x402F, b"\x02\x00\x00\x00")[0] == 0xFF
        assert call_uipc_hook(0x03563DCC, 0x4010, b"\x03\x00\x00\x00")[0] == 0
        iso_out = call_uipc_hook(0x03562748, 0x4029, bytes([14, 10, 30, 7, 41, 0, 0, 0]))
        assert iso_out[1] == 20 and iso_out[3] == 20 and iso_out[4] == 41
        assert call_uipc_hook(0x0355AA3C, 0x4157, bytes([11, 3, 0, 0, 0, 0, 0, 0]))[1] == 0
        assert list(call_uipc_hook(0x0355AAC4, 0x4154, bytes(8))[:5]) == [1, 1, 1, 1, 1]

        # Bulk 0x4063 atomic clamp/enable (buf = x20 + 8, sz = 0x958)
        bulk = bytearray(0x958)
        bulk[0xB0] = 3
        bulk[0x198:0x198 + 6] = bytes([14, 10, 30, 7, 41, 0])
        bulk[0x1C0] = 2
        bulk[0x8F0 + 1] = 3
        bulk_out = call_uipc_hook(0x0355A484, 0x4063, bytes(bulk))
        assert bulk_out[0xB0] == 0 and bulk_out[0x1C0] == 0xFF
        assert bulk_out[0x198 + 3] == 20 and bulk_out[0x198 + 4] == 41
        assert bulk_out[0x2A4 + 46] == 1 and bulk_out[0x2A4 + 18] == 12
        assert bulk_out[0x8F0 + 1] == 0 and list(bulk_out[0x880:0x885]) == [1, 1, 1, 1, 1]

        # Exit PPLUT1 -> PP=0 clears state and sends restore 0x4029/0x4154/0x4157
        uc.mem_write(0x07F20840, struct.pack("<I", 0))
        infra_msgs.clear()
        call_uipc_hook(0x03560994, 0x4056, b"\x00" * 48)
        rst_cmds = [struct.unpack("<H", m[2:4])[0] for _, _, m in infra_msgs]
        assert rst_cmds == [0x4029, 0x4154, 0x4157], rst_cmds
        # 6. Custom Key/Dial Set col16 unlocks via native sub_1BD8A2C (0x59C Movie+PB, 0x1F5 Movie; Still=0)
        CK_OBJ, CK_VT, CK_STUBS = 0x10029000, 0x10029100, 0x10029400
        uc.mem_write(CK_OBJ, struct.pack("<Q", CK_VT))
        uc.mem_write(CK_STUBS, struct.pack("<4I", 0x52800200, 0xD65F03C0, 0x52800020, 0xD65F03C0))  # w0=16, w0=1
        uc.mem_write(CK_VT + 1248, struct.pack("<Q", CK_STUBS))
        uc.mem_write(CK_VT + 2808, struct.pack("<Q", CK_STUBS + 8))
        ck_mid_to_lid = {0x59C: 0x586, 0x1F5: 0x1E9}

        def hook_ck_map(u, addr, _sz, _):
            if addr == 0x1BD86D8:
                mid = u.reg_read(UC_ARM64_REG_W0)
                u.reg_write(UC_ARM64_REG_X0, ck_mid_to_lid[mid])
                u.reg_write(UC_ARM64_REG_PC, u.reg_read(UC_ARM64_REG_X30))

        h_ck = uc.hook_add(UC_HOOK_CODE, hook_ck_map, begin=0x1BD86D8, end=0x1BD86DC)
        try:
            for item_va, col16_va, exp_mid, exp_flags, exp_mtypes in (
                (0x3F0A5CC, 0x3F0A6B0, 0x59C, bytes((0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 1, 1, 1)), {14, 15, 19, 20, 21}),
                (0x3EB0EA0, 0x3EB0F84, 0x1F5, bytes((0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 1, 0, 0)), {14, 15, 19}),
            ):
                assert struct.unpack("<I", uc.mem_read(item_va, 4))[0] == exp_mid
                assert bytes(uc.mem_read(col16_va, 14)) == exp_flags
                assert bytes(uc.mem_read(item_va + 4, 14)) == exp_flags
                for mtype in range(8, 22):
                    uc.reg_write(UC_ARM64_REG_SP, STACK)
                    uc.reg_write(UC_ARM64_REG_X0, CK_OBJ)
                    uc.reg_write(UC_ARM64_REG_X1, mtype)
                    uc.reg_write(UC_ARM64_REG_X2, item_va)
                    uc.reg_write(UC_ARM64_REG_X30, STOP)
                    uc.emu_start(0x1BD8A2C, STOP, count=2000)
                    got = uc.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF
                    assert got == (1 if mtype in exp_mtypes else 0), (hex(exp_mid), mtype, got)
        finally:
            uc.hook_del(h_ck)
    finally:
        uc.hook_del(h)

    print(f"user3dlut_ap_a7rv functional Unicorn suite PASS (RAM mkdir={len(mkdir_calls)}, UIPC={len(traced_uipc)}, AAA+CustomKeys OK)")


def run_cp_rom_suite(cp_raw: bytes) -> None:
    """Prove A7R V native CP ROM (cpapp-b.bin) 0x4154, 0x4155, 0x4157, 0x4158 Infra handlers update DesiredState_G."""
    CP_BASE = 0x108000
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(CP_BASE, 0x01900000)  # covers ROM 0x108000..0x11d5070 + RAM 0x15799c0..0x1916000
    uc.mem_write(CP_BASE, cp_raw)

    STACK = 0x01980000
    STOP = 0x01984000
    MSG = 0x01985000
    uc.mem_write(STOP, b"\x00\xbf\x00\xbf")  # nop.n; nop.n

    def on_code(u, addr, size, _):
        if addr in (0x00B0DE92, 0x00B0E4AE, 0x00B0E344, 0x005F58B0):
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    h = uc.hook_add(UC_HOOK_CODE, on_code)
    try:
        # 1. Infra 0x4157 (0x898D62): writes DesiredState_G (0x0157AA10) +0xbd4..+0xbe4
        uc.mem_write(MSG, struct.pack("<IIBBBBBBBB", 0x41570005, 1, 2, 1, 0, 1, 1, 0, 0, 0))
        uc.reg_write(UC_ARM_REG_SP, STACK)
        uc.reg_write(UC_ARM_REG_R0, MSG)
        uc.reg_write(UC_ARM_REG_LR, STOP | 1)
        uc.emu_start(0x898D62 | 1, STOP, count=5000)
        assert struct.unpack("<I", uc.mem_read(0x0157AA10 + 0xBD4, 4))[0] == 2
        assert struct.unpack("<I", uc.mem_read(0x0157AA10 + 0xBD8, 4))[0] == 1

        # 2. Infra 0x4158 (0x33EE40): writes DesiredState_G +0x404..+0x408
        uc.mem_write(MSG, struct.pack("<IIII", 0x41580005, 2, 0x0000000B, 1))
        uc.reg_write(UC_ARM_REG_SP, STACK)
        uc.reg_write(UC_ARM_REG_R0, MSG)
        uc.reg_write(UC_ARM_REG_LR, STOP | 1)
        uc.emu_start(0x33EE40 | 1, STOP, count=5000)
        assert struct.unpack("<I", uc.mem_read(0x0157AA10 + 0x404, 4))[0] == 0xB
        assert struct.unpack("<I", uc.mem_read(0x0157AA10 + 0x408, 4))[0] == 1

        # 3. Infra 0x4154 (0x3454FC): writes DesiredState_G +0x60..+0x63 out0..out3 enables
        uc.mem_write(MSG, struct.pack("<IIBBBBBBBB", 0x41540005, 3, 1, 1, 1, 1, 1, 0, 0, 0))
        uc.reg_write(UC_ARM_REG_SP, STACK)
        uc.reg_write(UC_ARM_REG_R0, MSG)
        uc.reg_write(UC_ARM_REG_LR, STOP | 1)
        uc.emu_start(0x3454FC | 1, STOP, count=5000)
        assert list(uc.mem_read(0x0157AA10 + 0x60, 4)) == [1, 1, 1, 1]

        # 4. Infra 0x4155 (0x3455A4): UserLUT DMM slot update into 0x015799C0
        uc.mem_write(0x015799C0, struct.pack("<I", 0))
        uc.mem_write(MSG, struct.pack("<IIIIII", 0x41550005, 4, 1, 5, 1, 0x1000))
        uc.reg_write(UC_ARM_REG_SP, STACK)
        uc.reg_write(UC_ARM_REG_R0, MSG)
        uc.reg_write(UC_ARM_REG_LR, STOP | 1)
        uc.emu_start(0x3455A4 | 1, STOP, count=5000)
        assert struct.unpack("<I", uc.mem_read(0x015799C0, 4))[0] == 5
    finally:
        uc.hook_del(h)
    print("A7R V native CP ROM 0x4154..0x4158 Unicorn suite PASS")


def main() -> int:
    appfw = Path(os.environ.get("A7RV_APPFW", ""))
    if not appfw.is_file():
        raise SystemExit("Set A7RV_APPFW=/path/to/appFw.so")
    raw = appfw.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == E.R5_SHA

    proc = E.SparseAppFw(raw)
    init_relocs_for_appfw(proc, raw)

    l36 = HELPER_R5 / "libJit_a7r5_UA36.so"
    l37 = HELPER_R5 / "libJit_a7r5_UA37.so"
    l38 = HELPER_R5 / "libJit_a7r5_UA38.so"

    t, pw = E.run_pb_elf(l36, proc)
    assert "verdict: READY" in t and not pw, t
    t, pw = E.run_pb_elf(l37, proc)
    assert "DONE: every site holds the target bytes (apply)" in t, t
    assert pw[-1][0] == 0x0355A484, pw[-1]
    t, pw = E.run_pb_elf(l36, proc)
    assert "verdict: APPLIED" in t and not pw, t

    run_functional_suite(raw, proc)

    bad_proc = E.SparseAppFw(raw)
    init_relocs_for_appfw(bad_proc, raw)
    bad_proc.write(E.APPFW_BASE + 0x035525BC, b"\x00\x00\x00\x00")
    t, pw = E.run_pb_elf(l37, bad_proc)
    assert "!! refused:" in t and not pw, t

    rb_proc = E.SparseAppFw(raw)
    init_relocs_for_appfw(rb_proc, raw)
    t, _ = E.run_pb_elf(l37, rb_proc, fail_on_pwrite=8)
    assert "NOT DONE: a step failed; every site this run touched was put back" in t, t
    assert rb_proc.read(E.APPFW_BASE + 0x0355A484, 4) == raw[0x0355A484:0x0355A488]
    assert rb_proc.read(E.APPFW_BASE + 0x04A210E8 + 12, 4) == b"\x00\x00\x00\x00"

    t, pw = E.run_pb_elf(l38, proc)
    assert "DONE: every site holds the target bytes (put back)" in t, t
    assert pw[0][0] == 0x0355A484, pw[0]
    t, _ = E.run_pb_elf(l36, proc)
    assert "verdict: READY" in t, t

    cpapp = Path(os.environ.get("A7RV_CPAPP", os.environ.get("A7R5_CPAPP_B", "")))
    if cpapp.is_file():
        run_cp_rom_suite(cpapp.read_bytes())

    print("user3dlut_ap_a7rv_v1 Unicorn suite PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
