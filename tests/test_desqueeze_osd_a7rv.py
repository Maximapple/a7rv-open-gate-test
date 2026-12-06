"""Offline Unicorn ARM32 Thumb-2, AArch64 ELF, and lifecycle tests for A7R V 4.00 desqueeze_af_a7r5_v1 (Q49..Q51).

OFFLINE-EMULATED ONLY — not yet tested on physical ILCE-7RM5 (4.00); volatile RAM only.
Also verifies anamorphic_17_18x is N/A on A7R V 4.00 (no SetDeSqueeze or 1.5x/1.6x/1.7x/1.8x table exists).
"""
import json
import os
import stat
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from unicorn import (
    UC_ARCH_ARM,
    UC_ARCH_ARM64,
    UC_ERR_WRITE_PROT,
    UC_HOOK_CODE,
    UC_HOOK_INTR,
    UC_MODE_ARM,
    UC_MODE_THUMB,
    UC_PROT_ALL,
    UC_PROT_READ,
    UC_PROT_WRITE,
    Uc,
    UcError,
)
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
    UC_ARM64_REG_X4,
    UC_ARM64_REG_X5,
    UC_ARM64_REG_X8,
)
from unicorn.arm_const import (
    UC_ARM_REG_C1_C0_2,
    UC_ARM_REG_FPEXC,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6.parent / "CT1_usb_first_contact"))
sys.path.insert(0, str(CT6))
import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402
import ct1_common as c  # noqa: E402

DESIGNS = ROOT / "windows/tools/modding/designs"
HELPER = CT6 / "helper"
CP_BASE = 0x108000
CP_RAM_BASE = 0x00100000
CP_RAM_SIZE = 0x01900000


def find_cpapp():
    for var in ("A7RV_CPAPP_B", "A7RV_CPAPP"):
        env = os.environ.get(var)
        if env and Path(env).is_file():
            return Path(env)
    fw_dir = os.environ.get("A7RV_FW_DIR")
    if fw_dir:
        for rel in ("nflasha8_unpacked/cpapp-b.bin", "nflasha8/cpapp-b.bin", "cpapp-b.bin"):
            cand = Path(fw_dir) / rel
            if cand.is_file():
                return cand
    return None


def find_appfw():
    env = os.environ.get("A7RV_APPFW")
    if env and Path(env).is_file():
        return Path(env)
    fw_dir = os.environ.get("A7RV_FW_DIR")
    if fw_dir:
        for rel in ("nflasha15_unpacked/lib/appFw.so", "nflasha15/lib/appFw.so", "lib/appFw.so"):
            cand = Path(fw_dir) / rel
            if cand.is_file():
                return cand
    return None


