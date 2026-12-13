# SPDX-License-Identifier: GPL-3.0-only
"""Verification tests for Camera ID + Reel# (camid_a7r5_v1 CI36-38 + camid_bkclamp_a7r5_v1 CK36-38) on A7R V 4.00.

Run with:
  A7RV_FW=/path/to/0700_part_image/dev /path/to/fwvenv/bin/python -m pytest tests/test_camid_a7r5.py -v
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "windows" / "tools"
CT6 = TOOLS / "camera_tests" / "CT6_memory_read_check"
HELPER = CT6 / "helper"
HELPER_A7R5 = CT6 / "helper_a7r5"
MODDING_CAMID = TOOLS / "modding" / "a7r5" / "camid"
MODDING_DESIGNS = TOOLS / "modding" / "designs"

sys.path.insert(0, str(CT6))
sys.path.insert(0, str(MODDING_CAMID))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _emu_a7rv as E  # noqa: E402
import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402
import build_camid_a7r5 as B  # noqa: E402


def _parse_elf_metadata(so_bytes: bytes) -> dict:
    assert so_bytes[:4] == b"\x7fELF" and so_bytes[4] == 2 and so_bytes[5] == 1
    e_machine = struct.unpack_from("<H", so_bytes, 18)[0]
    e_phoff, e_shoff = struct.unpack_from("<QQ", so_bytes, 32)
    e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHHHH", so_bytes, 54)
    needed = []
    soname = b""
    dyn_off = dyn_sz = 0
    for i in range(e_phnum):
        p_type, _p_flags, p_offset, _p_va, _p_pa, p_filesz, _p_memsz, _p_align = struct.unpack_from(
            "<IIQQQQQQ", so_bytes, e_phoff + i * e_phentsize
        )
        if p_type == 2:
            dyn_off, dyn_sz = p_offset, p_filesz
    strtab_va = strtab_sz = 0
    dyn_entries = []
    for off in range(dyn_off, dyn_off + dyn_sz, 16):
        d_tag, d_val = struct.unpack_from("<qQ", so_bytes, off)
        dyn_entries.append((d_tag, d_val))
        if d_tag == 0:
            break
        if d_tag == 5:
            strtab_va = d_val
        elif d_tag == 10:
            strtab_sz = d_val
    strtab_off = 0
    for i in range(e_shnum):
        sh = struct.unpack_from("<IIQQQQIIQQ", so_bytes, e_shoff + i * e_shentsize)
        if sh[1] == 3 and sh[3] == strtab_va and sh[5] >= strtab_sz:
            strtab_off = sh[4]
            break
    for d_tag, d_val in dyn_entries:
        if d_tag == 1:
            end = so_bytes.index(b"\0", strtab_off + d_val)
            needed.append(so_bytes[strtab_off + d_val:end])
        elif d_tag == 14:
            end = so_bytes.index(b"\0", strtab_off + d_val)
            soname = so_bytes[strtab_off + d_val:end]
    return {"machine": e_machine, "needed": needed, "soname": soname}


def _find_appfw():
    try:
        return B.resolve_appfw(None)
    except SystemExit:
        return None


APPFW_PATH = _find_appfw()


class CamidA7r5Tests(unittest.TestCase):
    def test_pins_elf_hygiene_and_disjoint_reservations(self):
        expected_steps = {
            "CI36": (5236, "9975829cb7bd1c1f6e5cbc3eaa3438d2"),
            "CI37": (5237, "9975829cb7bd1c1f6e5cbc3eaa3438d2"),
            "CI38": (5238, "9975829cb7bd1c1f6e5cbc3eaa3438d2"),
            "CK36": (5336, "80a0670f0827f7ca61e027bb17fa99f0"),
            "CK37": (5337, "80a0670f0827f7ca61e027bb17fa99f0"),
            "CK38": (5338, "80a0670f0827f7ca61e027bb17fa99f0"),
        }
        self.assertEqual(a7r5_run.PREFIX_BASES["CI"], 5200)
        self.assertEqual(a7r5_run.PREFIX_BASES["CK"], 5300)
        self.assertIn("CI36", a7r5_run.READ_ONLY_STEPS)
        self.assertIn("CK36", a7r5_run.READ_ONLY_STEPS)
        self.assertEqual(a7r5_run.DESIGN_NAME["CI"], "camid_a7r5_v1")
        self.assertEqual(a7r5_run.DESIGN_NAME["CK"], "camid_bkclamp_a7r5_v1")

        # Part 3 prefixes must remain unallocated in Step 2.
        for reserved_p3 in ("CE", "CB", "BK"):
            self.assertNotIn(reserved_p3, a7r5_run.PREFIX_BASES)

        for step, (lvl, build_id) in expected_steps.items():
            self.assertEqual(a7r5_run.LEVELS[step], lvl)
            self.assertEqual(a7r5_run.DESIGN_BUILD[step], build_id)
            fname, sha, _desc = a7r5_run.WRITE_STEPS[step]
            so_path = HELPER_A7R5 / fname
            self.assertTrue(so_path.is_file(), f"Missing {so_path}")
            blob = so_path.read_bytes()
            self.assertLessEqual(len(blob), 65520, f"{fname} exceeds 65520 bytes: {len(blob)}")
            self.assertEqual(hashlib.sha256(blob).hexdigest(), sha)
            meta = _parse_elf_metadata(blob)
            self.assertEqual(meta["machine"], 183)
            self.assertEqual(meta["needed"], [], f"{fname} must have zero DT_NEEDED entries")
            self.assertEqual(meta["soname"], b"libJit.so")

        build_sh = (HELPER_A7R5 / "build_a7r5_write.sh").read_text(encoding="utf8")
        self.assertIn("expected_pb_camid_a7r5_v1.h", build_sh)
        self.assertIn("expected_pb_camid_bkclamp_a7r5_v1.h", build_sh)
        self.assertIn("libJit_a7r5_CI$L.so", build_sh)
        self.assertIn("libJit_a7r5_CK$L.so", build_sh)

        for des_name in ("camid_a7r5_v1.json", "camid_bkclamp_a7r5_v1.json"):
            a = MODDING_CAMID / des_name
            b = MODDING_DESIGNS / des_name
            self.assertEqual(a.read_text(encoding="utf8"), b.read_text(encoding="utf8"))
            des = json.loads(b.read_text(encoding="utf8"))
            self.assertFalse(des["persistent_writes"])
            self.assertTrue(any("OFFLINE-EMULATED ONLY" in x for x in des["not_checked"]))

        des_bk = json.loads((MODDING_DESIGNS / "camid_bkclamp_a7r5_v1.json").read_text(encoding="utf8"))
        self.assertEqual(des_bk["rx_cave"], "0x16b4010")
        self.assertEqual(des_bk["rw_state"], "0x8e83a00")
        self.assertEqual(len(des_bk["bkids"]), 6)

    def test_launchers_kit_options_and_docs(self):
        for rel, sub in (
            ("macos/camid_apply.command", "camid"),
            ("macos/camid_check.command", "camid-check"),
            ("macos/camid_putback.command", "camid-putback"),
            ("linux/camid_apply.sh", "camid"),
            ("linux/camid_check.sh", "camid-check"),
            ("linux/camid_putback.sh", "camid-putback"),
            ("windows/camid_apply.cmd", "camid"),
            ("windows/camid_check.cmd", "camid-check"),
            ("windows/camid_putback.cmd", "camid-putback"),
        ):
            p = ROOT / rel
            self.assertTrue(p.is_file(), f"Missing launcher {rel}")
            txt = p.read_text(encoding="utf8")
            self.assertIn(sub, txt)
            if rel.endswith((".command", ".sh")):
                self.assertTrue(p.stat().st_mode & stat.S_IXUSR, f"Launcher not executable: {rel}")
            if "putback" not in sub:
                self.assertIn("OFFLINE-EMULATED ONLY", txt)

        kit_opts = json.loads((ROOT / "desktop" / "kit_options.json").read_text(encoding="utf8"))
        self.assertIn("--camid", kit_opts["extra"])
        box_args = [tuple(b["args"]) for b in kit_opts["boxes"]]
        self.assertIn(("--camid",), box_args)
        act_args = [tuple(a["args"]) for a in kit_opts["actions"]]
        self.assertIn(("camid",), act_args)
        self.assertIn(("camid-putback",), act_args)
        self.assertIn(("camid-check",), act_args)

        readme = (ROOT / "README.md").read_text(encoding="utf8")
        camid_readme = (MODDING_CAMID / "README.md").read_text(encoding="utf8")
        self.assertIn("OFFLINE-EMULATED ONLY", readme)
        self.assertIn("camid_bkclamp_a7r5_v1", readme)
        self.assertIn("OFFLINE-EMULATED ONLY", camid_readme)
        self.assertIn("0x02CF1894", camid_readme)

    def test_cli_plans_and_selftests(self):
        self.assertEqual(a7r5_apply.STEPS["camid"], ("CK37", "CI37"))
        self.assertEqual(a7r5_apply.STEPS["camid-putback"], ("CI38", "CK38"))
        self.assertEqual(a7r5_apply.STEPS["camid-check"], ("CK36", "CI36"))

        ns_apply = argparse.Namespace(
            what="apply", rate30=False, no_meta=False, no_si=False, real_rows=False,
            full_window=False, no_screen=False, dsq=False, big6=False, shutter=False, camid=True,
        )
        p_apply = a7r5_apply.plan(ns_apply)
        self.assertEqual(p_apply[-2:], ("CK37", "CI37"))

        ns_putback = argparse.Namespace(
            what="putback", rate30=False, no_meta=False, no_si=False, real_rows=False,
            full_window=False, no_screen=False, dsq=False, big6=False, shutter=False, camid=True,
        )
        p_putback = a7r5_apply.plan(ns_putback)
        self.assertEqual(p_putback[:2], ("CI38", "CK38"))

        for step in ("CI36", "CI37", "CI38", "CK36", "CK37", "CK38"):
            for flag in ("--dry-run", "--selftest"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(CT6 / "a7r5_run.py"), step, flag],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(r.returncode, 0, f"{step} {flag} failed: {r.stderr or r.stdout}")
                if flag == "--selftest":
                    self.assertIn("all checks passed", r.stdout)

        for args in (
            ["camid", "--selftest"],
            ["camid-putback", "--selftest"],
            ["camid-check", "--selftest"],
            ["apply", "--camid", "--selftest"],
            ["putback", "--camid", "--selftest"],
            ["--camid-only", "--selftest"],
            ["--camid-putback", "--selftest"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py")] + args,
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r.returncode, 0, f"{args} failed: {r.stderr or r.stdout}")
            self.assertIn("every check passed", r.stdout)

    def test_deterministic_headers_and_appfw_unicorn_emulation(self):
        self.assertIsNotNone(
            APPFW_PATH,
            "Set A7RV_FW or A7RV_APPFW to the extracted A7R V 4.00 firmware directory/appFw.so",
        )
        z = APPFW_PATH.read_bytes()
        h_camid, des_camid = B.build_camid_artifacts(z)
        h_bk, des_bk = B.build_bkclamp_artifacts(z)

        self.assertEqual(h_camid, (HELPER / "expected_pb_camid_a7r5_v1.h").read_text(encoding="utf8"))
        self.assertEqual(h_bk, (HELPER / "expected_pb_camid_bkclamp_a7r5_v1.h").read_text(encoding="utf8"))
        self.assertEqual(
            json.dumps(des_camid, indent=2) + "\n",
            (MODDING_DESIGNS / "camid_a7r5_v1.json").read_text(encoding="utf8"),
        )
        self.assertEqual(
            json.dumps(des_bk, indent=2) + "\n",
            (MODDING_DESIGNS / "camid_bkclamp_a7r5_v1.json").read_text(encoding="utf8"),
        )

        # Verify RX cave bounds and Part 2 RW bounds
        cave_end = int(des_bk["rx_cave"], 16) + des_bk["rx_code_bytes"]
        self.assertGreaterEqual(int(des_bk["rx_cave"], 16), B.PART2_RX_BASE)
        self.assertLessEqual(cave_end, B.PART2_RX_LIMIT)
        self.assertEqual(int(des_bk["rw_state"], 16), B.PART2_RW_BASE)
        self.assertLessEqual(int(des_bk["rw_state"], 16) + des_bk["rw_state_size"], B.PART2_RW_LIMIT)

        helpers = {
            step: HELPER_A7R5 / a7r5_run.WRITE_STEPS[step][0]
            for step in ("CI36", "CI37", "CI38", "CK36", "CK37", "CK38")
        }
        lf_lines = B.emulate_elf_lifecycle(z, helpers)
        self.assertEqual(sum("[PASS]" in x for x in lf_lines), 2)

        appfw_lines = B.emulate_appfw(z)
        self.assertEqual(sum("[PASS]" in x for x in appfw_lines), 3)

    def test_zero_sensitive_path_or_serial_leaks(self):
        needles = (
            "/" + "Users/",
            "." + "paradev",
            "D08D60" + "1F53D9",
            "/" + "tmp/cinema_pro",
            "/" + "tmp/ref_",
            "/" + "tmp/zve1",
        )
        scan_files = [
            MODDING_CAMID / "build_camid_a7r5.py",
            MODDING_CAMID / "README.md",
            MODDING_CAMID / "emulation_result_camid_a7r5.txt",
            MODDING_CAMID / "camid_a7r5_v1.json",
            MODDING_CAMID / "camid_bkclamp_a7r5_v1.json",
            MODDING_DESIGNS / "camid_a7r5_v1.json",
            MODDING_DESIGNS / "camid_bkclamp_a7r5_v1.json",
            HELPER / "expected_pb_camid_a7r5_v1.h",
            HELPER / "expected_pb_camid_bkclamp_a7r5_v1.h",
            CT6 / "a7r5_run.py",
            CT6 / "a7r5_apply.py",
            HELPER_A7R5 / "build_a7r5_write.sh",
            ROOT / "desktop" / "kit_options.json",
            ROOT / "README.md",
            ROOT / "tests" / "test_camid_a7r5.py",
            ROOT / "tests" / "test_collision_audit_a7rv.py",
        ]
        for pfx in ("macos/camid_", "linux/camid_", "windows/camid_"):
            scan_files.extend(ROOT.glob(f"{pfx}*"))
        for f in scan_files:
            txt = f.read_text(encoding="utf8")
            for nd in needles:
                self.assertNotIn(nd, txt, f"Leak {nd!r} in {f}")
        for step in ("CI36", "CI37", "CI38", "CK36", "CK37", "CK38"):
            blob = (HELPER_A7R5 / a7r5_run.WRITE_STEPS[step][0]).read_bytes()
            for nd in needles + ("camera_private",):
                self.assertNotIn(nd.encode("ascii"), blob, f"Binary leak {nd!r} in {step}")


if __name__ == "__main__":
    unittest.main()
