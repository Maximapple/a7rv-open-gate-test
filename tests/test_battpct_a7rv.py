"""Offline Unicorn and lifecycle tests for battpct_a7r5_v1 (ILCE-7RM5 A7R V 4.00)."""
import json
import os
import struct
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CT6 = ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
sys.path.insert(0, str(CT6))
sys.path.insert(0, str(CT6.parent / "CT1_usb_first_contact"))
import a7r5_apply  # noqa: E402
import ct1_common as c  # noqa: E402
import ct6_level1_run  # noqa: E402
import a7r5_run  # noqa: E402

DESIGN = ROOT / "windows/tools/modding/designs/battpct_a7r5_v1.json"
HEADER = CT6 / "helper/expected_pb_battpct_a7r5_v1.h"

CTN_USING = (
    0x1B6F2CC,
    0x1B6F340,
    bytes.fromhex(
        "fd7bbda9fd030091f35301a9b3830091f40300aae00313aac9374c94ce3d359400004039c0010034"
        "45e234940000403960010035408c8052a3c30091a2a30091a1930091a02700b9e099805260cc1fb8"
        "a02b00b9e00314aa2f9aff97e00313aaee364c9420008052f35341a9fd7bc3a8c0035fd6"
    ),
)
CTN_SUB = (
    0x1B6F340,
    0x1B6F3B4,
    bytes.fromhex(
        "fd7bbda9fd030091f35301a9b3830091f40300aae00313aaac374c94bb3d359400004039c0010034"
        "28e234940000403960010035408c8052a3c30091a2a30091a1930091a02700b9e099805260cc1fb8"
        "a02b00b9e00314aa129aff97e00313aad1364c9420008052f35341a9fd7bc3a8c0035fd6"
    ),
)
START_A = (
    0x20C9698,
    0x20C96F8,
    bytes.fromhex(
        "e0031baadbce3694e0d41f941c0040397c010034e00313aad6ce369455791f941c004039a0bf40b9"
        "1c001c2ae00313aa9c0300529c1f005305ce3694e0031baa03ce3694dc000034428c8052e00314aa"
        "216a805211f6ff97cbffff17a0878052"
    ),
)
START_B = (
    0x20C9B58,
    0x20C9BAC,
    bytes.fromhex(
        "accd3694b1d31f941b0040391b010034e00313aaa7cd369426781f941b004039e00313aa7b030052"
        "d9cc3694baa30391e0031aaad6cc3694db0000349f070071428c805221daff54416a805263feff17"
        "a0878052"
    ),
)
PCT_USING = (
    0x23DAF14,
    0x23DAFC8,
    bytes.fromhex(
        "3f3c00b9f40303aae1040054607841b9e0030035605841b975804639204800b9614a40b9826a40b9"
        "e003212a5f080071007c1f5300009f1a3f000071603201390100805280a2423960360139e0c79f1a"
        "a002002a80000035da93d0971f000071e1179f1a802240b9613a01391f04007121020054817a41b9"
        "3f000071410080520000811a603200b9130000141f0c0071a10000540000801215008052204800b9"
        "e0ffff17800240b995224139604a00b9dcffff17"
    ),
)
PCT_TOTAL = (
    0x23DB434,
    0x23DB494,
    bytes.fromhex(
        "800240b9816a40b90000010b604a00b980008052603200b9802241396000003580c2423940000034"
        "7f4200b9614a40b9000080523f0000710d010054802241398004003581c24239810000359592d097"
        "1f000071e0179f1a603a013980f240b9"
    ),
)


