# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Build and emulate xml3x2_a7r5_v1 (A7R V 4.00 scoped 3:2 NRT XML sidecar + Long-GOP AVC level fix).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.

Steps (readcheck.c level 19/20 with MP_LM_ORDERED=1):
  X19 / libJit_a7r5_xml19.so  apply (cave @ 0x69fb8 FIRST, SITE_LVL_AVC @ 0x2225f4 SECOND, HOOK_NRT @ 0x252e40 LAST)
  X20 / libJit_a7r5_xml20.so  putback (HOOK_NRT @ 0x252e40 FIRST, SITE_LVL_AVC @ 0x2225f4 SECOND, cave LAST)

Usage:
  python -B windows/tools/modding/a7r5/build_xml3x2_a7r5.py [--libmpr PATH] [--avcam PATH]
"""
import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parents[4]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER = CT6 / "helper"
HELPER_A7R5 = CT6 / "helper_a7r5"
DESIGN_OUT = ROOT / "windows/tools/modding/designs/xml3x2_a7r5_v1.json"
HEADER_OUT = HELPER / "expected_mp_xml3x2_a7r5_v1.h"

NAME = "xml3x2_a7r5_v1"
LIBMPR_SHA256 = "ba1aa289a142c2d0b41d0864a57a0d72a2c796de89c5caf215ebaf124143e9af"
AVCAM_SHA256 = "640740f3bbd7e20ce267e4f286fd1bdbfdf534789c6fc3f15f87c3d3f90b0f13"
LOAD0 = 0x2E82A4

# 4 whole 24-byte R_AARCH64_ABS64 records (type 257, addend 0) in .rela.dyn (0x547d8..0x6eba8)
CAVE = 0x69FB8
CAVE_RECS = 4
CAVE_WINDOW = CAVE_RECS * 24  # 96 bytes (0x69fb8..0x6a018); cave uses 84 bytes (0x69fb8..0x6a00c)
HOOK_NRT = 0x252E40
HOOK_NRT_RET = 0x252E58
SITE_LVL_AVC = 0x2225F4
COMB_ROW0 = 0x2D165C          # g_videoParamComb[0] + 4: (u16 w, u16 h)
AV_UNIT_GUARD = 0x38CED4      # UNIT + 0x20 (16B read-only guard)
AV_CLIP_GUARD = 0x38AE28      # CLIP + 0x50 (16B read-only guard)


def resolve_fw():
    lm_cands, av_cands = [], []
    if os.environ.get("A7RV_LIBMPR"):
        lm_cands.append(Path(os.environ["A7RV_LIBMPR"]))
    if os.environ.get("A7RV_AVCAM"):
        av_cands.append(Path(os.environ["A7RV_AVCAM"]))
    fw = Path.home() / ".paradev/a7rvfw/out/firmware.tar_unpacked/0700_part_image/dev"
    lm_cands.extend([
        fw / "nflasha15_unpacked/lib/libmpr.so",
        fw / "nflasha15/lib/libmpr.so",
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha15/lib/libmpr.so",
    ])
    av_cands.extend([
        fw / "nflasha3_unpacked/av-cam.bin",
        fw / "nflasha3/av-cam.bin",
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha3/av-cam.bin",
    ])
    lm_p = next((p for p in lm_cands if p.is_file()), None)
    av_p = next((p for p in av_cands if p.is_file()), None)
    if lm_p is None:
        raise SystemExit("A7R V 4.00 libmpr.so not found (set A7RV_LIBMPR)")
    if av_p is None:
        raise SystemExit("A7R V 4.00 av-cam.bin not found (set A7RV_AVCAM)")
    lm = lm_p.read_bytes()
    av = av_p.read_bytes()
    assert hashlib.sha256(lm).hexdigest() == LIBMPR_SHA256
    return lm, lm_p, av, av_p


def hx(b: bytes) -> str:
    return ", ".join(f"0x{x:02x}" for x in b)


def enc_b(pc: int, target: int) -> bytes:
    delta = target - pc
    assert delta % 4 == 0 and -(1 << 27) <= delta < (1 << 27)
    return struct.pack("<I", 0x14000000 | ((delta >> 2) & 0x03FFFFFF))


def enc_bcond(pc: int, target: int, cond: int) -> bytes:
    delta = target - pc
    assert delta % 4 == 0 and -(1 << 20) <= delta < (1 << 20)
    return struct.pack("<I", 0x54000000 | (((delta >> 2) & 0x7FFFF) << 5) | (cond & 0xF))


def enc_adrp(pc: int, page: int, rd: int) -> bytes:
    assert (page & 0xFFF) == 0
    diff = (page - (pc & ~0xFFF)) >> 12
    assert -(1 << 20) <= diff < (1 << 20)
    return struct.pack("<I", 0x90000000 | ((diff & 3) << 29) | (((diff >> 2) & 0x7FFFF) << 5) | (rd & 0x1F))


def build_cave(cave_va: int = CAVE) -> tuple[bytes, bytes]:
    done = cave_va + 16 * 4
    insns = [
        bytes.fromhex("80be4079"),                                # ldrh w0, [x20, #0x5e]
        struct.pack("<I", 0x52800029),                            # mov w9, #1
        struct.pack("<I", 0x7121C01F),                            # cmp w0, #0x870 (2160)
        enc_bcond(cave_va + 0x0C, done, 1),                       # b.ne done
        struct.pack("<I", 0x7940BA88),                            # ldrh w8, [x20, #0x5c]
        struct.pack("<I", 0x713C011F),                            # cmp w8, #0xf00 (3840)
        enc_bcond(cave_va + 0x18, done, 1),                       # b.ne done
        enc_adrp(cave_va + 0x1C, COMB_ROW0 & ~0xFFF, 10),         # adrp x10, #0x2d1000
        struct.pack("<I", 0xB9400000 | (((COMB_ROW0 & 0xFFF) // 4) << 10) | (10 << 5) | 8),  # ldr w8, [x10, #0x65c]
        struct.pack("<I", 0x53107D0A),                            # lsr w10, w8, #16 (live_h)
        struct.pack("<I", 0x7121C15F),                            # cmp w10, #0x870 (2160)
        enc_bcond(cave_va + 0x2C, done, 9),                       # b.ls done
        struct.pack("<I", 0x53003D08),                            # uxth w8, w8 (live_w)
        struct.pack("<I", 0xB90073A8),                            # str w8, [x29, #0x70]
        struct.pack("<I", 0x2A0A03E0),                            # mov w0, w10
        struct.pack("<I", 0x52800009),                            # mov w9, #0 (b_aspectValid = 0)
        # done:
        bytes.fromhex("bf030239"),                                # strb wzr, [x29, #0x80]
        bytes.fromhex("a07700b9"),                                # str w0, [x29, #0x74]
        bytes.fromhex("bfa30239"),                                # strb wzr, [x29, #0xa8]
        struct.pack("<I", 0x3901E3A9),                            # strb w9, [x29, #0x78]
        enc_b(cave_va + 0x50, HOOK_NRT_RET),                      # b 0x252e58
    ]
    cave = b"".join(insns)
    assert len(cave) == 84 and len(cave) <= CAVE_WINDOW
    hook = enc_b(HOOK_NRT, cave_va)
    return cave, hook


def verify_rela_and_disasm(lm: bytes, lm_path: Path, cave: bytes):
    with open(lm_path, "rb") as f:
        ef = ELFFile(f)
        sec = ef.get_section_by_name(".rela.dyn")
        sh_off, sh_sz = sec["sh_offset"], sec["sh_size"]
    assert sh_off <= CAVE and CAVE + CAVE_WINDOW <= sh_off + sh_sz
    assert (CAVE - sh_off) % 24 == 0 and CAVE_WINDOW % 24 == 0
    for k in range(CAVE_RECS):
        off, info, add = struct.unpack_from("<QQq", lm, CAVE + 24 * k)
        assert (info & 0xFFFFFFFF) == 0x101 and add == 0, f"not ABS64 at rec {k}"

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    dis = list(md.disasm(cave, CAVE))
    assert len(dis) == 21
    assert dis[0].mnemonic == "ldrh" and dis[-1].mnemonic == "b" and dis[-1].op_str == f"#{HOOK_NRT_RET:#x}"
    for d in dis:
        assert d.mnemonic not in ("bl", "blr", "br", "ret", "svc", "msr", "mrs", "stp", "ldp")
        if d.mnemonic not in ("str", "strb", "b", "b.ne", "b.ls", "cmp"):
            dst = d.op_str.split(",")[0].strip()
            assert dst in ("w0", "w8", "w9", "w10", "x8", "x9", "x10"), f"unexpected reg write: {d.mnemonic} {d.op_str}"


def generate(lm: bytes, lm_path: Path, av: bytes):
    cave, hook_nrt = build_cave(CAVE)
    verify_rela_and_disasm(lm, lm_path, cave)

    assert lm[SITE_LVL_AVC:SITE_LVL_AVC + 4] == bytes.fromhex("20040054")
    assert lm[HOOK_NRT:HOOK_NRT + 4] == bytes.fromhex("80be4079")
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    replayed = [f"{i.mnemonic} {i.op_str}" for i in md.disasm(lm[HOOK_NRT:HOOK_NRT_RET], HOOK_NRT)]
    assert replayed == [
        "ldrh w0, [x20, #0x5e]",
        "strb wzr, [x29, #0x80]",
        "str w0, [x29, #0x74]",
        "mov w0, #1",
        "strb wzr, [x29, #0xa8]",
        "strb w0, [x29, #0x78]",
    ], f"unexpected NrtMetaWrapper::Init instructions: {replayed}"

    av_sha = hashlib.sha256(av).hexdigest()
    g_av = [
        (AV_CLIP_GUARD, 16, 0, av[AV_CLIP_GUARD:AV_CLIP_GUARD + 16], b""),
        (AV_UNIT_GUARD, 16, 0, av[AV_UNIT_GUARD:AV_UNIT_GUARD + 16], b""),
    ]
    av_first = AV_CLIP_GUARD & ~0xFFF
    av_last = AV_UNIT_GUARD + 16
    av_span = ((av_last - av_first) + 0xFFF) & ~0xFFF

    guards_lm = [
        (0x0, 16, 0, lm[0:16], b""),
        (CAVE - 16, 16, 0, lm[CAVE - 16:CAVE], b""),
        (CAVE + CAVE_WINDOW, 16, 0, lm[CAVE + CAVE_WINDOW:CAVE + CAVE_WINDOW + 16], b""),
        (SITE_LVL_AVC - 16, 16, 0, lm[SITE_LVL_AVC - 16:SITE_LVL_AVC], b""),
        (SITE_LVL_AVC + 4, 16, 0, lm[SITE_LVL_AVC + 4:SITE_LVL_AVC + 20], b""),
        (HOOK_NRT - 16, 16, 0, lm[HOOK_NRT - 16:HOOK_NRT], b""),
        (HOOK_NRT + 4, 16, 0, lm[HOOK_NRT + 4:HOOK_NRT + 20], b""),
    ]

    sites_lm = []
    patches = []
    for o in range(0, len(cave), 16):
        n = min(16, len(cave) - o)
        s = lm[CAVE + o:CAVE + o + n]
        c = cave[o:o + n]
        sites_lm.append((CAVE + o, n, 1, s, c))
        patches.append(dict(binary="libmpr.so", kind="X-cave", file_off=hex(CAVE + o), va=hex(CAVE + o),
                            old=s.hex(), new=c.hex(), code=True, note="scoped NRT XML cave chunk (.rela.dyn)"))

    lvl_old, lvl_new = bytes.fromhex("20040054"), bytes.fromhex("22040054")
    sites_lm.append((SITE_LVL_AVC, 4, 1, lvl_old, lvl_new))
    patches.append(dict(binary="libmpr.so", kind="L2-lvl-avc", file_off=hex(SITE_LVL_AVC), va=hex(SITE_LVL_AVC),
                        old=lvl_old.hex(), new=lvl_new.hex(), code=True, note="Long-GOP AVC level b.eq -> b.hs (h >= 2160)"))

    nrt_old = lm[HOOK_NRT:HOOK_NRT + 4]
    sites_lm.append((HOOK_NRT, 4, 1, nrt_old, hook_nrt))
    patches.append(dict(binary="libmpr.so", kind="X-hook", file_off=hex(HOOK_NRT), va=hex(HOOK_NRT),
                        old=nrt_old.hex(), new=hook_nrt.hex(), code=True, note="NrtMetaWrapper::Init hook -> cave 0x69fb8 (COMMIT LAST)"))

    for gv, gn, _, _, _ in guards_lm:
        for sv, sn, _, _, _ in sites_lm:
            assert not (gv < sv + sn and sv < gv + gn)
    assert max(a + n for a, n, *_ in guards_lm + sites_lm) <= LOAD0

    all_lm = guards_lm + sites_lm
    h16 = lambda b: hx(b.ljust(16, b"\x00"))
    h = [
        f"/* Generated by build_xml3x2_a7r5.py from libmpr.so {LIBMPR_SHA256[:16]}... (A7R V 4.00). Do not edit. */",
        "/* MP_LM_ORDERED=1: apply writes cave FIRST, AVC level SECOND, hook LAST; putback reverses order. */",
        f'#define MP_DESIGN "{NAME}"',
        "#define MP_LM_ORDERED 1",
        f"#define MP_AV_FIRST 0x{av_first:x}UL",
        f"#define MP_AV_BYTES 0x{av_span:x}UL",
        "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
        "static const struct mp_site mp_av[] = {      /* read-only av-cam.bin guards only (0 writes) */",
    ]
    h += [f"    {{ 0x{a:x}, {n}, {k}, {{ {h16(s)} }}, {{ {h16(c)} }} }}," for a, n, k, s, c in g_av]
    h += [
        "};",
        "static const struct mp_site mp_lm[] = {      /* libmpr.so: file offsets in exact apply order */",
    ]
    h += [f"    {{ 0x{a:x}, {n}, {k}, {{ {h16(s)} }}, {{ {h16(c)} }} }}," for a, n, k, s, c in all_lm]
    h.append("};")
    HEADER_OUT.write_text("\n".join(h) + "\n", encoding="ascii")

    des = dict(
        design=NAME,
        build="a7r5_400",
        camera="A7R V (ILCE-7RM5), firmware 4.00",
        title="Scoped 3:2 NRT XML sidecar (AspectRatio/ImageSize) + Long-GOP XAVC S AVC level fix for open gate",
        status="OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE",
        artifact_sha256={"libmpr.so": LIBMPR_SHA256, "av-cam.bin": av_sha},
        cave_range=[hex(CAVE), hex(CAVE + len(cave))],
        rela_window=[hex(CAVE), hex(CAVE + CAVE_WINDOW)],
        hooks=[hex(HOOK_NRT)],
        hook_ret=hex(HOOK_NRT_RET),
        comb_row0=hex(COMB_ROW0),
        site_lvl_avc=hex(SITE_LVL_AVC),
        patches=patches,
        avcam_guards=[hex(AV_CLIP_GUARD), hex(AV_UNIT_GUARD)],
        restore="put back X20 (hook 0x252e40 FIRST, AVC level SECOND, cave LAST) or cold boot (battery out for 10 seconds)",
    )
    DESIGN_OUT.write_text(json.dumps(des, indent=1) + "\n", encoding="utf8")
    return cave, hook_nrt


def compile_libs():
    base_flags = [
        sys.executable, "-m", "ziglang", "cc", "-target", "aarch64-linux-gnu",
        "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared",
        "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fno-builtin",
        "-fno-asynchronous-unwind-tables", "-Wl,-soname,libJit.so",
        "-Wl,--no-undefined", "-Wl,-z,now", "-g0", "-s", "-Wl,-z,max-page-size=4096",
    ]
    built = {}
    for key, lvl in (("xml19", 19), ("xml20", 20)):
        out = HELPER_A7R5 / f"libJit_a7r5_{key}.so"
        subprocess.run(
            base_flags + [f"-DLEVEL={lvl}", '-DMP_H="expected_mp_xml3x2_a7r5_v1.h"',
                          "-DAVCAM_PHYS=0x401000000UL", "-I", str(HELPER),
                          str(HELPER / "readcheck.c"), "-o", str(out)],
            check=True, cwd=HELPER, capture_output=True,
        )
        built[key] = (out, hashlib.sha256(out.read_bytes()).hexdigest(), out.stat().st_size)
    return built


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--libmpr")
    ap.add_argument("--avcam")
    args = ap.parse_args()
    if args.libmpr:
        os.environ["A7RV_LIBMPR"] = args.libmpr
    if args.avcam:
        os.environ["A7RV_AVCAM"] = args.avcam
    lm, lm_p, av, _ = resolve_fw()
    cave, hook_nrt = generate(lm, lm_p, av)
    built = compile_libs()
    print(f"cave: {CAVE:#x}..{CAVE + len(cave):#x} ({len(cave)} B <= {CAVE_WINDOW} B .rela.dyn)")
    print(f"hook @ {HOOK_NRT:#x} -> {hook_nrt.hex()}; lvl_avc @ {SITE_LVL_AVC:#x}")
    for k, (p, sha, sz) in built.items():
        print(f"  {p.name:24s} {sz:6d} B  {sha}")


if __name__ == "__main__":
    main()
