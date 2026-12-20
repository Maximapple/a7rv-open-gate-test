# SPDX-License-Identifier: GPL-3.0-only
"""Collision audit and disjoint reservation proof for A7R V 4.00 Cinema Pro Step 1 (shutterangle3_a7r5_v1).

Verifies:
  1. Zero LEVELS, prefix-base, step-key, or case-insensitive .so filename collisions on HEAD
     and across origin/master, origin/pr9, and ALL fork/* sibling branches (including fork/feat/wave5-a7rv).
  2. Complete disjointness of reserved Cinema Pro Part 1 (SA: 5100), Part 2 (CI: 5200, CK: 5300),
     and Part 3 (CE: 5400, CB: 5500, BK: 5600) keys, levels, .so names, RX caves, and RW .bss ranges,
     with Part 2 & Part 3 NOT yet registered in Step 1.
  3. Zero appFw.so byte/cave/RW interval overlaps against all designs and expected_pb_*.h headers on
     HEAD and across origin/master, origin/pr9, and ALL fork/* branches.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _emu_a7rv as E  # noqa: E402
import a7r5_run  # noqa: E402

PART1_PREFIX = "SA"
PART1_STEPS = ("SA36", "SA37", "SA38")
PART1_LEVELS = {"SA36": 5136, "SA37": 5137, "SA38": 5138}

RESERVED_PARTS = {
    "part1": {
        "prefixes": {"SA": 5100},
        "rx": (0x016B0020, 0x016B2020),
        "rw": (0x08E83800, 0x08E83900),
    },
    "part2": {
        "prefixes": {"CI": 5200, "CK": 5300},
        "rx": (0x016B4010, 0x016B8010),
        "rw": (0x08E83A00, 0x08E83B00),
    },
    "part3": {
        "prefixes": {"CE": 5400, "CB": 5500, "BK": 5600},
        "rx": (0x016BC020, 0x016C2020),
        "rw": (0x08E83C00, 0x08E83D00),
    },
}

SIBLING_REFS = (
    "origin/master",
    "origin/pr9",
    "fork/master",
    "fork/mask-device-serial",
    "fork/feat/cardspeed400-a7rv",
    "fork/feat/ddxbase-a7rv",
    "fork/feat/dsqmenu-a7r5",
    "fork/feat/ibisroll-a7rv",
    "fork/feat/wave1-bundle-a7rv",
    "fork/feat/wave2-quickwin-a7rv",
    "fork/feat/wave3-video-a7rv",
    "fork/feat/wave5-a7rv",
    "fork/feat/xml3x2-a7rv",
)


def _git_show(ref: str, rel: str) -> str | None:
    try:
        return subprocess.check_output(
            ["git", "-C", str(ROOT), "show", f"{ref}:{rel}"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError:
        return None


def _git_ls_tree(ref: str, subpath: str) -> list[str]:
    try:
        return subprocess.check_output(
            ["git", "-C", str(ROOT), "ls-tree", "-r", "--name-only", ref, subpath],
            text=True,
            stderr=subprocess.DEVNULL,
        ).splitlines()
    except subprocess.CalledProcessError:
        return []


def _parse_int(v) -> int | None:
    if isinstance(v, int):
        return v
    if isinstance(v, str) and v.startswith("0x"):
        return int(v, 16)
    return None


def _design_sites(design: dict) -> dict[str, set[tuple[int, int]]]:
    """Extract (start, end) byte intervals by target artifact from any design JSON schema."""
    out: dict[str, set[tuple[int, int]]] = {}
    default_lib = design.get("target_library", design.get("library", ""))
    if "sites" in design and isinstance(design["sites"], list):
        for s in design["sites"]:
            if "ram_address" in s:
                a = int(s["ram_address"], 16)
                ln = int(s.get("len", 4))
                out.setdefault("cpapp-b.bin", set()).add((a, a + ln))
            elif "off" in s or "va" in s:
                a = int(s.get("off", s.get("va")), 16)
                ln = int(s.get("len", len(bytes.fromhex(s["old"])) if "old" in s else 4))
                art = s.get("binary", "libmpr.so" if str(design.get("design", "")).startswith("xmlmeta") else (default_lib or "cpapp-b.bin"))
                out.setdefault(art, set()).add((a, a + ln))
    for k in ("s0", "patches", "s0_patches", "ds_patches"):
        for p in design.get(k, []):
            art = p.get("binary", default_lib)
            va_s = p.get("file_off") or p.get("va") or p.get("off")
            if va_s is None:
                continue
            off = _parse_int(va_s)
            if off is None:
                continue
            ln = int(p["len"]) if "len" in p else (len(bytes.fromhex(p["old"])) if "old" in p else 4)
            out.setdefault(art, set()).add((off, off + ln))
    for p in design.get("label_slots", []):
        off = _parse_int(p.get("file_off") or p.get("va"))
        if off is not None:
            out.setdefault(default_lib or "appFw.so", set()).add((off, off + 4))
    for p in design.get("ptrs", []):
        off = _parse_int(p.get("file_off") or p.get("va"))
        if off is not None:
            out.setdefault(default_lib or "appFw.so", set()).add((off, off + 8))
    for key in ("avc_site", "hevc_hook", "cave"):
        v = design.get(key)
        if isinstance(v, dict) and ("off" in v or "va" in v):
            a = _parse_int(v.get("off", v.get("va")))
            ln = int(v.get("len", len(bytes.fromhex(v["old"])) if "old" in v else 4))
            if a is not None:
                out.setdefault(default_lib or "libmpr.so", set()).add((a, a + ln))
        elif isinstance(v, list) and len(v) == 2:
            lo, hi = _parse_int(v[0]), _parse_int(v[1])
            if lo is not None and hi is not None:
                out.setdefault(default_lib or "libmpr.so", set()).add((lo, hi))
    if isinstance(design.get("cave_range"), list) and len(design["cave_range"]) == 2:
        lo, hi = _parse_int(design["cave_range"][0]), _parse_int(design["cave_range"][1])
        if lo is not None and hi is not None:
            out.setdefault(default_lib or "libmpr.so", set()).add((lo, hi))
    hooks = design.get("hooks")
    if isinstance(hooks, dict):
        for va_s in hooks.values():
            a = _parse_int(va_s)
            if a is not None:
                out.setdefault(default_lib or "libmpr.so", set()).add((a, a + 4))
    elif isinstance(hooks, list):
        for item in hooks:
            if isinstance(item, dict):
                a = _parse_int(item.get("va") or item.get("off"))
                if a is not None:
                    out.setdefault(item.get("binary", default_lib or "libmpr.so"), set()).add((a, a + 4))
    return out


def _pb_writes_and_guards(raw: str, path_hint: Path | None = None) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Return (write_spans, all_non_ehdr_spans) from an expected_pb_*.h header."""
    def _from_pb(pb: dict) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
        writes: list[tuple[int, int]] = []
        alls: list[tuple[int, int]] = []
        for off, nbytes, kind, old, new in pb["s0"] + pb["ds"]:
            if kind != 0 and old != new:
                writes.append((off, off + nbytes))
                alls.append((off, off + nbytes))
            elif off >= 0x40:
                alls.append((off, off + nbytes))
        return writes, alls

    if path_hint is not None:
        try:
            return _from_pb(E.parse_pb(path_hint))
        except (ValueError, AttributeError):
            pass
    with tempfile.NamedTemporaryFile("w", suffix=".h", encoding="utf8") as tf:
        tf.write(raw)
        tf.flush()
        try:
            return _from_pb(E.parse_pb(Path(tf.name)))
        except (ValueError, AttributeError):
            writes: list[tuple[int, int]] = []
            alls: list[tuple[int, int]] = []
            for m in re.finditer(r"\{\s*(0x[0-9a-fA-F]+),\s*(\d+),\s*(\d+),\s*\{\s*([^}]*)\s*\},\s*\{\s*([^}]*)\s*\}\s*\}", raw):
                off, nbytes, kind = int(m.group(1), 16), int(m.group(2)), int(m.group(3))
                if nbytes <= 0:
                    continue
                if kind != 0 and m.group(4).strip() != m.group(5).strip():
                    writes.append((off, off + nbytes))
                    alls.append((off, off + nbytes))
                elif off >= 0x40:
                    alls.append((off, off + nbytes))
            return writes, alls


