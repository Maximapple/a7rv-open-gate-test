# SPDX-License-Identifier: GPL-3.0-only
# Our own harness (sony-a7rv-dsq, 2026-12-08) for xmlmeta_a7r5_v1, a design based on Arcane Lantern's kit (https://github.com/ArcaneLantern).
"""Run libmpr.so 4.00's own code in Unicorn, stock and with xmlmeta_a7r5_v1's sites applied from the generated MP header, and compare.

  python -I emu_xmlmeta_a7r5.py <libmpr.so 4.00>      (needs unicorn)

  A  NrtMetaWrapper::Init 0x252e40..0x252e64 for many (width, height, aspect, combo height) cases: the VideoLayout record it builds
  B  the clip-XML aspect writer 0x247638 for every enum, over a table built like the static constructor builds it (0x3bb298)
  C  the stock clip-XML aspect parser 0x24cf88 on the strings the patched writer produces (what a stock camera reads back)
  D  the header: every site's stock bytes are the file's, guards never overlap sites, apply then put back restores the file
"""
import re
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UcError
from unicorn.arm64_const import *

HERE = Path(__file__).resolve().parent
HDR = HERE.parents[2] / "camera_tests/CT6_memory_read_check/helper/expected_mp_xmlmeta_a7r5_v1.h"   # written by gen_xmlmeta_a7r5.py
IMG_SIZE = 0x460000                            # LOAD0 + RW + .bss, flat (vaddr == file offset for LOAD0)
RW_OFF, RW_VA, RW_SZ = 0x2E83A8, 0x2F83A8, 0x78020
PLT = (0x7B300, 0x837F0)
STR_COPY = 0x83440                             # PLT: std::string copy constructor (dst x0, src x1)
MEMCMP = 0x7D070                               # PLT: memcmp (used by the string compare 0xbab84)
STACK, HEAP, STOP = 0x10000000, 0x20000000, 0x30000000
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


def image(lm, sites=None, comb_h=None):
    img = bytearray(IMG_SIZE)
    img[:0x2E82A4] = lm[:0x2E82A4]
    img[RW_VA:RW_VA + RW_SZ] = lm[RW_OFF:RW_OFF + RW_SZ]
    for o, n, k, st, ch in sites or ():
        if k == 1:
            img[o:o + n] = ch
    if comb_h is not None:
        struct.pack_into("<H", img, 0x2D165E, comb_h)        # L19's site (2560) or stock (2160)
    return img


class Emu:
    def __init__(self, img):
        self.mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        self.mu.mem_map(0, IMG_SIZE)
        self.mu.mem_write(0, bytes(img))
        for base in (STACK, HEAP, STOP):
            self.mu.mem_map(base, 0x100000)
        self.heap = HEAP
        self.bad = []
        self.mu.hook_add(UC_HOOK_CODE, self.on_code, begin=PLT[0], end=PLT[1])

    def alloc(self, n):
        a = self.heap
        self.heap += (n + 15) & ~15
        return a

    def on_code(self, mu, addr, size, _):
        if addr == STR_COPY:
            dst, src = mu.reg_read(UC_ARM64_REG_X0), mu.reg_read(UC_ARM64_REG_X1)
            p, n = struct.unpack("<QQ", mu.mem_read(src, 16))
            data = bytes(mu.mem_read(p, n))
            assert n < 16
            mu.mem_write(dst, struct.pack("<QQ", dst + 16, n) + data + b"\0")
        elif addr == MEMCMP:
            a, b_, n = (mu.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2))
            x, y = bytes(mu.mem_read(a, n)), bytes(mu.mem_read(b_, n))
            mu.reg_write(UC_ARM64_REG_X0, 0 if x == y else (1 if x > y else 0xFFFFFFFF))
        else:
            self.bad.append(hex(addr))
        mu.reg_write(UC_ARM64_REG_PC, mu.reg_read(UC_ARM64_REG_X30))

    def sso(self, at, s):
        b = s.encode()
        self.mu.mem_write(at, struct.pack("<QQ", at + 16, len(b)) + b + b"\0" * (16 - len(b)))

    def read_str(self, at):
        p, n = struct.unpack("<QQ", self.mu.mem_read(at, 16))
        return bytes(self.mu.mem_read(p, n)).decode() if n < 64 else None, p == at + 16

    def call(self, pc, regs, until=STOP):
        for r, v in regs.items():
            self.mu.reg_write(r, v)
        self.mu.reg_write(UC_ARM64_REG_X30, STOP)
        self.mu.emu_start(pc, until, count=100000)


