#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Based on Arcane Lantern's work (https://github.com/ArcaneLantern): AL's PB header format (readcheck.c levels 36/37/38) and the FX2 kit's
# s4khevc (fx2-open-gate-test, hevc25p.md: XAVC S 4K 25p 4:2:2 10-bit records HEVC), ported to the A7R V.
"""Write hevc25p_a7r5_v1: XAVC S 4K 4:2:2 10-bit records HEVC (the XAVC HS 4K stream) instead of AVC.

  python -I gen_hevc25p_a7r5.py <stock appFw.so 4.00>
  (writes camera_tests/CT6_memory_read_check/helper/expected_pb_hevc25p_a7r5_v1.h and modding/designs/hevc25p_a7r5_v1.json)

Why: on a camera set to PAL the A7R V offers XAVC HS 4K at 50p only, so there is no HEVC at 25p (and no open gate in HEVC there: the open
gate's sensor read does not fit 50p). XAVC S 4K offers 25p. The FX2 kit made XAVC S 4K 25p 4:2:2 10-bit record HEVC by changing the
VideoParamComb (VPC) the camera application picks for that file format; the A7R V's application has the same switch.

The A7R V's appFw.so 4.00 (stripped; found from its calls into libmpr):
  record path   the movieRecParam builder 0x358a370 (it calls mpr::SetMovieRecParam at 0x358aec4): the file-format switch picks the VPC from
                [x28+0x24] (0 = 4:2:0 8-bit, 1 = 4:2:2 10-bit):  XAVC HS 4K 5 / 7 (0x358a848 / 0x358a850),  XAVC S 4K 0 / 2 (0x358a878 str wzr /
                0x358a880 mov w0,#2),  XAVC S HD w2 / 3.  Site R: 0x358a880  mov w0,#2 -> mov w0,#7
  status path   the parameter converter 0x3584a08, called before mpr::GetMovieRecStatus (0x35865e4) and mpr::GetMovieRemain (0x3586c4c): the
                same choice, XAVC HS 4K 4:2:2 0x3584bfc mov w0,#7, XAVC S 4K 4:2:2 0x3584d50 mov w0,#2 (4:2:0 0x3584d80 str wzr).
                Site S: 0x3584d50  mov w0,#2 -> mov w0,#7   (the FX2 needed both: with the record path alone REC took several presses to stop)
In libmpr.so VPC 7 is VPC 2 with HEVC for AVC: the same resolution, colour format, bit depth, chroma, GOP and aspect (emu_hevc25p_a7r5.py
runs libmpr's own getters). The encoder (av-cam.bin) then needs an HEVC 4:2:2 10-bit 3840x2160 descriptor at the frame rate and bit-rate
class of the request: 25p 140M is descriptor 428, which the open gate's encoder step (L19) also makes 3840x2560.

Order: R then S on apply (pb_s0 order), S then R on put back (readcheck.c walks seg0 backwards). The guards are the surrounding words of
both switches (the XAVC HS 4K 5/7 pair of each, so the sites are proven to be in the format switch), checked before anything is written.
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[2]
OUT_H = TOOLS / "camera_tests/CT6_memory_read_check/helper/expected_pb_hevc25p_a7r5_v1.h"
OUT_J = TOOLS / "modding/designs/hevc25p_a7r5_v1.json"
DESIGN = "hevc25p_a7r5_v1"
STOCK_SHA = "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"
MOV_W0_2, MOV_W0_7 = 0x52800040, 0x528000E0

SITE_R, SITE_S = 0x358A880, 0x3584D50
# (address, words as in the stock file, what they are): checked here, and the guards of the header are cut from these runs
RUNS = [
    (0x358A848, [0x528000A0, 0x17FFFFEA, 0x528000E0, 0x17FFFFE8],
     "record path: XAVC HS 4K  mov w0,#5 ; b 0x358a7f4 ; mov w0,#7 ; b 0x358a7f4"),
    (0x358A858, [0xB9402780, 0x340000E0, 0x7100041F, 0x540000E0],
     "record path: XAVC S 4K  ldr w0,[x28,#0x24] ; cbz w0,0x358a878 ; cmp w0,#1 ; b.eq 0x358a880"),
    (0x358A878, [0xB90473BF, 0x17FFFFDF],
     "record path: XAVC S 4K 4:2:0  str wzr,[x29,#0x470] ; b 0x358a7f8"),
    (0x358A884, [0x17FFFFDC],
     "record path: after site R  b 0x358a7f4 (str w0,[x29,#0x470])"),
    (0x3584BF4, [0xB9400C00, 0xB9000280, 0x528000E0, 0x1400000A],
     "status path: XAVC HS 4K 4:2:2  ldr w0,[x0,#0xc] ; str w0,[x20] ; mov w0,#7 ; b 0x3584c28"),
    (0x3584D44, [0x97FFFF23, 0xB9400C00, 0xB9000280],
     "status path: XAVC S 4K 4:2:2  bl 0x35849d0 ; ldr w0,[x0,#0xc] ; str w0,[x20]"),
    (0x3584D54, [0xB9000260, 0x2A1B03F7, 0x17FFFF75],
     "status path: after site S  str w0,[x19] ; mov w23,w27 ; b 0x3584b30"),
    (0x3584D78, [0xB9400C00, 0xB9000280, 0xB900027F],
     "status path: XAVC S 4K 4:2:0  ldr w0,[x0,#0xc] ; str w0,[x20] ; str wzr,[x19]"),
]
SITES = [(SITE_R, "record path (movieRecParam builder 0x358a370): XAVC S 4K 4:2:2 10-bit -> VPC 7 (HEVC) instead of 2 (AVC)"),
         (SITE_S, "status path (converter 0x3584a08, before GetMovieRecStatus / GetMovieRemain): the same VPC 2 -> 7")]


def b16(b):
    b = bytes(b) + bytes(16 - len(b))
    return "{ " + ", ".join("0x%02x" % x for x in b) + " }"


def relocated_targets(stock):
    """Every address a .rela.dyn entry writes (a site must not be one)."""
    shoff, shentsize, shnum, shstrndx = struct.unpack_from("<QHHH", stock, 0x28)[0], *struct.unpack_from("<HHH", stock, 0x3A)
    sh = [struct.unpack_from("<IIQQQQIIQQ", stock, shoff + i * shentsize) for i in range(shnum)]
    names = sh[shstrndx]
    name = lambda s: stock[names[4] + s[0]:stock.index(b"\0", names[4] + s[0])].decode()
    out = set()
    for s in sh:
        if name(s) in (".rela.dyn", ".rela.plt"):
            for off in range(s[4], s[4] + s[5], 24):
                out.add(struct.unpack_from("<Q", stock, off)[0])
    return out


def build(stock):
    assert hashlib.sha256(stock).hexdigest() == STOCK_SHA, "not the stock appFw.so 4.00"
    words = lambda a, n: list(struct.unpack_from("<%dI" % n, stock, a))
    for a, w, what in RUNS:
        assert words(a, len(w)) == w, "stock words differ at %#x (%s)" % (a, what)
    for a, _ in SITES:
        assert words(a, 1) == [MOV_W0_2], "site %#x is not mov w0,#2" % a
    rel = relocated_targets(stock)
    for a, _ in SITES:
        assert not any(a - 7 <= t <= a + 3 for t in rel), "site %#x is a relocation target" % a
    # text segment: file offset == virtual address, read-execute
    phoff, phentsize, phnum = struct.unpack_from("<Q", stock, 0x20)[0], *struct.unpack_from("<HH", stock, 0x36)
    loads = [struct.unpack_from("<IIQQQQQQ", stock, phoff + i * phentsize) for i in range(phnum)]
    seg0 = next(p for p in loads if p[0] == 1 and p[2] == 0)
    assert seg0[3] == 0 and seg0[1] & 1 and not seg0[1] & 2, "segment 0 is not r-x at virtual address 0"
    assert all(a + 4 <= seg0[5] for a, _ in SITES)

    s0 = [(0x0, 16, 0, stock[0:16], b"")]                  # AL's ELF-header guard (every PB design carries it)
    for a, w, _ in RUNS:                                    # the guards: every checked run, cut in 16-byte entries
        raw = struct.pack("<%dI" % len(w), *w)
        for p in range(0, len(raw), 16):
            s0.append((a + p, len(raw[p:p + 16]), 0, raw[p:p + 16], b""))
    for a, _ in SITES:                                      # the sites last, R before S (apply order)
        s0.append((a, 4, 1, struct.pack("<I", MOV_W0_2), struct.pack("<I", MOV_W0_7)))
    seen = sorted((va, va + ln) for va, ln, *_ in s0)
    assert all(seen[i][1] <= seen[i + 1][0] for i in range(len(seen) - 1)), "overlapping entries"
    assert len(s0) <= 32

    body = ["static const struct pb_site pb_s0[%d] = {       /* the mapping with file offset 0: virtual address = file offset; apply order */" % len(s0)]
    body += ["    { %#x, %d, %d, %s, %s }," % (va, ln, k, b16(o[:ln]), b16(n[:ln])) for va, ln, k, o, n in s0]
    body += ["};",
             "static const struct pb_site pb_ds[1] = {",
             "    { 0, 0, 0, { 0 }, { 0 } },          /* none: PB_N_DS is 0 */",
             "};",
             "static const volatile u32 pb_ds_foff[1] = { 0 };",
             "static const struct pb_ptr pb_ptr[1] = {",
             "    { 0, 0, 0, 0 },          /* none: PB_N_PTR is 0 */",
             "};",
             "static const volatile struct pb_treev pb_trees[1] = {",
             "    { 0, 0, 0, 0 },          /* none: PB_N_TREE is 0 */",
             "};",
             "#define PB_BLOCK_BYTES 0UL",
             "static const u8 pb_block[1] = {",
             "    0,",
             "};"]
    build_id = hashlib.sha256("\n".join(body).encode()).hexdigest()[:32]
    head = ["/* Generated by gen_hevc25p_a7r5.py from stock appFw.so %s... (a7r5_400). Do not edit. */" % STOCK_SHA[:16],
            "/* SPDX-License-Identifier: GPL-3.0-only. Based on Arcane Lantern's work <https://github.com/ArcaneLantern>: AL's PB header format and",
            " * the FX2 kit's s4khevc, ported to the A7R V. kind 1: a site of the design; kind 0: a guard, bytes that must be as in the file. */",
            '#define PB_DESIGN "%s"' % DESIGN,
            '#define PB_LIB "appFw.so"',
            '#define PB_BUILD "%s"' % build_id,
            "#define PB_N_S0 %d" % len(s0),
            "#define PB_N_DS 0",
            "#define PB_N_PTR 0",
            "#define PB_N_TREE 0"]
    header = "\n".join(head + body) + "\n"

    design = {
        "design": DESIGN, "build": "a7r5_400", "camera": "Sony A7R V (ILCE-7RM5) 4.00", "generated_by": "modding/a7r5/hevc25p/gen_hevc25p_a7r5.py",
        "ported_from": "the FX2 kit's s4khevc (fx2-open-gate-test, windows/tools/camera_tests/CT6_memory_read_check/hevc25p.md)",
        "library": "appFw.so", "build_id": build_id, "artifact_sha256": {"appFw.so": STOCK_SHA},
        "what": "XAVC S 4K 4:2:2 10-bit records HEVC (VideoParamComb 7, the XAVC HS 4K 4:2:2 stream) instead of AVC (VPC 2), at every frame rate "
                "of that setting. For PAL 25p, where Sony offers XAVC HS 4K at 50p only.",
        "patches": [{"binary": "appFw.so", "kind": "VPC", "file_off": "%#x" % a, "va": "%#x" % a, "old": "40008052", "new": "e0008052",
                     "code": True, "old_asm": "mov w0, #2", "new_asm": "mov w0, #7", "note": n} for a, n in SITES],
        "guards": [{"va": "%#x" % a, "words": ["%08x" % x for x in w], "what": what} for a, w, what in RUNS],
        "apply_order": ["%#x" % a for a, _ in SITES], "putback_order": ["%#x" % a for a, _ in reversed(SITES)],
        "while_applied": [
            "XAVC S 4K 4:2:2 10-bit records an HEVC (XAVC HS) file at the menu's bit rate; 4:2:0 8-bit and every other format are not changed",
            "the encoder needs an HEVC 4:2:2 3840x2160 descriptor at that frame rate and bit rate: the menu's XAVC S 4K 4:2:2 rates are covered "
            "(23.98p 100M, 25p 140M, 29.97p 140M, 50p / 59.94p 200M); a bit rate without one is refused when recording starts (emu_hevc25p_a7r5.py lists them)",
            "with the open gate (L19) 25p 140M records 3840x2560 HEVC (descriptor 428 is one of L19's)"],
        "status": "Ran on an A7R V 4.00 set to PAL (2026-12-09); built and emulated offline first (emu_hevc25p_a7r5.py).",
    }
    return header, design, build_id, s0


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    stock = Path(sys.argv[1]).read_bytes()
    header, design, build_id, s0 = build(stock)
    OUT_H.write_text(header, encoding="ascii")
    OUT_J.write_text(json.dumps(design, indent=1) + "\n", encoding="utf8")
    print("%s: seg0 %d (guards %d, sites %d)  build %s" % (OUT_H.name, len(s0), sum(1 for s in s0 if s[2] == 0), sum(1 for s in s0 if s[2] == 1), build_id))
    print("%s written" % OUT_J.name)


if __name__ == "__main__":
    main()
