# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Shared Unicorn (AArch64) harness for the A7R V tests: run the EXACT libJit_a7r5_*.so files of this kit offline.

The library's PT_LOAD segments are loaded, its RELATIVE / GLOB_DAT / JUMP_SLOT relocations applied (imports go to `ret` stubs that
the model answers), and its one init_array constructor run. Two models:

  WordRun   helper/readcheck.c levels 16/17 (word steps on the coprocessor): libsencore's dmm_alloc / dmm_free / sen_dma_transfer
            against a model coprocessor memory (cpapp-b.bin at 0x108000); a transfer towards the coprocessor may change only bytes of
            a listed site, and only to that site's from- or to-bytes. /dev/mem may be mapped only at the helper's own buffer.
  PBRun     helper/readcheck.c levels 36/37/38 (PB steps in the main process): a model im.elf process with appFw.so's PT_LOAD
            segments at a load base (every R_AARCH64_RELATIVE pointer relocated), /proc/self/maps as the kernel prints it,
            /proc/self/mem through pread64/pwrite64 (unmapped = error), anonymous mmap/munmap, and std::map containers as real
            binary search trees (root at +0x10; node left +0x10, right +0x18, key +0x20, value +0x24).

Anything else the library asks for (another file, another syscall) is recorded as a violation. Offline only; firmware files are read
as data and never modified.
"""
import copy
import re
import struct
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR, UcError
from unicorn import arm64_const as A

LIB_AT, STUB_AT, STACK_AT, BUF_VA = 0x10000000, 0x7F000000, 0x7E000000, 0x30000000
SENTINEL = STUB_AT + 0xF00
RESULT = "/tmp_wbshd/readcheck_result.txt"
CP_BASE, CP_END = 0x108000, 0x2000000          # the coprocessor image (cpapp-b.bin) as the model maps it
PHYS = 0x410001000                             # what dmm_alloc hands out (64-byte aligned)
APP = 0x5500000000                             # appFw.so load base in the PB model
HEAP = 0x7000000000                            # tree nodes
ANON = 0x7F10000000                            # anonymous mmaps
PG = 0x1000


def outcome(text):
    """The outcome line of a write step's result, as a7r5_run.write_result reads it."""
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


def verdict(text):
    """Level 36: the verdict word(s) (READY / APPLIED / ...); other levels: outcome()."""
    m = re.search(r"== level 36 verdict: ([A-Z ]+)", text)
    return m.group(1).strip() if m else outcome(text)


# ------------------------------------------------------------------ headers (data)
def _b(s):
    return bytes(int(x, 16) for x in s.split(","))


def parse_words(p):
    """A level 16/17 word header: ([(address, stock4, changed4)], [(address, guard bytes)])."""
    t = Path(p).read_text(encoding="utf8")
    w = [(int(a, 16), _b(o), _b(n)) for a, o, n in re.findall(r"\{ (0x[0-9a-f]+), \{([^}]*)\}, \{([^}]*)\} \},", t)]
    g = [(int(a, 16), _b(b)[:int(n)]) for a, n, b in re.findall(r"\{ (0x[0-9a-f]+), (\d+), \{([^}]*)\} \},", t)]
    return w, g


def parse_sites(p):
    """A level 5/6 sites header: {address: (old, new)}."""
    t = Path(p).read_text(encoding="utf8")
    arr = {m.group(1): _b(m.group(2)) for m in re.finditer(r"static const u8 (site\d+_(?:old|new))\[\d+\] = \{([^}]*)\}", t)}
    return {int(a, 16): (arr[k + "_old"], arr[k + "_new"]) for a, _, k in re.findall(r"\{ (0x[0-9a-f]+), (\d+), (site\d+)_old", t)}


