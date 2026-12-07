#!/usr/bin/env python3
"""Constants, firmware spec, and binary verification for dsqmenu_a7r5_v1 (ILCE-7RM5 4.00)."""
import hashlib
import io
import os
import struct
from pathlib import Path

from elftools.elf.elffile import ELFFile

CP_BASE = 0x108000
RW_DELTA = 0x10000
SEG1_START = 0x5020048

SHA_APPFW = "41bd8f4cda1f44c7038912837737e1ce6a650065f2108061ada30e5c7f9ce7c7"
SHA_LIBOBJ = "0d0be8f1e48b3c74330f9afab698ac352b3c2a922f7231ffc836591529a9fdf9"
SHA_CPAPP = "3269bf62426339791fcfbe8529698cd4accbe6c3d2ea61cd7c368a90ab7ee7c8"

# Nine states on A7R V rear 3:2 monitor (panel code 1, 1024x682 / 640x480 widget grid)
NAMES = [
    "3:2",
    "2:1",
    "2.25:1",
    "2.39:1",
    "2.55:1",
    "9:8 (1.33x turned)",
    "1:1 (1.5x turned)",
    "15:16 (1.6x turned)",
    "15:17 (1.7x turned)",
]
LENS = [
    "normal lens",
    "1.33x anamorphic",
    "1.5x anamorphic",
    "1.6x anamorphic",
    "1.7x anamorphic",
    "1.33x anamorphic turned 90 degrees",
    "1.5x anamorphic turned 90 degrees",
    "1.6x anamorphic turned 90 degrees",
    "1.7x anamorphic turned 90 degrees",
]
RATIOS = [(9, 16), (1, 2), (4, 9), (5, 12), (20, 51), (8, 9), (1, 1), (16, 15), (17, 15)]
FITS = [0, 3, 3, 3, 3, 2, 2, 2, 2]
FRAME_RECTS = [
    (0, 0, 640, 480),
    (0, 60, 640, 360),
    (0, 80, 640, 320),
    (0, 90, 640, 300),
    (0, 99, 640, 282),
    (80, 0, 480, 480),
    (107, 0, 426, 480),
    (120, 0, 400, 480),
    (132, 0, 375, 480),
]
STOCK_T = (0, 38, 640, 404)
STOCK_B_RATIO = (9, 16)
STOCK_SK_RATIO = (2, 3)
ST_STOCK = (0, 0, 640, 480)

# Option aliases: 3273..3275 belong to host leaf 1085 (De-Squeeze Display, hidden col 16);
# 1646..1641 borrowed from hidden Angle leaf 443 (hidden col 16, group 431).
ALIASES = [3273, 3274, 3275, 1646, 1645, 1644, 1643, 1642, 1641]
ROWS = [3273, 3274, 3275]
DONORS = [1646, 1645, 1644, 1643, 1642, 1641]

FORBIDDEN = {
    "sony_set": 0x1C821A8,
    "sony_commit": 0x1C96DC8,
    "sony_nvram_set": 0x252CA34,
    "sony_nvram_helper": 0x26948A4,
    "sony_commit_inner": 0x26947A4,
}

A7R5_SPEC = {
    "camera": "ILCE-7RM5 4.00",
    "magic": 0x4D515344,
    "col": 16,
    "product_index_va": 0x598E7A8,
    "model_table_va": 0x3723C08,
    "col_table_va": 0x3E18788,
    "option_index": 0x5030590,
    "options": 5591,
    "row_bytes": 0x80,
    "row_text": 0x08,
    "row_help": 0x10,
    "row_cond_idx": 0x30,
    "row_val": 0x34,
    "row_set": 0x38,
    "row_col0": 0x44,
    "row_inh_idx": 0x74,
    "leaf_index": 0x502A980,
    "leaves": 1473,
    "leaf_va": 0x5848FB8,
    "leaf_num": 1085,
    "dsq_group": 1066,
    "dsq_setting": 0x815,
    "donor_group": 431,
    "donor_setting": 0x65D,
    "donor_leaf_va": 0x5843E08,
    "donor_leaf_num": 443,
    "cond_table": 0x582EDB0,
    "inh_table": 0x5060E08,
    "group_container": 0x7545FE0,
    "group_array": 0x3E1C7B0,
    "leaf_map_container": 0x7546160,
    "leaf_map_array": 0x3E44DE0,
    "leaf_map_count": 1589,
    "txt_title": 0x021C6E17,
    "txt_help": 0x021C6E16,
    "txt_21": 0x021C6193,
    "txt_239": 0x021C6195,
    "vtable": 0x582D618,
    "funcs": {
        "init": 0x16F6550,
        "dlsym": 0x16DAC90,
        "system_mode": 0x28A3C28,
        "vdf_layout": 0x3517C5C,
        "sony_get": 0x1C0F6C4,
        "sony_set": 0x1C821A8,
        "sony_commit": 0x1C96DC8,
        "sony_avail": 0x1C0F5E4,
        "cond_true": 0x1C5FE6C,
        "col_get": 0x1BCCEC4,
    },
    "libobj": {
        "inst": 0x170ACC,
        "mktext": 0x12005C,
        "impl": 0x2D2160,
    },
}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def u16(buf: bytes, off: int) -> int:
    return struct.unpack_from("<H", buf, off)[0]


