#!/usr/bin/env python3
"""Offline Unicorn emulation suites for dsqmenu_a7r5_v1 (block, real appFw.so menu, Thumb-2 cpapp-b.bin geometry)."""
import io
import re
import struct

import unicorn as U
import unicorn.arm64_const as A
import unicorn.arm_const as AR
from elftools.elf.elffile import ELFFile

from spec_a7r5 import (
    A7R5_SPEC,
    ALIASES,
    CP_BASE,
    FITS,
    FORBIDDEN,
    FRAME_RECTS,
    NAMES,
    RATIOS,
    ROWS,
    u32,
)


class BlockEmu:
    APPFW = 0x10000000
    LIBOBJ = 0x20000000
    BLOCK = 0x30000000
    DATA = 0x30040000
    STACK = 0x40000000
    FAKEFN = 0x50000000
    MAPVA = 0x60000000
    SYSVAR = 0x70000000
    PHYS = 0x412340000

    def __init__(self, image: bytes, cpapp: bytes, cp_rows, opt_idx: dict, labs: list, g_sget, state=0, still=0, staged=0, sysmode=3, native=0):
        self.mu = U.Uc(U.UC_ARCH_ARM64, U.UC_MODE_ARM)
        S = A7R5_SPEC
        for va, sz in (
            (self.APPFW, 0x6000000),
            (self.LIBOBJ, 0x400000),
            (self.BLOCK, 0x10000),
            (self.DATA, 0x4000),
            (self.STACK - 0x40000, 0x50000),
            (self.FAKEFN, 0x4000),
            (self.MAPVA, 0x4000),
            (self.SYSVAR, 0x4000),
        ):
            self.mu.mem_map(va, sz)
        blk = bytearray(image)
        struct.pack_into("<QQ", blk, 8, self.APPFW, self.DATA)
        self.mu.mem_write(self.BLOCK, bytes(blk))
        self.mu.mem_write(self.DATA, struct.pack("<8I", staged, 0, 0, 0, 0, 0, 0, 0))
        self.mu.mem_write(self.SYSVAR, struct.pack("<I", sysmode))

        self.cp = {}
        self.cp_rows = {r[0]: r for r in cp_rows}
        for _, la, *_ in cp_rows:
            if la not in self.cp:
                self.cp[la] = bytearray(cpapp[la - CP_BASE : la - CP_BASE + 64])
        self._set_movie(state)
        self._set_stills(still)

        for alias in ALIASES:
            r_va = opt_idx[alias]
            t_id = next((x[1] for x in labs if x[4] == alias), 0x02000000)
            h_id = next((x[2] for x in labs if x[4] == alias), 0x02000000)
            self.mu.mem_write(self.APPFW + r_va + S["row_text"], struct.pack("<I", t_id))
            self.mu.mem_write(self.APPFW + r_va + S["row_help"], struct.pack("<I", h_id))
        self.mu.mem_write(self.APPFW + S["funcs"]["sony_get"], struct.pack("<14I", *g_sget))

        impl_va = self.LIBOBJ + S["libobj"]["impl"]
        table_va = self.LIBOBJ + 0x380000
        self.mu.mem_write(impl_va, struct.pack("<Q", table_va))
        self.mu.mem_write(table_va + 0x20, struct.pack("<Q", table_va + 0x100))

        self.native = native
        self.forbidden = []
        self.calls = []
        self.next_id = 0x01000200
        self.fds = set()
        self.maps = []
        self.writes = []
        self.fail = {}

        self.hooks = {}
        ret_bytes = b"\xc0\x03\x5f\xd6"
        for off, fn in (
            (S["funcs"]["dlsym"], self._h_dlsym),
            (S["funcs"]["system_mode"], self._h_mode),
            (S["funcs"]["vdf_layout"], self._h_layout),
            (S["funcs"]["sony_get"], self._h_sget),
        ):
            va = self.APPFW + off
            if off != S["funcs"]["sony_get"]:
                self.mu.mem_write(va, ret_bytes)
            self.hooks[va] = fn
        for fn_addr in FORBIDDEN.values():
            self.hooks[self.APPFW + fn_addr] = self._h_forbid
        for name, off in (("_Z9dmm_allocjPj", 0), ("_Z8dmm_freej", 0x10), ("sen_dma_transfer", 0x20)):
            va = self.FAKEFN + off
            self.mu.mem_write(va, ret_bytes)
            self.hooks[va] = {"_Z9dmm_allocjPj": self._h_alloc, "_Z8dmm_freej": self._h_free, "sen_dma_transfer": self._h_xfer}[name]
        self.hooks[self.LIBOBJ + S["libobj"]["mktext"]] = self._h_mktext
        self.mu.hook_add(U.UC_HOOK_CODE, self._on_code)
        self.mu.hook_add(U.UC_HOOK_INTR, self._on_svc)

    def _set_line(self, name, cand_idx):
        _, la, b, _, _, _, _, _, _, cands = self.cp_rows[name]
        ws = cands[cand_idx]
        struct.pack_into("<" + "I" * len(ws), self.cp[la], 4 * b, *ws)

    def _set_movie(self, st):
        for nm in ("A", "B", "T0", "T1", "T2"):
            self._set_line(nm, st)

    def _set_stills(self, st):
        for nm in ("SS", "SF", "SFb", "SK", "SJ", "ST0", "ST0b", "ST1", "ST2"):
            self._set_line(nm, st)

    def words(self, name):
        _, la, b, _, _, nw, _, _, _, _ = self.cp_rows[name]
        return struct.unpack_from("<" + "I" * nw, self.cp[la], 4 * b)

    def picture(self):
        b = self.words("B")
        for k, c in enumerate(self.cp_rows["B"][9]):
            if b == c:
                return k
        return -1

    def still(self):
        sk = self.words("SK")
        for k, c in enumerate(self.cp_rows["SK"][9]):
            if sk == c:
                return k
        return -1

    def _cstr(self, va):
        out = bytearray()
        while len(out) < 256:
            ch = bytes(self.mu.mem_read(va + len(out), 1))[0]
            if ch == 0:
                break
            out.append(ch)
        return out.decode("ascii", "replace")

    def _ret(self, val=None):
        if val is not None:
            self.mu.reg_write(A.UC_ARM64_REG_X0, val & 0xFFFFFFFFFFFFFFFF)
        lr = self.mu.reg_read(A.UC_ARM64_REG_LR)
        self.mu.reg_write(A.UC_ARM64_REG_PC, lr)

    def _on_code(self, mu, addr, size, _):
        fn = self.hooks.get(addr)
        if fn:
            fn()

    def _h_dlsym(self):
        name = self._cstr(self.mu.reg_read(A.UC_ARM64_REG_X1))
        self.calls.append(("dlsym", name))
        if name == "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv":
            return self._ret(self.LIBOBJ + A7R5_SPEC["libobj"]["inst"])
        tbl = {"_Z9dmm_allocjPj": self.FAKEFN, "_Z8dmm_freej": self.FAKEFN + 0x10, "sen_dma_transfer": self.FAKEFN + 0x20}
        self._ret(0 if self.fail.get("dlsym") == name else tbl.get(name, 0))

    def _h_mode(self):
        self._ret(self.SYSVAR)

    def _h_layout(self):
        in_p = self.mu.reg_read(A.UC_ARM64_REG_X0)
        out_p = self.mu.reg_read(A.UC_ARM64_REG_X1)
        assert in_p != 0 and out_p != 0
        self.calls.append(("layout",))
        self._ret(0)

    def _h_sget(self):
        self.calls.append(("sony_get", self.native))
        self._ret(self.native)

    def _h_forbid(self):
        self.forbidden.append(self.mu.reg_read(A.UC_ARM64_REG_PC) - self.APPFW)
        self._ret(0)

    def _h_alloc(self):
        self.calls.append(("alloc",))
        self.mu.mem_write(self.mu.reg_read(A.UC_ARM64_REG_X1), struct.pack("<I", 0x77))
        self._ret(0 if self.fail.get("alloc") else self.PHYS)

    def _h_free(self):
        self.calls.append(("free",))
        self._ret(0)

    def _h_xfer(self):
        d = self.mu.reg_read(A.UC_ARM64_REG_X0) & 0xFFFFFFFF
        src = self.mu.reg_read(A.UC_ARM64_REG_X1)
        dst = self.mu.reg_read(A.UC_ARM64_REG_X2)
        n = self.mu.reg_read(A.UC_ARM64_REG_X3) & 0xFFFFFFFF
        va = self.MAPVA + (self.PHYS & 0xFFF)
        if d == 0:
            assert dst == self.PHYS and n == 64 and src in self.cp
            self.mu.mem_write(va, bytes(self.cp[src]))
        else:
            assert src == self.PHYS and n == 64 and dst in self.cp
            self.writes.append(dst)
            if not self.fail.get("lost"):
                self.cp[dst][:] = bytes(self.mu.mem_read(va, 64))
        self._ret(0)

    def _h_mktext(self):
        rec = self.mu.reg_read(A.UC_ARM64_REG_X2)
        self.mu.mem_write(rec, struct.pack("<QQ", 0x64000010, 0x64000000))
        val = self.next_id
        self.next_id += 1
        self._ret(val)

    def _on_svc(self, mu, intno, _):
        n = mu.reg_read(A.UC_ARM64_REG_X8)
        if n == 56:
            path = self._cstr(mu.reg_read(A.UC_ARM64_REG_X1))
            fd = 10 if path == "/proc/self/mem" else 9
            self.fds.add(fd)
            return mu.reg_write(A.UC_ARM64_REG_X0, fd)
        if n == 222:
            self.maps.append(self.MAPVA)
            return mu.reg_write(A.UC_ARM64_REG_X0, self.MAPVA)
        if n == 215:
            self.maps.remove(mu.reg_read(A.UC_ARM64_REG_X0))
            return mu.reg_write(A.UC_ARM64_REG_X0, 0)
        if n == 57:
            self.fds.discard(mu.reg_read(A.UC_ARM64_REG_X0))
            return mu.reg_write(A.UC_ARM64_REG_X0, 0)
        if n == 68:
            fd = mu.reg_read(A.UC_ARM64_REG_X0)
            buf = mu.reg_read(A.UC_ARM64_REG_X1)
            cnt = mu.reg_read(A.UC_ARM64_REG_X2)
            off = mu.reg_read(A.UC_ARM64_REG_X3)
            assert fd == 10
            mu.mem_write(off, bytes(mu.mem_read(buf, cnt)))
            return mu.reg_write(A.UC_ARM64_REG_X0, cnt)
        raise AssertionError(f"unexpected svc {n}")

    def init_libobj(self, libobj: bytes):
        S = A7R5_SPEC["libobj"]
        self.mu.mem_write(self.LIBOBJ + S["inst"], libobj[S["inst"] : S["inst"] + 28])
        self.mu.mem_write(self.LIBOBJ + S["mktext"], libobj[S["mktext"] : S["mktext"] + 32])

    def call(self, off, arg=0):
        stop = self.FAKEFN + 0x3000
        self.mu.reg_write(A.UC_ARM64_REG_SP, self.STACK)
        self.mu.reg_write(A.UC_ARM64_REG_LR, stop)
        self.mu.reg_write(A.UC_ARM64_REG_X0, arg)
        self.mu.emu_start(self.BLOCK + off, stop, count=200000)
        return self.mu.reg_read(A.UC_ARM64_REG_X0) & 0xFFFFFFFF

    def data(self):
        return struct.unpack("<8I", self.mu.mem_read(self.DATA, 32))


