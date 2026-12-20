#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Runs libraries built from Arcane Lantern's helper/readcheck.c (https://github.com/ArcaneLantern); the transfer rules modelled here
# follow AL's emu_a7r5_write.py docstring (whose engine, emu_built.py, is unpublished). Our own harness (2026-12-08).
"""The Unicorn (AArch64) engine that runs libraries built from helper/readcheck.c against a model A7R V coprocessor. Offline; no
camera. Used by emu_og60_libs.py (levels 5/6 and 19/20); this module has no checks of its own.

The EXACT .so files that go to the camera are loaded (PT_LOAD segments, RELATIVE + JUMP_SLOT relocations), their one init_array
constructor is run, and every svc and every libsencore import is answered by the model:
  - openat: the result file (captured), /dev/mem (the helper's own DMM buffer only); everything else ENOENT (level 1's /proc reads);
  - mmap of /dev/mem: only the page(s) of the allocated buffer;
  - sen_dma_transfer: whole, 64-byte-aligned lines between the buffer and coprocessor memory; a transfer TOWARDS the coprocessor may
    change only bytes of a listed site, and only to that site's from- or to-bytes (AL's rule). Anything else is a violation.
Model coprocessor memory = cpapp-b.bin at 0x108000.
"""
import hashlib
import re
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR, UcError
from unicorn import arm64_const as A

HERE = Path(__file__).resolve().parent
BASE, CP_END = 0x108000, 0x2000000
LIB_AT, STUB_AT, STACK_AT, BUF_VA = 0x10000000, 0x7F000000, 0x7E000000, 0x30000000
PHYS = 0x410001000                                  # what dmm_alloc hands out (64-byte aligned, inside 0x4_0000_0000..0x5_0000_0000)
SENTINEL = STUB_AT + 0xF00
RESULT = "/tmp_wbshd/readcheck_result.txt"
fails, passes = [], []


def ok(cond, text):
    (passes if cond else fails).append(text)
    print(("PASS  " if cond else "FAIL  ") + text)


# ------------------------------------------------------------------ headers (data)
def parse_sites(p):
    t = Path(p).read_text(encoding="utf8")
    arr = {m.group(1): bytes(int(x, 16) for x in m.group(2).split(","))
           for m in re.finditer(r"static const u8 (site\d+_(?:old|new))\[\d+\] = \{([^}]*)\}", t)}
    # a SITE_GUARDS guard row names one array twice (stock = changed): no siteN_new
    return {int(a, 16): (arr[k + "_old"], arr.get(k + "_new", arr[k + "_old"])) for a, _, k in re.findall(r"\{ (0x[0-9a-f]+), (\d+), (site\d+)_old", t)}


def parse_words(p):
    t = Path(p).read_text(encoding="utf8")
    w = [(int(a, 16), bytes(int(x, 16) for x in o.split(",")), bytes(int(x, 16) for x in n.split(",")))
         for a, o, n in re.findall(r"\{ (0x[0-9a-f]+), \{([^}]*)\}, \{([^}]*)\} \},", t)]
    g = [(int(a, 16), bytes(int(x, 16) for x in b.split(","))[:int(n)]) for a, n, b in re.findall(r"\{ (0x[0-9a-f]+), (\d+), \{([^}]*)\} \},", t)]
    return w, g