def parse_pb(p):
    """A level 36/37/38 header: s0 / ds [(va, len, kind, stock, changed)], ds_foff, ptr [(va, foff, old_target, new_off)],
    trees [(container, key, old, new)], block bytes, PB_DESIGN, PB_BUILD."""
    t = Path(p).read_text(encoding="utf8")

    def table(name):
        s = t[t.index("pb_%s[" % name):]
        return s[:s.index("};")]
    site = r"\{ (0x[0-9a-f]+), (\d+), (\d+), \{ ([^}]*) \}, \{ ([^}]*) \} \}"
    s0 = [(int(o, 16), int(n), int(k), _b(st)[:int(n)], _b(ch)[:int(n)]) for o, n, k, st, ch in re.findall(site, table("s0"))]
    nds = int(re.search(r"#define PB_N_DS (\d+)", t).group(1))
    ds = [(int(o, 16), int(n), int(k), _b(st)[:int(n)], _b(ch)[:int(n)]) for o, n, k, st, ch in re.findall(site, table("ds"))][:nds]
    foff = [int(x, 16) for x in re.search(r"pb_ds_foff\[\d+\] = \{([^}]*)\}", t).group(1).split(",")][:nds]
    ptr = [tuple(int(x, 16) for x in m) for m in re.findall(r"\{ (0x[0-9a-f]+), (0x[0-9a-f]+), (0x[0-9a-f]+), (0x[0-9a-f]+) \}", table("ptr"))]
    trees = [(int(a, 16), int(k), int(o), int(n)) for a, k, o, n in re.findall(r"\{ (0x[0-9a-f]+), (-?\d+), (-?\d+), (-?\d+) \}", table("trees"))]
    blk = bytes(int(x, 16) for x in re.findall(r"0x([0-9a-f]{2})", t[t.index("pb_block["):].split("{", 1)[1].split("};")[0]))
    design = re.search(r'#define PB_DESIGN "([^"]+)"', t).group(1)
    build = re.search(r'#define PB_BUILD "([0-9a-f]+)"', t).group(1)
    nblk = int(re.search(r"#define PB_BLOCK_BYTES (\d+)UL", t).group(1))
    assert len(blk) == nblk and len(foff) == len(ds)
    return dict(s0=s0, ds=ds, ds_foff=foff, ptr=ptr, trees=trees, block=blk, design=design, build=build)


# ------------------------------------------------------------------ the loader (shared)
class _Lib:
    def __init__(self, lib):
        self.out, self.violations = bytearray(), []
        self.mu = mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        b = lib
        phoff, = struct.unpack_from("<Q", b, 0x20)
        pes, pn = struct.unpack_from("<HH", b, 0x36)
        hi, segs, dyn = 0, [], None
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
                    mu.mem_write(LIB_AT + ro, struct.pack("<Q", self.stubs[name] + add))
                else:
                    raise AssertionError("unexpected relocation %d" % typ)
        if 7 in tags:
            relocs(tags[7], tags[8])
        if 23 in tags:
            relocs(tags[23], tags[2])
        self.imports = sorted(self.stubs)
        self.ctor, = struct.unpack("<Q", mu.mem_read(LIB_AT + tags[25], 8))
        mu.mem_map(STACK_AT, 0x100000)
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

    def on_stub(self, mu, addr, size, name):
        self.violations.append("unexpected import %s" % name)
        self.ret(-1)

    def on_svc(self, mu, intno, _):
        raise NotImplementedError

    def go(self):
        mu = self.mu
        mu.reg_write(A.UC_ARM64_REG_SP, STACK_AT + 0xFF000)
        mu.reg_write(A.UC_ARM64_REG_LR, SENTINEL)
        try:
            start = self.ctor if self.ctor >= LIB_AT else LIB_AT + self.ctor    # init_array is relocated (RELATIVE) or not
            mu.emu_start(start, SENTINEL, count=50_000_000)
        except UcError as e:
            self.violations.append("emulation error %s at %#x" % (e, mu.reg_read(A.UC_ARM64_REG_PC)))
        return self.out.decode("utf8", "replace")


