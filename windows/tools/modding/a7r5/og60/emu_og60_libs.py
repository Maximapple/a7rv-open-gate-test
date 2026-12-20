#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Runs libraries built from Arcane Lantern's helper/readcheck.c (https://github.com/ArcaneLantern); the transfer rules follow AL's
# emu_a7r5_write.py docstring (whose engine, emu_built.py, is unpublished). Our own harness (2026-12-09), extending emu_cp_a7r5.py
# (the engine) to levels 5/6 (MULTI_REC) and 19/20.
"""Run the built 4K 59.94p / 50p open-gate libraries m5/m6 (og60_a7r5_v6), o19/o20 (ogfile2560_60p_a7r5_v1) and h19/h20
(encmem_a7r5_v1) in Unicorn against a model A7R V. Offline.

  python -I emu_og60_libs.py <cpapp-b.bin> <av-cam.bin> <libmpr.so> <AL CT6 dir>

The EXACT .so files that would go to the camera are loaded and their constructor run; every svc and libsencore import is answered by the model.
m5/m6 (levels 5/6): coprocessor memory = cpapp-b.bin at 0x108000 + the pointer chain 0x1774e9c -> control -> +0x690 -> parameter object
  {vtable, 37, ids 0xdb36dc, 0, records 0x24d506c} -> 0x160-byte stored records; the 0x820 record (index 21) holds the stored record of the
  design's stock (60 Hz or 50 Hz, the camera's own calculator via AL's emu_drvparam), the others a filler. A transfer towards the coprocessor
  may change only listed bytes, and only to their from/to bytes. Cases: apply / again / put back (byte-exact) on stock 60 Hz and 50 Hz, on
  top of AL's R5 + C16 (the open gate as run on the body), foreign bytes in a table site, a record of neither variant, a lost write (undo),
  0x820 missing from the id list, a half-applied state, and AL's R5/C16 headers sharing no byte with m5.
o19/o20 (levels 19/20): av-cam.bin mapped from /dev/mem at 0x401000000 (+ the kernel's view by pread64), libmpr.so in the process (found
  in /proc/self/maps; writes through /proc/self/mem). Cases: refused on a stock camera (no encoder step), apply on top of L19 / N19 / M19
  (AL's headers applied as data), again, put back to the L19 state byte-exact, a foreign descriptor byte, a lost write.
h19/h20 (levels 19/20): one av-cam.bin word on top of an encoder step, with and without o19, and the put-back orders that must refuse.
"""
import json
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import emu_cp_a7r5 as F  # noqa: E402
from unicorn import arm64_const as A  # noqa: E402

BASE, CP_END = 0x108000, 0x2600000
IMAGER, CTRL, OBJ, CTRL_DRVPARAM = 0x1774E9C, 0x1500000, 0x1500800, 0x690
IDS, RECS, REC, COUNT, VTABLE = 0xDB36DC, 0x24D506C, 0x160, 37, 0xDB4D94
INDEX = 21
AVCAM_PHYS, AV_VA = 0x401000000, 0x40000000
LM_AT, LM_MAP = 0x7F82D15000, 0x2E9000
ok = F.ok


def arr_bytes(s):
    return bytes(int(x, 16) for x in s.split(",") if x.strip())


def parse_sensor(p):
    t = Path(p).read_text(encoding="utf8")
    sites = F.parse_sites(p)
    m = {}
    if "MULTI_REC" in t:
        offs = [int(x, 16) for x in re.search(r"rec_offs\[REC_BYTES\] = \{([^}]*)\}", t).group(1).split(",")]
        def three(name):
            body = re.search(name + r"\[N_RECS\]\[REC_VARIANTS\]\[REC_BYTES\] = (.*);", t).group(1)
            return [arr_bytes(x) for x in re.findall(r"\{ ([0-9a-fx, ]+) \}", body)]
        modes = [int(x, 16) for x in re.search(r"rec_modes\[N_RECS\] = \{([^}]*)\}", t).group(1).split(",")]
        m = {"offs": offs, "stock": three("rec_stock"), "new": three("rec_new"), "modes": modes}
    return sites, m