def parse_elf64(path: Path) -> dict:
    elf = path.read_bytes()
    assert len(elf) <= 65520, f"{path.name}: {len(elf)} > 65520"
    assert elf[:4] == b"\x7fELF" and elf[4] == 2 and elf[5] == 1
    e_type, e_machine = struct.unpack_from("<HH", elf, 0x10)
    assert e_type == 3 and e_machine == 183
    e_phoff = struct.unpack_from("<Q", elf, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", elf, 0x36)
    loads, dyn_ph = [], None
    for k in range(e_phnum):
        pt, pf, poff, pva, _, pfsz, pmsz, _ = struct.unpack_from("<IIQQQQQQ", elf, e_phoff + k * e_phentsize)
        if pt == 1:
            loads.append((pva, pfsz, pmsz, poff, pf))
        elif pt == 2:
            dyn_ph = (pva, pfsz, poff)
    assert dyn_ph is not None
    va2off = lambda va: next(poff + va - pva for pva, pfsz, _, poff, _ in loads if pva <= va < pva + pfsz)
    cstr = lambda off: elf[off : elf.index(b"\0", off)].decode("ascii")
    dyns = []
    off = dyn_ph[2]
    while off < dyn_ph[2] + dyn_ph[1]:
        t, v = struct.unpack_from("<qQ", elf, off)
        off += 16
        if t == 0:
            break
        dyns.append((t, v))
    dmap = {t: v for t, v in dyns}
    strtab = va2off(dmap[5])
    symtab = va2off(dmap[6])
    assert [cstr(strtab + v) for t, v in dyns if t == 1] == ["libsencore.so"]
    assert cstr(strtab + dmap[14]) == "libJit.so"
    assert dmap.get(27, 0) == 8
    _, nchain = struct.unpack_from("<II", elf, va2off(dmap[4]))
    syms, undef = {}, set()
    for si in range(nchain):
        st_name, _, _, st_shndx, _, _ = struct.unpack_from("<IBBHQQ", elf, symtab + si * 24)
        nm = cstr(strtab + st_name) if st_name else ""
        syms[si] = nm
        if si > 0 and st_shndx == 0:
            undef.add(nm)
    assert undef == {"_Z9dmm_allocjPj", "_Z8dmm_freej", "sen_dma_transfer"}, undef
    relas = []
    for bt, st in ((7, 8), (23, 2)):
        if bt in dmap:
            ro = va2off(dmap[bt])
            for j in range(0, dmap[st], 24):
                r_off, r_info, r_add = struct.unpack_from("<QQq", elf, ro + j)
                relas.append((r_off, r_info & 0xFFFFFFFF, r_info >> 32, r_add))
    return {"bytes": elf, "loads": loads, "init_array_va": dmap[25], "syms": syms, "relas": relas}


def run_elf_on_ram(elf_info: dict, ram: bytearray, fail_on_write_num=None, corrupt_readback_after=None):
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(UC_ARM64_REG_CPACR_EL1, mu.reg_read(UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    SO_BASE, STUB_BASE, DMA_BUF, DMA_PHYS = 0x10000000, 0x20000000, 0x30000000, 0x410000000
    STACK, STOP = 0x40000000, 0x50000000
    for b, sz in ((SO_BASE, 0x100000), (STUB_BASE, 0x1000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(b, sz)
    mu.mem_map(DMA_BUF, 0x2000, UC_PROT_READ)
    elf = elf_info["bytes"]
    for pva, pfsz, _, poff, _ in elf_info["loads"]:
        mu.mem_write(SO_BASE + pva, elf[poff : poff + pfsz])
    stubs = {"_Z9dmm_allocjPj": STUB_BASE, "_Z8dmm_freej": STUB_BASE + 16, "sen_dma_transfer": STUB_BASE + 32}
    for a in stubs.values():
        mu.mem_write(a, struct.pack("<I", 0xD65F03C0))
    for r_off, r_type, r_sym, r_add in elf_info["relas"]:
        if r_type == 1027:
            val = SO_BASE + r_add
        elif r_type in (1025, 1026):
            val = stubs[elf_info["syms"][r_sym]] + r_add
        else:
            raise AssertionError(f"unsupported reloc {r_type}")
        mu.mem_write(SO_BASE + r_off, struct.pack("<Q", val))

    st = {"alloc": 0, "handle": 100, "files": {}, "next_fd": 10, "dma_writes": [], "mmap_ro": 0, "mmap_rw": 0, "dma_prot": 0, "corrupted_once": False}

    def read_cstr(va):
        out = bytearray()
        while True:
            b = mu.mem_read(va + len(out), 1)[0]
            if b == 0:
                break
            out.append(b)
        return out.decode()

    def on_svc(uc, *_):
        nr = uc.reg_read(UC_ARM64_REG_X8)
        args = [uc.reg_read(reg) for reg in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4, UC_ARM64_REG_X5)]
        r = 0
        if nr == 56:
            p = read_cstr(args[1])
            fd = st["next_fd"]
            st["next_fd"] += 1
            st["files"][fd] = bytearray() if "readcheck_result.txt" in p else p
            r = fd
        elif nr == 64:
            buf = bytes(mu.mem_read(args[1], args[2]))
            st["files"][args[0]].extend(buf)
            r = args[2]
        elif nr == 222:
            if args[2] & 2:
                st["mmap_rw"] += 1
                st["dma_prot"] = UC_PROT_READ | UC_PROT_WRITE
            else:
                st["mmap_ro"] += 1
                st["dma_prot"] = UC_PROT_READ
            mu.mem_protect(DMA_BUF, 0x2000, st["dma_prot"])
            r = DMA_BUF
        elif nr == 63:
            r = 0
        elif nr not in (57, 61, 175, 215):
            raise AssertionError(f"unexpected syscall {nr}")
        uc.reg_write(UC_ARM64_REG_X0, r)

    def on_stub(uc, addr, *_):
        if addr == stubs["_Z9dmm_allocjPj"]:
            sz, h_ptr = uc.reg_read(UC_ARM64_REG_X0), uc.reg_read(UC_ARM64_REG_X1)
            assert sz == 4096 and st["alloc"] == 0
            st["alloc"] = 1
            st["handle"] += 1
            mu.mem_write(h_ptr, struct.pack("<I", st["handle"]))
            uc.reg_write(UC_ARM64_REG_X0, DMA_PHYS)
        elif addr == stubs["_Z8dmm_freej"]:
            st["alloc"] = 0
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif addr == stubs["sen_dma_transfer"]:
            d, src, dst, sz = [uc.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3)]
            if d == 0:
                assert dst == DMA_PHYS
                chunk = bytes(ram[src - CP_RAM_BASE : src - CP_RAM_BASE + sz])
                if corrupt_readback_after is not None and not st["corrupted_once"] and len(st["dma_writes"]) == corrupt_readback_after:
                    st["corrupted_once"] = True
                    chunk = bytes(b ^ 0xFF for b in chunk)
                mu.mem_write(DMA_BUF, chunk)
                uc.reg_write(UC_ARM64_REG_X0, 0)
            else:
                assert d == 1 and src == DMA_PHYS and sz == 64 and dst % 64 == 0
                st["dma_writes"].append(dst)
                if fail_on_write_num is not None and len(st["dma_writes"]) == fail_on_write_num:
                    uc.reg_write(UC_ARM64_REG_X0, 1)
                else:
                    ram[dst - CP_RAM_BASE : dst - CP_RAM_BASE + sz] = bytes(mu.mem_read(DMA_BUF, sz))
                    uc.reg_write(UC_ARM64_REG_X0, 0)

    mu.hook_add(UC_HOOK_INTR, on_svc)
    mu.hook_add(UC_HOOK_CODE, on_stub, begin=STUB_BASE, end=STUB_BASE + 64)
    mu.reg_write(UC_ARM64_REG_SP, STACK + 0xF0000)
    mu.reg_write(UC_ARM64_REG_LR, STOP)
    ctor = struct.unpack("<Q", mu.mem_read(SO_BASE + elf_info["init_array_va"], 8))[0]
    mu.emu_start(ctor, STOP, count=50_000_000)
    assert st["alloc"] == 0, "DMA buffer leaked"
    return st["files"][10].decode("utf8"), st


def make_ram_from_designs(cpapp=None) -> bytearray:
    ram = bytearray(CP_RAM_SIZE)
    if cpapp is not None:
        img = cpapp.read_bytes()
        ram[CP_BASE - CP_RAM_BASE : CP_BASE - CP_RAM_BASE + len(img)] = img
    else:
        d = json.loads((DESIGNS / "desqueeze_af_a7r5_v1.json").read_text(encoding="utf8"))
        for s in d["sites"]:
            a = int(s["ram_address"], 16)
            ram[a - CP_RAM_BASE : a - CP_RAM_BASE + 4] = bytes.fromhex(s["old"])
        for g in d["guards"]:
            a = int(g["ram_address"], 16)
            b = bytes.fromhex(g["bytes"])
            ram[a - CP_RAM_BASE : a - CP_RAM_BASE + len(b)] = b
    return ram


def make_thumb_uc(ram: bytearray):
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    mu.reg_write(UC_ARM_REG_C1_C0_2, mu.reg_read(UC_ARM_REG_C1_C0_2) | (0xF << 20))
    mu.reg_write(UC_ARM_REG_FPEXC, 0x40000000)
    # Enforce XN on .rodata (0xbf0000..0x10a0000) so any code execution outside .text faults.
    mu.mem_map(0x100000, 0xBF0000 - 0x100000, UC_PROT_ALL)
    mu.mem_map(0xBF0000, 0x10A0000 - 0xBF0000, UC_PROT_READ)
    mu.mem_map(0x10A0000, 0x1900000 - 0x10A0000, UC_PROT_ALL)
    mu.mem_write(0x100000, bytes(ram[:0x1800000]))
    STACK, STUB, STOP = 0x20000000, 0x21000000, 0x22000000
    mu.mem_map(STACK, 0x20000)
    mu.mem_map(STUB, 0x1000)
    mu.mem_map(STOP, 0x1000)
    mu.reg_write(UC_ARM_REG_SP, STACK + 0x10000)
    mu.reg_write(UC_ARM_REG_LR, STOP | 1)
    return mu, STACK, STUB, STOP


def run_cp_af_window(ram: bytearray, dev_flags: int, stub_pan: int, aspect_enum: int, osd_w: int, osd_h: int, y1: int, y2: int, x1: int, x2: int) -> int:
    """Execute full cpActAfWindow (0x128438..STOP) in Thumb-2 + VFPv3 Unicorn."""
    mu, STACK, _, STOP = make_thumb_uc(ram)
    obj = STACK + 0x2000
    mu.mem_write(obj + 0x1E, struct.pack("<H", dev_flags))
    mu.mem_write(obj + 0x1E58, struct.pack("<I", aspect_enum))

    def on_get_af_rect(*_):
        rect_ptr = mu.reg_read(UC_ARM_REG_R1)
        osd_w_ptr = mu.reg_read(UC_ARM_REG_R3)
        osd_h_ptr = struct.unpack("<I", mu.mem_read(mu.reg_read(UC_ARM_REG_SP), 4))[0]
        mu.mem_write(rect_ptr, struct.pack("<4I", y1, y2, x1, x2))
        mu.mem_write(osd_w_ptr, struct.pack("<H", osd_w))
        mu.mem_write(osd_h_ptr, struct.pack("<H", osd_h))
        mu.reg_write(UC_ARM_REG_R0, 1)
        mu.reg_write(UC_ARM_REG_PC, mu.reg_read(UC_ARM_REG_LR))

    for stub_va in (0x618132, 0x61831A, 0x61853C):
        mu.mem_write(stub_va, bytes.fromhex("704700bf"))
    mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_R0, 0), begin=0x618132, end=0x618134)
    mu.hook_add(UC_HOOK_CODE, on_get_af_rect, begin=0x61831A, end=0x61831C)
    mu.hook_add(UC_HOOK_CODE, lambda u, *_, v=stub_pan: u.reg_write(UC_ARM_REG_R0, v), begin=0x61853C, end=0x61853E)
    mu.reg_write(UC_ARM_REG_R0, obj)
    mu.emu_start(0x128438 | 1, STOP, count=10000)
    return mu.reg_read(UC_ARM_REG_R0)


def run_cp_af_remote(ram: bytearray, stub_pan: int, aspect_enum: int, osd_w: int, osd_h: int, y1: int, y2: int, x1: int, x2: int) -> int:
    """Execute full cpActAfWindowRemoteSend (0x128d60..STOP) in Thumb-2 + VFPv3 Unicorn."""
    mu, STACK, _, STOP = make_thumb_uc(ram)
    obj = STACK + 0x2000
    mu.mem_write(obj + 0x4D8, struct.pack("<I", aspect_enum))

    def on_get_rs_rect(*_):
        rect_ptr = mu.reg_read(UC_ARM_REG_R1)
        osd_w_ptr = mu.reg_read(UC_ARM_REG_R3)
        osd_h_ptr = struct.unpack("<I", mu.mem_read(mu.reg_read(UC_ARM_REG_SP), 4))[0]
        mu.mem_write(rect_ptr, struct.pack("<4I", y1, y2, x1, x2))
        mu.mem_write(osd_w_ptr, struct.pack("<H", osd_w))
        mu.mem_write(osd_h_ptr, struct.pack("<H", osd_h))
        mu.reg_write(UC_ARM_REG_R0, 1)
        mu.reg_write(UC_ARM_REG_PC, mu.reg_read(UC_ARM_REG_LR))

    for stub_va in (0x61A7A0, 0x61A854, 0x61AA2C):
        mu.mem_write(stub_va, bytes.fromhex("704700bf"))
    mu.hook_add(UC_HOOK_CODE, lambda u, *_: u.reg_write(UC_ARM_REG_R0, 0), begin=0x61A7A0, end=0x61A7A2)
    mu.hook_add(UC_HOOK_CODE, on_get_rs_rect, begin=0x61A854, end=0x61A856)
    mu.hook_add(UC_HOOK_CODE, lambda u, *_, v=stub_pan: u.reg_write(UC_ARM_REG_R0, v), begin=0x61AA2C, end=0x61AA2E)
    mu.reg_write(UC_ARM_REG_R0, obj)
    mu.emu_start(0x128D60 | 1, STOP, count=10000)
    return mu.reg_read(UC_ARM_REG_R0)


def run_cp_tracking_frame(ram: bytearray, dev_flags: int, stub_pan: int, aspect_enum: int, y1: int, y2: int, x1: int, x2: int, osd_w: int = 640, osd_h: int = 480) -> int:
    """Execute full cpActTrackingFrame (0x1297e8..STOP) in Thumb-2 + VFPv3 Unicorn."""
    mu, STACK, _, STOP = make_thumb_uc(ram)
    obj = STACK + 0x2000
    mu.mem_write(obj + 0x1E, struct.pack("<H", dev_flags))

    def on_get_trk_rect(*_):
        rect_ptr = mu.reg_read(UC_ARM_REG_R1)
        mu.mem_write(rect_ptr, struct.pack("<4I", y1, y2, x1, x2))
        mu.reg_write(UC_ARM_REG_R0, 1)
        mu.reg_write(UC_ARM_REG_PC, mu.reg_read(UC_ARM_REG_LR))

    def on_get_osd_size(*_):
        w_ptr = mu.reg_read(UC_ARM_REG_R2)
        h_ptr = mu.reg_read(UC_ARM_REG_R3)
        mu.mem_write(w_ptr, struct.pack("<H", osd_w))
        mu.mem_write(h_ptr, struct.pack("<H", osd_h))
        mu.reg_write(UC_ARM_REG_R0, 1)
        mu.reg_write(UC_ARM_REG_PC, mu.reg_read(UC_ARM_REG_LR))

    for stub_va in (0x62463C, 0x624648, 0x62495E, 0x62496C):
        mu.mem_write(stub_va, bytes.fromhex("704700bf"))
    mu.hook_add(UC_HOOK_CODE, on_get_trk_rect, begin=0x62463C, end=0x62463E)
    mu.hook_add(UC_HOOK_CODE, on_get_osd_size, begin=0x624648, end=0x62464A)
    mu.hook_add(UC_HOOK_CODE, lambda u, *_, v=stub_pan: u.reg_write(UC_ARM_REG_R0, v), begin=0x62495E, end=0x624960)
    mu.hook_add(UC_HOOK_CODE, lambda u, *_, a=aspect_enum: u.reg_write(UC_ARM_REG_R0, a), begin=0x62496C, end=0x62496E)
    mu.reg_write(UC_ARM_REG_R0, obj)
    mu.emu_start(0x1297E8 | 1, STOP, count=10000)
    return mu.reg_read(UC_ARM_REG_R0)


class DesqueezeOsdA7RVTests(unittest.TestCase):
    def test_libraries_present_pinned_case_safe_and_audited(self):
        for step in ("Q49", "Q50", "Q51"):
            name, sha, _ = a7r5_run.WRITE_STEPS[step]
            self.assertEqual(name, f"libJit_a7r5_dsq{step[1:]}.so")
            p = a7r5_run.S3 / name
            self.assertTrue(p.is_file(), name)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
            parse_elf64(p)
        names_ci = [nm.lower() for nm, _ in a7r5_run.PINS.values()]
        self.assertEqual(len(names_ci), len(set(names_ci)))
        self.assertIn("Q49", a7r5_run.READ_ONLY_STEPS)

    def test_levels_unique_zero_design_overlap_and_disjoint_from_ddxbase(self):
        lvls = [a7r5_run.LEVELS[k] for k in a7r5_run.WRITE_STEPS]
        self.assertEqual(len(lvls), len(set(lvls)))
        for k in ("Q49", "Q50", "Q51"):
            self.assertEqual(a7r5_run.LEVELS[k], 4500 + int(k[1:]))

        d = json.loads((DESIGNS / "desqueeze_af_a7r5_v1.json").read_text(encoding="utf8"))
        self.assertIn("OFFLINE-EMULATED ONLY", d["status"])
        self.assertFalse(d["persistent_writes"])
        self.assertTrue(d["ordered"])
        hdr = (HELPER / "expected_words_desqueeze_af_a7r5_v1.h").read_text(encoding="utf8")
        self.assertIn('#define WORDS_DESIGN "desqueeze_af_a7r5_v1"', hdr)
        self.assertIn("#define WORDS_ORDERED 1", hdr)

        cave_lo, cave_hi = (int(x, 16) for x in d["cave_range"])
        self.assertGreaterEqual(cave_lo, 0x00BEF450)
        self.assertLessEqual(cave_hi + 16, 0x00BEFF40)  # strictly before Wave 1 ddxbase 0xbeff40..0xbeffdc
        self.assertLess(cave_hi, 0x00BF0000)             # strictly inside XN=0 .text tail

        ours = []
        seen = set()
        for s in d["sites"]:
            a = int(s["ram_address"], 16)
            self.assertEqual(a % 4, 0, s)
            seen.add(a)
            ours.append((a, a + 4))
        for g in d["guards"]:
            a = int(g["ram_address"], 16)
            n = len(bytes.fromhex(g["bytes"]))
            for sa in seen:
                self.assertFalse(a < sa + 4 and sa < a + n, f"guard {a:#x} overlaps site {sa:#x}")

        for path in sorted(DESIGNS.glob("*.json")):
            if path.name == "desqueeze_af_a7r5_v1.json":
                continue
            other = json.loads(path.read_text(encoding="utf8"))
            other_entries = []
            for key in ("patches", "sites"):
                val = other.get(key)
                if isinstance(val, list):
                    other_entries.extend(val)
            for p in other_entries:
                if p.get("binary") not in (None, "cp_image", "cpapp-b.bin"):
                    continue
                addr_s = p.get("ram_address") or p.get("address")
                if not addr_s or not str(addr_s).startswith("0x"):
                    continue
                a = int(addr_s, 16)
                l = p.get("length", len(bytes.fromhex(p["old"])) if "old" in p else 4)
                for ma, mb in ours:
                    self.assertFalse(ma < a + l and a < mb, f"[{ma:#x},{mb:#x}) overlaps {path.name} [{a:#x},{a+l:#x})")

    def test_aarch64_elf_emulation_roundtrip_and_refusals(self):
        cpapp = find_cpapp()
        ram0 = make_ram_from_designs(cpapp)
        elves = {k: parse_elf64(a7r5_run.S3 / a7r5_run.WRITE_STEPS[k][0]) for k in ("Q49", "Q50", "Q51")}
        d = json.loads((DESIGNS / "desqueeze_af_a7r5_v1.json").read_text(encoding="utf8"))

        ram = bytearray(ram0)
        txt, st = run_elf_on_ram(elves["Q49"], ram)
        self.assertEqual(st["mmap_rw"], 0)
        self.assertGreaterEqual(st["mmap_ro"], 1)
        self.assertEqual(len(st["dma_writes"]), 0)
        self.assertIn("verdict: READY:", txt)

        txt, st = run_elf_on_ram(elves["Q50"], ram)
        self.assertIn("DONE:", txt)
        self.assertEqual(st["dma_writes"][-1], int(d["sites"][-1]["ram_address"], 16) & ~63)

        txt, st = run_elf_on_ram(elves["Q49"], ram)
        self.assertEqual(len(st["dma_writes"]), 0)
        self.assertIn("verdict: APPLIED:", txt)

        txt, _ = run_elf_on_ram(elves["Q50"], ram)
        self.assertIn("NOTHING TO DO", txt)

        txt, st = run_elf_on_ram(elves["Q51"], ram)
        self.assertIn("DONE:", txt)
        self.assertEqual(st["dma_writes"][0], int(d["sites"][-1]["ram_address"], 16) & ~63)
        self.assertEqual(ram, ram0)

        txt, _ = run_elf_on_ram(elves["Q49"], ram)
        self.assertIn("verdict: READY:", txt)

        ga = int(d["guards"][0]["ram_address"], 16)
        bad = bytearray(ram0)
        bad[ga - CP_RAM_BASE] ^= 0xFF
        txt, _ = run_elf_on_ram(elves["Q49"], bad)
        self.assertIn("verdict: NOT READY:", txt)
        txt, st = run_elf_on_ram(elves["Q50"], bad)
        self.assertIn("nothing is written", txt)
        self.assertEqual(len(st["dma_writes"]), 0)

        fail_ram = bytearray(ram0)
        txt, _ = run_elf_on_ram(elves["Q50"], fail_ram, fail_on_write_num=3)
        self.assertIn("NOT DONE:", txt)
        self.assertEqual(fail_ram, ram0)

        rb_ram = bytearray(ram0)
        txt, _ = run_elf_on_ram(elves["Q50"], rb_ram, corrupt_readback_after=2)
        self.assertIn("NOT DONE:", txt)
        self.assertEqual(rb_ram, ram0)

        probe = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        probe.mem_map(0x10000000, 0x1000)
        probe.mem_map(0x30000000, 0x1000, UC_PROT_READ)
        probe.mem_write(0x10000000, struct.pack("<II", 0x39000020, 0xD65F03C0))
        probe.reg_write(UC_ARM64_REG_X0, 0xEE)
        probe.reg_write(UC_ARM64_REG_X1, 0x30000000)
        with self.assertRaises(UcError) as ctx:
            probe.emu_start(0x10000000, 0x10000008)
        self.assertEqual(ctx.exception.errno, UC_ERR_WRITE_PROT)

    def test_arm32_af_remote_and_tracking_hooks_via_elf_ram(self):
        cpapp = find_cpapp()
        if cpapp is None:
            self.skipTest("Set A7RV_CPAPP_B (or A7RV_FW_DIR) for Thumb-2 emulation")
        ram0 = make_ram_from_designs(cpapp)
        elves = {k: parse_elf64(a7r5_run.S3 / a7r5_run.WRITE_STEPS[k][0]) for k in ("Q50", "Q51")}

        # Stock rejects de-squeezed/HDMI 3:2/Cinema 2b boxes
        self.assertEqual(run_cp_af_window(ram0, dev_flags=1, stub_pan=0, aspect_enum=2, osd_w=1920, osd_h=1080, y1=120, y2=960, x1=108, x2=1812), 0)
        self.assertEqual(run_cp_af_window(ram0, dev_flags=8, stub_pan=0, aspect_enum=3, osd_w=1920, osd_h=1080, y1=0, y2=1080, x1=0, x2=1920), 0)
        self.assertEqual(run_cp_af_window(ram0, dev_flags=1, stub_pan=0, aspect_enum=3, osd_w=1920, osd_h=1080, y1=304, y2=776, x1=270, x2=1650), 0)
        self.assertEqual(run_cp_af_remote(ram0, stub_pan=0, aspect_enum=3, osd_w=1920, osd_h=1080, y1=304, y2=776, x1=270, x2=1650), 0)
        self.assertEqual(run_cp_tracking_frame(ram0, dev_flags=8, stub_pan=0, aspect_enum=3, y1=0, y2=480, x1=0, x2=640), 0)

        ram = bytearray(ram0)
        txt, _ = run_elf_on_ram(elves["Q50"], ram)
        self.assertIn("DONE:", txt)

        for dev_flags, stub_pan, aspect_enum, ow, oh, y1, y2, x1, x2, want, label in (
            (1, 0, 3, 1920, 1080, 0, 964, 0, 1920, 1, "LCD 3:2 stock (0,0,640,428)"),
            (1, 1, 3, 800, 600, 0, 600, 0, 800, 1, "LCD 800x600 fast-path"),
            (1, 0, 2, 1920, 1080, 120, 960, 108, 1812, 1, "LCD col 1 with compressed H"),
            (1, 0, 1, 1920, 1080, 240, 840, 318, 1602, 1, "LCD col 2 with compressed H"),
            (2, 0, 4, 1920, 1080, 135, 945, 0, 1920, 1, "EVF 16:9 with relaxed Y/H"),
            (1, 0, 3, 1920, 1080, 304, 776, 270, 1650, 1, "LCD Cinema OSD 2b (X=90,W=460,Y=135,H=210)"),
            (1, 0, 3, 1920, 1080, 135, 945, 240, 1680, 0, "LCD bad X=80 W=480 rejected"),
            (8, 0, 3, 1920, 1080, 58, 1022, 0, 1920, 1, "HDMI 16:9 stock (0,26,640,428)"),
            (8, 0, 3, 1920, 1080, 0, 1080, 0, 1920, 1, "HDMI 3:2 full-frame (0,0,640,480)"),
            (8, 0, 3, 1920, 1080, 0, 1080, 150, 1770, 1, "HDMI 3:2 pillarboxed (50,0,540,480)"),
            (8, 0, 4, 1920, 1080, 270, 810, 150, 1770, 1, "HDMI compressed H on 3:2 (50,120,540,240)"),
            (8, 0, 3, 1920, 1080, 0, 1080, 0, 300, 0, "HDMI width 100 < 160 rejected"),
            (9, 0, 3, 1920, 1080, 0, 1080, 150, 1770, 0, "LCD+HDMI bit0 priority (not HDMI -> X=50 invalid)"),
        ):
            got = run_cp_af_window(ram, dev_flags, stub_pan, aspect_enum, ow, oh, y1, y2, x1, x2)
            self.assertEqual(got, want, f"AF failed for {label}")

        for stub_pan, aspect_enum, ow, oh, y1, y2, x1, x2, want, label in (
            (0, 3, 1920, 1080, 0, 964, 0, 1920, 1, "RemoteSend 3:2 stock"),
            (0, 3, 1920, 1080, 304, 776, 270, 1650, 1, "RemoteSend Cinema 2b"),
            (0, 3, 1920, 1080, 135, 945, 240, 1680, 0, "RemoteSend bad X=80 rejected"),
        ):
            got = run_cp_af_remote(ram, stub_pan, aspect_enum, ow, oh, y1, y2, x1, x2)
            self.assertEqual(got, want, f"RemoteSend failed for {label}")

        for dev_flags, stub_pan, aspect_enum, y1, y2, x1, x2, want, label in (
            (1, 0, 3, 0, 428, 0, 640, 1, "TRK LCD stock"),
            (1, 0, 2, 60, 420, 36, 604, 1, "TRK LCD col 1 compressed H"),
            (1, 0, 1, 100, 380, 106, 534, 1, "TRK LCD col 2 compressed H"),
            (1, 0, 3, 135, 345, 90, 550, 1, "TRK LCD Cinema 2b"),
            (1, 0, 3, 60, 420, 80, 560, 0, "TRK LCD bad X=80 W=480 rejected"),
            (1, 0, 3, 135, 345, 200, 440, 0, "TRK LCD off-center rejected"),
            (8, 0, 3, 26, 454, 0, 640, 1, "TRK HDMI stock"),
            (8, 0, 3, 0, 480, 0, 640, 1, "TRK HDMI 3:2 full frame"),
            (8, 0, 4, 120, 360, 50, 590, 1, "TRK HDMI 3:2 compressed H"),
            (8, 0, 3, 0, 480, 0, 100, 0, "TRK HDMI narrow width 100 < 160 rejected"),
            (9, 0, 3, 0, 480, 50, 590, 0, "TRK dev_flags=9 bit0 takes LCD precedence over bit3"),
        ):
            got = run_cp_tracking_frame(ram, dev_flags, stub_pan, aspect_enum, y1, y2, x1, x2)
            self.assertEqual(got, want, f"Tracking failed for {label}")

        txt, _ = run_elf_on_ram(elves["Q51"], ram)
        self.assertIn("DONE:", txt)
        self.assertEqual(ram, ram0)

    def test_anamorphic_17_18x_not_applicable_on_a7rv_400(self):
        appfw = find_appfw()
        cpapp = find_cpapp()
        if appfw is None and cpapp is None:
            self.skipTest("Set A7RV_APPFW / A7RV_CPAPP_B (or A7RV_FW_DIR)")
        if appfw is not None:
            blob = appfw.read_bytes()
            self.assertNotIn(b"SetDeSqueeze", blob)
            for sym in (
                b"DE_SQUEEZE_DISP_OFF_1_0X",
                b"DE_SQUEEZE_DISP_1_3X",
                b"DE_SQUEEZE_DISP_2_0X",
            ):
                self.assertIn(sym, blob, sym.decode("ascii"))
            for missing in (b"DE_SQUEEZE_DISP_1_5X", b"DE_SQUEEZE_DISP_1_6X", b"DE_SQUEEZE_DISP_1_7X", b"DE_SQUEEZE_DISP_1_8X"):
                self.assertNotIn(missing, blob, missing.decode("ascii"))
        if cpapp is not None:
            img = cpapp.read_bytes()
            self.assertNotIn(struct.pack("<II", 45, 104), img)

    def test_a7rv_apply_cli_selftest_dry_run_and_launchers(self):
        apply_py = CT6 / "a7r5_apply.py"
        for argv in (
            ["desqueeze-af-check", "--selftest"],
            ["desqueeze-af", "--selftest"],
            ["desqueeze-af-putback", "--selftest"],
            ["apply", "--hdmi32", "--hdmi32-pro", "--desqueeze-af", "--selftest"],
            ["putback", "--hdmi32", "--hdmi32-pro", "--desqueeze-af", "--selftest"],
            ["screen", "--desqueeze-af", "--selftest"],
            ["desqueeze-af", "--dry-run"],
        ):
            r = subprocess.run([sys.executable, "-I", "-B", str(apply_py)] + argv, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{argv}: {r.stdout}\n{r.stderr}")

        kit = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        action_args = {tuple(a["args"]) for a in kit["actions"]}
        for req in (("desqueeze-af-check",), ("desqueeze-af",), ("desqueeze-af-putback",)):
            self.assertIn(req, action_args)
        self.assertIn("--desqueeze-af", kit["extra"])

        for stem in ("desqueeze_af_check", "desqueeze_af_apply", "desqueeze_af_putback"):
            for sh in (ROOT / "linux" / f"{stem}.sh", ROOT / "macos" / f"{stem}.command"):
                self.assertTrue(sh.is_file(), sh)
                self.assertTrue(sh.stat().st_mode & stat.S_IXUSR, f"{sh.name} missing +x")
            raw = (ROOT / "windows" / f"{stem}.cmd").read_bytes()
            self.assertIn(b"\r\n", raw, stem)
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), f"{stem}.cmd has bare LF")

        readme = (ROOT / "contrib/a7rv/desqueeze_osd/README.md").read_text(encoding="utf8")
        self.assertIn("OFFLINE-EMULATED ONLY", readme)
        self.assertIn("anamorphic_17_18x", readme)


if __name__ == "__main__":
    unittest.main()
