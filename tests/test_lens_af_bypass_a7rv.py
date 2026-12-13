# SPDX-License-Identifier: GPL-3.0-only
"""Tests for lens_af_bypass_a7r5_v1 (Erlla Method 05 non-Sony lens AF filter bypass on A7R V 4.00, LA16/LA17).

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Covers:
  - Design JSON sync, header consistency, ELF size <= 65520 B, DT_NEEDED=[libsencore.so], leak scan.
  - CLI/runner/launcher/kit_options wiring + --selftest / --dry-run.
  - AArch64 Unicorn DMA helper emulation via _emu_a7rv.WordRun: apply, idempotence, putback, refusals, rollback.
  - ARM32 Thumb-2 Unicorn execution of real cpapp-b.bin Erlla Method 05 path
    (0x3f4d84 info7 -> stubbed 0xa62efe lookup -> 0xa6bca0 setter -> 0xa6bce2 getter -> 0xa6bcee filter).
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_A7RV = CT6 / "helper_a7r5"
DESIGN = ROOT / "windows/tools/modding/designs/lens_af_bypass_a7r5_v1.json"
HEADER = CT6 / "helper/expected_words_lens_af_bypass_a7r5_v1.h"
CP_BASE = 0x108000
CPAPP_SHA = "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8"

sys.path.insert(0, str(CT6))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _emu_a7rv as E  # noqa: E402
import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402


def _find_cpapp() -> Path:
    cands = []
    if os.environ.get("A7RV_CPAPP"):
        cands.append(Path(os.environ["A7RV_CPAPP"]))
    if os.environ.get("A7RV_CPAPP_B"):
        cands.append(Path(os.environ["A7RV_CPAPP_B"]))
    if os.environ.get("A7RV_FW"):
        fw = Path(os.environ["A7RV_FW"])
        cands.extend([fw / "nflasha8_unpacked/cpapp-b.bin", fw / "nflasha8/cpapp-b.bin", fw / "cpapp-b.bin"])
    cands.extend([
        ROOT / "work/extracted/a7r5_400/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin",
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin",
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha8/cpapp-b.bin",
    ])
    for p in cands:
        if p.is_file():
            return p
    raise AssertionError("Set A7RV_FW or A7RV_CPAPP to A7R V 4.00 firmware cpapp-b.bin")


def _thumb_run_erlla_info7(ram: bytearray, lens_id: int, cap_in: bytes) -> tuple[int, int, bytes]:
    """Run real cpapp-b.bin 0x3f4d84 (info7) up to 0x3f4dbe with stubbed table lookup 0xa62efe."""
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
    from unicorn import arm_const as A32

    assert len(cap_in) == 0x28
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    img_base, img_size = 0x100000, 0x1920000  # covers 0x108000..0x1a20000 (0x119e340 & 0x19ce5b1)
    lens_buf = 0x2000000
    stack_base = 0x3000000
    stop = 0x3F4DBE
    mu.mem_map(img_base, img_size)
    mu.mem_write(CP_BASE, bytes(ram))
    mu.mem_map(lens_buf, 0x1000)
    mu.mem_map(stack_base, 0x4000)

    buf_data = bytearray(cap_in)
    buf_data[0x0A] = lens_id & 0xFF
    buf_data[0x0B] = (lens_id >> 8) & 0xFF
    mu.mem_write(lens_buf, bytes(buf_data))

    # Zero [0x119e340 + 0x17] so setter 0xa6bca0 classifies by (lens_id >> 14) > 2
    mu.mem_write(0x119E357, b"\x00")
    mu.mem_write(0x19CE5B1, b"\x00")

    # Stub 0xa62efe with bx lr + hook to write sp[0]=1 (found), sp[4]=lens_buf
    mu.mem_write(0xA62EFE, b"\x70\x47")

    def hook_lookup(uc, addr, _sz, _):
        sp = uc.reg_read(A32.UC_ARM_REG_SP)
        uc.mem_write(sp, struct.pack("<II", 1, lens_buf))
        uc.reg_write(A32.UC_ARM_REG_R0, 1)

    mu.hook_add(UC_HOOK_CODE, hook_lookup, None, 0xA62EFE, 0xA62EFF)
    mu.reg_write(A32.UC_ARM_REG_SP, stack_base + 0x200)
    mu.reg_write(A32.UC_ARM_REG_R0, 0)
    mu.reg_write(A32.UC_ARM_REG_LR, stop | 1)
    mu.emu_start(0x3F4D84 | 1, stop, count=500)

    r0_getter = mu.reg_read(A32.UC_ARM_REG_R0)
    flag = mu.mem_read(0x19CE5B1, 1)[0]
    cap_out = bytes(mu.mem_read(lens_buf, 0x28))
    return r0_getter, flag, cap_out


class LensAfBypassA7rvTests(unittest.TestCase):
    def test_design_header_and_elf_pins(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertEqual(design["design"], "lens_af_bypass_a7r5_v1")
        self.assertEqual(design["build"], "a7r5_400")
        self.assertIn("OFFLINE-EMULATED ONLY", design["status"])
        self.assertFalse(design["persistent_writes"])
        self.assertEqual(design["cave_bytes"], 0)
        self.assertEqual(design["apply_order"], ["0xa6bce2"])

        hdr = HEADER.read_text(encoding="utf8")
        self.assertIn('#define WORDS_DESIGN "lens_af_bypass_a7r5_v1"', hdr)
        self.assertIn("OFFLINE-EMULATED ONLY", hdr)
        words, guards = E.parse_words(HEADER)
        self.assertEqual(len(words), 1)
        self.assertEqual(len(guards), 2)

        for step in ("LA16", "LA17"):
            name, sha, what = a7r5_run.WRITE_STEPS[step]
            self.assertIn("OFFLINE-EMULATED ONLY", what)
            self.assertEqual(a7r5_run.PINS[step], (name, sha))
            p = HELPER_A7RV / name
            blob = p.read_bytes()
            self.assertLessEqual(len(blob), 65520)
            self.assertEqual(hashlib.sha256(blob).hexdigest(), sha)
            with p.open("rb") as f:
                ef = ELFFile(f)
                dyn = ef.get_section_by_name(".dynamic")
                needed = [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"]
                self.assertEqual(needed, ["libsencore.so"])
            for marker in (b"/" b"Users" b"/", b"." b"paradev", b"camera_" b"private", b"D08D601F" b"53D9", b"/" b"tmp" b"/"):
                self.assertNotIn(marker, blob)

    def test_cli_launchers_kit_options_and_selftest(self):
        ui = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        self.assertIn("--lens-af-bypass", ui["extra"])
        act_args = [tuple(a["args"]) for a in ui["actions"]]
        self.assertIn(("--lens-af-bypass-only",), act_args)
        self.assertIn(("--lens-af-bypass-putback",), act_args)
        for rel in (
            "macos/lens_af_bypass_apply.command",
            "macos/lens_af_bypass_putback.command",
            "windows/lens_af_bypass_apply.cmd",
            "windows/lens_af_bypass_putback.cmd",
            "linux/lens_af_bypass_apply.sh",
            "linux/lens_af_bypass_putback.sh",
        ):
            self.assertTrue((ROOT / rel).is_file(), rel)

        self.assertEqual(a7r5_apply.STEPS["lens-af"], ("LA16",))
        self.assertEqual(a7r5_apply.STEPS["lens-af-putback"], ("LA17",))
        for cmd in (
            ["--lens-af-bypass-only", "--selftest"],
            ["--lens-af-bypass-putback", "--selftest"],
            ["--lens-af-bypass-only", "--dry-run"],
            ["apply", "--full-window", "--dsq", "--lens-af-bypass", "--selftest"],
            ["putback", "--full-window", "--dsq", "--lens-af-bypass", "--selftest"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *cmd],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(r.returncode, 0, f"{cmd}: {r.stderr}\n{r.stdout}")

    def test_unicorn_dma_lifecycle_refusals_and_erlla_method05(self):
        cp_path = _find_cpapp()
        cp_bytes = cp_path.read_bytes()
        self.assertEqual(hashlib.sha256(cp_bytes).hexdigest(), CPAPP_SHA)

        design = json.loads(DESIGN.read_text(encoding="utf8"))
        words, _ = E.parse_words(HEADER)
        lib16 = (HELPER_A7RV / a7r5_run.WRITE_STEPS["LA16"][0]).read_bytes()
        lib17 = (HELPER_A7RV / a7r5_run.WRITE_STEPS["LA17"][0]).read_bytes()

        ram = bytearray(cp_bytes)
        r1, _, o1 = E.run_words(lib16, ram, words)
        self.assertEqual(r1.violations, [])
        self.assertEqual(o1, "DONE")
        self.assertEqual(r1.writes, 1)
        off = 0xA6BCE2 - CP_BASE
        self.assertEqual(bytes(ram[off:off + 4]).hex(), "00207047")

        # Idempotent re-apply
        r1b, _, o1b = E.run_words(lib16, ram, words)
        self.assertEqual(o1b, "NOTHING TO DO")
        self.assertEqual(r1b.writes, 0)

        # Putback restores exact stock cpapp-b.bin
        r2, _, o2 = E.run_words(lib17, ram, words)
        self.assertEqual(r2.violations, [])
        self.assertEqual(o2, "DONE")
        self.assertEqual(bytes(ram), cp_bytes)

        # Tampered guard and tampered site refusals
        bad_guard = bytearray(cp_bytes)
        bad_guard[int(design["guards"][0]["ram_address"], 16) - CP_BASE] ^= 0xFF
        r_bg, t_bg, o_bg = E.run_words(lib16, bad_guard, words)
        self.assertEqual(r_bg.writes, 0)
        self.assertIn("not as expected; nothing is written", t_bg)
        self.assertEqual(o_bg, "NOTHING WRITTEN")

        bad_site = bytearray(cp_bytes)
        bad_site[off] ^= 0xFF
        r_bs, t_bs, o_bs = E.run_words(lib16, bad_site, words)
        self.assertEqual(r_bs.writes, 0)
        self.assertIn("holds neither", t_bs)
        self.assertEqual(o_bs, "NOTHING WRITTEN")

        # Lost write rollback
        rb = bytearray(cp_bytes)
        r_rb, _, o_rb = E.run_words(lib16, rb, words, lose_write=1)
        self.assertEqual(o_rb, "NOT DONE (everything put back)")
        self.assertEqual(bytes(rb), cp_bytes)

        # Real Thumb-2 Erlla Method 05 path
        cap_in = bytearray(0x28)
        cap_in[1] = 0xFF
        cap_in[2] = 0x03  # u16 0x03ff at +1..+2

        # Stock: Sony lens (0x4000, id>>14 == 1) leaves capabilities intact
        _, flag_sony, cap_sony = _thumb_run_erlla_info7(bytearray(cp_bytes), 0x4000, bytes(cap_in))
        self.assertEqual(flag_sony, 0)
        self.assertEqual(struct.unpack_from("<H", cap_sony, 1)[0], 0x03FF)

        # Stock: non-Sony lens (0xc000, id>>14 == 3) sets flag=1 and masks 0x03ff -> 0x03f3
        _, flag_third, cap_third = _thumb_run_erlla_info7(bytearray(cp_bytes), 0xC000, bytes(cap_in))
        self.assertEqual(flag_third, 1)
        self.assertEqual(struct.unpack_from("<H", cap_third, 1)[0], 0x03F3)

        # Patched via LA16: non-Sony lens keeps full 0x03ff capabilities
        patched = bytearray(cp_bytes)
        E.run_words(lib16, patched, words)
        _, flag_p, cap_p = _thumb_run_erlla_info7(patched, 0xC000, bytes(cap_in))
        self.assertEqual(flag_p, 1)
        self.assertEqual(struct.unpack_from("<H", cap_p, 1)[0], 0x03FF)

        # Restored via LA17: filtering resumes
        E.run_words(lib17, patched, words)
        _, flag_r, cap_r = _thumb_run_erlla_info7(patched, 0xC000, bytes(cap_in))
        self.assertEqual(flag_r, 1)
        self.assertEqual(struct.unpack_from("<H", cap_r, 1)[0], 0x03F3)


if __name__ == "__main__":
    unittest.main()
