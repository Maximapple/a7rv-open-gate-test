import hashlib, json, struct, sys, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / 'windows/tools/camera_tests/CT6_memory_read_check'
sys.path.insert(0, str(CT6))
import a7r5_run as R
import a7r5_apply as A
class LutCustomKeysTests(unittest.TestCase):
    def test_libs_pinned_size_arch_dt_needed_and_clean(self):
        entries = [('libJit_a7r5_lutck_apply.so', 'ea0fb85e17f8aaf5bf8ab3d00a40f9b40638e49bf090a39d9869dd686814ade3', 'lutck_a7r5_v1'), ('libJit_a7r5_lutck_putback.so', 'c982d11a4b637e964c70cf21f2df4ac7a4d72116eed695ffe5425934dea77c0f', 'lutck_a7r5_v1')]
        for fn, want_sha, design in entries:
            p = CT6 / 'helper_a7r5' / fn
            self.assertTrue(p.is_file(), str(p))
            b = p.read_bytes()
            self.assertLessEqual(len(b), 65520)
            self.assertEqual(hashlib.sha256(b).hexdigest(), want_sha)
            self.assertEqual(struct.unpack_from('<H', b, 18)[0], 183)
            e_phoff = struct.unpack_from('<Q', b, 0x20)[0]
            e_phentsize, e_phnum = struct.unpack_from('<HH', b, 0x36)
            needed = 0
            for i in range(e_phnum):
                pt, _, po, _, _, fs, _, _ = struct.unpack_from('<IIQQQQQQ', b, e_phoff + i * e_phentsize)
                if pt == 2:
                    for off in range(po, po + fs, 16):
                        tag, _ = struct.unpack_from('<qQ', b, off)
                        if tag == 0: break
                        if tag == 1: needed += 1
            self.assertEqual(needed, 0)
            for tok in (b'/Users/', b'.paradev', b'D08D601F53D9'):
                self.assertNotIn(tok, b)
            d = json.loads((ROOT / 'windows/tools/modding/designs' / f'{design}.json').read_text())
            self.assertTrue(d['ram_only'])
            self.assertTrue(d['still_flags_zero'])
            self.assertIn('OFFLINE-EMULATED ONLY', d['status'])
    def test_steps_and_no_level_collisions(self):
        self.assertEqual(A.STEPS['lut-custom-keys'], ('LK16',))
        self.assertEqual(A.STEPS['lut-custom-keys-putback'], ('LK17',))
        vals = list(R.LEVELS.values())
        self.assertEqual(len(vals), len(set(vals)))
if __name__ == '__main__': unittest.main()
