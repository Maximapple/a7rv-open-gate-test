"""Unit and Unicorn emulation tests for ibisroll_a7r5_v1 (A7R V 4.00)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM64, UC_HOOK_CODE, UC_HOOK_INTR, UC_MODE_ARM, UC_PROT_EXEC, UC_PROT_READ, UC_PROT_WRITE, Uc
from unicorn.arm64_const import (
    UC_ARM64_REG_CPACR_EL1,
    UC_ARM64_REG_LR,
    UC_ARM64_REG_SP,
    UC_ARM64_REG_X0,
    UC_ARM64_REG_X1,
    UC_ARM64_REG_X2,
    UC_ARM64_REG_X3,
    UC_ARM64_REG_X8,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CT6_DIR = REPO_ROOT / "windows/tools/camera_tests/CT6_memory_read_check"
HELPER_A7R5 = CT6_DIR / "helper_a7r5"
MOD_DIR = REPO_ROOT / "windows/tools/modding/a7r5"

sys.path.insert(0, str(CT6_DIR))
sys.path.insert(0, str(MOD_DIR))
import a7r5_run  # noqa: E402
import build_ibisroll_a7r5 as ibis_build  # noqa: E402

CPAPP_PATH = Path(
    os.environ.get("A7RV_CPAPP_B")
    or os.environ.get("A7RV_CPAPP")
    or (
        Path(os.environ["A7RV_FW_DEV"]) / "nflasha8_unpacked/cpapp-b.bin"
        if os.environ.get("A7RV_FW_DEV")
        else REPO_ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha8/cpapp-b.bin"
    )
)


def _run_words_so_in_unicorn(
    so_path: Path, cp_ram: bytearray, fail_dma_write_at: int | None = None
) -> tuple[str, int]:
    """Load libJit_a7r5_ibis{16,17}.so in Unicorn and run its DT_INIT_ARRAY constructor against cp_ram."""
    so_raw = so_path.read_bytes()
    elf = ELFFile(io.BytesIO(so_raw))

    IMG_SO = 0x40000000
    DMA_VA = 0x42000000
    DMA_PHYS = 0x410000000
    STACK_TOP = 0x50100000
    TRAMP = 0x58000000
    STOP = 0x60000000

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(UC_ARM64_REG_CPACR_EL1, mu.reg_read(UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    mu.mem_map(IMG_SO, 0x100000, UC_PROT_READ | UC_PROT_WRITE | UC_PROT_EXEC)
    mu.mem_map(DMA_VA, 0x10000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(0x50000000, 0x100000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(TRAMP, 0x10000, UC_PROT_READ | UC_PROT_EXEC)
    mu.mem_map(STOP, 0x1000, UC_PROT_READ | UC_PROT_EXEC)

    for s in elf.iter_segments():
        if s["p_type"] == "PT_LOAD":
            mu.mem_write(IMG_SO + s["p_vaddr"], so_raw[s["p_offset"] : s["p_offset"] + s["p_filesz"]])
    rela = elf.get_section_by_name(".rela.dyn")
    if rela:
        for r in rela.iter_relocations():
            if r["r_info_type"] == 1027:
                mu.mem_write(IMG_SO + r["r_offset"], struct.pack("<Q", IMG_SO + r["r_addend"]))

    symtab = list(elf.get_section_by_name(".dynsym").iter_symbols())
    rela_plt = elf.get_section_by_name(".rela.plt")
    ret_insn = bytes.fromhex("c0035fd6")
    plt_tramps: dict[str, int] = {}
    for idx, r in enumerate(rela_plt.iter_relocations()):
        name = symtab[r["r_info_sym"]].name
        t = TRAMP + 0x100 * (idx + 1)
        mu.mem_write(t, ret_insn)
        mu.mem_write(IMG_SO + r["r_offset"], struct.pack("<Q", t))
        plt_tramps[name] = t

    init_sec = elf.get_section_by_name(".init_array")
    assert init_sec and init_sec["sh_size"] >= 8
    ctor_addr = struct.unpack("<Q", bytes(mu.mem_read(IMG_SO + init_sec["sh_addr"], 8)))[0]

    vfs = {
        "/proc/version": b"Linux 4.19\n",
        "/proc/cmdline": b"quiet\n",
        "/proc/mounts": b"proc /proc proc rw 0 0\n",
        "/proc/iomem": b"00000000-00000fff : ram\n",
        "/proc/modules": b"",
        "/proc/self/status": b"Uid:\t0\t0\t0\t0\n",
        "/proc/self/maps": b"",
        "/dev/mem": None,
    }
    fds: dict[int, dict] = {}
    next_fd = 10
    dma_writes = 0
    result_buf = bytearray()

    def _cstr(addr: int) -> str:
        raw = bytes(mu.mem_read(addr, 256))
        return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")

    def hook_code(u, addr, size, _):
        nonlocal dma_writes
        if addr == plt_tramps.get("_Z9dmm_allocjPj"):
            h_ptr = u.reg_read(UC_ARM64_REG_X1)
            u.mem_write(h_ptr, struct.pack("<I", 42))
            u.reg_write(UC_ARM64_REG_X0, DMA_PHYS)
        elif addr == plt_tramps.get("_Z8dmm_freej"):
            u.reg_write(UC_ARM64_REG_X0, 0)
        elif addr == plt_tramps.get("sen_dma_transfer"):
            dirc = u.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF
            src = u.reg_read(UC_ARM64_REG_X1)
            dst = u.reg_read(UC_ARM64_REG_X2)
            sz = u.reg_read(UC_ARM64_REG_X3) & 0xFFFFFFFF
            if dirc == 0:
                off = src - ibis_build.BASE
                if off < 0 or off + sz > len(cp_ram):
                    u.reg_write(UC_ARM64_REG_X0, 1)
                    return
                mu.mem_write(DMA_VA + (dst - DMA_PHYS), bytes(cp_ram[off : off + sz]))
                u.reg_write(UC_ARM64_REG_X0, 0)
            elif dirc == 1:
                dma_writes += 1
                if fail_dma_write_at is not None and dma_writes == fail_dma_write_at:
                    u.reg_write(UC_ARM64_REG_X0, 1)
                    return
                off = dst - ibis_build.BASE
                if off < 0 or off + sz > len(cp_ram):
                    u.reg_write(UC_ARM64_REG_X0, 1)
                    return
                cp_ram[off : off + sz] = bytes(mu.mem_read(DMA_VA + (src - DMA_PHYS), sz))
                u.reg_write(UC_ARM64_REG_X0, 0)

    def hook_svc(u, intno, _):
        nonlocal next_fd
        nr = u.reg_read(UC_ARM64_REG_X8)
        x0 = u.reg_read(UC_ARM64_REG_X0)
        x1 = u.reg_read(UC_ARM64_REG_X1)
        x2 = u.reg_read(UC_ARM64_REG_X2)
        if nr == 175:  # geteuid
            u.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 56:  # openat
            path = _cstr(x1)
            if path.endswith("readcheck_result.txt"):
                fd = next_fd
                next_fd += 1
                fds[fd] = {"kind": "result"}
                u.reg_write(UC_ARM64_REG_X0, fd)
            elif path in vfs:
                fd = next_fd
                next_fd += 1
                fds[fd] = {"kind": "devmem" if vfs[path] is None else "file", "data": vfs[path], "pos": 0}
                u.reg_write(UC_ARM64_REG_X0, fd)
            else:
                u.reg_write(UC_ARM64_REG_X0, (-2) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 57:  # close
            fds.pop(x0, None)
            u.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 61:  # getdents64
            u.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 63:  # read
            info = fds.get(x0)
            if not info or info["data"] is None:
                u.reg_write(UC_ARM64_REG_X0, (-9) & 0xFFFFFFFFFFFFFFFF)
                return
            chunk = info["data"][info["pos"] : info["pos"] + x2]
            if chunk:
                u.mem_write(x1, chunk)
                info["pos"] += len(chunk)
            u.reg_write(UC_ARM64_REG_X0, len(chunk))
        elif nr == 64:  # write
            info = fds.get(x0)
            if info and info["kind"] == "result":
                result_buf.extend(bytes(u.mem_read(x1, x2)))
                u.reg_write(UC_ARM64_REG_X0, x2)
            else:
                u.reg_write(UC_ARM64_REG_X0, (-9) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 222:  # mmap
            u.reg_write(UC_ARM64_REG_X0, DMA_VA)
        elif nr == 215:  # munmap
            u.reg_write(UC_ARM64_REG_X0, 0)
        else:
            raise AssertionError(f"unexpected syscall nr={nr}")

    mu.hook_add(UC_HOOK_CODE, hook_code)
    mu.hook_add(UC_HOOK_INTR, hook_svc)
    mu.reg_write(UC_ARM64_REG_SP, STACK_TOP)
    mu.reg_write(UC_ARM64_REG_LR, STOP)
    mu.emu_start(ctor_addr, STOP)
    return result_buf.decode("utf-8"), dma_writes


def test_pins_levels_and_metadata():
    design = json.loads((REPO_ROOT / "windows/tools/modding/designs/ibisroll_a7r5_v1.json").read_text())
    assert design["design"] == "ibisroll_a7r5_v1"
    assert design["artifact_sha256"] == ibis_build.CPAPP_B_SHA256
    assert len(design["sites"]) == 5
    assert len(design["guards"]) == 7
    for s in design["sites"]:
        addr = int(s["ram_address"], 16)
        assert ibis_build.BASE <= addr < ibis_build.RODATA_SPLIT
        assert addr % 4 == 0 and (addr & 63) <= 60

    assert a7r5_run.LEVELS["V16"] == 2416
    assert a7r5_run.LEVELS["V17"] == 2417
    assert len(set(a7r5_run.LEVELS.values())) == len(a7r5_run.LEVELS)
    for k in ("V16", "V17"):
        name, sha, _ = a7r5_run.WRITE_STEPS[k]
        p = HELPER_A7R5 / name
        assert p.is_file() and p.stat().st_size < 65520
        assert hashlib.sha256(p.read_bytes()).hexdigest() == sha

    opts = json.loads((REPO_ROOT / "desktop/kit_options.json").read_text())["actions"]
    assert any(o.get("args") == ["ibis-roll-lock"] for o in opts)
    assert any(o.get("args") == ["ibis-roll-lock-putback"] for o in opts)
    for rel in (
        "linux/ibis_roll_lock_apply.sh",
        "linux/ibis_roll_lock_putback.sh",
        "macos/ibis_roll_lock_apply.command",
        "macos/ibis_roll_lock_putback.command",
        "windows/ibis_roll_lock_apply.cmd",
        "windows/ibis_roll_lock_putback.cmd",
    ):
        assert (REPO_ROOT / rel).is_file(), rel


def test_a7r5_apply_dry_run_and_selftest():
    apply_py = CT6_DIR / "a7r5_apply.py"
    for args in (
        ["ibis-roll-lock", "--dry-run"],
        ["ibis-roll-lock-putback", "--dry-run"],
        ["--ibis-roll-lock-only", "--selftest"],
        ["--ibis-roll-lock-putback", "--selftest"],
    ):
        r = subprocess.run([sys.executable, "-I", "-B", str(apply_py), *args], capture_output=True, text=True)
        assert r.returncode == 0, f"{args} failed:\n{r.stdout}\n{r.stderr}"


def test_unicorn_elf_v16_v17_roundtrip_and_guards():
    if not CPAPP_PATH.is_file():
        pytest.skip(f"cpapp-b.bin not present at {CPAPP_PATH}")
    stock = CPAPP_PATH.read_bytes()
    so16 = HELPER_A7R5 / "libJit_a7r5_ibis16.so"
    so17 = HELPER_A7R5 / "libJit_a7r5_ibis17.so"

    # 1. V16 apply writes all 5 sites cleanly
    ram = bytearray(stock)
    txt16, nwr16 = _run_words_so_in_unicorn(so16, ram)
    assert nwr16 == 5
    assert "DONE: every site holds the target bytes (apply)" in txt16
    for addr, _, new_hex, _ in ibis_build.SITES_SPEC:
        off = addr - ibis_build.BASE
        assert bytes(ram[off : off + 4]) == bytes.fromhex(new_hex)

    # 2. V17 putback restores exact stock cpapp-b.bin bytes
    txt17, nwr17 = _run_words_so_in_unicorn(so17, ram)
    assert nwr17 == 5
    assert "DONE: every site holds the target bytes (put back)" in txt17
    assert bytes(ram) == stock

    # 3. Guard mismatch -> V16 refuses with 0 DMA writes
    bad_ram = bytearray(stock)
    g0 = ibis_build.GUARDS_SPEC[0][0] - ibis_build.BASE
    bad_ram[g0] ^= 0xFF
    txt_g, nwr_g = _run_words_so_in_unicorn(so16, bad_ram)
    assert nwr_g == 0 and "are not as expected" in txt_g

    # 4. Mid-apply DMA write error -> rolls back previously written sites to stock
    rb_ram = bytearray(stock)
    txt_fail, _ = _run_words_so_in_unicorn(so16, rb_ram, fail_dma_write_at=3)
    assert "NOT DONE:" in txt_fail
    assert bytes(rb_ram) == stock


def test_unicorn_thumb2_cpapp_roll_lock_and_putback():
    if not CPAPP_PATH.is_file():
        pytest.skip(f"cpapp-b.bin not present at {CPAPP_PATH}")
    res = ibis_build.verify_cpapp_unicorn(CPAPP_PATH.read_bytes())
    assert res["stock_roll_angles"] == (254, 254)
    assert res["stock_roll_xy"] == (0x1111, 0x2222)
    assert res["patched_roll_angles"] == (0, 0)
    assert res["patched_roll_xy"] == (0, 0)
    assert res["reset_verified"] is True
