# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Offline tests for the 4K 59.94p / 50p open gate (A7R V 4.00): og60_a7r5_v6, m5 (apply) / m6 (put back), helper/readcheck.c levels 5/6
with -DSITES_H="expected_sites_og60_a7r5_v6.h" (MULTI_REC, one mode); ogfile2560_60p_a7r5_v1, o19 / o20, levels 19/20 with
-DMP_H="expected_mp_ogfile2560_60p_a7r5_v1.h"; encmem_a7r5_v1, h19 / h20, levels 19/20 with -DMP_H="expected_mp_encmem_a7r5_v1.h".
Standalone (og60 / og60-putback and hs422 / hs422-putback, on top of an applied open gate) or riding apply/putback as --og60 [--hs422].

  python -I tests/test_og60_a7rv.py -v

Without firmware: the pins, the level numbers, the headers, the build recipe and the steps a7r5_apply.py plans. With the stock 4.00
cpapp-b.bin, av-cam.bin and libmpr.so (A7RV_FW = the firmware.tar_unpacked folder, or AL's work/extracted tree) and unicorn:
modding/a7r5/og60/emu_og60_libs.py runs the libraries themselves against a model camera (89 checks: 32 for m5/m6, 17 for o19/o20, 40 for
h19/h20). apply --full-window --dsq --xmlmeta --codeclevel --og60 --hs422 ran on an A7R V 4.00 (NTSC, XAVC HS 4K 4:2:2 10-bit 200M at
59.94p: 3840x2560, a 6 min 20 s take, no restart).
"""
import hashlib
import importlib.util
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import a7r5_run  # noqa: E402

HELPER, LIBS = CT6 / "helper", CT6 / "helper_a7r5"
SITES_H = HELPER / "expected_sites_og60_a7r5_v6.h"
MP_H = HELPER / "expected_mp_ogfile2560_60p_a7r5_v1.h"
ENC_H = HELPER / "expected_mp_encmem_a7r5_v1.h"
EMU = ROOT / "windows/tools/modding/a7r5/og60/emu_og60_libs.py"
SHA = {"cpapp-b.bin": "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8",
       "libmpr.so": "ba1aa289a142c2d0b41d0864a57a0d72a2c796de89c5caf215ebaf124143e9af",
       "av-cam.bin": "640740f3bbd7e20cf49be3288f496415b1d045020c5b9a46ea77fb187699ab04"}
OPEN_GATE_FULL = ["check", "R5", "C16", "L16", "L19", "I19", "S16", "O37"]
OPEN_GATE_FULL_PUTBACK = ["O38", "S17", "J20", "M20", "L17", "C17", "R6"]
ALL = ("--full-window", "--dsq", "--xmlmeta", "--codeclevel", "--og60")
RAN = ["check", "R5", "C16", "m5", "L16", "L19", "o19", "h19", "I19", "S16", "O37", "K19", "Q19"]


def _find_fw():
    roots = []
    if os.environ.get("A7RV_FW"):
        roots.append(Path(os.environ["A7RV_FW"]))
    roots += [ROOT / "windows/work/extracted/a7r5_400"]
    for r in roots:
        for sub in (("nflasha8_unpacked", "nflasha3_unpacked", "nflasha15_unpacked"), ("nflasha8", "nflasha3", "nflasha15")):
            dev = r / "0700_part_image/dev"
            got = {"cpapp-b.bin": dev / sub[0] / "cpapp-b.bin", "av-cam.bin": dev / sub[1] / "av-cam.bin", "libmpr.so": dev / sub[2] / "lib/libmpr.so"}
            if all(p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == SHA[k] for k, p in got.items()):
                return got
    return None


FW = _find_fw()


def _plan(*args):
    r = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py")] + list(args) + ["--dry-run"],
                       capture_output=True, text=True, encoding="utf8", errors="replace")
    steps = []
    for ln in r.stdout.splitlines():
        p = ln.split()
        if len(p) >= 2 and ln.startswith("  ") and p[0].endswith(".") and p[0][:-1].isdigit():
            steps.append(p[1])
    return r.returncode, steps, r.stdout + r.stderr


def _live(*args):
    """a live run answered with another firmware version stops before anything is sent; its texts are past where a dry run ends"""
    p = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *args], input="0.00\n", capture_output=True, text=True)
    assert p.returncode != 0 and "Not 4.00. Nothing was sent." in p.stderr, p.stderr[-800:]
    return p.stdout


def _sites(t):
    """{address: (length, site index)} of a sites header"""
    return {int(a, 16): (int(n), int(k)) for a, n, k in re.findall(r"\{ (0x[0-9a-f]+), (\d+), site(\d+)_old", t)}


def _bytes(t, k, tag):
    return bytes(int(x, 16) for x in re.search(r"site%d_%s\[\d+\] = \{ ([^}]*) \}" % (k, tag), t).group(1).split(", "))


class Og60WiringTests(unittest.TestCase):
    """No firmware needed."""

    def test_libraries_are_the_pinned_ones(self):
        for k, design in (("m5", b"og60_a7r5_v6"), ("m6", b"og60_a7r5_v6"), ("o19", b"ogfile2560_60p_a7r5_v1"),
                          ("o20", b"ogfile2560_60p_a7r5_v1"), ("h19", b"encmem_a7r5_v1"), ("h20", b"encmem_a7r5_v1")):
            name, sha, _ = a7r5_run.WRITE_STEPS[k]
            data = (LIBS / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), sha, "%s is the pinned build" % k)
            self.assertIn(design, data, "%s names its design" % k)
            self.assertNotIn(k, a7r5_run.READ_ONLY_STEPS)

    def test_levels(self):
        want = {"m5": 5705, "m6": 5706, "o19": 4219, "o20": 4220, "h19": 5819, "h20": 5820}
        self.assertEqual({k: a7r5_run.LEVELS[k] for k in want}, want)
        self.assertFalse(set(want.values()) & {v for k, v in a7r5_run.LEVELS.items() if k not in want}, "the m / o / h levels are nobody else's")

    def test_library_names_do_not_collide_without_case(self):
        """macOS and Windows file systems ignore case: m5 / o19 / h19 must not be another step's file there"""
        names = [v[0].lower() for v in a7r5_run.WRITE_STEPS.values()]
        self.assertEqual(len(names), len(set(names)))

    def test_sites_header(self):
        t = SITES_H.read_text(encoding="ascii")
        self.assertIn(SHA["cpapp-b.bin"][:16], t, "generated from cpapp-b.bin 4.00")
        for line in ("#define MULTI_REC 1", "#define N_RECS 1", "#define REC_VARIANTS 2", "static const u32 rec_modes[N_RECS] = { 0x820 };",
                     '#define SITES_TEXT "21"', '#define ALL_TEXT "22"'):
            self.assertIn(line, t)
        sites = [(int(a, 16), int(n)) for a, n in re.findall(r"\{ (0x[0-9a-f]+), (\d+), site\d+_old", t)]
        self.assertEqual(len(sites), 21)
        self.assertEqual([n for a, n in sites if n == 3000], [3000, 3000], "the picture-record pair 2/3 whole")
        self.assertIn((0x1102DC0, 4), sites, "the column-map word of index 21")
        for other in ("ogsq_a7r5_v1", "ogh2560_a7r5_v1", "fhband_a7r5_v1", "ogbb_a7r5_v1"):
            o = (HELPER / ("expected_sites_%s.h" % other)).read_text()
            for a, n in ((int(a, 16), int(n)) for a, n in re.findall(r"\{ (0x[0-9a-f]+), (\d+), site\d+_old", o)):
                self.assertFalse(any(x < a + n and a < x + m for x, m in sites), "no byte shared with %s" % other)

    def test_the_frame_is_long_enough_and_keeps_its_rate(self):
        """0x820's 60 Hz timing row: 513 1/3 x 2340 (stock 492 x 2440), the frame time of FF HD's 3x3 movie read (0xb20: 525 x 2288) with
        more rows than the 2,302 records 2/3 read (525 x 2288 has too few: the camera restarted on REC with it)"""
        t = SITES_H.read_text(encoding="ascii")
        s = _sites(t)
        new = struct.unpack("<12H", _bytes(t, s[0xDB4214][1], "new"))
        old = struct.unpack("<12H", _bytes(t, s[0xDB4214][1], "old"))
        self.assertEqual((new[0], new[2], new[6], new[8]), (513, 2340, 513, 2340))
        self.assertEqual((new[4] & 0xFF, new[4] >> 8, new[5]), (1, 3, 1), "a line is 513 + 1/3 units")
        self.assertEqual((old[0], old[2]), (492, 2440), "stock 0x820")
        self.assertEqual((new[0] * 3 + 1) * new[2], 525 * 2288 * 3, "FF HD's 59.94p frame time")
        reads = [struct.unpack_from("<H", _bytes(t, s[a][1], "new"), 0x2A0)[0] + 1 for a in (0xD13EE0, 0xD14A98)]
        self.assertEqual(reads, [2302, 2302])
        self.assertGreater(new[2], reads[0])
        self.assertLess(2288, reads[0], "FF HD's own row count is too short for the full-height records")

    def test_mp_header(self):
        t = MP_H.read_text(encoding="ascii")
        self.assertIn('#define MP_DESIGN "ogfile2560_60p_a7r5_v1"', t)
        self.assertIn("#define MP_MAX 128", t)
        av = t.split("mp_av[] = {")[1].split("};")[0]
        lm = t.split("mp_lm[] = {")[1].split("};")[0]
        self.assertEqual(len(re.findall(r"\{ 0x[0-9a-f]+, \d+, 1,", av)), 90)
        self.assertEqual(len(re.findall(r"\{ 0x[0-9a-f]+, \d+, 1,", lm)), 0)
        # the prerequisite guards: L19's per-format bytes (unit-type row 3 and clip-format row 1, the four comb heights 2560)
        self.assertIn("{ 0x38cee4, 16, 0, { 0x86, 0x04", av)
        self.assertIn("{ 0x38adec, 12, 0, { 0x00, 0x0f, 0x00, 0x00, 0x00, 0x0a", av)
        self.assertEqual(len(re.findall(r"\{ 0x2d1[0-9a-f]+, 2, 0, \{ 0x00, 0x0a,", lm)), 4)

    def test_encmem_header_is_one_word_guarded_by_the_encoder_steps_row(self):
        rows = re.findall(r"\{ (0x[0-9a-f]+), (\d+), (\d), \{ ([^}]*) \}, \{ ([^}]*) \} \}", ENC_H.read_text(encoding="ascii").split("mp_lm[]")[0])
        got = [(int(a, 16), int(n), int(k), bytes(int(x, 16) for x in s.split(","))[:int(n)], bytes(int(x, 16) for x in c.split(","))[:int(n)])
               for a, n, k, s, c in rows]
        ids = lambda *v: struct.pack("<%dI" % len(v), *v)
        self.assertEqual([g[:4] for g in got], [(0x38CED4, 16, 0, ids(0x486, 0x474, 0x477, 0x47A)), (0x38CEE4, 4, 0, ids(0x486)),
                                                (0x38CEE8, 4, 1, ids(0x474)), (0x38CEEC, 8, 0, ids(0x477, 0x47A))])
        self.assertEqual(got[2][4], ids(0x486))

    def test_build_recipe(self):
        t = (LIBS / "build_a7r5_write.sh").read_text()
        self.assertIn("'-DSITES_H=\"expected_sites_og60_a7r5_v6.h\"' '-DDESIGN_LABEL=\"og60_a7r5_v6\"' \"${SENSOR[@]}\" readcheck.c \"$SEN\" -o \"$H/libJit_a7r5_m$L.so\"", t)
        self.assertIn("'-DMP_H=\"expected_mp_ogfile2560_60p_a7r5_v1.h\"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o \"$H/libJit_a7r5_o$L.so\"", t)
        self.assertIn("'-DMP_H=\"expected_mp_encmem_a7r5_v1.h\"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o \"$H/libJit_a7r5_h$L.so\"", t)
        names = re.search(r"^for N in ([^;]*); do echo", t, re.M).group(1).split()
        self.assertEqual(len(names), len({n.lower() for n in names}), "each library written once")
        self.assertFalse(set(names) - set(a7r5_run.WRITE_STEPS))
        self.assertIn("H36 H37 H38 m5 m6 o19 o20 h19 h20", t)

    def test_plans(self):
        self.assertEqual(_plan("og60")[1], ["m5", "o19"])
        self.assertEqual(_plan("og60-putback")[1], ["o20", "m6"])
        self.assertEqual(_plan("hs422")[1], ["h19"])
        self.assertEqual(_plan("hs422-putback")[1], ["h20"])
        rc, steps, out = _plan("apply", *ALL, "--hs422")
        self.assertEqual((rc, steps), (0, RAN), out)
        rc, steps, out = _plan("putback", *ALL, "--hs422")
        self.assertEqual(steps, ["Q20", "K20", "O38", "S17", "J20", "h20", "o20", "M20", "L17", "m6", "C17", "R6"], out)
        rc, steps, out = _plan("apply", *ALL)
        self.assertEqual(steps, [k for k in RAN if k != "h19"], out)
        rc, steps, out = _plan("apply", "--full-window", "--dsq", "--og60", "--rate30", "--big6")
        self.assertEqual(steps, ["check", "R5", "C16", "m5", "L16", "M19", "o19", "J19", "S16", "O37", "G37"], out)
        rc, steps, out = _plan("apply", "--og60", "--no-meta", "--no-screen")
        self.assertEqual(steps, ["check", "L5", "m5", "L16", "N19", "o19", "I19"], out)
        rc, steps, out = _plan("putback", "--og60")
        self.assertEqual(steps, ["S17", "J20", "o20", "M20", "L17", "m6", "L6"], out)
        rc, steps, out = _plan("apply", "--full-window", "--dsq")
        self.assertEqual(steps, OPEN_GATE_FULL, "without --og60 the package is unchanged")
        rc, steps, out = _plan("putback", "--full-window", "--dsq")
        self.assertEqual(steps, OPEN_GATE_FULL_PUTBACK)

    def test_texts(self):
        rc, steps, out = _plan("apply", *ALL, "--hs422")
        for line in ("XAVC HS 4K, 59.94p (NTSC), 4:2:2 10-bit, with --hs422: the combination that ran", "change NO setting",
                     "Not XAVC HS 4K 4:2:2 10-bit without --hs422", "Not XAVC S-I 4K", "CHECK THE FRAMING", "og60-putback undoes them",
                     "a 6 min 20 s", "Not tested: 50p (PAL)", "Movie file error", "refuses while it is applied"):
            self.assertIn(line, out)

    def test_alone_has_no_open_gate_check(self):
        for what in ("og60", "hs422"):
            rc, steps, out = _plan(what)
            self.assertEqual(rc, 0, out)
            self.assertNotIn("0. check", out, "the libraries guard themselves; the open-gate check would say NOT READY on an applied open gate")

    def test_live_texts_up_to_the_firmware_question(self):
        out = _live("apply", *ALL, "--hs422")
        self.assertIn("has run on an A7R V 4.00 as it is (2026-12-16 / 17", out)
        self.assertIn("Tested there: XAVC HS 4K 4:2:2 10-bit 200M at 59.94p (NTSC)", out)
        self.assertNotIn("NOT YET RUN", out)
        self.assertIn("NOT YET RUN ON AN A7R V IN THIS COMBINATION", _live("apply", *ALL))
        self.assertIn("m5 / m6 check", _live("og60"))
        self.assertIn("The encoder memory step alone (h19)", _live("hs422"))
        self.assertIn("The encoder memory step alone (h20)", _live("hs422-putback"))

    def test_launchers(self):
        h = hashlib.sha256((CT6 / "a7r5_apply.py").read_bytes()).hexdigest()[:12]
        pin = lambda k: (a7r5_run.PINS[k][1] if k == "check" else a7r5_run.WRITE_STEPS[k][1])[:8]
        back = ["Q20", "K20", "O38", "S17", "J20", "h20", "o20", "M20", "L17", "m6", "C17", "R6"]
        for kind, steps in (("apply", RAN), ("putback", back)):
            banner = "a7r5_apply.py %s %s --hs422 (%s); %s" % (kind, " ".join(ALL), h, " ".join("%s %s" % (k, pin(k)) for k in steps))
            self.assertEqual(_plan(kind, *ALL, "--hs422")[1], steps)
            for path in ("linux/open_gate_60p_%s.sh", "macos/open_gate_60p_%s.command", "windows/open_gate_60p_%s.cmd"):
                t = (ROOT / (path % kind)).read_bytes().decode("utf8")
                self.assertIn(banner, t, path % kind)
                self.assertEqual(t.count(" ".join(ALL) + " --hs422"), 2, path % kind)   # the banner and the command line
                self.assertEqual(path.endswith(".cmd"), "\r\n" in t, path % kind)

    def test_misuse_refused(self):
        for args in (("fullwin", "--og60"), ("dsq", "--og60"), ("og60", "--og60"), ("apply", "--hs422"), ("hs422", "--hs422"),
                     ("og60", "--hs422"), ("fullwin", "--hs422")):
            rc, steps, out = _plan(*args)
            self.assertNotEqual(rc, 0, args)
            self.assertIn("Nothing was sent", out)


@unittest.skipUnless(FW, "needs the stock 4.00 cpapp-b.bin, av-cam.bin and libmpr.so (A7RV_FW)")
@unittest.skipUnless(importlib.util.find_spec("unicorn"), "needs unicorn")
class Og60LibraryTests(unittest.TestCase):
    def test_libraries_on_a_model_camera(self):
        r = subprocess.run([sys.executable, "-I", "-B", str(EMU), str(FW["cpapp-b.bin"]), str(FW["av-cam.bin"]), str(FW["libmpr.so"]), str(CT6)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])
        self.assertIn("89 passed, 0 failed", r.stdout)
        m = r.stdout.split("== m5 / m6")[1].split("== o19")[0]
        self.assertEqual(m.count("PASS"), 32, m)
        for line in ("m5 and R5 share no byte", "m5 and C16 share no byte", "60 Hz stock: m5 DONE, memory = stock + the design exactly",
                     "50 Hz: m6 DONE, memory = stock byte for byte", "60 Hz on R5 + C16: m5 DONE, only its own bytes change"):
            self.assertIn("PASS  " + line, m)
        self.assertEqual(r.stdout.split("== o19 / o20")[1].split("== h19")[0].count("PASS"), 17)
        self.assertEqual(r.stdout.split("== h19 / h20")[1].count("PASS"), 40)


if __name__ == "__main__":
    unittest.main()