def _emulate_caution(slice_info: tuple, pid: str, patched: bool) -> list:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X30

    design = json.loads(DESIGN.read_text(encoding="utf8"))
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, sz in ((0x1B55000, 0x2000), (0x1B6F000, 0x1000), (0x28A7000, 0x1000), (0x28BE000, 0x1000), (0x2E7C000, 0x2000), (0x7000000, 0x10000)):
        mu.mem_map(base, sz)

    code = bytearray(slice_info[2])
    if patched:
        p = next(x for x in design["patches"] if x["id"] == pid)
        rel = int(p["file_off"], 16) - slice_info[0]
        code[rel:rel + 4] = bytes.fromhex(p["new"])
    mu.mem_write(slice_info[0], bytes(code))

    ret_insn = b"\xc0\x03\x5f\xd6"
    for addr in (0x1B55BE0, 0x28A7C08, 0x28BEA20, 0x28BEA48, 0x2E7D208, 0x2E7CEE4):
        mu.mem_write(addr, ret_insn)
    ng_ptr, acc_ptr = 0x7001000, 0x7001010
    mu.mem_write(ng_ptr, b"\x01")
    mu.mem_write(acc_ptr, b"\x00")

    dialogs = []
    done = 0x7002000
    mu.mem_write(done, ret_insn)

    def on_code(uc, addr, _sz, _ud):
        if addr in (0x28BEA20, 0x28BEA48):
            uc.reg_write(UC_ARM64_REG_X0, ng_ptr)
        elif addr == 0x28A7C08:
            uc.reg_write(UC_ARM64_REG_X0, acc_ptr)
        elif addr == 0x1B55BE0:
            x1 = uc.reg_read(UC_ARM64_REG_X1)
            dialogs.append(struct.unpack("<I", uc.mem_read(x1, 4))[0])
        elif addr == done:
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM64_REG_SP, 0x700E000)
    mu.reg_write(UC_ARM64_REG_X0, 0x7003000)
    mu.reg_write(UC_ARM64_REG_X30, done)
    mu.emu_start(slice_info[0], done + 4, count=200)
    return dialogs


def _emulate_startup_caution(which: str, patched: bool) -> bool:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_W28, UC_ARM64_REG_X0, UC_ARM64_REG_X19, UC_ARM64_REG_X20, UC_ARM64_REG_X27, UC_ARM64_REG_X29

    design = json.loads(DESIGN.read_text(encoding="utf8"))
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, sz in ((0x20C6000, 0x5000), (0x28A7000, 0x1000), (0x28BE000, 0x1000), (0x2E7C000, 0x2000), (0x7000000, 0x10000)):
        mu.mem_map(base, sz)

    slice_info = START_A if which == "A" else START_B
    pid = "CTN-start-A" if which == "A" else "CTN-start-B"
    code = bytearray(slice_info[2])
    if patched:
        p = next(x for x in design["patches"] if x["id"] == pid)
        rel = int(p["file_off"], 16) - slice_info[0]
        code[rel:rel + 4] = bytes.fromhex(p["new"])
    mu.mem_write(slice_info[0], bytes(code))

    ret_insn = b"\xc0\x03\x5f\xd6"
    for addr in (0x2E7D208, 0x2E7CEE4, 0x28BEA20, 0x28A7C08, 0x20C6F30, 0x20C96E0, 0x20C9530, 0x20C961C, 0x20C96F4, 0x20C9BA8):
        if which == "A" and addr == 0x20C96E0:
            continue
        mu.mem_write(addr, ret_insn)
    ng_ptr, acc_ptr = 0x7001000, 0x7001010
    mu.mem_write(ng_ptr, b"\x01")
    mu.mem_write(acc_ptr, b"\x00")

    triggered = [False]

    def on_code(uc, addr, _sz, _ud):
        if addr == 0x28BEA20:
            uc.reg_write(UC_ARM64_REG_X0, ng_ptr)
        elif addr == 0x28A7C08:
            uc.reg_write(UC_ARM64_REG_X0, acc_ptr)
        elif addr in (0x20C6F30, 0x20C9530) or (which == "B" and addr == 0x20C96E0):
            triggered[0] = True
            uc.emu_stop()
        elif addr in (0x20C96F4, 0x20C9BA8):
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM64_REG_SP, 0x700D000)
    mu.reg_write(UC_ARM64_REG_X29, 0x700D100)
    mu.mem_write(0x700D100 + 0xBC, struct.pack("<I", 0))
    mu.reg_write(UC_ARM64_REG_X19, 0x7004000)
    mu.reg_write(UC_ARM64_REG_X20, 0x7005000)
    mu.reg_write(UC_ARM64_REG_X27, 0x7006000)
    mu.reg_write(UC_ARM64_REG_W28, 0 if which == "A" else 1)
    mu.emu_start(slice_info[0], slice_info[1], count=200)
    return triggered[0]


