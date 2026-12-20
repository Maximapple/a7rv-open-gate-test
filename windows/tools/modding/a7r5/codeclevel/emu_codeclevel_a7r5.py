# SPDX-License-Identifier: GPL-3.0-only
# Our own harness (sony-a7rv-dsq, 2026-12-09) for codeclevel_a7r5_v1, a design based on Arcane Lantern's kit (https://github.com/ArcaneLantern).
"""Run libmpr.so 4.00's own CalcCodecLevel (0x2225b8) in Unicorn, stock and with codeclevel_a7r5_v1's sites from the generated MP
header, over every codec / height / frame rate / bit rate case, and compare.

  python -I emu_codeclevel_a7r5.py <libmpr.so 4.00>      (needs unicorn)

  A  the header: every site's stock bytes are the file's, guards never overlap sites, apply then put back restores the file
  B  every stock height (480, 720, 1080, 2160, 4320; AVC Long GOP, AVC Intra, HEVC) gives the stock level, patched or not
  C  3840 x 2560 (and 2880) gives the 2160 path's level: HEVC 150/153/156, AVC Long GOP 51/52/60; XAVC S-I unchanged
  E  (information) AVC Long GOP at 7680 x 4320, which no A7R V format records, moves from 4.0 to the 2160 path's level as well
  D  every state the apply and the put back pass through (sites written one at a time, in the header's order) gives the stock level for
     every stock height: no moment of the write changes a stock recording's level
"""
import re
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn.arm64_const import UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X30

HERE = Path(__file__).resolve().parent
HDR = HERE.parents[2] / "camera_tests/CT6_memory_read_check/helper/expected_mp_codeclevel_a7r5_v1.h"   # written by gen_codeclevel_a7r5.py
LOAD0_END = 0x2E82A4
FUNC = 0x2225B8
CFG, STOP = 0x10000000, 0x20000000
AVC, HEVC = 0x61766331, 0x68766331             # 'avc1' as the function compares it; anything else is the HEVC branch
FPS = {"23.98": 0x17F9DC, "24": 0x180000, "25": 0x190000, "29.97": 0x1DF853, "30": 0x1E0000, "50": 0x320000, "59.94": 0x3BF0A6,
       "100": 0x640000, "119.88": 0x77E14F}
RATES = [6000, 9000, 16000, 25000, 45000, 50000, 60000, 100000, 140000, 150000, 200000, 222000, 240000, 250000, 280000, 300000,
         400000, 520000, 600000]
STOCK_H = [(640, 480), (1280, 720), (1920, 1080), (3840, 2160), (4096, 2160), (7680, 4320)]
OG_H = [(3840, 2560), (3840, 2880)]
NO_SUCH = (AVC, 7680, 4320)                    # no A7R V format: its 8K is XAVC HS (HEVC) only. Reported (E), not counted as a stock size
passes, fails = [], []


def ok(c, text):
    (passes if c else fails).append(text)
    print(("PASS  " if c else "FAIL  ") + text)


def parse_header(p):
    t = p.read_text()
    out = {}
    for name in ("mp_av", "mp_lm"):
        body = t.split("mp_site %s[] = {" % name)[1].split("};")[0]
        rows = []
        for m in re.finditer(r"\{ (0x[0-9a-f]+), (\d+), (\d+), \{ ([^}]*) \}, \{ ([^}]*) \} \}", body):
            n = int(m.group(2))
            st = bytes(int(x, 16) for x in m.group(4).split(","))[:n]
            ch = bytes(int(x, 16) for x in m.group(5).split(","))[:n]
            rows.append((int(m.group(1), 16), n, int(m.group(3)), st, ch))
        out[name] = rows
    return out


class Level:
    """CalcCodecLevel on one code image (a fresh Unicorn per image: no stale translated blocks)."""

    def __init__(self, img):
        self.mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.mu.mem_map(0, (LOAD0_END + 0xFFF) & ~0xFFF)
        self.mu.mem_write(0, bytes(img[:LOAD0_END]))
        self.mu.mem_map(CFG, 0x1000)
        self.mu.mem_map(STOP, 0x1000)

    def __call__(self, codec, w, h, fps, rate, intra=0):
        c = bytearray(0x40)
        struct.pack_into("<I", c, 0x0C, codec)
        struct.pack_into("<I", c, 0x10, rate)
        struct.pack_into("<I", c, 0x20, fps)
        struct.pack_into("<HH", c, 0x28, h, w)
        struct.pack_into("<I", c, 0x34, intra)
        self.mu.mem_write(CFG, bytes(c))
        self.mu.reg_write(UC_ARM64_REG_X1, CFG)
        self.mu.reg_write(UC_ARM64_REG_X30, STOP)
        self.mu.emu_start(FUNC, STOP, count=400)
        return self.mu.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF


def cases(sizes):
    for codec, intra in ((AVC, 0), (AVC, 1), (HEVC, 0)):
        for w, h in sizes:
            for f in FPS.values():
                for r in RATES:
                    yield (codec, w, h, f, r, intra)


