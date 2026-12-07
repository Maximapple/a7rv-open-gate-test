#!/usr/bin/env python3
"""Coprocessor cache-line descriptors, pool_a7r5.h emitter, rows table, and zig cc compiler."""
import hashlib
import io
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import capstone as C
from elftools.elf.elffile import ELFFile

from spec_a7r5 import (
    A7R5_SPEC,
    ALIASES,
    CP_BASE,
    DONORS,
    FITS,
    FORBIDDEN,
    FRAME_RECTS,
    NAMES,
    RATIOS,
    ST_STOCK,
    STOCK_B_RATIO,
    STOCK_SK_RATIO,
    STOCK_T,
    u32,
    va_to_fo,
)

HERE = Path(__file__).resolve().parent
POOL_H = HERE / "pool_a7r5.h"
SRC_C = HERE / "menu.c"
ZIG = [sys.executable, "-m", "ziglang"]


def bw_b(n: int, d: int):
    return (0x0E00F04F | (n << 16), 0xE0072000 | d)


def bw_sk(n: int, d: int):
    return (0x0E00F04F | (n << 16), 0xE00B2000 | d)


def w2(rect):
    return (rect[1] << 16 | rect[0], rect[3] << 16 | rect[2])


def build_cp_descriptors(cpapp: bytes):
    """Verify A7R V cpapp-b.bin instructions/tables and pack disjoint 64-byte descriptors."""
    line_of = lambda a: a & ~0x3F
    word_at = lambda a: u32(cpapp, a - CP_BASE)
    guard_words = lambda laddr, offs: [(o, word_at(laddr + 4 * o)) for o in offs]

    assert word_at(0x1F0E58) == 0x2000D101
    assert word_at(0x1F0EA8) == 3
    assert [word_at(0x1F0EBC + 4 * i) for i in range(3)] == [3, 0, 2]
    assert word_at(0x1F1090) == 0x0313F003
    assert (word_at(0x1F1098), word_at(0x1F109C)) == bw_sk(*STOCK_SK_RATIO)
    assert (word_at(0x1F10A0), word_at(0x1F10A4)) == bw_b(*STOCK_B_RATIO)
    for t in (0xE89794, 0xE8980C, 0xE89884):
        assert (word_at(t + 0x28), word_at(t + 0x2C)) == w2(ST_STOCK)
        assert (word_at(t + 0x40), word_at(t + 0x44)) == w2(STOCK_T)

    sk_cands = [bw_sk(*STOCK_SK_RATIO)] + [bw_sk(n, d) for n, d in RATIOS[1:]]
    sj_stock = word_at(0x1F1090)
    st_rects = [ST_STOCK] + FRAME_RECTS[1:]

    # Shared cache lines stay disjoint across guards and written words:
    # - 0x1f0e80: A (+10), SF (+15) -> guards [6..9], [11..14]
    # - 0x1f1080: SJ (+4), SK (+6..+7), B (+8..+9) -> guards [1..3], [0,10,11], [12..15]
    # - 0xe897c0: ST0b (+0), T0 (+5..+6) -> guards [1..4], [7..10]
    descs = [
        ("A",    0x1F0EA8, [6, 7, 8, 9],     [(f,) for f in FITS] + [(3,)]),
        ("B",    0x1F10A0, [12, 13, 14, 15], [bw_b(*RATIOS[k]) for k in range(len(NAMES))] + [bw_b(*STOCK_B_RATIO)]),
        ("T0",   0xE897D4, [7, 8, 9, 10],    [w2(r) for r in FRAME_RECTS] + [w2(STOCK_T)]),
        ("T1",   0xE8984C, [5, 6, 7, 8],     [w2(r) for r in FRAME_RECTS] + [w2(STOCK_T)]),
        ("T2",   0xE898C4, [3, 4, 5, 6],     [w2(r) for r in FRAME_RECTS] + [w2(STOCK_T)]),
        ("SS",   0x1F0E58, [2, 3, 4, 5],     [(0x2000D101,)] + [(0x2000E001,)] * (len(NAMES) - 1)),
        ("SF",   0x1F0EBC, [11, 12, 13, 14], [(3,)] + [(f,) for f in FITS[1:]]),
        ("SFb",  0x1F0EC0, [2, 3, 4, 5],     [(0, 2)] + [(f, f) for f in FITS[1:]]),
        ("SK",   0x1F1098, [0, 10, 11],      sk_cands),
        ("SJ",   0x1F1090, [1, 2, 3],        [(sj_stock,)] * len(NAMES)),
        ("ST0",  0xE897BC, [11, 12, 13, 14], [(w2(r)[0],) for r in st_rects]),
        ("ST0b", 0xE897C0, [1, 2, 3, 4],     [(w2(r)[1],) for r in st_rects]),
        ("ST1",  0xE89834, [9, 10, 11, 12],  [w2(r) for r in st_rects]),
        ("ST2",  0xE898AC, [7, 8, 9, 10],    [w2(r) for r in st_rects]),
    ]

    written_by_line = {}
    for _, addr, _, cands in descs:
        la = line_of(addr)
        b = (addr - la) // 4
        nw = len(cands[0])
        written_by_line.setdefault(la, set()).update(range(b, b + nw))

    rows, words, pool_at = [], [], {}

    def put(seq):
        seq = tuple(x & 0xFFFFFFFF for x in seq)
        if seq not in pool_at:
            pool_at[seq] = len(words)
            words.extend(seq)
        return pool_at[seq]

    for name, addr, g_offs, cands in descs:
        la = line_of(addr)
        b = (addr - la) // 4
        nw = len(cands[0])
        assert b + nw <= 16, (name, b, nw)
        assert not (set(g_offs) & written_by_line[la]), (name, g_offs, written_by_line[la])
        want_idx = -1 if (name in ("A", "B") or name in ("T0", "T1", "T2")) else 0
        assert tuple(word_at(addr + 4 * i) for i in range(nw)) == cands[want_idx], (name, [hex(x) for x in cands[want_idx]])
        gw = guard_words(la, g_offs)
        gi = put(x for o, v in gw for x in (o - b, v))
        ci = put(x for cand in cands for x in cand)
        rows.append((name, la, b, len(gw), len(cands), nw, gi, ci, g_offs, cands))
    return words, rows


