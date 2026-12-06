"""Unit and Unicorn emulation tests for cardspeed400_a7r5_v1 (A7R V 4.00)."""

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
from unicorn import UC_ARCH_ARM64, UC_HOOK_INTR, UC_MODE_ARM, UC_PROT_EXEC, UC_PROT_READ, UC_PROT_WRITE, Uc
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
import ct6_level1_run  # noqa: E402
import build_cardspeed400_a7r5 as cs_build  # noqa: E402

LIBMPR_PATH = Path(
    os.environ.get("A7RV_LIBMPR")
    or (
        Path(os.environ["A7RV_FW_DEV"]) / "nflasha15_unpacked/lib/libmpr.so"
        if os.environ.get("A7RV_FW_DEV")
        else REPO_ROOT / "windows/work/extracted/a7r5_400/0700_part_image/dev/nflasha15/lib/libmpr.so"
    )
)


def _run_pb_so_in_unicorn(so_path: Path, libmpr_raw: bytes, mutate_fn=None, fail_write_at: int | None = None):
    """Load libJit_a7r5_cs400_{36,37,38}.so in Unicorn and run its DT_INIT_ARRAY constructor against mapped libmpr.so."""
    elf = ELFFile(io.BytesIO(so_path.read_bytes()))
    so_raw = so_path.read_bytes()

    IMG_MPR = 0x10000000
    IMG_SO = 0x40000000
    STACK_TOP = 0x50100000
    STOP = 0x60000000

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(UC_ARM64_REG_CPACR_EL1, mu.reg_read(UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    mu.mem_map(IMG_MPR, 0x500000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(IMG_SO, 0x100000, UC_PROT_READ | UC_PROT_WRITE | UC_PROT_EXEC)
    mu.mem_map(0x50000000, 0x100000, UC_PROT_READ | UC_PROT_WRITE)
    mu.mem_map(STOP, 0x1000, UC_PROT_READ | UC_PROT_EXEC)

    # Map libmpr.so PT_LOAD segments at IMG_MPR
    mpr_elf = ELFFile(io.BytesIO(libmpr_raw))
    mpr_loads = [s for s in mpr_elf.iter_segments() if s["p_type"] == "PT_LOAD"]
    for s in mpr_loads:
        mu.mem_write(IMG_MPR + s["p_vaddr"], libmpr_raw[s["p_offset"] : s["p_offset"] + s["p_filesz"]])
    if mutate_fn is not None:
        mutate_fn(mu, IMG_MPR)

    # Load .so PT_LOAD segments & R_AARCH64_RELATIVE relocations
    for s in elf.iter_segments():
        if s["p_type"] == "PT_LOAD":
            mu.mem_write(IMG_SO + s["p_vaddr"], so_raw[s["p_offset"] : s["p_offset"] + s["p_filesz"]])
    rela = elf.get_section_by_name(".rela.dyn")
    if rela:
        for r in rela.iter_relocations():
            if r["r_info_type"] == 1027:
                mu.mem_write(IMG_SO + r["r_offset"], struct.pack("<Q", IMG_SO + r["r_addend"]))

    # Find constructor from .init_array
    init_sec = elf.get_section_by_name(".init_array")
    assert init_sec and init_sec["sh_size"] >= 8
    ctor_addr = struct.unpack("<Q", bytes(mu.mem_read(IMG_SO + init_sec["sh_addr"], 8)))[0]

    # Build /proc/self/maps covering libmpr.so seg0 (foff=0) and seg1 (va=0x2f8000 -> foff=0x2e8000)
    s0_end = (mpr_loads[0]["p_vaddr"] + mpr_loads[0]["p_filesz"] + 0xFFF) & ~0xFFF
    s1_start = mpr_loads[1]["p_vaddr"] & ~0xFFF
    s1_off = mpr_loads[1]["p_offset"] & ~0xFFF
    s1_end = (mpr_loads[1]["p_vaddr"] + mpr_loads[1]["p_filesz"] + 0xFFF) & ~0xFFF
    maps_text = (
        f"{IMG_MPR:x}-{IMG_MPR + s0_end:x} r-xp 00000000 00:01 100 /usr/lib/libmpr.so\n"
        f"{IMG_MPR + s1_start:x}-{IMG_MPR + s1_end:x} r--p {s1_off:08x} 00:01 100 /usr/lib/libmpr.so\n"
    ).encode()

    vfs = {
        "/proc/version": b"Linux 4.19\n",
        "/proc/cmdline": b"quiet\n",
        "/proc/mounts": b"proc /proc proc rw 0 0\n",
        "/proc/iomem": b"00000000-00000fff : ram\n",
        "/proc/modules": b"",
        "/proc/self/status": b"Uid:\t0\t0\t0\t0\n",
        "/proc/self/maps": maps_text,
        "/proc/self/mem": None,
    }
    fds: dict[int, dict] = {}
    next_fd = 10
    pwrite_calls = 0
    result_buf = bytearray()

    def _cstr(addr: int) -> str:
        raw = bytes(mu.mem_read(addr, 256))
        return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")

    def hook_svc(u, intno, _):
        nonlocal next_fd, pwrite_calls
        nr = u.reg_read(UC_ARM64_REG_X8)
        x0 = u.reg_read(UC_ARM64_REG_X0)
        x1 = u.reg_read(UC_ARM64_REG_X1)
        x2 = u.reg_read(UC_ARM64_REG_X2)
        x3 = u.reg_read(UC_ARM64_REG_X3)
        if nr == 175:  # geteuid
            u.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 56:  # openat(dirfd, path, flags, mode)
            path = _cstr(x1)
            if path.endswith("readcheck_result.txt"):
                fd = next_fd
                next_fd += 1
                fds[fd] = {"kind": "result"}
                u.reg_write(UC_ARM64_REG_X0, fd)
            elif path in vfs:
                fd = next_fd
                next_fd += 1
                fds[fd] = {"kind": "mem" if vfs[path] is None else "file", "data": vfs[path], "pos": 0}
                u.reg_write(UC_ARM64_REG_X0, fd)
            else:
                u.reg_write(UC_ARM64_REG_X0, (-2) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 57:  # close
            fds.pop(x0, None)
            u.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 61:  # getdents64
            u.reg_write(UC_ARM64_REG_X0, 0)
        elif nr == 63:  # read(fd, buf, count)
            info = fds.get(x0)
            if not info or info["data"] is None:
                u.reg_write(UC_ARM64_REG_X0, (-9) & 0xFFFFFFFFFFFFFFFF)
                return
            chunk = info["data"][info["pos"] : info["pos"] + x2]
            if chunk:
                u.mem_write(x1, chunk)
                info["pos"] += len(chunk)
            u.reg_write(UC_ARM64_REG_X0, len(chunk))
        elif nr == 64:  # write(fd, buf, count)
            info = fds.get(x0)
            if info and info["kind"] == "result":
                result_buf.extend(bytes(u.mem_read(x1, x2)))
                u.reg_write(UC_ARM64_REG_X0, x2)
            else:
                u.reg_write(UC_ARM64_REG_X0, (-9) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 67:  # pread64(fd, buf, count, offset)
            info = fds.get(x0)
            if not info or info["kind"] != "mem":
                u.reg_write(UC_ARM64_REG_X0, (-5) & 0xFFFFFFFFFFFFFFFF)
                return
            try:
                u.mem_write(x1, bytes(u.mem_read(x3, x2)))
                u.reg_write(UC_ARM64_REG_X0, x2)
            except Exception:
                u.reg_write(UC_ARM64_REG_X0, (-14) & 0xFFFFFFFFFFFFFFFF)
        elif nr == 68:  # pwrite64(fd, buf, count, offset)
            info = fds.get(x0)
            if not info or info["kind"] != "mem":
                u.reg_write(UC_ARM64_REG_X0, (-5) & 0xFFFFFFFFFFFFFFFF)
                return
            pwrite_calls += 1
            if fail_write_at is not None and pwrite_calls == fail_write_at:
                u.reg_write(UC_ARM64_REG_X0, (-5) & 0xFFFFFFFFFFFFFFFF)
                return
            u.mem_write(x3, bytes(u.mem_read(x1, x2)))
            u.reg_write(UC_ARM64_REG_X0, x2)
        else:
            raise AssertionError(f"unexpected syscall nr={nr}")

    mu.hook_add(UC_HOOK_INTR, hook_svc)
    mu.reg_write(UC_ARM64_REG_SP, STACK_TOP)
    mu.reg_write(UC_ARM64_REG_LR, STOP)
    mu.emu_start(ctor_addr, STOP)
    return result_buf.decode("utf-8"), pwrite_calls, mu, IMG_MPR


def test_pins_levels_and_metadata():
    design = json.loads((REPO_ROOT / "windows/tools/modding/designs/cardspeed400_a7r5_v1.json").read_text())
    assert design["name"] == "cardspeed400_a7r5_v1"
    assert design["target_file"] == "libmpr.so"
    assert design["lib_sha256"] == cs_build.LIBMPR_SHA256
    assert len(design["code_sites"]) == 2
    assert len(design["data_sites"]) == 8

    # LEVELS["c"] = 3800..3838 disjoint across every step letter in a7r5_run.py
    assert a7r5_run.LEVELS["c36"] == 3836
    assert a7r5_run.LEVELS["c37"] == 3837
    assert a7r5_run.LEVELS["c38"] == 3838
    assert len(set(a7r5_run.LEVELS.values())) == len(a7r5_run.LEVELS)
    assert "c36" in a7r5_run.READ_ONLY_STEPS
    for k in ("c36", "c37", "c38"):
        name, sha, _ = a7r5_run.WRITE_STEPS[k]
        p = HELPER_A7R5 / name
        assert p.is_file() and p.stat().st_size < 65520
        assert hashlib.sha256(p.read_bytes()).hexdigest() == sha
        assert a7r5_run.DESIGN_BUILD[k] == design["build_id"]
    assert ct6_level1_run.DESIGN_BUILD["cardspeed400_a7r5_v1"] == design["build_id"]

    # Check kit_options.json & launchers exist
    opts = json.loads((REPO_ROOT / "desktop/kit_options.json").read_text())["actions"]
    assert any(o.get("args") == ["cardspeed400"] for o in opts)
    assert any(o.get("args") == ["cardspeed400-putback"] for o in opts)
    assert any(o.get("args") == ["cardspeed400-check"] for o in opts)
    for rel in (
        "linux/cardspeed400_apply.sh",
        "linux/cardspeed400_putback.sh",
        "macos/cardspeed400_apply.command",
        "macos/cardspeed400_putback.command",
        "windows/cardspeed400_apply.cmd",
        "windows/cardspeed400_putback.cmd",
    ):
        assert (REPO_ROOT / rel).is_file(), rel


def test_a7r5_apply_dry_run_and_selftest():
    apply_py = CT6_DIR / "a7r5_apply.py"
    for args in (
        ["cardspeed400", "--dry-run"],
        ["cardspeed400-putback", "--dry-run"],
        ["cardspeed400-check", "--dry-run"],
        ["--cardspeed400-only", "--selftest"],
        ["--cardspeed400-putback", "--selftest"],
        ["cardspeed400-check", "--selftest"],
    ):
        r = subprocess.run([sys.executable, "-I", "-B", str(apply_py), *args], capture_output=True, text=True)
        assert r.returncode == 0, f"{args} failed:\n{r.stdout}\n{r.stderr}"


def test_unicorn_elf_c36_c37_c38_roundtrip_and_guards():
    if not LIBMPR_PATH.is_file():
        pytest.skip(f"libmpr.so not present at {LIBMPR_PATH}")
    raw = LIBMPR_PATH.read_bytes()
    so36 = HELPER_A7R5 / "libJit_a7r5_cs400_36.so"
    so37 = HELPER_A7R5 / "libJit_a7r5_cs400_37.so"
    so38 = HELPER_A7R5 / "libJit_a7r5_cs400_38.so"

    # 1. c36 check on stock -> READY, 0 writes
    txt36, nwr36, _, _ = _run_pb_so_in_unicorn(so36, raw)
    assert nwr36 == 0
    assert f"build {a7r5_run.DESIGN_BUILD['c36']}" in txt36
    assert "VERDICT READY" in txt36.upper() or "verdict: READY" in txt36

    # 2. c37 apply on stock -> DONE, all 10 sites updated (2 code + 8 data)
    txt37, nwr37, mu_applied, img = _run_pb_so_in_unicorn(so37, raw)
    assert nwr37 == 10
    assert "DONE: every site holds the target bytes (apply)" in txt37
    for va, _, new_hex, _ in cs_build.CODE_SITES:
        assert bytes(mu_applied.mem_read(img + va, 4)) == bytes.fromhex(new_hex)
    for va, _, new_hex, _ in cs_build.DATA_SITES:
        assert bytes(mu_applied.mem_read(img + va, 1)) == bytes.fromhex(new_hex)

    # Run c36 on applied state -> APPLIED
    def apply_in_mem(mu, base):
        for va, _, nh, _ in cs_build.CODE_SITES + cs_build.DATA_SITES:
            mu.mem_write(base + va, bytes.fromhex(nh))

    txt36_app, nwr36_app, _, _ = _run_pb_so_in_unicorn(so36, raw, mutate_fn=apply_in_mem)
    assert nwr36_app == 0 and "APPLIED" in txt36_app

    # 3. c38 putback on applied -> DONE, exact stock bytes restored
    def _apply_then_c38():
        elf38 = ELFFile(io.BytesIO(so38.read_bytes()))
        assert elf38
        return _run_pb_so_in_unicorn(so38, raw, mutate_fn=apply_in_mem)

    txt38, nwr38, mu_restored, img_r = _apply_then_c38()
    assert nwr38 == 10
    assert "DONE: every site holds the target bytes (put back)" in txt38
    for va, old_hex, _, _ in cs_build.CODE_SITES:
        assert bytes(mu_restored.mem_read(img_r + va, 4)) == bytes.fromhex(old_hex)
    for va, old_hex, _, _ in cs_build.DATA_SITES:
        assert bytes(mu_restored.mem_read(img_r + va, 1)) == bytes.fromhex(old_hex)

    # 4. Guard mismatch -> c37 refuses with 0 writes
    txt_bad_guard, nwr_bad, _, _ = _run_pb_so_in_unicorn(
        so37, raw, mutate_fn=lambda mu, base: mu.mem_write(base + 0x105D54, b"\xff\xff\xff\xff")
    )
    assert nwr_bad == 0 and "DONE:" not in txt_bad_guard

    # 5. Single pwrite64 failure on the 6th write -> rolls back all 5 written sites cleanly
    txt_fail, _, mu_rb, img_rb = _run_pb_so_in_unicorn(so37, raw, fail_write_at=6)
    assert "NOT DONE:" in txt_fail
    for va, old_hex, _, _ in cs_build.CODE_SITES:
        assert bytes(mu_rb.mem_read(img_rb + va, 4)) == bytes.fromhex(old_hex)
    for va, old_hex, _, _ in cs_build.DATA_SITES:
        assert bytes(mu_rb.mem_read(img_rb + va, 1)) == bytes.fromhex(old_hex)


def test_unicorn_rate_check_end_to_end():
    if not LIBMPR_PATH.is_file():
        pytest.skip(f"libmpr.so not present at {LIBMPR_PATH}")
    raw = LIBMPR_PATH.read_bytes()
    results = cs_build.verify_unicorn_matrix(raw)
    assert len(results) >= 70
