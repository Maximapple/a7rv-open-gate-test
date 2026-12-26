"""Offline unit + Unicorn emulation tests for ddxbase_a7r5_v1 (A7R V 4.00).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
"""
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import (
    Uc,
    UC_ARCH_ARM,
    UC_ARCH_ARM64,
    UC_HOOK_CODE,
    UC_HOOK_INTR,
    UC_MODE_ARM,
    UC_MODE_THUMB,
    UC_PROT_EXEC,
    UC_PROT_READ,
    UC_PROT_WRITE,
)
from unicorn import arm64_const as A64
from unicorn import arm_const as A32

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402
import ct1_common as c  # noqa: E402

DESIGN_PATH = ROOT / "windows/tools/modding/designs/ddxbase_a7r5_v1.json"
CAVE_HDR = CT6 / "helper/expected_words_ddxbase_cave_a7r5_v1.h"
MAIN_HDR = CT6 / "helper/expected_words_ddxbase_main_a7r5_v1.h"
BUILDER = ROOT / "windows/tools/modding/a7r5/build_ddxbase_a7r5.py"

BASE = 0x108000
RODATA_START = 0xBF0000


def _find_cpapp():
    cands = []
    if os.environ.get("A7RV_CPAPP_B"):
        cands.append(Path(os.environ["A7RV_CPAPP_B"]))
    cands.append(ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha8/cpapp-b.bin")
    return next((p for p in cands if p.is_file()), None)


class _Mem:
    def __init__(self, image: bytes):
        self.pages = {}
        self.image = image

    def page(self, a: int):
        a &= ~0xFFF
        if a not in self.pages:
            p = bytearray(4096)
            if BASE <= a < BASE + len(self.image):
                chunk = self.image[a - BASE:a - BASE + 4096]
                p[:len(chunk)] = chunk
            self.pages[a] = p
        return self.pages[a]

    def read(self, a: int, n: int) -> bytes:
        return bytes(self.page(a + k)[(a + k) & 0xFFF] for k in range(n))

    def write(self, a: int, data: bytes):
        for k, v in enumerate(data):
            self.page(a + k)[(a + k) & 0xFFF] = v


def _run_so_in_unicorn(so_path: Path, mem: _Mem, allowed: dict, lose=None):
    """Self-contained AArch64 ELF Unicorn harness for level 16/17 .so libraries."""
    elf = so_path.read_bytes()
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    SOB, STUB, BUF, PHYS, STACK, STOP = 0x10000000, 0x20000000, 0x30000000, 0x410000000, 0x40000000, 0x50000000
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    for base, size in ((SOB, 0x100000), (STUB, 0x1000), (BUF, 0x2000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)
    for p in ph:
        if p[0] == 1:
            mu.mem_write(SOB + p[3], elf[p[2]:p[2] + p[5]])
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    dyn = next(p for p in ph if p[0] == 2)
    tags, needed = {}, []
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        needed.append(v) if t == 1 else tags.__setitem__(t, v)
    cstr = lambda o: elf[o:elf.index(b"\0", o)].decode()
    assert [cstr(va2off(tags[5]) + n) for n in needed] == ["libsencore.so"]
    name = lambda i: cstr(va2off(tags[5]) + struct.unpack_from("<I", elf, va2off(tags[6]) + 24 * i)[0])
    stubs = {"_Z9dmm_allocjPj": STUB, "_Z8dmm_freej": STUB + 16, "sen_dma_transfer": STUB + 32}
    for a in stubs.values():
        mu.mem_write(a, struct.pack("<I", 0xD65F03C0))
    for t, s in ((7, 8), (23, 2)):
        for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
            where, info, add = struct.unpack_from("<QQq", elf, o)
            val = SOB + add if (info & 0xFFFFFFFF) == 1027 else stubs[name(info >> 32)]
            mu.mem_write(SOB + where, struct.pack("<Q", val))
    init = [struct.unpack("<Q", mu.mem_read(SOB + tags[25] + o, 8))[0] for o in range(0, tags[27], 8)]

    # Protect .rodata in the AArch64 .so as UC_PROT_READ only
    ef = ELFFile(so_path.open("rb"))
    ro = ef.get_section_by_name(".rodata")
    if ro is not None and ro["sh_size"] > 0:
        ro_lo = (ro["sh_addr"] + 0xFFF) & ~0xFFF
        ro_hi = (ro["sh_addr"] + ro["sh_size"]) & ~0xFFF
        if ro_hi > ro_lo:
            mu.mem_protect(SOB + ro_lo, ro_hi - ro_lo, UC_PROT_READ)

    state = {"out": bytearray(), "fds": {3: "/dev/mem"}, "next_fd": 4, "n_writes": 0, "bad": None}

    def on_intr(uc, intno, _):
        nr = uc.reg_read(A64.UC_ARM64_REG_X8)
        x = lambda n: uc.reg_read(getattr(A64, f"UC_ARM64_REG_X{n}"))
        rstr = lambda p: b"".join(iter(lambda it=iter(range(512)): bytes(uc.mem_read(p + next(it), 1)), b"\0")).decode()
        ret = 0
        if nr == 56:  # openat
            path = rstr(x(1))
            if path == "/tmp_wbshd/readcheck_result.txt":
                ret = 10
            elif path == "/dev/mem":
                ret = 3
            else:
                ret = -2
        elif nr == 57:  # close
            ret = 0
        elif nr == 64:  # write
            if x(0) == 10:
                state["out"].extend(bytes(uc.mem_read(x(1), x(2))))
            ret = x(2)
        elif nr == 175:  # geteuid
            ret = 0
        elif nr == 222:  # mmap
            ret = BUF if x(4) == 3 and x(5) == PHYS else -1
        elif nr == 215:  # munmap
            ret = 0
        else:
            state["bad"] = f"unexpected syscall {nr}"
            uc.emu_stop()
            return
        uc.reg_write(A64.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    def on_code(uc, addr, size, _):
        x = lambda n: uc.reg_read(getattr(A64, f"UC_ARM64_REG_X{n}"))
        if addr == stubs["_Z9dmm_allocjPj"]:
            uc.mem_write(x(1), struct.pack("<I", 1))
            uc.reg_write(A64.UC_ARM64_REG_X0, PHYS)
        elif addr == stubs["_Z8dmm_freej"]:
            uc.reg_write(A64.UC_ARM64_REG_X0, 0)
        elif addr == stubs["sen_dma_transfer"]:
            d, src, dst, n = x(0) & 0xFFFFFFFF, x(1), x(2), x(3) & 0xFFFFFFFF
            cp_addr = src if d == 0 else dst
            if d not in (0, 1) or (dst if d == 0 else src) != PHYS or cp_addr & 63 or n & 63 or not 0 < n <= 4096 or cp_addr < BASE or cp_addr + n > 0x10000000:
                state["bad"] = f"bad transfer dir={d} src={src:#x} dst={dst:#x} n={n}"
                uc.emu_stop()
                return
            if d == 0:
                uc.mem_write(BUF, mem.read(cp_addr, n))
            else:
                data = bytes(uc.mem_read(BUF, n))
                now = mem.read(cp_addr, n)
                for k in range(n):
                    if data[k] != now[k] and data[k] not in allowed.get(cp_addr + k, ()):
                        state["bad"] = f"unauthorized write at {cp_addr + k:#x}: {data[k]:#x}"
                        uc.emu_stop()
                        return
                state["n_writes"] += 1
                if lose != state["n_writes"]:
                    mem.write(cp_addr, data)
            uc.reg_write(A64.UC_ARM64_REG_X0, 0)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.hook_add(UC_HOOK_CODE, on_code, begin=STUB, end=STUB + 0x100)
    mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0x80000)
    for fn in init:
        mu.reg_write(A64.UC_ARM64_REG_X30, STOP)
        mu.emu_start(fn, STOP, count=2_000_000)
    return state["bad"], state["n_writes"], state["out"].decode("utf8", "replace")


class DdxBaseA7RVTests(unittest.TestCase):
    def test_pins_elf_and_disjoint_levels(self):
        for step in ("D16", "D17", "E16", "E17", "Y16", "Y17", "Z16", "Z17"):
            name, sha, _ = a7r5_run.WRITE_STEPS[step]
            p = a7r5_run.S3 / name
            self.assertTrue(p.is_file(), p)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
            ef = ELFFile(p.open("rb"))
            self.assertEqual(ef["e_machine"], "EM_AARCH64")
            dyn = ef.get_section_by_name(".dynamic")
            needed = [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"]
            self.assertEqual(needed, ["libsencore.so"])

        levels = a7r5_run.LEVELS
        wkeys = [k for k in levels if k in a7r5_run.WRITE_STEPS]
        self.assertEqual(len({levels[k] for k in wkeys}), len(wkeys))
        self.assertEqual((levels["D16"], levels["D17"], levels["E16"], levels["E17"]), (2116, 2117, 2216, 2217))
        self.assertEqual((levels["Y16"], levels["Y17"], levels["Z16"], levels["Z17"]), (2516, 2517, 2616, 2617))

    def test_design_cave_bounds_and_cli(self):
        d = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
        self.assertEqual(d["design"], "ddxbase_a7r5_v1")
        self.assertEqual(d["build"], "a7r5_400")
        lo, hi = (int(x, 16) for x in d["cave_range"])
        self.assertGreaterEqual(lo, 0xBEF168)
        self.assertLessEqual(hi, RODATA_START)
        self.assertTrue(CAVE_HDR.is_file() and MAIN_HDR.is_file() and BUILDER.is_file())

        self.assertEqual(a7r5_apply.STEPS["ddxbase"], ("D16", "E16", "Y16", "Z16"))
        self.assertEqual(a7r5_apply.STEPS["ddxbase-putback"], ("Z17", "Y17", "E17", "D17"))
        for form in ("ddxbase", "ddxbase-putback"):
            for flag in ("--selftest", "--dry-run"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), form, flag],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (form, flag, r.stdout[-400:], r.stderr[-400:]))
        for name in ("ddxbase_apply", "ddxbase_putback"):
            self.assertTrue((ROOT / "linux" / f"{name}.sh").is_file())
            self.assertTrue((ROOT / "macos" / f"{name}.command").is_file())
            self.assertTrue((ROOT / "windows" / f"{name}.cmd").is_file())
        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        self.assertIn(("ddxbase",), [tuple(a["args"]) for a in ko["actions"]])
        self.assertIn(("ddxbase-putback",), [tuple(a["args"]) for a in ko["actions"]])

    def test_aarch64_elf_emulation_apply_putback_guards_rollbacks(self):
        cp_path = _find_cpapp()
        if cp_path is None:
            self.skipTest("A7R V cpapp-b.bin not available")
        cp = cp_path.read_bytes()
        d = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
        allowed = {}
        for s in d["cave_sites"] + d["commit_sites"]:
            a = int(s["ram_address"], 16)
            for k, (o, n) in enumerate(zip(bytes.fromhex(s["old"]), bytes.fromhex(s["new"]))):
                allowed[a + k] = (o, n)

        mem = _Mem(cp)

        def run_step(step, lose=None):
            so_path = a7r5_run.S3 / a7r5_run.WRITE_STEPS[step][0]
            return _run_so_in_unicorn(so_path, mem, allowed, lose=lose)

        for step in ("D16", "E16"):
            bad, nw, txt = run_step(step)
            self.assertIsNone(bad, bad)
            self.assertIn("DONE: every site holds the target bytes (apply)", txt)
            bad2, nw2, txt2 = run_step(step)
            self.assertIsNone(bad2)
            self.assertIn("NOTHING TO DO", txt2)
            self.assertEqual(nw2, 0)

        for step in ("E17", "D17"):
            bad, nw, txt = run_step(step)
            self.assertIsNone(bad, bad)
            self.assertIn("DONE: every site holds the target bytes (put back)", txt)

        # Verify full byte-for-byte restoration
        for s in d["cave_sites"] + d["commit_sites"]:
            a = int(s["ram_address"], 16)
            self.assertEqual(mem.read(a, 4), bytes.fromhex(s["old"]))

        # Guard mismatch refused
        g0 = int(d["commit_guards"][0]["ram_address"], 16)
        orig_b = mem.read(g0, 1)
        mem.write(g0, bytes([orig_b[0] ^ 0xFF]))
        bad, nw, txt = run_step("E16")
        self.assertIsNone(bad)
        self.assertEqual(nw, 0)
        self.assertIn("nothing is written", txt)
        mem.write(g0, orig_b)

        # Lost write rollback on D16
        bad, nw, txt = run_step("D16", lose=5)
        self.assertIsNone(bad)
        self.assertIn("NOT DONE: a step failed; every site this run touched was put back", txt)
        for s in d["cave_sites"]:
            a = int(s["ram_address"], 16)
            self.assertEqual(mem.read(a, 4), bytes.fromhex(s["old"]))

    def test_thumb2_unicorn_cave_with_rodata_prot_read(self):
        cp_path = _find_cpapp()
        if cp_path is None:
            self.skipTest("A7R V cpapp-b.bin not available")
        cp = bytearray(cp_path.read_bytes())
        d = json.loads(DESIGN_PATH.read_text(encoding="utf8"))

        for s in d["cave_sites"] + d["commit_sites"]:
            a = int(s["ram_address"], 16)
            cp[a - BASE:a - BASE + 4] = bytes.fromhex(s["new"])

        LIVE = int(d["live_commit_site"], 16)
        RESUME = int(d["resume_site"], 16)
        FN_LOOKUP = int(d["fn_lookup_desc"], 16)
        FN_LOAD = int(d["fn_load_ddx"], 16)

        TEXT_END = RODATA_START
        RO_END = (BASE + len(cp) + 0xFFF) & ~0xFFF
        SCRATCH = 0x2000000
        STACK = 0x2100000

        def run_case(drive_mode, key_flags, orig_attr, orig_rect_h, live_rect_h, base_attr, orig_valid=0x101):
            mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
            mu.mem_map(0x100000, TEXT_END - 0x100000, UC_PROT_READ | UC_PROT_EXEC)
            mu.mem_map(RODATA_START, RO_END - RODATA_START, UC_PROT_READ)  # strict UC_PROT_READ on .rodata >= 0xbf0000
            mu.mem_map(SCRATCH, 0x10000, UC_PROT_READ | UC_PROT_WRITE)
            mu.mem_map(STACK - 0x10000, 0x20000, UC_PROT_READ | UC_PROT_WRITE)

            mu.mem_write(BASE, bytes(cp[:RODATA_START - BASE]))
            mu.mem_write(RODATA_START, bytes(cp[RODATA_START - BASE:]))

            key_p = SCRATCH + 0x100
            desc_p = SCRATCH + 0x200
            rect_p = SCRATCH + 0x300
            tbl_p = SCRATCH + 0x400
            mu.mem_write(key_p, struct.pack("<IB", drive_mode, key_flags))
            desc_buf = bytearray(32)
            struct.pack_into("<I", desc_buf, 0, orig_valid)
            desc_buf[0x14] = orig_attr
            struct.pack_into("<H", desc_buf, 0x1C, orig_rect_h)
            mu.mem_write(desc_p, bytes(desc_buf))
            mu.mem_write(rect_p, struct.pack("<HHii", live_rect_h, 4752, 0, 0))

            obs = {"lookup_calls": [], "load_desc_ptr": None, "load_rect_h": None}

            def hook(uc, addr, size, _):
                if addr == FN_LOOKUP:
                    r0, r1, r2 = uc.reg_read(A32.UC_ARM_REG_R0), uc.reg_read(A32.UC_ARM_REG_R1), uc.reg_read(A32.UC_ARM_REG_R2)
                    dm, fl = struct.unpack("<IB", bytes(uc.mem_read(r1, 5)))
                    obs["lookup_calls"].append((dm, fl, r2))
                    out = bytearray(32)
                    struct.pack_into("<I", out, 0, 0x202)
                    out[0x14] = base_attr
                    struct.pack_into("<H", out, 0x1C, 6336)
                    uc.mem_write(r0, bytes(out))
                    uc.reg_write(A32.UC_ARM_REG_PC, uc.reg_read(A32.UC_ARM_REG_LR) | 1)
                elif addr == FN_LOAD:
                    r2 = uc.reg_read(A32.UC_ARM_REG_R2)
                    r3 = uc.reg_read(A32.UC_ARM_REG_R3)
                    obs["load_desc_ptr"] = r2
                    obs["load_desc_valid"] = struct.unpack("<I", bytes(uc.mem_read(r2, 4)))[0]
                    obs["load_desc_attr"] = uc.mem_read(r2 + 0x14, 1)[0]
                    obs["load_rect_h"] = struct.unpack("<H", bytes(uc.mem_read(r3, 2)))[0]
                    uc.reg_write(A32.UC_ARM_REG_PC, uc.reg_read(A32.UC_ARM_REG_LR) | 1)

            mu.hook_add(UC_HOOK_CODE, hook)
            mu.reg_write(A32.UC_ARM_REG_SP, STACK)
            mu.reg_write(A32.UC_ARM_REG_R0, 1)
            mu.reg_write(A32.UC_ARM_REG_R1, 0x11112222)
            mu.reg_write(A32.UC_ARM_REG_R2, desc_p)
            mu.reg_write(A32.UC_ARM_REG_R5, rect_p)
            mu.reg_write(A32.UC_ARM_REG_R6, key_p)
            mu.reg_write(A32.UC_ARM_REG_R9, tbl_p)
            mu.emu_start(LIVE | 1, RESUME, count=5000)
            self.assertEqual(mu.reg_read(A32.UC_ARM_REG_SP), STACK)
            self.assertEqual(mu.reg_read(A32.UC_ARM_REG_PC), RESUME)
            return obs, desc_p

        # 1. Stock 4K pass-through (0x880, 0x8c0, rect_h 2672 & 2692)
        for dm in (0x0880, 0x08C0):
            for rh in (2672, 2692):
                obs, desc_p = run_case(dm, 0x25, 0x00, 2672, rh, base_attr=0x02)
                self.assertEqual(obs["lookup_calls"], [])
                self.assertEqual(obs["load_desc_ptr"], desc_p)

        # 2. Open-gate redirect to BASE 0x8000 (0x880, 0x8c0, 0x2880, 0x28c0, rect_h 3168 & 3188)
        for dm in (0x0880, 0x08C0, 0x2880, 0x28C0):
            for rh in (3168, 3188):
                obs, desc_p = run_case(dm, 0x45, 0x00, 2672, rh, base_attr=0x02)
                self.assertEqual(len(obs["lookup_calls"]), 1)
                self.assertEqual(obs["lookup_calls"][0][0], 0x8000)
                self.assertEqual(obs["lookup_calls"][0][1], (0x45 & 0x60) | 0x10)
                self.assertNotEqual(obs["load_desc_ptr"], desc_p)
                self.assertEqual(obs["load_desc_valid"], 0x202)
                self.assertEqual(obs["load_desc_attr"], 0x02)
                self.assertEqual(obs["load_rect_h"], rh)

        # 3. Already BASE, disabled (0xffff), non-OG mode (0x5000, 0x0820) -> pass-through
        for args in [
            (0x0880, 0x00, 0x02, 2672, 3168, 0x02, 0x101),
            (0x0880, 0x00, 0x00, 2672, 3168, 0x02, 0xFFFF),
            (0x5000, 0x00, 0x00, 2672, 3168, 0x02, 0x101),
            (0x0820, 0x00, 0x00, 2672, 3168, 0x02, 0x101),
        ]:
            obs, desc_p = run_case(*args)
            self.assertEqual(obs["lookup_calls"], [])
            self.assertEqual(obs["load_desc_ptr"], desc_p)

        # 4. Graceful fallback when BASE lookup fails (base_attr=0)
        obs, desc_p = run_case(0x08C0, 0x25, 0x00, 2672, 3168, base_attr=0x00)
        self.assertEqual(len(obs["lookup_calls"]), 1)
        self.assertEqual(obs["load_desc_ptr"], desc_p)

    def test_ddxcopy_elf_and_thumb2_unicorn(self):
        import re
        cp_path = _find_cpapp()
        if cp_path is None:
            self.skipTest("A7R V cpapp-b.bin not available")
        cp = cp_path.read_bytes()

        def parse_hdr(path):
            txt = path.read_text(encoding="utf8")
            words = [(int(a, 16), bytes(int(x, 16) for x in s.split(",")), bytes(int(x, 16) for x in n.split(",")))
                     for a, s, n in re.findall(r"\{\s*(0x[0-9a-fA-F]+),\s*\{([^}]+)\},\s*\{([^}]+)\}", txt)]
            guards = [(int(a, 16), int(ln), bytes(int(x, 16) for x in bs.split(",")))
                      for a, ln, bs in re.findall(r"\{\s*(0x[0-9a-fA-F]+),\s*(\d+),\s*\{([^}]+)\}", txt)]
            return words, guards

        c_hdr = CT6 / "helper/expected_words_ddxcopy_cave_a7r5_v1.h"
        m_hdr = CT6 / "helper/expected_words_ddxcopy_main_a7r5_v1.h"
        c_words, c_guards = parse_hdr(c_hdr)
        m_words, m_guards = parse_hdr(m_hdr)
        self.assertEqual(len(c_words), 129)
        self.assertEqual(len(m_words), 1)
        self.assertEqual(len({g[0] for g in c_guards + m_guards}), 5)
        self.assertLess(max(a for a, _, _ in c_words) + 4, 0xBEFF30)

        allowed = {}
        for a, old, new in c_words + m_words:
            for k, (o, n) in enumerate(zip(old, new)):
                allowed[a + k] = (o, n)

        mem = _Mem(cp)
        for step in ("Y16", "Z16"):
            bad, nw, txt = _run_so_in_unicorn(a7r5_run.S3 / a7r5_run.WRITE_STEPS[step][0], mem, allowed)
            self.assertIsNone(bad, bad)
            self.assertIn("DONE: every site holds the target bytes (apply)", txt)
            bad2, nw2, txt2 = _run_so_in_unicorn(a7r5_run.S3 / a7r5_run.WRITE_STEPS[step][0], mem, allowed)
            self.assertIsNone(bad2)
            self.assertIn("NOTHING TO DO", txt2)
            self.assertEqual(nw2, 0)

        # Build DMA-patched image and run Thumb-2 ddxcopy shifter (col 10 and col 2258)
        patched = bytearray(cp)
        for a, _, new in c_words + m_words:
            patched[a - BASE:a - BASE + 4] = new

        def pack(pixels):
            by = {}
            for x, y in pixels:
                by[(y, x >> 2)] = by.get((y, x >> 2), 0) | (1 << (x & 3))
            words = [((y & 0x3FFF) << 16) | ((gx & 0xFFF) << 4) | m for (y, gx), m in sorted(by.items())]
            words.append(0x3FFEFFE0)
            return struct.pack(f"<{len(words)}I", *words)

        def unpack(buf):
            pts = []
            for o in range(0, len(buf), 4):
                w = struct.unpack_from("<I", buf, o)[0]
                if w == 0 or w == 0x3FFEFFE0:
                    break
                y, x4 = (w >> 16) & 0x3FFF, (w >> 4) & 0xFFF
                for b in range(4):
                    if w & (1 << b):
                        pts.append(((x4 << 2) + b, y))
            return pts

        def run_shifter(img, entry_pc, shift_flag, pixels, gated=True):
            mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
            mu.mem_map(0x100000, RODATA_START - 0x100000, UC_PROT_READ | UC_PROT_EXEC)
            mu.mem_map(RODATA_START, ((BASE + len(img) + 0xFFF) & ~0xFFF) - RODATA_START, UC_PROT_READ)
            mu.mem_write(BASE, bytes(img[:RODATA_START - BASE]))
            mu.mem_write(RODATA_START, bytes(img[RODATA_START - BASE:]))
            scratch, stack, stop, sram = 0x2000000, 0x2100000, 0x2200000, 0x3000000
            mu.mem_map(scratch, 0x10000, UC_PROT_READ | UC_PROT_WRITE)
            mu.mem_map(stack - 0x10000, 0x20000, UC_PROT_READ | UC_PROT_WRITE)
            mu.mem_map(stop, 0x1000, UC_PROT_READ | UC_PROT_EXEC)
            mu.mem_map(sram, 0x100000, UC_PROT_READ | UC_PROT_WRITE)
            sp_cur = stack - 0x50
            entry_p, out_cnt_p, in_buf, desc_p = scratch + 0x100, scratch + 0x140, scratch + 0x200, scratch + 0x300
            mu.mem_write(in_buf, pack(pixels))
            mu.mem_write(entry_p, struct.pack("<II", 0, 0xF3510000))
            mu.mem_write(desc_p, bytes(0x20))
            mu.mem_write(desc_p + 0x14, struct.pack("<I", shift_flag))
            sram_base = (sram - 0xFF000000) & 0xFFFFFFFF
            mu.mem_write(sp_cur, struct.pack("<IIIIIII", (1200 << 16) | 200, 0, 0, sram_base, 0, 0, desc_p))
            mu.mem_write(sp_cur + 0x1C, struct.pack("<I", stack if gated else stack + 0x10))
            mu.reg_write(A32.UC_ARM_REG_SP, sp_cur)
            mu.reg_write(A32.UC_ARM_REG_LR, stop | 1)
            mu.reg_write(A32.UC_ARM_REG_R0, entry_p)
            mu.reg_write(A32.UC_ARM_REG_R1, out_cnt_p)
            mu.reg_write(A32.UC_ARM_REG_R2, in_buf)
            mu.reg_write(A32.UC_ARM_REG_R3, sp_cur)
            mu.emu_start(entry_pc | 1, stop, count=40000)
            nb = mu.reg_read(A32.UC_ARM_REG_R0)
            return unpack(bytes(mu.mem_read(sram + 0xB0000, nb)))

        inp = [(10, 20), (11, 20), (2258, 20), (2258, 21)]
        self.assertEqual(run_shifter(cp, 0x75943A, 2, inp), inp)
        self.assertEqual(run_shifter(patched, 0xBEFD12, 0, inp), [(4, 10), (5, 10), (1128, 10), (1128, 11)])
        self.assertEqual(run_shifter(patched, 0xBEFD12, 2, inp), [(2, 10), (3, 10), (1126, 10), (1126, 11)])
        self.assertEqual(run_shifter(patched, 0xBEFD12, 2, inp, gated=False), inp)

        # Putback Z17 -> Y17 restores bit-exact stock
        for step in ("Z17", "Y17"):
            bad, nw, txt = _run_so_in_unicorn(a7r5_run.S3 / a7r5_run.WRITE_STEPS[step][0], mem, allowed)
            self.assertIsNone(bad, bad)
            self.assertIn("DONE: every site holds the target bytes (put back)", txt)
        for a, old, _ in c_words + m_words:
            self.assertEqual(mem.read(a, 4), old)

        # Guard mismatch refused + lost write rollback on Y16
        g0 = m_guards[0][0]
        orig_b = mem.read(g0, 1)
        mem.write(g0, bytes([orig_b[0] ^ 0xFF]))
        bad, nw, txt = _run_so_in_unicorn(a7r5_run.S3 / a7r5_run.WRITE_STEPS["Z16"][0], mem, allowed)
        self.assertIsNone(bad)
        self.assertEqual(nw, 0)
        self.assertIn("nothing is written", txt)
        mem.write(g0, orig_b)

        bad, nw, txt = _run_so_in_unicorn(a7r5_run.S3 / a7r5_run.WRITE_STEPS["Y16"][0], mem, allowed, lose=10)
        self.assertIsNone(bad)
        self.assertIn("NOT DONE: a step failed; every site this run touched was put back", txt)
        for a, old, _ in c_words:
            self.assertEqual(mem.read(a, 4), old)


if __name__ == "__main__":
    unittest.main()