def build_pool_h(appfw: bytes, libobj: bytes, opt_idx: dict, words, rows):
    """Generate pool_a7r5.h with POOL, DESC, ALIAS, LABELS, and instruction guards."""
    S = A7R5_SPEC
    f = S["funcs"]
    lab_specs = [
        (3273, "3:2"),
        (3275, "2.25:1"),
        (1645, "2.55:1"),
        (1644, "1.33V"),
        (1643, "1.5V"),
        (1642, "1.6V"),
        (1641, "1.7V"),
    ]
    labs = []
    for alias, text in lab_specs:
        r_va = opt_idx[alias]
        r_fo = va_to_fo(r_va)
        t, h = u32(appfw, r_fo + S["row_text"]), u32(appfw, r_fo + S["row_help"])
        assert len(text) < 12 and text.isascii() and (t >> 24) == 2 and (h >> 24) == 2
        labs.append((r_va, t, h, text, alias))

    hx = lambda ws: ", ".join("0x%08x" % (w & 0xFFFFFFFF) for w in ws)
    g_sget = struct.unpack("<14I", appfw[f["sony_get"] : f["sony_get"] + 56])
    g_inst = struct.unpack("<7I", libobj[S["libobj"]["inst"] : S["libobj"]["inst"] + 28])
    g_mktext = struct.unpack("<8I", libobj[S["libobj"]["mktext"] : S["libobj"]["mktext"] + 32])
    names = [r[0] for r in rows]

    out = [
        "/* Generated by build_dsqmenu_a7r5.py (ILCE-7RM5 4.00), OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE. Do not edit. */",
        "#define MAGIC 0x%08xu" % S["magic"],
        "#define APPFW_DLSYM       0x%xUL" % f["dlsym"],
        "#define APPFW_SYSTEM_MODE 0x%xUL" % f["system_mode"],
        "#define APPFW_VDF_LAYOUT  0x%xUL" % f["vdf_layout"],
        "#define APPFW_SONY_GET    0x%xUL" % f["sony_get"],
        "#define ROW_TEXT          0x%xu" % S["row_text"],
        "#define ROW_HELP          0x%xu" % S["row_help"],
        "#define LIBOBJ_INST       0x%xUL" % S["libobj"]["inst"],
        "#define LIBOBJ_MKTEXT     0x%xUL" % S["libobj"]["mktext"],
        "#define LIBOBJ_IMPL       0x%xUL" % S["libobj"]["impl"],
        "#define STATES %du" % len(NAMES),
        "#define NLABELS %du" % len(labs),
        "#define NDESC %d" % len(rows),
        "enum { %s, D_TLAST = %d, D_STLAST = %d };"
        % (", ".join("D_%s = %d" % (n, i) for i, n in enumerate(names)), names.index("T2"), len(names) - 1),
        "static const u32 POOL[%d] = {\n    %s,\n};" % (len(words), hx(words)),
        "static const struct desc DESC[NDESC] = {\n%s\n};"
        % "\n".join(
            "    { 0x%x, %d, %d, %d, %d, %d, %d }, /* %s @ 0x%x */" % (la, b, ng, nc, nw, gi, ci, nm, la + 4 * b)
            for nm, la, b, ng, nc, nw, gi, ci, _, _ in rows
        ),
        "static const u32 ALIAS[STATES] = { %s };" % ", ".join(str(a) for a in ALIASES),
        "static const struct label LABELS[NLABELS] = {\n%s\n};"
        % "\n".join('    { 0x%x, 0x%x, 0x%x, "%s" }, /* option %d */' % x for x in labs),
        "static const u32 G_INST[7] = { %s };" % hx(g_inst),
        "static const u32 G_MKTEXT[8] = { %s };" % hx(g_mktext),
        "static const u32 G_SGET[14] = { %s };" % hx(g_sget),
    ]
    POOL_H.write_text("\n".join(out) + "\n", encoding="ascii")
    return labs, g_sget


