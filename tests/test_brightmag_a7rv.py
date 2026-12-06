"""Offline Unicorn and lifecycle tests for brightmag_a7r5_v1 (ILCE-7RM5 A7R V 4.00)."""
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
sys.path.insert(0, str(CT6.parent / "CT1_usb_first_contact"))
import a7r5_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import ct6_level1_run  # noqa: E402
import a7r5_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/brightmag_a7r5_v1.json"
HEADER = CT6 / "helper/expected_pb_brightmag_a7r5_v1.h"

GETTER_VA = 0x18005C4
CALLER_VA = 0x1B62414
MAGNIFY_FN = 0x1B617C8
BRIGHT_CHK_FN = 0x18EF2B8
RET_EXIT = 0x1B623C4
BLOCKED_FN = 0x2E7D208
MODEL_IDX_ADDR = 0x598E7A8
EXCLUSION_VA = 0x37273A0

GETTER_BYTES = bytes.fromhex("600c02d001a887b920f900f000600e91007861b8c0035fd6")
CALLER_BYTES = bytes.fromhex(
    "e00313aa86812794e00313aa21022b94e00313aa868127946678f29780000035e00314aae4fcff97"
    "e2ffff17e00315aa9d33f6971f1c007240ffff54e00313aa6d6b4c94"
)


def _emulate_caller_aarch64(table_word: int, bright_active: int) -> dict:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import (
        UC_ARM64_REG_PC,
        UC_ARM64_REG_SP,
        UC_ARM64_REG_W0,
        UC_ARM64_REG_X19,
        UC_ARM64_REG_X20,
        UC_ARM64_REG_X21,
        UC_ARM64_REG_X30,
    )

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in (
        (0x1800000, 0x1000),
        (0x18EF000, 0x1000),
        (0x1B61000, 0x2000),
        (0x2542000, 0x1000),
        (0x2622000, 0x1000),
        (0x2E7D000, 0x1000),
        (0x3727000, 0x1000),
        (0x598E000, 0x1000),
        (0x7000000, 0x10000),
    ):
        mu.mem_map(base, size)

    mu.mem_write(GETTER_VA, GETTER_BYTES)
    mu.mem_write(CALLER_VA, CALLER_BYTES)
    ret_insn = b"\xc0\x03\x5f\xd6"
    for addr in (0x2542A30, 0x2542A40, 0x2622CA4, BRIGHT_CHK_FN, MAGNIFY_FN, RET_EXIT, BLOCKED_FN):
        mu.mem_write(addr, ret_insn)

    mu.mem_write(MODEL_IDX_ADDR, struct.pack("<I", 2))
    mu.mem_write(EXCLUSION_VA, struct.pack("<I", table_word))

    seen = []

    def on_code(uc, addr, _size, _ud):
        if addr == BRIGHT_CHK_FN:
            seen.append("bright_chk")
            uc.reg_write(UC_ARM64_REG_W0, bright_active)
        elif addr == MAGNIFY_FN:
            seen.append("magnify")
        elif addr in (RET_EXIT, BLOCKED_FN):
            seen.append("done_ok" if addr == RET_EXIT else "done_blocked")
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM64_REG_SP, 0x700E000)
    mu.reg_write(UC_ARM64_REG_X19, 0x7003000)
    mu.reg_write(UC_ARM64_REG_X20, 0x1111)
    mu.reg_write(UC_ARM64_REG_X21, 0x2222)
    mu.reg_write(UC_ARM64_REG_X30, RET_EXIT)
    mu.emu_start(CALLER_VA, CALLER_VA + len(CALLER_BYTES) + 4, count=64)
    return {"seen": seen, "pc": mu.reg_read(UC_ARM64_REG_PC)}


