# SPDX-License-Identifier: GPL-3.0-only
"""Offline verification and Unicorn emulation suite for A7R V 4.00 Shutter Angle (shutterangle3_a7r5_v1 / SA36-38).

Run with:
  A7RV_FW=... /path/to/fwvenv/bin/python -m pytest tests/test_shutterangle3_a7r5.py -v
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_H = CT6 / "helper/expected_pb_shutterangle3_a7r5_v1.h"
LIBS_DIR = CT6 / "helper_a7r5"
MOD_DIR = ROOT / "windows/tools/modding/a7r5/shutter3"
DESIGN_JSON = ROOT / "windows/tools/modding/designs/shutterangle3_a7r5_v1.json"
DESIGN_JSON_MOD = MOD_DIR / "shutterangle3_a7r5_v1.json"

sys.path.insert(0, str(CT6))
sys.path.insert(0, str(MOD_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _emu_a7rv as E  # noqa: E402
import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402
import build_shutter3_a7r5 as B  # noqa: E402


def _plan(*args: str) -> tuple[int, list[str], str]:
    r = subprocess.run(
        [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *args, "--dry-run"],
        capture_output=True,
        text=True,
        encoding="utf8",
        errors="replace",
    )
    steps: list[str] = []
    for ln in r.stdout.splitlines():
        p = ln.split()
        if len(p) >= 2 and ln.startswith("  ") and p[0].endswith(".") and p[0][:-1].isdigit():
            steps.append(p[1])
    return r.returncode, steps, r.stdout + r.stderr


class ShutterAngleWiringTests(unittest.TestCase):
    def test_pins_levels_headers_and_json_match(self):
        pb = E.parse_pb(HELPER_H)
        self.assertEqual(pb["design"], "shutterangle3_a7r5_v1")
        self.assertEqual(len(pb["ds"]), 0)
        self.assertEqual(a7r5_run.DESIGN_NAME["SA"], pb["design"])
        self.assertEqual(a7r5_run.PREFIX_BASES["SA"], 5100)
        self.assertIn("SA36", a7r5_run.READ_ONLY_STEPS)

        design_a = json.loads(DESIGN_JSON.read_text(encoding="utf8"))
        design_b = json.loads(DESIGN_JSON_MOD.read_text(encoding="utf8"))
        self.assertEqual(design_a, design_b)
        self.assertEqual(design_a["design"], pb["design"])
        self.assertEqual(design_a["build"], "a7r5_400")
        self.assertEqual(design_a["appFw_sha256"], B.APPFW_SHA256)
        self.assertFalse(design_a["persistent_writes"])
        self.assertEqual(design_a["rx_cave_size"] % 16, 0)

        for step, want_lvl in (("SA36", 5136), ("SA37", 5137), ("SA38", 5138)):
            self.assertIn(step, a7r5_run.WRITE_STEPS)
            self.assertEqual(a7r5_run.LEVELS[step], want_lvl)
            self.assertEqual(a7r5_run.DESIGN_BUILD[step], pb["build"])
            fn, expected_sha = a7r5_run.PINS[step]
            so = LIBS_DIR / fn
            self.assertTrue(so.is_file(), f"Missing {so}")
            raw = so.read_bytes()
            self.assertLessEqual(len(raw), 65520, f"{fn} exceeds 65520 bytes: {len(raw)}")
            self.assertEqual(hashlib.sha256(raw).hexdigest(), expected_sha)

            # ELF64 AArch64 DSO with zero DT_NEEDED dependencies
            self.assertEqual(raw[:4], b"\x7fELF")
            self.assertEqual(raw[4], 2)  # ELFCLASS64
            self.assertEqual(struct.unpack_from("<H", raw, 16)[0], 3)  # ET_DYN
            self.assertEqual(struct.unpack_from("<H", raw, 18)[0], 183)  # EM_AARCH64
            e_phoff = struct.unpack_from("<Q", raw, 32)[0]
            e_phentsize, e_phnum = struct.unpack_from("<HH", raw, 54)
            dt_tags = []
            for i in range(e_phnum):
                p_type, _p_flags, p_offset, _p_vaddr, _p_paddr, p_filesz, _p_memsz, _p_align = struct.unpack_from(
                    "<IIQQQQQQ", raw, e_phoff + i * e_phentsize
                )
                if p_type == 2:  # PT_DYNAMIC
                    for off in range(p_offset, p_offset + p_filesz, 16):
                        d_tag, _d_val = struct.unpack_from("<qQ", raw, off)
                        dt_tags.append(d_tag)
                        if d_tag == 0:
                            break
            self.assertNotIn(1, dt_tags, f"{fn} has DT_NEEDED dependency")  # DT_NEEDED == 1

    def test_launchers_kit_options_and_docs(self):
        for rel in (
            "macos/shutter_angle_apply.command",
            "macos/shutter_angle_putback.command",
            "macos/shutter_angle_check.command",
            "linux/shutter_angle_apply.sh",
            "linux/shutter_angle_putback.sh",
            "linux/shutter_angle_check.sh",
        ):
            p = ROOT / rel
            self.assertTrue(p.is_file(), f"Missing launcher {rel}")
            self.assertTrue(os.access(p, os.X_OK), f"Launcher not executable: {rel}")

        for rel in (
            "windows/shutter_angle_apply.cmd",
            "windows/shutter_angle_putback.cmd",
            "windows/shutter_angle_check.cmd",
        ):
            self.assertTrue((ROOT / rel).is_file(), f"Missing launcher {rel}")

        kit = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        box_flags = [flag for b in kit.get("boxes", []) for flag in b.get("args", [])]
        self.assertIn("--shutter", box_flags)
        act_names = {a.get("name"): a for a in kit.get("actions", [])}
        self.assertIn("Shutter Angle only", act_names)
        self.assertIn("Put back Shutter Angle", act_names)
        self.assertIn("Shutter Angle check", act_names)

        for doc in (ROOT / "README.md", MOD_DIR / "README.md"):
            txt = doc.read_text(encoding="utf8")
            self.assertIn("OFFLINE-EMULATED ONLY — not yet tested on physical hardware", txt)
            self.assertIn("shutterangle3", txt)
        self.assertIn("shutterangle3_a7r5_v1", (MOD_DIR / "README.md").read_text(encoding="utf8"))

    def test_cli_dry_run_and_selftest(self):
        rc, steps, out = _plan("shutter")
        self.assertEqual(rc, 0, out)
        self.assertEqual(steps, ["SA37"])

        rc, steps, out = _plan("shutter-putback")
        self.assertEqual(rc, 0, out)
        self.assertEqual(steps, ["SA38"])

        rc, steps, out = _plan("shutter-check")
        self.assertEqual(rc, 0, out)
        self.assertEqual(steps, ["SA36"])

        rc, steps, out = _plan("apply", "--shutter")
        self.assertEqual(rc, 0, out)
        self.assertIn("SA37", steps)

        rc, steps, out = _plan("putback", "--shutter")
        self.assertEqual(rc, 0, out)
        self.assertEqual(steps[0], "SA38")
        self.assertIn("SA38", steps)

        for step in ("SA36", "SA37", "SA38"):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_run.py"), step, "--selftest"],
                capture_output=True,
                text=True,
                encoding="utf8",
                errors="replace",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("PASS", r.stdout + r.stderr)

        for args in (["shutter", "--selftest"], ["shutter-putback", "--selftest"], ["shutter-check", "--selftest"]):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *args],
                capture_output=True,
                text=True,
                encoding="utf8",
                errors="replace",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class ShutterAngleFirmwareAndEmulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.appfw_path = B.resolve_appfw()
        except FileNotFoundError as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.appfw_bytes = cls.appfw_path.read_bytes()
        cls.cave, cls.labels, cls.sites, cls.h_text, cls.design = B.build_artifacts(cls.appfw_bytes)

    def test_stock_appfw_determinism_cave_and_guards(self):
        self.assertEqual(hashlib.sha256(self.appfw_bytes).hexdigest(), B.APPFW_SHA256)
        self.assertEqual(self.h_text, HELPER_H.read_text(encoding="utf8"))
        self.assertEqual(json.loads(DESIGN_JSON.read_text(encoding="utf8")), self.design)

        # Verify OSD raw format pattern IDs (these are ".uxc" IDs producing "${v1}", NOT "${v1}.${v2}")
        self.assertEqual(B.OSD_RAW_STR_PAT, 0x0200A0C2)
        self.assertEqual(B.OSD_FOOTER_PAT, 0x0200A0B3)
        self.assertEqual(B.OSD_HALIGN_CENTER, 0x02066026)

        # Verify RX cave lies inside .rela.dyn (relocation table overwritten after dlopen) and RW state sits in the unused page-aligned .bss tail
        e_phoff = struct.unpack_from("<Q", self.appfw_bytes, 32)[0]
        e_phentsize, e_phnum = struct.unpack_from("<HH", self.appfw_bytes, 54)
        e_shoff = struct.unpack_from("<Q", self.appfw_bytes, 40)[0]
        e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", self.appfw_bytes, 58)
        sh_str_off, sh_str_sz = struct.unpack_from("<QQ", self.appfw_bytes, e_shoff + e_shstrndx * e_shentsize + 24)
        shstr = self.appfw_bytes[sh_str_off : sh_str_off + sh_str_sz]
        sections = {}
        for i in range(e_shnum):
            sh_name, sh_type, _flags, sh_addr, _off, sh_size = struct.unpack_from(
                "<IIQQQQ", self.appfw_bytes, e_shoff + i * e_shentsize
            )[:6]
            end = shstr.index(0, sh_name)
            sections[shstr[sh_name:end].decode("ascii")] = (sh_type, sh_addr, sh_size)
        _, rela_addr, rela_size = sections[".rela.dyn"]
        bss_type, bss_addr, bss_size = sections[".bss"]
        rw_page_end = 0
        for i in range(e_phnum):
            pt, pf, _po, pv, _pp, _pfs, pms, _pa = struct.unpack_from(
                "<IIQQQQQQ", self.appfw_bytes, e_phoff + i * e_phentsize
            )
            if pt == 1 and (pf & 2):  # RW PT_LOAD
                rw_page_end = (pv + pms + 0xFFF) & ~0xFFF
        self.assertGreaterEqual(B.RX_CAVE_BASE, rela_addr)
        self.assertLessEqual(B.RX_CAVE_BASE + len(self.cave), rela_addr + rela_size)
        self.assertEqual(bss_type, 8)  # SHT_NOBITS
        self.assertGreaterEqual(B.RW_STATE_BASE, bss_addr + bss_size)
        self.assertLessEqual(B.RW_STATE_BASE + B.RW_STATE_SIZE, rw_page_end)

        pb = E.parse_pb(HELPER_H)
        self.assertEqual(len(pb["s0"]), len(self.sites))
        for va, nbytes, kind, stock, changed in pb["s0"]:
            self.assertEqual(self.appfw_bytes[va : va + nbytes], stock, f"Stock mismatch at {va:#x}")
            if kind == 0:
                self.assertEqual(changed, b"\x00" * nbytes)

    def test_elf_lifecycle_and_fail_closed_guards(self):
        helpers = {
            36: LIBS_DIR / "libJit_a7r5_SA36.so",
            37: LIBS_DIR / "libJit_a7r5_SA37.so",
            38: LIBS_DIR / "libJit_a7r5_SA38.so",
        }
        lines = B.emulate_elf_lifecycle(self.appfw_bytes, helpers)
        self.assertGreaterEqual(len(lines), 5)
        self.assertTrue(any("SA36 read-only check" in ln for ln in lines))
        self.assertTrue(any("SA37 rollback" in ln for ln in lines))

    def test_real_appfw_unicorn_functional_suite(self):
        lines = B.emulate_appfw(self.appfw_bytes, self.labels, self.sites)
        self.assertGreaterEqual(len(lines), 5)
        joined = "\n".join(lines)
        self.assertIn("BUILD_VALID_LIST", joined)
        self.assertIn("w2=0/1 dial stepping", joined)
        self.assertIn("Real key dispatch", joined)
        self.assertIn("OSD (${v1})", joined)


class LeakScanTests(unittest.TestCase):
    FORBIDDEN = (
        "/" + "Users/",
        "." + "paradev",
        "D08D601F" + "53D9",
    )

    def test_no_machine_paths_or_serials_in_committed_artifacts(self):
        targets = [
            LIBS_DIR / "libJit_a7r5_SA36.so",
            LIBS_DIR / "libJit_a7r5_SA37.so",
            LIBS_DIR / "libJit_a7r5_SA38.so",
            HELPER_H,
            DESIGN_JSON,
            DESIGN_JSON_MOD,
            MOD_DIR / "build_shutter3_a7r5.py",
            MOD_DIR / "README.md",
            MOD_DIR / "emulation_result_shutterangle3_a7r5.txt",
            ROOT / "README.md",
            ROOT / "desktop/kit_options.json",
            ROOT / "tests/test_collision_audit_a7rv.py",
            ROOT / "tests/test_shutterangle3_a7r5.py",
            ROOT / "macos/shutter_angle_apply.command",
            ROOT / "macos/shutter_angle_putback.command",
            ROOT / "macos/shutter_angle_check.command",
            ROOT / "linux/shutter_angle_apply.sh",
            ROOT / "linux/shutter_angle_putback.sh",
            ROOT / "linux/shutter_angle_check.sh",
            ROOT / "windows/shutter_angle_apply.cmd",
            ROOT / "windows/shutter_angle_putback.cmd",
            ROOT / "windows/shutter_angle_check.cmd",
        ]
        for p in targets:
            raw = p.read_bytes()
            for needle in self.FORBIDDEN:
                self.assertNotIn(needle.encode("utf8"), raw, f"Leak {needle!r} found in {p}")
            # README.md and kit_options.json reference stock sessions directory; disallow anywhere else
            if p not in (ROOT / "README.md", ROOT / "desktop/kit_options.json", ROOT / "tests/test_shutterangle3_a7r5.py"):
                self.assertNotIn(("camera" + "_private").encode("utf8"), raw, f"Session folder leak found in {p}")
            # Disallow hardcoded host /tmp/ paths in text artifacts (camera RAM paths don't use /tmp/)
            if p.suffix != ".so":
                txt = raw.decode("utf8", errors="replace")
                self.assertNotRegex(txt, r"(?<![A-Za-z0-9_])/tmp/[A-Za-z0-9_]+", f"Host /tmp/ leak in {p}")


if __name__ == "__main__":
    unittest.main()
