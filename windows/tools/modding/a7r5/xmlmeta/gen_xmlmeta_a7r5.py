# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Based on Arcane Lantern's kit (https://github.com/ArcaneLantern): the MP-engine header format (helper/readcheck.c levels 19/20,
# MP_LM_ORDERED) and the NrtMetaWrapper::Init hook point and live-size test of the third-party PR #3 design xml3x2_a7r5_v1 (Maximapple,
# on ArcaneLantern/a7rv-open-gate-test). CHANGED here (sony-a7rv-dsq, 2026-12-08): our own design xmlmeta_a7r5_v1, written from scratch:
# aspectRatio="3:2" (aspect kept valid, marker 5, plus a second hook on the clip-XML aspect writer) instead of dropping the attribute; a
# different cave; no AVC level site.
"""Generate xmlmeta_a7r5_v1: the clip XML (Cxxxx M01.XML and the copy inside the MP4) says what an open-gate clip is.

Static/offline. Reads libmpr.so and av-cam.bin (A7R V 4.00) as data; writes the MP header and the design JSON.

  python -I gen_xmlmeta_a7r5.py <libmpr.so 4.00> <av-cam.bin 4.00>      (needs capstone)
  -> camera_tests/CT6_memory_read_check/helper/expected_mp_xmlmeta_a7r5_v1.h and modding/designs/xmlmeta_a7r5_v1.json
  K19 / K20 = helper/readcheck.c levels 19/20 with -DMP_H="expected_mp_xmlmeta_a7r5_v1.h" (helper_a7r5/build_a7r5_write.sh).

What changes in the XML of a NEW recording while the open gate's encoder step (L19, which sets g_videoParamComb[0] to 3840x2560) is
applied, for a recording whose wrapper says 3840x2160:
  <VideoLayout pixel="3840" numOfVerticalLine="2560" aspectRatio="3:2"/>     (stock: numOfVerticalLine="2160" aspectRatio="16:9")
Nothing else in the XML changes; nothing changes for any other size, or when L19 is not applied.

Two hooks, one cave (in .rela.dyn: dead after the loader has run; the same technique PR #3 uses, at a different address):
  A  NrtMetaWrapper::Init 0x252e40 -> cave A: as stock, except for an open-gate recording: width/height from the live combo, aspect enum
     5 with the aspect kept valid. Returns to 0x252e64 (the cave does the six stores 0x252e44..0x252e60 itself).
  B  the clip-XML aspect writer 0x247638 (enum -> std::string over the table at 0x3bb298) -> cave B: enum 5 gives "3:2" (built in the
     string's own SSO buffer: no call); anything else runs the stock function unchanged.
Why marker 5: the stock parser 0x24cf88 returns 5 for any string it does not know, so "3:2" parses back to 5 and an in-camera rewrite
while this step is applied writes "3:2" again. On a STOCK camera (after a cold boot) "3:2" parses to 5 and is handled as "no aspect"
(0x230054) or written back as "" (stock behaviour for any unknown aspect): no error path.
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

HERE = Path(__file__).resolve().parent
HELPER = HERE.parents[2] / "camera_tests/CT6_memory_read_check/helper"   # the MP header goes with the other step headers
DESIGNS = HERE.parents[1] / "designs"
NAME = "xmlmeta_a7r5_v1"
LIBMPR_SHA = "ba1aa289a142c2d0b41d0864a57a0d72a2c796de89c5caf215ebaf124143e9af"
AVCAM_SHA_PREFIX = "640740f3bbd7e20c"
LOAD0_END = 0x2E82A4
RELA_DYN = (0x547D8, 0x6EBA8)
PR3_CAVE = (0x69FB8, 0x6A018)                 # PR #3's cave: stay clear of it
CAVE = 0x6B000                                # ours, inside .rela.dyn
HOOK_A, RET_A = 0x252E40, 0x252E64            # NrtMetaWrapper::Init: ldrh w0,[x20,#0x5e] ... ; returns to ldr x0,[x22,#8]
HOOK_B, RET_B = 0x247638, 0x24763C            # clip-XML aspect enum -> std::string: stp x29,x30,[sp,#-0x20]!
COMB_ROW0 = 0x2D165C                          # g_videoParamComb[0] + 4: u16 w, u16 h (L19 writes h = 2560 at 0x2d165e)
MARK = 5                                      # aspect marker (see the docstring)
AV_GUARDS = (0x38AE28, 0x38CED4)              # read-only av-cam.bin guards (stock under L19 as well: L19 lists them as guards)
MP_AV_FIRST, MP_AV_BYTES = 0x38A000, 0x3000


# ------------------------------------------------------------------ hand encoders (each instruction is checked by capstone below)
def u32(x):
    return struct.pack("<I", x)


def b(pc, t):
    d = (t - pc) >> 2
    assert (t - pc) % 4 == 0 and -(1 << 25) <= d < (1 << 25)
    return u32(0x14000000 | (d & 0x3FFFFFF))


def bcond(pc, t, cond):                       # 1 = ne, 9 = ls
    d = (t - pc) >> 2
    assert -(1 << 18) <= d < (1 << 18)
    return u32(0x54000000 | ((d & 0x7FFFF) << 5) | cond)


def adrp(pc, page, rd):
    d = (page - (pc & ~0xFFF)) >> 12
    return u32(0x90000000 | ((d & 3) << 29) | (((d >> 2) & 0x7FFFF) << 5) | rd)


ldrh = lambda t, n, imm: u32(0x79400000 | (imm // 2) << 10 | n << 5 | t)
ldrw = lambda t, n, imm: u32(0xB9400000 | (imm // 4) << 10 | n << 5 | t)
strw = lambda t, n, imm: u32(0xB9000000 | (imm // 4) << 10 | n << 5 | t)
strx = lambda t, n, imm: u32(0xF9000000 | (imm // 8) << 10 | n << 5 | t)
strb = lambda t, n, imm: u32(0x39000000 | imm << 10 | n << 5 | t)
cmpw = lambda n, imm: u32(0x7100001F | imm << 10 | n << 5)
movzw = lambda d, imm, hw=0: u32(0x52800000 | hw << 21 | imm << 5 | d)
movzx = lambda d, imm: u32(0xD2800000 | imm << 5 | d)
movkw = lambda d, imm, hw: u32(0x72800000 | hw << 21 | imm << 5 | d)
lsr16 = lambda d, n: u32(0x53107C00 | n << 5 | d)
uxth = lambda d, n: u32(0x53003C00 | n << 5 | d)
movw = lambda d, s: u32(0x2A0003E0 | s << 16 | d)
movx = lambda d, s: u32(0xAA0003E0 | s << 16 | d)
addx = lambda d, n, imm: u32(0x91000000 | imm << 10 | n << 5 | d)
RET = u32(0xD65F03C0)
WZR = 31


def build(lm):
    A = CAVE
    done = A + 16 * 4
    cave_a = [
        ldrh(0, 20, 0x5E),                    # w0 = wrapper height (stock 0x252e40)
        ldrw(9, 20, 0x48),                    # w9 = wrapper aspect enum (stock 0x252e58)
        cmpw(0, 0x870), bcond(A + 12, done, 1),
        ldrh(8, 20, 0x5C), cmpw(8, 0xF00), bcond(A + 24, done, 1),
        adrp(A + 28, COMB_ROW0 & ~0xFFF, 10), ldrw(8, 10, COMB_ROW0 & 0xFFF),
        lsr16(10, 8), cmpw(10, 0x870), bcond(A + 44, done, 9),
        uxth(8, 8), strw(8, 29, 0x70),         # width := live combo width
        movw(0, 10),                          # height := live combo height
        movzw(9, MARK),                       # aspect := marker (written as "3:2" by cave B)
        # done: the six stores of 0x252e44..0x252e60, aspect valid = 1 as stock
        strb(WZR, 29, 0x80), strw(0, 29, 0x74), movzw(8, 1), strb(8, 29, 0x78), strb(WZR, 29, 0xA8),
        strw(WZR, 29, 0xAC), strw(9, 29, 0x7C),
        None,                                 # b RET_A (pc known below)
    ]
    cave_a[-1] = b(A + 4 * (len(cave_a) - 1), RET_A)
    B = A + 4 * len(cave_a)
    stock_b = B + 12 * 4
    cave_b = [
        ldrw(9, 0, 0), cmpw(9, MARK), bcond(B + 8, stock_b, 1),
        addx(9, 8, 0x10), strx(9, 8, 0),       # _M_p = the local buffer
        movzx(9, 3), strx(9, 8, 8),            # _M_string_length = 3
        movzw(9, 0x3A33), movkw(9, 0x32, 1), strw(9, 8, 0x10),   # "3:2\0"
        movx(0, 8), RET,                      # return the std::string (x0 = x8, as the stock function)
        lm[HOOK_B:HOOK_B + 4],                # stock: stp x29, x30, [sp, #-0x20]!
        b(B + 13 * 4, RET_B),
    ]
    cave = b"".join(cave_a) + b"".join(cave_b)
    return cave, B, b(HOOK_A, A), b(HOOK_B, B)


EXPECT = [
    "ldrh w0, [x20, #0x5e]", "ldr w9, [x20, #0x48]", "cmp w0, #0x870", "b.ne #DONE", "ldrh w8, [x20, #0x5c]", "cmp w8, #0xf00",
    "b.ne #DONE", "adrp x10, #0x2d1000", "ldr w8, [x10, #0x65c]", "lsr w10, w8, #0x10", "cmp w10, #0x870", "b.ls #DONE",
    "uxth w8, w8", "str w8, [x29, #0x70]", "mov w0, w10", "mov w9, #5", "strb wzr, [x29, #0x80]", "str w0, [x29, #0x74]",
    "mov w8, #1", "strb w8, [x29, #0x78]", "strb wzr, [x29, #0xa8]", "str wzr, [x29, #0xac]", "str w9, [x29, #0x7c]", "b #0x252e64",
    "ldr w9, [x0]", "cmp w9, #5", "b.ne #STOCK", "add x9, x8, #0x10", "str x9, [x8]", "mov x9, #3", "str x9, [x8, #8]",
    "mov w9, #0x3a33", "movk w9, #0x32, lsl #16", "str w9, [x8, #0x10]", "mov x0, x8", "ret", "stp x29, x30, [sp, #-0x20]!",
    "b #0x24763c",
]


def main(lm_path, av_path):
    lm, av = Path(lm_path).read_bytes(), Path(av_path).read_bytes()
    assert hashlib.sha256(lm).hexdigest() == LIBMPR_SHA, "not libmpr.so 4.00"
    assert hashlib.sha256(av).hexdigest().startswith(AVCAM_SHA_PREFIX), "not av-cam.bin 4.00"
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    # the stock code the hooks replace or replay
    stock_a = [f"{i.mnemonic} {i.op_str}" for i in md.disasm(lm[HOOK_A:RET_A + 4], HOOK_A)]
    assert stock_a == ["ldrh w0, [x20, #0x5e]", "strb wzr, [x29, #0x80]", "str w0, [x29, #0x74]", "mov w0, #1",
                       "strb wzr, [x29, #0xa8]", "strb w0, [x29, #0x78]", "ldr w0, [x20, #0x48]", "str wzr, [x29, #0xac]",
                       "str w0, [x29, #0x7c]", "ldr x0, [x22, #8]"], stock_a
    stock_b = [f"{i.mnemonic} {i.op_str}" for i in md.disasm(lm[HOOK_B:HOOK_B + 24], HOOK_B)]
    assert stock_b[:6] == ["stp x29, x30, [sp, #-0x20]!", "add x1, x8, #0x10", "mov x29, sp", "str x19, [sp, #0x10]",
                           "mov x19, x8", "stp x1, xzr, [x8]"], stock_b
    assert struct.unpack_from("<HH", lm, COMB_ROW0) == (3840, 2160)
    assert RELA_DYN[0] <= CAVE and not (CAVE < PR3_CAVE[1] and PR3_CAVE[0] < CAVE + 0x100)

    cave, cave_b_at, hook_a, hook_b = build(lm)
    assert CAVE + len(cave) <= RELA_DYN[1] and len(cave) <= 0x100
    got = [f"{i.mnemonic} {i.op_str}".strip() for i in md.disasm(cave, CAVE)]
    done, stock = CAVE + 16 * 4, cave_b_at + 12 * 4
    want = [w.replace("#DONE", "#%#x" % done).replace("#STOCK", "#%#x" % stock) for w in EXPECT]
    assert got == want, "\n".join("%s | %s" % p for p in zip(got, want) if p[0] != p[1])
    assert [f"{i.mnemonic} {i.op_str}" for i in md.disasm(hook_a, HOOK_A)] == ["b #%#x" % CAVE]
    assert [f"{i.mnemonic} {i.op_str}" for i in md.disasm(hook_b, HOOK_B)] == ["b #%#x" % cave_b_at]
    assert lm[CAVE:CAVE + 0x100] != b"\0" * 0x100        # .rela.dyn records, not padding: shows it is the file's own table

    # ---- the MP header (readcheck.c levels 19/20): guards (kind 0) and sites (kind 1) in apply order: cave, then the hooks
    def entry(off, n, kind, new=b""):
        return (off, n, kind, lm[off:off + n] if kind is not None else None, new)
    lm_tab = [(0, 16, 0, lm[0:16], b"")]
    for g in (CAVE - 16, CAVE + 0x100, HOOK_A - 16, HOOK_A + 4, HOOK_A + 20, HOOK_B - 16, HOOK_B + 4):
        lm_tab.append((g, 16, 0, lm[g:g + 16], b""))      # 0x252e44..0x252e63: the instructions cave A replays must be stock
    sites = []
    for o in range(0, len(cave), 16):
        n = min(16, len(cave) - o)
        sites.append((CAVE + o, n, 1, lm[CAVE + o:CAVE + o + n], cave[o:o + n]))
    sites.append((HOOK_A, 4, 1, lm[HOOK_A:HOOK_A + 4], hook_a))
    sites.append((HOOK_B, 4, 1, lm[HOOK_B:HOOK_B + 4], hook_b))
    for go, gn, *_ in lm_tab[1:]:
        for so, sn, *_ in sites:
            assert not (go < so + sn and so < go + gn), "guard overlaps a site"
    assert max(o + n for o, n, *_ in lm_tab + sites) <= LOAD0_END
    lm_tab += sites
    av_tab = [(g, 16, 0, av[g:g + 16], b"") for g in AV_GUARDS]
    for g, *_ in av_tab:
        assert MP_AV_FIRST <= g and g + 16 <= MP_AV_FIRST + MP_AV_BYTES

    hx = lambda bb: ", ".join("0x%02x" % x for x in bb.ljust(16, b"\0"))
    h = ["/* Generated by modding/a7r5/xmlmeta/gen_xmlmeta_a7r5.py (2026-12-08) from libmpr.so %s... (A7R V 4.00). Do not edit. */" % LIBMPR_SHA[:16],
         "/* SPDX-License-Identifier: GPL-3.0-only. Based on Arcane Lantern's kit (https://github.com/ArcaneLantern): format of helper/readcheck.c. */",
         "/* kind 1: a site of the design; kind 0: a guard, bytes that must be as in the file. MP_LM_ORDERED: apply = cave first, hooks last. */",
         '#define MP_DESIGN "%s"' % NAME, "#define MP_LM_ORDERED 1",
         "#define MP_AV_FIRST %#xUL" % MP_AV_FIRST, "#define MP_AV_BYTES %#xUL" % MP_AV_BYTES,
         "struct mp_site { u32 off; u8 len; u8 kind; u8 stock[16]; u8 changed[16]; };",
         "static const struct mp_site mp_av[] = {      /* av-cam.bin: read-only guards */"]
    h += ["    { %#x, %d, %d, { %s }, { %s } }," % (o, n, k, hx(s), hx(c)) for o, n, k, s, c in av_tab]
    h += ["};", "static const struct mp_site mp_lm[] = {      /* libmpr.so: file offsets, in apply order */"]
    h += ["    { %#x, %d, %d, { %s }, { %s } }," % (o, n, k, hx(s), hx(c)) for o, n, k, s, c in lm_tab]
    h.append("};")
    (HELPER / ("expected_mp_%s.h" % NAME)).write_text("\n".join(h) + "\n", encoding="ascii")

    design = {
        "design": NAME, "build": "a7r5_400", "camera": "A7R V (ILCE-7RM5), firmware 4.00", "status": "Ran on an A7R V 4.00 (2026-12-09); built and emulated offline first",
        "title": "Clip XML says what an open-gate clip is: VideoLayout numOfVerticalLine 2560 and aspectRatio 3:2",
        "credit": "Based on Arcane Lantern's kit (https://github.com/ArcaneLantern, GPL-3.0-only) and the hook point of PR #3 xml3x2_a7r5_v1",
        "artifact_sha256": {"libmpr.so": LIBMPR_SHA, "av-cam.bin": hashlib.sha256(av).hexdigest()},
        "cave": [hex(CAVE), hex(CAVE + len(cave))], "cave_b": hex(cave_b_at), "hooks": {"A_init": hex(HOOK_A), "B_aspect_writer": hex(HOOK_B)},
        "returns": {"A": hex(RET_A), "B": hex(RET_B)}, "comb_row0": hex(COMB_ROW0), "aspect_marker": MARK,
        "sites": [{"off": hex(o), "len": n, "old": s.hex(), "new": c.hex()} for o, n, k, s, c in sites],
        "guards": {"libmpr.so": [hex(o) for o, n, k, s, c in lm_tab if k == 0], "av-cam.bin": [hex(g) for g in AV_GUARDS]},
        "restore": "K20 puts back (hooks first, cave last) or a cold boot",
        "not_changed": ["videoCodec (no 3840x2560 entry in the clip-XML codec table; see HANDOFF)", "MEDIAPRO.XML aspectRatio",
                        "the HEVC level in the bitstream"],
    }
    (DESIGNS / ("%s.json" % NAME)).write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")
    print("cave %#x..%#x (%d bytes), cave B at %#x; hooks %#x -> %s, %#x -> %s; %d lm entries (%d sites), %d av guards"
          % (CAVE, CAVE + len(cave), len(cave), cave_b_at, HOOK_A, hook_a.hex(), HOOK_B, hook_b.hex(), len(lm_tab), len(sites), len(av_tab)))
    for line in got:
        print("   ", line)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