def _emulate_percentage_using(patched: bool) -> tuple:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_W0, UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X19, UC_ARM64_REG_X3

    design = json.loads(DESIGN.read_text(encoding="utf8"))
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, sz in ((0x17FF000, 0x2000), (0x23DA000, 0x2000), (0x7000000, 0x10000)):
        mu.mem_map(base, sz)

    code = bytearray(PCT_USING[2])
    if patched:
        for pid in ("PCT-using-1", "PCT-using-2"):
            p = next(x for x in design["patches"] if x["id"] == pid)
            rel = int(p["file_off"], 16) - PCT_USING[0]
            code[rel:rel + 4] = bytes.fromhex(p["new"])
    mu.mem_write(PCT_USING[0], bytes(code))
    mu.mem_write(0x17FFED4, b"\xc0\x03\x5f\xd6")
    mu.mem_write(0x23DAFE8, b"\xc0\x03\x5f\xd6")

    out_obj = 0x7002000
    in_obj = 0x7003000
    mu.mem_write(in_obj + 0x178, struct.pack("<I", 0))
    mu.mem_write(in_obj + 0x158, struct.pack("<I", 75))
    mu.mem_write(in_obj + 0x1A0, b"\x01")
    mu.mem_write(in_obj + 0x68, struct.pack("<I", 2))
    mu.mem_write(in_obj + 0x20, struct.pack("<I", 1))

    def on_code(uc, addr, _sz, _ud):
        if addr == 0x17FFED4:
            uc.reg_write(UC_ARM64_REG_W0, 0)
        elif addr == 0x23DAFE8:
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM64_REG_SP, 0x700E000)
    mu.reg_write(UC_ARM64_REG_X19, out_obj)
    mu.reg_write(UC_ARM64_REG_X0, 1)
    mu.reg_write(UC_ARM64_REG_X1, out_obj)
    mu.reg_write(UC_ARM64_REG_X3, in_obj)
    mu.emu_start(PCT_USING[0], 0x23DAFEC, count=200)
    pct_val = struct.unpack("<i", mu.mem_read(out_obj + 0x48, 4))[0]
    show_pct = mu.mem_read(out_obj + 0x4E, 1)[0]
    return pct_val, show_pct


def _emulate_percentage_total(patched: bool) -> int:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_W0, UC_ARM64_REG_X19, UC_ARM64_REG_X20

    design = json.loads(DESIGN.read_text(encoding="utf8"))
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, sz in ((0x17FF000, 0x2000), (0x23DB000, 0x1000), (0x7000000, 0x10000)):
        mu.mem_map(base, sz)

    code = bytearray(PCT_TOTAL[2])
    if patched:
        for pid in ("PCT-tot-1", "PCT-tot-2", "PCT-tot-3", "PCT-tot-4"):
            p = next(x for x in design["patches"] if x["id"] == pid)
            rel = int(p["file_off"], 16) - PCT_TOTAL[0]
            code[rel:rel + 4] = bytes.fromhex(p["new"])
    mu.mem_write(PCT_TOTAL[0], bytes(code))
    mu.mem_write(0x23DB504, bytes.fromhex("00008052e1ffff17"))  # mov w0, #0; b #0x23db48c
    mu.mem_write(0x17FFED4, b"\xc0\x03\x5f\xd6")

    out_obj = 0x7002000
    in_obj = 0x7003000
    mu.mem_write(in_obj + 0x0, struct.pack("<I", 75))
    mu.mem_write(in_obj + 0x68, struct.pack("<I", 0))
    mu.mem_write(in_obj + 0x48, b"\x01")
    mu.mem_write(in_obj + 0xB0, b"\x01")

    def on_code(uc, addr, _sz, _ud):
        if addr == 0x17FFED4:
            uc.reg_write(UC_ARM64_REG_W0, 0)
        elif addr == 0x23DB490:
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.reg_write(UC_ARM64_REG_SP, 0x700E000)
    mu.reg_write(UC_ARM64_REG_X19, out_obj)
    mu.reg_write(UC_ARM64_REG_X20, in_obj)
    mu.emu_start(PCT_TOTAL[0], PCT_TOTAL[1], count=200)
    return mu.mem_read(out_obj + 0x4E, 1)[0]