# ------------------------------------------------------------------ levels 16/17: the coprocessor word steps
class WordRun(_Lib):
    def __init__(self, lib, cp, sites, lose_write=None):
        self.cp, self.sites, self.lose_write, self.writes, self.buf_map, self.files = cp, sites, lose_write, 0, None, {}
        super().__init__(lib)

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
                if not (CP_BASE <= src and src + n <= CP_END and dst == PHYS):
                    self.violations.append("read transfer outside model/buffer %#x->%#x" % (src, dst))
                    return self.ret(1)
                mu.mem_write(self.phys_va(dst, n), bytes(self.cp[src - CP_BASE:src - CP_BASE + n]))
            elif d == 1:
                if not (src == PHYS and CP_BASE <= dst and dst + n <= CP_END):
                    self.violations.append("write transfer outside model/buffer %#x->%#x" % (src, dst))
                    return self.ret(1)
                new = bytes(mu.mem_read(self.phys_va(src, n), n))
                for i in range(n):
                    a = dst + i
                    if new[i] != self.cp[a - CP_BASE]:
                        s = next(((sa, fr, to) for sa, fr, to in self.sites if sa <= a < sa + 4), None)
                        if s is None or new[i] not in (s[1][a - s[0]], s[2][a - s[0]]):
                            self.violations.append("write changes %#x: not a listed site's from/to byte" % a)
                self.writes += 1
                if self.lose_write is not None and self.writes == self.lose_write:
                    return self.ret(0)                                  # the transfer "succeeds" but nothing lands
                self.cp[dst - CP_BASE:dst - CP_BASE + n] = new
            else:
                self.violations.append("transfer direction %d" % d)
                return self.ret(1)
            self.ret(0)
        else:
            self.violations.append("unexpected import %s" % name)
            self.ret(-1)

    def on_svc(self, mu, intno, _):
        nr = self.x(8)
        a0, a1, a2, a3, a4, a5 = (self.x(i) for i in range(6))
        if nr == 56:                                                    # openat
            p = self.cstr(a1)
            if p == RESULT:
                return self.ret(3)
            if p == "/dev/mem":
                return self.ret(4)
            return self.ret(-2)
        if nr == 64:                                                    # write
            if a0 == 3:
                self.out += bytes(mu.mem_read(a1, a2))
                return self.ret(a2)
            return self.ret(-9)
        if nr in (63, 61):
            return self.ret(-9)
        if nr in (57, 175):
            return self.ret(0)
        if nr == 222:                                                   # mmap(0, len, prot, flags, fd, off): /dev/mem at the buffer only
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


def run_words(lib, cp, words, **kw):
    """Run a level 16/17 library on the model coprocessor memory `cp` (a bytearray, changed in place): (run, text, outcome)."""
    r = WordRun(lib, cp, words, **kw)
    t = r.go()
    return r, t, outcome(t)


def coprocessor(cpapp):
    """The model coprocessor memory: cpapp-b.bin at CP_BASE, zero above."""
    m = bytearray(CP_END - CP_BASE)
    m[:len(cpapp)] = cpapp
    return m


def with_sites(mem, sites):
    """mem with a level 5/6 design's site bytes applied (each site must hold its old bytes)."""
    m = bytearray(mem)
    for a, (o, n) in sites.items():
        assert m[a - CP_BASE:a - CP_BASE + len(o)] == o, "site %#x is not as the design expects" % a
        m[a - CP_BASE:a - CP_BASE + len(n)] = n
    return m


