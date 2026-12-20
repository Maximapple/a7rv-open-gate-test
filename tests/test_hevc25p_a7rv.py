# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Offline tests for the HEVC 25p step (A7R V 4.00): hevc25p_a7r5_v1, H36 (check) / H37 (apply) / H38 (put back), helper/readcheck.c levels
36/37/38 with -DPB_H="expected_pb_hevc25p_a7r5_v1.h". Standalone (hevc25p / hevc25p-putback / hevc25p-check) or riding apply/putback as
--hevc25p.

  python -I tests/test_hevc25p_a7rv.py -v

Without firmware: the pins, the build ids, the level numbers, the header, the launchers and the steps a7r5_apply.py plans. With the stock
4.00 appFw.so, libmpr.so and av-cam.bin (A7RV_FW = the firmware.tar_unpacked folder, or AL's work/extracted tree) and unicorn:
modding/a7r5/hevc25p/emu_hevc25p_a7r5.py runs the two appFw.so switches in every state of the apply and the put back, libmpr.so's
VideoParamComb getters and av-cam.bin's descriptor match: 23 checks. Ran on an A7R V 4.00 set to PAL (2026-12-09).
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
PB_H = HELPER / "expected_pb_hevc25p_a7r5_v1.h"
EMU = ROOT / "windows/tools/modding/a7r5/hevc25p/emu_hevc25p_a7r5.py"
BUILD_ID = "842d01d82b75fbf7c32b05064243a668"
SHA = {"appFw.so": "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7",
       "libmpr.so": "ba1aa289a142c2d0b41d0864a57a0d72a2c796de89c5caf215ebaf124143e9af",
       "av-cam.bin": "640740f3bbd7e20cf49be3288f496415b1d045020c5b9a46ea77fb187699ab04"}
OPEN_GATE_FULL = ["check", "R5", "C16", "L16", "L19", "I19", "S16", "O37"]
OPEN_GATE_FULL_PUTBACK = ["O38", "S17", "J20", "M20", "L17", "C17", "R6"]


def _find_fw():
    """The stock appFw.so, libmpr.so and av-cam.bin, or None."""
    roots = []
    if os.environ.get("A7RV_FW"):
        roots.append(Path(os.environ["A7RV_FW"]))
    roots += [ROOT / "windows/work/extracted/a7r5_400"]
    for r in roots:
        for sub in (("nflasha15_unpacked", "nflasha3_unpacked"), ("nflasha15", "nflasha3")):
            dev = r / "0700_part_image/dev"
            got = {"appFw.so": dev / sub[0] / "lib/appFw.so", "libmpr.so": dev / sub[0] / "lib/libmpr.so", "av-cam.bin": dev / sub[1] / "av-cam.bin"}
            if all(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == SHA[k] for k, p in got.items()):
                return got
    return None


FW = _find_fw()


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


class Hevc25pWiringTests(unittest.TestCase):
    """No firmware needed."""

    def test_libraries_are_the_pinned_ones(self):
        for k in ("H36", "H37", "H38"):
            name, sha, _ = a7r5_run.WRITE_STEPS[k]
            data = (LIBS / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), sha, "%s is the pinned build" % k)
            self.assertIn(b"hevc25p_a7r5_v1", data, "%s names its design" % k)
            self.assertIn(BUILD_ID.encode(), data, "%s carries the header's build id" % k)
            self.assertEqual(a7r5_run.DESIGN_BUILD[k], BUILD_ID)
        self.assertIn("H36", a7r5_run.READ_ONLY_STEPS)
        self.assertEqual(a7r5_run.DESIGN_NAME["H"], "hevc25p_a7r5_v1")

    def test_levels(self):
        self.assertEqual([a7r5_run.LEVELS[k] for k in ("H36", "H37", "H38")], [3236, 3237, 3238])
        others = {v for k, v in a7r5_run.LEVELS.items() if not k.startswith("H")}
        self.assertFalse({3236, 3237, 3238} & others, "the H levels are nobody else's")

    def test_header(self):
        t = PB_H.read_text(encoding="ascii")
        self.assertIn('#define PB_DESIGN "hevc25p_a7r5_v1"', t)
        self.assertIn('#define PB_BUILD "%s"' % BUILD_ID, t)
        self.assertIn(SHA["appFw.so"][:16], t, "generated from appFw.so 4.00")
        for k in ("PB_N_DS", "PB_N_PTR", "PB_N_TREE"):
            self.assertIn("#define %s 0" % k, t, "code words only")
        s0 = t.split("pb_s0[")[1].split("};")[0]
        self.assertEqual(re.findall(r"\{ (0x[0-9a-f]+), \d+, 1,", s0), ["0x358a880", "0x3584d50"], "record path first, status path second")
        self.assertEqual(len(re.findall(r"\{ 0x[0-9a-f]+, \d+, 0,", s0)), 9, "nine guards (the ELF header and the words around both switches)")
        for site in re.findall(r"\{ 0x[0-9a-f]+, 4, 1, \{ ([^}]*) \}, \{ ([^}]*) \} \}", s0):
            self.assertTrue(site[0].startswith("0x40, 0x00, 0x80, 0x52") and site[1].startswith("0xe0, 0x00, 0x80, 0x52"), "mov w0,#2 -> mov w0,#7")

    def test_build_recipe(self):
        t = (LIBS / "build_a7r5_write.sh").read_text()
        self.assertIn("'-DPB_H=\"expected_pb_hevc25p_a7r5_v1.h\"' readcheck.c -o \"$H/libJit_a7r5_H$L.so\"", t)
        names = re.search(r"^for N in ([^;]*); do", t, re.M).group(1).split()
        self.assertEqual(names[names.index("O38") + 1:names.index("O38") + 4], ["H36", "H37", "H38"])

    def test_plans(self):
        self.assertEqual(_plan("hevc25p")[1], ["H37"])
        self.assertEqual(_plan("hevc25p-putback")[1], ["H38"])
        self.assertEqual(_plan("hevc25p-check")[1], ["H36"])
        rc, steps, out = _plan("apply", "--full-window", "--dsq", "--hevc25p")
        self.assertEqual(rc, 0, out)
        self.assertEqual(steps, OPEN_GATE_FULL + ["H37"])
        rc, steps, out = _plan("apply", "--full-window", "--dsq", "--xmlmeta", "--codeclevel", "--hevc25p", "--big6")
        self.assertEqual(steps, OPEN_GATE_FULL + ["K19", "Q19", "H37", "G37"])
        rc, steps, out = _plan("putback", "--full-window", "--dsq", "--xmlmeta", "--codeclevel", "--hevc25p", "--big6")
        self.assertEqual(steps, ["G38", "H38", "Q20", "K20"] + OPEN_GATE_FULL_PUTBACK)
        rc, steps, out = _plan("apply", "--full-window", "--dsq", "--xmlmeta", "--codeclevel")
        self.assertNotIn("H37", steps, "without --hevc25p the package is unchanged")

    def test_alone_has_no_open_gate_check(self):
        rc, steps, out = _plan("hevc25p")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("0. check", out, "the library guards itself; the open-gate check would say NOT READY on an applied open gate")

    def test_misuse_refused(self):
        for args in (("dsq", "--hevc25p"), ("screen", "--hevc25p"), ("hevc25p", "--hevc25p")):
            rc, steps, out = _plan(*args)
            self.assertNotEqual(rc, 0, args)
            self.assertIn("Nothing was sent", out)

    def test_launchers(self):
        h = hashlib.sha256((CT6 / "a7r5_apply.py").read_bytes()).hexdigest()[:12]
        for path, arg, lib in (("macos/hevc25p_apply.command", "hevc25p", "H37 a5b620f3"), ("linux/hevc25p_apply.sh", "hevc25p", "H37 a5b620f3"),
                               ("windows/hevc25p_apply.cmd", "hevc25p", "H37 a5b620f3"),
                               ("macos/hevc25p_putback.command", "hevc25p-putback", "H38 4c1557de"),
                               ("linux/hevc25p_putback.sh", "hevc25p-putback", "H38 4c1557de"),
                               ("windows/hevc25p_putback.cmd", "hevc25p-putback", "H38 4c1557de")):
            t = (ROOT / path).read_text(encoding="utf8")
            self.assertIn("a7r5_apply.py %s (%s); %s" % (arg, h, lib), t, path)
            self.assertNotIn("big6", t.lower(), path)


@unittest.skipUnless(FW, "needs the stock 4.00 appFw.so, libmpr.so and av-cam.bin (A7RV_FW)")
@unittest.skipUnless(importlib.util.find_spec("unicorn"), "needs unicorn")
class Hevc25pFirmwareTests(unittest.TestCase):
    def test_emulation_on_the_cameras_own_code(self):
        r = subprocess.run([sys.executable, "-I", "-B", str(EMU), str(FW["appFw.so"]), str(FW["libmpr.so"]), str(FW["av-cam.bin"])],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])
        self.assertIn("23 PASS, 0 FAIL", r.stdout)


if __name__ == "__main__":
    unittest.main()