def _emulate_pb_elf(so_path: Path, appfw_mem: bytearray, dirty_guard: bool = False) -> str:
    """Run libJit_a7r5_P36/P37/P38 constructor in AArch64 Unicorn with /proc/self/maps and /proc/self/mem."""
    from elftools.elf.elffile import ELFFile
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
    from unicorn.arm64_const import (
        UC_ARM64_REG_X0,
        UC_ARM64_REG_X1,
        UC_ARM64_REG_X2,
        UC_ARM64_REG_X3,
        UC_ARM64_REG_X8,
        UC_ARM64_REG_X30,
        UC_ARM64_REG_SP,
    )

    AP_BASE = 0x10000000
    AP_END = 0x15020000
    ELF_BASE = 0x20000000

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.mem_map(ELF_BASE, 0x40000)
    mu.mem_map(0x21000000, 0x10000)

    init_arr_sec = None
    with open(so_path, "rb") as f:
        elf = ELFFile(f)
        for seg in elf.iter_segments():
            if seg["p_type"] == "PT_LOAD":
                mu.mem_write(ELF_BASE + seg["p_vaddr"], seg.data())
        for sec in elf.iter_sections():
            if sec["sh_type"] == "SHT_RELA":
                for rel in sec.iter_relocations():
                    if rel["r_info_type"] == 1027:
                        mu.mem_write(ELF_BASE + rel["r_offset"], struct.pack("<Q", ELF_BASE + rel["r_addend"]))
        sec = elf.get_section_by_name(".init_array")
        if sec is not None:
            init_arr_sec = (sec["sh_addr"], sec["sh_size"])

    init_arr = []
    if init_arr_sec is not None:
        raw_ia = bytes(mu.mem_read(ELF_BASE + init_arr_sec[0], init_arr_sec[1]))
        for off in range(0, len(raw_ia), 8):
            val = struct.unpack_from("<Q", raw_ia, off)[0]
            if val:
                init_arr.append(val)

    maps_bytes = f"{AP_BASE:x}-{AP_END:x} r-xp 00000000 00:00 1 /usr/lib/appFw.so\n".encode("ascii")
    guard_mem = bytearray(appfw_mem)
    if dirty_guard:
        guard_mem[0x23DAF18] ^= 0xFF

    fds = {}
    next_fd = [10]
    result_buf = bytearray()

    def on_intr(uc, _intno, _ud):
        nr = uc.reg_read(UC_ARM64_REG_X8)
        x0 = uc.reg_read(UC_ARM64_REG_X0)
        x1 = uc.reg_read(UC_ARM64_REG_X1)
        x2 = uc.reg_read(UC_ARM64_REG_X2)
        x3 = uc.reg_read(UC_ARM64_REG_X3)

        def read_cstr(addr):
            out = bytearray()
            while True:
                b = bytes(uc.mem_read(addr + len(out), 1))[0]
                if b == 0 or len(out) > 256:
                    break
                out.append(b)
            return out.decode("ascii", "replace")

        if nr == 56:  # openat
            p = read_cstr(x1)
            fd = next_fd[0]
            next_fd[0] += 1
            if p.endswith("/proc/self/maps"):
                fds[fd] = ("maps", 0)
            elif p.endswith("/proc/self/mem"):
                fds[fd] = ("mem", 0)
            elif "readcheck_result.txt" in p:
                fds[fd] = ("out", 0)
            else:
                fd = -2
            uc.reg_write(UC_ARM64_REG_X0, fd & 0xFFFFFFFFFFFFFFFF)
        elif nr == 63:  # read
            kind, pos = fds.get(x0, ("none", 0))
            if kind == "maps":
                chunk = maps_bytes[pos:pos + x2]
                uc.mem_write(x1, chunk)
                fds[x0] = ("maps", pos + len(chunk))
                uc.reg_write(UC_ARM64_REG_X0, len(chunk))
            else:
                uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 64:  # write
            kind, _ = fds.get(x0, ("none", 0))
            if kind == "out":
                result_buf.extend(bytes(uc.mem_read(x1, x2)))
            uc.reg_write(UC_ARM64_REG_X0, x2)
        elif nr == 67:  # pread64
            off = x3 - AP_BASE
            if 0 <= off and off + x2 <= len(guard_mem):
                uc.mem_write(x1, bytes(guard_mem[off:off + x2]))
                uc.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 68:  # pwrite64
            off = x3 - AP_BASE
            if 0 <= off and off + x2 <= len(guard_mem):
                guard_mem[off:off + x2] = bytes(uc.mem_read(x1, x2))
                uc.reg_write(UC_ARM64_REG_X0, x2)
            else:
                uc.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 57:  # close
            fds.pop(x0, None)
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 175:  # geteuid
            uc.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 93:  # exit
            uc.emu_stop()
        else:
            uc.reg_write(UC_ARM64_REG_X0, (-38) & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, on_intr)
    mu.reg_write(UC_ARM64_REG_SP, 0x2100E000)
    sentinel = ELF_BASE + 0x3F000
    mu.mem_write(sentinel, b"\xd5\x03\x20\x1f")
    for fn in init_arr:
        mu.reg_write(UC_ARM64_REG_X0, 0)
        mu.reg_write(UC_ARM64_REG_X30, sentinel)
        mu.emu_start(fn, sentinel, count=500000)
    appfw_mem[:] = guard_mem
    return result_buf.decode("utf8", "replace")