def parse_mp(p):
    t = Path(p).read_text(encoding="utf8")
    out = {}
    for name in ("mp_av", "mp_lm"):
        body = t.split("mp_site %s[] = {" % name)[1].split("};")[0]
        out[name] = [(int(a, 16), int(n), int(k), arr_bytes(s)[:int(n)], arr_bytes(c)[:int(n)])
                     for a, n, k, s, c in re.findall(r"\{ (0x[0-9a-f]+), (\d+), (\d+), \{([^}]*)\}, \{([^}]*)\} \}", t[t.index(body):t.index(body) + len(body)])]
    first = int(re.search(r"MP_AV_FIRST (0x[0-9a-f]+)", t).group(1), 16)
    span = int(re.search(r"MP_AV_BYTES (0x[0-9a-f]+)", t).group(1), 16)
    return out, first, span


class Run(F.Run):
    """emu_fullwin's loader and level-16 model, with: any site length (allowed bytes per address), the larger coprocessor model, and the
    level 19/20 world (av-cam.bin by /dev/mem mmap + pread64, libmpr.so by /proc/self/maps + /proc/self/mem)."""

    def __init__(self, lib, cp, allowed, lose_write=None, av=None, lm=None, av_first=0, av_span=0):
        super().__init__(lib, cp, [], lose_write)
        self.allowed, self.av, self.lm, self.av_first, self.av_span = allowed, av, lm, av_first, av_span
        self.av_map = None
        self.maps_pos = None
        self.lm_writes = []
        if lm is not None:
            self.mu.mem_map(LM_AT, LM_MAP)
            self.mu.mem_write(LM_AT, bytes(lm[:LM_MAP]))

    def on_stub(self, mu, addr, size, name):
        if name != "sen_dma_transfer":
            return super().on_stub(mu, addr, size, name)
        d, src, dst, n = self.x(0) & 0xFFFFFFFF, self.x(1), self.x(2), self.x(3) & 0xFFFFFFFF
        if n % 64 or (src | dst) & 63 or n > 0x1000:
            self.violations.append("transfer not whole aligned lines: dir %d %#x->%#x %d" % (d, src, dst, n))
            return self.ret(1)
        if d == 0:
            if not (BASE <= src and src + n <= CP_END and dst == F.PHYS):
                self.violations.append("read transfer outside model/buffer %#x->%#x" % (src, dst))
                return self.ret(1)
            mu.mem_write(self.phys_va(dst, n), bytes(self.cp[src - BASE:src - BASE + n]))
        elif d == 1:
            if not (src == F.PHYS and BASE <= dst and dst + n <= CP_END):
                self.violations.append("write transfer outside model/buffer %#x->%#x" % (src, dst))
                return self.ret(1)
            new = bytes(mu.mem_read(self.phys_va(src, n), n))
            for i in range(n):
                a = dst + i
                if new[i] != self.cp[a - BASE] and new[i] not in self.allowed.get(a, ()):
                    self.violations.append("write changes %#x (%02x->%02x): not a listed byte's from/to" % (a, self.cp[a - BASE], new[i]))
            self.writes += 1
            if self.lose_write is not None and self.writes == self.lose_write:
                return self.ret(0)
            self.cp[dst - BASE:dst - BASE + n] = new
        else:
            self.violations.append("transfer direction %d" % d)
            return self.ret(1)
        self.ret(0)

    MAPS = b"5500000000-5500010000 r-xp 00000000 b3:0f 11 /usr/bin/pmcacmd\n%x-%x r-xp 00000000 b3:0f 4242 /usr/lib/libmpr.so\n" % (LM_AT, LM_AT + LM_MAP)

    def on_svc(self, mu, intno, _):
        nr = self.x(8)
        a0, a1, a2, a3, a4, a5 = (self.x(i) for i in range(6))
        if self.av is None:
            return super().on_svc(mu, intno, _)
        if nr == 56:
            p = self.cstr(a1)
            fd = {F.RESULT: 3, "/dev/mem": 4, "/proc/self/maps": 5, "/proc/self/mem": 6}.get(p)
            if fd == 5:
                self.maps_pos = 0
            return self.ret(fd if fd else -2)
        if nr == 63 and a0 == 5:                                            # read /proc/self/maps
            chunk = self.MAPS[self.maps_pos:self.maps_pos + a2]
            mu.mem_write(a1, chunk)
            self.maps_pos += len(chunk)
            return self.ret(len(chunk))
        if nr == 222:                                                       # mmap(0, len, prot, flags, fd, off): the av-cam.bin tables only
            if a4 != 4 or a5 != AVCAM_PHYS + self.av_first or a1 != self.av_span:
                self.violations.append("mmap not the av-cam.bin tables: fd %d off %#x len %#x" % (a4, a5, a1))
                return self.ret(-1)
            mu.mem_map(AV_VA, a1)
            mu.mem_write(AV_VA, bytes(self.av[self.av_first:self.av_first + a1]))
            self.av_map = a1
            return self.ret(AV_VA)
        if nr == 215:                                                       # munmap: the mapping's bytes are the model's av-cam.bin
            if self.av_map and a0 == AV_VA:
                got = bytes(mu.mem_read(AV_VA, self.av_map))
                for i, (x, y) in enumerate(zip(self.av[self.av_first:self.av_first + self.av_map], got)):
                    if x != y and y not in self.allowed.get(("av", self.av_first + i), ()):
                        self.violations.append("av-cam.bin %#x changed %02x->%02x: not a listed byte" % (self.av_first + i, x, y))
                if self.lose_write is None:
                    self.av[self.av_first:self.av_first + self.av_map] = got
                mu.mem_unmap(AV_VA, self.av_map)
                self.av_map = None
            return self.ret(0)
        if nr == 67:                                                        # pread64 on /dev/mem: the kernel's own view = the mapping
            if a0 != 4 or not (AVCAM_PHYS + self.av_first <= a3 and a3 + a2 <= AVCAM_PHYS + self.av_first + self.av_span):
                self.violations.append("pread64 outside the av-cam.bin tables: fd %d %#x" % (a0, a3))
                return self.ret(-14)
            mu.mem_write(a1, bytes(mu.mem_read(AV_VA + a3 - AVCAM_PHYS - self.av_first, a2)))
            return self.ret(a2)
        if nr == 68:                                                        # pwrite64 on /proc/self/mem: libmpr.so only
            if a0 != 6 or not (LM_AT <= a3 and a3 + a2 <= LM_AT + LM_MAP):
                self.violations.append("pwrite64 outside libmpr.so: fd %d %#x" % (a0, a3))
                return self.ret(-14)
            data = bytes(mu.mem_read(a1, a2))
            for i, y in enumerate(data):
                if y != self.lm[a3 - LM_AT + i] and y not in self.allowed.get(("lm", a3 - LM_AT + i), ()):
                    self.violations.append("libmpr.so %#x -> %02x: not a listed byte" % (a3 - LM_AT + i, y))
            mu.mem_write(a3, data)
            self.lm[a3 - LM_AT:a3 - LM_AT + a2] = data
            self.lm_writes.append(a3 - LM_AT)
            return self.ret(a2)
        return super().on_svc(mu, intno, _)


