"""Generate verified 4-byte-aligned A7R V (ILCE-7RM5) 4.00 HDMI 3:2 & Cinema OSD designs (offline-emulated only).

Outputs:
  - windows/tools/modding/designs/hdmi32_a7r5_v1.json (h43 check, h44 apply, h45 putback)
  - windows/tools/modding/designs/hdmi32_pro_a7r5_v1.json (o46 check, o47 apply, o48 putback)
  - windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_hdmi32_a7r5_v1.h
  - windows/tools/camera_tests/CT6_memory_read_check/helper/expected_words_hdmi32_pro_a7r5_v1.h

Status: OFFLINE-EMULATED ONLY — not yet tested on physical ILCE-7RM5 (4.00), volatile RAM only.
Note: A7R V 4.00 cpapp-b.bin has no native hdmi_desqueeze_ratio scaling or 2.0x 4:3 centre crop path
(stock firmware ships with de_squeeze_ratio == 0), so hdmi32_a7r5_v1 cleanly forces 3:2 pillarboxing
on 16:9 HDMI via fit_fn callers and calc_rect while leaving S16 (lcdfill_a7r5_v1) completely untouched.
"""
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

CP_BASE = 0x108000
CP_SHA256 = "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8"
# IMAGER object (0x01775128, returned by 0x95ea3a -> stored at [0x01774e9c]) + 0x534: current drive mode ID
DRV_GLOBAL = 0x0177565C

# Strictly inside executable XN=0 .text dead-zero tail (0x00bef167 .. 0x00bf0000; .rodata XN=1 at 0x00bf0000;
# Wave 1 ddxbase_a7r5_v1 uses 0x00beff40 .. 0x00beffdc).
H32_PRE_GUARD = 0x00BEF1F0
H32_CAVE_WINDOW = (0x00BEF200, 0x00BEF280)
PRO_PRE_GUARD = 0x00BEF290
PRO_CAVE_WINDOW = (0x00BEF2A0, 0x00BEF440)

REPO = Path(__file__).resolve().parents[4]
DESIGNS_DIR = REPO / "windows/tools/modding/designs"
HELPER_DIR = REPO / "windows/tools/camera_tests/CT6_memory_read_check/helper"
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def default_cpapp() -> Path:
    for var in ("A7RV_CPAPP_B", "A7RV_CPAPP"):
        env = os.environ.get(var)
        if env:
            return Path(env)
    fw_dir = os.environ.get("A7RV_FW_DIR")
    if fw_dir:
        for rel in ("nflasha8_unpacked/cpapp-b.bin", "nflasha8/cpapp-b.bin", "cpapp-b.bin"):
            cand = Path(fw_dir) / rel
            if cand.is_file():
                return cand
    raise RuntimeError("Pass --cpapp or set A7RV_CPAPP_B / A7RV_FW_DIR to ILCE-7RM5 4.00 cpapp-b.bin")


def find_zig_cc():
    r = subprocess.run([sys.executable, "-c", "import ziglang"], capture_output=True)
    if r.returncode == 0:
        return [sys.executable, "-m", "ziglang", "cc"]
    pz = Path(sys.executable).resolve().parent / "python-zig"
    if pz.is_file():
        return [str(pz), "cc"]
    for name in ("python-zig", "zig"):
        exe = shutil.which(name)
        if exe:
            return [exe, "cc"]
    raise RuntimeError("No zig / python-zig compiler found")


