# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Design user3dlut_ap_a7rv_v1 (A7R V 4.00, OFFLINE-EMULATED ONLY — not yet tested on physical hardware):
100% volatile RAM-only AP-side Native 17^3 User 3D-LUT unlock + S-Log3 ISP sync + tmpfs /tmp_wbshd/l redirect.

  python gen_user3dlut_ap_a7rv.py --appfw <appFw.so> [--compile]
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

from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs
from elftools.elf.elffile import ELFFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_R5 = CT6 / "helper_a7r5"

R5_SHA = "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"
NAME = "user3dlut_ap_a7rv_v1"
RX_END = 0x0500FBB7
RW_OFF = 0x05010048
RW_VA = 0x05020048
RW_FSZ = 0x00CCB0B8

STUB_CAVE = 0x016C41B0
UIPC_CAVE = 0x016C4210
UIPC_CAVE_MAX = 0x0DF0
LUT_ISP_BSS_VA = 0x08E70000

SET_DISPLAY_LUT_VA = 0x035525BC
PP_TRACE_CALL_VA = 0x03560994
CL_TRACE_CALL_VA = 0x0356150C
ISO_TRACE_CALL_VA = 0x03562748
DRO_TRACE_CALL_VA = 0x03563DCC
LUT_PARAM_4157_TRACE_VA = 0x0355AA3C
DISP_LUT_4154_TRACE_VA = 0x0355AAC4
BULK4063_TRACE_VA = 0x0355A484

# A7R V stock col-16 menu descriptors are 0x0000 -> flip to 0x0001
MENU_COL16_SITES = (
    ("LogShootSet_0x9b",      0x588D6BA),
    ("LogShooting_0x9c",      0x583FB24),
    ("ColorGamut_0x9d",       0x5834054),
    ("EmbedLutFile_0x9e",     0x5845A34),
    ("SelectLUT_0x1f5",       0x583C33C),
    ("ManageUserLUT_0x1f6",   0x585DAAA),
    ("ManageUserLUT_1_0x1f7", 0x5863FFC),
    ("ManageUserLUT_2_0x1f8", 0x585FE44),
    ("DisplayLUT_0x43c",      0x583995C),
)

MENU_OPT_COL16_SITES = (
    ("LogShooting_opt",  0x3FB7480, range(0, 2)),
    ("ColorGamut_opt",   0x3F9EB00, range(0, 3)),
    ("EmbedLutFile_opt", 0x3FBDE80, range(0, 3)),
    ("SelectLUT_opt",    0x3F42180, range(0, 19)),
    ("DisplayLUT_opt",   0x3F3D980, range(0, 2)),
)
PP_OPT_COL16_GUARD = ("PictureProfile_opt", 0x3FC9D00, range(12, 16))

HAITA_TBL_VA = 0x05557088
FN_UNAVAIL = 0x02905250
FN_ALWAYS_AVAIL = 0x02905250
HAITA_PRMID_LIMITS = (
    (1438, "setting_log_shooting",     2),
    (1439, "setting_gamut",            3),
    (1440, "setting_embed_lut_file",   3),
    (1683, "setting_select_lut",      19),
    (2068, "setting_apply_lut",        2),
    (7820, "cube_file_import_req",    19),
    (8076, "setting_pplut1_link",     19),
    (8077, "setting_pplut2_link",     19),
    (8078, "setting_pplut3_link",     19),
    (8079, "setting_pplut4_link",     19),
)

# Custom Key/Dial Set table (col 16): *item_ea is menu_id; 14-byte flags at item_va + 4 + col*14
# Layout: [0..5]=Still (menu_type 8..13), [6..11]=Movie (14..19), [12..13]=Playback (20..21).
CUSTOM_KEY_MOVIE_FLAGS = bytes((0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 1, 0, 0))
CUSTOM_KEY_MOVIE_PB_FLAGS = bytes((0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 1, 1, 1))
CUSTOM_KEY_COL16_PATCHES = (
    ("DisplayLUTSwitch_0x59c", 0x3F0A5CC, 0x3F0A6B0, 0x59C, CUSTOM_KEY_MOVIE_PB_FLAGS),
    ("SelectLUT_0x1f5",        0x3EB0EA0, 0x3EB0F84, 0x1F5, CUSTOM_KEY_MOVIE_FLAGS),
)