def outcome(t):
    return F.outcome(t)


# ------------------------------------------------------------------ m5 / m6 (levels 5/6)

def model_cp(img, rec820, ids_ok=True, index=INDEX):
    cp = bytearray(CP_END - BASE)
    cp[:len(img)] = img
    put = lambda a, b: cp.__setitem__(slice(a - BASE, a - BASE + len(b)), b)
    put(IMAGER, struct.pack("<I", CTRL))
    put(CTRL + CTRL_DRVPARAM, struct.pack("<I", OBJ))
    put(OBJ, struct.pack("<5I", VTABLE, COUNT, IDS, 0, RECS))
    for k in range(COUNT):
        put(RECS + k * REC, bytes([0x5A]) * REC)
    put(RECS + index * REC, rec820)
    if not ids_ok:
        put(IDS + 4 * index, struct.pack("<I", 0xFFFF))
    return cp


def allowed_for(sites, recm, variant, extra=(), index=INDEX):
    al = {}
    for a, (o, n) in list(sites.items()) + list(extra):
        for i in range(len(o)):
            al.setdefault(a + i, set()).update((o[i], n[i]))
    ra = RECS + index * REC
    for j, off in enumerate(recm["offs"]):
        al.setdefault(ra + off, set()).update((recm["stock"][variant][j], recm["new"][variant][j]))
    return al


