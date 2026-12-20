#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Based on Arcane Lantern's work (https://github.com/ArcaneLantern): the A7R V kit's encoder analysis (build_ogfile.py, run_ogfile_emu_a7r5.py)
# and the FX2 kit's s4khevc.
"""Check hevc25p_a7r5_v1 on the A7R V's own 4.00 code and tables, stock against changed. Offline: nothing here touches a camera.

  python -I emu_hevc25p_a7r5.py <appFw.so> <libmpr.so> <av-cam.bin>      (the stock 4.00 files; needs unicorn)

  A  the header: two sites (R 0x358a880, S 0x3584d50) in that order, every guard and site as in the file
  B  appFw.so's record-path switch (the movieRecParam builder 0x358a370), run in Unicorn for each file format and colour setting, in every
     state the apply and the put back pass through (stock, R only, R + S): only XAVC S 4K 4:2:2 changes, 2 -> 7, once R is in place
  C  appFw.so's status-path converter (0x3584a08, before GetMovieRecStatus / GetMovieRemain): the same, with S
  D  libmpr.so's own getters on VPC 2 and 7: only the codec differs (AVC / HEVC); resolution, colour format, bit depth, chroma, GOP, aspect
     and bit length are the same; the open gate's encoder step (L19) gives rows 2 and 7 the same 3840x2560
  E  av-cam.bin's encoder descriptors: for each frame rate, which XAVC S 4K 4:2:2 bit-rate classes have an HEVC 4:2:2 3840x2160 descriptor
     (the matcher 0x22311c compares codec, rate, class and raster exactly); 25p 140M is descriptor 428, one of L19's
"""
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn import arm64_const as A

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[2]
HDR = TOOLS / "camera_tests/CT6_memory_read_check/helper/expected_pb_hevc25p_a7r5_v1.h"
L19_DESIGN = TOOLS / "modding/designs/ogfile2560_hs_s_a7r5_v2.json"
SHA = {"appFw.so": "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7",
       "libmpr.so": "ba1aa289a142c2d0b41d0864a57a0d72a2c796de89c5caf215ebaf124143e9af",
       "av-cam.bin": "640740f3bbd7e20cf49be3288f496415b1d045020c5b9a46ea77fb187699ab04"}
SITE_R, SITE_S = 0x358A880, 0x3584D50
MOV7 = struct.pack("<I", 0x528000E0)
PASS = FAIL = 0


def ok(cond, text):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
    print("%s  %s" % ("PASS" if cond else "FAIL", text))


def header_sites():
    t = HDR.read_text(encoding="ascii")
    rows = re.findall(r"\{ (0x[0-9a-f]+), (\d+), ([01]), \{ ([^}]*) \}, \{ ([^}]*) \} \}", t.split("pb_s0[")[1].split("};")[0])
    out = []
    for va, ln, kind, old, new in rows:
        n = int(ln)
        out.append((int(va, 16), n, int(kind), bytes(int(x, 16) for x in old.split(","))[:n], bytes(int(x, 16) for x in new.split(","))[:n]))
    return t, out


# ------------------------------------------------------------------ B / C: appFw.so's two switches