PP_TABLE_VA = 0x04A210E8
STR_LUT_AAA_VA = 0x04AF8F11
UX_LAYER_AAA_VA = 0x04AF8F1F  # appFw 0x182A984 reads "AAA" from the end of STR_LUT_AAA_VA
STR_LUT_DIR_VA = 0x04AF8F23
RAM_LUT_AAA_STR_VA = STR_LUT_AAA_VA + 1  # 0x04AF8F12: right-aligned "/tmp_wbshd/l/AAA\0" preserves "AAA\0"
MOUNT_LUT_VA = 0x030A284C
UMOUNT_LUT_VA = 0x030A289C
PLT_MKDIR_VA = 0x016DC5B0
STR_LUT_AAA_ADD_SITES = (
    ("snprintf_aaa_0x30a268c", 0x30A268C, 0x913C4463, 0x913C4863),
    ("snprintf_aaa_0x30a26fc", 0x30A26FC, 0x913C4463, 0x913C4863),
)

RAM_AAA_PREFIX = b"\x00/tmp_wbshd/l/"    # 14 B right-aligned prefix before untouched "AAA\0" at UX_LAYER_AAA_VA
RAM_DIR_BYTES = b"/tmp_wbshd/l\x00\x00"      # 14 B matching "/usr/data/lut\0"


def va2off(va: int) -> int:
    if 0 <= va < RX_END:
        return va
    if RW_VA <= va < RW_VA + RW_FSZ:
        return RW_OFF + (va - RW_VA)
    raise ValueError(f"VA not file-backed: {va:#x}")


def encode_adrp(pc: int, target: int, rd: int) -> int:
    page_delta = (target & ~0xFFF) - (pc & ~0xFFF)
    assert page_delta % 0x1000 == 0 and -(1 << 32) <= page_delta < (1 << 32)
    imm = (page_delta >> 12) & 0x1FFFFF
    return 0x90000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5) | (rd & 0x1F)


def encode_add_imm(rd: int, rn: int, imm12: int) -> int:
    assert 0 <= imm12 < 0x1000
    return 0x91000000 | (imm12 << 10) | ((rn & 0x1F) << 5) | (rd & 0x1F)


def encode_bl(pc: int, target: int) -> int:
    d = target - pc
    assert d % 4 == 0 and -(1 << 27) <= d < (1 << 27)
    return 0x94000000 | ((d >> 2) & 0x03FFFFFF)


def encode_avail_stub(limit: int) -> bytes:
    insns = (0x7100001F | (limit << 10), 0x1A9F27E0, 0xD65F03C0)
    blob = struct.pack("<3I", *insns)
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    dec = [(i.mnemonic, i.op_str) for i in md.disasm(blob, 0)]
    exp = [("cmp", f"w0, #{limit:#x}" if limit >= 10 else f"w0, #{limit}"), ("cset", "w0, lo"), ("ret", "")]
    assert dec == exp, (dec, exp)
    return blob


def encode_mount_lut() -> bytes:
    pc, words = MOUNT_LUT_VA, []

    def emit(w: int) -> None:
        nonlocal pc
        words.append(w)
        pc += 4

    emit(0xA9BF7BFD)                                  # stp x29, x30, [sp, #-0x10]!
    emit(0x910003FD)                                  # mov x29, sp
    emit(encode_adrp(pc, STR_LUT_DIR_VA, 0))
    emit(encode_add_imm(0, 0, STR_LUT_DIR_VA & 0xFFF))
    emit(0x52803DA1)                                  # mov w1, #0x1ed
    emit(encode_bl(pc, PLT_MKDIR_VA))
    emit(encode_adrp(pc, RAM_LUT_AAA_STR_VA, 0))
    emit(encode_add_imm(0, 0, RAM_LUT_AAA_STR_VA & 0xFFF))
    emit(0x52803DA1)
    emit(encode_bl(pc, PLT_MKDIR_VA))
    emit(0x52800000)                                  # mov w0, #0
    emit(0xA8C17BFD)                                  # ldp x29, x30, [sp], #0x10
    emit(0xD65F03C0)                                  # ret
    blob = struct.pack(f"<{len(words)}I", *words)
    assert len(blob) <= 0x50
    return blob


