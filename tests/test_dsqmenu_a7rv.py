# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""Offline tests for the De-Squeeze Display step (A7R V 4.00): dsqmenu_v7_a7r5_v3 (A36/A37/A38) and dsqmenu_v7_a7r5_v3og (O36/O37/O38),
helper/readcheck.c levels 36/37/38 with -DPB_H.

  python -I -m unittest tests/test_dsqmenu_a7rv.py -v

Without firmware: the pins, the build ids, the two headers against each other and the kit wiring. With the stock 4.00 appFw.so
(A7RV_APPFW, or AL's work/extracted tree): every guard and site's stock bytes, data words, pointers and tree containers against the
file, and (with unicorn) the real libraries run in a model im.elf process: check READY, apply DONE, check APPLIED, apply again NOTHING
TO DO, put back to stock byte for byte, check READY; refusals write nothing; a lost write is undone.

Also run on an A7R V 4.00 (2026-12-09): A36 READY, A37 DONE, menu and preview, A36 APPLIED, A38 DONE, A36 READY; O37/O38 inside
apply/putback --full-window --dsq.
"""
import hashlib
import os
import struct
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
except ImportError:                                             # unicorn not installed: the emulation tests skip
    HAVE_UNICORN = False
    E = None

HELPER, LIBS = CT6 / "helper", CT6 / "helper_a7r5"
DSQ_SRC = ROOT / "windows/tools/modding/a7r5/dsqmenu"
BUILDS = {"A": "dsqmenu_v7_a7r5_v3", "O": "dsqmenu_v7_a7r5_v3og"}
APPFW_SHA = "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"
OG_MAGIC = struct.pack("<I", 0x3233474F)                       # "OG32": the open-gate build's block header word (+60)
DATA_BIAS = 0x10000                                            # appFw.so's data segment: virtual address = file offset + 0x10000


def _find_appfw():
    cands = []
    if os.environ.get("A7RV_APPFW"):
        cands.append(Path(os.environ["A7RV_APPFW"]))
    cands += [ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha15/lib/appFw.so"]
    for p in cands:
        if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == APPFW_SHA:
            return p
    return None


APPFW = _find_appfw()


def _header(build):
    return HELPER / ("expected_pb_%s.h" % build)


def _parse(build):
    if E is not None:
        return E.parse_pb(_header(build))
    raise unittest.SkipTest("unicorn not installed (the header parser lives with the harness)")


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


class DesqueezeWiringTests(unittest.TestCase):
    """No firmware needed."""

    def test_libraries_are_the_pinned_ones(self):
        for L in BUILDS:
            for n in (36, 37, 38):
                k = "%s%d" % (L, n)
                name, sha, _ = a7r5_run.WRITE_STEPS[k]
                self.assertEqual(name, "libJit_a7r5_%s.so" % k)
                self.assertEqual(hashlib.sha256((LIBS / name).read_bytes()).hexdigest(), sha, k)
                self.assertEqual(a7r5_run.PINS[k], (name, sha))

    def test_build_ids_and_design_names(self):
        for L, build in BUILDS.items():
            t = _header(build).read_text(encoding="utf8")
            self.assertIn('#define PB_DESIGN "%s"' % build, t)
            self.assertIn('#define PB_LIB "appFw.so"', t)
            bid = t.split('#define PB_BUILD "', 1)[1].split('"', 1)[0]
            self.assertEqual(len(bid), 32)
            for n in (36, 37, 38):
                k = "%s%d" % (L, n)
                self.assertEqual(a7r5_run.DESIGN_BUILD[k], bid, k)
                lib = (LIBS / ("libJit_a7r5_%s.so" % k)).read_bytes()
                self.assertIn(bid.encode(), lib, "%s prints its design's build id" % k)
                self.assertIn((" the sites of %s in appFw.so" % build).encode(), lib, "%s names its design" % k)
            self.assertIn("%s36" % L, a7r5_run.READ_ONLY_STEPS)
            self.assertNotIn("%s37" % L, a7r5_run.READ_ONLY_STEPS)
            self.assertNotIn("%s38" % L, a7r5_run.READ_ONLY_STEPS)
        self.assertNotEqual(a7r5_run.DESIGN_BUILD["A37"], a7r5_run.DESIGN_BUILD["O37"])

    @unittest.skipUnless(HAVE_UNICORN, "unicorn not installed (the header parser lives with the harness)")
    def test_v3_and_v3og_differ_only_in_the_og_word(self):
        v3, og = _parse(BUILDS["A"]), _parse(BUILDS["O"])
        for k in ("s0", "ds", "ds_foff", "ptr", "trees"):
            self.assertEqual(v3[k], og[k], k)
        self.assertEqual(len(v3["block"]), len(og["block"]))
        self.assertEqual([i for i in range(len(v3["block"])) if v3["block"][i] != og["block"][i]], [60, 61, 62, 63])
        self.assertEqual(v3["block"][60:64], bytes(4))
        self.assertEqual(og["block"][60:64], OG_MAGIC)
        self.assertEqual(v3["block"][:4], b"DSQC")
        self.assertEqual(struct.unpack_from("<QQ", v3["block"], 8), (0, 0), "+8 / +16 are the helper's (load base, data page)")

    @unittest.skipUnless(HAVE_UNICORN, "unicorn not installed (the header parser lives with the harness)")
    def test_header_tables(self):
        d = _parse(BUILDS["A"])
        kinds = [k for _, _, k, _, _ in d["s0"]]
        self.assertEqual(len(d["s0"]), 52)
        self.assertEqual((kinds.count(0), kinds.count(1), kinds.count(2)), (2, 38, 12))
        self.assertEqual(d["s0"][0][:3], (0x0, 16, 0), "the first entry guards appFw.so's ELF header")
        self.assertEqual(d["s0"][0][3][:4], b"\x7fELF")
        self.assertEqual((len(d["ds"]), len(d["ptr"]), len(d["trees"])), (5, 9, 8))
        for va, n, k, o, c in d["s0"] + d["ds"]:
            self.assertTrue(1 <= n <= 16)
            if k == 1:
                self.assertNotEqual(o, c, "site %#x changes something" % va)
        for (va, n, k, o, c), fo in zip(d["ds"], d["ds_foff"]):
            self.assertEqual(va, fo + DATA_BIAS)
        for va, fo, ot, no in d["ptr"]:
            self.assertEqual(va, fo + DATA_BIAS)
            self.assertLess(no, len(d["block"]))
        for c, key, old, new in d["trees"]:
            self.assertNotEqual(old, new)
        self.assertEqual(len(set((c, k) for c, k, _, _ in d["trees"])), len(d["trees"]))

    def test_apply_names(self):
        want = {"dsq": ("A37",), "dsq-putback": ("A38",), "dsq-check": ("A36",),
                "dsq-og": ("O37",), "dsq-og-putback": ("O38",), "dsq-og-check": ("O36",)}
        for what, steps in want.items():
            self.assertEqual(a7r5_apply.STEPS[what], steps, what)
            rc, got, out = _plan(what)
            self.assertEqual(rc, 0, out[-800:])
            self.assertEqual(got, list(steps), "%s: alone, no open-gate check first (the library guards itself)" % what)

    def test_dsq_rides_the_full_window_package(self):
        rc, ap, out = _plan("apply", "--full-window", "--dsq")
        self.assertEqual(rc, 0, out[-800:])
        self.assertEqual(ap[0], "check")
        self.assertEqual(ap.count("O37"), 1)
        self.assertEqual(ap.index("O37"), ap.index("S16") + 1, "O37 straight after the screen step")
        self.assertNotIn("A37", ap)
        rc, pb, out = _plan("putback", "--full-window", "--dsq")
        self.assertEqual(rc, 0, out[-800:])
        self.assertEqual(pb[0], "O38", "O38 first in the put back")
        self.assertNotIn("O37", pb)
        rc, _, _ = _plan("dsq-og", "--dsq")
        self.assertNotEqual(rc, 0, "--dsq goes with apply or putback only")

    def test_levels(self):
        lv = a7r5_run.LEVELS
        for L, base in (("A", 2900), ("O", 3100)):
            for n in (36, 37, 38):
                self.assertEqual(lv["%s%d" % (L, n)], base + n)
        nums = [v for k, v in lv.items()]
        self.assertEqual(len(nums), len(set(nums)), "every step runs as its own level number")
        for k, v in lv.items():
            if k[0] not in "AO" or k[1:] not in ("36", "37", "38"):
                self.assertFalse(2900 <= v < 3000 or 3100 <= v < 3200, "%s (%d) is inside A's or O's range" % (k, v))

    def test_sources_present(self):
        for n in ("menu_a7r5.c", "pool_a7r5.h", "assemble_block_a7r5.py", "gen_pb_v3_a7r5.py", "build_dsqmenu_loader.py",
                  "dsqmenu_v7_a7r5_v2.json", "dsqmenu_v7_a7r5_v2og.json"):
            self.assertTrue((DSQ_SRC / n).is_file(), n)
        for build in BUILDS.values():
            self.assertIn("gen_pb_v3_a7r5.py", _header(build).read_text(encoding="utf8").split("\n", 1)[0])


@unittest.skipUnless(APPFW is not None, "the stock A7R V 4.00 appFw.so is not available (A7RV_APPFW)")
@unittest.skipUnless(HAVE_UNICORN, "unicorn not installed")
class DesqueezeFirmwareTests(unittest.TestCase):
    """Every guard, site, data word, pointer and tree container of both headers against the stock file."""

    @classmethod
    def setUpClass(cls):
        cls.appfw = APPFW.read_bytes()
        cls.proc = E.Proc(cls.appfw)

    def test_seg0_guards_and_sites_hold_the_files_bytes(self):
        for build in BUILDS.values():
            d = _parse(build)
            for va, n, k, o, c in d["s0"]:
                self.assertEqual(self.appfw[va:va + n], o, "%s s0 %#x (kind %d): stock bytes are the file's" % (build, va, k))

    def test_data_words_hold_the_files_bytes(self):
        for build in BUILDS.values():
            d = _parse(build)
            for (va, n, k, o, c), fo in zip(d["ds"], d["ds_foff"]):
                self.assertEqual(self.appfw[fo:fo + n], o, "%s ds %#x" % (build, va))
                self.assertIsNone(next((ro for ro in self.proc.relocs if ro < va + n and va < ro + 8), None),
                                  "%s ds %#x is not a relocated pointer" % (build, va))

    def test_pointers_are_relocations_of_their_stock_targets(self):
        for build in BUILDS.values():
            d = _parse(build)
            for va, fo, ot, no in d["ptr"]:
                self.assertEqual(self.proc.relocs.get(va), ot, "%s ptr %#x: R_AARCH64_RELATIVE to %#x" % (build, va, ot))

    def test_tree_containers_are_in_bss(self):
        rw = [(va, fs, ms) for off, va, fs, ms, fl in self.proc.segs if fl & 2]
        for build in BUILDS.values():
            for c, key, old, new in _parse(build)["trees"]:
                self.assertTrue(any(va + fs <= c and c + 0x18 <= va + ms for va, fs, ms in rw), "%s tree %#x in .bss" % (build, c))


@unittest.skipUnless(APPFW is not None, "the stock A7R V 4.00 appFw.so is not available (A7RV_APPFW)")
@unittest.skipUnless(HAVE_UNICORN, "unicorn not installed")
class DesqueezeEmulationTests(unittest.TestCase):
    """The real A/O 36/37/38 libraries in a model im.elf process (see _emu_a7rv.py)."""

    @classmethod
    def setUpClass(cls):
        cls.appfw = APPFW.read_bytes()

    def _lib(self, L, n):
        return (LIBS / ("libJit_a7r5_%s%d.so" % (L, n))).read_bytes()

    def _cycle(self, L):
        build = BUILDS[L]
        d = _parse(build)
        base = E.pb_model(self.appfw, d)

        P = base.clone()                                            # check on stock
        r, t = E.run_pb(self._lib(L, 36), P)
        self.assertEqual((E.verdict(t), r.violations, P.diff_pages(base)), ("READY", [], []), t[-600:])
        self.assertIn("build " + d["build"], t)

        P = base.clone()                                            # apply
        r, t = E.run_pb(self._lib(L, 37), P)
        self.assertEqual((E.outcome(t), r.violations), ("DONE", []), t[-800:])
        self.assertEqual(E.pb_state(P, d), {"target"}, "every site, data word, pointer and tree value is the design's")
        blocks = [(s, e) for s, e, p in P.anon if p == "r-xp"]
        datas = [(s, e) for s, e, p in P.anon if p == "rw-p" and s != E.HEAP]
        self.assertEqual((len(blocks), len(datas)), (1, 1), "one code mapping (r-x) and one data page (rw-)")
        at = blocks[0][0]
        img = P.read(at, len(d["block"]))
        self.assertEqual(img[:8] + img[24:], d["block"][:8] + d["block"][24:], "the block is the design's")
        self.assertEqual(struct.unpack_from("<QQ", img, 8), (E.APP, datas[0][0]), "+8 = appFw.so's load base, +16 = the data page")
        for va, fo, ot, no in d["ptr"]:
            self.assertEqual(struct.unpack("<Q", P.read(E.APP + va, 8))[0], at + no, "ptr %#x = block + %#x" % (va, no))
        for va, n, k, o, c in d["s0"]:
            if k == 2:
                self.assertEqual(P.read(E.APP + va, n), o, "label slot %#x untouched (the block writes it at run time)" % va)
        applied = P

        P = applied.clone()                                         # check after apply
        r, t = E.run_pb(self._lib(L, 36), P)
        self.assertEqual((E.verdict(t), r.violations, P.diff_pages(applied)), ("APPLIED", [], []), t[-600:])

        P = applied.clone()                                         # apply again
        r, t = E.run_pb(self._lib(L, 37), P)
        self.assertEqual(E.outcome(t), "NOTHING TO DO", t[-600:])
        self.assertEqual((P.diff_pages(applied), len(P.anon)), ([], len(applied.anon)), "no second block")

        P = applied.clone()                                         # put back
        r, t = E.run_pb(self._lib(L, 38), P)
        self.assertEqual((E.outcome(t), r.violations), ("DONE", []), t[-800:])
        self.assertEqual(P.diff_pages(base), [], "appFw.so byte for byte stock")
        self.assertEqual(E.pb_state(P, d), {"stock"}, "pointers and tree values stock")
        r, t = E.run_pb(self._lib(L, 36), P)
        self.assertEqual(E.verdict(t), "READY", t[-600:])

        P = base.clone()                                            # put back with nothing applied
        r, t = E.run_pb(self._lib(L, 38), P)
        self.assertIn(E.outcome(t), ("NOTHING TO DO",), t[-600:])
        self.assertEqual(P.diff_pages(base), [])
        return d, base, applied

    def test_a_dsqmenu_v3_cycle(self):
        self._cycle("A")

    def test_o_dsqmenu_v3og_cycle(self):
        self._cycle("O")

    def test_refusals_write_nothing(self):
        d = _parse(BUILDS["A"])
        base = E.pb_model(self.appfw, d)
        guard = next(s for s in d["s0"] if s[2] == 0 and s[0] != 0)
        site = next(s for s in d["s0"] if s[2] == 1)
        c, key = d["trees"][0][:2]
        cases = (("a guard not as in the file", lambda Q: Q.write(E.APP + guard[0], bytes(b ^ 0xFF for b in guard[3]))),
                 ("a foreign byte at a site", lambda Q: Q.write(E.APP + site[0], bytes([site[3][0] ^ 0x5A]))),
                 ("a tree value moved by someone else", lambda Q: Q.write(Q.tree_node(c, key) + 0x24, struct.pack("<i", 5))),
                 ("a pointer holding a foreign target", lambda Q: Q.write(E.APP + d["ptr"][1][0], struct.pack("<Q", E.APP + 0x1000))))
        for L in BUILDS:
            for name, mut in cases:
                P = base.clone()
                mut(P)
                before = P.clone()
                r, t = E.run_pb(self._lib(L, 37), P)
                self.assertEqual(E.outcome(t), "NOTHING WRITTEN", "%s37, %s: %s" % (L, name, t[-400:]))
                self.assertEqual((P.diff_pages(before), len(P.anon)), ([], len(before.anon)), "%s37, %s: nothing written, no block" % (L, name))

    def test_a_lost_write_is_undone(self):
        d = _parse(BUILDS["A"])
        base = E.pb_model(self.appfw, d)
        for n in (1, 20, 45):
            P = base.clone()
            r, t = E.run_pb(self._lib("A", 37), P, lose_write=n)
            self.assertEqual(E.outcome(t), "NOT DONE (everything put back)", "write %d lost: %s" % (n, t[-400:]))
            self.assertEqual(P.diff_pages(base), [], "write %d lost: appFw.so stock again" % n)
        P = base.clone()
        r, t = E.run_pb(self._lib("A", 37), P, fail_mmap=True)
        self.assertEqual(E.outcome(t), "NOT DONE (everything put back)", t[-400:])
        self.assertEqual(P.diff_pages(base), [])

    def test_v3_and_v3og_never_stack(self):
        d = _parse(BUILDS["A"])
        base = E.pb_model(self.appfw, d)
        P = base.clone()
        r, t = E.run_pb(self._lib("A", 37), P)
        self.assertEqual(E.outcome(t), "DONE")
        before = P.clone()
        r, t = E.run_pb(self._lib("O", 37), P)
        self.assertNotIn(E.outcome(t), ("DONE",), "O37 does not go on top of A37 (its pointers hold another block)")
        self.assertEqual(P.diff_pages(before), [], "O37 on A37's state writes nothing")


if __name__ == "__main__":
    unittest.main()
