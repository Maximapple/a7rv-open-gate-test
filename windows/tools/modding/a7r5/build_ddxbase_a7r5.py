# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Build and emulate ddxbase_a7r5_v1 (A7R V 4.00 open-gate BASE defect-map redirect).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.

Two-step atomic RAM-only patch in cpapp-b.bin (load base 0x108000):
  D16 / libJit_a7r5_ddx16.so   step 1 apply: Thumb-2 cave at 0xbeff40 (< 0xbf0000 .rodata)
  D17 / libJit_a7r5_ddx17.so   step 2 putback: zero cave words back to stock
  E16 / libJit_a7r5_ddxc16.so  step 2 apply: single 4B commit word at 0x89d30c (b.w 0xbeff40)
  E17 / libJit_a7r5_ddxc17.so  step 1 putback: restore 0x89d30c FIRST

Usage:
  python -B windows/tools/modding/a7r5/build_ddxbase_a7r5.py [--cpapp PATH] [--sencore PATH]
"""
import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parents[4]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER = CT6 / "helper"
HELPER_A7R5 = CT6 / "helper_a7r5"
DESIGN_OUT = ROOT / "windows/tools/modding/designs/ddxbase_a7r5_v1.json"

BASE = 0x108000
RODATA_START = 0xBF0000
CP_SHA256 = "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8"

LIVE = 0x89D30C          # 4B aligned: mov r3, r5 (2B) + hi16 of bl 0x89c886 (2B)
RESUME = 0x89D312        # add sp, #0x3c; pop.w {r8, sb, sl, fp}; pop {r4, r5, r6, r7, pc}
CAVE = 0xBEFF40          # inside dead-zero .text tail 0xbef168..0xbf0000 (strictly < 0xbf0000)
CAVE_MAX = 0xC0          # 192 bytes max (0xbeff40..0xbf0000)

FN_LOOKUP_DESC = 0x89D442
FN_LOAD_DDX = 0x89C886
STOCK_MAX_RECT_H = 2692  # 0x0a84; stock 4K window is 2672 (<= 2692), open-gate is 3168 / 3188


def resolve_fw():
    cp_cands = []
    sen_cands = []
    if os.environ.get("A7RV_CPAPP_B"):
        cp_cands.append(Path(os.environ["A7RV_CPAPP_B"]))
    if os.environ.get("A7RV_LIBSENCORE"):
        sen_cands.append(Path(os.environ["A7RV_LIBSENCORE"]))
    fw_dev = Path.home() / ".paradev/a7rvfw/out/firmware.tar_unpacked/0700_part_image/dev"
    cp_cands.extend([
        fw_dev / "nflasha8_unpacked/cpapp-b.bin",
        fw_dev / "nflasha8/cpapp-b.bin",
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha8/cpapp-b.bin",
    ])
    sen_cands.extend([
        fw_dev / "nflasha15_unpacked/lib/libsencore.so",
        fw_dev / "nflasha15/lib/libsencore.so",
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha15/lib/libsencore.so",
    ])
    cp_path = next((p for p in cp_cands if p.is_file()), None)
    sen_path = next((p for p in sen_cands if p.is_file()), None)
    if cp_path is None:
        raise SystemExit("A7R V 4.00 cpapp-b.bin not found (set A7RV_CPAPP_B)")
    if sen_path is None:
        raise SystemExit("A7R V 4.00 libsencore.so not found (set A7RV_LIBSENCORE)")
    cp = cp_path.read_bytes()
    sha = hashlib.sha256(cp).hexdigest()
    if sha != CP_SHA256:
        raise SystemExit(f"cpapp-b.bin sha256 mismatch: {sha} != {CP_SHA256}")
    return cp, cp_path, sen_path


def enc_thumb_bw(src: int, dst: int, link: bool = False) -> bytes:
    """Encode a 32-bit Thumb-2 B.W (link=False) or BL (link=True) from src to dst."""
    off = dst - (src + 4)
    assert -(1 << 24) <= off < (1 << 24) and (off & 1) == 0, f"out of range: {src:#x} -> {dst:#x}"
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = (0xD000 if link else 0x9000) | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def assemble_cave() -> bytes:
    """Assemble the Thumb-2 cave at CAVE using zig cc and patch exact PC-relative BL/B.W targets."""
    asm_src = f"""
    .syntax unified
    .thumb
    .text
    .global _start
