"""Offline Unicorn ARM32 Thumb-2, AArch64 ELF, and lifecycle tests for A7R V 4.00 hdmi32 + hdmi32_pro (h43..h45, o46..o48).

OFFLINE-EMULATED ONLY — not yet tested on physical ILCE-7RM5 (4.00); volatile RAM only.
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
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6.parent / "CT1_usb_first_contact"))
sys.path.insert(0, str(CT6))
import a7r5_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import a7r5_run  # noqa: E402

DESIGNS = ROOT / "windows/tools/modding/designs"
HELPER = CT6 / "helper"
CP_BASE = 0x108000
CP_RAM_BASE = 0x00100000
CP_RAM_SIZE = 0x01900000
DRIVE_MODE_ADDR = 0x0177565C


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
        for fname in ("hdmi32_a7r5_v1.json", "hdmi32_pro_a7r5_v1.json"):
            d = json.loads((DESIGNS / fname).read_text(encoding="utf8"))
            for s in d["sites"]:
                a = int(s["ram_address"], 16)
                ram[a - CP_RAM_BASE : a - CP_RAM_BASE + 4] = bytes.fromhex(s["old"])
            for g in d["guards"]:
                a = int(g["ram_address"], 16)
                b = bytes.fromhex(g["bytes"])
                ram[a - CP_RAM_BASE : a - CP_RAM_BASE + len(b)] = b
    return ram


def apply_design_to_ram(ram: bytearray, design_name: str):
    d = json.loads((DESIGNS / f"{design_name}.json").read_text(encoding="utf8"))
    for s in d["sites"]:
        a = int(s["ram_address"], 16)
        ram[a - CP_RAM_BASE : a - CP_RAM_BASE + 4] = bytes.fromhex(s["new"])


def make_thumb_uc(ram: bytearray):
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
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


def setup_fake_obj(mu, stub_base: int, chunk_ret: dict):
    vtable = stub_base + 0x200
    obj = stub_base + 0xA00
    fn444 = stub_base + 0x80
    mu.mem_write(obj, struct.pack("<I", vtable))
    mu.mem_write(fn444, bytes.fromhex("704700bf"))
    mu.mem_write(vtable + 0x444, struct.pack("<I", fn444 | 1))

    def on_stub(uc, addr, size, _):
        if addr == fn444:
            chunk_ret["r0"] = uc.reg_read(UC_ARM_REG_R0)
            chunk_ret["r1"] = uc.reg_read(UC_ARM_REG_R1)
            chunk_ret["rect"] = struct.unpack("<4H", uc.mem_read(chunk_ret["r1"], 8))

    mu.hook_add(UC_HOOK_CODE, on_stub, begin=fn444, end=fn444 + 2)
    return obj, vtable, fn444


class Hdmi32A7RVTests(unittest.TestCase):
    def test_libraries_present_pinned_case_safe_and_audited(self):
        for step in ("h43", "h44", "h45", "o46", "o47", "o48"):
            name, sha, _ = a7r5_run.WRITE_STEPS[step]
            self.assertEqual(name, f"libJit_a7r5_hdmi{step[1:]}.so")
            p = a7r5_run.S3 / name
            self.assertTrue(p.is_file(), name)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
            parse_elf64(p)
        names_ci = [nm.lower() for nm, _ in a7r5_run.PINS.values()]
        self.assertEqual(len(names_ci), len(set(names_ci)))

    def test_levels_unique_and_zero_design_overlap(self):
        lvls = [a7r5_run.LEVELS[k] for k in a7r5_run.WRITE_STEPS]
        self.assertEqual(len(lvls), len(set(lvls)))
        for k in ("h43", "h44", "h45"):
            self.assertEqual(a7r5_run.LEVELS[k], 4300 + int(k[1:]))
        for k in ("o46", "o47", "o48"):
            self.assertEqual(a7r5_run.LEVELS[k], 4400 + int(k[1:]))

        ours = []
        for fname in ("hdmi32_a7r5_v1.json", "hdmi32_pro_a7r5_v1.json"):
            d = json.loads((DESIGNS / fname).read_text(encoding="utf8"))
            self.assertIn("OFFLINE-EMULATED ONLY", d["status"])
            self.assertFalse(d["persistent_writes"])
            hdr = (HELPER / f"expected_words_{d['design']}.h").read_text(encoding="utf8")
            self.assertIn(f'#define WORDS_DESIGN "{d["design"]}"', hdr)
            self.assertIn("#define WORDS_ORDERED 1", hdr)
            seen = set()
            for s in d["sites"]:
                a = int(s["ram_address"], 16)
                self.assertEqual(a % 4, 0, s)
                seen.add(a)
                ours.append((d["design"], a, a + 4))
            for g in d["guards"]:
                a = int(g["ram_address"], 16)
                n = len(bytes.fromhex(g["bytes"]))
                for sa in seen:
                    self.assertFalse(a < sa + 4 and sa < a + n, f"{fname} guard {a:#x} overlaps site {sa:#x}")
                ours.append((d["design"] + "_guard", a, a + n))

        for idx, (da, ma, mb) in enumerate(ours):
            for db, oa, ob in ours[idx + 1 :]:
                if da.endswith("_guard") and db.endswith("_guard"):
                    continue
                if da.endswith("_guard") != db.endswith("_guard") and da.split("_guard")[0] == db.split("_guard")[0]:
                    continue
                self.assertFalse(ma < ob and oa < mb, f"{da} [{ma:#x},{mb:#x}) overlaps {db} [{oa:#x},{ob:#x})")

        # Zero overlap with ALL sibling cpapp-b.bin designs (including lcdfill_a7r5_v1 S16/S17 and Wave 1 ddxbase 0x00beff40..)
        for path in sorted(DESIGNS.glob("*.json")):
            if path.name in ("hdmi32_a7r5_v1.json", "hdmi32_pro_a7r5_v1.json"):
                continue
            other = json.loads(path.read_text(encoding="utf8"))
            other_ranges = []
            p_list = other.get("patches") if isinstance(other.get("patches"), list) else []
            s_list = other.get("sites") if isinstance(other.get("sites"), list) else []
            for p in p_list + s_list:
                if p.get("binary") not in (None, "cp_image", "cpapp-b.bin"):
                    continue
                addr_s = p.get("ram_address") or p.get("address")
                if not addr_s or not str(addr_s).startswith("0x"):
                    continue
                a = int(addr_s, 16)
                l = p.get("length", len(bytes.fromhex(p["old"])) if "old" in p else 4)
                other_ranges.append((a, a + l))
            for my_name, ma, mb in ours:
                if my_name.endswith("_guard"):
                    continue
                for oa, ob in other_ranges:
                    self.assertFalse(ma < ob and oa < mb, f"{my_name} [{ma:#x},{mb:#x}) overlaps {path.name} [{oa:#x},{ob:#x})")

        # Strictly inside XN=0 .text tail (< 0xbf0000), leaving >= 0xbef450 free for desqueeze_af and Wave 1 ddxbase
        pro = json.loads((DESIGNS / "hdmi32_pro_a7r5_v1.json").read_text(encoding="utf8"))
        self.assertLessEqual(int(pro["summary"]["cave_range"][1], 16), 0x00BEF440)
        h32 = json.loads((DESIGNS / "hdmi32_a7r5_v1.json").read_text(encoding="utf8"))
        self.assertFalse(h32["summary"]["desqueeze_present"])

    def test_aarch64_elf_emulation_roundtrip_and_refusals(self):
        cpapp = find_cpapp()
        ram0 = make_ram_from_designs(cpapp)
        elves = {k: parse_elf64(a7r5_run.S3 / a7r5_run.WRITE_STEPS[k][0]) for k in ("h43", "h44", "h45", "o46", "o47", "o48")}

        for check_k, apply_k, put_k, design_file in (
            ("h43", "h44", "h45", "hdmi32_a7r5_v1.json"),
            ("o46", "o47", "o48", "hdmi32_pro_a7r5_v1.json"),
        ):
            d = json.loads((DESIGNS / design_file).read_text(encoding="utf8"))
            ram = bytearray(ram0)
            txt, st = run_elf_on_ram(elves[check_k], ram)
            self.assertEqual(st["mmap_rw"], 0)
            self.assertGreaterEqual(st["mmap_ro"], 1)
            self.assertEqual(len(st["dma_writes"]), 0)
            self.assertIn("verdict: READY:", txt)

            txt, st = run_elf_on_ram(elves[apply_k], ram)
            self.assertIn("DONE:", txt)
            if check_k == "o46":
                self.assertEqual(st["dma_writes"][-1], int(d["sites"][-1]["ram_address"], 16) & ~63)

            txt, st = run_elf_on_ram(elves[check_k], ram)
            self.assertEqual(len(st["dma_writes"]), 0)
            self.assertIn("verdict: APPLIED:", txt)

            txt, _ = run_elf_on_ram(elves[apply_k], ram)
            self.assertIn("NOTHING TO DO", txt)

            txt, st = run_elf_on_ram(elves[put_k], ram)
            self.assertIn("DONE:", txt)
            if check_k == "o46":
                self.assertEqual(st["dma_writes"][0], int(d["sites"][-1]["ram_address"], 16) & ~63)
            self.assertEqual(ram, ram0)

            txt, _ = run_elf_on_ram(elves[check_k], ram)
            self.assertIn("verdict: READY:", txt)

            ga = int(d["guards"][0]["ram_address"], 16)
            bad = bytearray(ram0)
            bad[ga - CP_RAM_BASE] ^= 0xFF
            txt, _ = run_elf_on_ram(elves[check_k], bad)
            self.assertIn("verdict: NOT READY:", txt)
            txt, st = run_elf_on_ram(elves[apply_k], bad)
            self.assertIn("nothing is written", txt)
            self.assertEqual(len(st["dma_writes"]), 0)

            fail_ram = bytearray(ram0)
            txt, _ = run_elf_on_ram(elves[apply_k], fail_ram, fail_on_write_num=3)
            self.assertIn("NOT DONE:", txt)
            self.assertEqual(fail_ram, ram0)

            rb_ram = bytearray(ram0)
            txt, _ = run_elf_on_ram(elves[apply_k], rb_ram, corrupt_readback_after=2)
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

    def test_arm32_fit_callers_and_calc_rect_with_s16_via_elf_ram(self):
        cpapp = find_cpapp()
        if cpapp is None:
            self.skipTest("Set A7RV_CPAPP_B (or A7RV_FW_DIR) for Thumb-2 emulation")
        ram0 = make_ram_from_designs(cpapp)
        ram = bytearray(ram0)
        elves = {k: parse_elf64(a7r5_run.S3 / a7r5_run.WRITE_STEPS[k][0]) for k in ("h44", "h45")}
        txt, _ = run_elf_on_ram(elves["h44"], ram)
        self.assertIn("DONE:", txt)

        for also_s16 in (False, True):
            r_test = bytearray(ram)
            if also_s16:
                apply_design_to_ram(r_test, "lcdfill_a7r5_v1")
            mu, STACK, STUB, STOP = make_thumb_uc(r_test)
            rect_buf = STUB + 0x900

            # 1. fit_32 callers: (0x1f1380 VDF, 0x6a0b04 chunk17, 0x6a2120 output framing)
            def call_fit_site(site, disp, src):
                mu.reg_write(UC_ARM_REG_SP, STACK + 0x10000)
                if site == 0x6A0B04:
                    mu.reg_write(UC_ARM_REG_R0, disp)
                    mu.reg_write(UC_ARM_REG_R6, src)
                    end_pc = 0x6A0B0C
                else:
                    mu.reg_write(UC_ARM_REG_R0, disp)
                    mu.reg_write(UC_ARM_REG_R1, src)
                    end_pc = site + 4
                mu.emu_start(site | 1, end_pc, count=2000)
                return mu.reg_read(UC_ARM_REG_R0)

            for site in (0x1F1380, 0x6A0B04, 0x6A2120):
                self.assertEqual(call_fit_site(site, 2, 2), 2, f"HDMI 16:9->pillarbox at {site:#x}")
                self.assertEqual(call_fit_site(site, 1, 2), 0 if also_s16 else 3, f"LCD 3:2 at {site:#x}")
                self.assertEqual(call_fit_site(site, 0, 2), 3, f"EVF 4:3 letterbox at {site:#x}")
                self.assertEqual(call_fit_site(site, 2, 0), 2, f"HDMI 4:3 pillarbox at {site:#x}")

            # 2. calc_rect (0x1f107c) with rect_32 hook at 0x1f1080
            def call_calc_rect(panel_w, panel_h, disp, src, fit):
                sp = STACK + 0x10000
                mu.mem_write(rect_buf, b"\x00" * 8)
                mu.mem_write(sp, struct.pack("<II", fit, rect_buf))
                mu.reg_write(UC_ARM_REG_SP, sp)
                mu.reg_write(UC_ARM_REG_R0, STUB + 0x920)
                mu.reg_write(UC_ARM_REG_R1, (panel_h << 16) | panel_w)
                mu.reg_write(UC_ARM_REG_R2, disp)
                mu.reg_write(UC_ARM_REG_R3, src)
                mu.reg_write(UC_ARM_REG_LR, STOP | 1)
                mu.emu_start(0x1F107C | 1, STOP, count=5000)
                return struct.unpack("<4H", mu.mem_read(rect_buf, 8))

            self.assertEqual(call_calc_rect(1920, 1080, 2, 2, 0), (150, 0, 1620, 1080))
            self.assertEqual(call_calc_rect(3840, 2160, 2, 2, 0), (300, 0, 3240, 2160))
            self.assertEqual(call_calc_rect(1920, 1080, 2, 0, 3), (0, 0, 1920, 1080))
            self.assertEqual(call_calc_rect(640, 428, 1, 2, 0 if also_s16 else 3),
                             (0, 0, 640, 428) if also_s16 else (0, 34, 640, 360))

        txt, _ = run_elf_on_ram(elves["h45"], ram)
        self.assertIn("DONE:", txt)
        self.assertEqual(ram, ram0)

    def test_arm32_hdmi32_pro_cave_and_hooks_via_elf_ram(self):
        cpapp = find_cpapp()
        if cpapp is None:
            self.skipTest("Set A7RV_CPAPP_B (or A7RV_FW_DIR) for Thumb-2 emulation")
        d = json.loads((DESIGNS / "hdmi32_pro_a7r5_v1.json").read_text(encoding="utf8"))
        cave_addr = int(d["summary"]["cave_range"][0], 16)

        ram0 = make_ram_from_designs(cpapp)
        ram = bytearray(ram0)
        elves = {k: parse_elf64(a7r5_run.S3 / a7r5_run.WRITE_STEPS[k][0]) for k in ("o47", "o48")}
        txt, _ = run_elf_on_ram(elves["o47"], ram)
        self.assertIn("DONE:", txt)
        mu, STACK, STUB, STOP = make_thumb_uc(ram)

        # Test pillarbox_rect_3x2 @ cave_addr
        rect_p = STUB + 0x900
        for (x, y, w, h), exp in (
            ((0, 0, 1920, 1080), (150, 0, 1620, 1080)),
            ((0, 0, 3840, 2160), (300, 0, 3240, 2160)),
            ((150, 0, 1620, 1080), (150, 0, 1620, 1080)),
            ((0, 0, 1440, 1080), (0, 60, 1440, 960)),
        ):
            mu.mem_write(rect_p, struct.pack("<4H", x, y, w, h))
            mu.reg_write(UC_ARM_REG_SP, STACK + 0x10000)
            mu.reg_write(UC_ARM_REG_R0, rect_p)
            mu.reg_write(UC_ARM_REG_LR, STOP | 1)
            mu.emu_start(cave_addr | 1, STOP, count=2000)
            self.assertEqual(struct.unpack("<4H", mu.mem_read(rect_p, 8)), exp)

        # Test Hook 1 @ 0x1f12b0..0x1f12b6 (VDF HDMI OSD): sb==4 HDMI vs sb==1/2/0x40
        for sb, drv, applied_h32, exp_rect in (
            (4, 0x0820, False, (150, 0, 1620, 1080)),
            (4, 0x2820, False, (150, 0, 1620, 1080)),
            (4, 0x0880, False, (150, 0, 1620, 1080)),
            (4, 0x0890, False, (150, 0, 1620, 1080)),
            (4, 0x08C0, False, (150, 0, 1620, 1080)),
            (4, 0x08D0, False, (150, 0, 1620, 1080)),
            (4, 0x0810, True,  (150, 0, 1620, 1080)),
            (4, 0x0810, False, (0, 0, 1920, 1080)),
            (4, 0x0830, False, (0, 0, 1920, 1080)),
            (1, 0x08C0, True,  (0, 0, 1920, 1080)),
            (2, 0x08C0, True,  (0, 0, 1920, 1080)),
            (0x40, 0x08C0, True, (0, 0, 1920, 1080)),
        ):
            r2 = bytearray(ram)
            if applied_h32:
                apply_design_to_ram(r2, "hdmi32_a7r5_v1")
            mu2, STACK2, STUB2, _ = make_thumb_uc(r2)
            mu2.mem_write(DRIVE_MODE_ADDR, struct.pack("<H", drv))
            seen_call = {}
            obj, _, fn444 = setup_fake_obj(mu2, STUB2, seen_call)
            sp = STACK2 + 0x10000
            mu2.mem_write(sp + 0x28, struct.pack("<4H", 0, 0, 1920, 1080))
            mu2.reg_write(UC_ARM_REG_SP, sp)
            mu2.reg_write(UC_ARM_REG_R9, sb)
            mu2.reg_write(UC_ARM_REG_R10, obj)
            mu2.reg_write(UC_ARM_REG_R2, fn444 | 1)
            mu2.emu_start(0x1F12B0 | 1, 0x1F12B6, count=5000)
            self.assertEqual(seen_call["r0"], obj)
            self.assertEqual(seen_call["r1"], sp + 0x28)
            self.assertEqual(seen_call["rect"], exp_rect)

        # Test Hook 2 @ 0x6a0c0a..0x6a0c16 (chunk 0x17): [sp+0x14/0x16]=out_w/out_h, [sp+0x20]=osd_rect
        for out_w, out_h, drv, applied_h32, exp_rect in (
            (1920, 1080, 0x08C0, False, (150, 0, 1620, 1080)),
            (3840, 2160, 0x0820, False, (300, 0, 3240, 2160)),
            (4096, 2160, 0x08C0, False, (428, 0, 3240, 2160)),
            (1920, 1080, 0x0810, True,  (150, 0, 1620, 1080)),
            (1920, 1080, 0x0810, False, (0, 0, 1920, 1080)),
            (1024, 682,  0x08C0, True,  (0, 0, 1024, 682)),
            (2048, 1536, 0x08C0, True,  (0, 0, 2048, 1536)),
        ):
            r2 = bytearray(ram)
            if applied_h32:
                apply_design_to_ram(r2, "hdmi32_a7r5_v1")
            mu2, STACK2, STUB2, _ = make_thumb_uc(r2)
            mu2.mem_write(DRIVE_MODE_ADDR, struct.pack("<H", drv))
            seen_call = {}
            obj, _, _ = setup_fake_obj(mu2, STUB2, seen_call)
            sp = STACK2 + 0x10000
            mu2.mem_write(sp + 0x14, struct.pack("<2H", out_w, out_h))
            mu2.mem_write(sp + 0x20, struct.pack("<4H", 0, 0, out_w, out_h))
            mu2.reg_write(UC_ARM_REG_SP, sp)
            mu2.reg_write(UC_ARM_REG_R4, obj)
            mu2.emu_start(0x6A0C0A | 1, 0x6A0C16, count=5000)
            self.assertEqual(seen_call["r0"], obj)
            self.assertEqual(seen_call["r1"], sp + 0x20)
            self.assertEqual(seen_call["rect"], exp_rect)

        txt, _ = run_elf_on_ram(elves["o48"], ram)
        self.assertIn("DONE:", txt)
        self.assertEqual(ram, ram0)

    def test_launchers_and_cli_selftest(self):
        for stem in (
            "hdmi32_check", "hdmi32_apply", "hdmi32_putback",
            "hdmi32_pro_check", "hdmi32_pro_apply", "hdmi32_pro_putback",
        ):
            for sh in (ROOT / "linux" / f"{stem}.sh", ROOT / "macos" / f"{stem}.command"):
                self.assertTrue(sh.is_file(), sh)
                self.assertTrue(sh.stat().st_mode & stat.S_IXUSR, f"{sh.name} not executable")
            cmdf = ROOT / "windows" / f"{stem}.cmd"
            raw = cmdf.read_bytes()
            self.assertIn(b"\r\n", raw, f"{cmdf.name} missing CRLF")
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), f"{cmdf.name} has bare LF")

        for args in (
            ["hdmi32-check", "--dry-run"],
            ["hdmi32", "--dry-run"],
            ["hdmi32-putback", "--dry-run"],
            ["hdmi32-pro-check", "--dry-run"],
            ["hdmi32-pro", "--dry-run"],
            ["hdmi32-pro-putback", "--dry-run"],
            ["hdmi32-check", "--selftest"],
            ["hdmi32", "--selftest"],
            ["hdmi32-putback", "--selftest"],
            ["hdmi32-pro-check", "--selftest"],
            ["hdmi32-pro", "--selftest"],
            ["hdmi32-pro-putback", "--selftest"],
            ["apply", "--hdmi32", "--hdmi32-pro", "--selftest"],
            ["putback", "--hdmi32", "--hdmi32-pro", "--selftest"],
            ["screen", "--hdmi32", "--hdmi32-pro", "--selftest"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *args],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r.returncode, 0, f"{args} failed:\n{r.stdout}\n{r.stderr}")


if __name__ == "__main__":
    unittest.main()
