"""Offline tests for ILCE-7RM5 4.00 dualbaseiso_a7r5_v1 (800 <-> 2500 toggle).

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
"""
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DESIGN_PATH = ROOT / "windows/tools/modding/designs/dualbaseiso_a7r5_v1.json"
HELPER = ROOT / "windows/tools/camera_tests/CT6_memory_read_check/helper_a7r5"
CONTRIB = ROOT / "contrib/a7r5/dualbaseiso"

EXPECTED_SHA = {
    "libJit_a7r5_q36.so": (
        17152,
        "3aac9128bae31b66b396fadac375dd486453eb10de66cbf593716f7fe526671d"
    ),
    "libJit_a7r5_q37.so": (
        18704,
        "b1743c63456e5bf801dbc4441e31f8e08d5f14eebf7d61e73de409a02b6609c0"
    ),
    "libJit_a7r5_q38.so": (
        18736,
        "f3327fc51cce5320d12d935b22aaf87b322b52608ef791e7f555be1a577ad095"
    )
}


def test_design_metadata():
    d = json.loads(DESIGN_PATH.read_text(encoding="utf8"))
    assert d["design"] == "dualbaseiso_a7r5_v1"
    assert d["build"] == "a7r5_400"
    assert d["artifact_sha256"]["appFw.so"] == "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"
    assert d["base_iso"]["low"]["iso"] == 800
    assert d["base_iso"]["high"]["iso"] == 2500
    assert len(d["patches"]) > 0


def test_pinned_helper_libs():
    for name, (sz, sha) in EXPECTED_SHA.items():
        p = HELPER / name
        assert p.is_file(), f"missing {p}"
        raw = p.read_bytes()
        assert len(raw) == sz, f"{name} size mismatch"
        assert hashlib.sha256(raw).hexdigest() == sha, f"{name} sha mismatch"


def test_zero_leaks():
    forbidden = (b"/" + b"Users/", b"." + b"paradev", b"D08D" + b"601F53D9")
    for p in (
        DESIGN_PATH,
        CONTRIB / "README.md",
        CONTRIB / "build_dualbaseiso.py",
        CONTRIB / "expected_pb_dualbaseiso_a7r5_v1.h",
        CONTRIB / "dualbaseiso_a7r5_v1.json",
        *(HELPER / n for n in EXPECTED_SHA),
    ):
        raw = p.read_bytes()
        for tok in forbidden:
            assert tok not in raw, f"leak {tok!r} in {p}"


def test_unicorn_roundtrip():
    appfw = os.environ.get("A7RV_APPFW")
    if not appfw or not Path(appfw).is_file():
        pytest.skip("set A7RV_APPFW to run live Unicorn emulation against appFw.so")
    sys.path.insert(0, str(CONTRIB))
    import build_dualbaseiso as B  # noqa: E402

    z = Path(appfw).read_bytes()
    cave_new, _, hook_specs, _, _, _ = B.build_artifacts(z)
    built = {
        f"q{lv}": (
            HELPER / f"libJit_a7r5_q{lv}.so",
            EXPECTED_SHA[f"libJit_a7r5_q{lv}.so"][1],
            EXPECTED_SHA[f"libJit_a7r5_q{lv}.so"][0],
        )
        for lv in (36, 37, 38)
    }
    log = []
    B.emu_logic(z, cave_new, hook_specs, log)
    B.emu_elf(z, built, cave_new, hook_specs, log)
    assert len(log) == 2 and all(x.startswith("PASS ") for x in log)