def table(img, sizes):
    run = Level(img)
    return {k: run(*k) for k in cases(sizes)}


def main(lm_path):
    lm = Path(lm_path).read_bytes()
    hdr = parse_header(HDR)
    sites = [e for e in hdr["mp_lm"] if e[2] == 1]
    guards = [e for e in hdr["mp_lm"] if e[2] == 0]

    # ---- A: the header
    ok(all(lm[o:o + n] == st for o, n, k, st, ch in hdr["mp_lm"]), "A every lm entry's stock bytes are the file's (%d entries)" % len(hdr["mp_lm"]))
    ok(not any(go < so + sn and so < go + gn for go, gn, *_ in guards for so, sn, *_ in sites), "A no guard overlaps a site")
    ok([o for o, *_ in sites] == [0x6B200, 0x6B210, 0x2225F4, 0x222830], "A apply order: cave, AVC word, the HEVC hook last")
    ok(all(n == 4 and o % 4 == 0 for o, n, *_ in sites[2:]), "A the two words that change behaviour are single aligned words (atomic)")
    img = bytearray(lm)
    for o, n, k, st, ch in sites:
        img[o:o + n] = ch
    for o, n, k, st, ch in reversed(sites):
        img[o:o + n] = st
    ok(bytes(img) == lm, "A apply then put back gives the file byte for byte")

    patched = bytearray(lm)
    for o, n, k, st, ch in sites:
        patched[o:o + n] = ch

    # ---- B: stock heights
    s0, s1 = table(lm, STOCK_H + OG_H), table(patched, STOCK_H + OG_H)
    stock_keys = [k for k in s0 if (k[1], k[2]) in STOCK_H and k[:3] != NO_SUCH]
    diff = [k for k in stock_keys if s0[k] != s1[k]]
    ok(not diff, "B every stock size keeps its level, patched: %d cases (AVC Long GOP, AVC Intra, HEVC)" % len(stock_keys))

    # ---- C: the open-gate heights
    for w, h in OG_H:
        hevc = [k for k in s0 if k[:3] == (HEVC, w, h)]
        ok({s0[k] for k in hevc} == {0x7B}, "C HEVC %dx%d stock: always 123 (4.1), the default return" % (w, h))
        ok(all(s1[k] == s1[(HEVC, 3840, 2160) + k[3:]] for k in hevc), "C HEVC %dx%d patched: the 3840x2160 level in every case" % (w, h))
        lg = [k for k in s0 if k[:3] == (AVC, w, h) and k[5] == 0]
        ok({s0[k] for k in lg} == {0x28}, "C AVC Long GOP %dx%d stock: always 40 (4.0)" % (w, h))
        ok(all(s1[k] == s1[(AVC, 3840, 2160) + k[3:]] for k in lg), "C AVC Long GOP %dx%d patched: the 3840x2160 level in every case" % (w, h))
        si = [k for k in s0 if k[:3] == (AVC, w, h) and k[5] == 1]
        ok(all(s0[k] == s1[k] for k in si), "C AVC Intra (XAVC S-I) %dx%d: unchanged (its level is by bit rate)" % (w, h))
    hv = lambda f, r=100000: s1[(HEVC, 3840, 2560, FPS[f], r, 0)]
    av = lambda f, r=100000: s1[(AVC, 3840, 2560, FPS[f], r, 0)]
    ok((hv("23.98"), hv("25"), hv("29.97"), hv("50"), hv("59.94"), hv("100"), hv("119.88")) == (150, 150, 150, 153, 153, 156, 156),
       "C HEVC 3840x2560: 150 at 23.98/25/29.97p, 153 at 50/59.94p, 156 at 100/119.88p")
    ok((av("23.98"), av("25"), av("29.97"), av("50"), av("59.94"), av("100"), av("119.88")) == (51, 51, 51, 52, 52, 60, 60),
       "C AVC 3840x2560: 51 at 23.98/25/29.97p, 52 at 50/59.94p, 60 at 100/119.88p")

    # ---- D: every intermediate state of the apply (sites written one at a time) and of the put back (in reverse)
    states, img = [], bytearray(lm)
    for o, n, k, st, ch in sites[:-1]:
        img[o:o + n] = ch
        states.append(("apply after %#x" % o, bytes(img)))
    img = bytearray(patched)
    for o, n, k, st, ch in list(reversed(sites))[:-1]:
        img[o:o + n] = st
        states.append(("put back after %#x" % o, bytes(img)))
    base = {k: s0[k] for k in stock_keys}
    for what, im in states:
        t = table(im, STOCK_H)
        ok(all(t[k] == base[k] for k in base), "D %s: every stock size gives the stock level" % what)

    # ---- E: for information
    lg8 = sorted({(s0[k], s1[k]) for k in s0 if k[:3] == NO_SUCH and k[5] == 0})
    print("INFO  E AVC Long GOP 7680x4320 (no A7R V format) stock -> patched levels: %s" % lg8)

    print("\n%d PASS, %d FAIL" % (len(passes), len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1]))
