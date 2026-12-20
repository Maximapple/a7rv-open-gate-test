# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Offline tests for the clip-XML step (A7R V 4.00): xmlmeta_a7r5_v1, K19 (apply) / K20 (put back), helper/readcheck.c levels 19/20
with -DMP_H="expected_mp_xmlmeta_a7r5_v1.h". It rides apply/putback as --xmlmeta.

  python -I -m unittest tests/test_xmlmeta_a7rv.py -v

Without firmware: the pins, the level numbers, the header and the steps a7r5_apply.py plans. With the stock 4.00 libmpr.so (A7RV_LIBMPR,
or AL's work/extracted tree) and unicorn: modding/a7r5/xmlmeta/emu_xmlmeta_a7r5.py runs libmpr.so's own code stock and with the header's
sites applied (NrtMetaWrapper::Init for every size and L19 case, the clip-XML aspect writer for every enum, the stock parser reading "3:2"
back, apply then put back byte for byte): 24 checks.

The same header (built with zig 0.17.1) ran on an A7R V 4.00 (2026-12-08, two sessions): the clip XML said 3840 / 2560 / 3:2, and a stock
camera (after a cold boot) played the clip.
"""
import hashlib
import importlib.util
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import a7r5_run  # noqa: E402

HELPER, LIBS = CT6 / "helper", CT6 / "helper_a7r5"
MP_H = HELPER / "expected_mp_xmlmeta_a7r5_v1.h"
EMU = ROOT / "windows/tools/modding/a7r5/xmlmeta/emu_xmlmeta_a7r5.py"
LIBMPR_SHA = "ba1aa289a142c2d0b41d0864a57a0d72a2c796de89c5caf215ebaf124143e9af"
OPEN_GATE_FULL = ["check", "R5", "C16", "L16", "L19", "I19", "S16", "O37"]
OPEN_GATE_FULL_PUTBACK = ["O38", "S17", "J20", "M20", "L17", "C17", "R6"]


def _find_libmpr():
    cands = []
    if os.environ.get("A7RV_LIBMPR"):
        cands.append(Path(os.environ["A7RV_LIBMPR"]))
    cands += [ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha15/lib/libmpr.so"]
    for p in cands:
        if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == LIBMPR_SHA:
            return p
    return None


LIBMPR = _find_libmpr()


def _plan(*args):
    """The steps a7r5_apply.py plans for these arguments (its --dry-run; nothing is sent): (returncode, [step, ...], output)."""
    r = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py")] + list(args) + ["--dry-run"],
                       capture_output=True, text=True, encoding="utf8", errors="replace")
    steps = []
    for ln in r.stdout.splitlines():
        p = ln.split()
        if len(p) >= 2 and ln.startswith("  ") and p[0].endswith(".") and p[0][:-1].isdigit():
            steps.append(p[1])
    return r.returncode, steps, r.stdout + r.stderr


class XmlMetaWiringTests(unittest.TestCase):
    """No firmware needed."""

    def test_libraries_are_the_pinned_ones(self):
        for k in ("K19", "K20"):
            name, sha, _ = a7r5_run.WRITE_STEPS[k]
            data = (LIBS / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), sha, "%s is the pinned build" % k)
            self.assertIn(b"xmlmeta_a7r5_v1", data, "%s names its design" % k)

    def test_levels(self):
        self.assertEqual(a7r5_run.LEVELS["K19"], 3319)
        self.assertEqual(a7r5_run.LEVELS["K20"], 3320)
        others = {v for k, v in a7r5_run.LEVELS.items() if not k.startswith("K")}
        self.assertFalse({3319, 3320} & others, "the K levels are nobody else's")

    def test_header(self):
        t = MP_H.read_text(encoding="ascii")
        self.assertIn('#define MP_DESIGN "xmlmeta_a7r5_v1"', t)
        self.assertIn("#define MP_LM_ORDERED 1", t)
        self.assertIn(LIBMPR_SHA[:16], t, "generated from libmpr.so 4.00")
        self.assertTrue(re.search(r"0x252e40", t, re.I) and re.search(r"0x247638", t, re.I), "the two hooks are in the header")

    def test_build_recipe(self):
        t = (LIBS / "build_a7r5_write.sh").read_text()
        self.assertIn("'-DMP_H=\"expected_mp_xmlmeta_a7r5_v1.h\"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o \"$H/libJit_a7r5_K$L.so\"", t)

    def test_plans(self):
        rc, steps, out = _plan("apply", "--full-window", "--dsq", "--xmlmeta")
        self.assertEqual(rc, 0, out)
        self.assertEqual(steps, OPEN_GATE_FULL + ["K19"])
        rc, steps, out = _plan("putback", "--full-window", "--dsq", "--xmlmeta")
        self.assertEqual(rc, 0, out)
        self.assertEqual(steps, ["K20"] + OPEN_GATE_FULL_PUTBACK)
        rc, steps, out = _plan("apply", "--full-window", "--dsq", "--xmlmeta", "--big6")
        self.assertEqual(steps, OPEN_GATE_FULL + ["K19", "G37"])
        rc, steps, out = _plan("putback", "--full-window", "--dsq", "--xmlmeta", "--big6")
        self.assertEqual(steps, ["G38", "K20"] + OPEN_GATE_FULL_PUTBACK)
        self.assertEqual(_plan("xmlmeta")[1], ["K19"])
        self.assertEqual(_plan("xmlmeta-putback")[1], ["K20"])
        rc, steps, out = _plan("apply", "--full-window", "--dsq")
        self.assertNotIn("K19", steps, "without --xmlmeta the package is unchanged")

    def test_misuse_refused(self):
        for args in (("apply", "--xmlmeta", "--no-meta"), ("screen", "--xmlmeta"), ("dsq", "--xmlmeta")):
            rc, steps, out = _plan(*args)
            self.assertNotEqual(rc, 0, args)
            self.assertIn("Nothing was sent", out)


@unittest.skipUnless(LIBMPR, "needs the stock 4.00 libmpr.so (A7RV_LIBMPR)")
@unittest.skipUnless(importlib.util.find_spec("unicorn"), "needs unicorn")
class XmlMetaFirmwareTests(unittest.TestCase):
    def test_emulation_on_libmprs_own_code(self):
        r = subprocess.run([sys.executable, "-I", "-B", str(EMU), str(LIBMPR)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])
        self.assertIn("24 PASS, 0 FAIL", r.stdout)


if __name__ == "__main__":
    unittest.main()
