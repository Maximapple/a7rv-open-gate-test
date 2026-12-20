"""Offline tests for A7RV FX2-style AWB priority & lens-compat bypass.

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
"""
import hashlib, json, struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER = CT6 / "helper_a7r5"
DESIGNS = ROOT / "windows/tools/modding/designs"
sys.path.insert(0, str(CT6))
import a7r5_run as run_mod
import a7r5_apply as app_mod

EXPECTED = {'AW16': ('libJit_a7r5_awb97a.so', 16576, 'd4690e4ddbbff46f392e02a1a6514a6f6d977d143e40b0e083b874e5982377bc'), 'AW17': ('libJit_a7r5_awb97p.so', 16592, 'd3f7cfad4b3b3587beb352eac138bae6a09eea7d7879027e7586242e838f5410'), 'AE16': ('libJit_a7r5_awb88a.so', 16576, '7b4c0c96202c41fac67bc5e62b0c76c8bf384482e54405fa73cf3185b58d6cde'), 'AE17': ('libJit_a7r5_awb88p.so', 16592, '5b6a6236a7bd920089f6a1828ddc3182e6b2d669d5e83f1409133c26487fc0e2'), 'LC16': ('libJit_a7r5_lensca.so', 16384, '617a6ac4e853708803b5e7ab8906f847e3037522aaab0fce3bd43d74573e7df3'), 'LC17': ('libJit_a7r5_lenscp.so', 16400, 'f0fe61790d9449ba9e659ae6f7ef81a9f1fd3337de9b326996d93cbc1a3c650a')}
LEVEL_MAP = {'AW16': 7116, 'AW17': 7117, 'AE16': 7216, 'AE17': 7217, 'LC16': 7316, 'LC17': 7317}
STEPS_MAP = {'awbprio': ('AW16',), 'awbprio-putback': ('AW17',), 'awbprio-88': ('AE16',), 'awbprio-88-putback': ('AE17',), 'lenscompat': ('LC16',), 'lenscompat-putback': ('LC17',)}

def _dt_needed(raw: bytes) -> list:
    e_phoff = struct.unpack_from("<Q", raw, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", raw, 0x36)
    phs = [struct.unpack_from("<IIQQQQQQ", raw, e_phoff + k * e_phentsize) for k in range(e_phnum)]
    dyn = next(p for p in phs if p[0] == 2)
    tags, needed = {}, []
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", raw, o)
        if t == 0:
            break
        needed.append(v) if t == 1 else tags.__setitem__(t, v)
    va2off = lambda va: next(p[2] + va - p[3] for p in phs if p[0] == 1 and p[3] <= va < p[3] + p[5])
    strtab = va2off(tags[5])
    return [raw[strtab + n:raw.index(b"\0", strtab + n)].decode() for n in needed]


def test_pins_elf_and_unique_levels():
    assert len(set(k.lower() for k in run_mod.WRITE_STEPS)) == len(run_mod.WRITE_STEPS)
    assert len(set(run_mod.LEVELS.values())) == len(run_mod.LEVELS)
    for k, (fname, sz, sha) in EXPECTED.items():
        assert run_mod.WRITE_STEPS[k][:2] == (fname, sha)
        assert run_mod.LEVELS[k] == LEVEL_MAP[k]
        raw = (HELPER / fname).read_bytes()
        assert len(raw) == sz <= 65520
        assert hashlib.sha256(raw).hexdigest() == sha
        assert _dt_needed(raw) == ["libsencore.so"]
    for cmd, seq in STEPS_MAP.items():
        assert app_mod.STEPS[cmd] == seq


def test_awbprio_designs_volatile_only():
    for design in ['awbprio97_a7r5_v1', 'awbprio88_a7r5_v1']:
        d = json.loads((DESIGNS / f"{design}.json").read_text(encoding="utf8"))
        assert d["volatile_ram_only"] is True and d["in_backup_block"] is False
        assert len(d["sites"]) == 3 and len(d["guards"]) >= 2
        for s in d["sites"]:
            assert int(s["ram_address"], 16) % 4 == 0
