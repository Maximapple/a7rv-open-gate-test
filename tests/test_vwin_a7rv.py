# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Offline tests for the full-height fine window (A7R V 4.00): vwin_a7r5_v2, C16 (apply) / C17 (put back), helper/readcheck.c levels
16/17 with -DWORDS_H="expected_words_vwin_a7r5_v2.h". It rides apply/putback as --full-window (real rows R5/R6 by default).

  python -I -m unittest tests/test_vwin_a7rv.py -v

Without firmware: the pins, the level numbers and the steps a7r5_apply.py plans. With the stock 4.00 cpapp-b.bin (A7RV_CPAPP, or AL's
work/extracted tree): every word's from-bytes and every guard against the coprocessor image as L5 (and R5) leave it, and (with unicorn)
the real C16/C17 libraries on a model coprocessor: C16 on L5 / R5 DONE with only column 11's cells of matrix rows 2-8 changed (flags 5,
start 73, size 1595, blocks 0/33), again NOTHING TO DO, C17 back to L5 / R5 byte for byte; C16 on a stock camera refused; a lost
write undone. libsencore.so is not needed: the model answers its three imports.

Also run on an A7R V 4.00 (2026-12-08/09): apply --full-window (R5 + C16) records 3840x2560 with no bottom band; putback returns READY.
"""
import hashlib
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402

try:
    import _emu_a7rv as E  # noqa: E402
    HAVE_UNICORN = True
except ImportError:
    HAVE_UNICORN = False
    E = None

HELPER, LIBS = CT6 / "helper", CT6 / "helper_a7r5"
WORDS_H = HELPER / "expected_words_vwin_a7r5_v2.h"
CPAPP_SHA = "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8"
CP_BASE = 0x108000
MATRIX, ROW = 0x11024B4, 0x18                                   # the sensor register matrix: rows of 0x18 bytes, column c at +4 + c
COL11 = [MATRIX + r * ROW + 4 + 11 for r in range(2, 9)]       # regs 0x05, 0x06, 0x07, 0x08, 0x09, 0x0e, 0x10 of column 11


def _find_cpapp():
    cands = []
    if os.environ.get("A7RV_CPAPP"):
        cands.append(Path(os.environ["A7RV_CPAPP"]))
    cands += [ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha8/cpapp-b.bin"]
    for p in cands:
        if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == CPAPP_SHA:
            return p
    return None


CPAPP = _find_cpapp()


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


class FullWindowWiringTests(unittest.TestCase):
    """No firmware needed."""

    def test_libraries_are_the_pinned_ones(self):
        for k in ("C16", "C17"):
            name, sha, _ = a7r5_run.WRITE_STEPS[k]
            self.assertEqual(name, "libJit_a7r5_%s.so" % k)
            self.assertEqual(hashlib.sha256((LIBS / name).read_bytes()).hexdigest(), sha, k)
            self.assertEqual(a7r5_run.PINS[k], (name, sha))
            self.assertIn(b"vwin_a7r5_v2", (LIBS / name).read_bytes(), "%s names its design" % k)

    def test_levels(self):
        lv = a7r5_run.LEVELS
        self.assertEqual((lv["C16"], lv["C17"]), (3016, 3017))
        self.assertEqual(len(set(lv.values())), len(lv), "every step runs as its own level number")
        for k, v in lv.items():
            if k not in ("C16", "C17"):
                self.assertFalse(3000 <= v < 3100, "%s (%d) is inside C's range" % (k, v))

    def test_header(self):
        t = WORDS_H.read_text(encoding="utf8")
        self.assertIn('#define WORDS_DESIGN "vwin_a7r5_v2"', t)
        words, guards = E.parse_words(WORDS_H) if E else (None, None)
        if words is None:
            self.skipTest("unicorn not installed (the header parser lives with the harness)")
        self.assertEqual(len(words), 5)
        self.assertEqual(len(guards), 13)
        for a, o, n in words:
            self.assertEqual(a % 4, 0)
            self.assertNotEqual(o, n)
            changed = [a + i for i in range(4) if o[i] != n[i]]
            self.assertTrue(changed and all(x in COL11 for x in changed), "word %#x changes only column-11 cells" % a)

    def test_apply_names(self):
        self.assertEqual(a7r5_apply.STEPS["fullwin"], ("C16",))
        self.assertEqual(a7r5_apply.STEPS["fullwin-putback"], ("C17",))

    def test_full_window_plans(self):
        rc, ap, out = _plan("apply", "--full-window")
        self.assertEqual(rc, 0, out[-800:])
        self.assertEqual(ap[0], "check")
        self.assertIn("R5", ap, "real rows is the default with --full-window")
        self.assertNotIn("L5", ap)
        self.assertEqual(ap.index("C16"), ap.index("R5") + 1, "C16 straight after R5")
        rc, pb, out = _plan("putback", "--full-window")
        self.assertEqual(rc, 0, out[-800:])
        self.assertIn("R6", pb)
        self.assertEqual(pb.index("C17") + 1, pb.index("R6"), "C17 straight before R6")
        rc, ap, out = _plan("apply", "--full-window", "--no-real-rows")
        self.assertEqual(rc, 0, out[-800:])
        self.assertEqual(ap.index("C16"), ap.index("L5") + 1)
        self.assertNotIn("R5", ap)
        rc, pb, out = _plan("putback", "--full-window", "--no-real-rows")
        self.assertEqual(rc, 0, out[-800:])
        self.assertEqual(pb.index("C17") + 1, pb.index("L6"))
        rc, ap, out = _plan("apply")
        self.assertEqual(rc, 0, out[-800:])
        self.assertNotIn("C16", ap, "plain apply is unchanged")
        self.assertIn("L5", ap)

    def test_misuse_refused(self):
        for args in (("screen", "--full-window"), ("apply", "--no-real-rows"), ("apply", "--full-window", "--real-rows", "--no-real-rows")):
            rc, steps, out = _plan(*args)
            self.assertNotEqual(rc, 0, "%s must be refused" % " ".join(args))


@unittest.skipUnless(CPAPP is not None, "the stock A7R V 4.00 cpapp-b.bin is not available (A7RV_CPAPP)")
@unittest.skipUnless(HAVE_UNICORN, "unicorn not installed")
class FullWindowFirmwareTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        img = CPAPP.read_bytes()
        cls.stock = E.coprocessor(img)
        cls.L5 = E.with_sites(cls.stock, E.parse_sites(HELPER / "expected_sites_ogsq_a7r5_v1.h"))
        cls.R5 = E.with_sites(cls.stock, E.parse_sites(HELPER / "expected_sites_ogh2560_a7r5_v1.h"))
        cls.words, cls.guards = E.parse_words(WORDS_H)
        cls.ap = (LIBS / "libJit_a7r5_C16.so").read_bytes()
        cls.pb = (LIBS / "libJit_a7r5_C17.so").read_bytes()

    def _at(self, mem, a, n):
        return bytes(mem[a - CP_BASE:a - CP_BASE + n])

    def test_words_and_guards_hold_L5s_bytes(self):
        for base in (self.L5, self.R5):
            for a, o, n in self.words:
                self.assertEqual(self._at(base, a, 4), o, "word %#x: from-bytes = the L5/R5 state" % a)
            for a, g in self.guards:
                self.assertEqual(self._at(base, a, len(g)), g, "guard %#x" % a)
        self.assertTrue(any(self._at(self.stock, a, 4) != o for a, o, n in self.words), "the from-state is L5's, not stock")

    def _col11(self, mem):
        c = [mem[a - CP_BASE] for a in COL11]
        return c[0], c[1] | c[2] << 8, c[3] | c[4] << 8, c[5], c[6]

    def _check(self, base):
        m = bytearray(base)
        r, t, oc = E.run_words(self.ap, m, self.words)
        self.assertEqual((oc, r.violations), ("DONE", []), t[-600:])
        changed = [CP_BASE + i for i in range(len(m)) if m[i] != base[i]]
        self.assertTrue(changed and all(a in COL11 for a in changed), "only column-11 cells of rows 2-8 change")
        self.assertEqual(self._col11(m), (5, 73, 1595, 0, 33), "flags 5, start 73, size 1595, blocks 0/33")
        self.assertIn("vwin_a7r5_v2", t)
        self.assertEqual(sorted(r.imports), ["_Z8dmm_freej", "_Z9dmm_allocjPj", "sen_dma_transfer"])
        applied = bytearray(m)
        r, t, oc = E.run_words(self.ap, m, self.words)
        self.assertEqual(oc, "NOTHING TO DO", t[-600:])
        self.assertEqual(m, applied)
        r, t, oc = E.run_words(self.pb, m, self.words)
        self.assertEqual((oc, r.violations), ("DONE", []), t[-600:])
        self.assertEqual(m, base, "C17 puts back byte for byte")
        r, t, oc = E.run_words(self.pb, m, self.words)
        self.assertEqual(oc, "NOTHING TO DO", t[-600:])
        self.assertEqual(m, base)
        return applied

    def test_c16_c17_on_L5(self):
        self._check(self.L5)

    def test_c16_c17_on_R5_same_bytes_as_on_L5(self):
        on_r5 = self._check(self.R5)
        on_l5 = bytearray(self.L5)
        E.run_words(self.ap, on_l5, self.words)
        self.assertEqual([(i, on_r5[i]) for i in range(len(on_r5)) if on_r5[i] != self.R5[i]],
                         [(i, on_l5[i]) for i in range(len(on_l5)) if on_l5[i] != self.L5[i]])

    def test_c16_on_a_stock_camera_is_refused(self):
        m = bytearray(self.stock)
        r, t, oc = E.run_words(self.ap, m, self.words)
        self.assertEqual(oc, "NOTHING WRITTEN", t[-600:])
        self.assertEqual(m, self.stock)

    def test_foreign_cell_and_lost_write(self):
        m = bytearray(self.L5)
        m[0x110250B - CP_BASE] ^= 0x10                                  # a foreign fine-window start byte
        before = bytearray(m)
        r, t, oc = E.run_words(self.ap, m, self.words)
        self.assertEqual(oc, "NOTHING WRITTEN", t[-600:])
        self.assertEqual(m, before)
        m = bytearray(self.L5)
        r, t, oc = E.run_words(self.ap, m, self.words, lose_write=len(self.words))
        self.assertEqual((oc, r.violations), ("NOT DONE (everything put back)", []), t[-600:])
        self.assertEqual(m, self.L5)

    def test_r6_l6_refuse_while_c16_is_in_place(self):
        """Static: the put back order matters (C17 before R6/L6)."""
        for base, hdr in ((self.L5, "expected_sites_ogsq_a7r5_v1.h"), (self.R5, "expected_sites_ogh2560_a7r5_v1.h")):
            sites = E.parse_sites(HELPER / hdr)
            m = bytearray(base)
            E.run_words(self.ap, m, self.words)
            self.assertTrue(any(m[a - CP_BASE:a - CP_BASE + len(n)] != n for a, (o, n) in sites.items()),
                            "%s's put back sees C16's cells as foreign" % hdr)


if __name__ == "__main__":
    unittest.main()