def u32(buf: bytes, off: int) -> int:
    return struct.unpack_from("<I", buf, off)[0]


def u64(buf: bytes, off: int) -> int:
    return struct.unpack_from("<Q", buf, off)[0]


def va_to_fo(va: int) -> int:
    return va - RW_DELTA if va >= SEG1_START else va


def find_fw_paths(arg_dir: str = None):
    """Locate A7R V 4.00 firmware binaries via --fw-dev, A7RV_FW_DEV, or A7RV_APPFW + A7RV_CPAPP_B."""
    cands = []
    if arg_dir:
        cands.append(Path(arg_dir))
    if os.environ.get("A7RV_FW_DEV"):
        cands.append(Path(os.environ["A7RV_FW_DEV"]))
    appfw_env = os.environ.get("A7RV_APPFW")
    cpapp_env = os.environ.get("A7RV_CPAPP_B")
    if appfw_env and cpapp_env:
        p_appfw = Path(appfw_env)
        p_libobj = Path(os.environ.get("A7RV_LIBOBJ") or (p_appfw.parent / "libObj.so"))
        p_cpapp = Path(cpapp_env)
        if p_appfw.is_file() and p_libobj.is_file() and p_cpapp.is_file():
            return p_appfw, p_libobj, p_cpapp
    for c in cands:
        p_appfw = c / "nflasha15_unpacked/lib/appFw.so"
        p_libobj = c / "nflasha15_unpacked/lib/libObj.so"
        p_cpapp = c / "nflasha8_unpacked/cpapp-b.bin"
        if p_appfw.is_file() and p_libobj.is_file() and p_cpapp.is_file():
            return p_appfw, p_libobj, p_cpapp
    raise SystemExit("A7R V 4.00 firmware not found (pass --fw-dev, A7RV_FW_DEV, or A7RV_APPFW + A7RV_CPAPP_B)")