# ------------------------------------------------------------------ the model camera + loader
class Run:
    def __init__(self, lib, cp, sites, lose_write=None):
        self.cp, self.sites, self.lose_write = cp, sites, lose_write
        self.out, self.violations, self.writes, self.files = bytearray(), [], 0, {}
        self.mu = mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        b = lib
        phoff, = struct.unpack_from("<Q", b, 0x20)
        pes, pn = struct.unpack_from("<HH", b, 0x36)
        hi = 0
        segs, dyn = [], None
        for i in range(pn):
            t, f, off, va, pa, fs, ms, al = struct.unpack_from("<IIQQQQQQ", b, phoff + i * pes)
            if t == 1:
                segs.append((off, va, fs, ms))
                hi = max(hi, va + ms)
            if t == 2:
                dyn = (off, fs)
        mu.mem_map(LIB_AT, (hi + 0xFFFF) & ~0xFFFF)
        for off, va, fs, ms in segs:
            mu.mem_write(LIB_AT + va, b[off:off + fs])
        tags = {}
        for k in range(0, dyn[1], 16):
            tg, v = struct.unpack_from("<qQ", b, dyn[0] + k)
            if tg == 0:
                break
            tags[tg] = v
        symtab, strtab = tags[6], tags[5]
        self.stubs = {}
        mu.mem_map(STUB_AT, 0x1000)
        mu.mem_write(STUB_AT, b"\xc0\x03\x5f\xd6" * 0x400)          # ret everywhere
        names = []

        def relocs(off, size):
            for k in range(0, size, 24):
                ro, info, add = struct.unpack_from("<QQq", b, off + k)
                typ, sym = info & 0xFFFFFFFF, info >> 32
                if typ == 1027:                                          # R_AARCH64_RELATIVE
                    mu.mem_write(LIB_AT + ro, struct.pack("<Q", LIB_AT + add))
                elif typ in (1025, 1026, 257):                           # GLOB_DAT / JUMP_SLOT / ABS64
                    nm, = struct.unpack_from("<I", b, symtab + sym * 24)
                    name = b[strtab + nm:b.index(b"\0", strtab + nm)].decode()
                    if name not in self.stubs:
                        self.stubs[name] = STUB_AT + 0x10 * (len(self.stubs) + 1)
                    names.append(name)
                    mu.mem_write(LIB_AT + ro, struct.pack("<Q", self.stubs[name] + add))
                else:
                    raise SystemExit("unexpected relocation %d" % typ)
        if 7 in tags:
            relocs(tags[7], tags[8])
        if 23 in tags:
            relocs(tags[23], tags[2])
        self.imports = sorted(set(names))
        self.ctor, = struct.unpack("<Q", mu.mem_read(LIB_AT + tags[25], 8))
        mu.mem_map(STACK_AT, 0x100000)
        self.buf_map = None
        for name, addr in self.stubs.items():
            mu.hook_add(UC_HOOK_CODE, self.on_stub, begin=addr, end=addr, user_data=name)
        mu.hook_add(UC_HOOK_INTR, self.on_svc)

    def x(self, n):
        return self.mu.reg_read(getattr(A, "UC_ARM64_REG_X%d" % n))

    def ret(self, v):
        self.mu.reg_write(A.UC_ARM64_REG_X0, v & 0xFFFFFFFFFFFFFFFF)

    def cstr(self, a):
        s = bytearray()
        while True:
            c = self.mu.mem_read(a + len(s), 1)[0]
            if not c:
                return s.decode()
            s.append(c)

    def phys_va(self, p, n):
        lo, va, ln = self.buf_map
        assert lo <= p and p + n <= lo + ln, "a transfer outside the mapped buffer"
        return va + (p - lo)

    def on_stub(self, mu, addr, size, name):
        if name == "_Z9dmm_allocjPj":
            assert self.x(0) <= 0x1000
            mu.mem_write(self.x(1), struct.pack("<I", 7))
            self.ret(PHYS)
        elif name == "_Z8dmm_freej":
            self.ret(0)
        elif name == "sen_dma_transfer":
            d, src, dst, n = self.x(0) & 0xFFFFFFFF, self.x(1), self.x(2), self.x(3) & 0xFFFFFFFF
            if n % 64 or (src | dst) & 63 or n > 0x1000:
                self.violations.append("transfer not whole aligned lines: dir %d %#x->%#x %d" % (d, src, dst, n))
                return self.ret(1)
            if d == 0:
                if not (BASE <= src and src + n <= CP_END and dst == PHYS):
                    self.violations.append("read transfer outside model/buffer %#x->%#x" % (src, dst))
                    return self.ret(1)
                mu.mem_write(self.phys_va(dst, n), bytes(self.cp[src - BASE:src - BASE + n]))
            elif d == 1:
                if not (src == PHYS and BASE <= dst and dst + n <= CP_END):
                    self.violations.append("write transfer outside model/buffer %#x->%#x" % (src, dst))
                    return self.ret(1)
                new = bytes(mu.mem_read(self.phys_va(src, n), n))
                for i in range(n):
                    a = dst + i
                    if new[i] != self.cp[a - BASE]:
                        s = next(((sa, fr, to) for sa, fr, to in self.sites if sa <= a < sa + 4), None)
                        if s is None or new[i] not in (s[1][a - s[0]], s[2][a - s[0]]):
                            self.violations.append("write changes %#x (%02x->%02x): not a listed site's from/to byte" % (a, self.cp[a - BASE], new[i]))
                self.writes += 1
                if self.lose_write is not None and self.writes == self.lose_write:
                    return self.ret(0)                                  # the transfer "succeeds" but nothing lands
                self.cp[dst - BASE:dst - BASE + n] = new
            else:
                self.violations.append("transfer direction %d" % d)
                return self.ret(1)
            self.ret(0)

    def on_svc(self, mu, intno, _):
        nr = self.x(8)
        a0, a1, a2, a3, a4, a5 = (self.x(i) for i in range(6))
        if nr == 56:                                                    # openat
            p = self.cstr(a1)
            if p == RESULT:
                self.files[3] = "result"
                return self.ret(3)
            if p == "/dev/mem":
                self.files[4] = "mem"
                return self.ret(4)
            return self.ret(-2)
        if nr == 64:                                                    # write
            if a0 == 3:
                self.out += bytes(mu.mem_read(a1, a2))
                return self.ret(a2)
            return self.ret(-9)
        if nr == 63:
            return self.ret(-9)
        if nr == 57:
            return self.ret(0)
        if nr == 61:
            return self.ret(-9)
        if nr == 175:
            return self.ret(0)
        if nr == 222:                                                   # mmap(0, len, prot, flags, fd, off)
            if a4 != 4 or not (a5 <= PHYS < a5 + a1) or (a5 & 0xFFF):
                self.violations.append("mmap of /dev/mem not the buffer: fd %d off %#x len %#x" % (a4, a5, a1))
                return self.ret(-1)
            mu.mem_map(BUF_VA, (a1 + 0xFFF) & ~0xFFF)
            self.buf_map = (a5, BUF_VA, a1)
            return self.ret(BUF_VA)
        if nr == 215:
            if self.buf_map:
                mu.mem_unmap(BUF_VA, (self.buf_map[2] + 0xFFF) & ~0xFFF)
                self.buf_map = None
            return self.ret(0)
        self.violations.append("unexpected syscall %d" % nr)
        self.ret(-38)

    def go(self):
        mu = self.mu
        mu.reg_write(A.UC_ARM64_REG_SP, STACK_AT + 0xFF000)
        mu.reg_write(A.UC_ARM64_REG_LR, SENTINEL)
        try:
            mu.emu_start(LIB_AT + self.ctor - LIB_AT if self.ctor >= LIB_AT else LIB_AT + self.ctor, SENTINEL, count=50_000_000)
        except UcError as e:
            self.violations.append("emulation error %s at %#x" % (e, mu.reg_read(A.UC_ARM64_REG_PC)))
        return self.out.decode("utf8", "replace")


def outcome(text):
    L = text.split("\n")
    has = lambda s: any(ln.startswith(s) for ln in L)
    if has("!! UNDO INCOMPLETE"):
        return "UNDO INCOMPLETE"
    if has("DONE: "):
        return "DONE"
    if has("NOTHING TO DO"):
        return "NOTHING TO DO"
    if has("NOT DONE: "):
        return "NOT DONE (everything put back)"
    if any("nothing is written" in ln for ln in L):
        return "NOTHING WRITTEN"
    return "UNKNOWN"


def run(lib, cp, sites, **kw):
    r = Run(lib, cp, sites, **kw)
    t = r.go()
    return r, t, outcome(t)


def diff(a, b):
    return [(BASE + i, a[i], b[i]) for i in range(len(a)) if a[i] != b[i]]