# ------------------------------------------------------------------ levels 36/37/38: the main-process PB steps
class Proc:
    """Copy-on-write model of im.elf's memory: appFw.so mapped at APP (relocated) + an overlay of written pages + anonymous maps."""

    def __init__(self, appfw):
        phoff, = struct.unpack_from("<Q", appfw, 0x20)
        pes, pn = struct.unpack_from("<HH", appfw, 0x36)
        segs = []
        for i in range(pn):
            t, fl, off, va, pa, fs, ms, al = struct.unpack_from("<IIQQQQQQ", appfw, phoff + i * pes)
            if t == 1:
                segs.append((off, va, fs, ms, fl))
        self.segs = segs
        top = max(va + ms for off, va, fs, ms, fl in segs)
        img = bytearray((top + PG - 1) & ~(PG - 1))
        for off, va, fs, ms, fl in segs:
            img[va:va + fs] = appfw[off:off + fs]
        shoff, = struct.unpack_from("<Q", appfw, 0x28)
        shes, shn, shstr = struct.unpack_from("<HHH", appfw, 0x3A)
        sh = [struct.unpack_from("<IIQQQQIIQQ", appfw, shoff + i * shes) for i in range(shn)]
        names = appfw[sh[shstr][4]:sh[shstr][4] + sh[shstr][5]]
        nm = lambda o: names[o:names.index(0, o)].decode()
        rela = next(s for s in sh if nm(s[0]) == ".rela.dyn")
        self.relocs = {}
        for k in range(rela[4], rela[4] + rela[5], 24):
            ro, info, add = struct.unpack_from("<QQq", appfw, k)
            if info & 0xFFFFFFFF == 1027:                                # R_AARCH64_RELATIVE: load base + addend in the live process
                struct.pack_into("<Q", img, ro, APP + add)
                self.relocs[ro] = add
        self.image = bytes(img)
        self.top = len(img)
        self.maps = []
        for off, va, fs, ms, fl in segs:
            lo, fend, mend = va & ~(PG - 1), (va + fs + PG - 1) & ~(PG - 1), (va + ms + PG - 1) & ~(PG - 1)
            perms = ("r" if fl & 4 else "-") + ("w" if fl & 2 else "-") + ("x" if fl & 1 else "-") + "p"
            self.maps.append((APP + lo, APP + fend, perms, off & ~(PG - 1), "/usr/lib/appFw.so"))
            if mend > fend:
                self.maps.append((APP + fend, APP + mend, perms, 0, ""))
        self.over, self.anon, self.next_anon, self.heap = {}, [(HEAP, HEAP + 0x100000, "rw-p")], ANON, HEAP

    def clone(self):
        c = copy.copy(self)
        c.over = {k: bytearray(v) for k, v in self.over.items()}
        c.anon = list(self.anon)
        return c

    def mapped(self, a, n):
        return (APP <= a and a + n <= APP + self.top) or any(s <= a and a + n <= e for s, e, _ in self.anon)

    def _page(self, p):
        if p in self.over:
            return self.over[p]
        if APP <= p < APP + self.top:
            return self.image[p - APP:p - APP + PG]
        return bytes(PG)

    def read(self, a, n):
        if not self.mapped(a, n):
            return None
        out = bytearray()
        while n:
            p, o = a & ~(PG - 1), a & (PG - 1)
            k = min(n, PG - o)
            out += self._page(p)[o:o + k]
            a, n = a + k, n - k
        return bytes(out)

    def write(self, a, data):
        if not self.mapped(a, len(data)):
            return False
        i = 0
        while i < len(data):
            p, o = (a + i) & ~(PG - 1), (a + i) & (PG - 1)
            k = min(len(data) - i, PG - o)
            if p not in self.over:
                self.over[p] = bytearray(self._page(p))
            self.over[p][o:o + k] = data[i:i + k]
            i += k
        return True

    def mmap(self, n, perms):
        n = (n + PG - 1) & ~(PG - 1)
        a = self.next_anon
        self.next_anon += n + PG
        self.anon.append((a, a + n, perms))
        return a

    def maps_text(self):
        rows = list(self.maps) + [(s, e, p, 0, "") for s, e, p in self.anon]
        return "".join("%x-%x %s %08x %s %-26d%s\n" % (s, e, p, o, "b3:0f" if path else "00:00", 1234 if path else 0, path)
                       for s, e, p, o, path in sorted(rows)).encode()

    def build_tree(self, container, items):
        """A balanced binary search tree of (key, value) items at container (+0x10 = root)."""
        items = sorted(items)

        def node(lo, hi):
            if lo >= hi:
                return 0
            m = (lo + hi) // 2
            a = self.heap
            self.heap += 0x30
            l, r = node(lo, m), node(m + 1, hi)
            self.write(a + 0x10, struct.pack("<QQii", l, r, items[m][0], items[m][1]))
            return a
        self.write(APP + container + 0x10, struct.pack("<Q", node(0, len(items))))

    def tree_node(self, container, key):
        n, = struct.unpack("<Q", self.read(APP + container + 0x10, 8))
        while n:
            k, = struct.unpack("<i", self.read(n + 0x20, 4))
            if k == key:
                return n
            n, = struct.unpack("<Q", self.read(n + (0x10 if key < k else 0x18), 8))
        return None

    def tree_value(self, container, key):
        n = self.tree_node(container, key)
        return struct.unpack("<i", self.read(n + 0x24, 4))[0] if n else None

    def diff_pages(self, other):
        """Pages of appFw.so's span that differ between two model processes."""
        return [p for p in sorted(set(self.over) | set(other.over)) if APP <= p < APP + self.top and self._page(p) != other._page(p)]


