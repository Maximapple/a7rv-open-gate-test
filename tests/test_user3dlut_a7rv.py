# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Unit + Unicorn emulation + CLI/launcher tests for A7R V 4.00 user3dlut (OFFLINE-EMULATED ONLY)."""
from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows" / "tools" / "camera_tests" / "CT6_memory_read_check"
HELPER_R5 = CT6 / "helper_a7r5"
CONTRIB_LUT = ROOT / "contrib" / "a7rv" / "user3dlut"

sys.path.insert(0, str(CT6))
sys.path.insert(0, str(CONTRIB_LUT / "lutclamp"))
sys.path.insert(0, str(CONTRIB_LUT / "ap"))

import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402

try:
    import emu_lutclamp_a7rv as E  # noqa: E402
    import emu_user3dlut_ap_a7rv as EA  # noqa: E402
    from unicorn import UC_ARCH_ARM64, UC_MODE_ARM, Uc  # noqa: E402
    from unicorn.arm64_const import *  # noqa: E402
    HAVE_UNICORN = True
except ImportError:
    HAVE_UNICORN = False


def _find_appfw() -> Path | None:
    for env in ("A7RV_APPFW", "A7R5_APPFW"):
        val = os.environ.get(env, "")
        if val and Path(val).is_file():
            return Path(val)
    cands = [
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha15_unpacked/lib/appFw.so",
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha15/lib/appFw.so",
    ]
    return next((p for p in cands if p.is_file()), None)


def _find_cpapp() -> Path | None:
    for env in ("A7RV_CPAPP", "A7R5_CPAPP_B"):
        val = os.environ.get(env, "")
        if val and Path(val).is_file():
            return Path(val)
    cands = [
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha8_unpacked/cpapp-b.bin",
        ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha8/cpapp-b.bin",
    ]
    return next((p for p in cands if p.is_file()), None)


def _seed_sparse_from_design(proc: "E.SparseAppFw", design: dict) -> None:
    for s in design["sites"]:
        va = int(s["off"], 16)
        raw_b = bytes.fromhex(s["stock"])
        if s.get("reloc"):
            raw_b = struct.pack("<Q", E.APPFW_BASE + struct.unpack("<Q", raw_b)[0])
        assert proc.write(E.APPFW_BASE + va, raw_b), hex(va)


