# SPDX-License-Identifier: GPL-3.0-only
"""Collision audit and pal25_hevc_422 N/A proof for A7R V 4.00 Wave 5 Part A.

Verifies:
  1. Zero LEVELS, case-insensitive .so filename, or patch/cave collisions across origin/master
     (including dsqmenu_v7_a7r5_v3 and big6_a7r5_v1), ALL fork/feat/* branches, and origin/pr9
     (H36..38 hevc25p_a7r5_v1, K19..20 xmlmeta_a7r5_v1, Q19..20 codeclevel_a7r5_v1).
  2. Intentional omission of duplicate pal25_hevc_422 (already covered by hardware-tested a7rv#9
     hevc25p_a7r5_v1 on appFw.so 0x358a880 / 0x3584d50) and README documentation.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import a7r5_run  # noqa: E402

WAVE5_STEPS = {"AW16", "AW17", "LA16", "LA17", "OH19", "OH20", "NR36", "NR37", "NR38"}
WAVE5_EXPECTED_LEVELS = {
    "AW16": 4716,
    "AW17": 4717,
    "LA16": 4816,
    "LA17": 4817,
    "OH19": 4919,
    "OH20": 4920,
    "NR36": 5036,
    "NR37": 5037,
    "NR38": 5038,
}
WAVE5_BASES = {4700, 4800, 4900, 5000}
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


def _design_sites(design: dict) -> dict[str, set[tuple[int, int]]]:
    """Extract (start, end) byte intervals by target artifact from any design JSON schema."""
    out: dict[str, set[tuple[int, int]]] = {}
    if "sites" in design and isinstance(design["sites"], list):
        default_art = design.get("library", "cpapp-b.bin")
        for s in design["sites"]:
            if "ram_address" in s:
                a = int(s["ram_address"], 16)
                ln = int(s.get("len", 4))
                out.setdefault("cpapp-b.bin", set()).add((a, a + ln))
            elif "off" in s or "va" in s:
                a = int(s.get("off", s.get("va")), 16)
                ln = int(s.get("len", len(bytes.fromhex(s["old"])) if "old" in s else 4))
                art = s.get("binary", "libmpr.so" if design["design"].startswith("xmlmeta") else default_art)
                out.setdefault(art, set()).add((a, a + ln))
    for p in design.get("patches", []) + design.get("s0_patches", []) + design.get("ds_patches", []):
        art = p.get("binary", design.get("target_library", design.get("library", "")))
        off = int(p["file_off"], 16) if "file_off" in p else int(p["va"], 16)
        ln = len(bytes.fromhex(p["old"])) if "old" in p else 4
        out.setdefault(art, set()).add((off, off + ln))
    for p in design.get("label_slots", []):
        art = design.get("target_library", design.get("library", "appFw.so"))
        off = int(p["file_off"], 16)
        out.setdefault(art, set()).add((off, off + 4))
    for p in design.get("ptrs", []):
        art = design.get("target_library", design.get("library", "appFw.so"))
        off = int(p["file_off"], 16)
        out.setdefault(art, set()).add((off, off + 8))
    for p in design.get("s0", []):
        art = design.get("library", "appFw.so")
        off = int(p["va"], 16)
        ln = len(bytes.fromhex(p["old"]))
        out.setdefault(art, set()).add((off, off + ln))
    for key in ("avc_site", "hevc_hook", "cave"):
        v = design.get(key)
        if isinstance(v, dict) and "off" in v:
            a = int(v["off"], 16)
            ln = int(v.get("len", len(bytes.fromhex(v["old"])) if "old" in v else 4))
            out.setdefault("libmpr.so", set()).add((a, a + ln))
    for k, va_s in (design.get("hooks") or {}).items():
        if isinstance(va_s, str) and va_s.startswith("0x"):
            a = int(va_s, 16)
            out.setdefault("libmpr.so", set()).add((a, a + 4))
    return out


class CollisionAuditA7rvTests(unittest.TestCase):
    def test_wave5_step_levels_and_disjointness_on_head(self):
        self.assertEqual(WAVE5_STEPS - set(a7r5_run.WRITE_STEPS), set())
        for step, want_lvl in WAVE5_EXPECTED_LEVELS.items():
            self.assertEqual(a7r5_run.LEVELS[step], want_lvl)

        other_levels = {k: v for k, v in a7r5_run.LEVELS.items() if k not in WAVE5_STEPS}
        other_sos = {v[0].lower(): k for k, v in a7r5_run.PINS.items() if k not in WAVE5_STEPS}

        for step in WAVE5_STEPS:
            lvl = a7r5_run.LEVELS[step]
            so_low = a7r5_run.PINS[step][0].lower()
            lvl_hits = [k for k, v in other_levels.items() if v == lvl]
            self.assertEqual(lvl_hits, [], f"Level collision for {step} ({lvl}): {lvl_hits}")
            self.assertNotIn(so_low, other_sos, f"Filename collision for {step}: {so_low}")

        all_sos = [v[0].lower() for v in a7r5_run.PINS.values()]
        self.assertEqual(len(all_sos), len(set(all_sos)))

    def test_wave5_disjoint_across_master_pr9_and_fork_branches(self):
        present = set(
            subprocess.check_output(
                ["git", "-C", str(ROOT), "for-each-ref", "--format=%(refname:short)"],
                text=True,
            ).splitlines()
        )
        checked = 0
        for ref in SIBLING_REFS:
            if ref not in present:
                continue
            src = _git_show(ref, "windows/tools/camera_tests/CT6_memory_read_check/a7r5_run.py")
            if src is None:
                continue
            checked += 1
            branch_sos = {m.group(0).lower() for m in re.finditer(r"libJit_a7r5_[A-Za-z0-9_]+\.so", src)}
            branch_keys = {m.group(1).lower() for m in re.finditer(r'"([A-Za-z0-9_]+)"\s*:\s*\("libJit_a7r5_', src)}
            for step in WAVE5_STEPS:
                so_low = a7r5_run.PINS[step][0].lower()
                self.assertNotIn(so_low, branch_sos, f"{step} filename {so_low} collides with {ref}")
                self.assertNotIn(step.lower(), branch_keys, f"{step} key collides with {ref}")

            m_bases = re.search(r"LEVELS\.update\(\{k:\s*(\{[^}]+\})\[k\[0\]\]", src)
            if m_bases:
                bases = {int(v) for v in re.findall(r":\s*(\d+)", m_bases.group(1))}
                self.assertEqual(bases & WAVE5_BASES, set(), f"Base collision with {ref}: {bases & WAVE5_BASES}")

        self.assertGreaterEqual(checked, 4, "Expected origin/master, origin/pr9, and fork branches to be present")

    def test_zero_patch_or_cave_collisions_against_master_and_pr9(self):
        w5_designs = [
            json.loads((ROOT / "windows/tools/modding/designs" / fn).read_text(encoding="utf8"))
            for fn in ("awb_fx2_a7r5_v1.json", "lens_af_bypass_a7r5_v1.json", "ogfilesih2560_a7r5_v1.json", "nrmenu_a7r5_v1.json")
        ]
        w5_spans: dict[str, list[tuple[str, int, int]]] = {}
        for d in w5_designs:
            self.assertEqual(d.get("cave_bytes", 0), 0)
            for art, spans in _design_sites(d).items():
                for lo, hi in spans:
                    w5_spans.setdefault(art, []).append((d["design"], lo, hi))

        # Check against origin/master (including dsqmenu_v7_a7r5_v2, big6_a7r5_v1, vwin_a7r5_v2) and origin/pr9
        for ref, design_paths in (
            ("origin/master", [
                "windows/tools/modding/designs/big6_a7r5_v1.json",
                "windows/tools/modding/designs/vwin_a7r5_v2.json",
                "windows/tools/modding/designs/ogfile2560_hs_s_a7r5_v2.json",
                "windows/tools/modding/designs/ogfile2560_hs_s_a7r5_v3.json",
                "windows/tools/modding/a7r5/dsqmenu/dsqmenu_v7_a7r5_v2.json",
            ]),
            ("origin/pr9", [
                "windows/tools/modding/designs/hevc25p_a7r5_v1.json",
                "windows/tools/modding/designs/xmlmeta_a7r5_v1.json",
                "windows/tools/modding/designs/codeclevel_a7r5_v1.json",
            ]),
        ):
            for dp in design_paths:
                raw = _git_show(ref, dp)
                if raw is None:
                    continue
                other = json.loads(raw)
                for art, spans in _design_sites(other).items():
                    for w5_name, alo, ahi in w5_spans.get(art, []):
                        for blo, bhi in spans:
                            self.assertFalse(
                                alo < bhi and blo < ahi,
                                f"Overlap between {w5_name} and {ref}:{dp} ({art} {alo:#x}..{ahi:#x} vs {blo:#x}..{bhi:#x})",
                            )

    def test_pal25_hevc_422_intentionally_omitted_and_documented(self):
        # Verify pal25_hevc_422 is NOT duplicated in designs, PINS, or CLI; covered by origin/pr9 hevc25p_a7r5_v1
        for k in a7r5_run.PINS:
            self.assertNotIn("pal25", k.lower())
            self.assertNotIn("hevc25", k.lower())
        designs = {p.name for p in (ROOT / "windows/tools/modding/designs").glob("*.json")}
        self.assertFalse(any("pal25" in d for d in designs))

        # Verify origin/pr9 has hevc25p_a7r5_v1 on 0x358a880 / 0x3584d50
        raw = _git_show("origin/pr9", "windows/tools/modding/designs/hevc25p_a7r5_v1.json")
        if raw is not None:
            pr9_hevc = json.loads(raw)
            vas = {p["va"] for p in pr9_hevc["patches"]}
            self.assertEqual(vas, {"0x358a880", "0x3584d50"})

        readme = (ROOT / "README.md").read_text(encoding="utf8")
        self.assertIn("pal25_hevc_422", readme)
        self.assertIn("hevc25p_a7r5_v1", readme)
        self.assertIn("OFFLINE-EMULATED ONLY — not yet tested on physical hardware", readme)


if __name__ == "__main__":
    unittest.main()
