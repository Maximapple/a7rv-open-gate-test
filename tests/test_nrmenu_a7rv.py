# SPDX-License-Identifier: GPL-3.0-only
"""Tests for nrmenu_a7r5_v1 (v2 async in-camera NR Custom Key menu + 2560p PB classifiers on Sony A7R V 4.00)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parent.parent
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
DES = ROOT / "windows/tools/modding/designs"
MOD = ROOT / "windows/tools/modding/a7r5/nrmenu"
sys.path.insert(0, str(CT6))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _emu_a7rv as E  # noqa: E402
import a7r5_run  # noqa: E402

DESIGN = DES / "nrmenu_a7r5_v1.json"
CONTRIB_DESIGN = MOD / "nrmenu_a7r5_v1.json"
HEADER = CT6 / "helper/expected_pb_nrmenu_a7r5_v1.h"
HAS_UNICORN = importlib.util.find_spec("unicorn") is not None

RW_DELTA = 0x10000
APPFW_SHA = "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"
LIBOBJ_SHA = "0d0be8f1e48b3c74330f9afab698ac352b3c2a922f7231ffc836591529a9fdf9"
CPAPP_SHA = "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8"

APPFW_DLSYM = 0x16DAC90
APPFW_SYSTEM_MODE = 0x28A3C28
LIBOBJ_INST = 0x170ACC
LIBOBJ_MKTEXT = 0x12005C
LIBOBJ_IMPL = 0x2D2160
LINE_NRV = 0x01F39F00
LINE_NRS = 0x01F39F00

G_INST = (0xD0000B00, 0xF940B000, 0xF100001F, 0xD0000B00, 0x9105A000, 0x9A9F1000, 0xD65F03C0)
G_MKTEXT = (0xA9BB7BFD, 0x910003FD, 0xA90153F3, 0xAA0003F4, 0xAA0103E0, 0xA9025BF5, 0xAA0103F5, 0xAA0203F6)

FORBIDDEN_U32 = (0x01C5FE6C, 0x01C0F4CC, 0x01C82390, 0x01C96E48, 0x01C0F30C)
FORBIDDEN_STRINGS = (b"/dev/pcidma", b"/setting/mode", b"ld.so.preload")


def _find_fw_file(env_name: str, rel_cands: tuple[str, ...], want_sha: str) -> Path | None:
    cands: list[Path] = []
    if os.environ.get(env_name):
        cands.append(Path(os.environ[env_name]))
    if os.environ.get("A7RV_FW"):
        fw_dir = Path(os.environ["A7RV_FW"])
        cands += [fw_dir / rel for rel in rel_cands]
    cands += [ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev" / rel for rel in rel_cands]
    for p in cands:
        if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == want_sha:
            return p
    return None


APPFW = _find_fw_file("A7RV_APPFW", ("nflasha15_unpacked/lib/appFw.so", "nflasha15/lib/appFw.so"), APPFW_SHA)
LIBOBJ = _find_fw_file("A7RV_LIBOBJ", ("nflasha15_unpacked/lib/libObj.so", "nflasha15/lib/libObj.so"), LIBOBJ_SHA)
CPAPP = _find_fw_file("A7RV_CPAPP", ("nflasha8_unpacked/cpapp-b.bin", "nflasha8/cpapp-b.bin"), CPAPP_SHA)


def _foff_for_va(va: int) -> int:
    return va - RW_DELTA if va >= 0x5020048 else va


class NrMenuA7rvTests(unittest.TestCase):
    def test_design_header_and_elf_pins(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        contrib = json.loads(CONTRIB_DESIGN.read_text(encoding="utf8"))
        self.assertEqual(design, contrib)
        self.assertEqual(design["design"], "nrmenu_a7r5_v1")
        self.assertEqual(design["camera"], "ILCE-7RM5 (A7R V), firmware 4.00")
        self.assertFalse(design["persistent_writes"])
        self.assertIn("OFFLINE-EMULATED ONLY", design["status"])

        hdr = HEADER.read_text(encoding="utf8")
        pb = E.parse_pb(HEADER)
        self.assertEqual(pb["design"], "nrmenu_a7r5_v1")
        self.assertEqual(pb["build"], design["build_id"])
        self.assertIn("#define PB_MAX 64", hdr)
        self.assertEqual(len(pb["s0"]), 40)
        self.assertEqual(len(pb["ds"]), 5)
        self.assertEqual(len(pb["ptr"]), 10)
        self.assertEqual(len(pb["trees"]), 2)
        self.assertEqual(pb["block"], bytes.fromhex(design["block"]["image"]))

        for fu in FORBIDDEN_U32:
            self.assertNotIn(struct.pack("<I", fu), pb["block"])
        for fs in FORBIDDEN_STRINGS:
            self.assertNotIn(fs, pb["block"])

        self.assertEqual(a7r5_run.PREFIX_BASES["NR"], 5000)
        self.assertEqual(a7r5_run.DESIGN_NAME["NR"], "nrmenu_a7r5_v1")
        self.assertIn("NR36", a7r5_run.READ_ONLY_STEPS)
        for lvl in (36, 37, 38):
            k = f"NR{lvl}"
            self.assertEqual(a7r5_run.LEVELS[k], 5000 + lvl)
            self.assertEqual(a7r5_run.DESIGN_BUILD[k], design["build_id"])
            so_name, sha, _ = a7r5_run.WRITE_STEPS[k]
            self.assertEqual(so_name, f"libJit_a7r5_NR{lvl}.so")
            so_path = CT6 / "helper_a7r5" / so_name
            raw = so_path.read_bytes()
            self.assertLessEqual(len(raw), 65520)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
            with so_path.open("rb") as fh:
                ef = ELFFile(fh)
                dyn = ef.get_section_by_name(".dynamic")
                needed = [t.needed for t in dyn.iter_tags() if t.entry.d_tag == "DT_NEEDED"]
                self.assertEqual(needed, [])

    def test_leak_scan(self):
        bad_markers = (
            b"/" + b"Users/",
            b"." + b"paradev",
            b"camera_" + b"private",
            b"D08D60" + b"1F53D9",
        )
        files = [
            DESIGN, CONTRIB_DESIGN, HEADER,
            MOD / "nr_menu_a7r5.c", MOD / "build_nrmenu_a7r5.py", MOD / "PORT_NOTES.md",
            CT6 / "helper_a7r5/libJit_a7r5_NR36.so",
            CT6 / "helper_a7r5/libJit_a7r5_NR37.so",
            CT6 / "helper_a7r5/libJit_a7r5_NR38.so",
        ]
        for p in files:
            blob = p.read_bytes()
            for m in bad_markers:
                self.assertNotIn(m, blob, f"Leak marker {m!r} found in {p}")
            for tmp_m in re.finditer(rb"/" + rb"tmp/[A-Za-z0-9_.-]+", blob):
                s = tmp_m.group(0)
                self.assertTrue(
                    s.startswith(b"/" + b"tmp/jbusy"),
                    f"Unexpected /tmp path {s!r} in {p}",
                )

    def test_disjoint_and_firmware_bytes(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        ours = (
            [(int(p["file_off"], 16), int(p["file_off"], 16) + len(bytes.fromhex(p["old"])), p["va"]) for p in design["s0_patches"]]
            + [(int(p["file_off"], 16), int(p["file_off"], 16) + 4, p["va"]) for p in design["label_slots"]]
            + [(int(p["file_off"], 16), int(p["file_off"], 16) + len(bytes.fromhex(p["old"])), p["va"]) for p in design["ds_patches"]]
            + [(int(p["file_off"], 16), int(p["file_off"], 16) + 8, p["va"]) for p in design["ptrs"]]
        )
        other_files = list(DES.glob("*.json")) + [ROOT / "windows/tools/modding/a7r5/dsqmenu/dsqmenu_v7_a7r5_v2.json"]
        for jf in other_files:
            if jf == DESIGN:
                continue
            other = json.loads(jf.read_text(encoding="utf8"))
            for key in ("patches", "s0_patches", "ds_patches", "label_slots"):
                for it in other.get(key, []):
                    if not isinstance(it, dict) or it.get("binary", "appFw.so") != "appFw.so" or "file_off" not in it:
                        continue
                    lo = int(it["file_off"], 16)
                    ln = len(bytes.fromhex(it["old"])) if isinstance(it.get("old"), str) else 4
                    for os_, oe, ova in ours:
                        self.assertFalse(os_ < lo + ln and lo < oe, f"Overlap {ova} vs {jf.name} {hex(lo)}")

        if APPFW is not None:
            raw = APPFW.read_bytes()
            for g in design["s0_guards"] + design["ds_guards"]:
                fo = int(g["file_off"], 16)
                exp = bytes.fromhex(g["bytes"])
                self.assertEqual(raw[fo:fo + len(exp)], exp, g["note"])
            for p in design["s0_patches"] + design["ds_patches"] + design["label_slots"]:
                fo = int(p["file_off"], 16)
                old = bytes.fromhex(p["old"])
                self.assertEqual(raw[fo:fo + len(old)], old, p["note"])
            with APPFW.open("rb") as fh:
                ef = ELFFile(fh)
                rels = {r["r_offset"]: r["r_addend"] for r in ef.get_section_by_name(".rela.dyn").iter_relocations() if r["r_info_type"] == 1027}
            for pt in design["ptrs"]:
                self.assertEqual(rels.get(int(pt["va"], 16)), int(pt["old_target"], 16), pt["note"])

    def test_cli_launchers_kit_options_and_selftest(self):
        ui = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        self.assertIn("--nr-menu", ui["extra"])
        act_args = [tuple(a["args"]) for a in ui["actions"]]
        for act in (("nrmenu-check",), ("--nr-menu-only",), ("--nr-menu-putback",)):
            self.assertIn(act, act_args)

        for rel in (
            "windows/nr_menu_check.cmd", "windows/nr_menu_apply.cmd", "windows/nr_menu_putback.cmd",
            "macos/nr_menu_check.command", "macos/nr_menu_apply.command", "macos/nr_menu_putback.command",
            "linux/nr_menu_check.sh", "linux/nr_menu_apply.sh", "linux/nr_menu_putback.sh",
        ):
            p = ROOT / rel
            self.assertTrue(p.is_file(), rel)
            if p.suffix in (".command", ".sh"):
                self.assertTrue(os.access(p, os.X_OK), f"Not executable: {rel}")

        for step in ("NR36", "NR37", "NR38"):
            r = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "a7r5_run.py"), step, "--selftest"],
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, f"{step}: {r.stdout}\n{r.stderr}")
            self.assertIn("all checks passed", r.stdout)

        for args in (
            ["nrmenu-check", "--selftest"],
            ["--nr-menu-only", "--selftest"],
            ["--nr-menu-putback", "--selftest"],
            ["nrmenu", "--dry-run"],
            ["apply", "--nr-menu", "--selftest"],
            ["putback", "--nr-menu", "--selftest"],
        ):
            r = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *args],
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, f"{args}: {r.stdout}\n{r.stderr}")

        for bad in (["--nr-menu-only", "--nr-menu-putback"], ["--nr-menu", "nrmenu-check"]):
            r = subprocess.run([sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *bad],
                               capture_output=True, text=True, timeout=30)
            self.assertNotEqual(r.returncode, 0)

    @unittest.skipUnless(HAS_UNICORN, "unicorn missing")
    def test_pb_block_v2_async_zero_dma_and_5state_commit(self):
        from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, Uc
        from unicorn.arm64_const import (
            UC_ARM64_REG_CPACR_EL1, UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP,
            UC_ARM64_REG_W0, UC_ARM64_REG_W3, UC_ARM64_REG_X0, UC_ARM64_REG_X1,
            UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X8,
        )

        design = json.loads(DESIGN.read_text(encoding="utf8"))
        block = bytearray(bytes.fromhex(design["block"]["image"]))
        entries = {k: int(v, 16) for k, v in design["block"]["entries"].items()}

        app_base, libobj_base = 0x10000000, 0x20000000
        code_base, data_base, stack_base, halt_addr, stub_base = 0x30000000, 0x30100000, 0x30200000, 0x30300000, 0x30400000
        dmm_phys = 0x410000000

        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.reg_write(UC_ARM64_REG_CPACR_EL1, uc.reg_read(UC_ARM64_REG_CPACR_EL1) | (3 << 20))
        for addr, sz in ((app_base, 0x4100000), (libobj_base, 0x300000), (code_base, 0x10000),
                         (data_base, 0x2000), (stack_base, 0x20000), (halt_addr, 0x1000),
                         (stub_base, 0x1000), (dmm_phys, 0x2000)):
            uc.mem_map(addr, sz)

        app_bytes = APPFW.read_bytes() if APPFW is not None else None
        for lb in design["label_slots"]:
            va = int(lb["va"], 16)
            uc.mem_write(app_base + va, app_bytes[va:va + 4] if app_bytes else bytes.fromhex(lb["old"]))

        if LIBOBJ is not None:
            lo_f = LIBOBJ.read_bytes()
            uc.mem_write(libobj_base + LIBOBJ_INST, lo_f[LIBOBJ_INST:LIBOBJ_INST + 28])
            uc.mem_write(libobj_base + LIBOBJ_MKTEXT, lo_f[LIBOBJ_MKTEXT:LIBOBJ_MKTEXT + 32])
        else:
            uc.mem_write(libobj_base + LIBOBJ_INST, struct.pack("<7I", *G_INST))
            uc.mem_write(libobj_base + LIBOBJ_MKTEXT, struct.pack("<8I", *G_MKTEXT))

        impl_addr, table_addr = data_base + 0x1000, data_base + 0x1100
        uc.mem_write(libobj_base + LIBOBJ_IMPL, struct.pack("<Q", impl_addr))
        uc.mem_write(impl_addr + 0x20, struct.pack("<Q", table_addr))

        struct.pack_into("<QQ", block, 8, app_base, data_base)
        uc.mem_write(code_base, bytes(block))

        ret_insn = struct.pack("<I", 0xD65F03C0)
        uc.mem_write(app_base + APPFW_DLSYM, ret_insn)
        uc.mem_write(app_base + APPFW_SYSTEM_MODE, ret_insn)
        stub_alloc, stub_free, stub_xfer = stub_base, stub_base + 16, stub_base + 32
        for a in (stub_alloc, stub_free, stub_xfer):
            uc.mem_write(a, ret_insn)

        cp_line = bytearray(64)
        sysmode_slot = data_base + 0x1800
        sysmode_val, sysmode_null, allow_devmem = [2], [False], [False]
        calls = {"alloc": 0, "free": 0, "xfer": 0, "writes": 0, "mktext": 0}
        mktext_ids = iter(range(0x01000900, 0x01000920))

        sym_map = {
            "_Z9dmm_allocjPj": stub_alloc,
            "_Z8dmm_freej": stub_free,
            "sen_dma_transfer": stub_xfer,
            "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv": libobj_base + LIBOBJ_INST,
        }

        def r_cstr(va: int) -> str:
            raw = bytes(uc.mem_read(va, 128))
            return raw.split(b"\x00", 1)[0].decode("latin1")

        def _hook_code(uc_, addr, _sz, _):
            if addr == app_base + APPFW_DLSYM:
                uc_.reg_write(UC_ARM64_REG_X0, sym_map.get(r_cstr(uc_.reg_read(UC_ARM64_REG_X1)), 0))
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
            elif addr == app_base + APPFW_SYSTEM_MODE:
                if sysmode_null[0]:
                    uc_.reg_write(UC_ARM64_REG_X0, 0)
                else:
                    uc_.mem_write(sysmode_slot, struct.pack("<I", sysmode_val[0]))
                    uc_.reg_write(UC_ARM64_REG_X0, sysmode_slot)
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
            elif addr == libobj_base + LIBOBJ_MKTEXT:
                calls["mktext"] += 1
                uc_.reg_write(UC_ARM64_REG_X0, next(mktext_ids))
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
            elif addr == stub_alloc:
                calls["alloc"] += 1
                uc_.mem_write(uc_.reg_read(UC_ARM64_REG_X1), struct.pack("<I", 0x77))
                uc_.reg_write(UC_ARM64_REG_X0, dmm_phys)
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
            elif addr == stub_free:
                calls["free"] += 1
                uc_.reg_write(UC_ARM64_REG_X0, 0)
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
            elif addr == stub_xfer:
                calls["xfer"] += 1
                d = uc_.reg_read(UC_ARM64_REG_W0)
                src = uc_.reg_read(UC_ARM64_REG_X1)
                dst = uc_.reg_read(UC_ARM64_REG_X2)
                sz = uc_.reg_read(UC_ARM64_REG_W3)
                self.assertEqual(sz, 64)
                if d == 0:
                    self.assertEqual(src, LINE_NRV)
                    uc_.mem_write(dst, bytes(cp_line))
                else:
                    self.assertEqual(dst, LINE_NRV)
                    calls["writes"] += 1
                    cp_line[:] = bytes(uc_.mem_read(src, 64))
                uc_.reg_write(UC_ARM64_REG_X0, 0)
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))

        fds: dict[int, str] = {}

        def _hook_intr(uc_, _intno, _):
            nr = uc_.reg_read(UC_ARM64_REG_X8)
            a0, a1, a2, a3, a5 = [uc_.reg_read(r) for r in (UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, 0)]
            if nr == 56:
                path = r_cstr(a1)
                if path == "/dev/mem":
                    self.assertTrue(allow_devmem[0], "UI getter touched /dev/mem!")
                elif path != "/proc/self/mem":
                    self.fail(f"Unexpected openat({path!r})")
                fd = 10 + len(fds)
                fds[fd] = path
                uc_.reg_write(UC_ARM64_REG_X0, fd)
            elif nr == 222:
                self.assertTrue(allow_devmem[0], "UI getter called mmap!")
                uc_.reg_write(UC_ARM64_REG_X0, uc_.reg_read(UC_ARM64_REG_X3 + 2))  # a5 phys
            elif nr == 215:
                uc_.reg_write(UC_ARM64_REG_X0, 0)
            elif nr == 57:
                fds.pop(a0, None)
                uc_.reg_write(UC_ARM64_REG_X0, 0)
            elif nr == 68:
                self.assertEqual(fds.get(a0), "/proc/self/mem")
                uc_.mem_write(a3, bytes(uc_.mem_read(a1, a2)))
                uc_.reg_write(UC_ARM64_REG_X0, a2)
            else:
                self.fail(f"Unexpected syscall {nr}")

        uc.hook_add(UC_HOOK_CODE, _hook_code)
        uc.hook_add(UC_HOOK_INTR, _hook_intr)

        def call(sym: str, *args: int) -> int:
            uc.reg_write(UC_ARM64_REG_SP, stack_base + 0x10000)
            uc.reg_write(UC_ARM64_REG_LR, halt_addr)
            for i, val in enumerate(args):
                uc.reg_write(getattr(__import__("unicorn.arm64_const", fromlist=[f"UC_ARM64_REG_X{i}"]), f"UC_ARM64_REG_X{i}"), val)
            uc.emu_start(code_base + entries[sym], halt_addr, count=200000)
            return uc.reg_read(UC_ARM64_REG_W0)

        # 1. nr_cond == 1 regardless of shooting mode; zero DMA/DMM in nr_avail / nr_get
        for sm, want_av in ((0, 1), (2, 0), (3, 0), (4, 1)):
            sysmode_val[0] = sm
            self.assertEqual(call("nr_cond"), 1)
            self.assertEqual(call("nr_avail"), want_av)
            self.assertEqual(call("nr_get"), 0)
        sysmode_null[0] = True
        self.assertEqual(call("nr_avail"), 1)
        sysmode_null[0] = False
        self.assertEqual(calls["alloc"], 0)
        self.assertEqual(calls["xfer"], 0)
        self.assertEqual(calls["mktext"], 5)
        for lb in design["label_slots"]:
            v = struct.unpack("<I", uc.mem_read(app_base + int(lb["va"], 16), 4))[0]
            self.assertEqual(v >> 24, 1)

        # 2. Cannot commit when not shooting()
        sysmode_val[0] = 0
        self.assertEqual(call("nr_commit", 0xCCF), 0)
        self.assertEqual(calls["xfer"], 0)

        # 3. Cycle all 5 states when shooting() and verify cached nr_get() uses 0 DMA
        sysmode_val[0] = 2
        expected = [
            (0xCCF, 1, 0x00010000, 0x00000100),
            (0xCD0, 2, 0x00010000, 0x01000100),
            (0xCD1, 3, 0x00010000, 0x00000000),
            (0xCD2, 4, 0x00000000, 0x00000100),
            (0xCCE, 0, 0x00000000, 0x00000000),
        ]
        for alias, slot, want_nrv, want_nrs in expected:
            call("nr_set", slot)
            self.assertEqual(call("nr_get"), slot)
            allow_devmem[0] = True
            self.assertEqual(call("nr_commit", alias), 1)
            allow_devmem[0] = False
            self.assertEqual(struct.unpack_from("<I", cp_line, 2 * 4)[0], want_nrv)
            self.assertEqual(struct.unpack_from("<I", cp_line, 0 * 4)[0], want_nrs)
            pre = calls["xfer"]
            self.assertEqual(call("nr_get"), slot)
            self.assertEqual(calls["xfer"], pre)
        self.assertEqual(calls["alloc"], calls["free"])

        # 4. Adjacent-word guard refusal (word 1 or word 3 poisoned -> 0 writes)
        cp_line[1 * 4:2 * 4] = struct.pack("<I", 0xCAFEBABE)
        pre_w = calls["writes"]
        allow_devmem[0] = True
        self.assertEqual(call("nr_commit", 0xCCF), 0)
        allow_devmem[0] = False
        self.assertEqual(calls["writes"], pre_w)
        self.assertEqual(calls["alloc"], calls["free"])

    @unittest.skipUnless(HAS_UNICORN and APPFW is not None, "unicorn or appFw.so missing")
    def test_appfw_custom_key_vt256_and_2560p_classifiers(self):
        from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_MODE_ARM, UC_PROT_ALL, Uc
        from unicorn.arm64_const import (
            UC_ARM64_REG_CPACR_EL1, UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_SP,
            UC_ARM64_REG_W0, UC_ARM64_REG_W1, UC_ARM64_REG_W2, UC_ARM64_REG_X0,
        )

        design = json.loads(DESIGN.read_text(encoding="utf8"))
        ab = APPFW.read_bytes()
        with APPFW.open("rb") as fh:
            segs = [s.header for s in ELFFile(fh).iter_segments() if s.header.p_type == "PT_LOAD"]

        def run_2560p(patched: bool):
            mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
            mu.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
            for s in segs:
                v0 = s.p_vaddr & ~0xFFF
                v1 = (s.p_vaddr + s.p_memsz + 0xFFF) & ~0xFFF
                mu.mem_map(v0, v1 - v0, UC_PROT_ALL)
                mu.mem_write(s.p_vaddr, ab[s.p_offset:s.p_offset + s.p_filesz])
            if patched:
                for p in design["s0_patches"]:
                    va = int(p["va"], 16)
                    if 0x2493C00 <= va <= 0x2493C40 or 0x2DBF960 <= va <= 0x2DBF990:
                        mu.mem_write(va, bytes.fromhex(p["new"]))
            stop = 0x71000000
            mu.mem_map(stop, 0x1000, UC_PROT_ALL)

            def call3(addr: int, a0: int, a1: int = 0, a2: int = 0) -> int:
                mu.reg_write(UC_ARM64_REG_W0, a0)
                mu.reg_write(UC_ARM64_REG_W1, a1)
                mu.reg_write(UC_ARM64_REG_W2, a2)
                mu.reg_write(UC_ARM64_REG_LR, stop)
                mu.emu_start(addr, stop, count=200)
                return mu.reg_read(UC_ARM64_REG_W0)

            return (
                {h: call3(0x2493C24, h) & 1 for h in (2160, 2400, 2560, 2561)},
                {h: call3(0x2493C30, h) & 1 for h in (2160, 2560, 2561, 3840)},
                {h: call3(0x2DBF964, 0, 3840, h) for h in (2160, 2560, 2561)},
            )

        s_24, s_30, s_c2 = run_2560p(False)
        self.assertEqual(s_24, {2160: 1, 2400: 0, 2560: 0, 2561: 0})
        self.assertEqual(s_30, {2160: 0, 2560: 1, 2561: 1, 3840: 1})
        self.assertEqual(s_c2, {2160: 2, 2560: 3, 2561: 3})

        p_24, p_30, p_c2 = run_2560p(True)
        self.assertEqual(p_24, {2160: 1, 2400: 1, 2560: 1, 2561: 0})
        self.assertEqual(p_30, {2160: 0, 2560: 0, 2561: 1, 3840: 1})
        self.assertEqual(p_c2, {2160: 2, 2560: 2, 2561: 3})

        # Custom Key MenuUtility::vt(256, kt, 0x3eff520) -> vt(351) -> [leaf + 0x70] = nr_cond()
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.reg_write(UC_ARM64_REG_CPACR_EL1, 3 << 20)
        for s in segs:
            v0 = s.p_vaddr & ~0xFFF
            v1 = (s.p_vaddr + s.p_memsz + 0xFFF) & ~0xFFF
            uc.mem_map(v0, v1 - v0, UC_PROT_ALL)
            uc.mem_write(s.p_vaddr, ab[s.p_offset:s.p_offset + s.p_filesz])
        stk, ret, stub, obj = 0x70000000, 0x71000000, 0x74000000, 0x70080000
        uc.mem_map(stk, 0x100000, UC_PROT_ALL)
        uc.mem_map(ret, 0x1000, UC_PROT_ALL)
        uc.mem_map(stub, 0x1000, UC_PROT_ALL)
        uc.mem_write(0x598E7A8, struct.pack("<I", 23))  # col = 16
        uc.mem_write(obj, struct.pack("<Q", 0x582CA68))

        def hook_lookup(uc_, addr, _sz, _):
            if addr == 0x1BD86D8 and uc_.reg_read(UC_ARM64_REG_W0) == 0x43F:
                uc_.reg_write(UC_ARM64_REG_X0, 1068)
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
            elif addr == 0x1BC49C8 and uc_.reg_read(UC_ARM64_REG_W1) in (0x43F, 1068):
                uc_.reg_write(UC_ARM64_REG_X0, 0x585D450)
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))
            elif addr == 0x1BD912C and uc_.reg_read(UC_ARM64_REG_W1) == 1068:
                uc_.reg_write(UC_ARM64_REG_X0, 0x585D450)
                uc_.reg_write(UC_ARM64_REG_PC, uc_.reg_read(UC_ARM64_REG_LR))

        uc.hook_add(UC_HOOK_CODE, hook_lookup, begin=0x1BC49C8, end=0x1BD9134)

        uc.mem_write(stub, struct.pack("<II", 0x52800020, 0xD65F03C0))       # nr_cond: return 1
        uc.mem_write(stub + 16, struct.pack("<II", 0x52800020, 0xD65F03C0))  # nr_avail: return 1
        uc.mem_write(stub + 32, struct.pack("<II", 0x52800000, 0xD65F03C0))  # return 0
        uc.mem_write(0x585D4C0, struct.pack("<Q", stub))
        uc.mem_write(0x585D4F8, struct.pack("<Q", stub + 16))
        for p in design["s0_patches"]:
            va = int(p["va"], 16)
            if 0x3EFE6B0 <= va <= 0x3EFF620:
                uc.mem_write(va, bytes.fromhex(p["new"]))

        def vt(idx: int, *args: int) -> int:
            fn = struct.unpack("<Q", uc.mem_read(0x582CA68 + idx * 8, 8))[0]
            uc.reg_write(UC_ARM64_REG_SP, stk + 0x80000)
            uc.reg_write(UC_ARM64_REG_LR, ret)
            uc.reg_write(UC_ARM64_REG_X0, obj)
            for i, v in enumerate(args, 1):
                uc.reg_write(getattr(__import__("unicorn.arm64_const", fromlist=[f"UC_ARM64_REG_X{i}"]), f"UC_ARM64_REG_X{i}"), v)
            uc.emu_start(fn, ret, count=50000)
            return uc.reg_read(UC_ARM64_REG_X0)

        self.assertEqual(vt(156), 16)
        self.assertEqual(vt(351, 0x43F), 1)
        self.assertEqual(vt(354, 0x43F), 1)
        for kt in (0x8, 0x9, 0xD, 0xE, 0xF, 0x13):
            self.assertEqual(vt(256, kt, 0x3EFF520) & 0xFF, 1, f"kt={kt:#x}")
        for kt in (0xA, 0xB, 0xC, 0x10, 0x11, 0x12, 0x14):
            self.assertEqual(vt(256, kt, 0x3EFF520) & 0xFF, 0, f"kt={kt:#x}")

        # If nr_cond returned 0, vt(256) hides the item for every key type
        uc.mem_write(0x585D4C0, struct.pack("<Q", stub + 32))
        for kt in (0x8, 0xE):
            self.assertEqual(vt(256, kt, 0x3EFF520) & 0xFF, 0)

    @unittest.skipUnless(HAS_UNICORN and APPFW is not None, "unicorn or appFw.so missing")
    def test_unicorn_pb_levels_36_37_38_lifecycle_and_rollback(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        pb = E.parse_pb(HEADER)
        libs = {lvl: (CT6 / "helper_a7r5" / f"libJit_a7r5_NR{lvl}.so").read_bytes() for lvl in (36, 37, 38)}

        appfw_bytes = APPFW.read_bytes()
        proc = E.pb_model(appfw_bytes, pb)
        base_proc = E.pb_model(appfw_bytes, pb)

        # 1. NR36 check on stock -> READY, zero diff pages
        r36, t36 = E.run_pb(libs[36], proc)
        self.assertEqual(r36.violations, [])
        self.assertEqual(E.verdict(t36), "READY")
        self.assertEqual(E.pb_state(proc, pb), {"stock"})
        self.assertEqual(proc.diff_pages(base_proc), [])

        pb_mut = {**pb, "ds": [x for x in pb["ds"] if x[2] == 1]}

        # 2. NR37 apply -> DONE, all sites/ptrs/trees at target + RN5A block mapped
        r37, t37 = E.run_pb(libs[37], proc)
        self.assertEqual(r37.violations, [])
        self.assertEqual(E.outcome(t37), "DONE")
        self.assertEqual(E.pb_state(proc, pb_mut), {"target"})
        for va, n, k, o, _ in pb["ds"]:
            if k == 0:
                self.assertEqual(proc.read(E.APP + va, n), o)
        self.assertTrue(any(proc.read(s, 4) == b"RN5A" for s, _, _ in proc.anon))

        # 3. NR36 on applied -> APPLIED; NR37 idempotent -> NOTHING TO DO
        r36a, t36a = E.run_pb(libs[36], proc)
        self.assertEqual(r36a.violations, [])
        self.assertEqual(E.verdict(t36a), "APPLIED")
        r37b, t37b = E.run_pb(libs[37], proc)
        self.assertEqual(r37b.violations, [])
        self.assertEqual(E.outcome(t37b), "NOTHING TO DO")

        # 4. Simulate runtime label overwrite on label_slots, then NR38 putback restores ALL pages to stock!
        for va, _, kind, _, _ in pb["s0"]:
            if kind == 2:
                proc.write(E.APP + va, struct.pack("<I", 0x01000999))
        r38, t38 = E.run_pb(libs[38], proc)
        self.assertEqual(r38.violations, [])
        self.assertEqual(E.outcome(t38), "DONE")
        self.assertEqual(E.pb_state(proc, pb), {"stock"})
        self.assertEqual(proc.diff_pages(base_proc), [])

        # 5. NR38 idempotent on stock
        r38b, t38b = E.run_pb(libs[38], proc)
        self.assertEqual(r38b.violations, [])
        self.assertEqual(E.outcome(t38b), "NOTHING TO DO")

        # 6. Guard tamper refusal -> NOTHING WRITTEN
        bad_proc = E.pb_model(appfw_bytes, pb)
        g_va = int(design["s0_guards"][1]["va"], 16)
        bad_proc.write(E.APP + g_va, b"\xff")
        r_ref, t_ref = E.run_pb(libs[37], bad_proc)
        self.assertEqual(r_ref.violations, [])
        self.assertEqual(E.outcome(t_ref), "NOTHING WRITTEN")

        # 7. Lost pwrite mid-apply -> full rollback to stock
        rb_proc = E.pb_model(appfw_bytes, pb)
        r_rb, t_rb = E.run_pb(libs[37], rb_proc, lose_write=4)
        self.assertEqual(r_rb.violations, [])
        self.assertEqual(E.outcome(t_rb), "NOT DONE (everything put back)")
        self.assertEqual(rb_proc.diff_pages(base_proc), [])

    @unittest.skipUnless(HAS_UNICORN and CPAPP is not None, "unicorn or cpapp-b.bin missing")
    def test_cpapp_camnrv_and_camnrs_5state_unicorn(self):
        from unicorn import UC_ARCH_ARM, UC_MODE_ARM, UC_PROT_ALL, Uc
        from unicorn import arm_const as A

        blob = CPAPP.read_bytes()
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        cp_base, stk, stop = 0x108000, 0x30000000, 0x0F000000

        def run_state(nrv_w2: int, nrs_w0: int) -> tuple[int, bytes]:
            uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
            uc.reg_write(A.UC_ARM_REG_C1_C0_2, uc.reg_read(A.UC_ARM_REG_C1_C0_2) | (0xF << 20))
            uc.reg_write(A.UC_ARM_REG_FPEXC, 0x40000000)
            uc.mem_map(0x100000, 0x2000000, UC_PROT_ALL)
            uc.mem_write(cp_base, blob)
            uc.mem_map(stk, 0x20000, UC_PROT_ALL)
            uc.mem_map(stop, 0x1000, UC_PROT_ALL)

            for addr, rv in ((0x90524A, 0), (0x8A16A2, 0), (0x8A1786, 0x42), (0xB0DE92, 0), (0x8F3696, 0)):
                uc.mem_write(addr, bytes([rv & 0xFF, 0x20, 0x70, 0x47]))
            uc.mem_write(0x17581B8 + 0x40, b"\x06" * 0x100)
            uc.mem_write(0x1769BB8 + 0x80, b"\x05" * 0x100)
            uc.mem_write(0x1F39D88 + 0x62, b"\x01")
            uc.mem_write(0x1F53E62, b"\x01")
            uc.mem_write(0x1F39F00, struct.pack("<I", nrs_w0))
            uc.mem_write(0x1F39F08, struct.pack("<I", nrv_w2))

            sp = stk + 0x10000
            uc.mem_write(sp, struct.pack("<I", 0x1F39D88))
            uc.reg_write(A.UC_ARM_REG_SP, sp)
            uc.reg_write(A.UC_ARM_REG_LR, stop)
            uc.reg_write(A.UC_ARM_REG_R0, 0x1F53E62)
            uc.reg_write(A.UC_ARM_REG_R1, 0x1F53168)
            uc.reg_write(A.UC_ARM_REG_R2, 0x1F39D88)
            uc.reg_write(A.UC_ARM_REG_R3, 0x1F39F90)
            uc.emu_start(0x37E5A8 | 1, stop, count=20000)
            nrv_out = struct.unpack("<I", uc.mem_read(0x1F53168, 4))[0]

            uc.mem_write(0x1F539C4, b"\xAA" * 0x20)
            uc.reg_write(A.UC_ARM_REG_SP, sp)
            uc.reg_write(A.UC_ARM_REG_LR, stop)
            uc.reg_write(A.UC_ARM_REG_R0, 0x1F539C4)
            uc.reg_write(A.UC_ARM_REG_R1, 0x1F39D88)
            uc.reg_write(A.UC_ARM_REG_R2, 0x1F39D88)
            uc.reg_write(A.UC_ARM_REG_R3, 0x1F3A178)
            uc.emu_start(0x374264 | 1, stop, count=20000)
            return nrv_out, bytes(uc.mem_read(0x1F539C4, 0x14))

        results = {}
        for st in design["coprocessor_lines"]["states"]:
            results[st["label"]] = run_state(int(st["nrv"], 16), int(st["nrs"], 16))

        self.assertEqual(results["Stock NR"][0], 6)
        self.assertNotEqual(results["Stock NR"][1], b"\x00" * 0x14)
        self.assertEqual(results["NR Off"], (0, b"\x00" * 0x14))
        self.assertEqual(results["NR+LIM Off"], (0, b"\x00" * 0x14))
        self.assertEqual(results["3DNR Off"][0], 0)
        self.assertEqual(results["3DNR Off"][1], results["Stock NR"][1])
        self.assertEqual(results["Spatial Off"][0], 6)
        self.assertEqual(results["Spatial Off"][1], b"\x00" * 0x14)


if __name__ == "__main__":
    unittest.main()