class AppFw:
    """The A7R V's appFw.so text around the two switches, in Unicorn, with any set of the design's sites applied."""
    TEXT = (0x3580000, 0x10000)
    STACK, FRAME, OBJ, LOOK = 0x10000000, 0x10100000, 0x10200000, 0x10300000

    def __init__(self, app, applied):
        img = bytearray(app[self.TEXT[0]:self.TEXT[0] + self.TEXT[1]])
        for va in applied:
            img[va - self.TEXT[0]:va - self.TEXT[0] + 4] = MOV7
        self.img = bytes(img)

    def _uc(self):
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)                 # a fresh engine per run (no translated blocks left from another image)
        uc.mem_map(self.TEXT[0], self.TEXT[1])
        uc.mem_write(self.TEXT[0], self.img)
        for base in (self.STACK, self.FRAME, self.OBJ, self.LOOK):
            uc.mem_map(base, 0x10000)
        uc.reg_write(A.UC_ARM64_REG_SP, self.STACK + 0x8000)
        return uc

    def record(self, entry, chroma, w2=0xAA):
        """Run the record-path block for one file format from its entry to the join 0x358a7f8: the VPC stored at [x29+0x470]."""
        uc = self._uc()
        uc.mem_write(self.OBJ + 0x24, struct.pack("<I", chroma))
        uc.mem_write(self.FRAME + 0x470, struct.pack("<I", 0xDEAD))
        uc.reg_write(A.UC_ARM64_REG_X28, self.OBJ)
        uc.reg_write(A.UC_ARM64_REG_X29, self.FRAME)
        uc.reg_write(A.UC_ARM64_REG_X2, w2)
        uc.emu_start(entry, 0x358A7F8, count=64)
        return struct.unpack("<I", uc.mem_read(self.FRAME + 0x470, 4))[0]

    def status(self, entry):
        """Run the status-path block for one file format to the join 0x3584b30: (VPC at [x19], the looked-up word at [x20])."""
        uc = self._uc()
        uc.mem_write(self.LOOK + 0xC, struct.pack("<I", 0x1234))
        for r, v in ((A.UC_ARM64_REG_X19, self.OBJ), (A.UC_ARM64_REG_X20, self.OBJ + 0x100), (A.UC_ARM64_REG_X29, self.FRAME)):
            uc.reg_write(r, v)
        uc.mem_write(self.OBJ, struct.pack("<I", 0xDEAD))

        def hook(u, addr, size, _):
            if addr == 0x35849D0:                           # the lookup the block calls: a record whose +0xc is 0x1234
                u.reg_write(A.UC_ARM64_REG_X0, self.LOOK)
                u.reg_write(A.UC_ARM64_REG_PC, u.reg_read(A.UC_ARM64_REG_X30))
        uc.hook_add(UC_HOOK_CODE, hook)
        uc.emu_start(entry, 0x3584B30, count=64)
        return struct.unpack("<I", uc.mem_read(self.OBJ, 4))[0], struct.unpack("<I", uc.mem_read(self.OBJ + 0x100, 4))[0]


RECORD = (("XAVC HS 4K", 0x358A828, {0: 5, 1: 7}), ("XAVC S 4K", 0x358A858, {0: 0, 1: 2}), ("XAVC S HD", 0x358A888, {0: 0xAA, 1: 3}))
STATUS = (("XAVC HS 4K 4:2:2", 0x3584BDC, 7), ("XAVC HS 4K 4:2:0", 0x3584C04, 5), ("XAVC S 4K 4:2:2", 0x3584D30, 2), ("XAVC S 4K 4:2:0", 0x3584D60, 0))
CHROMA = {0: "4:2:0 8-bit", 1: "4:2:2 10-bit"}


# ------------------------------------------------------------------ D: libmpr.so's VideoParamComb getters

GETTERS = {"GetVideoCodec": 0xD23C4, "GetGopStructure": 0xD2488, "GetVideoResolution": 0xD254C, "GetVideoAspect": 0xD25F4,
           "GetColorFormat": 0xD26B8, "GetVideoBitDepth": 0xD277C, "GetChromaFormat": 0xD2A88, "GetVideoBitLen": 0xD2B4C}
LOGF = 0xCA214                                              # the log call every getter makes (skipped)
COMB = 0x2D1658


def run_getter(mpr, fn, vpc):
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    size = (len(mpr) + 0xFFFF) & ~0xFFFF                    # the whole file at virtual address = file offset (its code and read-only tables)
    uc.mem_map(0, size)
    uc.mem_write(0, mpr)
    uc.mem_map(0x10000000, 0x10000)
    uc.reg_write(A.UC_ARM64_REG_SP, 0x10008000)
    uc.reg_write(A.UC_ARM64_REG_X30, 0x10000000)            # the return address: the end of the run
    uc.reg_write(A.UC_ARM64_REG_X0, vpc)

    def hook(u, addr, size, _):
        if addr == LOGF:
            u.reg_write(A.UC_ARM64_REG_PC, u.reg_read(A.UC_ARM64_REG_X30))
    uc.hook_add(UC_HOOK_CODE, hook)
    uc.emu_start(fn, 0x10000000, count=200)
    return uc.reg_read(A.UC_ARM64_REG_X0) & 0xFFFFFFFF


