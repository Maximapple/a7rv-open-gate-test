import hashlib
import json
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
import a7r5_apply as A
import a7r5_run as R

LEAK_TOKS = (b"/Us" + b"ers/", b".par" + b"adev", b"D08D60" + b"1F53D9")


def _dt_needed(so_bytes: bytes) -> int:
    e_phoff = struct.unpack_from("<Q", so_bytes, 0x20)[0]
    e_phentsize, e_phnum = struct.unpack_from("<HH", so_bytes, 0x36)
    needed = 0
    for i in range(e_phnum):
        pt, _, po, _, _, fs, _, _ = struct.unpack_from("<IIQQQQQQ", so_bytes, e_phoff + i * e_phentsize)
        if pt == 2:
            for off in range(po, po + fs, 16):
                tag, _ = struct.unpack_from("<qQ", so_bytes, off)
                if tag == 0:
                    break
                if tag == 1:
                    needed += 1
    return needed


class Wave28FA7r5Tests(unittest.TestCase):
    def test_rt300_pinned_clean_and_wired(self):
        entries = [
            ("RT16", "libJit_a7r5_rt300_apply.so", "986e82a460f37eeef15485f0c7f1b5059748766f8e5719efcd86ade0800e28b1", 0),
            ("RT17", "libJit_a7r5_rt300_putback.so", "3eb3a212503574a07b538bde409ab1a1246ce915da7df957fb0e8dfdf6713887", 0),
        ]
        for step, fn, want_sha, want_needed in entries:
            b = (CT6 / "helper_a7r5" / fn).read_bytes()
            self.assertLessEqual(len(b), 65520)
            self.assertEqual(hashlib.sha256(b).hexdigest(), want_sha)
            self.assertEqual(struct.unpack_from("<H", b, 18)[0], 183)
            self.assertEqual(_dt_needed(b), want_needed)
            for tok in LEAK_TOKS:
                self.assertNotIn(tok, b)
            self.assertEqual(R.WRITE_STEPS[step][:2], (fn, want_sha))
            self.assertEqual(R.PINS[step], (fn, want_sha))
        self.assertEqual(R.LEVELS["RT16"], 8516)
        self.assertEqual(R.LEVELS["RT17"], 8517)
        self.assertEqual(R.STEP_LEVEL_NUM["RT16"], "8516")
        self.assertEqual(R.STEP_LEVEL_NUM["RT17"], "8517")
        vals = list(R.LEVELS.values())
        self.assertEqual(len(vals), len(set(vals)))
        self.assertEqual(A.STEPS["og-remaintime-300m"], ("RT16",))
        self.assertEqual(A.STEPS["og-remaintime-300m-putback"], ("RT17",))
        d = json.loads((ROOT / "windows/tools/modding/designs/og_rt300_a7r5_v1.json").read_text())
        self.assertTrue(d["ram_only"])
        self.assertIn("OFFLINE-EMULATED ONLY", d["status"])
        self.assertIn("hbr_a7r5_v1", d["note"])
        self.assertEqual(d["sites"], d["writes"])


if __name__ == "__main__":
    unittest.main()
