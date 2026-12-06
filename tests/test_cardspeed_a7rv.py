"""Offline Unicorn and lifecycle tests for cardspeed_off_a7r5_v1 (K36/K37/K38, ILCE-7RM5 4.00).

OFFLINE-EMULATED ONLY — not yet tested on physical ILCE-7RM5 (4.00); volatile RAM only.
"""
import importlib.util
import json
import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
CS_DIR = ROOT / "contrib/a7rv/cardspeed"
sys.path.insert(0, str(CT6))
sys.path.insert(0, str(CT6.parent / "CT1_usb_first_contact"))
sys.path.insert(0, str(CS_DIR))
import a7r5_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import a7r5_run  # noqa: E402
import emu_cardspeed_a7r5 as emu_cs  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/cardspeed_off_a7r5_v1.json"


def _find_libmpr():
    p = os.environ.get("A7RV_LIBMPR")
    if p and Path(p).is_file():
        return Path(p)
    fw_dir = os.environ.get("A7RV_FW_DIR")
    if fw_dir:
        for rel in ("nflasha15_unpacked/lib/libmpr.so", "nflasha15/lib/libmpr.so", "libmpr.so"):
            cand = Path(fw_dir) / rel
            if cand.is_file():
                return cand
    return None


class CardSpeedOffA7RVTests(unittest.TestCase):
    def test_pins_design_and_disjoint_from_cardspeed400(self):
        d = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertEqual(d["design"], "cardspeed_off_a7r5_v1")
        self.assertEqual(len(d["sites"]), 2)
        vas = [int(s["va"], 16) for s in d["sites"]]
        self.assertEqual(vas, [0x105E94, 0x105F34])
        # Strictly disjoint from Wave 1 cardspeed400 code sites (0x105f14, 0x105f24)
        self.assertTrue(set(vas).isdisjoint({0x105F14, 0x105F24}))

        for step in ("K36", "K37", "K38"):
            name, sha = a7r5_run.PINS[step]
            raw = (a7r5_run.S3 / name).read_bytes()
            self.assertEqual(c.sha256(raw), sha)
            self.assertLessEqual(len(raw), 65520)
            self.assertEqual(a7r5_run.DESIGN_BUILD[step], d["build_id"])

    def test_elf_suite_sparse(self):
        log = emu_cs.run_all(mpr_path=None, write_log=False)
        self.assertEqual(log[-1], "ALL PASS")

    def test_semantic_emulation_with_firmware(self):
        mpr = _find_libmpr()
        if mpr is None:
            self.skipTest("Set A7RV_LIBMPR (or A7RV_FW_DIR) for RateCheck semantic emulation")
        spec = importlib.util.spec_from_file_location("build_cardspeed_a7r5", CS_DIR / "build_cardspeed_a7r5.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.build_design(mpr)
        log = emu_cs.run_all(mpr_path=mpr, write_log=False)
        self.assertIn("PASS C8:", "\n".join(log))
        self.assertEqual(log[-1], "ALL PASS")

    def test_launchers_and_cli_selftest(self):
        for sh in (
            ROOT / "linux/cardspeed_check.sh",
            ROOT / "linux/cardspeed_apply.sh",
            ROOT / "linux/cardspeed_putback.sh",
            ROOT / "macos/cardspeed_check.command",
            ROOT / "macos/cardspeed_apply.command",
            ROOT / "macos/cardspeed_putback.command",
            CS_DIR / "build.sh",
        ):
            self.assertTrue(sh.is_file())
            self.assertTrue(sh.stat().st_mode & stat.S_IXUSR, f"{sh.name} not executable")
        for cmdf in (
            ROOT / "windows/cardspeed_check.cmd",
            ROOT / "windows/cardspeed_apply.cmd",
            ROOT / "windows/cardspeed_putback.cmd",
        ):
            raw = cmdf.read_bytes()
            self.assertIn(b"\r\n", raw, f"{cmdf.name} missing CRLF")
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), f"{cmdf.name} has bare LF")

        for args in (
            ["cardspeed-check", "--dry-run"],
            ["cardspeed", "--dry-run"],
            ["cardspeed-putback", "--dry-run"],
            ["cardspeed-check", "--selftest"],
            ["cardspeed", "--selftest"],
            ["cardspeed-putback", "--selftest"],
            ["apply", "--cardspeed", "--selftest"],
            ["putback", "--cardspeed", "--selftest"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *args],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r.returncode, 0, f"{args} failed:\n{r.stdout}\n{r.stderr}")

        bad = subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), "test0", "--cardspeed", "--dry-run"],
            capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
