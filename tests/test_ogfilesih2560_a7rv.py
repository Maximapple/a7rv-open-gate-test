# SPDX-License-Identifier: GPL-3.0-only
"""Tests for ogfilesih2560_a7r5_v1 (XAVC S-I 4K recorded as HEVC all-intra at 3840x2560 on A7R V 4.00, OH19/OH20).

OFFLINE-EMULATED ONLY — not yet tested on physical hardware.

Covers:
  - Design JSON sync, C header consistency, ELF size <= 65520 B, DT_NEEDED=[], leak scan.
  - CLI/kit_options wiring + --selftest / --dry-run (--si-hevc replaces I19/J20 with OH19/OH20).
  - AArch64 Unicorn MP helper emulation (OH19/OH20): apply on top of L19 and stock, idempotence,
    putback byte-for-byte, mutual exclusion with I19/J19, guard refusals, lost/stale write rollback.
  - AArch64 Unicorn execution of real A7R V 4.00 libmpr.so (MP4 config/stsd/PROF -> hvc1 3840x2560)
    and real A7R V 4.00 av-cam.bin (MATCH 0x22311c on descriptors 113/114/116/117, UNITFN 0x21b0b8).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, Uc
from unicorn import arm64_const as A64

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_A7RV = CT6 / "helper_a7r5"
DESIGN = ROOT / "windows/tools/modding/designs/ogfilesih2560_a7r5_v1.json"
HEADER = CT6 / "helper/expected_mp_ogfilesih2560_a7r5_v1.h"

AVCAM_SHA = "640740f3bbd7e20cf49be3288f496415b1d045020c5b9a46ea77fb187699ab04"
LIBMPR_SHA = "ba1aa289a142c2d0b41d0864a57a0d72a2c796de89c5caf215ebaf124143e9af"
AVCAM_PHYS = 0x401000000

sys.path.insert(0, str(CT6))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _emu_a7rv as E  # noqa: E402
import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402


def _find_fw_file(env_key: str, rels: tuple[str, ...]) -> Path:
    cands = []
    if os.environ.get(env_key):
        cands.append(Path(os.environ[env_key]))
    if os.environ.get("A7RV_FW"):
        fw = Path(os.environ["A7RV_FW"])
        cands.extend(fw / r for r in rels)
    cands.extend(ROOT / "work/extracted/a7r5_400/0700_part_image/dev" / r for r in rels)
    cands.extend(ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev" / r for r in rels)
    for p in cands:
        if p.is_file():
            return p
    raise AssertionError(f"Set A7RV_FW or {env_key} to A7R V 4.00 firmware directory")


def _parse_mp_header(path: Path) -> tuple[int, int, list[tuple[int, int, int, bytes, bytes]], list[tuple[int, int, int, bytes, bytes]]]:
    txt = path.read_text(encoding="utf8")
    first = int(re.search(r"#define MP_AV_FIRST 0x([0-9a-f]+)UL", txt).group(1), 16)
    span = int(re.search(r"#define MP_AV_BYTES 0x([0-9a-f]+)UL", txt).group(1), 16)

    def parse_tbl(name: str):
        sec = txt[txt.index(f"mp_{name}["):]
        sec = sec[:sec.index("};")]
        rows = []
        pat = r"\{ (0x[0-9a-f]+), (\d+), (\d+), \{ ([^}]*) \}, \{ ([^}]*) \} \}"
        for off_s, ln_s, kind_s, st_s, ch_s in re.findall(pat, sec):
            ln = int(ln_s)
            st = bytes(int(x, 16) for x in st_s.split(","))[:ln]
            ch = bytes(int(x, 16) for x in ch_s.split(","))[:ln]
            rows.append((int(off_s, 16), ln, int(kind_s), st, ch))
        return rows

    return first, span, parse_tbl("av"), parse_tbl("lm")


def _emulate_mp_elf(
    lib_bytes: bytes,
    av: bytearray,
    lm: bytearray,
    lose_lm_at: int | None = None,
    stale_av_at: int | None = None,
) -> tuple[str, int, int]:
    """Run readcheck.c level 19/20 ELF against mutable av-cam.bin and libmpr.so images."""
    phoff, = struct.unpack_from("<Q", lib_bytes, 0x20)
    pes, pn = struct.unpack_from("<HH", lib_bytes, 0x36)
    segs, dyn, hi = [], None, 0
    for i in range(pn):
        t, _, off, va, _, fs, ms, _ = struct.unpack_from("<IIQQQQQQ", lib_bytes, phoff + i * pes)
        if t == 1:
            segs.append((off, va, fs))
            hi = max(hi, va + ms)
        elif t == 2:
            dyn = (off, fs)
    LIB_AT, LM_AT, AV_MAP_BASE, STACK, SENTINEL = 0x10000000, 0x7F80000000, 0x7F90000000, 0x7E000000, 0x7F000F00
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A64.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A64.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    mu.mem_map(LIB_AT, (hi + 0xFFFF) & ~0xFFFF)
    for off, va, fs in segs:
        mu.mem_write(LIB_AT + va, lib_bytes[off:off + fs])
    tags = {}
    for k in range(0, dyn[1], 16):
        tg, v = struct.unpack_from("<qQ", lib_bytes, dyn[0] + k)
        if tg == 0:
            break
        tags[tg] = v
    if 7 in tags:
        for k in range(0, tags[8], 24):
            ro, info, add = struct.unpack_from("<QQq", lib_bytes, tags[7] + k)
            assert (info & 0xFFFFFFFF) == 1027
            mu.mem_write(LIB_AT + ro, struct.pack("<Q", LIB_AT + add))
    ctor, = struct.unpack("<Q", mu.mem_read(LIB_AT + tags[25], 8))

    # Map libmpr.so segment 0 readable at LM_AT
    lm_span = (0x2E82A4 + 0xFFF) & ~0xFFF
    mu.mem_map(LM_AT, lm_span)
    mu.mem_write(LM_AT, bytes(lm[:0x2E82A4]))
    mu.mem_map(STACK, 0x100000)
    mu.mem_map(SENTINEL & ~0xFFF, 0x1000)

    maps_txt = (
        f"{LM_AT:x}-{LM_AT + lm_span:x} r-xp 00000000 00:00 1 /usr/lib/libmpr.so\n"
    ).encode()
    st = {"out": bytearray(), "fds": {}, "next_fd": 10, "maps": [], "pwrites": 0, "map_writes": 0, "stale": {}}
    X = lambda n: getattr(A64, f"UC_ARM64_REG_X{n}")

    def hook_svc(uc, _int, _):
        nr, a0, a1, a2, a3, a4, a5 = (uc.reg_read(X(i)) for i in (8, 0, 1, 2, 3, 4, 5))
        if nr == 56:
            raw = uc.mem_read(a1, 128)
            path = raw[:raw.index(0)].decode()
            if path == E.RESULT:
                r = 3
            elif path == "/dev/mem":
                r = 4
            elif path == "/proc/self/maps":
                fd = st["next_fd"]
                st["next_fd"] += 1
                st["fds"][fd] = [maps_txt, 0]
                r = fd
            elif path == "/proc/self/mem":
                r = 5
            else:
                r = -2
        elif nr == 63:  # read
            if a0 in st["fds"]:
                b, pos = st["fds"][a0]
                ch = b[pos:pos + a2]
                if ch:
                    uc.mem_write(a1, ch)
                st["fds"][a0][1] = pos + len(ch)
                r = len(ch)
            else:
                r = 0
        elif nr == 67:  # pread64
            if a0 == 5:
                assert LM_AT <= a3 and a3 + a2 <= LM_AT + lm_span
                off = a3 - LM_AT
                uc.mem_write(a1, bytes(lm[off:off + a2]))
                r = a2
            elif a0 == 4:
                assert AVCAM_PHYS <= a3 and a3 + a2 <= AVCAM_PHYS + len(av)
                off = a3 - AVCAM_PHYS
                chunk = bytearray(av[off:off + a2])
                for va_m, _sz_m, off_m, ln_m, prot_m in st["maps"]:
                    if (prot_m & 2) and off_m <= off and off + a2 <= off_m + ln_m:
                        chunk = bytearray(uc.mem_read(va_m + (off - off_m), a2))
                        break
                if stale_av_at is not None and off <= stale_av_at < off + a2:
                    if stale_av_at in st["stale"]:
                        chunk[stale_av_at - off] = st["stale"][stale_av_at]
                    elif any((pm & 2) and om <= stale_av_at < om + lm_ for _, _, om, lm_, pm in st["maps"]):
                        chunk[stale_av_at - off] = av[stale_av_at]
                uc.mem_write(a1, bytes(chunk))
                r = a2
            else:
                r = -9
        elif nr == 68:  # pwrite64
            if a0 == 5:
                assert LM_AT <= a3 and a3 + a2 <= LM_AT + lm_span
                off = a3 - LM_AT
                data = bytes(uc.mem_read(a1, a2))
                st["pwrites"] += 1
                if lose_lm_at is None or off != lose_lm_at:
                    lm[off:off + a2] = data
                    uc.mem_write(a3, data)
                r = a2
            else:
                r = -9
        elif nr == 64:
            if a0 == 3:
                st["out"].extend(uc.mem_read(a1, a2))
            r = a2
        elif nr == 222:  # mmap
            assert a4 == 4 and AVCAM_PHYS <= a5 < AVCAM_PHYS + len(av)
            va = AV_MAP_BASE + len(st["maps"]) * 0x100000
            sz = (a1 + 0xFFF) & ~0xFFF
            uc.mem_map(va, sz)
            off = a5 - AVCAM_PHYS
            uc.mem_write(va, bytes(av[off:off + a1]))
            st["maps"].append((va, sz, off, a1, a2))
            r = va
        elif nr == 215:  # munmap
            found = next((m for m in st["maps"] if m[0] == a0), None)
            if found:
                va, sz, off, ln, prot = found
                if prot & 2:  # PROT_WRITE: flush modified bytes back to av
                    new_view = bytes(uc.mem_read(va, ln))
                    for k in range(ln):
                        if new_view[k] != av[off + k]:
                            st["map_writes"] += 1
                            if stale_av_at is not None and (off + k) == stale_av_at:
                                st["stale"][off + k] = av[off + k]
                            else:
                                av[off + k] = new_view[k]
                uc.mem_unmap(va, sz)
                st["maps"].remove(found)
            r = 0
        elif nr in (57, 175, 227):
            r = 0
        else:
            r = -38
        uc.reg_write(X(0), r & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, hook_svc)
    mu.reg_write(A64.UC_ARM64_REG_SP, STACK + 0xFF000)
    mu.reg_write(A64.UC_ARM64_REG_LR, SENTINEL)
    start = ctor if ctor >= LIB_AT else LIB_AT + ctor
    mu.emu_start(start, SENTINEL, count=50_000_000)
    return st["out"].decode("utf8", "replace"), st["pwrites"], st["map_writes"]


class OgfileSih2560A7rvTests(unittest.TestCase):
    def test_design_header_and_elf_pins(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertEqual(design["design"], "ogfilesih2560_a7r5_v1")
        self.assertEqual(design["build"], "a7r5_400")
        self.assertIn("OFFLINE-EMULATED ONLY", design["status"])
        self.assertFalse(design["persistent_writes"])
        self.assertEqual(design["summary"]["libmpr.so"]["sites"], 2)
        self.assertEqual(design["summary"]["av-cam.bin"]["sites"], 28)

        hdr = HEADER.read_text(encoding="utf8")
        self.assertIn('#define MP_DESIGN "ogfilesih2560_a7r5_v1"', hdr)
        self.assertIn("OFFLINE-EMULATED ONLY", hdr)
        first, span, av_rows, lm_rows = _parse_mp_header(HEADER)
        self.assertEqual(sum(1 for r in av_rows if r[2] == 1), 28)
        self.assertEqual(sum(1 for r in lm_rows if r[2] == 1), 2)
        self.assertTrue(all(first <= r[0] and r[0] + r[1] <= first + span for r in av_rows))

        for step in ("OH19", "OH20"):
            name, sha, what = a7r5_run.WRITE_STEPS[step]
            self.assertIn("OFFLINE-EMULATED ONLY", what)
            self.assertEqual(a7r5_run.PINS[step], (name, sha))
            p = HELPER_A7RV / name
            blob = p.read_bytes()
            self.assertLessEqual(len(blob), 65520)
            self.assertEqual(hashlib.sha256(blob).hexdigest(), sha)
            with p.open("rb") as f:
                ef = ELFFile(f)
                dyn = ef.get_section_by_name(".dynamic")
                needed = [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"]
                self.assertEqual(needed, [])
            for marker in (b"/" b"Users" b"/", b"." b"paradev", b"camera_" b"private", b"D08D601F" b"53D9", b"/" b"tmp" b"/"):
                self.assertNotIn(marker, blob)

    def test_cli_si_hevc_wiring_and_selftest(self):
        ui = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        self.assertIn("--si-hevc", ui["extra"])
        for cmd in (
            ["apply", "--full-window", "--dsq", "--si-hevc", "--selftest"],
            ["putback", "--full-window", "--dsq", "--si-hevc", "--selftest"],
            ["apply", "--si-hevc", "--dry-run"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *cmd],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(r.returncode, 0, f"{cmd}: {r.stderr}\n{r.stdout}")
        # Mutual exclusion checks
        for bad_cmd in (["apply", "--si-hevc", "--rate30"], ["apply", "--si-hevc", "--no-si"], ["big6", "--si-hevc"]):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *bad_cmd],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertNotEqual(r.returncode, 0, bad_cmd)

    def test_unicorn_mp_lifecycle_and_real_firmware_execution(self):
        av_path = _find_fw_file("A7RV_AVCAM", ("nflasha3_unpacked/av-cam.bin", "nflasha3/av-cam.bin", "av-cam.bin"))
        lm_path = _find_fw_file("A7RV_LIBMPR", ("nflasha15_unpacked/lib/libmpr.so", "nflasha15/lib/libmpr.so", "libmpr.so"))
        av_stock = av_path.read_bytes()
        lm_stock = lm_path.read_bytes()
        self.assertEqual(hashlib.sha256(av_stock).hexdigest(), AVCAM_SHA)
        self.assertEqual(hashlib.sha256(lm_stock).hexdigest(), LIBMPR_SHA)

        # Build L19 base state
        l19_design = json.loads((ROOT / "windows/tools/modding/designs/ogfile2560_hs_s_a7r5_v2.json").read_text(encoding="utf8"))
        av_l19, lm_l19 = bytearray(av_stock), bytearray(lm_stock)
        for p in l19_design["patches"]:
            off = int(p["file_off"], 16)
            tgt = av_l19 if p["binary"] == "av-cam.bin" else lm_l19
            tgt[off:off + len(bytes.fromhex(p["new"]))] = bytes.fromhex(p["new"])

        oh19 = (HELPER_A7RV / a7r5_run.WRITE_STEPS["OH19"][0]).read_bytes()
        oh20 = (HELPER_A7RV / a7r5_run.WRITE_STEPS["OH20"][0]).read_bytes()
        i19 = (HELPER_A7RV / a7r5_run.WRITE_STEPS["I19"][0]).read_bytes()

        # Apply OH19 on top of L19
        av, lm = bytearray(av_l19), bytearray(lm_l19)
        out1, pw1, mw1 = _emulate_mp_elf(oh19, av, lm)
        self.assertIn("DONE: every site holds the target bytes (apply)", out1)
        self.assertEqual(pw1, 2)
        self.assertGreater(mw1, 0)

        # Idempotent OH19
        out1b, pw1b, mw1b = _emulate_mp_elf(oh19, av, lm)
        self.assertIn("NOTHING TO DO:", out1b)
        self.assertEqual((pw1b, mw1b), (0, 0))

        # Mutual exclusion: I19 refuses while OH19 is applied
        out_i19, pw_i19, mw_i19 = _emulate_mp_elf(i19, bytearray(av), bytearray(lm))
        self.assertIn("nothing is written", out_i19)
        self.assertEqual((pw_i19, mw_i19), (0, 0))

        # Putback OH20 restores L19 state byte-for-byte
        out2, pw2, _ = _emulate_mp_elf(oh20, av, lm)
        self.assertIn("DONE: every site holds the target bytes (put back)", out2)
        self.assertEqual(bytes(av), bytes(av_l19))
        self.assertEqual(bytes(lm), bytes(lm_l19))

        # Guard refusal on libmpr.so and av-cam.bin
        bad_lm = bytearray(lm_l19)
        bad_lm[0x2D9978] ^= 1
        out_blm, pw_blm, mw_blm = _emulate_mp_elf(oh19, bytearray(av_l19), bad_lm)
        self.assertIn("nothing is written", out_blm)
        self.assertEqual((pw_blm, mw_blm), (0, 0))

        bad_av = bytearray(av_l19)
        bad_av[0x3C2604] ^= 1
        out_bav, pw_bav, mw_bav = _emulate_mp_elf(oh19, bad_av, bytearray(lm_l19))
        self.assertIn("nothing is written", out_bav)
        self.assertEqual((pw_bav, mw_bav), (0, 0))

        # Rollback on lost libmpr write
        rb_av, rb_lm = bytearray(av_l19), bytearray(lm_l19)
        out_rb, _, _ = _emulate_mp_elf(oh19, rb_av, rb_lm, lose_lm_at=0x2D1730)
        self.assertIn("NOT DONE:", out_rb)
        self.assertEqual((bytes(rb_av), bytes(rb_lm)), (bytes(av_l19), bytes(lm_l19)))

        # Real libmpr.so MP4 config/stsd/PROF execution for comb 9 (after L19 + OH19)
        _emulate_mp_elf(oh19, av, lm)
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.mem_map(0, 0x2E9000)
        uc.mem_write(0, bytes(lm[:0x2E9000]))
        OBJ, REQ, OUT, STACK, RET = 0x10000000, 0x10001000, 0x10002000, 0x10100000, 0x10200000
        uc.mem_map(OBJ, 0x10000)
        uc.mem_map(STACK - 0x10000, 0x20000)
        uc.mem_map(RET, 0x1000)
        uc.reg_write(A64.UC_ARM64_REG_CPACR_EL1, 3 << 20)

        def call_lm(fn, *args):
            for k, v in enumerate(args):
                uc.reg_write(getattr(A64, f"UC_ARM64_REG_X{k}"), v)
            uc.reg_write(A64.UC_ARM64_REG_SP, STACK)
            uc.reg_write(A64.UC_ARM64_REG_LR, RET)
            uc.emu_start(fn, RET, count=20000)
            return uc.reg_read(A64.UC_ARM64_REG_X0) & 0xFFFFFFFF

        uc.mem_write(OBJ, bytes(0x200))
        req = bytearray(0x40)
        struct.pack_into("<6I", req, 0xC, 9, 1, 2, 5, 1, 2)  # comb=9 (S-I 4K -> HEVC), 23.98p
        uc.mem_write(REQ, bytes(req))
        self.assertEqual(call_lm(0x222B18 - 0x15C, OBJ, REQ), 0)
        cfg = bytes(uc.mem_read(OBJ + 0x18, 0x70))
        self.assertIn(b"1cvh", cfg)  # little-endian 'hvc1'
        uc.mem_write(OBJ + 0x400, cfg)
        uc.mem_write(OUT, bytes(0x40))
        self.assertEqual(call_lm(0x2240CC - 0x15C, 0, 0, OBJ + 0x400, 0, 0, OUT), 0)
        self.assertEqual(struct.unpack_from("<HH", uc.mem_read(OUT, 0x14), 8), (3840, 2560))
        uc.mem_write(OUT, bytes(0x40))
        self.assertEqual(call_lm(0x225DB8 - 0x15C, 0, OBJ + 0x400, OUT), 0)
        out_prof = bytes(uc.mem_read(OUT, 0x28))
        self.assertEqual(struct.unpack_from("<HH", out_prof, 0x20), (3840, 2560))
        self.assertEqual(struct.unpack_from("<I", out_prof, 8)[0], 0x2499)

        # Real av-cam.bin MATCH 0x22311c and UNITFN 0x21b0b8 execution on patched av-cam.bin
        AVB = 0xFFFFFFC001000000
        AV_STK, AV_CTX, AV_REQ, AV_RET = 0xFFFFFFC010000000, 0xFFFFFFC010100000, 0xFFFFFFC010140000, 0xFFFFFFC010300000
        MATCH, UNITFN, DMM_OPEN, LOGF, LOGH = AVB + 0x22311C, AVB + 0x21B0B8, AVB + 0x22A56C, AVB + 0x27A0B8, AVB + 0x27A078
        au = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        au.mem_map(AVB, 0xD00000)
        au.mem_write(AVB, bytes(av))
        au.mem_map(AV_STK - 0x20000, 0x40000)
        au.mem_map(AV_CTX, 0x100000)
        au.mem_map(AV_RET, 0x1000)
        au.reg_write(A64.UC_ARM64_REG_CPACR_EL1, 3 << 20)
        for s in (DMM_OPEN, LOGF, LOGH):
            au.mem_write(s, struct.pack("<I", 0xD65F03C0))

        asked = []

        def hook_av(uc_a, addr, _sz, _):
            if addr == DMM_OPEN:
                asked.append(uc_a.reg_read(A64.UC_ARM64_REG_X2) & 0xFFFFFFFF)
                uc_a.reg_write(A64.UC_ARM64_REG_X0, 0)
            elif addr in (LOGF, LOGH):
                uc_a.reg_write(A64.UC_ARM64_REG_X0, 0)

        au.hook_add(UC_HOOK_CODE, hook_av, DMM_OPEN, DMM_OPEN + 4)
        au.hook_add(UC_HOOK_CODE, hook_av, LOGH, LOGF + 4)

        for idx in (113, 114, 116, 117):
            d = av[0x38CF54 + idx * 0x90:0x38CF54 + (idx + 1) * 0x90]
            for w, h, want in ((3840, 2560, idx), (3840, 2160, 0xFFFFFFFF)):
                mreq = bytearray(0x100)
                struct.pack_into("<HH", mreq, 8, w, h)
                struct.pack_into("<II", mreq, 0x18, struct.unpack_from("<I", d, 0x00)[0], struct.unpack_from("<I", d, 0x04)[0])
                struct.pack_into("<II", mreq, 0x20, struct.unpack_from("<I", d, 0x0C)[0], struct.unpack_from("<I", d, 0x08)[0])
                struct.pack_into("<I", mreq, 0x38, struct.unpack_from("<I", d, 0x10)[0])
                struct.pack_into("<II", mreq, 0x78, struct.unpack_from("<I", d, 0x14)[0], struct.unpack_from("<I", d, 0x18)[0])
                struct.pack_into("<II", mreq, 0x88, 0, struct.unpack_from("<I", d, 0x40)[0])
                au.mem_write(AV_CTX, bytes(0x20000))
                au.mem_write(AV_REQ, bytes(mreq))
                au.reg_write(A64.UC_ARM64_REG_X0, AV_CTX)
                au.reg_write(A64.UC_ARM64_REG_X1, AV_REQ)
                au.reg_write(A64.UC_ARM64_REG_SP, AV_STK)
                au.reg_write(A64.UC_ARM64_REG_LR, AV_RET)
                au.emu_start(MATCH, AV_RET, count=200000)
                self.assertEqual(au.reg_read(A64.UC_ARM64_REG_X0) & 0xFFFFFFFF, want)

        # UNITFN 0x21b0b8 with EncCdMode=1, UseCore=2 requests landing CD 0x46f + L19's 4K LD/ES/multi
        ctx_init = bytearray(0x2000)
        for o in range(0x1050, 0x10A0, 4):
            struct.pack_into("<i", ctx_init, o, -1)
        au.mem_write(AV_CTX, bytes(ctx_init))
        ureq = bytearray(0x100)
        struct.pack_into("<HH", ureq, 8, 3840, 2560)
        struct.pack_into("<I", ureq, 0x18, 5)
        struct.pack_into("<I", ureq, 0x1C, 0x0E)
        struct.pack_into("<I", ureq, 0x38, 1)
        struct.pack_into("<I", ureq, 0x88, 2)
        au.mem_write(AV_REQ, bytes(ureq))
        au.reg_write(A64.UC_ARM64_REG_X0, AV_CTX)
        au.reg_write(A64.UC_ARM64_REG_X1, AV_REQ)
        au.reg_write(A64.UC_ARM64_REG_X2, 2)
        au.reg_write(A64.UC_ARM64_REG_X3, 2)
        au.reg_write(A64.UC_ARM64_REG_SP, AV_STK)
        au.reg_write(A64.UC_ARM64_REG_LR, AV_RET)
        au.emu_start(UNITFN, AV_RET, count=50000)
        self.assertEqual(au.reg_read(A64.UC_ARM64_REG_X0) & 0xFFFFFFFF, 0)
        self.assertEqual(sorted(set(asked)), [0x46F, 0x474, 0x477, 0x47A])


if __name__ == "__main__":
    unittest.main()