# ------------------------------------------------------------------ E: av-cam.bin's encoder descriptors

AVB = 0xFFFFFFC001000000
DESC, NDESC, DSZ = 0x38CF54, 689, 0x90
NAMES = {"codec": (0x32AD30, 0x1A), "rate": (0x32ACB0, 0x10), "class": (0x32AE00, 0x6E), "chroma": (0x32B1B0, 4), "depth": (0x32B1D0, 3)}


def descriptors(av):
    def s(p):
        o = p - AVB
        return av[o:av.index(b"\0", o)].decode("latin1")
    tab = {k: [s(struct.unpack_from("<Q", av, t + 8 * i)[0]) for i in range(n)] for k, (t, n) in NAMES.items()}
    out = []
    for i in range(NDESC):
        r = av[DESC + i * DSZ:DESC + (i + 1) * DSZ]
        w = struct.unpack_from("<8I", r)
        W, H = struct.unpack_from("<HH", r, 0x7E)
        nm = lambda k, v: tab[k][v] if v < len(tab[k]) else v              # a value past a name table stays a number
        out.append({"i": i, "codec": nm("codec", w[0]), "f4": w[1], "rate": nm("rate", w[2]), "input_rate": w[3], "class": nm("class", w[4]),
                    "chroma": nm("chroma", w[5]), "depth": nm("depth", w[6]), "W": W, "H": H})
    return out


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    files = dict(zip(("appFw.so", "libmpr.so", "av-cam.bin"), (Path(p).read_bytes() for p in sys.argv[1:4])))
    for k, v in files.items():
        if hashlib.sha256(v).hexdigest() != SHA[k]:
            raise SystemExit("%s is not the stock 4.00 file" % k)
    app, mpr, av = files["appFw.so"], files["libmpr.so"], files["av-cam.bin"]

    # A
    text, s0 = header_sites()
    ok('#define PB_DESIGN "hevc25p_a7r5_v1"' in text and SHA["appFw.so"][:16] in text, "A: the header is hevc25p_a7r5_v1, generated from appFw.so 4.00")
    sites = [(va, old, new) for va, n, k, old, new in s0 if k == 1]
    ok([va for va, *_ in sites] == [SITE_R, SITE_S], "A: two sites, R (record path) then S (status path): apply R, S; put back S, R")
    ok(all(old == struct.pack("<I", 0x52800040) and new == MOV7 for _, old, new in sites), "A: each site mov w0,#2 -> mov w0,#7")
    ok(all(app[va:va + n] == old for va, n, k, old, new in s0), "A: every guard (%d) and site holds the file's bytes" % sum(1 for e in s0 if e[2] == 0))
    ok(s0[0][:3] == (0, 16, 0), "A: the ELF-header guard first")

    # B / C: every state the apply (stock -> R -> R+S) and the put back (R+S -> R -> stock) pass through
    states = {"stock": (), "R only (between the two writes)": (SITE_R,), "applied (R + S)": (SITE_R, SITE_S)}
    for label, applied in states.items():
        cam = AppFw(app, applied)
        rec = {(name, c): cam.record(entry, c) for name, entry, _ in RECORD for c in (0, 1)}
        want = {(name, c): v[c] for name, _, v in RECORD for c in (0, 1)}
        if SITE_R in applied:
            want[("XAVC S 4K", 1)] = 7
        ok(rec == want, "B %s: record path VPC %s" % (label, ", ".join("%s %s %s" % (n, CHROMA[c], "w2" if v == 0xAA else v)
                                                                       for (n, c), v in sorted(rec.items()))))
        st = {name: cam.status(entry) for name, entry, _ in STATUS}
        want_s = {name: (v, 0x1234) for name, _, v in STATUS}
        if SITE_S in applied:
            want_s["XAVC S 4K 4:2:2"] = (7, 0x1234)
        ok(st == want_s, "C %s: status path VPC %s" % (label, ", ".join("%s %d" % (n, v[0]) for n, v in st.items())))
    cam = AppFw(app, (SITE_S,))
    ok(cam.record(0x358A858, 1) == 2 and cam.status(0x3584D30)[0] == 7, "B/C S only (not a state of this design): each site acts alone")

    # D
    g2 = {n: run_getter(mpr, f, 2) for n, f in GETTERS.items()}
    g7 = {n: run_getter(mpr, f, 7) for n, f in GETTERS.items()}
    ok(g2["GetVideoCodec"] == 0 and g7["GetVideoCodec"] == 1, "D: libmpr GetVideoCodec: VPC 2 -> %d (AVC), VPC 7 -> %d (HEVC)" % (g2["GetVideoCodec"], g7["GetVideoCodec"]))
    same = [n for n in GETTERS if n != "GetVideoCodec" and g2[n] == g7[n]]
    ok(len(same) == len(GETTERS) - 1, "D: VPC 2 and 7 are the same in %s (%s)" % (", ".join(same), ", ".join("%s=%d" % (n[3:], g2[n]) for n in same)))
    rows = {r: struct.unpack_from("<HH", mpr, COMB + r * 0x18 + 4) for r in (0, 2, 5, 7)}
    ok(rows[2] == rows[7] == (3840, 2160), "D: g_videoParamComb rows 2 and 7 are both %dx%d (stock)" % rows[7])
    l19 = json.loads(L19_DESIGN.read_text())
    l19_rows = sorted((int(p["file_off"], 16) - COMB - 4) // 0x18 for p in l19["patches"] if p["kind"] == "L1-comb")
    ok(l19_rows == [0, 2, 5, 7], "D: the open gate's encoder step L19 gives rows %s the height 2560: VPC 7 records 3840x2560 as VPC 2 does" % l19_rows)

    # E
    d = descriptors(av)
    four = [x for x in d if (x["W"], x["H"]) == (3840, 2160) and x["input_rate"] == 0 and x["f4"] == 0
            and x["chroma"] == "CHROMA_422" and x["depth"] == "BIT_DEPTH_10"]
    by = {}
    for x in four:
        by.setdefault(x["rate"], {}).setdefault(x["codec"], {})[x["class"]] = x["i"]
    menu = {"23_98": "QT100M", "25_00": "QT140M", "29_97": "QT140M", "50_00": "QT200M", "59_94": "QT200M"}   # Sony's XAVC S 4K 4:2:2 rates
    for rate in sorted(by):
        s, h = by[rate].get("XAVCS_MP4", {}), by[rate].get("HEVC_MP4", {})
        both = {q: (s[q], h[q]) for q in s if q in h}
        print("INFO  E %s: XAVC S 4K 4:2:2 classes %s; HEVC 4:2:2 classes %s; with an HEVC descriptor: %s; without: %s"
              % (rate, sorted(s), sorted(h), both or "-", sorted(q for q in s if q not in h) or "-"))
        if rate in menu:
            q = menu[rate]
            ok(q in s and q in h, "E %s %s (Sony's XAVC S 4K 4:2:2 rate): AVC descriptor %s -> HEVC descriptor %s" % (rate, q, s.get(q), h.get(q)))
    l19_desc = {x["descriptor"] for x in l19["descriptors"]}
    ok(by["25_00"]["HEVC_MP4"]["QT140M"] == 428 and 428 in l19_desc,
       "E: 25p 140M HEVC 4:2:2 is descriptor 428, one of L19's (the open gate makes it 3840x2560): open gate + hevc25p = 3840x2560 HEVC 25p")
    ok(by["23_98"]["HEVC_MP4"]["QT100M"] == 406 and 406 in l19_desc, "E: 23.98p 100M HEVC 4:2:2 is descriptor 406, one of L19's (NTSC 24p is covered as well)")
    print()
    print("%d PASS, %d FAIL" % (PASS, FAIL))
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
