"""Shared ELF parsing, synthetic appFw memory, and Unicorn harnesses for test_dsqmenu_a7r5.py."""
from __future__ import annotations

import os
import re
import struct
from pathlib import Path

try:
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
    from unicorn import arm64_const as A
    HAS_UNICORN = True
except ImportError:
    HAS_UNICORN = False

SEG0_MAP_END = 0x05010000     # PT_LOAD[0] page-aligned end (p_filesz 0x500fbb7)
DATA_MAP_START = 0x05020000   # PT_LOAD[1] page-aligned start (p_vaddr 0x5020048, p_offset 0x5010048)
DATA_FOFF_BIAS = 0x10000      # PT_LOAD[1]: p_vaddr - p_offset == 0x10000
APP_END = 0x08E90000          # PT_LOAD[1] end (0x5020048 + 0x3e63278 = 0x8e832c0)


def parse_pb_header(header_path: Path) -> dict:
    text = header_path.read_text(encoding="ascii")

    def parse_sites(name):
        m = re.search(rf"pb_{name}\[\d+\] = \{{(.*?)\n\}};", text, re.S)
        assert m, f"missing pb_{name}"
        out = []
        for entry in re.finditer(
            r"\{\s*(0x[0-9a-fA-F]+),\s*(\d+),\s*(\d+),\s*\{\s*([^}]+)\},\s*\{\s*([^}]+)\}\s*\}",
            m.group(1),
        ):
            va, ln, kind = int(entry.group(1), 16), int(entry.group(2)), int(entry.group(3))
            stock = bytes(int(x.strip(), 16) for x in entry.group(4).split(","))[:ln]
            changed = bytes(int(x.strip(), 16) for x in entry.group(5).split(","))[:ln]
            out.append({"va": va, "len": ln, "kind": kind, "stock": stock, "changed": changed})
        return out

    m_ptr = re.search(r"pb_ptr\[\d+\] = \{(.*?)\n\};", text, re.S)
    assert m_ptr
    ptrs = [
        {
            "va": int(e.group(1), 16),
            "foff": int(e.group(2), 16),
            "old_target": int(e.group(3), 16),
            "new_off": int(e.group(4), 16),
        }
        for e in re.finditer(r"\{\s*(0x[0-9a-fA-F]+),\s*(0x[0-9a-fA-F]+),\s*(0x[0-9a-fA-F]+),\s*(0x[0-9a-fA-F]+)\s*\}", m_ptr.group(1))
    ]

    m_tree = re.search(r"pb_trees\[\d+\] = \{(.*?)\n\};", text, re.S)
    assert m_tree
    trees = [
        {
            "va": int(e.group(1), 16),
            "key": int(e.group(2)),
            "old": int(e.group(3)),
            "new": int(e.group(4)),
        }
        for e in re.finditer(r"\{\s*(0x[0-9a-fA-F]+),\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\s*\}", m_tree.group(1))
    ]

    m_blk = re.search(r"pb_block\[\d+\] = \{(.*?)\n\};", text, re.S)
    assert m_blk
    block = bytes(int(x, 16) for x in re.findall(r"0x([0-9a-f]{2})", m_blk.group(1)))
    return {
        "text": text,
        "s0": parse_sites("s0"),
        "ds": parse_sites("ds"),
        "ptrs": ptrs,
        "trees": trees,
        "block": block,
    }


def elf_needed(so_path: Path) -> list[str]:
    elf = so_path.read_bytes()
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    dyn = next(p for p in ph if p[0] == 2)
    tags, needed = {}, []
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        needed.append(v) if t == 1 else tags.__setitem__(t, v)
    cstr = lambda o: elf[o : elf.index(b"\0", o)].decode()
    return [cstr(va2off(tags[5]) + n) for n in needed]


