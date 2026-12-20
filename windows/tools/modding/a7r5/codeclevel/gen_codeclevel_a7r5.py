# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Based on Arcane Lantern's kit (https://github.com/ArcaneLantern): the MP-engine header format (helper/readcheck.c levels 19/20,
# MP_LM_ORDERED), the CalcCodecLevel analysis of modding/a7r5/mp4_meta_sites.py (level label 0x2225b8), and the AVC level site
# (b.eq -> b.hs) of the L2-lvl-avc sites in the FX30 / ZV-E1 contributions and the third-party PR #3 (xml3x2_a7r5_v1, 0x2225f4).
# CHANGED here (sony-a7rv-dsq, 2026-12-09): our own design codeclevel_a7r5_v1. The HEVC side is new: the other bodies' one-word
# b.eq -> b.hs at the 2160 compare would also send 8K (4320 rows) into the 2160 path on the A7R V, so the HEVC fix is a one-word hook
# on the default return and a 24-byte cave instead.
"""Generate codeclevel_a7r5_v1: the level in the MP4 codec configuration (avcC / hvcC) of an open-gate clip is the 4K one.

Static/offline. Reads libmpr.so and av-cam.bin (A7R V 4.00) as data; writes the MP header and the design JSON.

  python -I gen_codeclevel_a7r5.py <libmpr.so 4.00> <av-cam.bin 4.00>      (needs capstone)
  -> camera_tests/CT6_memory_read_check/helper/expected_mp_codeclevel_a7r5_v1.h and modding/designs/codeclevel_a7r5_v1.json
  Q19 / Q20 = helper/readcheck.c levels 19/20 with -DMP_H="expected_mp_codeclevel_a7r5_v1.h" (helper_a7r5/build_a7r5_write.sh).

CalcCodecLevel (libmpr.so 0x2225b8; the A7 IV's 0x222714 - 0x15c) gives the level of the MP4 track config by codec, height
(config +0x28, which L19 sets to 2560), frame rate (+0x20, 16.16) and bit rate (+0x10, kb/s):
  AVC (Long GOP)  1080 -> 4.0 .. 4.2; 2160 -> 5.1 / 5.2 (50, 59.94p) / 6.0 (100, 119.88p); any other height -> 4.0 (0x28)
  HEVC            1080 -> 4.0 / 4.1; 2160 -> 5.0 / 5.1 (50, 59.94p) / 5.2 (100, 119.88p); 4320 -> 6.0 / 6.1; any other -> 4.1 (0x7b)
So an open-gate clip (3840 x 2560) says level 4.1 in its hvcC (4.0 in its avcC) while the bitstream's own SPS says 5.0 (HEVC, all
clips run so far). With this design a 3840 x 2560 clip gets the 2160 path's levels: hvcC 5.0 / 5.1 / 5.2, the SPS's; avcC 5.1 / 5.2 / 6.0.

  AVC   0x2225f4  b.eq 0x222678 -> b.hs 0x222678   (height >= 2160 takes the 2160 path; the A7R V has no 8K AVC)
  HEVC  0x222830  mov w0, #0x7b -> b CAVE          (the default return: reached for a height not 1080 / 2160 / 4320, and for 1080 at a
                                                    frame rate the 1080 path does not list)
        CAVE      ldrh w2, [x1, #0x28]; cmp w2, #0x870; b.ls +8; b 0x2227c8 (the 2160 path); mov w0, #0x7b; ret
                  (height > 2160 and not 4320, which was taken before: the 2160 path; anything else: the stock 4.1, the stock return.
                  w2 is free there: the stock code sets it before each use. A conditional branch reaches +-1 MiB only, hence b.ls over b.)
Every stock size (480, 720, 1080, 2160, 4320) keeps its level; both writes that change behaviour are one aligned word (atomic), the cave
is written before the hook (MP_LM_ORDERED). The level is a label: the encoder and the bitstream are not touched.
Strictly 3840 x 2560 (9,830,400 luma samples) is above level 5.x's MaxLumaPs (8,912,896) and AVC 5.1/5.2's MaxFS; level 6.0 would be the
standard's answer. The design copies the 2160 path (Sony's own 4K levels) so that the hvcC matches the SPS the encoder writes.
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM

HERE = Path(__file__).resolve().parent
HELPER = HERE.parents[2] / "camera_tests/CT6_memory_read_check/helper"
DESIGNS = HERE.parents[1] / "designs"
NAME = "codeclevel_a7r5_v1"
LIBMPR_SHA = "ba1aa289a142c2d0b41d0864a57a0d72a2c796de89c5caf215ebaf124143e9af"
AVCAM_SHA_PREFIX = "640740f3bbd7e20c"
LOAD0_END = 0x2E82A4
RELA_DYN = (0x547D8, 0x6EBA8)
TAKEN = [(0x69FB8, 0x6A018, "PR #3 xml3x2 cave"), (0x6AFF0, 0x6B110, "xmlmeta_a7r5_v1 cave and its guards")]
FUNC = (0x2225B8, 0x222838)                   # CalcCodecLevel
AVC_SITE, AVC_TARGET = 0x2225F4, 0x222678
HOOK, HEVC_2160 = 0x222830, 0x2227C8
CAVE = 0x6B200                                # inside .rela.dyn (dead after the loader: the technique xmlmeta_a7r5_v1 uses)
AV_GUARDS = (0x38AE28, 0x38CED4)              # read-only av-cam.bin guards (as xmlmeta_a7r5_v1; stock under L19 as well)
MP_AV_FIRST, MP_AV_BYTES = 0x38A000, 0x3000


def u32(x):
    return struct.pack("<I", x)


def b(pc, t):
    d = (t - pc) >> 2
    assert (t - pc) % 4 == 0 and -(1 << 25) <= d < (1 << 25)
    return u32(0x14000000 | (d & 0x3FFFFFF))


def bcond(pc, t, cond):                       # 0 eq, 2 hs, 8 hi
    d = (t - pc) >> 2
    assert (t - pc) % 4 == 0 and -(1 << 18) <= d < (1 << 18)
    return u32(0x54000000 | ((d & 0x7FFFF) << 5) | cond)


ldrh = lambda t, n, imm: u32(0x79400000 | (imm // 2) << 10 | n << 5 | t)
cmpw = lambda n, imm: u32(0x7100001F | imm << 10 | n << 5)
movzw = lambda d, imm: u32(0x52800000 | imm << 5 | d)
RET = u32(0xD65F03C0)


def build():
    """(cave bytes, AVC word, hook word)"""
    # b.hi reaches only +-1 MiB and the 2160 path is ~1.8 MiB away: b.ls over an unconditional branch instead
    cave = [ldrh(2, 1, 0x28), cmpw(2, 0x870), bcond(CAVE + 8, CAVE + 16, 9), b(CAVE + 12, HEVC_2160), movzw(0, 0x7B), RET]
    return b"".join(cave), bcond(AVC_SITE, AVC_TARGET, 2), b(HOOK, CAVE)


EXPECT_CAVE = ["ldrh w2, [x1, #0x28]", "cmp w2, #0x870", "b.ls #0x6b210", "b #0x2227c8", "mov w0, #0x7b", "ret"]


def main(lm_path, av_path):
    lm, av = Path(lm_path).read_bytes(), Path(av_path).read_bytes()
    assert hashlib.sha256(lm).hexdigest() == LIBMPR_SHA, "not libmpr.so 4.00"
    assert hashlib.sha256(av).hexdigest().startswith(AVCAM_SHA_PREFIX), "not av-cam.bin 4.00"
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    dis = lambda off, n: [f"{i.mnemonic} {i.op_str}".strip() for i in md.disasm(lm[off:off + n], off)]
    # the stock code this design reads or replaces
    assert dis(0x2225E4, 24) == ["ldrh w0, [x1, #0x28]", "cmp w0, #0x438", "b.eq #0x222600", "cmp w0, #0x870", "b.eq #0x222678",
                                 "mov w0, #0x28"], dis(0x2225E4, 24)
    assert dis(0x222748, 24) == ["ldrh w0, [x1, #0x28]", "cmp w0, #0x870", "b.eq #0x2227c8", "mov w2, #0x10e0", "cmp w0, w2",
                                 "b.eq #0x2227a4"], dis(0x222748, 24)
    assert dis(0x2227C8, 8) == ["ldr w0, [x1, #0x20]", "mov w1, #0xf0a6"]          # the 2160 path reads x1 first: x1 must be the config
    assert dis(HOOK, 8) == ["mov w0, #0x7b", "b #0x222708"] and dis(0x222708, 4) == ["ret"]
    # every branch into the default return comes before x1 is overwritten (0x222788 loads the bit rate into w1)
    into = [i.address for i in md.disasm(lm[FUNC[0]:FUNC[1]], FUNC[0]) if i.op_str in ("#%#x" % HOOK, "#%#x" % (HOOK + 4))]
    assert into == [0x222764, 0x222784], [hex(x) for x in into]
    assert RELA_DYN[0] <= CAVE - 16 and CAVE + 0x30 <= RELA_DYN[1]
    for lo, hi, what in TAKEN:
        assert not (CAVE - 16 < hi and lo < CAVE + 0x30), "cave meets " + what

    cave, avc_word, hook = build()
    assert dis_bytes(md, cave, CAVE) == EXPECT_CAVE, dis_bytes(md, cave, CAVE)
    assert dis_bytes(md, avc_word, AVC_SITE) == ["b.hs #%#x" % AVC_TARGET]
    assert dis_bytes(md, hook, HOOK) == ["b #%#x" % CAVE]
    assert lm[CAVE:CAVE + len(cave)] != b"\0" * len(cave)      # .rela.dyn records, not padding

    # ---- the MP header: guards (kind 0) and sites (kind 1), lm in apply order: the cave, the AVC word, the hook last
    lm_tab = [(0, 16, 0, lm[0:16], b"")]
    for g in (CAVE - 16, CAVE + 0x20, AVC_SITE - 16, AVC_SITE + 4, HOOK - 16, HOOK + 4, 0x222748, HEVC_2160):
        lm_tab.append((g, 16, 0, lm[g:g + 16], b""))
    sites = [(CAVE, 16, 1, lm[CAVE:CAVE + 16], cave[:16]), (CAVE + 16, 8, 1, lm[CAVE + 16:CAVE + 24], cave[16:24]),
             (AVC_SITE, 4, 1, lm[AVC_SITE:AVC_SITE + 4], avc_word), (HOOK, 4, 1, lm[HOOK:HOOK + 4], hook)]
    assert len(cave) == 24
    for go, gn, *_ in lm_tab[1:]:
        for so, sn, *_ in sites:
            assert not (go < so + sn and so < go + gn), "guard %#x overlaps site %#x" % (go, so)
    assert max(o + n for o, n, *_ in lm_tab + sites) <= LOAD0_END
    lm_tab += sites
    av_tab = [(g, 16, 0, av[g:g + 16], b"") for g in AV_GUARDS]
    for g, *_ in av_tab:
        assert MP_AV_FIRST <= g and g + 16 <= MP_AV_FIRST + MP_AV_BYTES

    hx = lambda bb: ", ".join("0x%02x" % x for x in bb.ljust(16, b"\0"))
    h = ["/* Generated by modding/a7r5/codeclevel/gen_codeclevel_a7r5.py (2026-12-09) from libmpr.so %s... (A7R V 4.00). Do not edit. */" % LIBMPR_SHA[:16],
         "/* SPDX-License-Identifier: GPL-3.0-only. Based on Arcane Lantern's kit (https://github.com/ArcaneLantern): format of helper/readcheck.c. */",
         "/* kind 1: a site of the design; kind 0: a guard, bytes that must be as in the file. MP_LM_ORDERED: apply = cave first, hook last. */",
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
        "title": "MP4 codec level (avcC / hvcC) of a 3840x2560 clip: the 4K (2160) levels instead of the fallback 4.1 / 4.0",
        "credit": "Based on Arcane Lantern's kit (https://github.com/ArcaneLantern, GPL-3.0-only); AVC site as the L2-lvl-avc sites of the FX30 / ZV-E1 "
                  "contributions and the third-party PR #3",
        "artifact_sha256": {"libmpr.so": LIBMPR_SHA, "av-cam.bin": hashlib.sha256(av).hexdigest()},
        "function": "CalcCodecLevel %#x..%#x" % FUNC,
        "avc_site": {"off": hex(AVC_SITE), "old": lm[AVC_SITE:AVC_SITE + 4].hex(), "new": avc_word.hex(), "asm": "b.eq -> b.hs %#x" % AVC_TARGET},
        "hevc_hook": {"off": hex(HOOK), "old": lm[HOOK:HOOK + 4].hex(), "new": hook.hex(), "asm": "mov w0, #0x7b -> b %#x" % CAVE},
        "cave": {"off": hex(CAVE), "len": len(cave), "old": lm[CAVE:CAVE + len(cave)].hex(), "new": cave.hex(), "asm": EXPECT_CAVE},
        "levels_3840x2560": {"hevc": "5.0 (150) at <= 30p, 5.1 (153) at 50/59.94p, 5.2 (156) at 100/119.88p; stock 4.1 (123)",
                             "avc_long_gop": "5.1 (51) at <= 30p, 5.2 (52) at 50/59.94p, 6.0 (60) at 100/119.88p; stock 4.0 (40)"},
        "unchanged": "every stock height (480, 720, 1080, 2160, 4320), XAVC S-I (its level is by bit rate), the encoder and the bitstream",
        "guards": {"libmpr.so": [hex(o) for o, n, k, s, c in lm_tab if k == 0], "av-cam.bin": [hex(g) for g in AV_GUARDS]},
        "restore": "Q20 puts back (hook first, cave last) or a cold boot",
    }
    (DESIGNS / ("%s.json" % NAME)).write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")
    print("cave %#x..%#x (%d bytes); AVC %#x -> %s; hook %#x -> %s; %d lm entries (%d sites), %d av guards"
          % (CAVE, CAVE + len(cave), len(cave), AVC_SITE, avc_word.hex(), HOOK, hook.hex(), len(lm_tab), len(sites), len(av_tab)))
    for line in EXPECT_CAVE:
        print("   ", line)


def dis_bytes(md, code, at):
    return [f"{i.mnemonic} {i.op_str}".strip() for i in md.disasm(code, at)]


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
