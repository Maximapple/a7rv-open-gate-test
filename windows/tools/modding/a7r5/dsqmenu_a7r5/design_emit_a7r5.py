#!/usr/bin/env python3
"""Emit dsqmenu_a7r5_v1.json and helper/expected_pb_dsqmenu_a7r5_v1.h."""
import hashlib
import json
import struct
from pathlib import Path

from spec_a7r5 import (
    A7R5_SPEC,
    ALIASES,
    DONORS,
    FITS,
    FRAME_RECTS,
    LENS,
    NAMES,
    RATIOS,
    RW_DELTA,
    SHA_APPFW,
    SHA_CPAPP,
    SHA_LIBOBJ,
    ST_STOCK,
    u16,
    u32,
    u64,
    va_to_fo,
)

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[4]
DESIGNS = REPO / "windows" / "tools" / "modding" / "designs"
OUT_JSON = DESIGNS / "dsqmenu_a7r5_v1.json"
OUT_HEADER = REPO / "windows" / "tools" / "camera_tests" / "CT6_memory_read_check" / "helper" / "expected_pb_dsqmenu_a7r5_v1.h"


def build_design_json(
    appfw: bytes,
    cpapp: bytes,
    opt_idx: dict,
    labs: list,
    image: bytes,
    entries: dict,
    cp_rows: list,
    elf_meta: dict,
    geom: list,
):
    """Build and verify dsqmenu_a7r5_v1.json with full seg0/RELRO/BSS bounds checks."""
    S = A7R5_SPEC
    col = S["col"]
    bhex = lambda va, n: appfw[va_to_fo(va) : va_to_fo(va) + n].hex()
    p32 = lambda v: struct.pack("<I", v).hex()
    p16 = lambda v: struct.pack("<H", v).hex()

    s0_patches = [{
        "kind": "guard",
        "va": "0x0",
        "file_off": "0x0",
        "len": 16,
        "stock": bhex(0, 16),
        "note": "appFw.so ELF64 header guard",
    }]
    label_slots = []
    ds_patches = []

    row_configs = [
        (3273, 0, None,         True),
        (3274, 1, S["txt_21"],  False),
        (3275, 2, None,         True),
        (1646, 3, S["txt_239"], False),
        (1645, 4, None,         True),
        (1644, 5, None,         True),
        (1643, 6, None,         True),
        (1642, 7, None,         True),
        (1641, 8, None,         True),
    ]
    lab_by_alias = {x[4]: x[3] for x in labs}
    for alias, new_val, fixed_txt, is_dyn in row_configs:
        r_va = opt_idx[alias]
        assert r_va == va_to_fo(r_va)
        s0_patches.append({
            "kind": "guard",
            "va": hex(r_va),
            "file_off": hex(r_va),
            "len": 8,
            "stock": bhex(r_va, 8),
            "note": f"option {alias} +0x00 guard (alias pair)",
        })
        if alias in DONORS:
            old_c = u16(appfw, r_va + S["row_cond_idx"])
            s0_patches.append({
                "kind": "site",
                "va": hex(r_va + S["row_cond_idx"]),
                "file_off": hex(r_va + S["row_cond_idx"]),
                "len": 2,
                "old": p16(old_c),
                "new": "0000",
                "note": f"option {alias} +0x30 cond_idx {old_c} -> 0",
            })
            old_pair = bhex(r_va + S["row_val"], 8)
            new_pair = struct.pack("<II", new_val, S["dsq_setting"]).hex()
            s0_patches.append({
                "kind": "site",
                "va": hex(r_va + S["row_val"]),
                "file_off": hex(r_va + S["row_val"]),
                "len": 8,
                "old": old_pair,
                "new": new_pair,
                "note": f"option {alias} +0x34: value->{new_val}, setting->0x{S['dsq_setting']:x}",
            })
        if fixed_txt is not None:
            for off_field, fname in ((S["row_text"], "text"), (S["row_help"], "help")):
                va_f = r_va + off_field
                s0_patches.append({
                    "kind": "site",
                    "va": hex(va_f),
                    "file_off": hex(va_f),
                    "len": 4,
                    "old": bhex(va_f, 4),
                    "new": p32(fixed_txt),
                    "note": f"option {alias} +0x{off_field:x} {fname} -> {hex(fixed_txt)}",
                })
        c16_va = r_va + S["row_col0"] + 2 * col
        s0_patches.append({
            "kind": "site",
            "va": hex(c16_va),
            "file_off": hex(c16_va),
            "len": 2,
            "old": bhex(c16_va, 2),
            "new": "0100",
            "note": f"option {alias} +0x{S['row_col0'] + 2 * col:02x}: col-{col} flag on",
        })
        if is_dyn:
            txt_label = lab_by_alias[alias]
            for off_field, fname in ((S["row_text"], "text"), (S["row_help"], "help")):
                ava = r_va + off_field
                label_slots.append({
                    "kind": "label",
                    "va": hex(ava),
                    "file_off": hex(ava),
                    "len": 4,
                    "old": bhex(ava, 4),
                    "text": txt_label,
                    "note": f"option {alias} +0x{off_field:x} ({fname}) -> runtime text '{txt_label}'",
                })

    # Host leaf 1085 RELRO guards + sites (written after option rows, count +0x54 last)
    lv = S["leaf_va"]
    ds_patches.extend([
        {"kind": "guard", "va": hex(lv), "file_off": hex(va_to_fo(lv)), "len": 16, "stock": bhex(lv, 16), "note": "leaf 1085 +0x00..+0x10 guard (title & help)"},
        {"kind": "guard", "va": hex(lv + 0x10), "file_off": hex(va_to_fo(lv + 0x10)), "len": 16, "stock": bhex(lv + 0x10, 16), "note": "leaf 1085 +0x10..+0x20 guard"},
        {"kind": "guard", "va": hex(lv + 0x60), "file_off": hex(va_to_fo(lv + 0x60)), "len": 12, "stock": bhex(lv + 0x60, 12), "note": "leaf 1085 +0x60..+0x6c guard (setting 0x815)"},
        {"kind": "site", "va": hex(lv + 0x2C + 2 * col), "file_off": hex(va_to_fo(lv + 0x2C + 2 * col)), "len": 2, "old": bhex(lv + 0x2C + 2 * col, 2), "new": "0100", "note": f"leaf 1085 +0x4c col-{col} flag 0 -> 1"},
        {"kind": "site", "va": hex(lv + 0x54), "file_off": hex(va_to_fo(lv + 0x54)), "len": 4, "old": bhex(lv + 0x54, 4), "new": p32(len(ALIASES)), "note": "leaf 1085 +0x54 count 3 -> 9 (written last)"},
    ])

    # RELRO pointer redirects (pb_ptr): leaf rows + leaf hooks + 6 donor cond slots + 9 option inhibit slots
    ptrs = [
        {"va": hex(lv + 0x58), "file_off": hex(va_to_fo(lv + 0x58)), "old_target": hex(u64(appfw, va_to_fo(lv + 0x58))), "new_off": hex(entries["rows"]), "note": "leaf 1085 +0x58 rows -> block 9-row table"},
        {"va": hex(lv + 0x70), "file_off": hex(va_to_fo(lv + 0x70)), "old_target": hex(u64(appfw, va_to_fo(lv + 0x70))), "new_off": hex(entries["cond"]), "note": "leaf 1085 +0x70 cond -> dsq_cond"},
        {"va": hex(lv + 0x78), "file_off": hex(va_to_fo(lv + 0x78)), "old_target": hex(u64(appfw, va_to_fo(lv + 0x78))), "new_off": hex(entries["get"]), "note": "leaf 1085 +0x78 getter -> dsq_get"},
        {"va": hex(lv + 0x80), "file_off": hex(va_to_fo(lv + 0x80)), "old_target": hex(u64(appfw, va_to_fo(lv + 0x80))), "new_off": hex(entries["set"]), "note": "leaf 1085 +0x80 setter -> dsq_set"},
        {"va": hex(lv + 0x88), "file_off": hex(va_to_fo(lv + 0x88)), "old_target": hex(u64(appfw, va_to_fo(lv + 0x88))), "new_off": hex(entries["commit"]), "note": "leaf 1085 +0x88 commit -> dsq_commit"},
        {"va": hex(lv + 0xA8), "file_off": hex(va_to_fo(lv + 0xA8)), "old_target": hex(u64(appfw, va_to_fo(lv + 0xA8))), "new_off": hex(entries["avail"]), "note": "leaf 1085 +0xa8 avail -> dsq_avail"},
    ]
    for alias in DONORS:
        cidx = u16(appfw, opt_idx[alias] + S["row_cond_idx"])
        cva = S["cond_table"] + 8 * cidx
        cfo = va_to_fo(cva)
        ptrs.append({
            "va": hex(cva),
            "file_off": hex(cfo),
            "old_target": hex(u64(appfw, cfo)),
            "new_off": hex(entries["cond"]),
            "note": f"option {alias} cond_table[{cidx:#x}] -> dsq_cond",
        })
    for alias in ALIASES:
        iidx = u16(appfw, opt_idx[alias] + S["row_inh_idx"])
        iva = S["inh_table"] + 8 * iidx
        ifo = va_to_fo(iva)
        ptrs.append({
            "va": hex(iva),
            "file_off": hex(ifo),
            "old_target": hex(u64(appfw, ifo)),
            "new_off": hex(entries["avail"]),
            "note": f"option {alias} inh_table[{iidx:#x}] -> dsq_avail",
        })

    trees = [
        {"va": hex(S["group_container"]), "key": a, "old": S["donor_group"], "new": S["dsq_group"], "note": f"GROUP_CONTAINER[{a}] {S['donor_group']} -> {S['dsq_group']}"}
        for a in DONORS
    ]

    seg0, seg1, relro = elf_meta["seg0"], elf_meta["seg1"], elf_meta["relro"]
    relocated, relative = elf_meta["relocated"], elf_meta["relative"]
    s0_spans = []
    for e in s0_patches + label_slots:
        va, fo, ln = int(e["va"], 16), int(e["file_off"], 16), e["len"]
        assert va == fo and va + ln <= seg0[3], e
        assert not (relocated & set(range(va, va + ln))), f"seg0 overlaps relocation: {hex(va)}"
        s0_spans.append((va, ln))
    s0_spans.sort()
    assert all(s0_spans[k][0] + s0_spans[k][1] <= s0_spans[k + 1][0] for k in range(len(s0_spans) - 1)), "seg0 entries overlap"

    ds_spans = []
    for e in ds_patches:
        va, fo, ln = int(e["va"], 16), int(e["file_off"], 16), e["len"]
        assert va == fo + RW_DELTA and relro[2] <= va and va + ln <= relro[2] + relro[4], e
        assert not (relocated & set(range(va, va + ln))), f"ds overlaps relocation: {hex(va)}"
        ds_spans.append((va, ln))
    for p in ptrs:
        va, fo, ot = int(p["va"], 16), int(p["file_off"], 16), int(p["old_target"], 16)
        assert va == fo + RW_DELTA and va % 8 == 0 and relro[2] <= va and va + 8 <= relro[2] + relro[4], p
        assert va in relative and relative[va] == ot, f"ptr not R_AARCH64_RELATIVE to {hex(ot)}: {hex(va)}"
        ds_spans.append((va, 8))
    ds_spans.sort()
    assert all(ds_spans[k][0] + ds_spans[k][1] <= ds_spans[k + 1][0] for k in range(len(ds_spans) - 1)), "ds/ptr entries overlap"

    bss_lo, bss_hi = seg1[2] + seg1[3], seg1[2] + seg1[4]
    for t in trees:
        cva = int(t["va"], 16)
        assert bss_lo <= cva and cva + 0x30 <= bss_hi, t

    states_doc = {}
    for k in range(len(NAMES)):
        states_doc[str(k)] = {
            "name": NAMES[k],
            "lens": LENS[k],
            "fit": FITS[k],
            "line_b_n_d": list(RATIOS[k]),
            "frame_rect": list(FRAME_RECTS[k]),
            "panel_rect_3x2": list(geom[k]["movie_1024x682"]),
            "evf_rect_4x3": list(geom[k]["stills_evf_2048x1536"]),
            "hdmi_rect_16x9": list(geom[k]["movie_hdmi_1920x1080"]),
            "alias": ALIASES[k],
        }

    doc = {
        "design": "dsqmenu_a7r5_v1",
        "title": "A7R V 4.00: De-Squeeze Display preview menu (9 ratios, movie & stills, leaf 1085)",
        "status": "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE. 100% volatile RAM-only (zero flash/NVRAM/Backup writes).",
        "library": "appFw.so",
        "rw_delta": hex(RW_DELTA),
        "artifact_sha256": {
            "appFw.so": SHA_APPFW,
            "libObj.so": SHA_LIBOBJ,
            "cpapp-b.bin": SHA_CPAPP,
        },
        "native_apply_rule": "Sony's native apply path (setter 0x1c821a8, commit 0x1c96dc8, 0x252ca34, 0x26948a4, 0x26947a4) is NEVER referenced or called; sony_get (0x1c0f6c4) is called read-only.",
        "steps": {"check": "D36", "apply": "D37", "putback": "D38"},
        "filenames": {"D36": "libJit_a7r5_dsqmenu36.so", "D37": "libJit_a7r5_dsqmenu37.so", "D38": "libJit_a7r5_dsqmenu38.so"},
        "goes_with": [
            "S16 lcdfill_a7r5_v1 (line A=0 and movie T0/T1/T2=(0,0,640,480) in 3:2 state: movie lines require S16; stills lines work standalone)"
        ],
        "entries": {k: hex(v) if k != "nrows" else v for k, v in entries.items()},
        "block_bytes": len(image),
        "block_sha256": hashlib.sha256(image).hexdigest(),
        "block": image.hex(),
        "coprocessor_layout": {
            "rear_lcd_aspect": "3:2 (panel code 1, 1024x682 physical / 640x480 AF widget grid)",
            "evf_aspect": "4:3 (panel code 0, 2048x1536)",
            "hdmi_aspect": "16:9 (panel code 2, 1920x1080)",
            "movie_lines": ["A (0x1f0ea8)", "B (0x1f10a0)", "T0 (0xe897d4)", "T1 (0xe8984c)", "T2 (0xe898c4)"],
            "stills_lines": ["SS (0x1f0e58)", "SF (0x1f0ebc)", "SFb (0x1f0ec0..0x1f0ec4)", "SK (0x1f1098)", "SJ (0x1f1090)", "ST0 (0xe897bc)", "ST0b (0xe897c0)", "ST1 (0xe89834)", "ST2 (0xe898ac)"],
            "stills_stock": list(ST_STOCK),
        },
        "relocation_bounds": {
            "seg0_end": hex(seg0[3]),
            "relro_range": [hex(relro[2]), hex(relro[2] + relro[4])],
            "bss_range": [hex(bss_lo), hex(bss_hi)],
            "non_reloc_sites_checked": len(s0_patches) + len(ds_patches) + len(label_slots),
            "relative_ptrs_checked": len(ptrs),
        },
        "s0_patches": s0_patches,
        "label_slots": label_slots,
        "ds_patches": ds_patches,
        "ptrs": ptrs,
        "trees": trees,
        "cp_descriptors": [
            {"name": nm, "line": hex(la), "first_word": hex(la + 4 * b), "base": b, "nw": nw, "guards": [hex(la + 4 * o) for o in goffs], "ncand": nc}
            for nm, la, b, _, nc, nw, _, _, goffs, _ in cp_rows
        ],
        "states": states_doc,
    }
    OUT_JSON.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf8")
    return doc