def build_synthetic_mem(hdr: dict, app_base: int) -> tuple[dict[int, bytes], dict[tuple[int, int], int]]:
    """Create sparse writable initial memory for synthetic appFw.so + BST nodes."""
    writes: list[tuple[int, bytes]] = []
    for e in hdr["s0"] + hdr["ds"]:
        writes.append((app_base + e["va"], e["stock"]))
    for p in hdr["ptrs"]:
        writes.append((app_base + p["va"], struct.pack("<Q", app_base + p["old_target"])))

    by_cont: dict[int, list[dict]] = {}
    for t in hdr["trees"]:
        by_cont.setdefault(t["va"], []).append(t)

    node_vas: dict[tuple[int, int], int] = {}
    node_cursor = app_base + APP_END
    for cont_va, items in by_cont.items():
        items_sorted = sorted(items, key=lambda x: x["key"])
        prev_va = 0
        for item in items_sorted:
            nva = node_cursor
            node_cursor += 0x40
            node_vas[(cont_va, item["key"])] = nva
            if prev_va == 0:
                writes.append((app_base + cont_va + 0x10, struct.pack("<Q", nva)))
            else:
                writes.append((prev_va + 0x18, struct.pack("<Q", nva)))
            node_buf = bytearray(0x40)
            struct.pack_into("<ii", node_buf, 0x20, item["key"], item["old"])
            writes.append((nva, bytes(node_buf)))
            prev_va = nva

    pages: dict[int, bytearray] = {}
    for addr, data in writes:
        for i, b in enumerate(data):
            a = addr + i
            pg = a & ~0xFFF
            if pg not in pages:
                pages[pg] = bytearray(0x1000)
            pages[pg][a & 0xFFF] = b
    return {pg: bytes(buf) for pg, buf in pages.items()}, node_vas


def load_pb_so(uc, so_base: int, so_path: Path) -> int:
    """Load AArch64 shared object ELF into Unicorn at so_base, apply R_AARCH64_RELATIVE, return DT_INIT_ARRAY[0]."""
    elf = so_path.read_bytes()
    assert elf[:4] == b"\x7fELF" and struct.unpack_from("<H", elf, 0x12)[0] == 183 and len(elf) <= 65520
    off, es, num = struct.unpack_from("<Q", elf, 0x20)[0], *struct.unpack_from("<HH", elf, 0x36)
    ph = [struct.unpack_from("<IIQQQQQQ", elf, off + k * es) for k in range(num)]
    for p in ph:
        if p[0] == 1:
            uc.mem_write(so_base + p[3], elf[p[2] : p[2] + p[5]])
    dyn = next(p for p in ph if p[0] == 2)
    tags = {}
    for o in range(dyn[2], dyn[2] + dyn[5], 16):
        t, v = struct.unpack_from("<qQ", elf, o)
        if t == 0:
            break
        assert t != 1
        tags[t] = v
    va2off = lambda va: next(p[2] + va - p[3] for p in ph if p[0] == 1 and p[3] <= va < p[3] + p[5])
    for t, s in ((7, 8), (23, 2)):
        for o in range(va2off(tags[t]), va2off(tags[t]) + tags[s], 24) if t in tags else ():
            where, info, add = struct.unpack_from("<QQq", elf, o)
            assert info & 0xFFFFFFFF == 1027
            uc.mem_write(so_base + where, struct.pack("<Q", so_base + add))
    return struct.unpack("<Q", uc.mem_read(so_base + tags[25], 8))[0]


