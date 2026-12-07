#!/usr/bin/env python3
"""Offline builder & verifier for dsqmenu_a7r5_v1 (ILCE-7RM5 / A7R V firmware 4.00).

OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.
100% volatile RAM-only (zero flash/NVRAM/Backup writes).

Reads unpacked A7R V 4.00 firmware files in place (via --fw-dev, A7RV_FW_DEV, or
A7RV_APPFW / A7RV_CPAPP_B), verifies all SHA-256 hashes, tables, guards, and
instructions, builds pool_a7r5.h, compiles menu.c with zig cc to a
position-independent freestanding AArch64 block, writes
windows/tools/modding/designs/dsqmenu_a7r5_v1.json and
windows/tools/camera_tests/CT6_memory_read_check/helper/expected_pb_dsqmenu_a7r5_v1.h,
and verifies block, real appFw.so menu, and Thumb-2 cpapp-b.bin geometry in Unicorn.
"""
import argparse
import sys
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from cp_descriptors_a7r5 import POOL_H, build_cp_descriptors, build_pool_h, build_rows_blob, compile_block
from design_emit_a7r5 import OUT_HEADER, OUT_JSON, REPO, build_design_json, write_pb_header
from emu_a7r5_dsqmenu import emulate_appfw_menu, emulate_cp_geometry, run_block_emulation
from spec_a7r5 import (
    SHA_APPFW,
    SHA_CPAPP,
    SHA_LIBOBJ,
    find_fw_paths,
    sha256_file,
    verify_appfw_and_libobj,
)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fw-dev", help="Path to unpacked 0700_part_image/dev directory")
    a = ap.parse_args()
    p_appfw, p_libobj, p_cpapp = find_fw_paths(a.fw_dev)

    assert sha256_file(p_appfw) == SHA_APPFW
    assert sha256_file(p_libobj) == SHA_LIBOBJ
    assert sha256_file(p_cpapp) == SHA_CPAPP

    appfw = p_appfw.read_bytes()
    libobj = p_libobj.read_bytes()
    cpapp = p_cpapp.read_bytes()

    opt_idx, elf_meta = verify_appfw_and_libobj(appfw, libobj)
    words, cp_rows = build_cp_descriptors(cpapp)
    labs, g_sget = build_pool_h(appfw, libobj, opt_idx, words, cp_rows)
    rows_blob = build_rows_blob(appfw, opt_idx)
    image, entries = compile_block(rows_blob)
    geom = emulate_cp_geometry(cpapp, cp_rows)
    doc = build_design_json(appfw, cpapp, opt_idx, labs, image, entries, cp_rows, elf_meta, geom)
    hdr_counts = write_pb_header(doc)
    cases = run_block_emulation(image, entries, cpapp, libobj, cp_rows, opt_idx, labs, g_sget)
    menu_runs = emulate_appfw_menu(appfw, doc, libobj, cpapp, cp_rows, opt_idx, labs, g_sget)

    print(f"Built {OUT_JSON.relative_to(REPO)}, {OUT_HEADER.relative_to(REPO)}, and {POOL_H.relative_to(REPO)}")
    print(f"  block: {len(image)} bytes (code+rows), sha256={doc['block_sha256']}")
    print(f"  entries: {doc['entries']}")
    print(f"  pb header counts: s0={hdr_counts[0]}, ds={hdr_counts[1]}, ptrs={hdr_counts[2]}, trees={hdr_counts[3]}")
    print(f"  AArch64 block emulation: {cases} cases PASSED")
    print(f"  AArch64 real appFw.so menu emulation: {menu_runs} full scenarios PASSED")
    print(f"  ARM32 Thumb-2 cpapp-b.bin geometry emulation: {len(geom)} states PASSED")
    for g in geom:
        print(
            f"    [{g['state']}] {g['name']:20s} 1024={g['movie_1024x682']} "
            f"hdmi={g['movie_hdmi_1920x1080']} evf={g['stills_evf_2048x1536']}"
        )


if __name__ == "__main__":
    main()
