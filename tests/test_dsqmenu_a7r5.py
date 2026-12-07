"""Offline checks and Unicorn emulation for dsqmenu_a7r5_v1 (ILCE-7RM5 / A7R V 4.00).

OFFLINE-EMULATED ONLY -- NOT YET TESTED ON PHYSICAL HARDWARE.
100% volatile RAM-only (zero flash, NVRAM, or Backup writes).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
DES = ROOT / "windows/tools/modding/designs"
HLP = CT6 / "helper"
HA7R5 = CT6 / "helper_a7r5"
CONTRIB = ROOT / "windows/tools/modding/a7r5/dsqmenu_a7r5"
TESTS = ROOT / "tests"
DESIGN = DES / "dsqmenu_a7r5_v1.json"
HEADER = HLP / "expected_pb_dsqmenu_a7r5_v1.h"
POOL_H = CONTRIB / "pool_a7r5.h"

for p in (CT6, CONTRIB, TESTS):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import a7r5_apply  # noqa: E402
import a7r5_run  # noqa: E402
import cp_descriptors_a7r5 as cp_desc  # noqa: E402
import ct1_common as c  # noqa: E402
import ct6_level1_run  # noqa: E402
import dsqmenu_a7r5_emu as emu  # noqa: E402
import emu_a7r5_dsqmenu as bds_emu  # noqa: E402
import spec_a7r5 as spec  # noqa: E402

try:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR
    from unicorn import arm64_const as A
    HAS_UNICORN = True
except ImportError:
    HAS_UNICORN = False

STEPS = ("D36", "D37", "D38")
FORBIDDEN_BYTES = (0x1C821A8, 0x1C96DC8, 0x252CA34, 0x26948A4, 0x26947A4)
MENU_STATIC_INIT = 0x16F6550


def _find_fw_files() -> tuple[Path, Path, Path]:
    return spec.find_fw_paths()


class DsqMenuA7R5Tests(unittest.TestCase):
    def test_libraries_pinned_and_standalone(self):
        self.assertEqual(a7r5_run.LEVELS["D36"], 4636)
        self.assertEqual(a7r5_run.LEVELS["D37"], 4637)
        self.assertEqual(a7r5_run.LEVELS["D38"], 4638)
        self.assertEqual(a7r5_run.READ_ONLY_STEPS, ("G36", "D36"))

        hdr = emu.parse_pb_header(HEADER)
        want_build = hashlib.sha256(HEADER.read_bytes()).hexdigest()[:32]
        self.assertEqual(ct6_level1_run.DESIGN_BUILD.get("dsqmenu_a7r5_v1"), want_build)

        so_lower = [v[0].lower() for v in a7r5_run.WRITE_STEPS.values()]
        self.assertEqual(len(so_lower), len(set(so_lower)), "case-insensitive duplicate .so names in WRITE_STEPS")
        self.assertEqual(len(a7r5_run.LEVELS), len(set(a7r5_run.LEVELS.values())), "duplicate numeric LEVELS")

        for step in STEPS:
            self.assertEqual(a7r5_run.DESIGN_BUILD[step], want_build)
            name, sha, desc = a7r5_run.WRITE_STEPS[step]
            self.assertEqual(a7r5_run.PINS[step], (name, sha))
            so = HA7R5 / name
            self.assertTrue(so.is_file(), so)
            data = so.read_bytes()
            self.assertEqual(c.sha256(data), sha, step)
            self.assertLessEqual(len(data), 65520, step)
            self.assertEqual(struct.unpack_from("<H", data, 0x12)[0], 183, step)
            self.assertEqual([x for x in emu.elf_needed(so) if x], [], f"{step} must have zero DT_NEEDED")
            self.assertIn("dsqmenu_a7r5_v1", desc)
            self.assertEqual(len(hdr["s0"]), 49)

    def test_design_header_pool_forbidden_and_disjoint(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertEqual(design["design"], "dsqmenu_a7r5_v1")
        self.assertEqual(design["steps"], {"check": "D36", "apply": "D37", "putback": "D38"})
        self.assertIn("OFFLINE-EMULATED ONLY", design["status"])
        self.assertIn("100% volatile RAM-only", design["status"])

        hdr = emu.parse_pb_header(HEADER)
        want_build = hashlib.sha256(HEADER.read_bytes()).hexdigest()[:32]
        self.assertIn('#define PB_DESIGN "dsqmenu_a7r5_v1"', hdr["text"])
        self.assertIn("#define PB_MAX 64", hdr["text"])
        self.assertEqual(bytes.fromhex(design["block"]), hdr["block"])
        self.assertEqual(hashlib.sha256(hdr["block"]).hexdigest(), design["block_sha256"])
        self.assertEqual(len(hdr["block"]), 5520)

        self.assertTrue(POOL_H.is_file())
        pool_text = POOL_H.read_text(encoding="utf8")
        self.assertIn("ILCE-7RM5 4.00", pool_text)
        self.assertIn("#define STATES 9", pool_text)
        for addr in FORBIDDEN_BYTES:
            self.assertNotIn(addr.to_bytes(4, "little"), hdr["block"], hex(addr))

        a7r5_run.use("D36")
        good_out = (
            "readcheck 1 level 36\n"
            "== level 36: check (read-only) the sites of dsqmenu_a7r5_v1 in appFw.so\n"
            f"build {want_build}\n"
            "== level 36 verdict: READY: every guard is as in the file\n"
            "== done, bytes written before this line: 0\n"
        ).encode()
        res_good = a7r5_run.write_result(good_out)
        self.assertEqual(res_good["s3"]["outcome"], "READY")
        self.assertTrue(res_good["s3"]["ok"])
        self.assertEqual(res_good["problems"], 0)

        bad_build = good_out.replace(want_build.encode(), b"0" * 32)
        res_bad = a7r5_run.write_result(bad_build)
        self.assertFalse(res_bad["s3"]["ok"])
        self.assertGreater(res_bad["problems"], 0)
        a7r5_run.use("check")

    def test_cli_wiring_launchers_and_selftests(self):
        self.assertEqual(a7r5_apply.STEPS["dsqmenu-check"], ("D36",))
        self.assertEqual(a7r5_apply.STEPS["dsqmenu"], ("D36", "D37"))
        self.assertEqual(a7r5_apply.STEPS["dsqmenu-putback"], ("D38",))
        self.assertEqual(a7r5_apply.one_session_plan(a7r5_apply.STEPS["dsqmenu-check"], False), ("D36",))
        self.assertEqual(a7r5_apply.one_session_plan(a7r5_apply.STEPS["dsqmenu"], False), ("D36", "D37"))
        self.assertEqual(a7r5_apply.one_session_plan(a7r5_apply.STEPS["dsqmenu-putback"], False), ("D38",))
        self.assertEqual(a7r5_apply.one_session_plan(a7r5_apply.STEPS["apply"], True)[0], "check")

        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        actions = {tuple(a["args"]): a for a in d["actions"]}
        for arg in ("dsqmenu-check", "dsqmenu", "dsqmenu-putback"):
            self.assertIn((arg,), actions)
            self.assertIn("dsqmenu_a7r5_v1", actions[(arg,)]["text"])

        for stem in ("dsqmenu_check", "dsqmenu_apply", "dsqmenu_putback"):
            lin = ROOT / "linux" / f"{stem}.sh"
            mac = ROOT / "macos" / f"{stem}.command"
            win = ROOT / "windows" / f"{stem}.cmd"
            for p in (lin, mac, win):
                self.assertTrue(p.is_file(), p)
            self.assertTrue(os.access(lin, os.X_OK), f"{lin} must be executable")
            self.assertTrue(os.access(mac, os.X_OK), f"{mac} must be executable")
            self.assertNotIn(b"\r\n", lin.read_bytes(), f"{lin} must use LF")
            self.assertNotIn(b"\r\n", mac.read_bytes(), f"{mac} must use LF")
            raw_win = win.read_bytes()
            self.assertIn(b"\r\n", raw_win, f"{win} must use CRLF")
            self.assertEqual(raw_win.replace(b"\r\n", b"").find(b"\n"), -1, f"{win} has bare LF")

        for what, flag in (
            ("dsqmenu-check", "--selftest"),
            ("dsqmenu", "--selftest"),
            ("dsqmenu-putback", "--selftest"),
            ("dsqmenu", "--dry-run"),
            ("dsqmenu-check", "--dry-run"),
            ("dsqmenu-putback", "--dry-run"),
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), what, flag],
                capture_output=True,
                text=True,
                encoding="utf8",
            )
            self.assertEqual(r.returncode, 0, f"{what} {flag}:\n{r.stdout}\n{r.stderr}")

        bad = subprocess.run(
            [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), "dsqmenu-check", "--no-screen", "--selftest"],
            capture_output=True,
            text=True,
            encoding="utf8",
        )
        self.assertNotEqual(bad.returncode, 0)

    def test_elf_lifecycle_synthetic_appfw(self):
        self.assertTrue(HAS_UNICORN, "unicorn is required")
        hdr = emu.parse_pb_header(HEADER)
        want_build = hashlib.sha256(HEADER.read_bytes()).hexdigest()[:32]
        APP = 0x7F00000000
        so36 = HA7R5 / a7r5_run.WRITE_STEPS["D36"][0]
        so37 = HA7R5 / a7r5_run.WRITE_STEPS["D37"][0]
        so38 = HA7R5 / a7r5_run.WRITE_STEPS["D38"][0]
        stock_pages, node_vas = emu.build_synthetic_mem(hdr, APP)

        out36, pg36, _, wr36, _ = emu.run_pb_elf(so36, APP, stock_pages)
        self.assertEqual(wr36, [])
        self.assertIn(f"build {want_build}", out36)
        self.assertIn("== level 36 verdict: READY:", out36)
        self.assertIn("== done, bytes written before this line:", out36)
        self.assertEqual(pg36, stock_pages)

        out37, applied_pages, applied_maps, wr37, mu_applied = emu.run_pb_elf(so37, APP, stock_pages)
        self.assertIn("DONE: every site holds the target bytes (apply)", out37)
        self.assertEqual(len(applied_maps), 2)
        self.assertGreater(len(wr37), 0)
        for e in hdr["s0"] + hdr["ds"]:
            got = bytes(mu_applied.mem_read(APP + e["va"], e["len"]))
            want = e["changed"] if e["kind"] == 1 else e["stock"]
            self.assertEqual(got, want, f"site {hex(e['va'])}")
        blk_va = applied_maps[0][0]
        for p in hdr["ptrs"]:
            got_q = struct.unpack("<Q", mu_applied.mem_read(APP + p["va"], 8))[0]
            self.assertEqual(got_q, blk_va + p["new_off"], f"ptr {hex(p['va'])}")
        for t in hdr["trees"]:
            got_v = struct.unpack("<i", mu_applied.mem_read(node_vas[(t["va"], t["key"])] + 0x24, 4))[0]
            self.assertEqual(got_v, t["new"])

        out37_id, pg37_id, _, wr37_id, _ = emu.run_pb_elf(so37, APP, applied_pages, existing_maps=applied_maps)
        self.assertEqual(wr37_id, [])
        self.assertIn("NOTHING TO DO: every site already holds the target bytes (apply)", out37_id)
        self.assertEqual(pg37_id, applied_pages)

        # Post-apply check with simulated runtime 0x01xxxxxx label slots in seg0
        rt_pages = {k: bytearray(v) for k, v in applied_pages.items()}
        n_labels = 0
        for e in hdr["s0"] + hdr["ds"]:
            if e["kind"] == 2:
                va = APP + e["va"]
                struct.pack_into("<I", rt_pages[va & ~0xFFF], va & 0xFFF, 0x01801234)
                n_labels += 1
        self.assertEqual(n_labels, 14)
        rt_pages_ro = {k: bytes(v) for k, v in rt_pages.items()}

        out36_app, _, _, wr36_app, _ = emu.run_pb_elf(so36, APP, rt_pages_ro, existing_maps=applied_maps)
        self.assertEqual(wr36_app, [])
        self.assertIn("block in place at", out36_app)
        self.assertIn("14 runtime text", out36_app)
        self.assertIn("== level 36 verdict: APPLIED:", out36_app)

        out38, putback_pages, _, wr38, _ = emu.run_pb_elf(so38, APP, rt_pages_ro, existing_maps=applied_maps)
        self.assertIn("DONE: every site holds the target bytes (put back)", out38)
        self.assertGreater(len(wr38), 0)
        self.assertEqual(putback_pages, stock_pages)

        out38_id, _, _, wr38_id, _ = emu.run_pb_elf(so38, APP, putback_pages)
        self.assertEqual(wr38_id, [])
        self.assertIn("NOTHING TO DO: every site already holds the target bytes (put back)", out38_id)

    def test_elf_refusals_and_rollbacks(self):
        self.assertTrue(HAS_UNICORN, "unicorn is required")
        hdr = emu.parse_pb_header(HEADER)
        APP = 0x7F00000000
        so36 = HA7R5 / a7r5_run.WRITE_STEPS["D36"][0]
        so37 = HA7R5 / a7r5_run.WRITE_STEPS["D37"][0]
        so38 = HA7R5 / a7r5_run.WRITE_STEPS["D38"][0]
        stock_pages, node_vas = emu.build_synthetic_mem(hdr, APP)

        def mutate(pages_in, va: int, val: bytes) -> dict[int, bytes]:
            mut = {k: bytearray(v) for k, v in pages_in.items()}
            for i, b in enumerate(val):
                a = va + i
                mut[a & ~0xFFF][a & 0xFFF] = b
            return {k: bytes(v) for k, v in mut.items()}

        g_s0 = hdr["s0"][0]
        g_ds = next(e for e in hdr["ds"] if e["kind"] == 0)
        s_ds = next(e for e in hdr["ds"] if e["kind"] == 1)
        p_0 = hdr["ptrs"][0]
        t_0 = hdr["trees"][0]
        refusal_cases = [
            ("s0_elf_hdr_guard", mutate(stock_pages, APP + g_s0["va"], b"\xfe" * g_s0["len"])),
            ("ds_guard", mutate(stock_pages, APP + g_ds["va"], b"\xfe" * g_ds["len"])),
            ("ds_site", mutate(stock_pages, APP + s_ds["va"], b"\xfe" * s_ds["len"])),
            ("ptr_other", mutate(stock_pages, APP + p_0["va"], struct.pack("<Q", APP + 0x123456))),
            ("tree_other", mutate(stock_pages, node_vas[(t_0["va"], t_0["key"])] + 0x24, struct.pack("<i", 99999))),
        ]
        for label, bad_pages in refusal_cases:
            with self.subTest(refusal=label):
                o36, _, _, w36, _ = emu.run_pb_elf(so36, APP, bad_pages)
                self.assertIn("NOT READY", o36)
                self.assertEqual(w36, [])
                for so in (so37, so38):
                    out, _, _, wr, _ = emu.run_pb_elf(so, APP, bad_pages)
                    self.assertIn("nothing is written", out)
                    self.assertEqual(wr, [])

        _, applied_pages, applied_maps, full_wr37, _ = emu.run_pb_elf(so37, APP, stock_pages)
        rt_pages = {k: bytearray(v) for k, v in applied_pages.items()}
        for e in hdr["s0"]:
            if e["kind"] == 2:
                va = APP + e["va"]
                struct.pack_into("<I", rt_pages[va & ~0xFFF], va & 0xFFF, 0x01801234)
        rt_applied = {k: bytes(v) for k, v in rt_pages.items()}
        _, _, _, full_wr38, _ = emu.run_pb_elf(so38, APP, rt_applied, existing_maps=applied_maps)
        n37, n38 = len(full_wr37), len(full_wr38)

        for mode in ("eio", "unseen", "short"):
            for idx in (1, 10, n37 // 2, n37 - 1, n37):
                with self.subTest(op="apply", mode=mode, idx=idx):
                    out, pg, _, _, _ = emu.run_pb_elf(so37, APP, stock_pages, fault_mode=mode, fault_write_idx=idx)
                    self.assertIn("NOT DONE:", out)
                    self.assertNotIn("UNDO INCOMPLETE", out)
                    self.assertEqual(pg, stock_pages)

        for mode in ("eio", "unseen"):
            for idx in (1, 5, n38 // 2, n38 - 1, n38):
                with self.subTest(op="putback", mode=mode, idx=idx):
                    out, pg, _, _, _ = emu.run_pb_elf(
                        so38, APP, rt_applied, existing_maps=applied_maps, fault_mode=mode, fault_write_idx=idx
                    )
                    self.assertIn("NOT DONE:", out)
                    self.assertNotIn("UNDO INCOMPLETE", out)
                    self.assertEqual(pg, rt_applied)

    def test_real_firmware_emulation_and_elf(self):
        self.assertTrue(HAS_UNICORN, "unicorn is required")
        appfw_p, libobj_p, cpapp_p = _find_fw_files()
        appfw = appfw_p.read_bytes()
        libobj = libobj_p.read_bytes()
        cpapp = cpapp_p.read_bytes()

        opt_idx, elf_meta = spec.verify_appfw_and_libobj(appfw, libobj)
        words, cp_rows = cp_desc.build_cp_descriptors(cpapp)
        labs, g_sget = cp_desc.build_pool_h(appfw, libobj, opt_idx, words, cp_rows)
        rows_blob = cp_desc.build_rows_blob(appfw, opt_idx)
        image, entries = cp_desc.compile_block(rows_blob)
        geom = bds_emu.emulate_cp_geometry(cpapp, cp_rows)
        committed_doc = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertEqual(hashlib.sha256(image).hexdigest(), committed_doc["block_sha256"])
        self.assertEqual(len(geom), 9)
        self.assertEqual(bds_emu.run_block_emulation(image, entries, cpapp, libobj, cp_rows, opt_idx, labs, g_sget), 110)
        self.assertEqual(bds_emu.emulate_appfw_menu(appfw, committed_doc, libobj, cpapp, cp_rows, opt_idx, labs, g_sget), 6)

        # Full D36 -> D37 -> D36 -> D38 on real initialized appFw.so memory
        from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
        from elftools.elf.elffile import ELFFile

        ef = ELFFile(io.BytesIO(appfw))
        APP = 0x7F00000000
        loads = [s for s in ef.iter_segments() if s["p_type"] == "PT_LOAD"]
        max_end = max(s["p_vaddr"] + s["p_memsz"] for s in loads)
        APP_MEM_SZ = (max_end + 0xFFFF) & ~0xFFFF
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.reg_write(A.UC_ARM64_REG_CPACR_EL1, uc.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
        uc.mem_map(APP, APP_MEM_SZ)
        segs = []
        for s in loads:
            segs.append((APP + s["p_vaddr"], APP + s["p_vaddr"] + s["p_memsz"], s["p_offset"], s["p_flags"]))
            uc.mem_write(APP + s["p_vaddr"], appfw[s["p_offset"] : s["p_offset"] + s["p_filesz"]])
        rela = ef.get_section_by_name(".rela.dyn")
        if rela:
            for r in rela.iter_relocations():
                if r["r_info_type"] == 1027:
                    uc.mem_write(APP + r["r_offset"], struct.pack("<Q", APP + r["r_addend"]))

        STACK_INIT, STOP_INIT, BRK_INIT = 0x20000000, 0x30000000, [0x40000000]
        uc.mem_map(STACK_INIT, 0x100000)
        uc.mem_map(STOP_INIT, 0x1000)
        uc.mem_map(BRK_INIT[0], 0x4000000)
        plt = ef.get_section_by_name(".plt")
        pltr = (APP + plt["sh_addr"], APP + plt["sh_addr"] + plt["sh_size"])
        md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
        md.detail = True
        rel_plt = ef.get_section_by_name(".rela.plt")
        dynsym = ef.get_section_by_name(".dynsym")
        got_sym = {APP + r["r_offset"]: dynsym.get_symbol(r["r_info_sym"]).name for r in rel_plt.iter_relocations()}
        plt_name = {}
        for i in range(plt["sh_addr"], plt["sh_addr"] + plt["sh_size"], 4):
            ins = list(md.disasm(appfw[i : i + 8], APP + i))
            if len(ins) == 2 and ins[0].mnemonic == "adrp" and ins[1].mnemonic == "ldr":
                sym = got_sym.get(ins[0].operands[1].imm + ins[1].operands[1].mem.disp)
                if sym:
                    plt_name[APP + i] = sym

        rq = lambda a: struct.unpack("<Q", uc.mem_read(a, 8))[0]
        wq = lambda a, v: uc.mem_write(a, struct.pack("<Q", v))
        color = lambda x: struct.unpack("<I", uc.mem_read(x, 4))[0]
        set_color = lambda x, col: uc.mem_write(x, struct.pack("<I", col))

        def rot_left(x, root_ptr):
            y = rq(x + 24)
            wq(x + 24, rq(y + 16))
            if rq(y + 16):
                wq(rq(y + 16) + 8, x)
            wq(y + 8, rq(x + 8))
            if x == rq(root_ptr):
                wq(root_ptr, y)
            elif x == rq(rq(x + 8) + 16):
                wq(rq(x + 8) + 16, y)
            else:
                wq(rq(x + 8) + 24, y)
            wq(y + 16, x)
            wq(x + 8, y)

        def rot_right(x, root_ptr):
            y = rq(x + 16)
            wq(x + 16, rq(y + 24))
            if rq(y + 24):
                wq(rq(y + 24) + 8, x)
            wq(y + 8, rq(x + 8))
            if x == rq(root_ptr):
                wq(root_ptr, y)
            elif x == rq(rq(x + 8) + 24):
                wq(rq(x + 8) + 24, y)
            else:
                wq(rq(x + 8) + 16, y)
            wq(y + 24, x)
            wq(x + 8, y)

        def on_plt_init(u, addr, _sz, _):
            nm = plt_name.get(addr, "")
            if nm == "_Znwm":
                sz = u.reg_read(A.UC_ARM64_REG_X0)
                p = BRK_INIT[0]
                BRK_INIT[0] += (sz + 15) & ~15
                u.reg_write(A.UC_ARM64_REG_X0, p)
            elif "insert_and_rebalance" in nm:
                left, n, p, h = (u.reg_read(getattr(A, f"UC_ARM64_REG_X{k}")) for k in range(4))
                set_color(n, 0)
                wq(n + 8, p); wq(n + 16, 0); wq(n + 24, 0)
                if left & 1:
                    wq(p + 16, n)
                    if p == h:
                        wq(h + 8, n); wq(h + 24, n)
                    elif p == rq(h + 16):
                        wq(h + 16, n)
                else:
                    wq(p + 24, n)
                    if p == rq(h + 24):
                        wq(h + 24, n)
                x = n
                root_ptr = h + 8
                while x != rq(root_ptr) and color(rq(x + 8)) == 0:
                    xp = rq(x + 8)
                    xpp = rq(xp + 8)
                    if xp == rq(xpp + 16):
                        y = rq(xpp + 24)
                        if y and color(y) == 0:
                            set_color(xp, 1); set_color(y, 1); set_color(xpp, 0)
                            x = xpp
                        else:
                            if x == rq(xp + 24):
                                x = xp
                                rot_left(x, root_ptr)
                                xp = rq(x + 8); xpp = rq(xp + 8)
                            set_color(xp, 1); set_color(xpp, 0)
                            rot_right(xpp, root_ptr)
                    else:
                        y = rq(xpp + 16)
                        if y and color(y) == 0:
                            set_color(xp, 1); set_color(y, 1); set_color(xpp, 0)
                            x = xpp
                        else:
                            if x == rq(xp + 16):
                                x = xp
                                rot_right(x, root_ptr)
                                xp = rq(x + 8); xpp = rq(xp + 8)
                            set_color(xp, 1); set_color(xpp, 0)
                            rot_left(xpp, root_ptr)
                set_color(rq(root_ptr), 1)
            elif "Rb_tree_increment" in nm:
                n = u.reg_read(A.UC_ARM64_REG_X0)
                if rq(n + 24):
                    n = rq(n + 24)
                    while rq(n + 16):
                        n = rq(n + 16)
                else:
                    y = rq(n + 8)
                    while n == rq(y + 24):
                        n, y = y, rq(y + 8)
                    if rq(n + 24) != y:
                        n = y
                u.reg_write(A.UC_ARM64_REG_X0, n)
            elif "Rb_tree_decrement" in nm:
                n = u.reg_read(A.UC_ARM64_REG_X0)
                if struct.unpack("<I", u.mem_read(n, 4))[0] == 0 and rq(rq(n + 8) + 8) == n:
                    n = rq(n + 24)
                elif rq(n + 16):
                    y = rq(n + 16)
                    while rq(y + 24):
                        y = rq(y + 24)
                    n = y
                else:
                    y = rq(n + 8)
                    while n == rq(y + 16):
                        n, y = y, rq(y + 8)
                    n = y
                u.reg_write(A.UC_ARM64_REG_X0, n)
            elif nm in ("memcpy", "memmove"):
                dst, src, ln = (u.reg_read(getattr(A, f"UC_ARM64_REG_X{k}")) for k in range(3))
                if ln:
                    u.mem_write(dst, bytes(u.mem_read(src, ln)))
                u.reg_write(A.UC_ARM64_REG_X0, dst)
            elif nm == "memset":
                dst, val, ln = (u.reg_read(getattr(A, f"UC_ARM64_REG_X{k}")) for k in range(3))
                if ln:
                    u.mem_write(dst, bytes([val & 0xFF]) * ln)
                u.reg_write(A.UC_ARM64_REG_X0, dst)
            u.reg_write(A.UC_ARM64_REG_PC, u.reg_read(A.UC_ARM64_REG_X30))

        uc.hook_add(UC_HOOK_CODE, on_plt_init, begin=pltr[0], end=pltr[1])
        uc.reg_write(A.UC_ARM64_REG_SP, STACK_INIT + 0x80000)
        uc.reg_write(A.UC_ARM64_REG_X30, STOP_INIT)
        uc.emu_start(APP + MENU_STATIC_INIT, STOP_INIT, count=50_000_000)
        self.assertEqual(uc.reg_read(A.UC_ARM64_REG_PC), STOP_INIT)

        snap_s0 = [(int(e["va"], 16), e["len"], bytes(uc.mem_read(APP + int(e["va"], 16), e["len"]))) for e in committed_doc["s0_patches"] + committed_doc["label_slots"]]
        snap_ds = [(int(e["va"], 16), e["len"], bytes(uc.mem_read(APP + int(e["va"], 16), e["len"]))) for e in committed_doc["ds_patches"]]
        snap_ptr = [(int(p["va"], 16), bytes(uc.mem_read(APP + int(p["va"], 16), 8))) for p in committed_doc["ptrs"]]

        map_lines = []
        for lo, hi, foff, flags in segs:
            perm = ("r" if flags & 4 else "-") + ("w" if flags & 2 else "-") + ("x" if flags & 1 else "-") + "p"
            map_lines.append(f"{lo & ~0xFFF:x}-{(hi + 0xFFF) & ~0xFFF:x} {perm} {foff & ~0xFFF:08x} fd:00 42 /usr/lib/appFw.so\n")
        maps_real = "".join(map_lines).encode()

        SO_BASE, MMAP_VA = [0x10000000], [0x50000000]

        def run_in_live_uc(so_path: Path) -> bytes:
            base = SO_BASE[0]
            SO_BASE[0] += 0x100000
            uc.mem_map(base, 0x100000)
            ctor = emu.load_pb_so(uc, base, so_path)
            state = {"out": bytearray(), "files": {}, "fd": 10}
            X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")

            def cstr(va):
                b = bytearray()
                while (c0 := uc.mem_read(va + len(b), 1)[0]):
                    b.append(c0)
                return b.decode()

            def svc(u, *_):
                nr, a = u.reg_read(X(8)), [u.reg_read(X(i)) for i in range(6)]
                ret = 0
                if nr == 56:
                    ret = state["fd"]
                    state["fd"] += 1
                    state["files"][ret] = [cstr(a[1]), 0]
                elif nr == 57:
                    state["files"].pop(a[0], None)
                elif nr == 63:
                    nm, pos = state["files"][a[0]]
                    chunk = maps_real[pos : pos + a[2]] if nm == "/proc/self/maps" else b""
                    if chunk:
                        u.mem_write(a[1], chunk)
                    state["files"][a[0]][1] += len(chunk)
                    ret = len(chunk)
                elif nr == 64:
                    state["out"] += u.mem_read(a[1], a[2])
                    ret = a[2]
                elif nr == 67:
                    u.mem_write(a[1], bytes(u.mem_read(a[3], a[2])))
                    ret = a[2]
                elif nr == 68:
                    u.mem_write(a[3], bytes(u.mem_read(a[1], a[2])))
                    ret = a[2]
                elif nr in (61, 174, 175):
                    ret = 0
                elif nr == 222:
                    sz = (a[1] + 0xFFF) & ~0xFFF
                    va = MMAP_VA[0]
                    MMAP_VA[0] += max(sz, 0x10000)
                    u.mem_map(va, sz)
                    ret = va
                elif nr == 215:
                    ret = 0
                else:
                    raise AssertionError(f"unexpected svc {nr}")
                u.reg_write(X(0), ret & 0xFFFFFFFFFFFFFFFF)

            hk = uc.hook_add(UC_HOOK_INTR, svc)
            try:
                uc.reg_write(A.UC_ARM64_REG_SP, STACK_INIT + 0x80000)
                uc.reg_write(A.UC_ARM64_REG_X30, STOP_INIT)
                uc.emu_start(ctor, STOP_INIT, count=20_000_000)
                pc_now = uc.reg_read(A.UC_ARM64_REG_PC)
                self.assertEqual(pc_now, STOP_INIT, f"pc={pc_now:#x}\n{state['out'].decode('utf8', 'replace')[-1500:]}")
            finally:
                uc.hook_del(hk)
            return bytes(state["out"])

        so36 = HA7R5 / a7r5_run.WRITE_STEPS["D36"][0]
        so37 = HA7R5 / a7r5_run.WRITE_STEPS["D37"][0]
        so38 = HA7R5 / a7r5_run.WRITE_STEPS["D38"][0]

        out_pre = run_in_live_uc(so36)
        self.assertIn(b"== level 36 verdict: READY:", out_pre)
        a7r5_run.use("D36")
        r_pre = a7r5_run.write_result(out_pre)
        self.assertEqual(r_pre["s3"]["outcome"], "READY")
        self.assertTrue(r_pre["s3"]["ok"])
        self.assertEqual(r_pre["problems"], 0)
        self.assertTrue(r_pre["header_ok"])
        self.assertTrue(r_pre["complete"])

        out_apply = run_in_live_uc(so37)
        self.assertIn(b"DONE: every site holds the target bytes (apply)", out_apply)
        a7r5_run.use("D37")
        r_apply = a7r5_run.write_result(out_apply)
        self.assertEqual(r_apply["s3"]["outcome"], "DONE")
        self.assertTrue(r_apply["s3"]["ok"])
        self.assertEqual(r_apply["problems"], 0)

        out_post = run_in_live_uc(so36)
        self.assertIn(b"== level 36 verdict: APPLIED:", out_post)
        self.assertIn(b"sites: 0 stock, 54 target; label slots: 0 runtime text, 14 the file's", out_post)
        a7r5_run.use("D36")
        r_post = a7r5_run.write_result(out_post)
        self.assertEqual(r_post["s3"]["outcome"], "APPLIED")
        self.assertTrue(r_post["s3"]["ok"])
        self.assertEqual(r_post["problems"], 0)

        out_put = run_in_live_uc(so38)
        self.assertIn(b"DONE: every site holds the target bytes (put back)", out_put)
        a7r5_run.use("D38")
        r_put = a7r5_run.write_result(out_put)
        self.assertEqual(r_put["s3"]["outcome"], "DONE")
        self.assertTrue(r_put["s3"]["ok"])
        self.assertEqual(r_put["problems"], 0)
        a7r5_run.use("check")

        for va, ln, old_b in snap_s0 + snap_ds:
            self.assertEqual(bytes(uc.mem_read(APP + va, ln)), old_b, hex(va))
        for va, old_q in snap_ptr:
            self.assertEqual(bytes(uc.mem_read(APP + va, 8)), old_q, hex(va))


if __name__ == "__main__":
    unittest.main()
