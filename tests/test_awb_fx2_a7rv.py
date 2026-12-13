# SPDX-License-Identifier: GPL-3.0-only
"""Tests for awb_fx2_a7r5_v1 (FX2 AWB Priority tuning on Sony A7R V 4.00, AW16/AW17).

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Covers:
  - Design JSON sync, header consistency, ELF size <= 65520 B, DT_NEEDED=[libsencore.so], leak scan.
  - CLI/runner/launcher/kit_options wiring + --selftest / --dry-run.
  - AArch64 Unicorn DMA helper emulation via _emu_a7rv.WordRun: apply order, idempotence,
    reverse putback byte-for-byte, tampered guard/site refusals, rollback on lost write.
  - ARM32 Thumb-2 Unicorn execution of real A7R V 4.00 cpapp-b.bin consumer 0x24ade8..0x24ae12
    (Standard 0, Ambience -1, White +97) plus intermediate write safety after 0x24adfc only.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_A7RV = CT6 / "helper_a7r5"
DESIGN = ROOT / "windows/tools/modding/designs/awb_fx2_a7r5_v1.json"
HEADER = CT6 / "helper/expected_words_awb_fx2_a7r5_v1.h"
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


def _thumb_run_awb_consumer(ram: bytearray, fp_mode: int, amb_bias: int = 13, wh_bias: int = 21) -> tuple[int, int, int]:
    """Run real cpapp-b.bin Thumb-2 consumer 0x24ade8..0x24ae12."""
    from unicorn import UC_ARCH_ARM, UC_MODE_THUMB, Uc
    from unicorn import arm_const as A32

    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    img_base, img_size = 0x100000, 0x300000
    r6_base, stack_base, stop = 0x2000000, 0x3000000, 0x24AE12
    mu.mem_map(img_base, img_size)
    mu.mem_write(CP_BASE, bytes(ram[0:0x200000]))
    mu.mem_map(r6_base, 0x2000)
    mu.mem_map(stack_base, 0x4000)

    mu.mem_write(r6_base + 0x161, b"\x55")
    mu.mem_write(r6_base + 0x930, bytes([wh_bias & 0xFF, amb_bias & 0xFF, 0x19, 0x22]))

    mu.reg_write(A32.UC_ARM_REG_SP, stack_base + 0x100)
    mu.reg_write(A32.UC_ARM_REG_R6, r6_base)
    mu.reg_write(A32.UC_ARM_REG_R8, r6_base + 0x400)
    mu.reg_write(A32.UC_ARM_REG_R11, fp_mode)
    mu.reg_write(A32.UC_ARM_REG_R0, 0)
    mu.reg_write(A32.UC_ARM_REG_R1, 0x77)
    mu.reg_write(A32.UC_ARM_REG_R3, 0x88)

    mu.emu_start(0x24ADE8 | 1, stop, count=100)
    return (
        mu.reg_read(A32.UC_ARM_REG_R0),
        mu.reg_read(A32.UC_ARM_REG_R1),
        mu.reg_read(A32.UC_ARM_REG_R3),
    )


class AwbFx2A7rvTests(unittest.TestCase):
    def test_design_header_and_elf_pins(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertEqual(design["design"], "awb_fx2_a7r5_v1")
        self.assertEqual(design["build"], "a7r5_400")
        self.assertIn("OFFLINE-EMULATED ONLY", design["status"])
        self.assertFalse(design["persistent_writes"])
        self.assertEqual(design["cave_bytes"], 0)
        self.assertEqual(design["apply_order"], ["0x24adfc", "0x24adf8", "0x24ae04"])
        self.assertEqual(design["putback_order"], ["0x24ae04", "0x24adf8", "0x24adfc"])

        hdr = HEADER.read_text(encoding="utf8")
        self.assertIn('#define WORDS_DESIGN "awb_fx2_a7r5_v1"', hdr)
        self.assertIn("OFFLINE-EMULATED ONLY", hdr)
        words, guards = E.parse_words(HEADER)
        self.assertEqual(len(words), 3)
        self.assertEqual(len(guards), 3)

        for step in ("AW16", "AW17"):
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
        self.assertIn("--awb", ui["extra"])
        act_args = [tuple(a["args"]) for a in ui["actions"]]
        self.assertIn(("--awb-only",), act_args)
        self.assertIn(("--awb-putback",), act_args)
        for rel in (
            "macos/awb_fx2_apply.command",
            "macos/awb_fx2_putback.command",
            "windows/awb_fx2_apply.cmd",
            "windows/awb_fx2_putback.cmd",
            "linux/awb_fx2_apply.sh",
            "linux/awb_fx2_putback.sh",
        ):
            self.assertTrue((ROOT / rel).is_file(), rel)

        self.assertEqual(a7r5_apply.STEPS["awb"], ("AW16",))
        self.assertEqual(a7r5_apply.STEPS["awb-putback"], ("AW17",))
        for cmd in (
            ["--awb-only", "--selftest"],
            ["--awb-putback", "--selftest"],
            ["--awb-only", "--dry-run"],
            ["apply", "--full-window", "--dsq", "--awb", "--selftest"],
            ["putback", "--full-window", "--dsq", "--awb", "--selftest"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *cmd],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(r.returncode, 0, f"{cmd}: {r.stderr}\n{r.stdout}")

    def test_unicorn_dma_lifecycle_refusals_and_thumb_consumer(self):
        cp_path = _find_cpapp()
        cp_bytes = cp_path.read_bytes()
        self.assertEqual(hashlib.sha256(cp_bytes).hexdigest(), CPAPP_SHA)

        design = json.loads(DESIGN.read_text(encoding="utf8"))
        words, _ = E.parse_words(HEADER)
        lib16 = (HELPER_A7RV / a7r5_run.WRITE_STEPS["AW16"][0]).read_bytes()
        lib17 = (HELPER_A7RV / a7r5_run.WRITE_STEPS["AW17"][0]).read_bytes()

        ram = bytearray(cp_bytes)
        r1, t1, o1 = E.run_words(lib16, ram, words)
        self.assertEqual(r1.violations, [])
        self.assertEqual(o1, "DONE")
        self.assertEqual(r1.writes, 3)
        for s in design["sites"]:
            off = int(s["ram_address"], 16) - CP_BASE
            self.assertEqual(bytes(ram[off:off + 4]).hex(), s["new"])

        # Idempotent re-apply
        r1b, t1b, o1b = E.run_words(lib16, ram, words)
        self.assertEqual(r1b.violations, [])
        self.assertEqual(o1b, "NOTHING TO DO")
        self.assertEqual(r1b.writes, 0)

        # Putback restores exact stock cpapp-b.bin
        r2, t2, o2 = E.run_words(lib17, ram, words)
        self.assertEqual(r2.violations, [])
        self.assertEqual(o2, "DONE")
        self.assertEqual(bytes(ram), cp_bytes)

        # Idempotent putback
        r2b, _, o2b = E.run_words(lib17, ram, words)
        self.assertEqual(o2b, "NOTHING TO DO")
        self.assertEqual(r2b.writes, 0)

        # Tampered guard refusal
        bad_guard = bytearray(cp_bytes)
        bad_guard[int(design["guards"][0]["ram_address"], 16) - CP_BASE] ^= 0xFF
        r_bg, t_bg, o_bg = E.run_words(lib16, bad_guard, words)
        self.assertEqual(r_bg.writes, 0)
        self.assertIn("not as expected; nothing is written", t_bg)
        self.assertEqual(o_bg, "NOTHING WRITTEN")

        # Tampered site refusal
        bad_site = bytearray(cp_bytes)
        bad_site[int(design["sites"][0]["ram_address"], 16) - CP_BASE] ^= 0xFF
        r_bs, t_bs, o_bs = E.run_words(lib16, bad_site, words)
        self.assertEqual(r_bs.writes, 0)
        self.assertIn("holds neither", t_bs)
        self.assertEqual(o_bs, "NOTHING WRITTEN")

        # Lost write rollback
        rb = bytearray(cp_bytes)
        r_rb, _, o_rb = E.run_words(lib16, rb, words, lose_write=2)
        self.assertEqual(o_rb, "NOT DONE (everything put back)")
        self.assertEqual(bytes(rb), cp_bytes)

        # Real Thumb-2 consumer 0x24ade8..0x24ae12: stock, intermediate, patched, restored
        _, r1_s0, r3_s0 = _thumb_run_awb_consumer(bytearray(cp_bytes), 0, amb_bias=13, wh_bias=21)
        _, r1_s1, r3_s1 = _thumb_run_awb_consumer(bytearray(cp_bytes), 1, amb_bias=13, wh_bias=21)
        _, r1_s2, r3_s2 = _thumb_run_awb_consumer(bytearray(cp_bytes), 2, amb_bias=13, wh_bias=21)
        self.assertEqual((r1_s0, r3_s0), (0, 0))
        self.assertEqual((r1_s1, r3_s1), (13, 0x22))
        self.assertEqual((r1_s2, r3_s2), (21, 0x19))

        # Intermediate state after ONLY 0x24adfc written: fp=2 runs safely, r1/r3 valid
        mid = bytearray(cp_bytes)
        off0 = 0x24ADFC - CP_BASE
        mid[off0:off0 + 4] = bytes.fromhex(design["sites"][0]["new"])
        r0_mid, _, r3_mid = _thumb_run_awb_consumer(mid, 2, amb_bias=13, wh_bias=21)
        self.assertEqual((r0_mid, r3_mid), (0x55, 0x19))

        # Patched via LA/AW16
        patched = bytearray(cp_bytes)
        E.run_words(lib16, patched, words)
        _, r1_p0, r3_p0 = _thumb_run_awb_consumer(patched, 0, amb_bias=13, wh_bias=21)
        _, r1_p1, r3_p1 = _thumb_run_awb_consumer(patched, 1, amb_bias=13, wh_bias=21)
        _, r1_p2, r3_p2 = _thumb_run_awb_consumer(patched, 2, amb_bias=13, wh_bias=21)
        self.assertEqual((r1_p0, r3_p0), (0, 0))
        self.assertEqual((r1_p1, r3_p1), (0xFF, 0x22))
        self.assertEqual((r1_p2, r3_p2), (0x61, 0x19))

        # Restored via AW17
        E.run_words(lib17, patched, words)
        _, r1_r2, r3_r2 = _thumb_run_awb_consumer(patched, 2, amb_bias=13, wh_bias=21)
        self.assertEqual((r1_r2, r3_r2), (21, 0x19))


if __name__ == "__main__":
    unittest.main()