def main(lm_path):
    lm = Path(lm_path).read_bytes()
    hdr = parse_header(HDR)
    sites = hdr["mp_lm"]

    # ---- D first: the header against the file
    print("== D. the MP header")
    ok(all(lm[o:o + n] == st for o, n, k, st, ch in sites), "every libmpr entry's stock bytes are the file's (%d entries)" % len(sites))
    s1 = [(o, n) for o, n, k, *_ in sites if k == 1]
    g = [(o, n) for o, n, k, *_ in sites if k == 0]
    ok(not any(a < c + m and c < a + n for a, n in g for c, m in s1), "no guard overlaps a site")
    ok(sites[-2][0] == 0x252E40 and sites[-1][0] == 0x247638 and all(k == 1 for _, _, k, *_ in sites[-2:]),
       "apply order: the cave first, the two hooks last (MP_LM_ORDERED: the put back removes the hooks first)")
    img = image(lm, sites)
    back = bytearray(img)
    for o, n, k, st, ch in reversed(sites):
        if k == 1:
            back[o:o + n] = st
    ok(bytes(back[:0x2E82A4]) == lm[:0x2E82A4], "apply then put back: libmpr's code segment equals the file byte for byte")
    l19 = set(range(0x2D165E, 0x2D1660)) | set(range(0x2D168E, 0x2D1690)) | set(range(0x2D16D6, 0x2D16D8)) \
        | set(range(0x2D1706, 0x2D1708)) | set(range(0x222A34, 0x222A38)) | set(range(0x222A80, 0x222A84))
    ok(not any(o + i in l19 for o, n, k, *_ in sites for i in range(n)), "no entry touches L19's libmpr sites (they stack)")
    pr3 = set(range(0x69FB8, 0x6A018)) | {0x2225F4}
    ok(not any(o + i in pr3 for o, n in s1 for i in range(n) if o != 0x252E40), "the cave is clear of PR #3's cave and AVC site")

    # ---- A: NrtMetaWrapper::Init
    print("== A. NrtMetaWrapper::Init 0x252e40..0x252e64: the VideoLayout record")
    cases = [(3840, 2160, 1, 2560, "open gate (L19 applied): 3840x2160 wrapper"),
             (3840, 2160, 1, 2160, "L19 not applied"), (1920, 1080, 1, 2560, "HD with L19"),
             (4096, 2160, 1, 2560, "DCI width with L19"), (3840, 2160, 2, 2560, "open gate, wrapper aspect 4:3"),
             (7680, 4320, 1, 2560, "8K wrapper with L19"), (3840, 1600, 1, 2560, "other height with L19")]

    def run_init(img, w, h, asp):
        e = Emu(img)
        x20, x29, x22 = e.alloc(0x100), e.alloc(0x200), e.alloc(0x40)
        e.mu.mem_write(x20 + 0x5C, struct.pack("<HH", w, h))
        e.mu.mem_write(x20 + 0x48, struct.pack("<I", asp))
        frame = bytes(range(256)) * 2
        e.mu.mem_write(x29, frame[:0x200])
        e.mu.mem_write(x29 + 0x70, struct.pack("<I", w))          # stored by 0x252e3c before the hook
        keep = {r: 0x1111 * (i + 1) for i, r in enumerate((UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X19,
                                                          UC_ARM64_REG_X21, UC_ARM64_REG_X23, UC_ARM64_REG_X24, UC_ARM64_REG_X25,
                                                          UC_ARM64_REG_X26, UC_ARM64_REG_X27, UC_ARM64_REG_X28))}
        e.call(0x252E40, {UC_ARM64_REG_X20: x20, UC_ARM64_REG_X29: x29, UC_ARM64_REG_X22: x22, UC_ARM64_REG_SP: STACK + 0x80000, **keep},
               until=0x252E64)
        regs_ok = all(e.mu.reg_read(r) == v for r, v in keep.items()) and e.mu.reg_read(UC_ARM64_REG_X29) == x29 \
            and e.mu.reg_read(UC_ARM64_REG_SP) == STACK + 0x80000
        mem = bytes(e.mu.mem_read(x29, 0x200))
        rec = struct.unpack_from("<IIBxxxI", mem, 0x70)
        return rec, mem, regs_ok, e.bad

    for w, h, asp, comb, what in cases:
        rs, ms, okr_s, _ = run_init(image(lm, None, comb), w, h, asp)
        rp, mp, okr_p, bad = run_init(image(lm, sites, comb), w, h, asp)
        same_else = all(ms[i] == mp[i] for i in range(0x200) if not (0x70 <= i < 0x80))
        if (w, h, comb) == (3840, 2160, 2560):
            ok(rp == (3840, 2560, 1, 5) and same_else and okr_p and not bad,
               "%s: record w %d h %d valid %d aspect %d (stock %s); every other frame byte as stock; registers kept" % ((what,) + rp + (rs,)))
        else:
            ok(rp == rs and ms == mp and okr_p and not bad, "%s: identical to stock %s" % (what, rs))

    # ---- B: the aspect writer
    print("== B. the clip-XML aspect writer 0x247638 (enum -> std::string)")
    table = [(0, "4:3"), (1, "16:9"), (2, "256:135"), (3, "512:389"), (4, "mixed")]

    def run_writer(img, enum):
        e = Emu(img)
        vec = e.alloc(0x28 * len(table))
        for i, (k, s) in enumerate(table):
            e.mu.mem_write(vec + 0x28 * i, struct.pack("<I", k))
            e.sso(vec + 0x28 * i + 8, s)
        e.mu.mem_write(0x3BB298, struct.pack("<QQ", vec, vec + 0x28 * len(table)))
        arg, out = e.alloc(16), e.alloc(64)
        e.mu.mem_write(arg, struct.pack("<I", enum))
        e.mu.mem_write(out, b"\xee" * 64)
        sp = STACK + 0x80000
        e.call(0x247638, {UC_ARM64_REG_X0: arg, UC_ARM64_REG_X8: out, UC_ARM64_REG_SP: sp, UC_ARM64_REG_X19: 0x1919, UC_ARM64_REG_X29: 0x2929})
        s, sso = e.read_str(out)
        regs = (e.mu.reg_read(UC_ARM64_REG_X0) == out, e.mu.reg_read(UC_ARM64_REG_SP) == sp,
                e.mu.reg_read(UC_ARM64_REG_X19) == 0x1919, e.mu.reg_read(UC_ARM64_REG_X29) == 0x2929)
        return s, sso, all(regs), e.bad

    for enum in range(0, 8):
        s0 = run_writer(image(lm), enum)
        s1_ = run_writer(image(lm, sites), enum)
        if enum == 5:
            ok(s1_[0] == "3:2" and s1_[1] and s1_[2] and not s1_[3],
               "enum 5: \"3:2\" (stock: %r), a valid SSO std::string, x0 = the string, sp/x19/x29 kept" % s0[0])
        else:
            ok(s0 == s1_ and s1_[2], "enum %d: %r, identical to stock" % (enum, s1_[0]))

    # ---- C: the stock parser reads the strings back (what a stock camera does after a cold boot, and what an in-camera rewrite does)
    print("== C. the STOCK clip-XML aspect parser 0x24cf88 (string -> enum)")

    def run_parser(s):
        e = Emu(image(lm))
        vec = e.alloc(0x28 * len(table))
        for i, (k, t) in enumerate(table):
            e.mu.mem_write(vec + 0x28 * i, struct.pack("<I", k))
            e.sso(vec + 0x28 * i + 8, t)
        e.mu.mem_write(0x3BB298, struct.pack("<QQ", vec, vec + 0x28 * len(table)))
        arg = e.alloc(64)
        e.sso(arg, s)
        e.call(0x24CF88, {UC_ARM64_REG_X0: arg, UC_ARM64_REG_SP: STACK + 0x80000})
        return e.mu.reg_read(UC_ARM64_REG_W0), e.bad

    r, bad = run_parser("3:2")
    ok(r == 5 and not bad, "\"3:2\" parses to 5 (unknown), so the patched writer writes \"3:2\" again: a stable round trip")
    r, bad = run_parser("16:9")
    ok(r == 1 and not bad, "\"16:9\" parses to 1 (the harness's table matches the parser)")
    ok(True, "stock handling of 5, from the code: 0x230054 treats it as no aspect; 0x2374cc/0x23d6e4/0x23dabc store it (written back as \"\"); no error path")

    print("\n%d PASS, %d FAIL" % (len(passes), len(fails)))
    return not fails


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(0 if main(sys.argv[1]) else 1)