def apply_sites(cp, sites, which=1):
    for a, (o, n) in sites.items():
        cp[a - BASE:a - BASE + len(o)] = (o, n)[which]


# og60_a7r5_v6: mode 0x820 on the 3x3 movie read opened to the full height, records 2/3 for 3168x2112 -> 3840x2560, a 2,340-row 59.94p frame
OG60 = dict(apply="m5", putback="m6", header="expected_sites_og60_a7r5_v6.h", mode=0x820, index=21, nsites=21,
            foreign=((0xDB4214 + 2, "a timing-row byte"), (0x1102DC0, "the column-map word"),
                     (0x11024EC, "a neighbouring matrix column (4) in a window word"), (0xDB4BA8 + 8, "the sensor-class row's next field"),
                     (0xD2AF08 + 0x88, "a byte of 0x820's phase-detect (ZPD) record")),
            others=())


def sensor_cases(img, ct6, design, c):
    """apply / again / put back / stacking / refusals / lost writes for one levels-5/6 MULTI_REC sensor step (c: its letters, header,
    mode, index, site count, two foreign-byte addresses, and other headers of ours it must share no byte with)"""
    H = Path(ct6) / "helper"
    lib = lambda n: (Path(ct6) / "helper_a7r5" / ("libJit_a7r5_%s.so" % n)).read_bytes()
    ap, pb = lib(c["apply"]), lib(c["putback"])
    A_, U_, IX, M = c["apply"], c["putback"], c["index"], c["mode"]
    sites, recm = parse_sensor(H / c["header"])
    ok(recm["modes"] == [M] and len(sites) == c["nsites"], "header: %d table sites + the stored record of %#x (%d listed bytes)" % (c["nsites"], M, len(recm["offs"])))
    sr = design["stored_records"][hex(M)]
    st = {v: bytes.fromhex(sr[v]["stock"]) for v in ("ntsc", "pal")}
    de = {v: bytes.fromhex(sr[v]["design"]) for v in ("ntsc", "pal")}
    ok(all(bytes(st[v][k] for k in recm["offs"]) == recm["stock"][j] and bytes(de[v][k] for k in recm["offs"]) == recm["new"][j]
           for j, v in enumerate(("ntsc", "pal"))) and all(st[v][k] == de[v][k] for v in st for k in range(REC) if k not in recm["offs"]),
       "header record bytes = the design's stored records (every changed byte listed, both variants)")
    r5, _ = parse_sensor(H / "expected_sites_ogh2560_a7r5_v1.h")
    c16w, _ = F.parse_words(H / "expected_words_vwin_a7r5_v2.h")
    c16 = {a: (o, n) for a, o, n in c16w}
    others = [("R5", r5), ("C16", c16)] + [(n, parse_sensor(H / h)[0]) for n, h in c["others"]]
    for name, other in others:
        ok(not any(a < b + len(ob[0]) and b < a + len(o[0]) for a, o in sites.items() for b, ob in other.items()), "%s and %s share no byte" % (A_, name))

    for j, v in enumerate(("ntsc", "pal")):
        V = "60 Hz" if v == "ntsc" else "50 Hz"
        stock = model_cp(img, st[v], index=IX)
        al = allowed_for(sites, recm, j, index=IX)
        expect = bytearray(stock)
        apply_sites(expect, sites)
        expect[RECS + IX * REC - BASE:RECS + IX * REC - BASE + REC] = de[v]
        cp = bytearray(stock)
        r, t, o = run(ap, cp, al)
        ok(o == "DONE" and not r.violations and cp == expect, ("%s stock: " + A_ + " DONE, memory = stock + the design exactly (%s)") % (V, o))
        ok(("the stored records are the %s variant" % ("NTSC (60 Hz)" if v == "ntsc" else "PAL (50 Hz)")) in t, ("%s: " + A_ + " names the %s variant") % (V, V))
        idle = "NOTHING TO DO"
        r, t, o = run(ap, cp, al)
        ok(o == idle and r.writes == 0 and cp == expect, ("%s: " + A_ + " again: %s, no transfer towards the coprocessor") % (V, idle))
        r, t, o = run(pb, cp, al)
        ok(o == "DONE" and not r.violations and cp == stock, ("%s: " + U_ + " DONE, memory = stock byte for byte (%s)") % (V, o))
        r, t, o = run(pb, cp, al)
        ok(o == idle and r.writes == 0, ("%s: " + U_ + " on stock: %s, no transfer") % (V, idle))
        # on top of AL's R5 + C16 (the full-height open gate as run on the body; table sites + window words)
        og = bytearray(stock)
        apply_sites(og, r5)
        for a, (o_, n_) in c16.items():
            og[a - BASE:a - BASE + 4] = n_
        cp = bytearray(og)
        exp2 = bytearray(og)
        apply_sites(exp2, sites)
        exp2[RECS + IX * REC - BASE:RECS + IX * REC - BASE + REC] = de[v]
        r, t, o = run(ap, cp, al)
        ok(o == "DONE" and not r.violations and cp == exp2, ("%s on R5 + C16: " + A_ + " DONE, only its own bytes change") % V)
        r, t, o = run(pb, cp, al)
        ok(o == "DONE" and cp == og, ("%s on R5 + C16: " + U_ + " DONE, back to the R5 + C16 state byte for byte") % V)
        # a half-applied state (tables applied, record stock): the apply finishes it; the put back from the half state puts back what is there
        half = bytearray(stock)
        apply_sites(half, sites)
        cp = bytearray(half)
        r, t, o = run(ap, cp, al)
        ok(o == "DONE" and cp == expect, ("%s half-applied (tables, record stock): " + A_ + " completes it") % V)
        cp = bytearray(half)
        r, t, o = run(pb, cp, al)
        ok(o == "DONE" and cp == stock, ("%s half-applied: " + U_ + " puts it back to stock") % V)
    stock = model_cp(img, st["ntsc"], index=IX)
    al = allowed_for(sites, recm, 0, index=IX)
    # foreign bytes in a table site (the timing row) and in the column-map word
    for a, what in c["foreign"]:
        cp = bytearray(stock)
        cp[a - BASE] ^= 0x40
        before = bytes(cp)
        r, t, o = run(ap, cp, al)
        ok(o == "NOTHING WRITTEN" and r.writes == 0 and bytes(cp) == before, ("foreign bytes in %s: " + A_ + " refuses, nothing written") % what)
    # a stored record of neither variant
    cp = bytearray(stock)
    ra = RECS + IX * REC - BASE
    cp[ra + recm["offs"][3]] ^= 0x11
    before = bytes(cp)
    r, t, o = run(ap, cp, al)
    ok(o == "NOTHING WRITTEN" and r.writes == 0 and bytes(cp) == before and "neither timing variant" in t, "record of neither variant: " + A_ + " refuses, nothing written")
    # 0x820 missing from the id list
    cp = model_cp(img, st["ntsc"], ids_ok=False, index=IX)
    before = bytes(cp)
    r, t, o = run(ap, cp, al)
    ok(o == "NOTHING WRITTEN" and r.writes == 0 and bytes(cp) == before and "was not found" in t, "%#x not in the id list: %s refuses, nothing written" % (M, A_))
    # a lost write: the undo puts back every touched site
    cp = bytearray(stock)
    nw = run(ap, cp, al)[0].writes                      # this step's transfers towards the coprocessor: lose the first, the 4th, the last
    for lose in sorted({1, min(4, nw), nw}):
        cp = bytearray(stock)
        r, t, o = run(ap, cp, al, lose_write=lose)
        ok(o == "NOT DONE (everything put back)" and cp == stock, "write %d lost: NOT DONE, memory = stock (%s)" % (lose, o))