class BattPctA7RVTests(unittest.TestCase):
    def test_libraries_are_present_and_pinned(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        for step in ("P36", "P37", "P38"):
            name, sha, _ = a7r5_run.WRITE_STEPS[step]
            p = a7r5_run.S3 / name
            self.assertTrue(p.is_file(), name)
            self.assertLess(p.stat().st_size, ct6_level1_run.LIB_MAX)
            self.assertEqual(c.sha256(p.read_bytes()), sha, step)
            self.assertEqual(a7r5_run.DESIGN_BUILD[step], design["build_id"])
        self.assertEqual(ct6_level1_run.DESIGN_BUILD["battpct_a7r5_v1"], design["build_id"])
        self.assertEqual(a7r5_run.LEVELS["P36"], 3936)
        self.assertEqual(a7r5_run.LEVELS["P37"], 3937)
        self.assertEqual(a7r5_run.LEVELS["P38"], 3938)
        self.assertEqual(len(a7r5_run.LEVELS), len(set(a7r5_run.LEVELS.values())))
        self.assertIn("P36", a7r5_run.READ_ONLY_STEPS)

    def test_design_and_header_consistency(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        self.assertEqual(design["design"], "battpct_a7r5_v1")
        self.assertEqual(len(design["patches"]), 16)
        self.assertEqual(len(design["guards"]), 8)
        text = HEADER.read_text(encoding="utf8")
        self.assertIn('#define PB_DESIGN "battpct_a7r5_v1"', text)
        self.assertIn('#define PB_LIB "appFw.so"', text)
        self.assertIn(f'#define PB_BUILD "{design["build_id"]}"', text)
        self.assertIn("0x23daf2c", text)
        self.assertIn("0x20c9b74", text)

        appfw = os.environ.get("A7RV_APPFW")
        if appfw and Path(appfw).is_file():
            raw = Path(appfw).read_bytes()
            self.assertEqual(c.sha256(raw), design["artifact_sha256"]["appFw.so"])
            for g in design["guards"]:
                off = int(g["file_off"], 16)
                self.assertEqual(raw[off:off + g["length"]], bytes.fromhex(g["bytes"]), g["note"])
            for p in design["patches"]:
                off = int(p["file_off"], 16)
                self.assertEqual(raw[off:off + p["length"]], bytes.fromhex(p["old"]), p["id"])

    def test_plan_launchers_and_kit_options(self):
        self.assertEqual(a7r5_apply.STEPS["battpct-check"], ("P36",))
        self.assertEqual(a7r5_apply.STEPS["battpct"], ("P37",))
        self.assertEqual(a7r5_apply.STEPS["battpct-putback"], ("P38",))
        self.assertEqual(a7r5_apply.one_session_plan(("P37",), False), ("P37",))
        for rel in (
            "linux/battpct_apply.sh",
            "linux/battpct_putback.sh",
            "macos/battpct_apply.command",
            "macos/battpct_putback.command",
            "windows/battpct_apply.cmd",
            "windows/battpct_putback.cmd",
        ):
            self.assertTrue((ROOT / rel).is_file(), rel)
        d = json.loads((ROOT / "desktop/kit_options.json").read_text(encoding="utf8"))
        args = [tuple(a["args"]) for a in d["actions"]]
        self.assertIn(("battpct",), args)
        self.assertIn(("battpct-putback",), args)
        self.assertIn(("battpct-check",), args)
        self.assertIn(("--batt-pct",), [tuple(b["args"]) for b in d["boxes"]])
        self.assertIn("--batt-pct", d["extra"])

    def test_unicorn_caution_and_percentage_behavior(self):
        self.assertEqual(_emulate_caution(CTN_USING, "CTN-using", patched=False), [0x462])
        self.assertEqual(_emulate_caution(CTN_USING, "CTN-using", patched=True), [])
        self.assertEqual(_emulate_caution(CTN_SUB, "CTN-sub", patched=False), [0x462])
        self.assertEqual(_emulate_caution(CTN_SUB, "CTN-sub", patched=True), [])
        self.assertTrue(_emulate_startup_caution("A", patched=False))
        self.assertFalse(_emulate_startup_caution("A", patched=True))
        self.assertTrue(_emulate_startup_caution("B", patched=False))
        self.assertFalse(_emulate_startup_caution("B", patched=True))

        pct_stock, show_stock = _emulate_percentage_using(patched=False)
        self.assertEqual((pct_stock, show_stock), (75, 0))
        pct_patch, show_patch = _emulate_percentage_using(patched=True)
        self.assertEqual((pct_patch, show_patch), (75, 1))

        self.assertEqual(_emulate_percentage_total(patched=False), 0)
        self.assertEqual(_emulate_percentage_total(patched=True), 1)

    def test_unicorn_elf_lifecycle_and_guard_refusal(self):
        design = json.loads(DESIGN.read_text(encoding="utf8"))
        appfw_mem = bytearray(0x2500000)
        for g in design["guards"]:
            off = int(g["file_off"], 16)
            appfw_mem[off:off + g["length"]] = bytes.fromhex(g["bytes"])
        for p in design["patches"]:
            off = int(p["file_off"], 16)
            appfw_mem[off:off + p["length"]] = bytes.fromhex(p["old"])
        stock_snap = bytes(appfw_mem)

        # P36 check -> READY, zero writes
        out36 = _emulate_pb_elf(a7r5_run.S3 / "libJit_a7r5_P36.so", appfw_mem)
        self.assertIn("readcheck 1 level 36", out36)
        self.assertIn(f"build {design['build_id']}", out36)
        self.assertIn("== level 36 verdict: READY", out36)
        self.assertEqual(bytes(appfw_mem), stock_snap)

        # Dirty guard refuses P37 apply with 0 writes
        dirty = bytearray(stock_snap)
        out37_bad = _emulate_pb_elf(a7r5_run.S3 / "libJit_a7r5_P37.so", dirty, dirty_guard=True)
        self.assertIn("!! refused:", out37_bad)
        self.assertNotIn("DONE:", out37_bad)
        self.assertEqual(dirty[0x23DAF2C:0x23DAF30], bytes.fromhex("75804639"))

        # P37 apply -> writes all 16 sites
        out37 = _emulate_pb_elf(a7r5_run.S3 / "libJit_a7r5_P37.so", appfw_mem)
        self.assertIn("DONE: every site holds the target bytes (apply)", out37)
        for p in design["patches"]:
            off = int(p["file_off"], 16)
            self.assertEqual(appfw_mem[off:off + p["length"]], bytes.fromhex(p["new"]))

        # P36 check while applied -> APPLIED
        out36_app = _emulate_pb_elf(a7r5_run.S3 / "libJit_a7r5_P36.so", appfw_mem)
        self.assertIn("== level 36 verdict: APPLIED", out36_app)

        # P38 putback -> exact stock restoration
        out38 = _emulate_pb_elf(a7r5_run.S3 / "libJit_a7r5_P38.so", appfw_mem)
        self.assertIn("DONE: every site holds the target bytes (put back)", out38)
        self.assertEqual(bytes(appfw_mem), stock_snap)

    def test_a7r5_apply_dry_run_and_selftest(self):
        for cmd_args in (
            ["battpct-check", "--dry-run"],
            ["battpct", "--dry-run"],
            ["battpct-putback", "--dry-run"],
            ["battpct-check", "--selftest"],
            ["battpct", "--selftest"],
            ["battpct-putback", "--selftest"],
            ["--battpct-only", "--selftest"],
            ["--battpct-putback", "--selftest"],
            ["apply", "--batt-pct", "--selftest"],
            ["putback", "--batt-pct", "--selftest"],
        ):
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(CT6 / "a7r5_apply.py"), *cmd_args],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(r.returncode, 0, f"{cmd_args} failed:\n{r.stdout}\n{r.stderr}")


if __name__ == "__main__":
    unittest.main()