def run_block_emulation(image: bytes, entries: dict, cpapp: bytes, libobj: bytes, cp_rows, opt_idx: dict, labs: list, g_sget):
    S = A7R5_SPEC
    n_states = len(NAMES)
    cases = 0
    for s in list(range(n_states)) + [9]:
        e = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=s, sysmode=3)
        e.init_libobj(libobj)
        want_get = s if s < n_states else 0
        assert e.call(entries["get"]) == want_get
        assert not e.writes and not e.fds and not e.maps and not e.forbidden
        cases += 1

    for mode in (3, 2):
        for s in (0, 1, 4, 5, 8):
            for t in range(n_states):
                e = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=s, still=s, staged=t + 1, sysmode=mode)
                e.init_libobj(libobj)
                r = e.call(entries["commit"], ALIASES[t])
                assert r == 1, (mode, s, t, r, e.data())
                assert e.picture() == t and e.still() == t
                assert e.data()[0] == 0 and e.data()[6] == 0 and not e.forbidden
                assert e.data()[3] == t and e.data()[2] == 1
                assert not e.fds and not e.maps
                for row_va, _, _, _, alias in labs:
                    tid = struct.unpack("<I", e.mu.mem_read(e.APPFW + row_va + S["row_text"], 4))[0]
                    hid = struct.unpack("<I", e.mu.mem_read(e.APPFW + row_va + S["row_help"], 4))[0]
                    assert (tid >> 24) == 1 and (hid >> 24) == 1 and tid == hid, (alias, hex(tid), hex(hid))
                cases += 1

    e = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=0, sysmode=3, native=1)
    e.init_libobj(libobj)
    e.call(entries["commit"], ALIASES[3])
    assert e.data()[6] == 1 and e.data()[7] == 1 and e.picture() == 3 and not e.forbidden
    cases += 1

    assert BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=0, sysmode=4).call(entries["avail"]) == 1
    assert BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=3, sysmode=3).call(entries["avail"]) == 0
    assert BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=2, sysmode=2).call(entries["avail"]) == 0
    ep = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=0, sysmode=4)
    ep.init_libobj(libobj)
    assert ep.call(entries["commit"], ALIASES[2]) == 0 and not ep.writes and ep.data()[6] == 4
    cases += 1

    es = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=9, still=0, sysmode=2)
    es.init_libobj(libobj)
    assert es.call(entries["commit"], ALIASES[2]) == 1
    assert es.still() == 2 and es.words("A") == (3,)
    cases += 1

    for nm in ("A", "B", "SS", "SF", "SFb", "SK", "SJ"):
        eg = BlockEmu(image, cpapp, cp_rows, opt_idx, labs, g_sget, state=0, sysmode=2 if nm.startswith("S") else 3)
        eg.init_libobj(libobj)
        row = eg.cp_rows[nm]
        g_off = row[8][0]
        struct.pack_into("<I", eg.cp[row[1]], 4 * g_off, u32(eg.cp[row[1]], 4 * g_off) ^ 1)
        eg.call(entries["commit"], ALIASES[2])
        if nm.startswith("S"):
            assert eg.still() == 0
        else:
            assert eg.picture() == 0
        cases += 1

    return cases


