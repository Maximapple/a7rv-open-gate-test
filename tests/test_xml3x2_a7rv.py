"""Offline unit + Unicorn emulation tests for xml3x2_a7r5_v1 (A7R V 4.00).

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
    UC_ARCH_ARM64,
    UC_HOOK_INTR,
    UC_MODE_ARM,
    UC_PROT_EXEC,
    UC_PROT_READ,
    UC_PROT_WRITE,
)
from unicorn import arm64_const as A64

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402
import ct1_common as c  # noqa: E402

DESIGN_PATH = ROOT / "windows/tools/modding/designs/xml3x2_a7r5_v1.json"
HEADER_PATH = CT6 / "helper/expected_mp_xml3x2_a7r5_v1.h"
BUILDER = ROOT / "windows/tools/modding/a7r5/build_xml3x2_a7r5.py"

AVCAM_PHYS = 0x401000000
LM_BASE = 0x7F82D15000


def _find_fw():
    lm_cands, av_cands = [], []
    if os.environ.get("A7RV_LIBMPR"):
        lm_cands.append(Path(os.environ["A7RV_LIBMPR"]))
    if os.environ.get("A7RV_AVCAM"):
        av_cands.append(Path(os.environ["A7RV_AVCAM"]))
    fw = Path.home() / ".paradev/a7rvfw/out/firmware.tar_unpacked/0700_part_image/dev"
    lm_cands.extend([
        fw / "nflasha15_unpacked/lib/libmpr.so",
        fw / "nflasha15/lib/libmpr.so",
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha15/lib/libmpr.so",
    ])
    av_cands.extend([
        fw / "nflasha3_unpacked/av-cam.bin",
        fw / "nflasha3/av-cam.bin",
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha3/av-cam.bin",
    ])
    return (
        next((p for p in lm_cands if p.is_file()), None),
        next((p for p in av_cands if p.is_file()), None),
    )


def _run_mp_so(so_path: Path, lm_mem: bytearray, av_mem: bytearray, fail_write_at=None):
    """Run level 19/20 libJit_a7r5_xml{19,20}.so in AArch64 Unicorn against simulated libmpr.so + av-cam.bin."""
    elf = so_path.read_bytes()
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    SOB, LM_MAP, AV_MAP, STACK, STOP = 0x10000000, LM_BASE, 0x20000000, 0x40000000, 0x50000000
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    mu.mem_map(SOB, 0x100000)
    mu.mem_map(LM_MAP, 0x300000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(AV_MAP, 0x100000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(STACK, 0x100000)
    mu.mem_map(STOP, 0x1000)
    for p in ph:
        if p[0] == 1:
            mu.mem_write(SOB + p[3], elf[p[2]:p[2] + p[5]])
    mu.mem_write(LM_MAP, bytes(lm_mem[:0x2E82A4]))
    # Protect .rodata of .so as UC_PROT_READ only
    ef = ELFFile(so_path.open("rb"))
    ro = ef.get_section_by_name(".rodata")
    if ro and ro["sh_size"] > 0:
        ro_lo = (ro["sh_addr"] + 0xFFF) & ~0xFFF
        ro_hi = (ro["sh_addr"] + ro["sh_size"]) & ~0xFFF
        if ro_hi > ro_lo:
            mu.mem_protect(SOB + ro_lo, ro_hi - ro_lo, UC_PROT_READ)

    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    dyn = next(p for p in ph if p[0] == 2)
    tags = {}
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        if t != 1:
            tags[t] = v
    for t, s in ((7, 8), (23, 2)):
        for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
            where, info, add = struct.unpack_from("<QQq", elf, o)
            assert (info & 0xFFFFFFFF) == 1027
            mu.mem_write(SOB + where, struct.pack("<Q", SOB + add))
    init = [struct.unpack("<Q", mu.mem_read(SOB + tags[25] + o, 8))[0] for o in range(0, tags[27], 8)]

    maps_bytes = (
        f"{LM_MAP:x}-{LM_MAP + 0x2E82A4:x} r-xp 00000000 00:00 0 /usr/lib/libmpr.so\n"
        f"{LM_MAP + 0x2F83A8:x}-{LM_MAP + 0x3703C8:x} rw-p 002e83a8 00:00 0 /usr/lib/libmpr.so\n"
    ).encode()
    state = {"out": bytearray(), "maps_pos": 0, "writes": [], "bad": None, "n_pwrite": 0}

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
            elif path == "/proc/self/maps":
                state["maps_pos"] = 0
                ret = 4
            elif path == "/proc/self/mem":
                ret = 5
            else:
                ret = -2
        elif nr == 57:
            ret = 0
        elif nr == 63:  # read
            fd, buf, n = x(0), x(1), x(2)
            if fd == 4:
                chunk = maps_bytes[state["maps_pos"]:state["maps_pos"] + n]
                uc.mem_write(buf, chunk)
                state["maps_pos"] += len(chunk)
                ret = len(chunk)
            else:
                ret = -9
        elif nr == 64:  # write
            if x(0) == 10:
                state["out"].extend(bytes(uc.mem_read(x(1), x(2))))
            ret = x(2)
        elif nr == 67:  # pread64
            fd, buf, count, offset = x(0), x(1), x(2), x(3)
            if fd == 3:
                av_off = offset - AVCAM_PHYS
                if 0 <= av_off and av_off + count <= len(av_mem):
                    uc.mem_write(buf, bytes(av_mem[av_off:av_off + count]))
                    ret = count
                else:
                    ret = -14
            else:
                ret = -9
        elif nr == 68:  # pwrite64
            fd, buf, count, offset = x(0), x(1), x(2), x(3)
            if fd == 5:
                state["n_pwrite"] += 1
                if fail_write_at == state["n_pwrite"]:
                    ret = -14
                else:
                    lm_off = offset - LM_MAP
                    assert 0 <= lm_off and lm_off + count <= len(lm_mem), f"oob pwrite {offset:#x}"
                    data = bytes(uc.mem_read(buf, count))
                    lm_mem[lm_off:lm_off + count] = data
                    uc.mem_write(offset, data)
                    state["writes"].append((lm_off, data))
                    ret = count
            else:
                ret = -9
        elif nr == 175:
            ret = 0
        elif nr == 222:  # mmap
            fd, offset, length = x(4), x(5), x(1)
            av_off = offset - AVCAM_PHYS
            if fd == 3 and 0 <= av_off and av_off + length <= len(av_mem):
                uc.mem_write(AV_MAP, bytes(av_mem[av_off:av_off + length]))
                ret = AV_MAP
            else:
                ret = -1
        elif nr == 215:
            ret = 0
        else:
            state["bad"] = f"unexpected syscall {nr}"
            uc.emu_stop()
            return
        uc.reg_write(A64.UC_ARM64_REG_X0, ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0x80000)
    for fn in init:
        mu.reg_write(A64.UC_ARM64_REG_X30, STOP)
        mu.emu_start(fn, STOP, count=2_000_000)
    return state["bad"], state["writes"], state["out"].decode("utf8", "replace")


class Xml3x2A7RVTests(unittest.TestCase):
    def test_pins_elf_and_disjoint_levels(self):
        for step in ("X19", "X20"):
            name, sha, _ = a7r5_run.WRITE_STEPS[step]
            p = a7r5_run.S3 / name
            self.assertTrue(p.is_file(), p)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
            ef = ELFFile(p.open("rb"))
            self.assertEqual(ef["e_machine"], "EM_AARCH64")
            dyn = ef.get_section_by_name(".dynamic")
            needed = [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"]
            self.assertEqual(needed, [])

        levels = a7r5_run.LEVELS
        wkeys = [k for k in levels if k in a7r5_run.WRITE_STEPS]
        self.assertEqual(len({levels[k] for k in wkeys}), len(wkeys))
        self.assertEqual((levels["X19"], levels["X20"]), (2319, 2320))

    def test_design_disjoint_from_ogfile_and_cli(self):
        d = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
        self.assertEqual(d["design"], "xml3x2_a7r5_v1")
        self.assertEqual(d["build"], "a7r5_400")
        self.assertTrue(HEADER_PATH.is_file() and BUILDER.is_file())
        hdr = HEADER_PATH.read_text(encoding="utf8")
        self.assertIn("#define MP_LM_ORDERED 1", hdr)

        # Ensure zero overlap with ogfile2560_hs_s_a7r5_v3 and ogfilesi2560_a7r5_v2 libmpr sites
        xml_offs = {int(p["file_off"], 16) for p in d["patches"]}
        for other in ("ogfile2560_hs_s_a7r5_v3.json", "ogfilesi2560_a7r5_v2.json"):
            od = json.loads((ROOT / "windows/tools/modding/designs" / other).read_text(encoding="utf8"))
            other_lm = {int(p["file_off"], 16) for p in od["patches"] if p["binary"] == "libmpr.so"}
            self.assertEqual(xml_offs & other_lm, set(), other)

        self.assertEqual(a7r5_apply.STEPS["xml3x2"], ("X19",))
        self.assertEqual(a7r5_apply.STEPS["xml3x2-putback"], ("X20",))
        for form in ("xml3x2", "xml3x2-putback"):
            for flag in ("--selftest", "--dry-run"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), form, flag],
                    capture_output=True, text=True, encoding="utf8", errors="replace",
                )
                self.assertEqual(r.returncode, 0, (form, flag, r.stdout[-400:], r.stderr[-400:]))
        for name in ("xml3x2_apply", "xml3x2_putback"):
            self.assertTrue((ROOT / "linux" / f"{name}.sh").is_file())
            self.assertTrue((ROOT / "macos" / f"{name}.command").is_file())
            self.assertTrue((ROOT / "windows" / f"{name}.cmd").is_file())
        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        self.assertIn(("xml3x2",), [tuple(a["args"]) for a in ko["actions"]])
        self.assertIn(("xml3x2-putback",), [tuple(a["args"]) for a in ko["actions"]])

    def test_aarch64_elf_emulation_ordered_apply_putback_rollback(self):
        lm_p, av_p = _find_fw()
        if lm_p is None or av_p is None:
            self.skipTest("A7R V libmpr.so / av-cam.bin not available")
        lm_orig = lm_p.read_bytes()
        av_orig = av_p.read_bytes()

        lm = bytearray(lm_orig)
        av = bytearray(av_orig)
        x19 = a7r5_run.S3 / a7r5_run.WRITE_STEPS["X19"][0]
        x20 = a7r5_run.S3 / a7r5_run.WRITE_STEPS["X20"][0]

        bad, writes, txt = _run_mp_so(x19, lm, av)
        self.assertIsNone(bad, bad)
        self.assertIn("DONE: every site holds the target bytes (apply)", txt)
        self.assertEqual(bytes(av), av_orig)
        # Verify exact apply order: cave chunks FIRST, 0x2225f4 SECOND, 0x252e40 LAST
        write_offs = [w[0] for w in writes]
        self.assertEqual(write_offs[-2:], [0x2225F4, 0x252E40])
        self.assertTrue(all(0x69FB8 <= o < 0x6A00C for o in write_offs[:-2]))

        # Idempotent apply
        bad2, writes2, txt2 = _run_mp_so(x19, lm, av)
        self.assertIsNone(bad2)
        self.assertIn("NOTHING TO DO", txt2)
        self.assertEqual(writes2, [])

        # Ordered putback: 0x252e40 FIRST, 0x2225f4 SECOND, cave chunks LAST
        bad3, writes3, txt3 = _run_mp_so(x20, lm, av)
        self.assertIsNone(bad3, bad3)
        self.assertIn("DONE: every site holds the target bytes (put back)", txt3)
        self.assertEqual([w[0] for w in writes3[:2]], [0x252E40, 0x2225F4])
        self.assertEqual(bytes(lm), lm_orig)

        # Rollback on mid-apply pwrite64 failure
        lm_fail = bytearray(lm_orig)
        bad4, _, txt4 = _run_mp_so(x19, lm_fail, av, fail_write_at=5)
        self.assertIsNone(bad4)
        self.assertIn("NOT DONE: a step failed; every site this run touched was put back", txt4)
        self.assertEqual(bytes(lm_fail), lm_orig)

        # Guard mismatch refused
        lm_bad = bytearray(lm_orig)
        lm_bad[0x252E40 - 1] ^= 0xFF
        bad5, writes5, txt5 = _run_mp_so(x19, lm_bad, av)
        self.assertIsNone(bad5)
        self.assertEqual(writes5, [])
        self.assertIn("nothing is written", txt5)

    def test_libmpr_functional_nrt_hook_and_avc_level(self):
        lm_p, _ = _find_fw()
        if lm_p is None:
            self.skipTest("A7R V libmpr.so not available")
        lm = bytearray(lm_p.read_bytes())
        d = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
        for p in d["patches"]:
            off = int(p["file_off"], 16)
            lm[off:off + len(bytes.fromhex(p["new"]))] = bytes.fromhex(p["new"])

        ef = ELFFile(lm_p.open("rb"))
        ro = ef.get_section_by_name(".rodata")
        ro_lo = (ro["sh_addr"] + 0xFFF) & ~0xFFF
        ro_hi = (ro["sh_addr"] + ro["sh_size"]) & ~0xFFF

        IMG, OBJ, FRAME, STACK, STOP = 0x10000000, 0x20000000, 0x20010000, 0x20080000, 0x30000000
        mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        mu.reg_write(A64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
        mu.mem_map(IMG, 0x400000)
        loads = [s for s in ef.iter_segments() if s["p_type"] == "PT_LOAD"]
        for s in loads:
            mu.mem_write(IMG + s["p_vaddr"], bytes(lm[s["p_offset"]:s["p_offset"] + s["p_filesz"]]))
        # Enforce RX on code, UC_PROT_READ ONLY on .rodata, RW on PT_LOAD[1]
        mu.mem_protect(IMG, ro_lo, UC_PROT_READ | UC_PROT_EXEC)
        mu.mem_protect(IMG + ro_lo, ro_hi - ro_lo, UC_PROT_READ)
        rw_lo = loads[1]["p_vaddr"] & ~0xFFF
        mu.mem_protect(IMG + rw_lo, 0x400000 - rw_lo, UC_PROT_READ | UC_PROT_WRITE)

        mu.mem_map(OBJ, 0x20000, UC_PROT_READ | UC_PROT_WRITE)
        mu.mem_map(STOP, 0x1000, UC_PROT_READ | UC_PROT_EXEC)

        # 1. Test NrtMetaWrapper::Init hook (0x252e40..0x252e58)
        def run_nrt(req_w, req_h, comb_w, comb_h):
            # comb_row0 is at 0x2d165c inside PT_LOAD[0] (in-process patched memory / rodata test page)
            mu.mem_protect(IMG + 0x2D1000, 0x1000, UC_PROT_READ | UC_PROT_WRITE)
            mu.mem_write(IMG + 0x2D165C, struct.pack("<HH", comb_w, comb_h))
            mu.mem_protect(IMG + 0x2D1000, 0x1000, UC_PROT_READ)

            mu.mem_write(OBJ, b"\x00" * 0x100)
            mu.mem_write(FRAME, b"\x00" * 0x100)
            mu.mem_write(OBJ + 0x5C, struct.pack("<HH", req_w, req_h))
            mu.mem_write(FRAME + 0x70, struct.pack("<II", req_w, 0))
            mu.reg_write(A64.UC_ARM64_REG_X20, OBJ)
            mu.reg_write(A64.UC_ARM64_REG_X29, FRAME)
            mu.reg_write(A64.UC_ARM64_REG_SP, STACK)
            mu.emu_start(IMG + 0x252E40, IMG + 0x252E58, count=100)
            w_out, h_out = struct.unpack("<II", bytes(mu.mem_read(FRAME + 0x70, 8)))
            asp = mu.mem_read(FRAME + 0x78, 1)[0]
            return w_out, h_out, asp

        self.assertEqual(run_nrt(3840, 2160, 3840, 2160), (3840, 2160, 1))
        self.assertEqual(run_nrt(3840, 2160, 3840, 2560), (3840, 2560, 0))
        self.assertEqual(run_nrt(1920, 1080, 3840, 2560), (1920, 1080, 1))
        self.assertEqual(run_nrt(1280, 720, 3840, 2560), (1280, 720, 1))
        self.assertEqual(run_nrt(4096, 2160, 3840, 2560), (4096, 2160, 1))
        self.assertEqual(run_nrt(7680, 4320, 3840, 2560), (7680, 4320, 1))

        # 2. Test Long-GOP AVC level function (0x2225b8)
        def run_avc_lvl(h, bit_depth, bps, fps_val=50000):
            cfg = OBJ + 0x400
            mu.mem_write(cfg, b"\x00" * 0x40)
            mu.mem_write(cfg + 0x0C, struct.pack("<I", 0x61766331))  # 'avc1'
            mu.mem_write(cfg + 0x10, struct.pack("<I", fps_val))     # timescale/rate (25000/40000/50000)
            mu.mem_write(cfg + 0x20, struct.pack("<I", bps))
            mu.mem_write(cfg + 0x28, struct.pack("<H", h))
            mu.mem_write(cfg + 0x34, struct.pack("<I", bit_depth))   # 0=8-bit, 1=10-bit
            mu.reg_write(A64.UC_ARM64_REG_X1, cfg)
            mu.reg_write(A64.UC_ARM64_REG_SP, STACK)
            mu.reg_write(A64.UC_ARM64_REG_LR, STOP)
            mu.emu_start(IMG + 0x2225B8, STOP, count=200)
            return mu.reg_read(A64.UC_ARM64_REG_W0)

        self.assertEqual(run_avc_lvl(2560, 0, 50_000_000), 0x33)  # 8-bit 50M -> Level 5.1 (51)
        self.assertEqual(run_avc_lvl(2560, 0, 100_000_000), 0x33) # 8-bit 100M -> Level 5.1 (51)
        self.assertEqual(run_avc_lvl(2160, 0, 100_000_000), 0x33) # stock 2160 -> Level 5.1 (51)
        self.assertEqual(run_avc_lvl(1080, 0, 50_000_000, 50000), 0x29)  # stock 1080p50 -> Level 4.1 (41)
        self.assertEqual(run_avc_lvl(1080, 0, 50_000_000, 24000), 0x28)  # stock 1080p24 -> Level 4.0 (40)


if __name__ == "__main__":
    unittest.main()
