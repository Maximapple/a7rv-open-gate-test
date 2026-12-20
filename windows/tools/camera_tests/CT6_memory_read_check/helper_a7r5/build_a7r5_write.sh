#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only. Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Build the A7R V 4.00 write libraries from the A7 IV helper's source (helper/readcheck.c), with this build's tables and constants
# (A7R V port, 2026-11-29). Run gen_a7r5_write.py first.
# usage: build_a7r5_write.sh        (writes libJit_a7r5_<step>.so into this folder and prints SHA-256, size, step)
# Flags are those of helper/rebuild.sh. Differences from an A7 IV build: the headers of gen_a7r5_write.py, the A7R V 4.00 libsencore.so to
# link against, and these constants (modding/A7R5_PORT.md section 3):
#   level 5/6   IMAGER 0x1774e9c (the getter 0x95cacc returns it), drive-parameter pointer at control +0x690 (the constructor block stores
#            it at 0x95ec2e), stored record 0x160 bytes (0x95f9ec). The headers set MULTI_REC: two stored records (0x880, 0x8c0), each in
#            an NTSC and a PAL variant.
#   level 19/20  av-cam.bin at physical 0x401000000 (kemco.txt: memrsv=0x01000000@0x401000000:ex)
#   level 36/37/38  appFw.so in the main process, through /proc/self/mem (no constants: the header carries the sites and guards)
# Steps: L = open gate (5/6 sensor side ogsq_a7r5_v1, 16/17 output size, 19/20 encoder side with the MP4 header heights), R5/R6 = the
# real-rows sensor step, B5/B6 = the band diagnostic (test0), T5/T6 = the bottom-band diagnostic (test5), N19 = the encoder side without
# the header heights, I = XAVC S-I 4K (19/20), M = the encoder side with 29.97p as well (19/20, in L19's place), J = XAVC S-I 4K with
# 29.97p as well (19/20, in I19's place), S = the screen words for the 3:2 rear panel (16/17, lcdfill_a7r5_v1). M20 puts back L19's and
# N19's state too, J20 I19's (their sites are M19's / J19's with the same bytes). No raw-write-buffer step (the stock buffer holds the
# 3,188-row stage), no resize-override step (this body has no override) and no C-key routine.
set -e
H="$(cd "$(dirname "$0")" && pwd)"
SEN="$H/../../../work/extracted/a7r5_400/0700_part_image/dev/nflasha15/lib/libsencore.so"
cd "$H/../helper"
CC=(../../../work/venv_zig/Scripts/python.exe -m ziglang cc -target aarch64-linux-gnu -std=gnu11 -O1 -Wall -Wextra -Werror -fPIC -shared -nostdlib -ffreestanding
    -fno-stack-protector -fno-builtin -fno-asynchronous-unwind-tables -Wl,-soname,libJit.so -Wl,--no-undefined -Wl,-z,now -g0 -s -Wl,-z,max-page-size=4096)
SENSOR=(-DIMAGER=0x1774e9cUL -DCTRL_DRVPARAM=0x690U -DREC=0x160U)
for L in 5 6; do
  for PAIR in L:ogsq_a7r5_v1 R:ogh2560_a7r5_v1 B:fhband_a7r5_v1 T:ogbb_a7r5_v1; do
    S="${PAIR%%:*}"; D="${PAIR##*:}"
    "${CC[@]}" -DLEVEL=$L "-DSITES_H=\"expected_sites_$D.h\"" "-DDESIGN_LABEL=\"$D\"" "${SENSOR[@]}" readcheck.c "$SEN" -o "$H/libJit_a7r5_$S$L.so"
  done
done
for L in 16 17; do
  "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_outsz2560_a7r5_v1.h"' readcheck.c "$SEN" -o "$H/libJit_a7r5_L$L.so"
  "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_lcdfill_a7r5_v1.h"' readcheck.c "$SEN" -o "$H/libJit_a7r5_S$L.so"
  # C = the full-height fine window vwin_a7r5_v2 (apply/putback --full-window; header: modding/a7r5/gen_vwin_a7r5.py)
  "${CC[@]}" -DLEVEL=$L '-DWORDS_H="expected_words_vwin_a7r5_v2.h"' readcheck.c "$SEN" -o "$H/libJit_a7r5_C$L.so"
