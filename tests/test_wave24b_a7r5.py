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


class Wave24BA7rvTests(unittest.TestCase):
    def test_libs_pinned_clean_and_unique_levels(self):
        entries = [
            ("HL16", "libJit_a7r5_histlvl_apply.so", "2f63e3d0c2941ea86ab26610fdd446734cef1ebeef5204d9d9aedc4332271b3a", 0, "histlvl_a7r5_v1"),
            ("HL17", "libJit_a7r5_histlvl_putback.so", "f328a071137877e1bba08f3b9820b63f461a773c1ba94ece75b8d77212e5a5eb", 0, "histlvl_a7r5_v1"),
            ("DC16", "libJit_a7r5_lcddcal_apply.so", "432996b8e87e59092301495f83b5cff2f6b657b2b1f7b56d2b72ac8666826fde", 1, "lcddcal_a7r5_v1"),
            ("DC17", "libJit_a7r5_lcddcal_putback.so", "2b3c94cdbac83f830ee6cafc70b28794e497b98381d6fc3e1a66461f797240d0", 1, "lcddcal_a7r5_v1"),
            ("VN16", "libJit_a7r5_vnroff_apply.so", "ddc060295519f6b7ac90068e9ec4e076554774b8a0f741d5de14b46db3abe9b8", 1, "vnroff_a7r5_v1"),
            ("VN17", "libJit_a7r5_vnroff_putback.so", "1758fce8f3672a6618a09062b4b0ccb0c1defa2d74d00f8b0074049a562fe7c6", 1, "vnroff_a7r5_v1"),
        ]
        for step, fn, want_sha, want_needed, design in entries:
            b = (CT6 / "helper_a7r5" / fn).read_bytes()
            self.assertLessEqual(len(b), 65520)
            self.assertEqual(hashlib.sha256(b).hexdigest(), want_sha)
            self.assertEqual(struct.unpack_from("<H", b, 18)[0], 183)
            self.assertEqual(_dt_needed(b), want_needed)
            for tok in LEAK_TOKS:
                self.assertNotIn(tok, b)
            self.assertEqual(R.PINS[step], (fn, want_sha))
            d = json.loads((ROOT / "windows/tools/modding/designs" / f"{design}.json").read_text())
            self.assertTrue(d["ram_only"])
            self.assertIn("OFFLINE-EMULATED ONLY", d["status"])

        vals = list(R.LEVELS.values())
        self.assertEqual(len(vals), len(set(vals)))
        # Verify a7rv lcddcal cave clears hdmi32 guard 0xbef1f0 by +4 B
        dcal = json.loads((ROOT / "windows/tools/modding/designs/lcddcal_a7r5_v1.json").read_text())
        self.assertEqual(dcal["stub_bytes"], 132)
        self.assertEqual(dcal["spare_bytes"], 4)
        self.assertEqual(dcal["cave"], "0x00bef168..0x00bef1f0")

    def test_opt_in_steps(self):
        self.assertEqual(A.STEPS["histogram-level-overlay"], ("HL16",))
        self.assertEqual(A.STEPS["histogram-level-overlay-putback"], ("HL17",))
        self.assertEqual(A.STEPS["lcd-display-cal"], ("DC16",))
        self.assertEqual(A.STEPS["lcd-display-cal-putback"], ("DC17",))
        self.assertEqual(A.STEPS["video-nr-off"], ("VN16",))
        self.assertEqual(A.STEPS["video-nr-off-putback"], ("VN17",))


if __name__ == "__main__":
    unittest.main()