def pb_model(appfw, design):
    """The model process for a PB design: appFw.so relocated, and each std::map container of the design as a tree holding the design's
    keys at their stock values among 16 neighbouring filler keys."""
    P = Proc(appfw)
    by = {}
    for c, key, old, new in design["trees"]:
        by.setdefault(c, {})[key] = old
    for c, keys in by.items():
        lo, hi = min(keys) - 8, max(keys) + 8
        items = [(k, keys.get(k, 900 + (k - lo))) for k in range(lo, hi + 1)]
        P.build_tree(c, items)
    return P


class PBRun(_Lib):
    def __init__(self, lib, proc, lose_write=None, fail_mmap=False):
        self.proc, self.lose_write, self.fail_mmap, self.pwrites, self.fds = proc, lose_write, fail_mmap, 0, {}
        super().__init__(lib)

    def on_svc(self, mu, intno, _):
        nr = self.x(8)
        a0, a1, a2, a3, a4, a5 = (self.x(i) for i in range(6))
        P = self.proc
        if nr == 56:                                                    # openat
            p = self.cstr(a1)
            fd = 3 + len(self.fds)
            if p == RESULT:
                self.fds[fd] = ["result"]
            elif p == "/proc/self/maps":
                self.fds[fd] = ["maps", P.maps_text(), 0]
            elif p == "/proc/self/mem":
                self.fds[fd] = ["mem"]
            else:
                return self.ret(-2)
            return self.ret(fd)
        f = self.fds.get(a0)
        if nr == 64:                                                    # write
            if f and f[0] == "result":
                self.out += bytes(mu.mem_read(a1, a2))
                return self.ret(a2)
            return self.ret(-9)
        if nr == 63:                                                    # read
            if f and f[0] == "maps":
                chunk = f[1][f[2]:f[2] + a2]
                f[2] += len(chunk)
                mu.mem_write(a1, chunk)
                return self.ret(len(chunk))
            return self.ret(-9)
        if nr == 67:                                                    # pread64(fd, buf, n, off)
            if not (f and f[0] == "mem"):
                return self.ret(-9)
            d = P.read(a3, a2)
            if d is None:
                return self.ret(-5)
            mu.mem_write(a1, d)
            return self.ret(a2)
        if nr == 68:                                                    # pwrite64(fd, buf, n, off)
            if not (f and f[0] == "mem"):
                return self.ret(-9)
            self.pwrites += 1
            data = bytes(mu.mem_read(a1, a2))
            if self.lose_write is not None and self.pwrites == self.lose_write:
                return self.ret(a2)                                     # "succeeds", but nothing lands
            return self.ret(a2 if P.write(a3, data) else -5)
        if nr == 57:
            self.fds.pop(a0, None)
            return self.ret(0)
        if nr in (61, 175):
            return self.ret(-9 if nr == 61 else 0)
        if nr == 222:                                                   # mmap(0, len, prot, flags, -1, 0): anonymous only
            if a4 != 0xFFFFFFFFFFFFFFFF or a3 != 0x22 or self.fail_mmap:
                if not self.fail_mmap:
                    self.violations.append("mmap not anonymous: flags %#x fd %d" % (a3, a4))
                return self.ret(-12)
            return self.ret(P.mmap(a1, {5: "r-xp", 3: "rw-p"}.get(a2, "?")))
        if nr == 215:
            P.anon = [(s, e, p) for s, e, p in P.anon if s != a0]
            return self.ret(0)
        self.violations.append("unexpected syscall %d" % nr)
        self.ret(-38)


def run_pb(lib, proc, **kw):
    """Run a level 36/37/38 library in the model process `proc` (changed in place): (run, text)."""
    r = PBRun(lib, proc, **kw)
    return r, r.go()


def pb_state(P, d):
    """{'stock'} / {'target'} / a mix, over every site, data word, pointer and tree value of the design (label slots excluded)."""
    st = set()
    for va, n, k, o, c in d["s0"]:
        if k == 1:
            got = P.read(APP + va, n)
            st.add("stock" if got == o else "target" if got == c else "other")
    for va, n, k, o, c in d["ds"]:
        if k == 1:
            got = P.read(APP + va, n)
            st.add("stock" if got == o else "target" if got == c else "other")
    for va, fo, ot, no in d["ptr"]:
        v, = struct.unpack("<Q", P.read(APP + va, 8))
        st.add("stock" if v == APP + ot else "target")
    for c_, key, old, new in d["trees"]:
        v = P.tree_value(c_, key)
        st.add("stock" if v == old else "target" if v == new else "other")
    return st
