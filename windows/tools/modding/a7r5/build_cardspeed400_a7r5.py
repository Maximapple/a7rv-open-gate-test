"""Build cardspeed400_a7r5_v1 design, C header, and libJit_a7r5_cs400_{36,37,38}.so for A7R V 4.00.

Tiered V30/V60 safe card-speed cap (<= 400 Mbps allowed on V30/V60 cards,
>= 500 Mbps profiles stay safely blocked by RateCheck::GetMediaTransferRateInh).
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_MODE_ARM, UC_PROT_EXEC, UC_PROT_READ, UC_PROT_WRITE, Uc
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_W0,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
CT6_DIR = REPO_ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_DIR = CT6_DIR / "helper"
HELPER_A7R5_DIR = CT6_DIR / "helper_a7r5"
DESIGN_PATH = REPO_ROOT / "windows/tools/modding/designs/cardspeed400_a7r5_v1.json"
HEADER_PATH = HELPER_DIR / "expected_pb_cardspeed400_a7r5_v1.h"

DEFAULT_LIBMPR = Path(
    "/Users/maxim/.paradev/a7rvfw/out/firmware.tar_unpacked/0700_part_image/dev/nflasha15_unpacked/lib/libmpr.so"
)
LIBMPR_SHA256 = "ba1aa289a142c2d0b41d0864a57a0d72a2c796de89c5caf215ebaf124143e9af"

DATA_DELTA = 0x10000
PAGE = 0x1000
DEBUG_LOG_VA = 0x105288
RATE_CHECK_FN_VA = 0x105D54

CODE_GUARD_RANGE = (0x105D34, 0x105FB0)
CODE_SITES = [
    (0x105F14, "00328052", "000f8052", "mov w0, #0x190 -> mov w0, #0x78 (rateClass 3: 400 -> 120 Mbps V30 threshold)"),
    (0x105F24, "e1179f1a", "21008052", "cset w1, eq -> mov w1, #1 (rateClass 3: accept V30 UHS-I as well as UHS-II)"),
]

DATA_GUARD_RANGES = [
    (0x30D8B8, 120, "RateCheck Normal_AVC_Intra_4K table (10 rows x 12 bytes)"),
    (0x30DBA0, 120, "RateCheck Normal_AVC_Intra_FHD table (10 rows x 12 bytes)"),
]
DATA_SITES = [
    (0x30D8F1, "04", "03", "Normal_AVC_Intra_4K 24p 240M (vq=15, dual=0): rateClass 4 -> 3"),
    (0x30D909, "04", "03", "Normal_AVC_Intra_4K 30p 300M (vq=16, dual=0): rateClass 4 -> 3"),
    (0x30D921, "04", "03", "Normal_AVC_Intra_4K 25p 250M (vq=20, dual=0): rateClass 4 -> 3"),
    (0x30DBA9, "04", "03", "Normal_AVC_Intra_FHD 60p 222M (vq=51, dual=0): rateClass 4 -> 3"),
    (0x30DBC1, "04", "03", "Normal_AVC_Intra_FHD 50p 185M (vq=50, dual=0): rateClass 4 -> 3"),
    (0x30DBD9, "04", "03", "Normal_AVC_Intra_FHD 24p  89M (vq=47, dual=0): rateClass 4 -> 3"),
    (0x30DBF1, "04", "03", "Normal_AVC_Intra_FHD 30p 111M (vq=49, dual=0): rateClass 4 -> 3"),
    (0x30DC09, "04", "03", "Normal_AVC_Intra_FHD 25p  93M (vq=48, dual=0): rateClass 4 -> 3"),
]


def load_libmpr_into_unicorn(raw: bytes, patched: bool = False):
    import io

    elf = ELFFile(io.BytesIO(raw))
    IMG = 0x10000000
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(UC_ARM64_REG_CPACR_EL1, mu.reg_read(UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    mu.mem_map(IMG, 0x500000)

    loads = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
    for s in loads:
        off, va, fsz = s["p_offset"], s["p_vaddr"], s["p_filesz"]
        mu.mem_write(IMG + va, raw[off : off + fsz])

    rela_dyn = elf.get_section_by_name(".rela.dyn")
    for r in rela_dyn.iter_relocations():
        if r["r_info_type"] == 1027:
            mu.mem_write(IMG + r["r_offset"], struct.pack("<Q", IMG + r["r_addend"]))

    symtab = list(elf.get_section_by_name(".dynsym").iter_symbols())
    rela_plt = elf.get_section_by_name(".rela.plt")
    plt_hooks = {}
    for r in rela_plt.iter_relocations():
        sym = symtab[r["r_info_sym"]]
        if sym["st_value"]:
            mu.mem_write(IMG + r["r_offset"], struct.pack("<Q", IMG + sym["st_value"]))
        else:
            plt_hooks[sym.name] = r["r_offset"]

    TRAMP = 0x18000000
    mu.mem_map(TRAMP, 0x10000, UC_PROT_READ | UC_PROT_EXEC)
    ret_insn = bytes.fromhex("c0035fd6")
    fsys_tramp = TRAMP + 0x1000
    memcpy_tramp = TRAMP + 0x2000
    mu.mem_write(fsys_tramp, ret_insn)
    mu.mem_write(memcpy_tramp, ret_insn)
    mu.mem_write(IMG + plt_hooks["Fsys_GetDriveInfo"], struct.pack("<Q", fsys_tramp))
    mu.mem_write(IMG + plt_hooks["memcpy"], struct.pack("<Q", memcpy_tramp))
    # Stub debug logger with mov w0, #0; ret
    mu.mem_write(IMG + DEBUG_LOG_VA, bytes.fromhex("00008052c0035fd6"))

    if patched:
        for va, _, new_hex, _ in CODE_SITES:
            mu.mem_write(IMG + va, bytes.fromhex(new_hex))
        for va, _, new_hex, _ in DATA_SITES:
            mu.mem_write(IMG + va, bytes.fromhex(new_hex))

    rodata = elf.get_section_by_name(".rodata")
    ro_lo = (rodata["sh_addr"] + PAGE - 1) & ~(PAGE - 1)
    ro_hi = (rodata["sh_addr"] + rodata["sh_size"] + PAGE - 1) & ~(PAGE - 1)
    mu.mem_protect(IMG, ro_lo, UC_PROT_READ | UC_PROT_EXEC)
    mu.mem_protect(IMG + ro_lo, ro_hi - ro_lo, UC_PROT_READ)
    rw_lo = loads[1]["p_vaddr"] & ~(PAGE - 1)
    mu.mem_protect(IMG + rw_lo, 0x500000 - rw_lo, UC_PROT_READ | UC_PROT_WRITE)

    mu.mem_map(0x20000000, 0x100000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(0x30000000, 0x1000, UC_PROT_READ | UC_PROT_EXEC)
    return mu, IMG, fsys_tramp, memcpy_tramp


def eval_rate_check(
    mu,
    IMG: int,
    fsys_tramp: int,
    memcpy_tramp: int,
    card_rate: int,
    card_type: int,
    capture_type: int,
    codec_type: int,
    vquality: int,
    frame_rate: int,
    dual_rec: int = 0,
    snq_fps: int = 6,
) -> tuple[int, int, int]:
    """Run RateCheck::GetMediaTransferRateInh in Unicorn for one card+profile tuple."""
    def hook_code(u, addr, size, _):
        if addr == fsys_tramp:
            buf = u.reg_read(UC_ARM64_REG_X1)
            u.mem_write(buf + 0x64, struct.pack("<I", card_rate))
            u.mem_write(buf + 0x68, struct.pack("<H", card_type))
            u.reg_write(UC_ARM64_REG_W0, 0)
        elif addr == memcpy_tramp:
            dst = u.reg_read(UC_ARM64_REG_X0)
            src = u.reg_read(UC_ARM64_REG_X1)
            n = u.reg_read(UC_ARM64_REG_X2)
            u.mem_write(dst, bytes(u.mem_read(src, n)))

    hk = mu.hook_add(UC_HOOK_CODE, hook_code)
    try:
        param = 0x20010000
        ok_ptr = 0x20020000
        inh_ptr = 0x20020010
        mu.mem_write(param, b"\x00" * 0x1D8)
        mu.mem_write(param + 0x3C, struct.pack("<I", capture_type))
        mu.mem_write(param + 0x178, struct.pack("<I", codec_type))
        mu.mem_write(param + 0x17C, struct.pack("<I", vquality))
        mu.mem_write(param + 0x180, struct.pack("<I", frame_rate))
        mu.mem_write(param + 0x198, struct.pack("<I", snq_fps))
        mu.mem_write(param + 0x1A6, struct.pack("<B", dual_rec))
        mu.mem_write(ok_ptr, b"\xff")
        mu.mem_write(inh_ptr, struct.pack("<I", 0))

        mu.reg_write(UC_ARM64_REG_SP, 0x20080000)
        mu.reg_write(UC_ARM64_REG_LR, 0x30000000)
        mu.reg_write(UC_ARM64_REG_X0, ord("A"))  # drive letter ('A' = slot 1)
        mu.reg_write(UC_ARM64_REG_X1, param)
        mu.reg_write(UC_ARM64_REG_X2, ok_ptr)
        mu.reg_write(UC_ARM64_REG_X3, inh_ptr)
        mu.emu_start(IMG + RATE_CHECK_FN_VA, 0x30000000)
        ret = mu.reg_read(UC_ARM64_REG_W0)
        ok = mu.mem_read(ok_ptr, 1)[0]
        inh = struct.unpack("<I", mu.mem_read(inh_ptr, 4))[0]
        return ret, ok, inh
    finally:
        mu.hook_del(hk)


def verify_unicorn_matrix(raw: bytes) -> list[dict]:
    CARDS = {
        "c10": (80, 3),
        "v30": (240, 3),
        "v60": (480, 4),
        "v90": (720, 4),
        "cfx": (1600, 4),
    }
    # (label, capture_type, codec_type, vquality, frame_rate, dual_rec, snq_fps, mbps, expected_by_card)
    TESTS = [
        # Allowed on V30/V60/V90/CFX after patch; V30/V60 previously blocked
        ("XAVC S-I 4K 24p 240M", 0, 9, 15, 1, 0, 6, 240, {"c10": (0x4000, 0x2000), "v30": (0x4000, 0), "v60": (0x4000, 0), "v90": (0, 0)}),
        ("XAVC S-I 4K 25p 250M", 0, 9, 20, 2, 0, 6, 250, {"c10": (0x4000, 0x2000), "v30": (0x4000, 0), "v60": (0x4000, 0), "v90": (0, 0)}),
        ("XAVC S-I 4K 30p 300M", 0, 9, 16, 3, 0, 6, 300, {"c10": (0x4000, 0x2000), "v30": (0x4000, 0), "v60": (0x4000, 0), "v90": (0, 0)}),
        ("XAVC S-I HD 24p  89M", 0, 10, 47, 1, 0, 6, 89, {"c10": (0x4000, 0x2000), "v30": (0x4000, 0), "v60": (0x4000, 0), "v90": (0, 0)}),
        ("XAVC S-I HD 25p  93M", 0, 10, 48, 2, 0, 6, 93, {"c10": (0x4000, 0x2000), "v30": (0x4000, 0), "v60": (0x4000, 0), "v90": (0, 0)}),
        ("XAVC S-I HD 30p 111M", 0, 10, 49, 3, 0, 6, 111, {"c10": (0x4000, 0x2000), "v30": (0x4000, 0), "v60": (0x4000, 0), "v90": (0, 0)}),
        ("XAVC S-I HD 50p 185M", 0, 10, 50, 5, 0, 6, 185, {"c10": (0x4000, 0x2000), "v30": (0x4000, 0), "v60": (0x4000, 0), "v90": (0, 0)}),
        ("XAVC S-I HD 60p 222M", 0, 10, 51, 7, 0, 6, 222, {"c10": (0x4000, 0x2000), "v30": (0x4000, 0), "v60": (0x4000, 0), "v90": (0, 0)}),
        # Already rateClass 3 in Sony tables -> unlocked on V30/V60 by rateClass 3 patch
        ("XAVC HS 8K 24p 400M", 0, 4, 39, 1, 0, 6, 400, {"c10": (0x2000, 0x2000), "v30": (0x2000, 0), "v60": (0, 0), "v90": (0, 0)}),
        ("XAVC HS 8K 25p 260M", 0, 4, 38, 2, 0, 6, 260, {"c10": (0x2000, 0x2000), "v30": (0x2000, 0), "v60": (0, 0), "v90": (0, 0)}),
        ("XAVC S 4K 60p 200M", 0, 0, 22, 7, 0, 6, 200, {"c10": (0x1000, 0x1000), "v30": (0, 0), "v60": (0, 0), "v90": (0, 0)}),
        ("XAVC HS 4K 120p 280M", 0, 5, 46, 9, 0, 6, 280, {"c10": (0x2000, 0x2000), "v30": (0x2000, 0), "v60": (0, 0), "v90": (0, 0)}),
        # > 400 Mbps and dual=1 MUST REMAIN BLOCKED on V30/V60
        ("XAVC HS 8K 24p 520M", 0, 4, 40, 1, 0, 6, 520, {"c10": (0x4000, 0x4000), "v30": (0x4000, 0x4000), "v60": (0x4000, 0x4000), "v90": (0, 0)}),
        ("XAVC S-I 4K 50p 500M", 0, 9, 19, 5, 0, 6, 500, {"c10": (0x4000, 0x4000), "v30": (0x4000, 0x4000), "v60": (0x4000, 0x4000), "v90": (0, 0)}),
        ("XAVC S-I 4K 60p 600M", 0, 9, 17, 7, 0, 6, 600, {"c10": (0x4000, 0x4000), "v30": (0x4000, 0x4000), "v60": (0x4000, 0x4000), "v90": (0, 0)}),
        ("Dual XAVC S-I 4K 24p 240M", 0, 9, 15, 1, 1, 6, 480, {"v30": (0x8000, 0x8000), "v60": (0x8000, 0x8000), "cfx": (0, 0)}),
        ("Dual XAVC S-I 4K 60p 600M", 0, 9, 17, 7, 1, 6, 1200, {"v30": (0x8000, 0x8000), "v60": (0x8000, 0x8000), "cfx": (0, 0)}),
        ("S&Q S-I 4K 24p@120fps (1200M)", 1, 9, 15, 1, 0, 120, 1200, {"v30": (0x8000, 0x8000), "v60": (0x8000, 0x8000), "v90": (0x8000, 0x8000), "cfx": (0, 0)}),
        ("S&Q S-I 4K 30p@120fps (1200M)", 1, 9, 16, 3, 0, 120, 1200, {"v30": (0x8000, 0x8000), "v60": (0x8000, 0x8000), "v90": (0x8000, 0x8000), "cfx": (0, 0)}),
    ]

    mu_stk, img_s, fs_s, mc_s = load_libmpr_into_unicorn(raw, patched=False)
    mu_pat, img_p, fs_p, mc_p = load_libmpr_into_unicorn(raw, patched=True)
    results = []
    for label, cap, codec, vq, fr, dual, snq, mbps, exp in TESTS:
        for card, (exp_s, exp_p) in exp.items():
            rate, ctype = CARDS[card]
            rs, os_, is_ = eval_rate_check(mu_stk, img_s, fs_s, mc_s, rate, ctype, cap, codec, vq, fr, dual, snq)
            rp, op, ip = eval_rate_check(mu_pat, img_p, fs_p, mc_p, rate, ctype, cap, codec, vq, fr, dual, snq)
            assert rs == 0 and rp == 0, f"GetMediaTransferRateInh error on {label} {card}: {rs} {rp}"
            assert is_ == exp_s, f"{label} {card} stock inh=0x{is_:x}, expected 0x{exp_s:x}"
            assert ip == exp_p, f"{label} {card} patched inh=0x{ip:x}, expected 0x{exp_p:x}"
            results.append({"mode": label, "card": card, "mbps": mbps, "stock_inh": f"0x{is_:x}", "patched_inh": f"0x{ip:x}", "stock_ok": os_, "patched_ok": op})
    return results


def _split_entries(raw: bytes, start_va: int, end_va: int, site_map: dict[int, tuple[bytes, bytes]], va_to_foff):
    """Split [start_va, end_va) into non-overlapping <=16B guards (kind=0) and byte sites (kind=1)."""
    entries = []
    pos = start_va
    while pos < end_va:
        if pos in site_map:
            old_b, new_b = site_map[pos]
            n = len(old_b)
            assert len(new_b) == n and n <= 16
            foff = va_to_foff(pos)
            assert raw[foff : foff + n] == old_b, f"site mismatch at 0x{pos:x}"
            entries.append((pos, n, 1, old_b, new_b, foff))
            pos += n
            continue
        next_site = min([a for a in site_map if a >= pos] + [end_va])
        run = min(16, next_site - pos)
        foff = va_to_foff(pos)
        b = raw[foff : foff + run]
        entries.append((pos, run, 0, b, b"\x00" * run, foff))
        pos += run
    return entries


def _fmt_bytes16(b: bytes) -> str:
    padded = b + b"\x00" * (16 - len(b))
    return "{ " + ", ".join(f"0x{x:02x}" for x in padded) + " }"


def build_artifacts(libmpr_path: Path = DEFAULT_LIBMPR, skip_unicorn: bool = False) -> dict:
    raw = libmpr_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    assert sha == LIBMPR_SHA256, f"unexpected libmpr.so sha256: {sha}"

    # Verify all code and data sites in raw binary
    for va, old_hex, new_hex, _ in CODE_SITES:
        ob = bytes.fromhex(old_hex)
        nb = bytes.fromhex(new_hex)
        assert raw[va : va + len(ob)] == ob, f"code site 0x{va:x} mismatch"
        assert len(ob) == len(nb)
    for va, old_hex, new_hex, _ in DATA_SITES:
        ob = bytes.fromhex(old_hex)
        nb = bytes.fromhex(new_hex)
        fo = va - DATA_DELTA
        assert raw[fo : fo + len(ob)] == ob, f"data site 0x{va:x} mismatch"
        assert len(ob) == len(nb)

    if not skip_unicorn:
        emu_results = verify_unicorn_matrix(raw)
    else:
        emu_results = []

    code_site_map = {va: (bytes.fromhex(oh), bytes.fromhex(nh)) for va, oh, nh, _ in CODE_SITES}
    data_site_map = {va: (bytes.fromhex(oh), bytes.fromhex(nh)) for va, oh, nh, _ in DATA_SITES}

    pb_s0 = _split_entries(raw, 0x0, 0x10, {}, lambda v: v)
    pb_s0 += _split_entries(raw, CODE_GUARD_RANGE[0], CODE_GUARD_RANGE[1], code_site_map, lambda v: v)
    pb_ds = []
    for base_va, nbytes, _ in DATA_GUARD_RANGES:
        pb_ds += _split_entries(raw, base_va, base_va + nbytes, data_site_map, lambda v: v - DATA_DELTA)

    design = {
        "name": "cardspeed400_a7r5_v1",
        "title": "Tiered safe V30/V60 card-speed cap (<= 400 Mbps allowed on slower cards; >= 500M remain blocked by RateCheck::GetMediaTransferRateInh)",
        "target_file": "libmpr.so",
        "lib_sha256": LIBMPR_SHA256,
        "notes": [
            "Derived from A7R V 4.00 libmpr.so RateCheck::GetMediaTransferRateInh (0x105d54) and GetVideoBitrate (0x2c760c).",
            "8K XAVC HS 260M (vq=38) and 400M (vq=39) are already rateClass 3 in Normal_HEVC_Long_8K, while 520M (vq=40) stays rateClass 4 (> 400 Mbps).",
            "All 10 byte sites are in PT_LOAD[0] (code) and PT_LOAD[1] (RW data tables); offline-emulated only - not yet run on physical hardware.",
        ],
        "code_sites": [
            {"va": f"0x{va:x}", "old": oh, "new": nh, "desc": desc} for va, oh, nh, desc in CODE_SITES
        ],
        "data_sites": [
            {"va": f"0x{va:x}", "foff": f"0x{va - DATA_DELTA:x}", "old": oh, "new": nh, "desc": desc}
            for va, oh, nh, desc in DATA_SITES
        ],
        "pb_counts": {"s0": len(pb_s0), "ds": len(pb_ds)},
    }
    design_text = json.dumps(design, indent=2) + "\n"
    build_id = hashlib.md5(
        ("cardspeed400_a7r5_v1:" + LIBMPR_SHA256 + ":" + repr(CODE_SITES) + repr(DATA_SITES)).encode()
    ).hexdigest()
    design["build_id"] = build_id
    design_text = json.dumps(design, indent=2) + "\n"
    DESIGN_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DESIGN_PATH.open("w", encoding="utf-8", newline="\n") as f:
        f.write(design_text)

    lines = [
        "/* Generated by build_cardspeed400_a7r5.py from libmpr.so (A7R V 4.00). Do not edit. */",
        "/* libmpr.so ba1aa289a142c2d0... kind 1: a site of the design; kind 0: a guard. */",
        '#define PB_DESIGN "cardspeed400_a7r5_v1"',
        '#define PB_LIB "libmpr.so"',
        f'#define PB_BUILD "{build_id}"',
        "#define PB_MAX 64",
        f"#define PB_N_S0 {len(pb_s0)}",
        f"#define PB_N_DS {len(pb_ds)}",
        "#define PB_N_PTR 0",
        "#define PB_N_TREE 0",
        f"static const struct pb_site pb_s0[{len(pb_s0)}] = {{",
    ]
    for va, n, kind, ob, nb, _ in pb_s0:
        lines.append(
            f"    {{ 0x{va:x}, {n}, {kind}, {_fmt_bytes16(ob)}, {_fmt_bytes16(nb if kind else b'')} }},"
        )
    lines.append("};")
    lines.append(f"static const struct pb_site pb_ds[{len(pb_ds)}] = {{")
    for va, n, kind, ob, nb, _ in pb_ds:
        lines.append(
            f"    {{ 0x{va:x}, {n}, {kind}, {_fmt_bytes16(ob)}, {_fmt_bytes16(nb if kind else b'')} }},"
        )
    lines.append("};")
    lines.append(f"static const volatile u32 pb_ds_foff[{len(pb_ds)}] = {{")
    for _, _, _, _, _, foff in pb_ds:
        lines.append(f"    0x{foff:x}U,")
    lines.append("};")
    lines += [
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
        "",
    ]
    with HEADER_PATH.open("w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))

    # Compile libJit_a7r5_cs400_{36,37,38}.so using the exact flags of build_a7r5_write.sh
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
    pins = {}
    for lvl in (36, 37, 38):
        out = HELPER_A7R5_DIR / f"libJit_a7r5_cs400_{lvl}.so"
        subprocess.run(
            cc + [f"-DLEVEL={lvl}", f'-DPB_H="{HEADER_PATH.name}"', "readcheck.c", "-o", str(out)],
            cwd=str(HELPER_DIR),
            check=True,
        )
        b = out.read_bytes()
        pins[f"c{lvl}"] = {"file": out.name, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b)}

    return {
        "build_id": build_id,
        "pb_s0": len(pb_s0),
        "pb_ds": len(pb_ds),
        "emu_cases": len(emu_results),
        "pins": pins,
    }


if __name__ == "__main__":
    p = Path(os.environ.get("A7RV_LIBMPR", str(DEFAULT_LIBMPR)))
    res = build_artifacts(p)
    print(json.dumps(res, indent=2))