def build_rows_blob(appfw: bytes, opt_idx: dict) -> bytes:
    """Build contiguous 9 x 0x80-byte option-row table copied into the code block."""
    S = A7R5_SPEC
    col = S["col"]
    patched = bytearray(appfw)
    row_configs = [
        (3273, 0, None),
        (3274, 1, S["txt_21"]),
        (3275, 2, None),
        (1646, 3, S["txt_239"]),
        (1645, 4, None),
        (1644, 5, None),
        (1643, 6, None),
        (1642, 7, None),
        (1641, 8, None),
    ]
    for alias, new_val, fixed_txt in row_configs:
        r_fo = va_to_fo(opt_idx[alias])
        if alias in DONORS:
            struct.pack_into("<H", patched, r_fo + S["row_cond_idx"], 0)
            struct.pack_into("<II", patched, r_fo + S["row_val"], new_val, S["dsq_setting"])
        if fixed_txt is not None:
            struct.pack_into("<I", patched, r_fo + S["row_text"], fixed_txt)
            struct.pack_into("<I", patched, r_fo + S["row_help"], fixed_txt)
        struct.pack_into("<H", patched, r_fo + S["row_col0"] + 2 * col, 1)
    out = bytearray()
    for a in ALIASES:
        r_fo = va_to_fo(opt_idx[a])
        out.extend(patched[r_fo : r_fo + S["row_bytes"]])
    assert len(out) == len(ALIASES) * S["row_bytes"]
    return bytes(out)


def compile_block(rows_blob: bytes):
    """Compile menu.c + pool_a7r5.h with zig cc to a PIC freestanding block + rows."""
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "menu.c").write_bytes(SRC_C.read_bytes())
        (td / "pool_a7r5.h").write_bytes(POOL_H.read_bytes())
        (td / "link.ld").write_text(
            "ENTRY(dsq_get)\nSECTIONS {\n  . = 0;\n  .text : { *(.text.0hdr) *(.text*) *(.rodata*) }\n"
            "  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) *(.data*) *(.bss*) *(.got*) }\n}\n",
            encoding="ascii",
        )
        obj, elf = td / "menu.o", td / "menu.elf"
        cflags = [
            "-target", "aarch64-linux-gnu", "-Oz", "-ffreestanding", "-fno-builtin",
            "-fno-stack-protector", "-fPIE", "-fno-plt", "-ffixed-x18", "-mgeneral-regs-only",
            "-fno-asynchronous-unwind-tables", "-ffunction-sections", "-Wall", "-Wextra", "-Werror",
        ]
        subprocess.run(ZIG + ["cc"] + cflags + ["-c", str(td / "menu.c"), "-o", str(obj)], check=True)
        subprocess.run(
            ZIG + ["cc", "-target", "aarch64-linux-gnu", "-nostdlib", "-static", "-Wl,-e,dsq_get", "-Wl,-T," + str(td / "link.ld"), str(obj), "-o", str(elf)],
            check=True,
        )
        ef = ELFFile(io.BytesIO(elf.read_bytes()))
        sec_names = {s.name for s in ef.iter_sections()}
        assert not (sec_names & {".data", ".bss", ".got", ".got.plt", ".rela.dyn", ".rela.plt"}), sec_names
        sec = ef.get_section_by_name(".text")
        image = bytearray(sec.data())
        while len(image) % 8:
            image.append(0)
        rows_off = len(image)
        image.extend(rows_blob)
        syms = {s.name: s.entry["st_value"] for s in ef.get_section_by_name(".symtab").iter_symbols() if s.name}
        for forbid_name, forbid_addr in FORBIDDEN.items():
            assert image.find(struct.pack("<Q", forbid_addr)) < 0, (forbid_name, hex(forbid_addr))
            assert image.find(struct.pack("<I", forbid_addr)) < 0, (forbid_name, hex(forbid_addr))

        entries = {
            "avail": syms["dsq_avail"],
            "get": syms["dsq_get"],
            "set": syms["dsq_set"],
            "commit": syms["dsq_commit"],
            "rows": rows_off,
            "nrows": len(ALIASES),
            "cond": syms["dsq_cond"],
        }
        struct.pack_into(
            "<IIIIIII",
            image,
            24,
            entries["avail"],
            entries["get"],
            entries["set"],
            entries["commit"],
            entries["rows"],
            entries["nrows"],
            entries["cond"],
        )
        md = C.Cs(C.CS_ARCH_ARM64, C.CS_MODE_ARM)
        for insn in md.disasm(bytes(image[: syms["POOL"]]), 0):
            if insn.mnemonic in ("bl", "b") and hasattr(insn, "operands") and insn.operands:
                assert insn.operands[0].imm < rows_off
        return bytes(image), entries