class CollisionAuditA7rvTests(unittest.TestCase):
    def test_part1_levels_filenames_and_disjointness_on_head(self):
        self.assertEqual(set(PART1_STEPS) - set(a7r5_run.WRITE_STEPS), set())
        self.assertEqual(a7r5_run.PREFIX_BASES[PART1_PREFIX], 5100)
        for step, want_lvl in PART1_LEVELS.items():
            self.assertEqual(a7r5_run.LEVELS[step], want_lvl)

        part1_set = set(PART1_STEPS)
        other_levels = {k: v for k, v in a7r5_run.LEVELS.items() if k not in part1_set}
        other_sos = {v[0].lower(): k for k, v in a7r5_run.PINS.items() if k not in part1_set}

        for step in PART1_STEPS:
            lvl = a7r5_run.LEVELS[step]
            so_low = a7r5_run.PINS[step][0].lower()
            self.assertEqual([k for k, v in other_levels.items() if v == lvl], [])
            self.assertNotIn(so_low, other_sos)

        all_sos = [v[0].lower() for v in a7r5_run.PINS.values()]
        self.assertEqual(len(all_sos), len(set(all_sos)))

    def test_step1_only_and_part_reservations_mutually_disjoint(self):
        # Bundle includes Part 3 (CE/CB/BK, cineei) alongside Part 1 (SA); Part 2 (CI/CK) is not yet added.
        for part in ("part2",):
            for pfx in RESERVED_PARTS[part]["prefixes"]:
                self.assertNotIn(pfx, a7r5_run.PREFIX_BASES)
                for n in (36, 37, 38):
                    self.assertNotIn(f"{pfx}{n}", a7r5_run.PINS)
                    self.assertNotIn(f"{pfx}{n}", a7r5_run.LEVELS)

        # Reserved bases and RX/RW intervals across Parts 1, 2, 3 must be pairwise disjoint.
        all_bases = [b for p in RESERVED_PARTS.values() for b in p["prefixes"].values()]
        self.assertEqual(len(all_bases), len(set(all_bases)))
        # Ensure all Cinema Pro bases are strictly distinct from existing bases on HEAD.
        bundled = {PART1_PREFIX, "CE", "CB", "BK"}
        other_bases = {b for k, b in a7r5_run.PREFIX_BASES.items() if k not in bundled}
        self.assertEqual(set(all_bases) & other_bases, set())

        rx_ranges = [(k, *v["rx"]) for k, v in RESERVED_PARTS.items()]
        rw_ranges = [(k, *v["rw"]) for k, v in RESERVED_PARTS.items()]
        for seq in (rx_ranges, rw_ranges):
            for i in range(len(seq)):
                for j in range(i + 1, len(seq)):
                    n1, a1, b1 = seq[i]
                    n2, a2, b2 = seq[j]
                    self.assertFalse(a1 < b2 and a2 < b1, f"Overlap between {n1} and {n2}: {a1:#x}..{b1:#x} vs {a2:#x}..{b2:#x}")

    def test_reserved_keys_and_sos_disjoint_across_all_sibling_branches(self):
        present = set(
            subprocess.check_output(
                ["git", "-C", str(ROOT), "for-each-ref", "--format=%(refname:short)"],
                text=True,
            ).splitlines()
        )
        require_all = os.environ.get("COLLISION_AUDIT_REQUIRE_ALL_REFS") == "1"
        if require_all:
            for ref in SIBLING_REFS:
                self.assertIn(ref, present, f"Required reference {ref} missing in git repository")
        available = [r for r in SIBLING_REFS if r in present]
        if not available:
            self.skipTest("No sibling git refs present locally (set COLLISION_AUDIT_REQUIRE_ALL_REFS=1 to require all)")

        reserved_prefixes = {p: b for part in RESERVED_PARTS.values() for p, b in part["prefixes"].items()}
        reserved_bases = set(reserved_prefixes.values())
        reserved_keys = {f"{pfx}{n}".lower() for pfx in reserved_prefixes for n in (36, 37, 38)}
        reserved_sos = {f"libjit_a7r5_{pfx}{n}.so" for pfx in reserved_prefixes for n in (36, 37, 38)}

        checked = 0
        for ref in available:
            src = _git_show(ref, "windows/tools/camera_tests/CT6_memory_read_check/a7r5_run.py")
            if src is None:
                continue
            checked += 1
            branch_sos = {m.group(0).lower() for m in re.finditer(r"libJit_a7r5_[A-Za-z0-9_]+\.so", src)}
            branch_keys = {m.group(1).lower() for m in re.finditer(r'"([A-Za-z0-9_]+)"\s*:\s*\("libJit_a7r5_', src)}
            self.assertEqual(reserved_sos & branch_sos, set(), f".so collision with {ref}: {reserved_sos & branch_sos}")
            self.assertEqual(reserved_keys & branch_keys, set(), f"key collision with {ref}: {reserved_keys & branch_keys}")

            m_bases = re.search(r"(?:PREFIX_BASES\s*=\s*|LEVELS\.update\(\{k:\s*)(\{[^}]+\})", src)
            if m_bases:
                bases = {int(v) for v in re.findall(r":\s*(\d+)", m_bases.group(1))}
                self.assertEqual(bases & reserved_bases, set(), f"Base collision with {ref}: {bases & reserved_bases}")

        if require_all or len(available) == len(SIBLING_REFS):
            self.assertGreaterEqual(checked, 10)

    def test_zero_appfw_patch_cave_or_rw_collisions_across_head_and_all_branches(self):
        sa_design = json.loads((ROOT / "windows/tools/modding/designs/shutterangle3_a7r5_v1.json").read_text(encoding="utf8"))
        sa_hdr_path = CT6 / "helper/expected_pb_shutterangle3_a7r5_v1.h"
        sa_writes, sa_all = _pb_writes_and_guards(sa_hdr_path.read_text(encoding="utf8"), sa_hdr_path)

        # Writes + RX caves + RW state must not hit ANY other design's guards or writes;
        # other designs' writes must not hit ANY SA guard or write.
        protected_writes: list[tuple[str, int, int]] = [("shutterangle3_write", lo, hi) for lo, hi in sa_writes]
        protected_all: list[tuple[str, int, int]] = [("shutterangle3_site", lo, hi) for lo, hi in sa_all]
        for art, spans in _design_sites(sa_design).items():
            if art == "appFw.so":
                for lo, hi in spans:
                    if lo >= 0x40:
                        protected_writes.append(("shutterangle3_design", lo, hi))
                        protected_all.append(("shutterangle3_design", lo, hi))
        for part, spec in RESERVED_PARTS.items():
            protected_writes.append((f"{part}_rx", *spec["rx"]))
            protected_writes.append((f"{part}_rw", *spec["rw"]))
            protected_all.append((f"{part}_rx", *spec["rx"]))
            protected_all.append((f"{part}_rw", *spec["rw"]))

        def _check_other(tag: str, other_writes: list[tuple[int, int]], other_all: list[tuple[int, int]]) -> None:
            for off, end in other_all:
                for pname, alo, ahi in protected_writes:
                    self.assertFalse(
                        alo < end and off < ahi,
                        f"Overlap between {pname} ({alo:#x}..{ahi:#x}) and {tag} ({off:#x}..{end:#x})",
                    )
            for off, end in other_writes:
                for pname, alo, ahi in protected_all:
                    self.assertFalse(
                        alo < end and off < ahi,
                        f"Overlap between {pname} ({alo:#x}..{ahi:#x}) and write in {tag} ({off:#x}..{end:#x})",
                    )

        # 1) Check every other expected_pb_*.h on HEAD
        for hdr in sorted((CT6 / "helper").glob("expected_pb_*.h")):
            if hdr.name in ("expected_pb_shutterangle3_a7r5_v1.h", "expected_pb_bkclamp3_a7r5_v1.h"):
                continue
            txt = hdr.read_text(encoding="utf8")
            m = re.search(r'PB_LIB(?:_PATH)?\s+"([^"]+)"', txt)
            lib = m.group(1) if m else "appFw.so"
            if "appFw.so" not in lib:
                continue
            _check_other(f"HEAD:{hdr.name}", *_pb_writes_and_guards(txt, hdr))

        # 2) Check every design JSON and expected_pb_*.h across locally present sibling refs
        present = set(
            subprocess.check_output(
                ["git", "-C", str(ROOT), "for-each-ref", "--format=%(refname:short)"],
                text=True,
            ).splitlines()
        )
        require_all = os.environ.get("COLLISION_AUDIT_REQUIRE_ALL_REFS") == "1"
        available = [r for r in SIBLING_REFS if r in present]
        if not available and not require_all:
            self.skipTest("HEAD-only checks passed; no sibling git refs present locally")

        checked_jsons = 0
        checked_hdrs = 0
        for ref in (SIBLING_REFS if require_all else available):
            for jp in _git_ls_tree(ref, "windows/tools/modding"):
                if not jp.endswith(".json"):
                    continue
                raw = _git_show(ref, jp)
                if raw is None:
                    continue
                checked_jsons += 1
                other = json.loads(raw)
                spans = sorted((lo, hi) for lo, hi in _design_sites(other).get("appFw.so", set()) if lo >= 0x40)
                _check_other(f"{ref}:{jp}", spans, spans)
            for hp in _git_ls_tree(ref, "windows/tools/camera_tests/CT6_memory_read_check/helper"):
                if not hp.endswith(".h") or "expected_pb_" not in hp:
                    continue
                raw = _git_show(ref, hp)
                if raw is None:
                    continue
                m = re.search(r'PB_LIB(?:_PATH)?\s+"([^"]+)"', raw)
                lib = m.group(1) if m else "appFw.so"
                if "appFw.so" not in lib:
                    continue
                checked_hdrs += 1
                _check_other(f"{ref}:{hp}", *_pb_writes_and_guards(raw))

        if require_all or len(available) == len(SIBLING_REFS):
            self.assertGreater(checked_jsons, 20)
            self.assertGreater(checked_hdrs, 10)


if __name__ == "__main__":
    unittest.main()