def emulate_cp_geometry(cpapp: bytes, cp_rows):
    """Run real A7R V cpapp-b.bin Thumb-2 fit() and ratio() in ARM32 Unicorn across all 9 states."""
    CODE_VA = CP_BASE
    STACK = 0x2000000
    OUT_VA = 0x2100000
    STOP = 0x2200000

    results = []
    rows_map = {r[0]: r for r in cp_rows}
    for k in range(len(NAMES)):
        ram = bytearray(cpapp)
        for nm in ("A", "B", "SS", "SF", "SFb", "SK", "SJ"):
            _, la, b, _, _, _, _, _, _, cands = rows_map[nm]
            ws = cands[k]
            struct.pack_into("<" + "I" * len(ws), ram, (la - CP_BASE) + 4 * b, *ws)

        mu = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_THUMB)
        sz = ((len(ram) + 0xFFF) & ~0xFFF) + 0x1000
        mu.mem_map(CODE_VA, sz)
        mu.mem_map(STACK - 0x10000, 0x20000)
        mu.mem_map(OUT_VA, 0x1000)
        mu.mem_map(STOP, 0x1000)
        mu.mem_write(CODE_VA, bytes(ram))

        def call_fit(panel, aspect_code):
            mu.reg_write(AR.UC_ARM_REG_SP, STACK)
            mu.reg_write(AR.UC_ARM_REG_LR, STOP | 1)
            mu.reg_write(AR.UC_ARM_REG_R0, panel)
            mu.reg_write(AR.UC_ARM_REG_R1, aspect_code)
            mu.emu_start(0x1F0E54 | 1, STOP, count=200)
            return mu.reg_read(AR.UC_ARM_REG_R0)

        def call_ratio(panel, size_wh, aspect_fit, aspect_ratio):
            fit_val = call_fit(panel, aspect_fit)
            mu.mem_write(OUT_VA, b"\x00" * 8)
            sp = STACK - 8
            mu.mem_write(sp, struct.pack("<II", fit_val, OUT_VA))
            mu.reg_write(AR.UC_ARM_REG_SP, sp)
            mu.reg_write(AR.UC_ARM_REG_LR, STOP | 1)
            mu.reg_write(AR.UC_ARM_REG_R0, 0)
            mu.reg_write(AR.UC_ARM_REG_R1, size_wh)
            mu.reg_write(AR.UC_ARM_REG_R2, panel)
            mu.reg_write(AR.UC_ARM_REG_R3, aspect_ratio)
            mu.emu_start(0x1F107C | 1, STOP, count=400)
            return fit_val, struct.unpack("<4H", mu.mem_read(OUT_VA, 8))

        # Movie aspect=2 (16:9); stills aspect=1 (3:2)
        fit_m, rect_m_lcd = call_ratio(1, (682 << 16) | 1024, 2, 2)
        _, rect_m_hdmi = call_ratio(2, (1080 << 16) | 1920, 2, 2)
        assert fit_m == FITS[k], (k, fit_m, FITS[k])

        fit_s, rect_s_lcd = call_ratio(1, (682 << 16) | 1024, 1, 1)
        _, rect_s_evf = call_ratio(0, (1536 << 16) | 2048, 1, 1)
        assert fit_s == FITS[k], (k, fit_s, FITS[k])
        assert rect_s_lcd == rect_m_lcd

        results.append({
            "state": k,
            "name": NAMES[k],
            "movie_1024x682": list(rect_m_lcd),
            "movie_hdmi_1920x1080": list(rect_m_hdmi),
            "stills_1024x682": list(rect_s_lcd),
            "stills_evf_2048x1536": list(rect_s_evf),
        })
    return results