_start:
    mov     r3, r5
    ldr     ip, [r6, #0]
    bic     ip, ip, #0x2000
    cmp     ip, #0x0880
    beq     .Lcheck
    cmp     ip, #0x08c0
    bne     .Lfast

.Lcheck:
    ldr     ip, [r2, #0]
    movw    lr, #0xffff
    cmp     ip, lr
    beq     .Lfast
    ldrb    ip, [r2, #0x14]
    tst     ip, #2
    bne     .Lfast
    ldrh    ip, [r3, #0]
    movw    lr, #{STOCK_MAX_RECT_H:#x}
    cmp     ip, lr
    bls     .Lfast
    ldrh    lr, [r2, #0x1c]
    cmp     ip, lr
    beq     .Lfast

    push    {{r0, r1, r2, r3}}
    sub     sp, #0x28
    movs    r0, #0
    movs    r1, #0
    strd    r0, r1, [sp, #0x00]
    strd    r0, r1, [sp, #0x08]
    strd    r0, r1, [sp, #0x10]
    strd    r0, r1, [sp, #0x18]
    mov.w   r0, #0x8000
    str     r0, [sp, #0x20]
    ldrb    r0, [r6, #4]
    and     r0, r0, #0x60
    orr     r0, r0, #0x10
    strb    r0, [sp, #0x24]

    mov     r0, sp
    add     r1, sp, #0x20
    mov     r2, sb
.global _p_bl_lookup
_p_bl_lookup:
    nop.w

    ldrb    ip, [sp, #0x14]
    add     lr, sp, #0x28
    ldm     lr, {{r0, r1, r2, r3}}
    tst     ip, #2
    it      ne
    movne   r2, sp
.global _p_bl_load_base
_p_bl_load_base:
    nop.w
    add     sp, #0x38
.global _p_bw_resume_base
_p_bw_resume_base:
    nop.w

.Lfast:
.global _p_bl_load_fast
_p_bl_load_fast:
    nop.w
.global _p_bw_resume_fast
_p_bw_resume_fast:
    nop.w
    .balign 4
"""
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        s_file = tdp / "cave.s"
        o_file = tdp / "cave.o"
        s_file.write_text(asm_src, encoding="ascii")
        subprocess.run(
            [sys.executable, "-m", "ziglang", "cc", "-target", "thumb-freestanding-eabi",
             "-mcpu=cortex_a9", "-c", str(s_file), "-o", str(o_file)],
            check=True, capture_output=True,
        )
        with open(o_file, "rb") as f:
            ef = ELFFile(f)
            text = bytearray(ef.get_section_by_name(".text").data())
            symtab = ef.get_section_by_name(".symtab")
            syms = {s.name: (s["st_value"] & ~1) for s in symtab.iter_symbols()}

    patches = [
        ("_p_bl_lookup", FN_LOOKUP_DESC, True),
        ("_p_bl_load_base", FN_LOAD_DDX, True),
        ("_p_bw_resume_base", RESUME, False),
        ("_p_bl_load_fast", FN_LOAD_DDX, True),
        ("_p_bw_resume_fast", RESUME, False),
    ]
    for name, target, is_bl in patches:
        off = syms[name]
        assert text[off:off + 4] == b"\xaf\xf3\x00\x80", f"unexpected nop.w at {name}: {text[off:off + 4].hex()}"
        text[off:off + 4] = enc_thumb_bw(CAVE + off, target, link=is_bl)

    while len(text) % 4:
        text.extend(b"\x00\xbf")
    assert len(text) <= CAVE_MAX, f"cave too large: {len(text)} > {CAVE_MAX}"
    assert CAVE + len(text) <= RODATA_START, f"cave crosses .rodata {RODATA_START:#x}"
    return bytes(text)


def hx(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def generate(cp: bytes):
    cave_bytes = assemble_cave()
    commit_word = enc_thumb_bw(LIVE, CAVE, link=False)
    live_stock = cp[LIVE - BASE:LIVE - BASE + 4]
    assert live_stock == bytes.fromhex("2b46fff7"), f"unexpected stock bytes at {LIVE:#x}: {live_stock.hex()}"
    assert cp[LIVE + 4 - BASE:LIVE + 6 - BASE] == bytes.fromhex("bafa"), "unexpected lo16 of bl 0x89c886"

    # Verify cave region and bracketing zero guards are strictly < 0xbf0000 and all-zero
    g_cave = [CAVE - 16, CAVE + len(cave_bytes)]
    assert g_cave[1] + 16 <= RODATA_START
    assert not any(cp[CAVE - BASE:CAVE - BASE + len(cave_bytes)])
    assert all(not any(cp[g - BASE:g - BASE + 16]) for g in g_cave)

    g_main = [0x89D2FC, 0x89D310]
    for g in g_main:
        assert not (g < LIVE + 4 and LIVE < g + 16)

    cave_words = [(CAVE + i, cave_bytes[i:i + 4], f"cave word {i // 4}") for i in range(0, len(cave_bytes), 4)]
    main_words = [(LIVE, live_stock, commit_word, "COMMIT: mov r3,r5 + bl.hi -> b.w 0xbeff40")]

    def write_words_h(fname: Path, design_name: str, rows, guards, note: str):
        lines = [
            f"/* Generated by build_ddxbase_a7r5.py from cpapp-b.bin sha256 {CP_SHA256[:16]}. {note} */",
            f'#define WORDS_DESIGN "{design_name}"',
            "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
            "static const struct ram_word ram_words[] = {",
        ]
        for a, s, c, why in rows:
            lines.append(f"    {{ 0x{a:x}, {{ {hx(s)} }}, {{ {hx(c)} }} }},   /* {why} */")
        lines += [
            "};",
            "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
            "static const struct ram_guard ram_guards[] = {",
        ]
        for g in guards:
            lines.append(f"    {{ 0x{g:x}, 16, {{ {hx(cp[g - BASE:g - BASE + 16])} }} }},")
        lines.append("};")
        fname.write_text("\n".join(lines) + "\n", encoding="ascii")

    cave_rows = [(a, bytes(4), w, why) for a, w, why in cave_words]
    write_words_h(HELPER / "expected_words_ddxbase_cave_a7r5_v1.h", "ddxbase_cave_a7r5_v1", cave_rows, g_cave,
                  "Step 1 (D16/D17): Thumb-2 dead-zero .text tail cave.")
    write_words_h(HELPER / "expected_words_ddxbase_main_a7r5_v1.h", "ddxbase_main_a7r5_v1", main_words, g_main,
                  "Step 2 (E16/E17): single atomic commit word.")

    # Verify cave disassembly via Capstone
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    dis = list(md.disasm(cave_bytes, CAVE))
    assert dis[0].mnemonic == "mov" and dis[0].op_str == "r3, r5"
    assert sum(len(i.bytes) for i in dis) == len(cave_bytes)

    design = {
        "design": "ddxbase_a7r5_v1",
        "build": "a7r5_400",
        "camera": "A7R V (ILCE-7RM5), firmware 4.00",
        "kind": "ram_words_2step",
        "title": "Open-gate BASE defect-map redirect (0x8000 full-sensor DDX table for open-gate 0x880/0x8c0)",
        "artifact_sha256": CP_SHA256,
        "generated_by": "windows/tools/modding/a7r5/build_ddxbase_a7r5.py",
        "status": "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE",
        "cave_range": [hex(CAVE), hex(CAVE + len(cave_bytes))],
        "rodata_start": hex(RODATA_START),
        "live_commit_site": hex(LIVE),
        "resume_site": hex(RESUME),
        "fn_lookup_desc": hex(FN_LOOKUP_DESC),
        "fn_load_ddx": hex(FN_LOAD_DDX),
        "cave_sites": [{"ram_address": hex(a), "old": "00000000", "new": w.hex(), "what": why} for a, w, why in cave_words],
        "cave_guards": [{"ram_address": hex(g), "bytes": cp[g - BASE:g - BASE + 16].hex()} for g in g_cave],
        "commit_sites": [{"ram_address": hex(LIVE), "old": live_stock.hex(), "new": commit_word.hex(), "what": main_words[0][3]}],
        "commit_guards": [{"ram_address": hex(g), "bytes": cp[g - BASE:g - BASE + 16].hex()} for g in g_main],
        "restore": "put back commit word E17 FIRST then cave D17 (ddxbase-putback), or cold boot (battery out for 10 seconds)",
    }
    DESIGN_OUT.write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")
    return cave_bytes, commit_word


def compile_libs(sen_path: Path):
    base_flags = [
        sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu",
        "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so",
        "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    specs = [
        ("ddx16", 16, "expected_words_ddxbase_cave_a7r5_v1.h"),
        ("ddx17", 17, "expected_words_ddxbase_cave_a7r5_v1.h"),
        ("ddxc16", 16, "expected_words_ddxbase_main_a7r5_v1.h"),
        ("ddxc17", 17, "expected_words_ddxbase_main_a7r5_v1.h"),
    ]
    built = {}
    for suffix, lvl, hdr in specs:
        out = HELPER_A7R5 / f"libJit_a7r5_{suffix}.so"
        subprocess.run(
            base_flags + [f"-DLEVEL={lvl}", f'-DWORDS_H="{hdr}"', "-I", str(HELPER),
                          str(HELPER / "readcheck.c"), str(sen_path), "-o", str(out)],
            check=True, cwd=HELPER, capture_output=True,
        )
        built[suffix] = (out, hashlib.sha256(out.read_bytes()).hexdigest(), out.stat().st_size)
    return built


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cpapp")
    ap.add_argument("--sencore")
    args = ap.parse_args()
    if args.cpapp:
        os.environ["A7RV_CPAPP_B"] = args.cpapp
    if args.sencore:
        os.environ["A7RV_LIBSENCORE"] = args.sencore
    cp, _, sen_path = resolve_fw()
    cave_bytes, commit_word = generate(cp)
    built = compile_libs(sen_path)
    print(f"cave: {CAVE:#x}..{CAVE + len(cave_bytes):#x} ({len(cave_bytes)} B = {len(cave_bytes)//4} words, < {RODATA_START:#x})")
    print(f"commit @ {LIVE:#x}: {cp[LIVE-BASE:LIVE-BASE+4].hex()} -> {commit_word.hex()}")
    for k, (p, sha, sz) in built.items():
        print(f"  {p.name:24s} {sz:6d} B  {sha}")


if __name__ == "__main__":
    main()