done
for L in 19 20; do
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_ogfile2560_hs_s_a7r5_v2.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_a7r5_L$L.so"
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_ogfilesi2560_a7r5_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_a7r5_I$L.so"
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_ogfile2560_hs_s_a7r5_v3.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_a7r5_M$L.so"
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_ogfilesi2560_a7r5_v2.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_a7r5_J$L.so"
done
"${CC[@]}" -DLEVEL=19 '-DMP_H="expected_mp_ogfile2560_hs_s_a7r5_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_a7r5_N19.so"
# G = the Big 6 Home Screen step (kit 0.3): big6_a7r5_v1, three key-type bytes of appFw.so's custom-key table. Levels 36 (check, read-only),
# 37 (apply), 38 (put back) of readcheck.c with -DPB_H; the libraries print the design's build id (a7r5_run.py DESIGN_BUILD).
# K = xmlmeta_a7r5_v1: the clip XML of an open-gate recording says 3840 x 2560 and 3:2 (libmpr.so; header: modding/a7r5/xmlmeta/)
for L in 19 20; do
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_xmlmeta_a7r5_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_a7r5_K$L.so"
done
# Q = codeclevel_a7r5_v1: the MP4 avcC / hvcC level of an open-gate recording is the 4K one (libmpr.so; header: modding/a7r5/codeclevel/)
for L in 19 20; do
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_codeclevel_a7r5_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_a7r5_Q$L.so"
done
for L in 36 37 38; do
  "${CC[@]}" -DLEVEL=$L '-DPB_H="expected_pb_big6_a7r5_v1.h"' readcheck.c -o "$H/libJit_a7r5_G$L.so"
done
# A / O = the De-Squeeze Display step: dsqmenu_v7_a7r5_v3 (stock gate) and dsqmenu_v7_a7r5_v3og (open gate), levels 36/37/38 with -DPB_H
# (headers: modding/a7r5/dsqmenu/gen_pb_v3_a7r5.py). Built with ziglang 0.13.0 (clang 18.1.6, as this kit's own pins).
for L in 36 37 38; do
  "${CC[@]}" -DLEVEL=$L '-DPB_H="expected_pb_dsqmenu_v7_a7r5_v3.h"' readcheck.c -o "$H/libJit_a7r5_A$L.so"
  "${CC[@]}" -DLEVEL=$L '-DPB_H="expected_pb_dsqmenu_v7_a7r5_v3og.h"' readcheck.c -o "$H/libJit_a7r5_O$L.so"
  "${CC[@]}" -DLEVEL=$L -DPB_MAX=256 '-DPB_H="expected_pb_shutterangle3_a7r5_v1.h"' readcheck.c -o "$H/libJit_a7r5_SA$L.so"
  "${CC[@]}" -DLEVEL=$L -DPB_MAX=256 '-DPB_H="expected_pb_bkclamp3_a7r5_v1.h"' readcheck.c -o "$H/libJit_a7r5_BK$L.so"
  "${CC[@]}" -DLEVEL=$L -Wl,--build-id=none '-DPB_H="expected_ce_ceiiso_a7r5_v1.h"' a7r5_ceiiso.c -o "$H/libJit_a7r5_CB$L.so"
  "${CC[@]}" -DLEVEL=$L -Wl,--build-id=none '-DPB_H="expected_ci_cineei2_a7r5_v1.h"' a7r5_cineei2.c -o "$H/libJit_a7r5_CE$L.so"
done
# H = the HEVC 25p step: hevc25p_a7r5_v1, XAVC S 4K 4:2:2 10-bit records HEVC (two code words of appFw.so), levels 36/37/38 with -DPB_H
# (header: modding/a7r5/hevc25p/gen_hevc25p_a7r5.py). Built with ziglang 0.13.0.
for L in 36 37 38; do
  "${CC[@]}" -DLEVEL=$L '-DPB_H="expected_pb_hevc25p_a7r5_v1.h"' readcheck.c -o "$H/libJit_a7r5_H$L.so"
done
# m = the 4K 59.94p / 50p sensor step og60_a7r5_v6 (levels 5/6, MULTI_REC with one mode, 0x820), o = its file step ogfile2560_60p_a7r5_v1
# (levels 19/20; its header lists an encoder step's per-format bytes as guards), h = encmem_a7r5_v1 (levels 19/20: the larger encoder
# block for XAVC HS 4K 4:2:2 10-bit at 59.94p / 50p, one word of av-cam.bin). Headers: modding/a7r5/og60/gen_og60_a7r5.py. ziglang 0.13.0.
for L in 5 6; do
  "${CC[@]}" -DLEVEL=$L '-DSITES_H="expected_sites_og60_a7r5_v6.h"' '-DDESIGN_LABEL="og60_a7r5_v6"' "${SENSOR[@]}" readcheck.c "$SEN" -o "$H/libJit_a7r5_m$L.so"
done
for L in 19 20; do
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_ogfile2560_60p_a7r5_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_a7r5_o$L.so"
  "${CC[@]}" -DLEVEL=$L '-DMP_H="expected_mp_encmem_a7r5_v1.h"' -DAVCAM_PHYS=0x401000000UL readcheck.c -o "$H/libJit_a7r5_h$L.so"
done
cd "$H"
for N in L5 L6 R5 R6 B5 B6 T5 T6 L16 L17 S16 S17 C16 C17 L19 L20 N19 I19 I20 M19 M20 J19 J20 K19 K20 Q19 Q20 G36 G37 G38 A36 A37 A38 O36 O37 O38 H36 H37 H38 m5 m6 o19 o20 h19 h20 SA36 SA37 SA38 BK36 BK37 BK38 CB36 CB37 CB38 CE36 CE37 CE38; do echo "$(sha256sum libJit_a7r5_$N.so | cut -d' ' -f1) $(stat -c %s libJit_a7r5_$N.so) $N"; done