def run_pb_elf(
    so_path: Path,
    app_base: int,
    pages: dict[int, bytes],
    existing_maps: list[tuple[int, int, int, bytes]] | None = None,
    fault_mode: str | None = None,
    fault_write_idx: int | None = None,
):
    """Run libJit_a7r5_dsqmenu*.so in Unicorn AArch64; returns (text, pages_after, mmaps, pmem_writes, uc)."""
    SO, STACK, STOP, MMAP_BASE = 0x10000000, 0x20000000, 0x30000000, 0x40000000
    assert app_base > 0x50000000
    X = lambda n: getattr(A, f"UC_ARM64_REG_X{n}")

    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    mu.reg_write(A.UC_ARM64_REG_CPACR_EL1, mu.reg_read(A.UC_ARM64_REG_CPACR_EL1) | (3 << 20))
    for base, size in ((SO, 0x100000), (STACK, 0x100000), (STOP, 0x1000)):
        mu.mem_map(base, size)

    mapped_ranges: list[tuple[int, int]] = []

    def ensure_page(pg: int):
        for lo, hi in mapped_ranges:
            if lo <= pg < hi:
                return
        mu.mem_map(pg, 0x1000)
        mapped_ranges.append((pg, pg + 0x1000))

    mu.mem_map(app_base, APP_END)
    mapped_ranges.append((app_base, app_base + APP_END))
    for pg, buf in pages.items():
        if not (app_base <= pg < app_base + APP_END):
            ensure_page(pg)
        mu.mem_write(pg, buf)

    mmaps: list[tuple[int, int, int, bytes]] = []
    if existing_maps:
        for base, sz, prot, content in existing_maps:
            mu.mem_map(base, sz)
            mu.mem_write(base, content)
            mapped_ranges.append((base, base + sz))
            mmaps.append((base, sz, prot, content))

    ctor = load_pb_so(mu, SO, so_path)

    seg0_lo, seg0_hi = app_base, app_base + SEG0_MAP_END
    data_lo, data_hi = app_base + DATA_MAP_START, app_base + APP_END
    maps_bytes = (
        f"{seg0_lo:x}-{seg0_hi:x} r-xp 00000000 fd:00 42 /usr/lib/appFw.so\n"
        f"{data_lo:x}-{data_hi:x} rw-p {DATA_MAP_START - DATA_FOFF_BIAS:08x} fd:00 42 /usr/lib/appFw.so\n"
    ).encode()

    st = {
        "out": bytearray(),
        "pmem_writes": [],
        "mmap_next": MMAP_BASE + len(mmaps) * 0x10000,
        "files": {},
        "next_fd": 10,
        "write_idx": 0,
    }

    def cstr(va):
        out = bytearray()
        while True:
            b = mu.mem_read(va + len(out), 1)[0]
            if b == 0:
                break
            out.append(b)
        return out.decode()

    def is_app_write(addr: int) -> bool:
        return app_base <= addr < app_base + APP_END + 0x100000

    def svc(uc, *_):
        nr, a = uc.reg_read(X(8)), [uc.reg_read(X(i)) for i in range(6)]
        ret = 0
        if nr == 56:
            ret = st["next_fd"]
            st["next_fd"] += 1
            st["files"][ret] = [cstr(a[1]), 0]
        elif nr == 57:
            st["files"].pop(a[0], None)
            ret = 0
        elif nr == 63:
            name, pos = st["files"][a[0]]
            chunk = maps_bytes[pos : pos + a[2]] if name == "/proc/self/maps" else b""
            if chunk:
                uc.mem_write(a[1], chunk)
            st["files"][a[0]][1] += len(chunk)
            ret = len(chunk)
        elif nr == 64:
            assert st["files"][a[0]][0].endswith("readcheck_result.txt")
            st["out"] += uc.mem_read(a[1], a[2])
            ret = a[2]
        elif nr == 67:
            assert st["files"][a[0]][0] == "/proc/self/mem"
            uc.mem_write(a[1], bytes(uc.mem_read(a[3], a[2])))
            ret = a[2]
        elif nr == 68:
            assert st["files"][a[0]][0] == "/proc/self/mem"
            target, ln = a[3], a[2]
            data = bytes(uc.mem_read(a[1], ln))
            if is_app_write(target):
                st["write_idx"] += 1
                st["pmem_writes"].append((target, data))
                if fault_write_idx is not None and st["write_idx"] == fault_write_idx:
                    if fault_mode == "eio":
                        ret = -5
                    elif fault_mode == "unseen":
                        ret = ln
                    elif fault_mode == "short":
                        if ln > 1:
                            uc.mem_write(target, data[:-1])
                            ret = ln - 1
                        else:
                            ret = 0
                    else:
                        raise AssertionError(f"unknown fault_mode {fault_mode}")
                else:
                    uc.mem_write(target, data)
                    ret = ln
            else:
                uc.mem_write(target, data)
                ret = ln
        elif nr in (61, 174, 175):
            ret = 0
        elif nr == 222:
            sz = (a[1] + 0xFFF) & ~0xFFF
            va = st["mmap_next"]
            st["mmap_next"] += max(sz, 0x10000)
            mu.mem_map(va, sz)
            mapped_ranges.append((va, va + sz))
            mmaps.append((va, sz, a[2], bytes(sz)))
            ret = va
        elif nr == 215:
            ret = 0
        else:
            raise AssertionError(f"unexpected svc {nr}")
        uc.reg_write(X(0), ret & 0xFFFFFFFFFFFFFFFF)

    mu.hook_add(UC_HOOK_INTR, svc)
    mu.reg_write(A.UC_ARM64_REG_SP, STACK + 0x80000)
    mu.reg_write(A.UC_ARM64_REG_X30, STOP)
    mu.emu_start(ctor, STOP, count=20_000_000)
    assert mu.reg_read(A.UC_ARM64_REG_PC) == STOP

    updated_pages: dict[int, bytes] = {}
    for pg in pages:
        updated_pages[pg] = bytes(mu.mem_read(pg, 0x1000))
    updated_mmaps = [(base, sz, prot, bytes(mu.mem_read(base, sz))) for base, sz, prot, _ in mmaps]
    return st["out"].decode("utf8", "replace"), updated_pages, updated_mmaps, st["pmem_writes"], mu