def run(lib, cp, allowed, **kw):
    r = Run(lib, cp, allowed, **kw)
    t = r.go()
    if r.violations:
        print("      violations:", r.violations[:4])
    return r, t, outcome(t)


# ------------------------------------------------------------------ o19 / o20

def q_cases(av0, lm0, ct6):
    H = Path(ct6) / "helper"
    lib = lambda n: (Path(ct6) / "helper_a7r5" / ("libJit_a7r5_%s.so" % n)).read_bytes()
    o19, o20 = lib("o19"), lib("o20")
    q, first, span = parse_mp(H / "expected_mp_ogfile2560_60p_a7r5_v1.h")
    ok(sum(1 for e in q["mp_av"] if e[2]) == 90 and not any(e[2] for e in q["mp_lm"]), "header: 90 av-cam.bin sites, no libmpr.so site")
    enc = {n: parse_mp(H / ("expected_mp_ogfile2560_hs_s_a7r5_%s.h" % n))[0] for n in ("v1", "v2", "v3")}

    def state(*designs):
        av, lm = bytearray(av0), bytearray(lm0)
        for d in designs:
            for off, n, k, s, c in d["mp_av"]:
                if k:
                    av[off:off + n] = c
            for off, n, k, s, c in d["mp_lm"]:
                if k:
                    lm[off:off + n] = c
        return av, lm

    al = {}
    for off, n, k, s, c in q["mp_av"]:
        if k:
            for i in range(n):
                al.setdefault(("av", off + i), set()).update((s[i], c[i]))
    qs = {off: (s, c) for off, n, k, s, c in q["mp_av"] if k}
    for name in ("v1", "v2", "v3"):
        ok(not any(off < o2 + n2 and o2 < off + len(s) for off, (s, _) in qs.items() for o2, n2, k2, _, _ in enc[name]["mp_av"] if k2),
           "o19 and the encoder step %s share no site" % name)

    def go(lib, av, lm, **kw):
        r = Run(lib, bytearray(CP_END - BASE), al, av=av, lm=lm, av_first=first, av_span=span, **kw)
        t = r.go()
        if r.violations:
            print("      violations:", r.violations[:4])
        return r, t, outcome(t)

    av, lm = state()
    b = (bytes(av), bytes(lm))
    r, t, o = go(o19, av, lm)
    ok(o == "NOTHING WRITTEN" and (bytes(av), bytes(lm)) == b and "is not as in the file" in t, "stock camera (no encoder step): o19 refuses, nothing written")
    r, t, o = go(o20, av, lm)
    ok(o == "NOTHING WRITTEN" and (bytes(av), bytes(lm)) == b, "stock camera: o20 refuses, nothing written")
    for step, name in (("L19", "v2"), ("N19", "v1"), ("M19", "v3")):
        av, lm = state(enc[name])
        base = (bytes(av), bytes(lm))
        exp = bytearray(av)
        for off, (s, c) in qs.items():
            exp[off:off + len(c)] = c
        r, t, o = go(o19, av, lm)
        ok(o == "DONE" and not r.violations and av == exp and bytes(lm) == base[1], "on %s: o19 DONE, only its 90 sites change (%s)" % (step, o))
        r, t, o = go(o19, av, lm)
        ok(o == "NOTHING TO DO" and av == exp, "on %s: o19 again: NOTHING TO DO" % step)
        r, t, o = go(o20, av, lm)
        ok(o == "DONE" and (bytes(av), bytes(lm)) == base, "on %s: o20 DONE, back to the %s state byte for byte" % (step, step))
    av, lm = state(enc["v2"])
    off = next(iter(sorted(qs)))
    av[off] ^= 0x01
    b = (bytes(av), bytes(lm))
    r, t, o = go(o19, av, lm)
    ok(o == "NOTHING WRITTEN" and (bytes(av), bytes(lm)) == b, "a foreign byte in a descriptor: o19 refuses, nothing written")
    # o20 must run before the encoder step's put back: with L19 put back (stock) and o19's sites applied, o20 refuses
    av, lm = state()
    for o_, (s, c) in qs.items():
        av[o_:o_ + len(c)] = c
    r, t, o = go(o20, av, lm)
    ok(o == "NOTHING WRITTEN", "o19's sites with the encoder step already put back: o20 refuses (the kit's put back runs o20 before M20)")