def verify_appfw_and_libobj(appfw: bytes, libobj: bytes):
    """Verify A7R V appFw.so and libObj.so tables, relocations, leaves, and option rows."""
    S = A7R5_SPEC
    assert u32(appfw, S["model_table_va"] + 4 * 23) == 3
    assert appfw[S["col_table_va"] + 2] == S["col"]

    opt_idx = {}
    base = va_to_fo(S["option_index"])
    for i in range(S["options"]):
        opt_idx[u32(appfw, base + 16 * i)] = u64(appfw, base + 16 * i + 8)

    cond_users, inh_users = {}, {}
    for k, p in opt_idx.items():
        cond_users.setdefault(u16(appfw, p + S["row_cond_idx"]), []).append(k)
        inh_users.setdefault(u16(appfw, p + S["row_inh_idx"]), []).append(k)

    for a in ROWS:
        r = va_to_fo(opt_idx[a])
        assert u32(appfw, r) == a
        assert u32(appfw, r + S["row_set"]) == S["dsq_setting"]
        assert u16(appfw, r + S["row_col0"] + 2 * S["col"]) == 0
        assert u16(appfw, r + S["row_cond_idx"]) == 0
        assert inh_users[u16(appfw, r + S["row_inh_idx"])] == [a]
    for a in DONORS:
        r = va_to_fo(opt_idx[a])
        assert u32(appfw, r) == a
        assert u32(appfw, r + S["row_set"]) == S["donor_setting"]
        assert u16(appfw, r + S["row_col0"] + 2 * S["col"]) == 0
        assert cond_users[u16(appfw, r + S["row_cond_idx"])] == [a]
        assert inh_users[u16(appfw, r + S["row_inh_idx"])] == [a]

    leaf_idx = {}
    lbase = va_to_fo(S["leaf_index"])
    for i in range(S["leaves"]):
        leaf_idx[u64(appfw, lbase + 16 * i)] = u64(appfw, lbase + 16 * i + 8)
    assert leaf_idx[S["leaf_num"]] == S["leaf_va"]

    lfo = va_to_fo(S["leaf_va"])
    assert u32(appfw, lfo) == S["txt_title"] and u32(appfw, lfo + 0x0C) == S["txt_help"]
    assert u16(appfw, lfo + 0x2C + 2 * S["col"]) == 0
    assert u32(appfw, lfo + 0x54) == len(ROWS)
    assert u64(appfw, lfo + 0x58) == opt_idx[ROWS[0]]
    assert u32(appfw, lfo + 0x64) == S["dsq_setting"]
    assert u64(appfw, lfo + 0x70) == S["funcs"]["cond_true"]
    assert u64(appfw, lfo + 0x78) == S["funcs"]["sony_get"]
    assert u64(appfw, lfo + 0x80) == S["funcs"]["sony_set"]
    assert u64(appfw, lfo + 0x88) == S["funcs"]["sony_commit"]
    assert u64(appfw, lfo + 0xA8) == S["funcs"]["sony_avail"]

    assert leaf_idx[S["donor_leaf_num"]] == S["donor_leaf_va"]
    dlfo = va_to_fo(S["donor_leaf_va"])
    assert u16(appfw, dlfo + 0x2C + 2 * S["col"]) == 0
    assert u32(appfw, dlfo + 0x64) == S["donor_setting"]

    for lid, lp in leaf_idx.items():
        if u16(appfw, va_to_fo(lp) + 0x2C + 2 * S["col"]) != 0:
            assert u32(appfw, va_to_fo(lp) + 0x64) not in (S["dsq_setting"], S["donor_setting"]), lid

    gpairs = [struct.unpack_from("<ii", appfw, S["group_array"] + 8 * i) for i in range(S["options"])]
    assert min(k for k, _ in gpairs) >= 0
    for a in ROWS:
        assert [v for k, v in gpairs if k == a] == [S["dsq_group"]], a
    for a in DONORS:
        assert [v for k, v in gpairs if k == a] == [S["donor_group"]], a

    lmap = [struct.unpack_from("<ii", appfw, S["leaf_map_array"] + 8 * i) for i in range(S["leaf_map_count"])]
    assert [v for k, v in lmap if k == S["dsq_group"]] == [S["leaf_num"]]
    assert [v for k, v in lmap if k == S["donor_group"]] == [S["donor_leaf_num"]]

    af_ef = ELFFile(io.BytesIO(appfw))
    ph = [(s["p_type"], s["p_offset"], s["p_vaddr"], s["p_filesz"], s["p_memsz"]) for s in af_ef.iter_segments()]
    loads = [p for p in ph if p[0] == "PT_LOAD"]
    assert len(loads) == 2 and loads[0][1] == 0 and loads[0][2] == 0
    assert loads[1][2] - loads[1][1] == RW_DELTA
    relro = next(p for p in ph if p[0] == "PT_GNU_RELRO")
    relocated, relative = set(), {}
    for sec_name in (".rela.dyn", ".rela.plt"):
        sec = af_ef.get_section_by_name(sec_name)
        for r in sec.iter_relocations():
            off = r["r_offset"]
            relocated.update(range(off, off + 8))
            if r["r_info_type"] == 1027:
                relative[off] = r["r_addend"]
    elf_meta = {"seg0": loads[0], "seg1": loads[1], "relro": relro, "relocated": relocated, "relative": relative}

    ef = ELFFile(io.BytesIO(libobj))
    dynsym = ef.get_section_by_name(".dynsym")
    want_inst = "_ZN2ux6resmgr15ResourceManager15sys_getInstanceEv"
    inst_sym = [s.entry["st_value"] for s in dynsym.iter_symbols() if s.name == want_inst]
    assert inst_sym == [S["libobj"]["inst"]], inst_sym
    return opt_idx, elf_meta