class TestUser3DLutA7RV(unittest.TestCase):
    def test_pinned_libs_sizes_and_zero_collisions(self) -> None:
        steps = ("LC36", "LC37", "LC38", "UA36", "UA37", "UA38")
        for k in steps:
            name, sha, _ = a7r5_run.WRITE_STEPS[k]
            p = HELPER_R5 / name
            self.assertTrue(p.is_file(), name)
            raw = p.read_bytes()
            self.assertLessEqual(len(raw), 65520, name)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), sha, k)
            self.assertEqual(a7r5_run.PINS[k], (name, sha))
            ef = ELFFile(io.BytesIO(raw))
            for seg in ef.iter_segments():
                if seg["p_type"] == "PT_DYNAMIC":
                    for tag in seg.iter_tags():
                        self.assertNotEqual(tag.entry.d_tag, "DT_NEEDED", name)

        self.assertEqual(a7r5_run.LEVELS["LC36"], 8636)
        self.assertEqual(a7r5_run.LEVELS["UA38"], 8738)
        self.assertEqual(len(set(a7r5_run.LEVELS.values())), len(a7r5_run.LEVELS))
        self.assertEqual(len({k.lower() for k in a7r5_run.WRITE_STEPS}), len(a7r5_run.WRITE_STEPS))
        for ro in ("LC36", "UA36"):
            self.assertIn(ro, a7r5_run.READ_ONLY_STEPS)
        for wr in ("LC37", "LC38", "UA37", "UA38"):
            self.assertNotIn(wr, a7r5_run.READ_ONLY_STEPS)

        lc_j = json.loads((CONTRIB_LUT / "lutclamp/lutclamp_a7rv_v1.json").read_text())
        ua_j = json.loads((CONTRIB_LUT / "ap/user3dlut_ap_a7rv_v1.json").read_text())
        lc_vas = {int(s["off"], 16) for s in lc_j["sites"] if s["kind"] == "site"}
        ua_vas = {int(s["off"], 16) for s in ua_j["sites"] if s["kind"] == "site"}
        self.assertFalse(lc_vas & ua_vas)

        aaa = next(s for s in ua_j["sites"] if int(s["off"], 16) == 0x04AF8F11)
        self.assertEqual(bytes.fromhex(aaa["changed"]), b"\x00/tmp_wbshd/l/")
        ux_aaa = next(s for s in ua_j["sites"] if int(s["off"], 16) == 0x04AF8F1F)
        self.assertEqual(ux_aaa["kind"], "guard")
        self.assertEqual(bytes.fromhex(ux_aaa["stock"]), b"AAA\x00")
        for add_va in (0x30A268C, 0x30A26FC):
            site = next(s for s in ua_j["sites"] if int(s["off"], 16) == add_va)
            self.assertEqual(struct.unpack("<I", bytes.fromhex(site["changed"]))[0], 0x913C4863)
        ck_59c = next(s for s in ua_j["sites"] if int(s["off"], 16) == 0x3F0A6B0)
        ck_1f5 = next(s for s in ua_j["sites"] if int(s["off"], 16) == 0x3EB0F84)
        self.assertEqual(bytes.fromhex(ck_59c["stock"]), b"\x00" * 14)
        self.assertEqual(bytes.fromhex(ck_59c["changed"]), bytes((0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 1, 1, 1)))
        self.assertEqual(bytes.fromhex(ck_1f5["stock"]), b"\x00" * 14)
        self.assertEqual(bytes.fromhex(ck_1f5["changed"]), bytes((0, 0, 0, 0, 0, 0, 1, 1, 0, 0, 0, 1, 0, 0)))

    @unittest.skipUnless(HAVE_UNICORN, "unicorn not installed")
    def test_synthetic_pb_lifecycle_and_lutclamp(self) -> None:
        lc_j = json.loads((CONTRIB_LUT / "lutclamp/lutclamp_a7rv_v1.json").read_text())
        ua_j = json.loads((CONTRIB_LUT / "ap/user3dlut_ap_a7rv_v1.json").read_text())

        # 1. Synthetic lutclamp PB lifecycle + hook clamp proof
        proc = E.SparseAppFw(None)
        _seed_sparse_from_design(proc, lc_j)
        l36, l37, l38 = [HELPER_R5 / f"libJit_a7r5_{k}.so" for k in ("LC36", "LC37", "LC38")]

        t, pw = E.run_pb_elf(l36, proc)
        self.assertIn("verdict: READY", t)
        self.assertFalse(pw)
        t, pw = E.run_pb_elf(l37, proc)
        self.assertIn("DONE: every site holds the target bytes (apply)", t)
        self.assertEqual(pw[-1][0], E.HOOK_VA)
        t, pw = E.run_pb_elf(l36, proc)
        self.assertIn("verdict: APPLIED", t)

        # Emulate hook behavior with minimal SparseAppFw image mapped into Unicorn
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.mem_map(E.APPFW_BASE, 0x05020000)
        uc.mem_map(E.APPFW_BASE + E.STUB_PAGE, E.PAGESIZE)
        uc.mem_map(E.APPFW_BASE + 0x08E70000, E.PAGESIZE)
        for pa, pg in proc.pages.items():
            if E.APPFW_BASE <= pa < E.APPFW_BASE + 0x05020000:
                uc.mem_write(pa, bytes(pg))
        STACK, BUF, FAKE_BK = 0x30000000, 0x30001000, 0x30002000
        uc.mem_map(STACK - 0x10000, 0x20000)
        uc.mem_write(FAKE_BK, b"\xc0\x03\x5f\xd6")
        uc.mem_write(E.APPFW_BASE + E.STUB_GOT, struct.pack("<Q", FAKE_BK))
        UPPER = 0x5A5A5A5A5A5A5A00

        for ret_va, bkid, val, exp_slot in (
            (E.WRAPPER_RETS[0], 0x02CF0053, 12, E.SLOT_PP_WRK),
            (E.THREAD_RET,      0x02CF1302, 1,  E.SLOT_ZERO_THR),
            (E.WRAPPER_RETS[3], 0x02CF137C, 4,  E.SLOT_ZERO_WRK),
        ):
            uc.mem_write(BUF, struct.pack("<Q", UPPER | val))
            uc.reg_write(UC_ARM64_REG_SP, STACK)
            uc.reg_write(UC_ARM64_REG_X1, bkid)
            uc.reg_write(UC_ARM64_REG_X2, BUF)
            uc.reg_write(UC_ARM64_REG_X30, E.APPFW_BASE + ret_va)
            uc.emu_start(E.APPFW_BASE + E.STUB, E.APPFW_BASE + ret_va, count=5000)
            self.assertEqual(uc.reg_read(UC_ARM64_REG_X2), E.APPFW_BASE + exp_slot)
            self.assertEqual(struct.unpack("<Q", uc.mem_read(E.APPFW_BASE + exp_slot, 8))[0], UPPER)

        # Stock bkclamp3 BKID (0x02CF1316) passes through untouched
        uc.mem_write(BUF, struct.pack("<Q", UPPER | 2))
        uc.reg_write(UC_ARM64_REG_SP, STACK)
        uc.reg_write(UC_ARM64_REG_X1, 0x02CF1316)
        uc.reg_write(UC_ARM64_REG_X2, BUF)
        uc.reg_write(UC_ARM64_REG_X30, E.APPFW_BASE + E.THREAD_RET)
        uc.emu_start(E.APPFW_BASE + E.STUB, E.APPFW_BASE + E.THREAD_RET, count=5000)
        self.assertEqual(uc.reg_read(UC_ARM64_REG_X2), BUF)

        t, pw = E.run_pb_elf(l38, proc)
        self.assertIn("DONE: every site holds the target bytes (put back)", t)
        self.assertEqual(pw[0][0], E.HOOK_VA)
        t, _ = E.run_pb_elf(l36, proc)
        self.assertIn("verdict: READY", t)

        # 2. Synthetic user3dlut_ap PB lifecycle + guard refusal + rollback
        proc_ap = E.SparseAppFw(None)
        _seed_sparse_from_design(proc_ap, ua_j)
        u36, u37, u38 = [HELPER_R5 / f"libJit_a7r5_{k}.so" for k in ("UA36", "UA37", "UA38")]
        t, pw = E.run_pb_elf(u36, proc_ap)
        self.assertIn("verdict: READY", t)
        self.assertFalse(pw)
        t, pw = E.run_pb_elf(u37, proc_ap)
        self.assertIn("DONE: every site holds the target bytes (apply)", t)
        self.assertEqual(pw[-1][0], 0x0355A484)
        t, _ = E.run_pb_elf(u36, proc_ap)
        self.assertIn("verdict: APPLIED", t)
        t, pw = E.run_pb_elf(u38, proc_ap)
        self.assertIn("DONE: every site holds the target bytes (put back)", t)
        self.assertEqual(pw[0][0], 0x0355A484)
        t, _ = E.run_pb_elf(u36, proc_ap)
        self.assertIn("verdict: READY", t)

        bad_ap = E.SparseAppFw(None)
        _seed_sparse_from_design(bad_ap, ua_j)
        bad_ap.write(E.APPFW_BASE + 0x03FC9D00 + 12 * 0x80 + 0x64, b"\x00\x00")
        t, pw = E.run_pb_elf(u37, bad_ap)
        self.assertIn("!! refused:", t)
        self.assertFalse(pw)

    @unittest.skipUnless(HAVE_UNICORN and _find_appfw() is not None, "A7RV_APPFW / unicorn unavailable")
    def test_real_firmware_emu_lutclamp_and_user3dlut_ap(self) -> None:
        env = dict(os.environ)
        env["A7RV_APPFW"] = str(_find_appfw())
        cp = _find_cpapp()
        if cp is not None:
            env["A7RV_CPAPP"] = str(cp)
        for script in (
            CONTRIB_LUT / "lutclamp/emu_lutclamp_a7rv.py",
            CONTRIB_LUT / "ap/emu_user3dlut_ap_a7rv.py",
        ):
            r = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{script.name} failed:\n{r.stdout}\n{r.stderr}")

    def test_wiring_plans_launchers_kit_options_and_selftest(self) -> None:
        self.assertEqual(a7r5_apply.STEPS["user-3dlut-check"], ("LC36", "UA36"))
        self.assertEqual(a7r5_apply.STEPS["user-3dlut"], ("LC37", "UA37"))
        self.assertEqual(a7r5_apply.STEPS["user-3dlut-putback"], ("UA38", "LC38"))
        self.assertIn("user-3dlut", a7r5_apply.PB_ALONE)
        self.assertNotIn("user-3dlut", a7r5_apply.APPLYING)

        class Args:
            what = "apply"
            rate30 = False
            no_meta = False
            no_si = False
            real_rows = False
            full_window = False
            no_screen = True
            dsq = False
            big6 = True
            user_3dlut = True

        self.assertEqual(a7r5_apply.plan(Args()), ("L5", "L16", "L19", "I19", "G37", "LC37", "UA37"))
        Args.what = "putback"
        self.assertEqual(a7r5_apply.plan(Args()), ("UA38", "LC38", "G38", "J20", "M20", "L17", "L6"))

        ko = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        self.assertIn("--user-3dlut", ko["extra"])
        act_args = [tuple(a["args"]) for a in ko["actions"]]
        self.assertIn(("--user-3dlut-only",), act_args)
        self.assertIn(("--user-3dlut-putback",), act_args)

        for rel in (
            "macos/user_3dlut_apply.command",
            "macos/user_3dlut_putback.command",
            "linux/user_3dlut_apply.sh",
            "linux/user_3dlut_putback.sh",
        ):
            p = ROOT / rel
            self.assertTrue(p.is_file(), rel)
            self.assertTrue(p.stat().st_mode & 0o111, rel)
        for rel in ("windows/user_3dlut_apply.cmd", "windows/user_3dlut_putback.cmd"):
            self.assertTrue((ROOT / rel).is_file(), rel)

        for argv in (
            ["--user-3dlut-only", "--selftest"],
            ["--user-3dlut-putback", "--selftest"],
            ["user-3dlut-check", "--selftest"],
            ["apply", "--no-screen", "--user-3dlut", "--selftest"],
            ["--user-3dlut-only", "--dry-run"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py")] + argv,
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 0, f"{argv} failed:\n{r.stdout}\n{r.stderr}")


if __name__ == "__main__":
    unittest.main()