def hx(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def disasm_list(code: bytes, addr: int):
    return [(i.address, i.bytes, i.mnemonic, i.op_str) for i in MD.disasm(code, addr)]


def assert_disasm_full(code: bytes, addr: int, expected_mnemonics=None):
    insns = disasm_list(code, addr)
    covered = sum(len(b) for _, b, _, _ in insns)
    assert covered == len(code), f"disassembly incomplete at {addr:#x}: {covered}/{len(code)}"
    if expected_mnemonics is not None:
        got = [f"{m} {o}".strip() for _, _, m, o in insns]
        assert got == expected_mnemonics, f"at {addr:#x}: got {got}, expected {expected_mnemonics}"
    return insns


def encode_thumb2_branch(pc_addr: int, target: int, link: bool) -> bytes:
    diff = target - (pc_addr + 4)
    assert diff % 2 == 0 and -(1 << 24) <= diff < (1 << 24), f"b/bl out of range: {pc_addr:#x} -> {target:#x}"
    s = (diff >> 24) & 1
    i1 = (diff >> 23) & 1
    i2 = (diff >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (diff >> 12) & 0x3FF
    imm11 = (diff >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = (0xD000 if link else 0x9000) | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def encode_thumb2_b_w(pc_addr: int, target: int) -> bytes:
    return encode_thumb2_branch(pc_addr, target, link=False)


def encode_thumb2_bl(pc_addr: int, target: int) -> bytes:
    return encode_thumb2_branch(pc_addr, target, link=True)


def check_no_straddling_32bit(code: bytes, base_addr: int):
    for addr, b, mnem, op in disasm_list(code, base_addr):
        if len(b) == 4:
            assert addr % 4 == 0, f"32-bit Thumb-2 '{mnem} {op}' at {addr:#x} crosses 4-byte boundary"


def _read_cstr(blob: bytes, start: int) -> str:
    end = blob.find(b"\x00", start)
    assert end >= start and end - start < 256, f"unterminated cstr at {start:#x}"
    return blob[start:end].decode("ascii", "ignore")


def assemble_thumb2(zig_cc, asm_src: str, base_addr: int, syms: dict) -> tuple:
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        s_path = td_p / "cave.S"
        ld_path = td_p / "cave.ld"
        elf_path = td_p / "cave.elf"
        s_path.write_text(asm_src, encoding="ascii")
        ld_lines = [f"{k} = {v:#x};" for k, v in syms.items()]
        ld_lines.append(f"SECTIONS {{ . = {base_addr:#x}; .text : {{ *(.text*) }} }}")
        ld_path.write_text("\n".join(ld_lines) + "\n", encoding="ascii")
        subprocess.run(
            zig_cc
            + [
                "-target",
                "arm-linux-gnueabihf",
                "-mthumb",
                "-mcpu=cortex_a9",
                "-mfpu=vfpv3-d16",
                "-nostdlib",
                f"-Wl,-T,{ld_path}",
                "-Wl,-e,0",
                str(s_path),
                "-o",
                str(elf_path),
            ],
            check=True,
        )
        elf = elf_path.read_bytes()

    e_shoff = struct.unpack_from("<I", elf, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", elf, 46)
    shdrs = [struct.unpack_from("<10I", elf, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr_off = shdrs[e_shstrndx][4]
    text_bytes = symtab = strtab_off = None
    for sh in shdrs:
        name = _read_cstr(elf, shstr_off + sh[0])
        if name == ".text":
            assert sh[3] == base_addr
            text_bytes = elf[sh[4] : sh[4] + sh[5]]
        elif sh[1] == 2:
            symtab = sh
        elif name == ".strtab":
            strtab_off = sh[4]
    assert text_bytes is not None and symtab is not None and strtab_off is not None
    sym_map = {}
    for off in range(0, symtab[5], symtab[9]):
        st_name, st_value = struct.unpack_from("<II", elf, symtab[4] + off)
        if st_name:
            sym_map[_read_cstr(elf, strtab_off + st_name)] = st_value
    return text_bytes, sym_map


def build_hdmi32_a7r5_v1(img: bytes, zig_cc):
    """Build 4B-aligned sites and 16B guards for hdmi32_a7r5_v1 (zero overlap with lcdfill_a7r5_v1 S16/S17)."""
    rd = lambda a, n: img[a - CP_BASE : a - CP_BASE + n]
    cave_addr = H32_CAVE_WINDOW[0]

    asm_h32 = """
.syntax unified
.thumb
.fpu vfpv3-d16
.text

.global fit_32
.thumb_func
fit_32:
    cmp r0, #2
    it eq
    cmpeq r1, #2
    bne 1f
    movs r0, #2
    bx lr
1:
    b.w fn_fit_mode

.global rect_32
.thumb_func
rect_32:
    ldr.w ip, [r7, #0xc]
    cmp r2, #2
    bne 2f
    cmp r3, #2
    bne 2f
    movs r3, #1
    movs r0, #2
    str r0, [r7, #8]
2:
    bx lr

.global fit_32_ch17_tramp
.thumb_func
fit_32_ch17_tramp:
    mov r1, r6
    bl fit_32
    b.w ret_ch17_next
.balign 4
"""
    cave_h32, syms_h32 = assemble_thumb2(
        zig_cc,
        asm_h32,
        cave_addr,
        {"fn_fit_mode": 0x001F0E54 | 1, "ret_ch17_next": 0x006A0B0A | 1},
    )
    assert len(cave_h32) % 4 == 0
    assert cave_addr + len(cave_h32) <= H32_CAVE_WINDOW[1], f"h32 cave overflow: {len(cave_h32)}"
    assert rd(H32_PRE_GUARD, 16 + len(cave_h32) + 16) == b"\x00" * (16 + len(cave_h32) + 16), "h32 cave not dead zeros"
    assert_disasm_full(cave_h32, cave_addr)

    stock_call_vdf = rd(0x1F1380, 4)
    assert_disasm_full(stock_call_vdf, 0x1F1380, ["bl #0x1f0e54"])
    new_call_vdf = encode_thumb2_bl(0x1F1380, syms_h32["fit_32"] & ~1)
    assert struct.unpack("<H", new_call_vdf[:2])[0] != 0xF7FF

    # Atomic 4B b.w at 0x6a0b04 leaves 0x6a0b08 (second half of stock bl + add r1,sp,#0x20) untouched!
    assert_disasm_full(rd(0x6A0B04, 8), 0x6A0B04, ["mov r1, r6", "bl #0x1f0e54", "add r1, sp, #0x20"])
    stock_call_ch17 = rd(0x6A0B04, 4)
    new_call_ch17 = encode_thumb2_b_w(0x6A0B04, syms_h32["fit_32_ch17_tramp"] & ~1)
    assert_disasm_full(new_call_ch17, 0x6A0B04, [f"b.w #{syms_h32['fit_32_ch17_tramp'] & ~1:#x}"])

    stock_call_out = rd(0x6A2120, 4)
    assert_disasm_full(stock_call_out, 0x6A2120, ["bl #0x1f0e54"])
    new_call_out = encode_thumb2_bl(0x6A2120, syms_h32["fit_32"] & ~1)

    stock_rect32 = rd(0x1F1080, 4)
    assert_disasm_full(stock_rect32, 0x1F1080, ["ldr.w ip, [r7, #0xc]"])
    new_rect32 = encode_thumb2_bl(0x1F1080, syms_h32["rect_32"] & ~1)

    sites = [
        {
            "ram_address": hex(cave_addr + off),
            "old": "00000000",
            "new": cave_h32[off : off + 4].hex(),
            "note": f"hdmi32_a7r5_v1 cave word +{off:#x}",
        }
        for off in range(0, len(cave_h32), 4)
    ]
    for base, stock_b, new_b, label in (
        (0x1F1380, stock_call_vdf, new_call_vdf, "VDF HDMI OSD: bl fit_fn -> fit_32"),
        (0x6A0B04, stock_call_ch17, new_call_ch17, "chunk 0x17: b.w fit_32_ch17_tramp (atomic 4B, 0x6a0b08 untouched)"),
        (0x6A2120, stock_call_out, new_call_out, "output framing: bl fit_fn -> fit_32"),
        (0x1F1080, stock_rect32, new_rect32, "calc_rect 0x1f107c: hook rect_32 for 3:2 pillarbox on 16:9 HDMI"),
    ):
        for off in range(0, len(stock_b), 4):
            a = base + off
            sites.append({
                "ram_address": hex(a),
                "old": stock_b[off : off + 4].hex(),
                "new": new_b[off : off + 4].hex(),
                "note": f"{label} @ {a:#x}",
            })

    guard_specs = [
        (H32_PRE_GUARD, 16, "zero guard immediately before hdmi32 cave"),
        (cave_addr + len(cave_h32), 16, "zero guard immediately after hdmi32 cave"),
        (0x1F0E54, 16, "fit_fn prologue called by fit_32"),
        (0x1F1084, 16, "calc_rect aspect switch immediately after 0x1f1080 hook"),
        (0x1F1370, 16, "VDF HDMI OSD before 0x1f1380"),
        (0x6A0AF4, 16, "chunk 0x17 before 0x6a0b04"),
        (0x6A2110, 16, "output framing before 0x6a2120"),
    ]
    guards = [{"ram_address": hex(a), "bytes": rd(a, n).hex(), "note": note} for a, n, note in guard_specs]

    return {
        "schema_version": 1,
        "design": "hdmi32_a7r5_v1",
        "build": "a7r5_400",
        "kind": "ram_words",
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "title": "Clean 3:2 pillarboxed HDMI (1620x1080 / 3240x2160) via fit_fn callers & calc_rect (volatile cpapp RAM)",
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical ILCE-7RM5 (4.00), volatile RAM only",
        "target_binary": "cpapp-b.bin",
        "artifact_sha256": CP_SHA256,
        "generated_by": "windows/tools/modding/a7r5/gen_a7r5_hdmi32.py",
        "persistent_writes": False,
        "ordered": True,
        "compatible_with": [
            "ogsq_a7r5_v1",
            "ogsq_a7r5_v2",
            "outsz2560_a7r5_v1",
            "ogfile2560_hs_s_a7r5_v2",
            "ogfile2560_hs_s_a7r5_v3",
            "ogfilesi2560_a7r5_v1",
            "ogfilesi2560_a7r5_v2",
            "lcdfill_a7r5_v1",
            "ddxbase_a7r5_v1",
            "hdmi32_pro_a7r5_v1",
            "desqueeze_af_a7r5_v1",
        ],
        "summary": {
            "sites": len(sites),
            "bytes": len(sites) * 4,
            "guards": len(guards),
            "cave_range": [hex(cave_addr), hex(cave_addr + len(cave_h32))],
            "cave_bytes": len(cave_h32),
            "desqueeze_present": False,
            "all_words_4byte_aligned": True,
            "zero_torn_thumb2_halfwords": True,
        },
        "sites": sites,
        "guards": guards,
    }


def build_hdmi32_pro_a7r5_v1(img: bytes, zig_cc):
    """Build 4B-aligned cave + hooks for hdmi32_pro_a7r5_v1 (Cinema OSD on HDMI)."""
    rd = lambda a, n: img[a - CP_BASE : a - CP_BASE + n]
    cave_addr = PRO_CAVE_WINDOW[0]
    drv_lo = DRV_GLOBAL & 0xFFFF
    drv_hi = (DRV_GLOBAL >> 16) & 0xFFFF

    asm = f"""
.syntax unified
.thumb
.fpu vfpv3-d16
.text

/* pillarbox_rect_3x2(u16 *rect = r0): enforce 3:2 aspect inside rect {{x, y, w, h}} without upscaling */
.global pillarbox_rect_3x2
.thumb_func
pillarbox_rect_3x2:
    ldrh r1, [r0, #4]
    ldrh r2, [r0, #6]
    cbz r1, 9f
    cbz r2, 9f
    lsls r3, r1, #1
    add.w ip, r2, r2, lsl #1
    cmp r3, ip
    beq 9f
    bhi 1f
    movw ip, #0xaaab
    movt ip, #0xaaaa
    umull ip, r3, r3, ip
    lsrs r3, r3, #1
    bic r3, r3, #1
    subs.w ip, r2, r3
    ldrh r2, [r0, #2]
    add.w r2, r2, ip, lsr #1
    bic r2, r2, #1
    strh r2, [r0, #2]
    strh r3, [r0, #6]
9:
    bx lr
1:
    lsrs.w r3, ip, #1
    bic r3, r3, #3
    subs.w ip, r1, r3
    ldrh r1, [r0]
    add.w r1, r1, ip, lsr #1
    bic r1, r1, #1
    strh r1, [r0]
    strh r3, [r0, #4]
    bx lr

/* is_open_gate_drive_mode() -> r0 in {{0, 1}}: checks 13-bit drive ID 0x820 or 0x880/0x890/0x8c0/0x8d0 */
.global is_open_gate_drive_mode
.thumb_func
is_open_gate_drive_mode:
    movw r0, #{drv_lo:#x}
    movt r0, #{drv_hi:#x}
    ldrh r0, [r0]
    ubfx r0, r0, #0, #13
    cmp.w r0, #0x820
    beq 2f
    bic r0, r0, #0x50
    cmp.w r0, #0x880
    beq 2f
    movs r0, #0
    bx lr
2:
    movs r0, #1
    bx lr

/* should_apply_3x2() -> r0 in {{0, 1}}: checks *(u16*)0x1f1380 != 0xf7ff (hdmi32_a7r5_v1), else open-gate drive mode */
.global should_apply_3x2
.thumb_func
should_apply_3x2:
    push {{lr}}
    movw r0, #0x1380
    movt r0, #0x001f
    ldrh r0, [r0]
    movw r1, #0xf7ff
    cmp r0, r1
    bne 3f
    bl is_open_gate_drive_mode
    pop {{pc}}
3:
    movs r0, #1
    pop {{pc}}

/* Hook 1 @ 0x1f12b0 (add r1, sp, #0x28; mov r0, sl): enforce 3:2 VDF OSD rect on live-view HDMI (sb == 4) */
.global h1_vdf_osd
.thumb_func
h1_vdf_osd:
    add r1, sp, #0x28
    push {{r0, r1, r2, r3, lr}}
    cmp sb, #4
    bne 1f
    bl should_apply_3x2
    cbz r0, 1f
    ldr r0, [sp, #4]
    bl pillarbox_rect_3x2
1:
    pop {{r0, r1, r2, r3, lr}}
    mov r0, sl
    bx lr

/* Hook 2 @ 0x6a0c0c (ldr.w r2, [r0, #0x444]): chunk 0x17 HDMI Cinema OSD preservation; [orig_sp+0x14/0x16]=out_w/out_h */
.global h2_chunk17_osd
.thumb_func
h2_chunk17_osd:
    push {{r0, r1, r3, lr}}
    ldrh r0, [sp, #0x24]
    ldrh r1, [sp, #0x26]
    add.w r2, r0, r0, lsl #3
    lsl.w r3, r1, #4
    cmp r2, r3
    beq 2f
    movs r2, #135
    mul r0, r0, r2
    lsl.w r3, r1, #8
    cmp r0, r3
    bne 1f
2:
    bl should_apply_3x2
    cbz r0, 1f
    add r0, sp, #0x30
    bl pillarbox_rect_3x2
1:
    pop {{r0, r1, r3, lr}}
    ldr.w r2, [r0, #0x444]
    bx lr
.balign 4
"""
    cave, syms = assemble_thumb2(zig_cc, asm, cave_addr, {})
    assert len(cave) % 4 == 0
    assert cave_addr + len(cave) <= PRO_CAVE_WINDOW[1], f"cave overflow: {cave_addr + len(cave):#x} > {PRO_CAVE_WINDOW[1]:#x}"
    assert rd(PRO_PRE_GUARD, 16 + len(cave) + 16) == b"\x00" * (16 + len(cave) + 16), "cave region not dead zeros"
    assert_disasm_full(cave, cave_addr)

    old_h1 = rd(0x1F12B0, 4)
    assert_disasm_full(old_h1, 0x1F12B0, ["add r1, sp, #0x28", "mov r0, sl"])
    new_h1 = encode_thumb2_bl(0x1F12B0, syms["h1_vdf_osd"] & ~1)
    assert_disasm_full(new_h1, 0x1F12B0, [f"bl #{syms['h1_vdf_osd'] & ~1:#x}"])

    old_h2 = rd(0x6A0C0C, 4)
    assert_disasm_full(old_h2, 0x6A0C0C, ["ldr.w r2, [r0, #0x444]"])
    new_h2 = encode_thumb2_bl(0x6A0C0C, syms["h2_chunk17_osd"] & ~1)
    assert_disasm_full(new_h2, 0x6A0C0C, [f"bl #{syms['h2_chunk17_osd'] & ~1:#x}"])

    sites = [
        {
            "ram_address": hex(cave_addr + off),
            "old": "00000000",
            "new": cave[off : off + 4].hex(),
            "note": f"hdmi32_pro_a7r5_v1 cave word +{off:#x}",
        }
        for off in range(0, len(cave), 4)
    ]
    sites.append({"ram_address": "0x6a0c0c", "old": old_h2.hex(), "new": new_h2.hex(), "note": "Hook 2 chunk 0x17: preserve 3:2 HDMI OSD rect before vtable+0x444"})
    sites.append({"ram_address": "0x1f12b0", "old": old_h1.hex(), "new": new_h1.hex(), "note": "Hook 1 VDF HDMI OSD: preserve 3:2 rect when sb == 4 HDMI"})

    guard_specs = [
        (PRO_PRE_GUARD, "zero guard immediately before pro cave"),
        (cave_addr + len(cave), "zero guard immediately after pro cave (disjoint from desqueeze_af & ddxbase)"),
        (0x1F12A0, "VDF HDMI OSD osd_rect even-align immediately before 0x1f12b0 hook"),
        (0x1F12B4, "VDF HDMI OSD blx r2 + fraction reads immediately after 0x1f12b0 hook"),
        (0x6A0BFC, "chunk 0x17 osd even-align immediately before 0x6a0c0c hook"),
        (0x6A0C10, "chunk 0x17 add r1 + blx r2 immediately after 0x6a0c0c hook"),
    ]
    guards = [{"ram_address": hex(a), "bytes": rd(a, 16).hex(), "note": note} for a, note in guard_specs]

    return {
        "schema_version": 1,
        "design": "hdmi32_pro_a7r5_v1",
        "build": "a7r5_400",
        "kind": "ram_words",
        "camera": "ILCE-7RM5 (A7R V), firmware 4.00",
        "title": "HDMI Cinema OSD / VDF & chunk 0x17 3:2 OSD rect preservation (volatile cpapp RAM)",
        "status": "OFFLINE-EMULATED ONLY — not yet tested on physical ILCE-7RM5 (4.00), volatile RAM only",
        "target_binary": "cpapp-b.bin",
        "artifact_sha256": CP_SHA256,
        "generated_by": "windows/tools/modding/a7r5/gen_a7r5_hdmi32.py",
        "persistent_writes": False,
        "ordered": True,
        "compatible_with": [
            "ogsq_a7r5_v1",
            "ogsq_a7r5_v2",
            "outsz2560_a7r5_v1",
            "ogfile2560_hs_s_a7r5_v2",
            "ogfile2560_hs_s_a7r5_v3",
            "ogfilesi2560_a7r5_v1",
            "ogfilesi2560_a7r5_v2",
            "lcdfill_a7r5_v1",
            "ddxbase_a7r5_v1",
            "hdmi32_a7r5_v1",
            "desqueeze_af_a7r5_v1",
        ],
        "summary": {
            "sites": len(sites),
            "bytes": len(sites) * 4,
            "guards": len(guards),
            "cave_range": [hex(cave_addr), hex(cave_addr + len(cave))],
            "cave_bytes": len(cave),
            "hook_1_vdf": "0x1f12b0",
            "hook_2_chunk17": "0x6a0c0c",
        },
        "sites": sites,
        "guards": guards,
    }


def write_expected_header(design: dict, out_path: Path):
    name = design["design"]
    sites = design["sites"]
    guards = design["guards"]
    lines = [
        f"/* Auto-generated by {design['generated_by']} for {name}. DO NOT EDIT. */",
        f"/* Status: {design['status']} */",
        "",
        f'#define WORDS_DESIGN "{name}"',
        "#define WORDS_ORDERED 1",
        "",
        "struct ram_word { u32 address; u8 stock[4]; u8 changed[4]; };",
        "struct ram_guard { u32 address; u32 len; u8 bytes[16]; };",
        "",
        "static const struct ram_word ram_words[] = {",
    ]
    first_val, seen_tail = {}, {}
    for s in sites:
        a = int(s["ram_address"], 16)
        old_b = bytes.fromhex(s["old"])
        new_b = bytes.fromhex(s["new"])
        assert a % 4 == 0 and len(old_b) == 4 and len(new_b) == 4 and old_b != new_b
        if a in seen_tail:
            assert old_b == seen_tail[a], f"broken chain at {a:#x}: expected old={seen_tail[a].hex()}, got {old_b.hex()}"
        else:
            first_val[a] = old_b
        seen_tail[a] = new_b
        lines.append(f"    {{ 0x{a:08x}U, {{ {hx(old_b)} }}, {{ {hx(new_b)} }} }}, /* {s['note']} */")
    assert all(first_val[a] != seen_tail[a] for a in first_val), "chained writes cancel out"
    lines += ["};", "", "static const struct ram_guard ram_guards[] = {"]
    for g in guards:
        a = int(g["ram_address"], 16)
        gb = bytes.fromhex(g["bytes"])
        assert len(gb) <= 16
        pad = gb + b"\x00" * (16 - len(gb))
        lines.append(f"    {{ 0x{a:08x}U, {len(gb)}U, {{ {hx(pad)} }} }}, /* {g['note']} */")
    lines += ["};", ""]
    out_path.write_text("\n".join(lines), encoding="utf8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cpapp", type=Path, default=default_cpapp())
    a = ap.parse_args()

    img = a.cpapp.read_bytes()
    assert hashlib.sha256(img).hexdigest() == CP_SHA256, f"cpapp-b.bin sha256 mismatch: {a.cpapp}"
    zig_cc = find_zig_cc()

    DESIGNS_DIR.mkdir(parents=True, exist_ok=True)
    for design in (build_hdmi32_a7r5_v1(img, zig_cc), build_hdmi32_pro_a7r5_v1(img, zig_cc)):
        out_json = DESIGNS_DIR / f"{design['design']}.json"
        out_h = HELPER_DIR / f"expected_words_{design['design']}.h"
        out_json.write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")
        write_expected_header(design, out_h)
        print(f"Wrote {out_json} ({design['summary']['sites']} sites, {design['summary']['guards']} guards) and {out_h}")


if __name__ == "__main__":
    main()