def compile_uipc_blob() -> tuple[bytes, dict[str, int]]:
    zig = [sys.executable, "-m", "ziglang"]
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        obj_p = tdp / "ap_lut_uipc.o"
        ld_p = tdp / "ap_lut_uipc.ld"
        elf_p = tdp / "ap_lut_uipc.elf"
        subprocess.run(
            zig + [
                "cc", "-target", "aarch64-linux-gnu", "-Oz", "-fomit-frame-pointer", "-fPIE",
                "-ffreestanding", "-fno-stack-protector", "-fno-asynchronous-unwind-tables",
                "-fno-unwind-tables", "-fno-jump-tables", "-Wall", "-Wextra", "-Werror",
                "-c", str(HERE / "a7rv_ap_lut_uipc.c"), "-o", str(obj_p),
            ],
            check=True,
        )
        ld_p.write_text(
            "ap_uipc_trace        = 0x369448c;\n"
            "ap_infra_exec_wait   = 0x355882c;\n"
            "ap_is_movie_mode     = 0x2dc2434;\n"
            "g_still_movie_switch = 0x7f0be38;\n"
            "g_direct_rec         = 0x7f14650;\n"
            "g_log_shooting       = 0x7f1e4e8;\n"
            "g_setting_gamut      = 0x7f1e510;\n"
            "g_setting_gamut2     = 0x7f1e578;\n"
            "g_iso                = 0x7f20050;\n"
            "g_picture_prof       = 0x7f20840;\n"
            "g_shoot_mode         = 0x7f34bb0;\n"
            "g_iso_min            = 0x7f60ab0;\n"
            "g_iso_max            = 0x7f60b88;\n"
            f"g_lut_isp_state      = {LUT_ISP_BSS_VA:#x};\n"
            "SECTIONS {\n"
            f"  .blob {UIPC_CAVE:#x} : {{ *(.text*) *(.rodata*) }}\n"
            "  /DISCARD/ : { *(.comment*) *(.note*) *(.eh_frame*) *(.ARM*) *(.data*) *(.bss*) }\n"
            "}\n",
            encoding="ascii",
        )
        subprocess.run(zig + ["ld.lld", "-e", "ap_pp_hook", "-T", str(ld_p), str(obj_p), "-o", str(elf_p)], check=True)
        with elf_p.open("rb") as f:
            ef = ELFFile(f)
            bsec = ef.get_section_by_name(".blob")
            assert bsec["sh_addr"] == UIPC_CAVE and bsec["sh_size"] <= UIPC_CAVE_MAX
            for s in ef.iter_sections():
                if s.name in (".got", ".got.plt", ".plt", ".data", ".bss", ".rela.dyn") and s["sh_size"] > 0:
                    raise RuntimeError(f"unexpected section {s.name} size {s['sh_size']}")
            want = (
                "ap_pp_hook", "ap_cl_hook", "ap_iso_hook", "ap_dro_hook",
                "ap_lut_param_4157_hook", "ap_display_lut_4154_hook", "ap_bulk4063_hook",
            )
            symtab = ef.get_section_by_name(".symtab")
            syms = {s.name: s["st_value"] for s in symtab.iter_symbols() if s.name in want}
            assert set(syms) == set(want)
            return bsec.data(), syms