def write_pb_header(doc: dict):
    """Emit helper/expected_pb_dsqmenu_a7r5_v1.h for readcheck.c levels 36/37/38."""
    t0 = []
    for e in doc["s0_patches"]:
        if e["kind"] == "guard":
            t0.append((int(e["va"], 16), 0, bytes.fromhex(e["stock"]), b""))
        else:
            t0.append((int(e["va"], 16), 1, bytes.fromhex(e["old"]), bytes.fromhex(e["new"])))
    for e in doc["label_slots"]:
        old = bytes.fromhex(e["old"])
        t0.append((int(e["va"], 16), 2, old, old))

    ds_guards = sorted((e for e in doc["ds_patches"] if e["kind"] == "guard"), key=lambda e: int(e["va"], 16))
    ds_sites = [e for e in doc["ds_patches"] if e["kind"] == "site"]
    lv = A7R5_SPEC["leaf_va"]
    assert int(ds_sites[-1]["va"], 16) == lv + 0x54  # leaf count written last

    td = []
    for e in ds_guards:
        td.append((int(e["va"], 16), 0, bytes.fromhex(e["stock"]), b"", int(e["file_off"], 16)))
    for e in ds_sites:
        td.append((int(e["va"], 16), 1, bytes.fromhex(e["old"]), bytes.fromhex(e["new"]), int(e["file_off"], 16)))

    ptrs = [(int(p["va"], 16), int(p["file_off"], 16), int(p["old_target"], 16), int(p["new_off"], 16)) for p in doc["ptrs"]]
    trees = [(int(t["va"], 16), t["key"], t["old"], t["new"]) for t in doc["trees"]]
    block = bytes.fromhex(doc["block"])

    assert max(len(t0), len(td), len(ptrs), len(trees)) <= 64, (len(t0), len(td), len(ptrs), len(trees))
    hx = lambda b: ", ".join("0x%02x" % x for x in b.ljust(16, b"\0"))
    out = [
        "/* Generated by build_dsqmenu_a7r5.py (ILCE-7RM5 4.00), OFFLINE-EMULATED ONLY -- NOT YET RUN ON PHYSICAL HARDWARE. Do not edit. */",
        f"/* appFw.so {doc['artifact_sha256']['appFw.so'][:16]}... (ILCE-7RM5 4.00). kind 1: site; kind 0: guard; kind 2: label slot. */",
        '#define PB_DESIGN "dsqmenu_a7r5_v1"',
        '#define PB_LIB "appFw.so"',
        f"#define PB_N_S0 {len(t0)}",
        f"#define PB_N_DS {len(td)}",
        f"#define PB_N_PTR {len(ptrs)}",
        f"#define PB_N_TREE {len(trees)}",
        "#define PB_MAX 64",
        f"static const struct pb_site pb_s0[{len(t0)}] = {{",
    ]
    out += [f"    {{ 0x{a:x}, {len(o)}, {k}, {{ {hx(o)} }}, {{ {hx(n)} }} }}," for a, k, o, n in t0]
    out += ["};", f"static const struct pb_site pb_ds[{len(td)}] = {{"]
    out += [f"    {{ 0x{a:x}, {len(o)}, {k}, {{ {hx(o)} }}, {{ {hx(n)} }} }}," for a, k, o, n, _ in td]
    out += [
        "};",
        f"static const volatile u32 pb_ds_foff[{len(td)}] = {{ {', '.join(f'0x{e[4]:x}' for e in td)} }};",
        f"static const struct pb_ptr pb_ptr[{len(ptrs)}] = {{",
    ]
    out += [f"    {{ 0x{va:x}, 0x{fo:x}, 0x{ot:x}, 0x{no:x} }}," for va, fo, ot, no in ptrs]
    out += ["};", f"static const volatile struct pb_treev pb_trees[{len(trees)}] = {{"]
    out += [f"    {{ 0x{c:x}, {k}, {o}, {n} }}," for c, k, o, n in trees]
    out += [
        "};",
        f"#define PB_BLOCK_BYTES {len(block)}UL",
        f"static const u8 pb_block[{len(block)}] = {{   /* sha256 {doc['block_sha256'][:16]} */",
    ]
    out += ["    " + ", ".join(f"0x{x:02x}" for x in block[k : k + 16]) + "," for k in range(0, len(block), 16)]
    out.append("};")
    OUT_HEADER.write_text("\n".join(out) + "\n", encoding="ascii")
    return len(t0), len(td), len(ptrs), len(trees)