# ------------------------------------------------------------------ h19 / h20
def h_cases(av0, lm0, ct6):
    """encmem_a7r5_v1: one word of unit-type row 3 on top of an encoder step, with and without o19, and the orders the other steps refuse"""
    H = Path(ct6) / "helper"
    lib = lambda n: (Path(ct6) / "helper_a7r5" / ("libJit_a7r5_%s.so" % n)).read_bytes()
    q, first, span = parse_mp(H / "expected_mp_encmem_a7r5_v1.h")
    o, ofirst, ospan = parse_mp(H / "expected_mp_ogfile2560_60p_a7r5_v1.h")
    enc = {n: parse_mp(H / ("expected_mp_ogfile2560_hs_s_a7r5_%s.h" % n)) for n in ("v1", "v2", "v3")}
    sites = [e for e in q["mp_av"] if e[2]]
    ok(sites == [(0x38CEE8, 4, 1, bytes.fromhex("74040000"), bytes.fromhex("86040000"))] and not any(e[2] for e in q["mp_lm"]),
       "header: one av-cam.bin word (0x38cee8, block 0x474 -> 0x486), no libmpr.so site")
    ok(bytes(av0[0x38CEE4:0x38CEF4]) == bytes.fromhex("00000000730400007604000079040000"), "the firmware file's row 3 is not the site's stock bytes")

    def state(*designs):
        av, lm = bytearray(av0), bytearray(lm0)
        for d in designs:
            for buf, name in ((av, "mp_av"), (lm, "mp_lm")):
                for off, n, k, s, c in d[name]:
                    if k:
                        buf[off:off + n] = c
        return av, lm

    def go(name, av, lm, tabs=(q, first, span), **kw):
        al = {}
        for key, tab in (("av", "mp_av"), ("lm", "mp_lm")):
            for off, n, k, s, c in tabs[0][tab]:
                if k:
                    for i in range(n):
                        al.setdefault((key, off + i), set()).update((s[i], c[i]))
        r = Run(lib(name), bytearray(CP_END - BASE), al, av=av, lm=lm, av_first=tabs[1], av_span=tabs[2], **kw)
        t = r.go()
        if r.violations:
            print("      violations:", r.violations[:4])
        return r, t, outcome(t)

    O = (o, ofirst, ospan)
    for nm in ("h19", "h20"):
        av, lm = state()
        b = (bytes(av), bytes(lm))
        r, t, res = go(nm, av, lm)
        ok(res == "NOTHING WRITTEN" and (bytes(av), bytes(lm)) == b, "stock camera (no encoder step): %s refuses, nothing written" % nm)
    for step, v in (("L19", "v2"), ("N19", "v1"), ("M19", "v3")):
        for with_o in (False, True):
            on = step + (" + o19" if with_o else "")
            av, lm = state(enc[v][0], *([o] if with_o else []))
            base = (bytes(av), bytes(lm))
            exp = bytearray(av)
            exp[0x38CEE8:0x38CEEC] = bytes.fromhex("86040000")
            r, t, res = go("h20", av, lm)
            ok(res == "NOTHING TO DO" and (bytes(av), bytes(lm)) == base, "on %s, not applied: h20 NOTHING TO DO" % on)
            r, t, res = go("h19", av, lm)
            ok(res == "DONE" and not r.violations and av == exp and bytes(lm) == base[1], "on %s: h19 DONE, only its one word changes" % on)
            r, t, res = go("h19", av, lm)
            ok(res == "NOTHING TO DO" and av == exp, "on %s: h19 again: NOTHING TO DO" % on)
            r, t, res = go("h20", av, lm)
            ok(res == "DONE" and (bytes(av), bytes(lm)) == base, "on %s: h20 DONE, back to the state before byte for byte" % on)
    # the order the kit keeps: h19 after o19, h20 before o20 and M20
    av, lm = state(enc["v2"][0], q)
    b = (bytes(av), bytes(lm))
    r, t, res = go("o19", av, lm, O)
    ok(res == "NOTHING WRITTEN" and (bytes(av), bytes(lm)) == b, "h19 applied before o19: o19 refuses, nothing written (the kit runs h19 after o19)")
    av, lm = state(enc["v2"][0], o, q)
    b = (bytes(av), bytes(lm))
    r, t, res = go("o20", av, lm, O)
    ok(res == "NOTHING WRITTEN" and (bytes(av), bytes(lm)) == b, "h19 applied: o20 refuses, nothing written (the kit runs h20 before o20)")
    r, t, res = go("M20", av, lm, enc["v3"])
    ok(res == "NOTHING WRITTEN" and (bytes(av), bytes(lm)) == b, "h19 applied: M20 refuses, nothing written (the kit runs h20 before M20)")
    stock = state()
    av, lm = state()
    chain = (("L19", enc["v2"]), ("o19", O), ("h19", (q, first, span)), ("h20", (q, first, span)), ("o20", O), ("M20", enc["v3"]))
    res = [go(nm, av, lm, tb)[2] for nm, tb in chain]
    ok(res == ["DONE"] * 6 and (av, lm) == stock, "L19, o19, h19, h20, o20, M20 in turn: each DONE, memory = stock at the end")
    for off in (0x38CEE4, 0x38CEE8, 0x38CEF0, 0x38CED4):
        for nm in ("h19", "h20"):
            av, lm = state(enc["v2"][0], o)
            av[off] ^= 0x01
            b = (bytes(av), bytes(lm))
            r, t, res = go(nm, av, lm)
            ok(res == "NOTHING WRITTEN" and (bytes(av), bytes(lm)) == b, "a foreign byte at %#x: %s refuses, nothing written" % (off, nm))



def main(cpapp, avp, lmp, ct6):
    img = Path(cpapp).read_bytes()
    print("== m5 / m6 (og60_a7r5_v6)")
    sensor_cases(img, ct6, json.loads((Path(ct6).parents[1] / "modding/designs/og60_a7r5_v6.json").read_text()), OG60)
    print("== o19 / o20")
    q_cases(Path(avp).read_bytes(), Path(lmp).read_bytes(), ct6)
    print("== h19 / h20 (encmem_a7r5_v1, the larger encoder block)")
    h_cases(Path(avp).read_bytes(), Path(lmp).read_bytes(), ct6)
    print("\n%d passed, %d failed" % (len(F.passes), len(F.fails)))
    sys.exit(1 if F.fails else 0)


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
