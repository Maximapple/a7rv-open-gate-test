"""Build ibisroll_a7r5_v1 design, C header, and libJit_a7r5_ibis{16,17}.so for A7R V 4.00.

4-Axis Anamorphic IBIS Roll Lock: disables Roll axis compensation while
preserving Pitch/Yaw and X/Y stabilization in cpapp-b.bin.

OFFLINE-EMULATED ONLY - NOT YET RUN ON PHYSICAL HARDWARE.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_EXEC, UC_PROT_READ, UC_PROT_WRITE, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_SP,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
CT6_DIR = REPO_ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_DIR = CT6_DIR / "helper"
HELPER_A7R5_DIR = CT6_DIR / "helper_a7r5"
DESIGN_PATH = REPO_ROOT / "windows/tools/modding/designs/ibisroll_a7r5_v1.json"
HEADER_PATH = HELPER_DIR / "expected_words_ibisroll_a7r5_v1.h"

DEFAULT_CPAPP_B = (
    Path(os.environ["A7RV_FW_DEV"]) / "nflasha8_unpacked/cpapp-b.bin"
    if os.environ.get("A7RV_FW_DEV")
    else REPO_ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha8/cpapp-b.bin"
)
DEFAULT_LIBSENCORE = (
    Path(os.environ["A7RV_FW_DEV"]) / "nflasha15_unpacked/lib/libsencore.so"
    if os.environ.get("A7RV_FW_DEV")
    else REPO_ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha15/lib/libsencore.so"
)
CPAPP_B_SHA256 = "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8"

BASE = 0x108000
RODATA_SPLIT = 0xBF0000

SITES_SPEC = [
    (
        0x00A8C08C,
        "00285ed0",
        "002800bf",
        "0x00a8c08c: cmp r0,#0; beq #0xa8c14e (5ed0) -> nop (00bf); force Roll IBIS filter to run reset block",
    ),
    (
        0x00A8CB7C,
        "12880280",
        "00220280",
        "0x00a8cb7c: ldrh r2,[r2]; strh r2,[r0] -> movs r2,#0; strh r2,[r0] in get_roll_xy (0x01985632)",
    ),
    (
        0x00A8CB88,
        "00880880",
        "00200880",
        "0x00a8cb88: ldrh r0,[r0]; strh r0,[r1] -> movs r0,#0; strh r0,[r1] in get_roll_xy (0x01985634)",
    ),
    (
        0x00A8CB94,
        "9810b0f9",
        "98104ff0",
        "0x00a8cb96: ldrsh.w r0,[r0] (b0f90000) -> mov.w r0,#0 (4ff00000) in get_roll_angle_1 (aligned word at 0x00a8cb94)",
    ),
    (
        0x00A8CBA4,
        "b0f90000",
        "4ff00000",
        "0x00a8cba4: ldrsh.w r0,[r0] (b0f90000) -> mov.w r0,#0 (4ff00000) in get_roll_angle_2 (0x01985636)",
    ),
]

GUARDS_SPEC = [
    (0x00A8C07A, 16, "16-byte prologue guard before 0x00a8c08c (0x00a8c07a..0x00a8c08a)"),
    (0x00A8C090, 16, "16-byte reset-block guard after 0x00a8c08c (zeroes 0x01985632 and 0x018cd870)"),
    (0x00A8CB70, 12, "12-byte guard before 0x00a8cb7c (0x00a8cb70..0x00a8cb7c)"),
    (0x00A8CB80, 8, "8-byte guard between 0x00a8cb7c and 0x00a8cb88 (movw/movt 0x01985634)"),
    (0x00A8CB8C, 8, "8-byte guard between 0x00a8cb88 and 0x00a8cb94 (bx lr; movw/movt 0x01985636)"),
    (0x00A8CB98, 12, "12-byte guard between 0x00a8cb94 and 0x00a8cba4 (0000 bx lr; movw/movt 0x01985636)"),
    (0x00A8CBA8, 16, "16-byte epilogue guard after 0x00a8cba4 (bx lr + next helper)"),
]


def setup_cpapp_unicorn(raw: bytes, patched: bool = False):
    """Map cpapp-b.bin in ARM Thumb-2 Unicorn with XN=0 (< 0xbf0000) and UC_PROT_READ on >= 0xbf0000."""
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)

    text_len = RODATA_SPLIT - BASE
    ro_start = RODATA_SPLIT
    ro_len = ((len(raw) - text_len) + 0xFFF) & ~0xFFF

    mu.mem_map(BASE, text_len, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_write(BASE, raw[:text_len])
    mu.mem_map(ro_start, ro_len, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_write(ro_start, raw[text_len:])

    if patched:
        for addr, _, new_hex, _ in SITES_SPEC:
            mu.mem_write(addr, bytes.fromhex(new_hex))

    # Enforce strict memory protections: .text < 0xbf0000 RX, .rodata >= 0xbf0000 READ-ONLY
    mu.mem_protect(BASE, text_len, UC_PROT_READ | UC_PROT_EXEC)
    mu.mem_protect(ro_start, ro_len, UC_PROT_READ)

    # Data/BSS SRAM window for IBIS globals (0x01800000..0x02000000) + stack + stop sentinel
    mu.mem_map(0x01800000, 0x00800000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(0x20000000, 0x00100000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(0x30000000, 0x00001000, UC_PROT_READ | UC_PROT_EXEC)
    return mu


def verify_cpapp_unicorn(raw: bytes) -> dict:
    """Verify Roll filter reset + Roll getters return 0 when patched and restore stock when unpatched."""
    STOP = 0x30000000
    PTR_VAL = 0x20010000

    def _run_thumb(mu: Uc, start: int, r0: int = 0, r1: int = 0, max_steps: int = 10000):
        mu.reg_write(UC_ARM_REG_SP, 0x20080000)
        mu.reg_write(UC_ARM_REG_LR, STOP | 1)
        mu.reg_write(UC_ARM_REG_R0, r0)
        mu.reg_write(UC_ARM_REG_R1, r1)
        mu.emu_start(start | 1, STOP, count=max_steps)
        return mu.reg_read(UC_ARM_REG_R0)

    def _seed_state(mu: Uc):
        # Seed [0x018cdc98] -> struct pointer whose +2 holds initial roll ref (0x1234)
        mu.mem_write(0x018CDC98, struct.pack("<I", PTR_VAL))
        mu.mem_write(PTR_VAL + 2, struct.pack("<H", 0x1234))
        # Non-zero Roll state (angle = 0x00fe = +254, X = 0x1111, Y = 0x2222)
        mu.mem_write(0x01985630, struct.pack("<HHHH", 0x5555, 0x1111, 0x2222, 0x00FE))
        mu.mem_write(0x018CD860, b"\xaa" * 0x2C)
        mu.mem_write(0x019CF0A6, b"\x00\x77\x88")

    # 1. Stock: getters return seeded Roll values
    mu_s = setup_cpapp_unicorn(raw, patched=False)
    _seed_state(mu_s)
    ang1_s = _run_thumb(mu_s, 0x00A8CB8E)
    ang2_s = _run_thumb(mu_s, 0x00A8CB9C)
    out_x, out_y = 0x20020000, 0x20020004
    _run_thumb(mu_s, 0x00A8CB74, r0=out_x, r1=out_y)
    xy_s = struct.unpack("<HH", bytes(mu_s.mem_read(out_x, 2)) + bytes(mu_s.mem_read(out_y, 2)))
    assert ang1_s == 0xFE and ang2_s == 0xFE and xy_s == (0x1111, 0x2222)

    # 2. Patched: getters return 0 regardless of residual state AND Roll filter 0x00a8c08c..0x00a8c14e resets state
    mu_p = setup_cpapp_unicorn(raw, patched=True)
    _seed_state(mu_p)
    ang1_p = _run_thumb(mu_p, 0x00A8CB8E)
    ang2_p = _run_thumb(mu_p, 0x00A8CB9C)
    _run_thumb(mu_p, 0x00A8CB74, r0=out_x, r1=out_y)
    xy_p = struct.unpack("<HH", bytes(mu_p.mem_read(out_x, 2)) + bytes(mu_p.mem_read(out_y, 2)))
    assert ang1_p == 0 and ang2_p == 0 and xy_p == (0, 0)

    # Execute roll filter entry after bl #0xa926a0 with r0=0 (active state) -> patched nop runs reset block cleanly!
    # Push caller frame to match epilogue 0x00a8c974 (add sp,#0x24; pop.w {r8..fp}; pop {r4..r7,pc})
    sp = 0x20080000
    mu_p.reg_write(UC_ARM_REG_SP, sp - (9 * 4 + 0x24))
    mu_p.mem_write(sp - 4, struct.pack("<I", STOP | 1))  # saved pc on stack for pop {r4..r7,pc}
    mu_p.reg_write(UC_ARM_REG_R0, 0)  # r0 = 0 (stock would take beq 0xa8c14e!)
    mu_p.emu_start(0x00A8C08C | 1, STOP, count=2000)

    # Check reset block zeroed Roll X (0x01985632), Roll angle (0x01985636), 0x018cd860..0x018cd86c, 0x019cf0a6..0x019cf0a8
    assert struct.unpack("<H", bytes(mu_p.mem_read(0x01985632, 2)))[0] == 0
    assert struct.unpack("<H", bytes(mu_p.mem_read(0x01985636, 2)))[0] == 0
    assert struct.unpack("<I", bytes(mu_p.mem_read(0x018CD870, 4)))[0] == 0x1234
    assert struct.unpack("<IIII", bytes(mu_p.mem_read(0x018CD860, 16))) == (0, 0, 0, 0)
    assert bytes(mu_p.mem_read(0x019CF0A6, 3)) == b"\x01\x00\x00"

    return {
        "stock_roll_angles": (ang1_s, ang2_s),
        "stock_roll_xy": xy_s,
        "patched_roll_angles": (ang1_p, ang2_p),
        "patched_roll_xy": xy_p,
        "reset_verified": True,
    }


def build_artifacts(
    cpapp_path: Path = DEFAULT_CPAPP_B,
    sencore_path: Path = DEFAULT_LIBSENCORE,
    skip_unicorn: bool = False,
) -> dict:
    raw = cpapp_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    assert sha == CPAPP_B_SHA256, f"unexpected cpapp-b.bin sha256: {sha}"

    sites = []
    for addr, old_hex, new_hex, what in SITES_SPEC:
        ob = bytes.fromhex(old_hex)
        nb = bytes.fromhex(new_hex)
        assert BASE <= addr < RODATA_SPLIT
        assert addr % 4 == 0 and (addr & 63) <= 60
        assert len(ob) == len(nb) == 4 and ob != nb
        actual = raw[addr - BASE : addr - BASE + 4]
        assert actual == ob, f"{addr:#x}: cpapp-b.bin has {actual.hex()}, expected {old_hex}"
        sites.append({"ram_address": hex(addr), "old": old_hex, "new": new_hex, "what": what})

    guards = []
    for addr, length, what in GUARDS_SPEC:
        assert BASE <= addr and addr + length <= RODATA_SPLIT
        assert 0 < length <= 16
        for s_addr, _, _, _ in SITES_SPEC:
            assert not (addr < s_addr + 4 and s_addr < addr + length), f"guard {addr:#x} overlaps site {s_addr:#x}"
        b = raw[addr - BASE : addr - BASE + length]
        guards.append({"ram_address": hex(addr), "bytes": b.hex(), "what": what})

    emu = verify_cpapp_unicorn(raw) if not skip_unicorn else {}

    design = {
        "design": "ibisroll_a7r5_v1",
        "build": "a7r5_400",
        "camera": "A7R V (ILCE-7RM5), firmware 4.00",
        "kind": "ram_words",
        "title": "4-Axis Anamorphic IBIS Roll Lock (disable Roll axis compensation, preserve Pitch/Yaw/X/Y)",
        "artifact_sha256": CPAPP_B_SHA256,
        "generated_by": "windows/tools/modding/a7r5/build_ibisroll_a7r5.py",
        "status": "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE",
        "sites": sites,
        "guards": guards,
        "restore": "put back all 5 words to stock (V17 / ibis-roll-lock-putback), or cold boot (battery out for 10 seconds)",
    }
    DESIGN_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DESIGN_PATH.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(design, indent=1) + "\n")

    hx = lambda b: ", ".join(f"0x{x:02x}" for x in b)
    hdr = [
        "/* Generated by windows/tools/modding/a7r5/build_ibisroll_a7r5.py from modding/designs/ibisroll_a7r5_v1.json (A7R V 4.00). Do not edit. */",
        f"/* Words of the coprocessor's RAM code (cpapp-b.bin 4.00): {len(sites)} site(s), {len(guards)} guard(s). */",
        '#define WORDS_DESIGN "ibisroll_a7r5_v1"',
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "static const struct ram_word ram_words[] = {",
    ]
    for s in sites:
        hdr.append(
            f"    {{ {s['ram_address']}, {{ {hx(bytes.fromhex(s['old']))} }}, {{ {hx(bytes.fromhex(s['new']))} }} }},"
        )
    hdr += [
        "};",
        "/* bytes beside the sites that must be as listed before anything is written */",
        "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
        "static const struct ram_guard ram_guards[] = {",
    ]
    for g in guards:
        gb = bytes.fromhex(g["bytes"])
        padded = gb + bytes(16 - len(gb))
        hdr.append(f"    {{ {g['ram_address']}, {len(gb)}, {{ {hx(padded)} }} }},")
    hdr.append("};")
    with HEADER_PATH.open("w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(hdr) + "\n")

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
    for lvl in (16, 17):
        out = HELPER_A7R5_DIR / f"libJit_a7r5_ibis{lvl}.so"
        subprocess.run(
            cc
            + [
                f"-DLEVEL={lvl}",
                f'-DWORDS_H="{HEADER_PATH.name}"',
                "readcheck.c",
                str(sencore_path),
                "-o",
                str(out),
            ],
            cwd=str(HELPER_DIR),
            check=True,
        )
        b = out.read_bytes()
        pins[f"V{lvl}"] = {"file": out.name, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b)}

    return {"sites": len(sites), "guards": len(guards), "emu": emu, "pins": pins}


if __name__ == "__main__":
    cp = Path(os.environ.get("A7RV_CPAPP_B", str(DEFAULT_CPAPP_B)))
    sen = Path(os.environ.get("A7RV_LIBSENCORE", str(DEFAULT_LIBSENCORE)))
    print(json.dumps(build_artifacts(cp, sen), indent=2))