def build_sites(raw: bytes) -> tuple[list[dict], dict]:
    assert hashlib.sha256(raw).hexdigest() == R5_SHA
    uipc_blob, syms = compile_uipc_blob()
    elf = ELFFile(io.BytesIO(raw))

    # Verify .rela.dyn ABS64 tail in STUB_CAVE..UIPC_CAVE+len(uipc_blob) (entries are 24B-aligned from 0x16c0000)
    r_start = elf.get_section_by_name(".rela.dyn")["sh_offset"]
    assert (STUB_CAVE - r_start) % 24 == 0 and (UIPC_CAVE - r_start) % 24 == 0
    for va in range(STUB_CAVE, UIPC_CAVE + len(uipc_blob) + 24, 24):
        r_type = struct.unpack_from("<Q", raw, va + 8)[0] & 0xFFFFFFFF
        assert r_type == 257, f"unexpected reloc at {va:#x}: {r_type}"

    sites: list[dict] = []

    def add_chunks(va: int, new_bytes: bytes, note: str, exp_old: bytes | None = None) -> None:
        off0 = va2off(va)
        old = raw[off0:off0 + len(new_bytes)]
        if exp_old is not None:
            assert old == exp_old, (note, old.hex(), exp_old.hex())
        for i in range(0, len(new_bytes), 16):
            ch = new_bytes[i:i + 16]
            co = old[i:i + 16]
            sites.append({
                "off": hex(va + i), "len": len(ch), "kind": "site", "reloc": 0,
                "stock": co.hex(), "changed": ch.hex(),
                "note": f"{note} +{i:#x}" if len(new_bytes) > 16 else note,
            })

    def add_guard(va: int, length: int, note: str, exp_bytes: bytes | None = None) -> None:
        off0 = va2off(va)
        b = raw[off0:off0 + length]
        if exp_bytes is not None:
            assert b == exp_bytes, (note, b.hex(), exp_bytes.hex())
        sites.append({
            "off": hex(va), "len": length, "kind": "guard", "reloc": 0,
            "stock": b.hex(), "changed": b.hex(), "note": note,
        })

    # 1. Guards around caves
    add_guard(STUB_CAVE - 16, 16, "guard before stub cave")
    add_guard(UIPC_CAVE + ((len(uipc_blob) + 15) & ~15), 16, "guard after uipc cave")

    # 2. HAITA predicate stubs in STUB_CAVE (36 B)
    cur = STUB_CAVE
    stub_vas = {}
    for limit in (2, 3, 19):
        b_stub = encode_avail_stub(limit)
        add_chunks(cur, b_stub, f"avail_lt_{limit} stub")
        stub_vas[limit] = cur
        cur += len(b_stub)
    assert cur == STUB_CAVE + 36

    # 3. a7rv_ap_lut_uipc blob at UIPC_CAVE
    add_chunks(UIPC_CAVE, uipc_blob, "a7rv_ap_lut_uipc")

    # 4. Storage redirect to RAM disk tmpfs (/tmp_wbshd/l and /tmp_wbshd/l/AAA),
    # preserving UX_LAYER_AAA_VA ("AAA\0" for 0x182A984 ux::core::ID::genID) and updating AAA snprintf callers.
    assert len(RAM_AAA_PREFIX) == UX_LAYER_AAA_VA - STR_LUT_AAA_VA == 14
    assert RAM_LUT_AAA_STR_VA + 17 == STR_LUT_DIR_VA
    add_chunks(STR_LUT_AAA_VA, RAM_AAA_PREFIX, "STR_LUT_AAA -> right-aligned /tmp_wbshd/l/ (preserve AAA)", b"/usr/data/lut/")
    add_guard(UX_LAYER_AAA_VA, 4, "UX_LAYER_AAA_VA ('AAA\\0' untouched for 0x182A984)", b"AAA\x00")
    add_chunks(STR_LUT_DIR_VA, RAM_DIR_BYTES, "STR_LUT_DIR -> /tmp_wbshd/l", b"/usr/data/lut\x00")
    for sname, sva, old_w, new_w in STR_LUT_AAA_ADD_SITES:
        add_chunks(sva, struct.pack("<I", new_w), sname, struct.pack("<I", old_w))
    add_chunks(MOUNT_LUT_VA, encode_mount_lut(), "mount_lut -> mkdir tmpfs /tmp_wbshd/l")
    add_chunks(UMOUNT_LUT_VA, struct.pack("<2I", 0x52800000, 0xD65F03C0), "umount_lut -> return 0")

    # 5. PP_TABLE[12..15] & SetDisplayLut cmp w0, #0xb -> cmp w0, #0xf
    add_chunks(PP_TABLE_VA + 12, b"\x01\x01\x01\x01", "PP_TABLE[12..15] enable", b"\x00\x00\x00\x00")
    add_chunks(SET_DISPLAY_LUT_VA, bytes.fromhex("1f3c0071"), "SetDisplayLut cmp w0, #0xf", bytes.fromhex("1f2c0071"))

    # 6. Enable col-16 menu descriptors, option rows & Custom Key col 16 (Display LUT Switch 0x59C Movie+PB, Select LUT 0x1F5 Movie; Still=0);
    # guard PictureProfile[12..15]
    for name, va in MENU_COL16_SITES:
        add_chunks(va, b"\x01\x00", f"menu col16 enable {name}", b"\x00\x00")
    for gname, base_va, indices in MENU_OPT_COL16_SITES:
        for idx in indices:
            va = base_va + idx * 0x80 + 0x64
            add_chunks(va, b"\x01\x00", f"opt col16 enable {gname}[{idx}]", b"\x00\x00")
    for name, item_va, col16_va, exp_mid, flags in CUSTOM_KEY_COL16_PATCHES:
        assert col16_va == item_va + 4 + 16 * 14 and len(flags) == 14 and flags[:6] == b"\x00" * 6
        assert struct.unpack_from("<I", raw, va2off(item_va))[0] == exp_mid
        assert raw[va2off(item_va + 4):va2off(item_va + 18)] == flags
        add_chunks(col16_va, flags, f"custom key col16 {name}", b"\x00" * 14)
    pp_name, pp_base, pp_idx = PP_OPT_COL16_GUARD
    for idx in pp_idx:
        add_guard(pp_base + idx * 0x80 + 0x64, 2, f"opt col16 guard {pp_name}[{idx}]", b"\x01\x00")

    # 7. HAITA relocs (seg1 RW, 8B pointer relocated by pb_lo)
    target_by_va = {HAITA_TBL_VA + pid * 24: (pid, name, lim) for pid, name, lim in HAITA_PRMID_LIMITS}
    pid8075_va = HAITA_TBL_VA + 8075 * 24
    rela = elf.get_section_by_name(".rela.dyn")
    matched = set()
    saw_8075 = False
    for rel in rela.iter_relocations():
        r_off = rel["r_offset"]
        if r_off == pid8075_va:
            assert rel["r_info_type"] == 1027 and rel["r_addend"] == FN_ALWAYS_AVAIL
            sites.append({
                "off": hex(r_off), "len": 8, "kind": "guard", "reloc": 1,
                "stock": struct.pack("<Q", FN_ALWAYS_AVAIL).hex(),
                "changed": struct.pack("<Q", FN_ALWAYS_AVAIL).hex(),
                "note": "HAITA prmid 8075 (base_iso always_avail guard)",
            })
            saw_8075 = True
        elif r_off in target_by_va:
            pid, name, lim = target_by_va[r_off]
            assert rel["r_info_type"] == 1027 and rel["r_addend"] == FN_UNAVAIL
            sites.append({
                "off": hex(r_off), "len": 8, "kind": "site", "reloc": 1,
                "stock": struct.pack("<Q", FN_UNAVAIL).hex(),
                "changed": struct.pack("<Q", stub_vas[lim]).hex(),
                "note": f"HAITA prmid {pid} ({name}) < {lim}",
            })
            matched.add(r_off)
    assert saw_8075 and len(matched) == len(target_by_va)

    # 8. UIPC / S-Log3 ISP BL hooks WRITTEN LAST (restored FIRST on putback)
    for hname, cva, exp_hex, dst_va in (
        ("PP4056",            PP_TRACE_CALL_VA,        "bece0494", syms["ap_pp_hook"]),
        ("CL402F",            CL_TRACE_CALL_VA,        "e0cb0494", syms["ap_cl_hook"]),
        ("ISO4029",           ISO_TRACE_CALL_VA,       "51c70494", syms["ap_iso_hook"]),
        ("DRO4010",           DRO_TRACE_CALL_VA,       "b0c10494", syms["ap_dro_hook"]),
        ("SetLutParam4157",   LUT_PARAM_4157_TRACE_VA, "94e60494", syms["ap_lut_param_4157_hook"]),
        ("SetDisplayLut4154", DISP_LUT_4154_TRACE_VA,  "72e60494", syms["ap_display_lut_4154_hook"]),
        ("Bulk4063",          BULK4063_TRACE_VA,       "02e80494", syms["ap_bulk4063_hook"]),
    ):
        add_chunks(cva, struct.pack("<I", encode_bl(cva, dst_va)), f"hook {hname}", bytes.fromhex(exp_hex))

    info = {
        "stub_cave": hex(STUB_CAVE),
        "uipc_cave": hex(UIPC_CAVE),
        "uipc_size": len(uipc_blob),
        "uipc_end": hex(UIPC_CAVE + len(uipc_blob)),
        "syms": {k: hex(v) for k, v in syms.items()},
        "stub_vas": {str(k): hex(v) for k, v in stub_vas.items()},
    }
    return sites, info


