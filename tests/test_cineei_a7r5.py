# SPDX-License-Identifier: GPL-3.0-only
"""Verification tests for Cine EI / Dual Base ISO (cineei2_a7r5_v1 CE36-38, ceiiso_a7r5_v1 CB36-38, bkclamp3_a7r5_v1 BK36-38) on A7R V 4.00.

Run with:
  A7RV_FW=/path/to/0700_part_image/dev /path/to/fwvenv/bin/python -m pytest tests/test_cineei_a7r5.py -v
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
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
MODDING_CINEEI = TOOLS / "modding" / "a7r5" / "cineei"
MODDING_DESIGNS = TOOLS / "modding" / "designs"

sys.path.insert(0, str(CT6))
sys.path.insert(0, str(MODDING_CINEEI))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _emu_a7rv as E  # noqa: E402
import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402
import build_cineei_a7r5 as B  # noqa: E402
import unicorn as uc_mod  # noqa: E402
import unicorn.arm64_const as A  # noqa: E402


def _parse_elf_metadata(so_bytes: bytes) -> dict:
    assert so_bytes[:4] == b"\x7fELF" and so_bytes[4] == 2 and so_bytes[5] == 1
    e_machine = struct.unpack_from("<H", so_bytes, 18)[0]
    e_phoff, e_shoff = struct.unpack_from("<QQ", so_bytes, 32)
    e_phentsize, e_phnum, e_shentsize, e_shnum, _e_shstrndx = struct.unpack_from("<HHHHH", so_bytes, 54)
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
    except FileNotFoundError:
        return None


APPFW_PATH = _find_appfw()


class CineeiA7r5Tests(unittest.TestCase):
    def test_pins_elf_hygiene_and_disjoint_reservations(self):
        ci_build = "50ef69ea3b78f234a4caa0c85a902f06"
        ce_build = "b20e710ed963c7391ab9b9c9e3c4f3bb"
        bk_build = "ee15934e141dfae8e2ddae8e006c41bc"
        expected_steps = {
            "CE36": (5436, ci_build),
            "CE37": (5437, ci_build),
            "CE38": (5438, ci_build),
            "CB36": (5536, ce_build),
            "CB37": (5537, ce_build),
            "CB38": (5538, ce_build),
            "BK36": (5636, bk_build),
            "BK37": (5637, bk_build),
            "BK38": (5638, bk_build),
        }
        self.assertEqual(a7r5_run.PREFIX_BASES["CE"], 5400)
        self.assertEqual(a7r5_run.PREFIX_BASES["CB"], 5500)
        self.assertEqual(a7r5_run.PREFIX_BASES["BK"], 5600)
        for ro_step in ("CE36", "CB36", "BK36"):
            self.assertIn(ro_step, a7r5_run.READ_ONLY_STEPS)
        self.assertEqual(a7r5_run.DESIGN_NAME["CE"], "cineei2_a7r5_v1")
        self.assertEqual(a7r5_run.DESIGN_NAME["CB"], "ceiiso_a7r5_v1")
        self.assertEqual(a7r5_run.DESIGN_NAME["BK"], "bkclamp3_a7r5_v1")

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
        self.assertIn("expected_ci_cineei2_a7r5_v1.h", build_sh)
        self.assertIn("expected_ce_ceiiso_a7r5_v1.h", build_sh)
        self.assertIn("expected_pb_bkclamp3_a7r5_v1.h", build_sh)
        self.assertIn("libJit_a7r5_CE$L.so", build_sh)
        self.assertIn("libJit_a7r5_CB$L.so", build_sh)
        self.assertIn("libJit_a7r5_BK$L.so", build_sh)

        for des_name in ("cineei2_a7r5_v1.json", "ceiiso_a7r5_v1.json", "bkclamp3_a7r5_v1.json"):
            a = MODDING_CINEEI / des_name
            b = MODDING_DESIGNS / des_name
            self.assertEqual(a.read_text(encoding="utf8"), b.read_text(encoding="utf8"))
            des = json.loads(b.read_text(encoding="utf8"))
            self.assertFalse(des["persistent_writes"])
            self.assertTrue(any("OFFLINE-EMULATED ONLY" in x for x in des["not_checked"]))

        des_bk = json.loads((MODDING_DESIGNS / "bkclamp3_a7r5_v1.json").read_text(encoding="utf8"))
        self.assertEqual(des_bk["hooks"], ["0x16db044"])
        self.assertEqual(len(des_bk["bkids"]), 11)
        self.assertEqual(des_bk["slots"], ["0x8e83c80", "0x8e83c90"])

    def test_launchers_kit_options_and_docs(self):
        for rel, sub in (
            ("macos/cineei_apply.command", "cineei"),
            ("macos/cineei_check.command", "cineei-check"),
            ("macos/cineei_putback.command", "cineei-putback"),
            ("linux/cineei_apply.sh", "cineei"),
            ("linux/cineei_check.sh", "cineei-check"),
            ("linux/cineei_putback.sh", "cineei-putback"),
            ("windows/cineei_apply.cmd", "cineei"),
            ("windows/cineei_check.cmd", "cineei-check"),
            ("windows/cineei_putback.cmd", "cineei-putback"),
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
        self.assertIn("--cineei", kit_opts["extra"])
        box_args = [tuple(b["args"]) for b in kit_opts["boxes"]]
        self.assertIn(("--cineei",), box_args)
        act_args = [tuple(a["args"]) for a in kit_opts["actions"]]
        self.assertIn(("cineei",), act_args)
        self.assertIn(("cineei-putback",), act_args)
        self.assertIn(("cineei-check",), act_args)

        readme = (ROOT / "README.md").read_text(encoding="utf8")
        cineei_readme = (MODDING_CINEEI / "README.md").read_text(encoding="utf8")
        self.assertIn("OFFLINE-EMULATED ONLY", readme)
        self.assertIn("bkclamp3_a7r5_v1", readme)
        self.assertIn("cineei2_a7r5_v1", readme)
        self.assertIn("ceiiso_a7r5_v1", readme)
        self.assertIn("OFFLINE-EMULATED ONLY", cineei_readme)
        self.assertIn("0x02CF04A1", cineei_readme)
        self.assertIn("0x02CF154E", cineei_readme)

    def test_cli_plans_and_selftests(self):
        self.assertEqual(a7r5_apply.STEPS["cineei"], ("BK37", "CB37", "CE37"))
        self.assertEqual(a7r5_apply.STEPS["cineei-putback"], ("CE38", "CB38", "BK38"))
        self.assertEqual(a7r5_apply.STEPS["cineei-check"], ("BK36", "CB36", "CE36"))

        ns_apply = argparse.Namespace(
            what="apply", rate30=False, no_meta=False, no_si=False, real_rows=False,
            full_window=False, no_screen=False, dsq=False, big6=False, shutter=False,
            camid=True, cineei=True,
        )
        p_apply = a7r5_apply.plan(ns_apply)
        self.assertEqual(p_apply[-5:], ("CK37", "CI37", "BK37", "CB37", "CE37"))

        ns_putback = argparse.Namespace(
            what="putback", rate30=False, no_meta=False, no_si=False, real_rows=False,
            full_window=False, no_screen=False, dsq=False, big6=False, shutter=False,
            camid=True, cineei=True,
        )
        p_putback = a7r5_apply.plan(ns_putback)
        self.assertEqual(p_putback[:5], ("CE38", "CB38", "BK38", "CI38", "CK38"))

        for step in ("CE36", "CE37", "CE38", "CB36", "CB37", "CB38", "BK36", "BK37", "BK38"):
            for flag in ("--dry-run", "--selftest"):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", str(CT6 / "a7r5_run.py"), step, flag],
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(r.returncode, 0, f"{step} {flag} failed: {r.stderr or r.stdout}")
                if flag == "--selftest":
                    self.assertIn("all checks passed", r.stdout)

        for args in (
            ["cineei", "--selftest"],
            ["cineei-putback", "--selftest"],
            ["cineei-check", "--selftest"],
            ["apply", "--cineei", "--selftest"],
            ["putback", "--cineei", "--selftest"],
            ["apply", "--camid", "--cineei", "--selftest"],
            ["putback", "--camid", "--cineei", "--selftest"],
            ["--cineei-only", "--selftest"],
            ["--cineei-putback", "--selftest"],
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
        ci_h, ci_des = B.build_cineei2_artifacts(z)
        ce_h, ce_des = B.build_ceiiso_artifacts(z)
        bk_h, bk_des = B.build_bkclamp3_artifacts(z)

        self.assertEqual(ci_h, (HELPER / "expected_ci_cineei2_a7r5_v1.h").read_text(encoding="utf8"))
        self.assertEqual(ce_h, (HELPER / "expected_ce_ceiiso_a7r5_v1.h").read_text(encoding="utf8"))
        self.assertEqual(bk_h, (HELPER / "expected_pb_bkclamp3_a7r5_v1.h").read_text(encoding="utf8"))
        for des, name in ((ci_des, B.NAME_CI), (ce_des, B.NAME_CE), (bk_des, B.NAME_BK)):
            self.assertEqual(
                json.dumps(des, indent=2, sort_keys=False) + "\n",
                (MODDING_DESIGNS / f"{name}.json").read_text(encoding="utf8"),
            )

        # Verify Part 3 RX cave and RW bounds
        for lo_s, hi_s in (ci_des["cave"], bk_des["window"]):
            self.assertGreaterEqual(int(lo_s, 16), B.PART3_RX_BASE)
            self.assertLessEqual(int(hi_s, 16), B.PART3_RX_LIMIT)
        self.assertGreaterEqual(int(ci_des["undo"][0], 16), B.PART3_RW_BASE)
        self.assertLessEqual(int(ci_des["undo"][1], 16), B.PART3_RW_LIMIT)
        for s_va in bk_des["slots"]:
            self.assertGreaterEqual(int(s_va, 16), B.PART3_RW_BASE)
            self.assertLess(int(s_va, 16) + 8, B.PART3_RW_LIMIT)

        helpers = {
            step: HELPER_A7R5 / a7r5_run.WRITE_STEPS[step][0]
            for step in ("CE36", "CE37", "CE38", "CB36", "CB37", "CB38", "BK36", "BK37", "BK38")
        }
        lines = B.emulate_all(z, helpers)
        self.assertEqual(sum(ln.startswith("PASS ") for ln in lines), 8)

        # Verify full CK37 -> BK37 -> CB37 -> CE37 apply and CE38 -> CB38 -> BK38 -> CK38 putback leaves zero dirty pages,
        # and verify all 11 clamped BKIDs with BK solo (no CK) as well.
        proc = E.Proc(z)
        base_img = proc.clone()
        for step in ("CK37", "BK37", "CB37", "CE37"):
            r, t = E.run_pb((HELPER_A7R5 / a7r5_run.WRITE_STEPS[step][0]).read_bytes(), proc)
            self.assertFalse(r.violations, f"{step} violations: {r.violations}")
            self.assertEqual(E.outcome(t), "DONE", f"{step}: {t}")
        for step in ("CE38", "CB38", "BK38", "CK38"):
            r, t = E.run_pb((HELPER_A7R5 / a7r5_run.WRITE_STEPS[step][0]).read_bytes(), proc)
            self.assertFalse(r.violations, f"{step} violations: {r.violations}")
            self.assertEqual(E.outcome(t), "DONE", f"{step}: {t}")
        self.assertEqual(proc.diff_pages(base_img), [])

        # BK solo (no CK) across all 11 BKIDs
        solo = E.Proc(z)
        rs, ts = E.run_pb(helpers["BK37"].read_bytes(), solo)
        self.assertFalse(rs.violations)
        self.assertEqual(E.outcome(ts), "DONE")
        mu = uc_mod.Uc(uc_mod.UC_ARCH_ARM64, uc_mod.UC_MODE_ARM)
        pg = 0x1000
        top = (solo.top + pg - 1) & ~(pg - 1)
        mu.mem_map(E.APP, top)
        mu.mem_write(E.APP, solo.image)
        for pg_va, buf in solo.over.items():
            if E.APP <= pg_va < E.APP + top:
                mu.mem_write(pg_va, bytes(buf))
        sp = 0x0E000000
        sentinel = 0x0D000000
        payload = 0x0E100000
        mu.mem_map(sp - 0x10000, 0x20000)
        mu.mem_map(sentinel, 0x1000)
        mu.mem_map(payload, 0x1000)
        mu.mem_write(E.APP + B.STUB_GOT, struct.pack("<Q", sentinel))
        all_cases = [
            (B.BKID_LOG_SHOOT, 3, 1),
            (B.BKID_STILL_LOG, 2, 1),
        ] + [(bkid, 5, 0) for bkid in B.BKID_ZERO_CLAMPS] + [
            (0x02CF029B, 0x12, 0x12),
        ]
        for bkid, val, want in all_cases:
            orig = bytes([val, 0x55, 0x66, 0x77, 0x88, 0x99, 0xAA, 0xBB])
            mu.mem_write(payload, orig)
            mu.reg_write(A.UC_ARM64_REG_SP, sp)
            mu.reg_write(A.UC_ARM64_REG_X0, 0)
            mu.reg_write(A.UC_ARM64_REG_X1, bkid)
            mu.reg_write(A.UC_ARM64_REG_X2, payload)
            mu.reg_write(A.UC_ARM64_REG_X3, 8)
            mu.reg_write(A.UC_ARM64_REG_X30, E.APP + B.WRAPPER_RETS[0])
            mu.emu_start(E.APP + B.STUB, sentinel, count=200)
            x2 = mu.reg_read(A.UC_ARM64_REG_X2)
            saved = mu.mem_read(x2, 8)
            self.assertEqual(mu.mem_read(payload, 8), orig)
            self.assertEqual(saved[0], want)
            self.assertEqual(bytes(saved[1:]), orig[1:])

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
            MODDING_CINEEI / "build_cineei_a7r5.py",
            MODDING_CINEEI / "README.md",
            MODDING_CINEEI / "emulation_result_cineei_a7r5.txt",
            MODDING_CINEEI / "cineei2_a7r5_v1.json",
            MODDING_CINEEI / "ceiiso_a7r5_v1.json",
            MODDING_CINEEI / "bkclamp3_a7r5_v1.json",
            MODDING_DESIGNS / "cineei2_a7r5_v1.json",
            MODDING_DESIGNS / "ceiiso_a7r5_v1.json",
            MODDING_DESIGNS / "bkclamp3_a7r5_v1.json",
            HELPER / "a7r5_cineei2.c",
            HELPER / "a7r5_ceiiso.c",
            HELPER / "expected_ci_cineei2_a7r5_v1.h",
            HELPER / "expected_ce_ceiiso_a7r5_v1.h",
            HELPER / "expected_pb_bkclamp3_a7r5_v1.h",
            CT6 / "a7r5_run.py",
            CT6 / "a7r5_apply.py",
            HELPER_A7R5 / "build_a7r5_write.sh",
            ROOT / "desktop" / "kit_options.json",
            ROOT / "README.md",
            ROOT / "tests" / "test_cineei_a7r5.py",
            ROOT / "tests" / "test_collision_audit_a7rv.py",
        ]
        for pfx in ("macos/cineei_", "linux/cineei_", "windows/cineei_"):
            scan_files.extend(ROOT.glob(f"{pfx}*"))
        for f in scan_files:
            txt = f.read_text(encoding="utf8")
            for nd in needles:
                self.assertNotIn(nd, txt, f"Leak {nd!r} in {f}")
        for step in ("CE36", "CE37", "CE38", "CB36", "CB37", "CB38", "BK36", "BK37", "BK38"):
            blob = (HELPER_A7R5 / a7r5_run.WRITE_STEPS[step][0]).read_bytes()
            for nd in needles + ("camera_private",):
                self.assertNotIn(nd.encode("ascii"), blob, f"Binary leak {nd!r} in {step}")


if __name__ == "__main__":
    unittest.main()