def _emulate_pb_elf(so_path: Path, appfw_mem: bytearray, dirty_guard: bool = False) -> str:
    """Run libJit_a7r5_F36/F37/F38 constructor in AArch64 Unicorn with /proc/self/maps and /proc/self/mem."""
    from elftools.elf.elffile import ELFFile
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
    from unicorn.arm64_const import (
        UC_ARM64_REG_X0,
        UC_ARM64_REG_X1,
        UC_ARM64_REG_X2,
        UC_ARM64_REG_X3,
        UC_ARM64_REG_X8,
        UC_ARM64_REG_X30,
        UC_ARM64_REG_SP,
    )

    AP_BASE = 0x10000000
    AP_END = 0x15020000
    ELF_BASE = 0x20000000

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(ELF_BASE, 0x40000)
    mu.mem_map(0x21000000, 0x10000)

    init_arr_sec = None
    with open(so_path, "rb") as f:
        elf = ELFFile(f)
        for seg in elf.iter_segments():
            if seg["p_type"] == "PT_LOAD":
                mu.mem_write(ELF_BASE + seg["p_vaddr"], seg.data())
        for sec in elf.iter_sections():
            if sec["sh_type"] == "SHT_RELA":
                for rel in sec.iter_relocations():
                    if rel["r_info_type"] == 1027:
                        mu.mem_write(ELF_BASE + rel["r_offset"], struct.pack("<Q", ELF_BASE + rel["r_addend"]))
        sec = elf.get_section_by_name(".init_array")
        if sec is not None:
            init_arr_sec = (sec["sh_addr"], sec["sh_size"])

    init_arr = []
    if init_arr_sec is not None:
        raw_ia = bytes(mu.mem_read(ELF_BASE + init_arr_sec[0], init_arr_sec[1]))
        for off in range(0, len(raw_ia), 8):
            val = struct.unpack_from("<Q", raw_ia, off)[0]
            if val:
                init_arr.append(val)

    maps_bytes = f"{AP_BASE:x}-{AP_END:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n".encode("ascii")
    guard_mem = bytearray(appfw_mem)
    if dirty_guard:
        guard_mem[0x18005C4] ^= 0xFF

    fds = {}
    next_fd = [10]
    result_buf = bytearray()

    def on_intr(uc, _intno, _ud):
        nr = uc.reg_read(UC_ARM64_REG_X8)
        x0 = uc.reg_read(UC_ARM64_REG_X0)
        x1 = uc.reg_read(UC_ARM64_REG_X1)
        x2 = uc.reg_read(UC_ARM64_REG_X2)
        x3 = uc.reg_read(UC_ARM64_REG_X3)

        def read_cstr(addr):
            out = bytearray()
            while True:
                b = bytes(uc.mem_read(addr + len(out), 1))[0]
                if b == 0 or len(out) > 256:
                    break
                out.append(b)
            return out.decode("ascii", "replace")

        if nr == 56:  # openat
            p = read_cstr(x1)
            fd = next_fd[0]
            next_fd[0] += 1
            if p.endswith("/proc/self/maps"):
                fds[fd] = ("maps", 0)
            elif p.endswith("/proc/self/mem"):
                fds[fd] = ("mem", 0)
            elif "readcheck_result.txt" in p:
                fds[fd] = ("out", 0)
            else:
                fd = -2
            uc.reg_write(UC_ARM64_REG_X0, fd & 0xFFFFFFFFFFFFFFFF)
        elif nr == 63:  # read
            kind, pos = fds.get(x0, ("none", 0))
            if kind == "maps":
                chunk = maps_bytes[pos:pos + x2]
                uc.mem_write(x1, chunk)
                fds[x0] = ("maps", pos + len(chunk))
                uc.reg_write(UC_ARM64_REG_X0, len(chunk))
            else:
                uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write
            kind, _ = fds.get(x0, ("none", 0))
            if kind == "out":
                result_buf.extend(bytes(uc.mem_read(x1, x2)))
            uc.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 67:  # pread64
            off = x3 - AP_BASE
            if 0 <= off and off + x2 <= len(guard_mem):
                uc.mem_write(x1, bytes(guard_mem[off:off + x2]))
                uc.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 68:  # pwrite64
            off = x3 - AP_BASE
            if 0 <= off and off + x2 <= len(guard_mem):
                guard_mem[off:off + x2] = bytes(uc.mem_read(x1, x2))
                uc.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 57:  # close
            fds.pop(x0, None)
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 175:  # geteuid
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 93:  # exit
            uc.emu_stop()
        else:
            uc.reg_write(UC_ARM64_REG_X0, (-38) & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(UC_ARM64_REG_SP, 0x2100E000)
    sentinel = ELF_BASE + 0x3F000
    mu.mem_write(sentinel, b"\xd5\x03\x20\x1f")
    for fn in init_arr:
        mu.reg_write(UC_ARM64_REG_X0, 0)
        mu.reg_write(UC_ARM64_REG_X30, sentinel)
        mu.emu_start(fn, sentinel, count=500000)
    appfw_mem[:] = guard_mem
    return result_buf.decode("utf8", "replace")


class BrightMagA7RVTests(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        for step in ("F36", "F37", "F38"):
            name, sha, _ = a7r5_run.WRITE_STEPS[step]
            p = a7r5_run.S3 / name
            self.assertTrue(p.is_file(), name)
            self.assertLess(p.stat().st_size, ct6_level1_run.LIB_MAX)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
            self.assertEqual(a7r5_run.DESIGN_BUILD[step], design["build_id"])
        self.assertEqual(ct6_level1_run.DESIGN_BUILD["brightmag_a7r5_v1"], design["build_id"])
        self.assertEqual(a7r5_run.LEVELS["F36"], 4036)
        self.assertEqual(a7r5_run.LEVELS["F37"], 4037)
        self.assertEqual(a7r5_run.LEVELS["F38"], 4038)
        self.assertEqual(len(a7r5_run.LEVELS), len(set(a7r5_run.LEVELS.values())))
        self.assertIn("F36", a7r5_run.READ_ONLY_STEPS)

    def test_design_and_header_consistency(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertFalse(design["persistent_writes"])
        text = HEADER.read_text(encoding="utf8")
        self.assertIn('#define PB_DESIGN "brightmag_a7r5_v1"', text)
        self.assertIn('#define PB_LIB "appFw.so"', text)
        self.assertIn(f'#define PB_BUILD "{design["build_id"]}"', text)
        self.assertIn("0x37273a0", text)

        appfw = os.environ.get("A7RV_APPFW")
        if appfw and Path(appfw).is_file():
            raw = Path(appfw).read_bytes()
            self.assertEqual(c.sha256(raw), design["artifact_sha256"]["appFw.so"])
            for g in design["guards"]:
                off = int(g["file_off"], 16)
                self.assertEqual(raw[off:off + g["length"]], bytes.fromhex(g["bytes"]), g["note"])
            for p in design["patches"]:
                off = int(p["file_off"], 16)
                self.assertEqual(raw[off:off + p["length"]], bytes.fromhex(p["old"]), p["id"])

    def test_plan_launchers_and_kit_options(self):
        self.assertEqual(a7r5_apply.STEPS["brightmag-check"], ("F36",))
        self.assertEqual(a7r5_apply.STEPS["brightmag"], ("F37",))
        self.assertEqual(a7r5_apply.STEPS["brightmag-putback"], ("F38",))
        for rel in (
            "linux/brightmag_apply.sh",
            "linux/brightmag_putback.sh",
            "macos/brightmag_apply.command",
            "macos/brightmag_putback.command",
            "windows/brightmag_apply.cmd",
            "windows/brightmag_putback.cmd",
        ):
            self.assertTrue((ROOT / rel).is_file(), rel)
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("brightmag",), args)
        self.assertIn(("brightmag-putback",), args)
        self.assertIn(("brightmag-check",), args)
        self.assertIn(("--bright-mag",), [tuple(b["args"]) for b in d["boxes"]])
        self.assertIn("--bright-mag", d["extra"])

    def test_unicorn_caller_decision_flow(self):
        res_stock_bm_on = _emulate_caller_aarch64(table_word=1, bright_active=1)
        self.assertEqual(res_stock_bm_on["seen"], ["bright_chk", "done_blocked"])
        res_stock_bm_off = _emulate_caller_aarch64(table_word=1, bright_active=0)
        self.assertEqual(res_stock_bm_off["seen"], ["bright_chk", "magnify", "done_ok"])

        res_patched = _emulate_caller_aarch64(table_word=0, bright_active=1)
        self.assertEqual(res_patched["seen"], ["magnify", "done_ok"])

    def test_unicorn_elf_lifecycle_and_guard_refusal(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        appfw_mem = bytearray(0x3800000)
        for g in design["guards"]:
            off = int(g["file_off"], 16)
            appfw_mem[off:off + g["length"]] = bytes.fromhex(g["bytes"])
        for p in design["patches"]:
            off = int(p["file_off"], 16)
            appfw_mem[off:off + p["length"]] = bytes.fromhex(p["old"])
        stock_snap = bytes(appfw_mem)

        out36 = _emulate_pb_elf(a7r5_run.S3 / "libJit_a7r5_F36.so", appfw_mem)
        self.assertIn("readcheck 1 level 36", out36)
        self.assertIn(f"build {design['build_id']}", out36)
        self.assertIn("== level 36 verdict: READY", out36)
        self.assertEqual(bytes(appfw_mem), stock_snap)

        dirty = bytearray(stock_snap)
        out37_bad = _emulate_pb_elf(a7r5_run.S3 / "libJit_a7r5_F37.so", dirty, dirty_guard=True)
        self.assertIn("!! refused:", out37_bad)
        self.assertNotIn("DONE:", out37_bad)
        self.assertEqual(dirty[EXCLUSION_VA:EXCLUSION_VA + 4], bytes.fromhex("01000000"))

        out37 = _emulate_pb_elf(a7r5_run.S3 / "libJit_a7r5_F37.so", appfw_mem)
        self.assertIn("DONE: every site holds the target bytes (apply)", out37)
        self.assertEqual(appfw_mem[EXCLUSION_VA:EXCLUSION_VA + 4], bytes.fromhex("00000000"))

        out36_app = _emulate_pb_elf(a7r5_run.S3 / "libJit_a7r5_F36.so", appfw_mem)
        self.assertIn("== level 36 verdict: APPLIED", out36_app)

        out38 = _emulate_pb_elf(a7r5_run.S3 / "libJit_a7r5_F38.so", appfw_mem)
        self.assertIn("DONE: every site holds the target bytes (put back)", out38)
        self.assertEqual(bytes(appfw_mem), stock_snap)

    def test_a7r5_apply_dry_run_and_selftest(self):
        for cmd_args in (
            ["brightmag-check", "--dry-run"],
            ["brightmag", "--dry-run"],
            ["brightmag-putback", "--dry-run"],
            ["brightmag-check", "--selftest"],
            ["brightmag", "--selftest"],
            ["brightmag-putback", "--selftest"],
            ["--brightmag-only", "--selftest"],
            ["--brightmag-putback", "--selftest"],
            ["apply", "--bright-mag", "--selftest"],
            ["putback", "--bright-mag", "--selftest"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *cmd_args],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r.returncode, 0, f"{cmd_args} failed:\n{r.stdout}\n{r.stderr}")


if __name__ == "__main__":
    unittest.main()