def write_outputs(sites: list[dict], info: dict) -> None:
    def c_bytes(hx: str) -> str:
        bs = bytes.fromhex(hx) + bytes(16 - len(hx) // 2)
        return ", ".join(f"0x{b:02x}" for b in bs)

    lines = [
        f"/* Auto-generated by gen_user3dlut_ap_a7rv.py for {NAME} (A7R V 4.00). */",
        f'#define PB_DESIGN "{NAME}"',
        '#define PB_LIB    "appFw.so"',
        f"#define PB_RX_END {RX_END:#010x}u",
        f"#define PB_N_S0   {len(sites)}u",
        "static const struct pb_site pb_s0[PB_N_S0] = {",
    ]
    for s in sites:
        k = 1 if s["kind"] == "site" else 0
        lines.append(
            f"    {{ {s['off']}u, {s['len']}u, {k}u, {s['reloc']}u, "
            f"{{ {c_bytes(s['stock'])} }}, {{ {c_bytes(s['changed'])} }} }}, /* {s['note']} */"
        )
    lines.append("};")
    (HERE / f"expected_pb_{NAME}.h").write_text("\n".join(lines) + "\n", encoding="ascii")

    design = {
        "name": NAME,
        "camera": "ILCE-7RM5",
        "firmware": "4.00",
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical hardware",
        "library": "appFw.so",
        "library_sha256": R5_SHA,
        "ram_lut_dir": "/tmp_wbshd/l",
        "ram_lut_aaa_dir": "/tmp_wbshd/l/AAA",
        "lut_isp_bss_va": hex(LUT_ISP_BSS_VA),
        "caves": info,
        "sites": sites,
    }
    (HERE / f"{NAME}.json").write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")


def compile_libs() -> None:
    base_flags = [
        sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu",
        "-std=gnu11", "-Oz", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-fno-unwind-tables",
        "-Wl,-soname,libJit.so", "-Wl,--no-undefined", "-Wl,-z,now",
        "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    for lvl, step in ((36, "UA36"), (37, "UA37"), (38, "UA38")):
        out_so = HELPER_R5 / f"libJit_a7r5_{step}.so"
        subprocess.run(
            base_flags + [
                f"-DLEVEL={lvl}",
                f'-DPB_H="expected_pb_{NAME}.h"',
                "-I", str(HERE),
                str(HERE / "a7rv_user3dlut_ap.c"),
                "-o", str(out_so),
            ],
            check=True,
        )
        sz = out_so.stat().st_size
        assert sz <= 65520, f"{out_so.name} too large: {sz}"
        sha = hashlib.sha256(out_so.read_bytes()).hexdigest()
        print(f"{step} {sha} {sz:6d} {out_so.name}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--appfw", type=Path, default=None)
    ap.add_argument("--compile", action="store_true")
    args = ap.parse_args()
    appfw = args.appfw or (Path(os.environ["A7RV_APPFW"]) if os.environ.get("A7RV_APPFW") else None)
    if not appfw or not appfw.is_file():
        raise SystemExit("Pass --appfw <path/to/appFw.so> or set A7RV_APPFW")
    raw = appfw.read_bytes()
    sites, info = build_sites(raw)
    write_outputs(sites, info)
    print(f"user3dlut_ap_a7rv: {len(sites)} entries, uipc={info['uipc_size']} B ({info['uipc_cave']}..{info['uipc_end']})")
    if args.compile:
        compile_libs()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