def emulate_appfw_menu(appfw: bytes, doc: dict, libobj: bytes, cpapp: bytes, cp_rows, opt_idx: dict, labs: list, g_sget):
    """Run real A7R V appFw.so menu code + real code block in AArch64 Unicorn."""
    S = A7R5_SPEC
    ef = ELFFile(io.BytesIO(appfw))
    segs = [(s["p_vaddr"], s["p_offset"], s["p_filesz"], s["p_memsz"]) for s in ef.iter_segments() if s["p_type"] == "PT_LOAD"]
    plt = ef.get_section_by_name(".plt")
    rel_plt = ef.get_section_by_name(".rela.plt")
    syms = ef.get_section(rel_plt["sh_link"])
    plt_names = {plt["sh_addr"] + 0x20 + 0x10 * k: syms.get_symbol(r["r_info_sym"]).name for k, r in enumerate(rel_plt.iter_relocations())}
    rel = {}
    for r in ef.get_section_by_name(".rela.dyn").iter_relocations():
        if r["r_info_type"] == 1027:
            rel[r["r_offset"]] = r["r_addend"]

    mut_img = {}
    for va, off, fsz, msz in segs:
        mut_img[va] = bytearray(appfw[off : off + fsz]) + bytearray(msz - fsz)
    for slot, add in rel.items():
        for va, b in mut_img.items():
            if va <= slot < va + len(b) - 7:
                struct.pack_into("<Q", b, slot - va, add & 0xFFFFFFFFFFFFFFFF)
                break
    reloc_img = {va: bytes(b) for va, b in mut_img.items()}
    top = max(va + len(b) for va, b in reloc_img.items())

    HEAP, HEAP_SIZE, STACK, RET = 0x15000000, 0x4000000, 0x19080000, 0x190F0000
    BLOCK, DATA, LIBOBJ_VA, FAKEFN, MAPVA, PHYS = 0x40000000, 0x40100000, 0x42000000, 0x43000000, 0x44000000, 0x412340000
    KIND = {
        "_Znwm": "new", "_Znam": "new", "_ZdlPv": "delete", "_ZdaPv": "delete", "_ZdlPvm": "delete", "__cxa_atexit": "atexit",
        "memcpy": "memcpy", "memset": "memset", "memmove": "memmove", "__cxa_throw": "throw",
        "_ZSt29_Rb_tree_insert_and_rebalancebPSt18_Rb_tree_node_baseS0_RS_": "insert",
        "_ZSt18_Rb_tree_incrementPSt18_Rb_tree_node_base": "increment", "_ZSt18_Rb_tree_incrementPKSt18_Rb_tree_node_base": "increment",
        "_ZSt18_Rb_tree_decrementPSt18_Rb_tree_node_base": "decrement", "_ZSt18_Rb_tree_decrementPKSt18_Rb_tree_node_base": "decrement",
    }

    def run_one(apply_dsq: bool, mode: int, real_commit=False, native=0):
        uc = U.Uc(U.UC_ARCH_ARM64, U.UC_MODE_ARM)
        uc.mem_map(0, (top + 0xFFFF) & ~0xFFFF)
        for va, b in reloc_img.items():
            uc.mem_write(va, b)
        for va, sz in ((HEAP, HEAP_SIZE), (STACK - 0x80000, 0x100000), (BLOCK, 0x4000), (DATA, 0x4000), (LIBOBJ_VA, 0x400000), (FAKEFN, 0x4000), (MAPVA, 0x4000)):
            uc.mem_map(va, sz)
        uc.reg_write(A.UC_ARM64_REG_CPACR_EL1, 3 << 20)
        x = lambda n: uc.reg_read(getattr(A, f"UC_ARM64_REG_X{n}"))
        q = lambda a: struct.unpack("<Q", uc.mem_read(a, 8))[0]
        wq = lambda a, v: uc.mem_write(a, struct.pack("<Q", v))
        w32 = lambda a, v: uc.mem_write(a, struct.pack("<I", v & 0xFFFFFFFF))
        r32 = lambda a: struct.unpack("<I", uc.mem_read(a, 4))[0]

        def ret(v=None):
            if v is not None:
                uc.reg_write(A.UC_ARM64_REG_X0, v & 0xFFFFFFFFFFFFFFFF)
            uc.reg_write(A.UC_ARM64_REG_PC, x(30))

        brk = [HEAP + 0x1000]
        pltr = (plt["sh_addr"], plt["sh_addr"] + plt["sh_size"])
        cp_mem = {la: bytearray(cpapp[la - CP_BASE : la - CP_BASE + 64]) for _, la, *_ in cp_rows}
        cp_map = {r[0]: r for r in cp_rows}
        for nm in ("A", "B", "T0", "T1", "T2", "SS", "SF", "SFb", "SK", "SJ", "ST0", "ST0b", "ST1", "ST2"):
            _, la, b, _, _, _, _, _, _, cands = cp_map[nm]
            struct.pack_into("<" + "I" * len(cands[0]), cp_mem[la], 4 * b, *cands[0])

        next_id = [0x01000200]
        forb_hits = []
        sget_hits = []

        def cstr(va):
            out = bytearray()
            while len(out) < 256:
                ch = uc.mem_read(va + len(out), 1)[0]
                if not ch:
                    break
                out.append(ch)
            return out.decode("ascii", "replace")

        def on_plt(u, addr, size, _):
            if (addr - pltr[0]) % 16 or addr < pltr[0] + 0x20:
                return
            name = plt_names.get(addr, "")
            if name == "dlsym":
                sym = cstr(x(1))
                if sym == "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv":
                    return ret(LIBOBJ_VA + S["libobj"]["inst"])
                return ret({"_Z9dmm_allocjPj": FAKEFN, "_Z8dmm_freej": FAKEFN + 0x10, "sen_dma_transfer": FAKEFN + 0x20}.get(sym, 0))
            if re.fullmatch(r"__(float|trunc|extend|fix|mul|add|sub|div|lt|le|gt|ge|eq|ne|unord|cmp)\w*(tf|df|sf|di|si)\w*", name):
                return ret(0)
            if "_M_next_bkt" in name:
                return ret(13)
            if "_M_need_rehash" in name:
                u.reg_write(A.UC_ARM64_REG_X1, 0)
                return ret(0)
            k = KIND.get(name) or ("throw" if name.startswith("_ZSt") and "throw" in name else None)
            if k is None:
                return ret(0)
            if k == "new":
                p = brk[0]
                brk[0] += (x(0) + 0x1F) & ~0xF
                return ret(p)
            if k in ("atexit", "delete"):
                return ret(0)
            if k == "throw":
                raise RuntimeError("C++ throw")
            if k in ("memcpy", "memmove"):
                if x(2):
                    u.mem_write(x(0), bytes(u.mem_read(x(1), x(2))))
                return ret(x(0))
            if k == "memset":
                u.mem_write(x(0), bytes([x(1) & 0xFF]) * x(2))
                return ret(x(0))
            P, L, Rr = 8, 0x10, 0x18
            if k == "insert":
                left, n, p, h = x(0) & 1, x(1), x(2), x(3)
                u.mem_write(n, struct.pack("<I", 1))
                wq(n + P, p); wq(n + L, 0); wq(n + Rr, 0)
                if left:
                    wq(p + L, n)
                    if p == h:
                        wq(h + P, n); wq(h + Rr, n)
                    elif p == q(h + L):
                        wq(h + L, n)
                else:
                    wq(p + Rr, n)
                    if p == q(h + Rr):
                        wq(h + Rr, n)
                return ret()
            n = x(0)
            if k == "increment":
                if q(n + Rr):
                    n = q(n + Rr)
                    while q(n + L):
                        n = q(n + L)
                else:
                    y = q(n + P)
                    while n == q(y + Rr):
                        n, y = y, q(y + P)
                    if q(n + Rr) != y:
                        n = y
                return ret(n)
            if k == "decrement":
                color = struct.unpack("<I", u.mem_read(n, 4))[0]
                if color == 0 and q(q(n + P) + P) == n:
                    n = q(n + Rr)
                elif q(n + L):
                    y = q(n + L)
                    while q(y + Rr):
                        y = q(y + Rr)
                    n = y
                else:
                    y = q(n + P)
                    while n == q(y + L):
                        n, y = y, q(y + P)
                    n = y
                return ret(n)

        def on_svc(u, intno, _):
            nr = x(8)
            if nr == 56:
                path = cstr(x(1))
                return u.reg_write(A.UC_ARM64_REG_X0, 10 if path == "/proc/self/mem" else 9)
            if nr == 222:
                return u.reg_write(A.UC_ARM64_REG_X0, MAPVA)
            if nr in (215, 57):
                return u.reg_write(A.UC_ARM64_REG_X0, 0)
            if nr == 68:
                u.mem_write(x(3), bytes(u.mem_read(x(1), x(2))))
                return u.reg_write(A.UC_ARM64_REG_X0, x(2))
            raise AssertionError(f"unexpected svc {nr}")

        uc.hook_add(U.UC_HOOK_CODE, on_plt, begin=pltr[0], end=pltr[1])
        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=RET, end=RET)
        uc.hook_add(U.UC_HOOK_INTR, on_svc)
        for f in (0x2E7D208, 0x2E7CEE4, 0x17F7D44, 0x17F7D68):
            uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: ret(), begin=f, end=f)
        for f in FORBIDDEN.values():
            uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: forb_hits.append(a) or ret(0), begin=f, end=f)

        uc.mem_write(LIBOBJ_VA + S["libobj"]["inst"], libobj[S["libobj"]["inst"] : S["libobj"]["inst"] + 28])
        uc.mem_write(LIBOBJ_VA + S["libobj"]["mktext"], libobj[S["libobj"]["mktext"] : S["libobj"]["mktext"] + 32])
        impl_va, tbl_va = LIBOBJ_VA + S["libobj"]["impl"], LIBOBJ_VA + 0x380000
        wq(impl_va, tbl_va)
        wq(tbl_va + 0x20, tbl_va + 0x100)

        def h_mktext(u, a, s, _):
            wq(x(2), 0x64000010); wq(x(2) + 8, 0x64000000)
            v = next_id[0]; next_id[0] += 1
            ret(v)

        uc.hook_add(U.UC_HOOK_CODE, h_mktext, begin=LIBOBJ_VA + S["libobj"]["mktext"], end=LIBOBJ_VA + S["libobj"]["mktext"])
        for off in (0, 0x10, 0x20):
            uc.mem_write(FAKEFN + off, b"\xc0\x03\x5f\xd6")

        def h_xfer(u, a, s, _):
            d, src, dst = x(0) & 0xFFFFFFFF, x(1), x(2)
            va = MAPVA + (PHYS & 0xFFF)
            if d == 0:
                uc.mem_write(va, bytes(cp_mem[src]))
            else:
                cp_mem[dst][:] = bytes(uc.mem_read(va, 64))
            ret(0)

        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: w32(x(1), 0x77) or ret(PHYS), begin=FAKEFN, end=FAKEFN)
        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: ret(0), begin=FAKEFN + 0x10, end=FAKEFN + 0x10)
        uc.hook_add(U.UC_HOOK_CODE, h_xfer, begin=FAKEFN + 0x20, end=FAKEFN + 0x20)
        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: ret(0), begin=S["funcs"]["vdf_layout"], end=S["funcs"]["vdf_layout"])
        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: sget_hits.append(native) or ret(native), begin=S["funcs"]["sony_get"], end=S["funcs"]["sony_get"])
        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: ret(0), begin=0x28A3C28, end=0x28A3C28)

        # Fake system_mode pointer -> MAPVA+0x800
        sys_slot = MAPVA + 0x800
        w32(sys_slot, mode)
        uc.hook_add(U.UC_HOOK_CODE, lambda u, a, s, _: ret(sys_slot), begin=S["funcs"]["system_mode"], end=S["funcs"]["system_mode"])

        def call(fn, *args, limit=500_000_000):
            for i, a in enumerate(args):
                uc.reg_write(getattr(A, f"UC_ARM64_REG_X{i}"), a)
            uc.reg_write(A.UC_ARM64_REG_SP, STACK)
            uc.reg_write(A.UC_ARM64_REG_X30, RET)
            uc.emu_start(fn, RET, count=limit)
            assert uc.reg_read(A.UC_ARM64_REG_PC) == RET, f"did not return: {uc.reg_read(A.UC_ARM64_REG_PC):#x}"
            return x(0)

        call(0x16F63F8)
        call(S["funcs"]["init"])
        w32(S["product_index_va"], 23)  # A7R V model index -> model 3 -> col 16
        assert (call(S["funcs"]["col_get"]) & 0xFFFFFFFF) == S["col"]

        trace = []
        row_reads = set()
        if apply_dsq:
            for e in doc["s0_patches"] + doc["ds_patches"]:
                if e["kind"] == "site":
                    va = int(e["va"], 16)
                    assert bytes(uc.mem_read(va, e["len"])) == bytes.fromhex(e["old"])
                    uc.mem_write(va, bytes.fromhex(e["new"]))

            def find_nodes(cont, key):
                res, st, n = [], [], q(cont + 0x10)
                while st or n:
                    while n:
                        st.append(n)
                        n = q(n + 0x10)
                    n = st.pop()
                    if struct.unpack("<i", uc.mem_read(n + 0x20, 4))[0] == key:
                        res.append(n)
                    n = q(n + 0x18)
                return res

            for t in doc["trees"]:
                ns = find_nodes(int(t["va"], 16), t["key"])
                assert len(ns) == 1 and r32(ns[0] + 0x24) == t["old"]
                w32(ns[0] + 0x24, t["new"])

            blk = bytearray(bytes.fromhex(doc["block"]))
            struct.pack_into("<QQ", blk, 8, 0, DATA)
            uc.mem_write(BLOCK, bytes(blk))
            uc.mem_write(DATA, bytes(0x40))
            for p in doc["ptrs"]:
                va = int(p["va"], 16)
                assert q(va) == int(p["old_target"], 16)
                wq(va, BLOCK + int(p["new_off"], 16))

            ent = {k: int(v, 16) for k, v in doc["entries"].items() if k != "nrows"}
            ra = BLOCK + ent["rows"]
            uc.hook_add(
                U.UC_HOOK_MEM_READ,
                lambda u, acc, addr, sz, val, _: row_reads.add((addr - ra) % S["row_bytes"]),
                begin=ra,
                end=ra + len(ALIASES) * S["row_bytes"] - 1,
            )
            for k in ("set", "commit"):
                def hk(u, a, s, _, k=k):
                    trace.append((k, x(0) & 0xFFFFFFFF))
                    if k == "commit" and not real_commit:
                        ret(1)
                uc.hook_add(U.UC_HOOK_CODE, hk, begin=BLOCK + ent[k], end=BLOCK + ent[k])

        obj = brk[0]; brk[0] += 0x400
        wq(obj, S["vtable"])
        vt = lambda idx: q(S["vtable"] + 8 * idx)
        leaf_ptr = call(vt(3), obj, S["leaf_num"])
        assert leaf_ptr == S["leaf_va"]
        cnt = r32(leaf_ptr + 0x54)
        rows_ptr = q(leaf_ptr + 0x58)
        listed = [r32(rows_ptr + k * S["row_bytes"]) for k in range(cnt)]
        leaf_shown = call(0x1BE0E8C, leaf_ptr) & 0xFF
        shown_opts = [call(0x1BE1290, rows_ptr + k * S["row_bytes"]) & 0xFF for k in range(cnt)]
        leaf_avail = call(q(leaf_ptr + 0xA8)) & 0xFF
        inh_base = S["inh_table"]
        opt_avail = [call(q(inh_base + 8 * struct.unpack("<H", uc.mem_read(rows_ptr + k * S["row_bytes"] + S["row_inh_idx"], 2))[0])) & 0xFF for k in range(cnt)]
        got_cur = call(vt(5), obj, ALIASES[0]) & 0xFFFFFFFF
        grp_ok = [call(vt(101), obj, o) & 0xFFFFFFFF for o in ALIASES]
        picks, enters = [], []
        if apply_dsq:
            for o in ALIASES:
                trace.clear()
                call(vt(8), obj, o)
                picks.append(list(trace))
                trace.clear()
                call(vt(12), obj, o)
                enters.append(list(trace))
            if real_commit:
                trace.clear()
                call(vt(8), obj, ALIASES[8])
                call(vt(12), obj, ALIASES[8])
        dw = struct.unpack("<8I", uc.mem_read(DATA, 32))
        return dict(
            listed=listed,
            shown_opts=shown_opts,
            leaf_shown=leaf_shown,
            leaf_avail=leaf_avail,
            opt_avail=opt_avail,
            got_cur=got_cur,
            grp_ok=grp_ok,
            picks=picks,
            enters=enters,
            row_reads=sorted(row_reads),
            forb=forb_hits,
            sget=sget_hits,
            data=dw,
            b_words=struct.unpack_from("<II", cp_mem[0x1F1080], 32),
        )

    s = run_one(False, 3)
    assert s["listed"] == ROWS and s["leaf_shown"] == 0, s
    runs = 1
    for mode in (3, 2):
        p = run_one(True, mode)
        assert p["listed"] == ALIASES
        assert p["shown_opts"] == [1] * 9
        assert p["leaf_shown"] == 1
        assert p["leaf_avail"] == 0 and p["opt_avail"] == [0] * 9, p
        assert p["got_cur"] == 0, p
        assert p["grp_ok"] == [S["dsq_group"]] * 9
        assert p["picks"] == [[("set", k)] for k in range(9)]
        assert p["enters"] == [[("commit", a)] for a in ALIASES]
        runs += 1
    q4 = run_one(True, 4)
    assert q4["leaf_shown"] == 1 and q4["leaf_avail"] == 1 and q4["opt_avail"] == [1] * 9, q4
    runs += 1
    for nat in (1, 0):
        rc = run_one(True, 3, real_commit=True, native=nat)
        assert not rc["forb"], rc["forb"]
        assert rc["sget"][-1] == nat
        assert rc["data"][6] == nat and rc["data"][3] == 8
        assert rc["b_words"] == (0x0E00F04F | (RATIOS[8][0] << 16), 0xE0072000 | RATIOS[8][1])
        runs += 1
    return runs
