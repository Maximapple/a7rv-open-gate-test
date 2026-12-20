# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""A7R V (ILCE-7RM5) firmware 4.00: run one of the two READ-ONLY helper libraries, or one write step, and save what it reports.

  python a7r5_run.py check --dry-run | --selftest
  python a7r5_run.py dump  --dry-run | --selftest
  python a7r5_run.py check --go --firmware-shown 4.00
  python a7r5_run.py dump  --go --firmware-shown 4.00 [--clear-result SHA256]
  python a7r5_run.py <write step> --go --writes-memory --firmware-shown 4.00      (a7r5_apply.py runs these)
  python a7r5_run.py G36 --go --firmware-shown 4.00                                (the Big 6 step's own read-only check)
  python a7r5_run.py A36 | O36 --go --firmware-shown 4.00                          (the De-Squeeze step's own read-only check)
  python a7r5_run.py H36 --go --firmware-shown 4.00                                (the HEVC 25p step's own read-only check)

  check   identity of the camera's software and what every site of the open-gate designs holds now: READY / NOT READY
          (the screen step's words and the two panel-type bytes are reported as well, not counted)
  dump    the same, plus kernel and memory facts, the coprocessor's logs and some of its tables (sensor registers and the window cells of
          the register matrix, stored records, the scaler's state, the memory manager's records, the display: panel type, fit word,
          frame tables, the picture-ratio constants), and the logs that show whether the camera restarted by itself

Both read-only libraries only read. Each creates one file, its result, on the camera's RAM disk; this script fetches it. The
library is written to the camera's service partition, loaded once, and deleted again in the same session.

The A7R V counterpart of a1_run.py (A7R V port, 2026-11-29): this camera's libraries, pins and result reader. NOTHING HERE HAS RUN ON AN
A7R V. The A7R V's main-processor software is the A7 IV's family; its image processor has the A7 IV's picture pipeline and display code
on the FX30 generation's control object. Its sensor sets the vertical window of the 2x2-binned 4K mode by three register-matrix cells
(flags, start block, half height), which the open gate sets to the full height in that mode's own column (modding/A7R5_PORT.md).
"""
import argparse
import hashlib
import json
import platform
import re
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "CT1_usb_first_contact"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "helper"))
sys.path.insert(0, str(HERE / "helper_a7r5"))
import ct1_common as c  # noqa: E402
import ct6_level1_run as R  # noqa: E402

FIRMWARE, MODEL, BUILD = "4.00", "ILCE-7RM5", "a7r5_400"
S3 = HERE / "helper_a7r5"                      # this kit's folder (the name S3 is kept from s3_run.py)
PINS = {"check": ("libJit_a7r5_check.so", "d6750d80c33b323883d716e1567dcd56e08ff6931f4a5f5d678c0d385d95da6e"),      # a7r5read_v1 (2026-11-29)
        "dump": ("libJit_a7r5_dump.so", "c72d8d93e3906778b73b5b5f4d752ab44f976be550558d756ff16def6a9844b5")}       # + the pages and the two logs
LEVELS = {"check": 101, "dump": 102}              # numbers outside the A7 IV runner's own levels: none of its level-specific code runs
# THE WRITE STEPS. Each is one library built from the A7 IV helper's write code with this camera's tables (helper_a7r5/build_a7r5_write.sh).
# They change the running camera's memory until a cold boot. They are run through a7r5_apply.py, never by a launcher of the read-only kit.
WRITE_STEPS = {
    "L5": ("libJit_a7r5_L5.so", "d21a90b09192d5fc2708dd9b4cf579ef03dfff500b778be58ef3f340b44f45fb",
           "apply the sensor-side design ogsq_a7r5_v1 (the 4K mode's 2x2-binned window made full height, 4752x3168, in modes 0x880/0x8c0: "
           "3 register-matrix cells, 6 table spans, 2 picture records squeezed into the stock 4336x2438 front end, the 2 stored records with 27/32)"),
    "L6": ("libJit_a7r5_L6.so", "eb1ba6cc6889c8bfa0c139e156517f0b1be4328f7c454e4e8a755438d0b7c30a", "put back the sensor-side design ogsq_a7r5_v1"),
    # R5/R6: the real-rows alternative (ogh2560_a7r5_v1): the same window, the first scaler makes a 4336x2560 picture (the A7 IV's ogh2560_v1
    # shape). Apply with --real-rows instead of L5; R6 puts it back (L6 refuses R5's records, and the reverse).
    "R5": ("libJit_a7r5_R5.so", "de14e987649763d4f4b7af596ff70344ceb55be1e90733fc5e3f7fea346e30c0",
           "apply the sensor-side design ogh2560_a7r5_v1 (the same full-height window; the first scaler makes 4336x2560: real rows)"),
    "R6": ("libJit_a7r5_R6.so", "465bfdfad6f6c35622451ea70161178bcd8e7a034b479453af73c97e93acacc4", "put back the sensor-side design ogh2560_a7r5_v1"),
    # B5/B6 (test0): fhband_a7r5_v1, the first diagnostic: the sensor's window registers at full height and the read-out length, every
    # other table and the picture-record pair stock (the first stage keeps its stock 2,692 rows and takes the first lines the sensor
    # sends): the framing moves up by ~9% if the sensor reads beyond its 16:9 band, and stays as stock if it does not.
    "B5": ("libJit_a7r5_B5.so", "2f4dd5a2297e36d6e809d8a5737717a8c0de7371fb195ced74b299a4c52aa452",
           "apply the diagnostic sensor step fhband_a7r5_v1 (the sensor window at full height, read-out length; everything else stock: test0)"),
    "B6": ("libJit_a7r5_B6.so", "4e6b9e96b67c9d0fd45745b11c49d4d322c023c809b03dd04af4ddec5a57db3c", "put back the diagnostic sensor step fhband_a7r5_v1"),
    # T5/T6 (test5): ogbb_a7r5_v1 = the full design's sensor side (window at full height, read-out, matrix cells, tables) with the two
    # picture records taking the stock-size 2,692-row stage from active row 496 (first scaler as stock): a normal 16:9 picture framed ~9%
    # lower if the sensor delivers the full height; a band at the bottom and probably a restart if the rows below the stock band do not arrive.
    "T5": ("libJit_a7r5_T5.so", "a728d3897b22afbac509050ce70f93d091b23cfa76b6b2b7157bf57ab09e009c",
           "apply the diagnostic sensor step ogbb_a7r5_v1 (full-height sensor window, the stock-size picture taken from the bottom of the frame: test5)"),
    "T6": ("libJit_a7r5_T6.so", "b9acb1b2804b4b1d74a2cfd1dee490b931bf1b8f5f60bd3e4e53210c74c2ed81", "put back the diagnostic sensor step ogbb_a7r5_v1"),
    "L16": ("libJit_a7r5_L16.so", "e22dfe6c2e4cddb019acde5b6d5af80b3c37878eed97392fce7c226167f84683", "apply the output size outsz2560_a7r5_v1 (one word: 3840x2160 -> 3840x2560)"),
    "L17": ("libJit_a7r5_L17.so", "0ba305d0fa4cc31ca27bb94482568ab94bf1c94e3098f38f7a9b605c45685558", "put back the output size outsz2560_a7r5_v1"),
    # The full-height fine window (apply/putback --full-window, 2026-12-08): vwin_a7r5_v2, 5 words of the sensor's register matrix in
    # cpapp-b.bin (column 11, read mode 0x45: fine vertical window on, start 73, size 1595, the window Sony's own placement rules give
    # for L5's band row 0 and 3188-row stage). On top of L5 or R5 only (13 guards); C17 before L6/R6. The level 16/17 code with these
    # words (modding/a7r5/gen_vwin_a7r5.py). RUN ON AN A7R V 4.00: with R5, the whole 3:2 sensor at 3840x2560, no band.
    "C16": ("libJit_a7r5_C16.so", "74b33bf605cf3520d6e488f3b8d07eb320684d26e1d5e3a968d303ff63b0b098", "apply vwin_a7r5_v2 on top of L5/R5: the full-height fine vertical window (column 11 start 73, size 1595; 5 words)"),
    "C17": ("libJit_a7r5_C17.so", "beb98619441547455f280a2897aa4d73702ee7bcebcf4fc1fea746a1a0e22d93", "put back vwin_a7r5_v2 (column 11 back to L5's)"),
    # The clip XML of an open-gate recording (apply/putback --xmlmeta, 2026-12-08): xmlmeta_a7r5_v1, libmpr.so (the MP engine, levels
    # 19/20): a 152-byte cave in .rela.dyn and two hooks, NrtMetaWrapper::Init (0x252e40: an open-gate recording, i.e. the wrapper says
    # 3840x2160 while L19's combo row says 2560, gets the live size and aspect marker 5) and the clip-XML aspect writer (0x247638: 5 -> "3:2").
    # Cxxxx M01.XML and the copy inside the MP4 then say <VideoLayout pixel="3840" numOfVerticalLine="2560" aspectRatio="3:2"/>; nothing
    # changes for any other size or without L19. A stock camera reads "3:2" as no aspect. Source: modding/a7r5/xmlmeta/ (emulated 24/24 on
    # libmpr.so's own code). The same header built with zig 0.17.1 ran on an A7R V 4.00 (2026-12-08, two sessions, stock playback after).
    "K19": ("libJit_a7r5_K19.so", "56f85b023baa598e59e82f4987e2953024c69e742a2253a7ab957d52c2da6e51",
            "apply xmlmeta_a7r5_v1: the clip XML of an open-gate recording says 3840 x 2560 and 3:2 (libmpr.so: 152-byte cave + 2 hooks; acts only while L19 is applied)"),
    "K20": ("libJit_a7r5_K20.so", "dceb181359f3d30841dda5811e734d4507b0d0969c09aa80334e64ac1f456305",
            "put back xmlmeta_a7r5_v1 (the two hooks first, then the cave)"),
    # The MP4 codec level of an open-gate recording (apply/putback --codeclevel, 2026-12-09): codeclevel_a7r5_v1, libmpr.so (the MP engine,
    # levels 19/20). CalcCodecLevel (0x2225b8) knows 1080 / 2160 / 4320 rows; 2560 got its fallback, hvcC 4.1 (avcC 4.0). One word in the
    # AVC branch (0x2225f4 b.eq -> b.hs) and a one-word hook on the HEVC default return (0x222830 -> a 24-byte cave in .rela.dyn: height
    # > 2160 and not 4320 -> the 2160 path) give a 3840x2560 clip the 2160 levels: hvcC 5.0/5.1/5.2 (the SPS's), avcC 5.1/5.2/6.0. Every
    # stock size keeps its level. Source: modding/a7r5/codeclevel/ (emulated 24/24 on libmpr.so's own code). Ran on an A7R V 4.00 (2026-12-09).
    "Q19": ("libJit_a7r5_Q19.so", "c4f22bd57e8c443cf5fbff11ecc9b2cb387a67040447f77232b02ce16dad237a",
            "apply codeclevel_a7r5_v1: the MP4 avcC / hvcC level of a 3840 x 2560 clip is the 4K one (libmpr.so: 24-byte cave + AVC word + HEVC hook)"),
    "Q20": ("libJit_a7r5_Q20.so", "acede564c7e81f685a980fd8fd831f12b96c1502472e04cfa16ad888067e2d77",
            "put back codeclevel_a7r5_v1 (the hook first, then the AVC word, then the cave)"),
    # L19: the encoder side with the MP4 header heights (ogfile2560_hs_s_a7r5_v2: tkhd, stsd and Sony's PROF say 3840x2560), 23.98p and 25p.
    # N19 = the same without the heights (apply --no-meta). M19 = the same with 29.97p as well (apply --rate30), in L19's place: L19's
    # sites are M19's with the same bytes, and N19's are L19's. M20 therefore puts back any of the three, and it is the put back the kit
    # runs (L20 would leave M19's 29.97p sites). L20 is kept as L19's own put back.
    "L19": ("libJit_a7r5_L19.so", "21fad849e49b5a88c90af8eeb29c9816689648e884a0be9762756cee8d98c3e8", "apply the encoder-side design ogfile2560_hs_s_a7r5_v2 (101 + 4 sites, and the MP4 headers say 3840x2560: 2 more; 23.98p and 25p)"),
    "L20": ("libJit_a7r5_L20.so", "dc3836390023105000802bad36300946b5854d67a59246e656481448cce02fd2", "put back the encoder-side design ogfile2560_hs_s_a7r5_v2 (or v1)"),
    "N19": ("libJit_a7r5_N19.so", "cc60a3882a200d230cd8c12059bbc060bbfe7db50c811a05f4bb2ed7da24ab19", "apply the encoder-side design ogfile2560_hs_s_a7r5_v1 (101 + 4 sites; the MP4 headers keep 3840x2160)"),
    "M19": ("libJit_a7r5_M19.so", "fa7a83764d9a365a3dd640b1464d93c29c3c59c0b5d107357981dbe186d210b0", "apply the encoder-side design ogfile2560_hs_s_a7r5_v3 (149 + 6 sites: 23.98p, 25p and 29.97p; the MP4 headers say 3840x2560)"),
    "M20": ("libJit_a7r5_M20.so", "9b1be3013edff69b337fb03091dad11a41d9a1cbd1f10ebce4c1a0b3ec1b537b", "put back the encoder side (ogfile2560_hs_s_a7r5_v3; it puts back v2's and v1's state as well)"),
    # I19/I20: XAVC S-I 4K at 3840x2560 (ogfilesi2560_a7r5_v1, the FX3 kit's I step on the A7R V's tables): the last encoder step of the apply.
    # J19 = the same with 29.97p as well (apply --rate30), in I19's place; J20 puts back either (I19's sites are J19's), and is the put back the kit runs.
    "I19": ("libJit_a7r5_I19.so", "54520a7e2364b7d4eff37577e9ab20933c95123778eb5809c295cce22fd965b9", "apply XAVC S-I 4K at 3840x2560: ogfilesi2560_a7r5_v1 (the S-I encoder request, 4 descriptors and their profiles: 16 + 1 sites)"),
    "I20": ("libJit_a7r5_I20.so", "81b841819db016662b6175ab15ac79736aa9a479c180aa0ca27a0845f57ee802", "put back XAVC S-I 4K: ogfilesi2560_a7r5_v1"),
    "J19": ("libJit_a7r5_J19.so", "e29f47e6c17811fa6f4f330a6425bb14d6505d06d9888aaadd64d60312da275e", "apply XAVC S-I 4K at 3840x2560 with 29.97p as well: ogfilesi2560_a7r5_v2 (6 descriptors and their profiles: 24 + 1 sites)"),
    "J20": ("libJit_a7r5_J20.so", "0d081f79bc19cc850f3ac45ed931f1cf7859896403f17a715bc1cdcca80bb679", "put back XAVC S-I 4K (ogfilesi2560_a7r5_v2; it puts back v1's state as well)"),
    # The rear-screen step (optional, on top of the open-gate state): the level 16/17 code with the screen words. Only for a 3:2 rear panel
    # (panel type 3, which both read-only libraries print): a7r5_apply.py does not send it to any other.
    "S16": ("libJit_a7r5_S16.so", "7feb50ce4d1eacad856b8e388106934a8bb00ff4105db09b942d76255f007656", "apply the screen words lcdfill_a7r5_v1 (the 3:2 rear screen filled with the whole picture, and the focus-frame rectangles: 7 words)"),
    "S17": ("libJit_a7r5_S17.so", "447c7cb9fc954a476be9549fe9dbfba79a095d4960116ef24ddd8e8b98bd1639", "put back the screen words lcdfill_a7r5_v1"),
    # Big 6 Home Screen (kit 0.3, 2026-12-06): the A7 IV kit's big6_v1 (confirmed in full on an A7 IV) ported as big6_a7r5_v1. Sony's HOME
    # custom-key function on the A7R V's movie custom keys: three key-type bytes of the custom-key table in appFw.so (column 16, item
    # 0x3efee78; 2 neighbour items and the group header are guards), so a movie key set to HOME opens Sony's Big 6 Home Screen. The A7R V's
    # Home opener is the A7 IV's code byte for byte. helper/readcheck.c levels 36 (check, read-only) / 37 (apply) / 38 (put back) built with
    # -DPB_H="expected_pb_big6_a7r5_v1.h"; each library prints the design's build id after its first lines (DESIGN_BUILD). Built and
    # emulated (30/30 on the A7R V's own firmware); NOT RUN ON AN A7R V. Main-processor memory only; independent of every other step.
    "G36": ("libJit_a7r5_G36.so", "fb48c6fc3db7ace972b2ee358c48e48e815aa61f778cc87e80e92ad02f76ae89",
            "check (read-only) the Big 6 Home Screen key big6_a7r5_v1: the 3 key-type bytes and their guards in appFw.so; nothing is written"),
    "G37": ("libJit_a7r5_G37.so", "147e44be0fe982f205d0c9f3468b53e93e054f3a89c28927dbfba8e41a94d4a8",
            "apply the Big 6 Home Screen key big6_a7r5_v1 (Sony's HOME function on the movie custom keys: 3 key-type bytes of appFw.so)"),
    "G38": ("libJit_a7r5_G38.so", "a2d9445b5e87e22b94111fbc779f3f02c9a2349b50feb738f8fe7cbdfd03d036",
            "put back the Big 6 Home Screen key big6_a7r5_v1 (HOME leaves the movie custom-key lists)"),
    # De-Squeeze Display (2026-12-08): the A7 IV kit's dsqmenu_v7 ported as dsqmenu_v7_a7r5_v3 (A) and dsqmenu_v7_a7r5_v3og (O, the same
    # menu with open-gate 3:2 preview rectangles). MENU > Setup > Display Option > De-Squeeze Display, nine ratios; the rear-screen
    # preview is unsqueezed (the recording is not changed). helper/readcheck.c levels 36/37/38 built with
    # -DPB_H="expected_pb_dsqmenu_v7_a7r5_v3[og].h" exactly as the Big 6: 52 appFw.so sites (2 guards, a 40-byte preview stub and its
    # branch, 34 row and custom-key sites, 12 label slots), 5 data words, 9 pointers to a 3856-byte block the library maps itself, 8
    # menu-tree links (source: modding/a7r5/dsqmenu/). RUN ON AN A7R V 4.00 (2026-12-09): A36 READY, A37, menu and preview, A36 APPLIED,
    # A38, A36 READY; O37/O38 inside apply/putback --full-window --dsq. Main-processor memory only.
    "A36": ("libJit_a7r5_A36.so", "15210c360f4af3b4e21283a93e1cbbf5094d1a2dfedeedd868cebd9acb51afaa",
            "check (read-only) De-Squeeze dsqmenu_v7_a7r5_v3: its sites, guards, pointers and menu-tree links in appFw.so; nothing is written"),
    "A37": ("libJit_a7r5_A37.so", "e2d5ff4d546ddc9856d262c0e8c2792c7c9265f3e70927ab672610cb36e1cf61",
            "apply De-Squeeze dsqmenu_v7_a7r5_v3 (the De-Squeeze Display menu, nine ratios, and its rear-screen preview)"),
    "A38": ("libJit_a7r5_A38.so", "041df8c8af82936c16f836f6a0eda83031eb7841b52a1451c5a3549f33189696",
            "put back De-Squeeze dsqmenu_v7_a7r5_v3"),
    "O36": ("libJit_a7r5_O36.so", "26f16842eb68d8b39adc8039d122c7eed14df78d0e0e43e637456c6f49e9c837",
            "check (read-only) De-Squeeze dsqmenu_v7_a7r5_v3og: its sites, guards, pointers and menu-tree links in appFw.so; nothing is written"),
    "O37": ("libJit_a7r5_O37.so", "0d8d747f251ca6dce6ffb0b3d40c54bbd3868ccdbdfb8d1ba406a2f058c1715b",
            "apply De-Squeeze dsqmenu_v7_a7r5_v3og (the same menu with the open-gate 3:2 preview rectangles)"),
    "O38": ("libJit_a7r5_O38.so", "0e3100a1196c967e4db83125bec3f95df1f8acc055a9876dc0043e409ee86179",
            "put back De-Squeeze dsqmenu_v7_a7r5_v3og"),
    # SA = Shutter Angle 3 (shutterangle3_a7r5_v1): OFFLINE-EMULATED ONLY — not yet tested on physical hardware.
    # Volatile RAM-only .bss state at 0x08e83800 + RX cave at 0x016b0020 in appFw.so (source: modding/a7r5/shutter3/build_shutter3_a7r5.py).
    "SA36": ("libJit_a7r5_SA36.so", "987d81aa4784f9213e6f00441e8171a37f331e204aa684f6fe96d8ee219c490e",
             "check (read-only) Shutter Angle shutterangle3_a7r5_v1: its sites and guards in appFw.so; nothing is written (OFFLINE-EMULATED ONLY)"),
    "SA37": ("libJit_a7r5_SA37.so", "525cfd7cf52798060e487a6a1495a493c015e4fe12705458e8baa726a026cac7",
             "apply Shutter Angle shutterangle3_a7r5_v1 in Movie/S&Q S/M/Flex (OFFLINE-EMULATED ONLY)"),
    "SA38": ("libJit_a7r5_SA38.so", "7f3c1e6ea89e4dbf36c1b182ccfbcc8b742f75bbab7771bcfdac041dc446e4bc",
             "put back Shutter Angle shutterangle3_a7r5_v1"),
    # Disjoint Part 3 RX cave at 0x016BC020..0x016C2020 + RW .bss at 0x08E83C00..0x08E83D00 (source: modding/a7r5/cineei/build_cineei_a7r5.py).
    "BK36": ("libJit_a7r5_BK36.so", "36b6d6e9d6819d60bb35910500b6544b2a09fdbc008abb1768f24b631873b075",
             "check (read-only) Cine EI Backup_write clamp bkclamp3_a7r5_v1: STUB+4 hook & cave; nothing is written (OFFLINE-EMULATED ONLY)"),
    "BK37": ("libJit_a7r5_BK37.so", "21d947c1496c4814f3862a7aa4c10cf12eac92a5da38849c616550fad265b02e",
             "apply Cine EI Backup_write clamp bkclamp3_a7r5_v1 before CB37/CE37 (chains at STUB+4 after CK37; OFFLINE-EMULATED ONLY)"),
    "BK38": ("libJit_a7r5_BK38.so", "36137fed1a8fc9f82adaad26a7e4fe27a6e2ee9afc455860c942a0653a0a3e92",
             "put back Cine EI Backup_write clamp bkclamp3_a7r5_v1 (after CE38/CB38)"),
    "CB36": ("libJit_a7r5_CB36.so", "d3c50ab700804c0fd864dffe360297b7b63bc8fe160c9387b9bd8add838a9d72",
             "check (read-only) Cine EI ISO unblock ceiiso_a7r5_v1: HAITA rule 0x053ca630 slot[1]; nothing is written (OFFLINE-EMULATED ONLY)"),
    "CB37": ("libJit_a7r5_CB37.so", "525a1ed001bc7dd99ca0ba9a3a8dbec159f7d9b389cebe1fa127d93bfa75e0fc",
             "apply Cine EI ISO unblock ceiiso_a7r5_v1 (clears HAITA rule 0x053ca630 slot[1]; OFFLINE-EMULATED ONLY)"),
    "CB38": ("libJit_a7r5_CB38.so", "e5045208e00c8a5b5c4608794b35759375f0cc23a9a4a20baee0563e21a2d62c",
             "put back Cine EI ISO unblock ceiiso_a7r5_v1"),
    "CE36": ("libJit_a7r5_CE36.so", "e5de11f29f058b49271f2cb6c4b5d9695efa9506692a933d5f61418df257c94a",
             "check (read-only) Cine EI + Base ISO cineei2_a7r5_v1: RX cave, hooks, col-16 menu/PRED bytes, counters & undo; nothing is written (OFFLINE-EMULATED ONLY)"),
    "CE37": ("libJit_a7r5_CE37.so", "a6fb076d2550fd51eab628c9aa6046154c0bb062d1f958351b6e3f66b94b7398",
             "apply Cine EI / Cine EI Quick / Base ISO (800 / 2500) cineei2_a7r5_v1 in appFw.so RAM (after BK37 & CB37; OFFLINE-EMULATED ONLY)"),
    "CE38": ("libJit_a7r5_CE38.so", "af67f143152128f4da9dc029c4eeb90cbc54e74309584cc253a3647afe47f9e8",
             "put back Cine EI + Base ISO cineei2_a7r5_v1 (clamps Log Shooting <= 1 & Base ISO -> 0 before restoring hooks/counters)"),
    # FX2-style AWB priority & third-party lens AF filter bypass (cpapp-b.bin volatile RAM only; OFFLINE-EMULATED ONLY).
    "AW16": ("libJit_a7r5_awb97a.so", "d4690e4ddbbff46f392e02a1a6514a6f6d977d143e40b0e083b874e5982377bc", "apply awbprio97_a7r5_v1 (FX2-style AWB priority erlla-97: -1/0/97, volatile CP RX only; OFFLINE-EMULATED ONLY)"),
    "AW17": ("libJit_a7r5_awb97p.so", "d3f7cfad4b3b3587beb352eac138bae6a09eea7d7879027e7586242e838f5410", "put back awbprio97_a7r5_v1 (restore stock AWB priority LDRB.W sites; OFFLINE-EMULATED ONLY)"),
    "AE16": ("libJit_a7r5_awb88a.so", "7b4c0c96202c41fac67bc5e62b0c76c8bf384482e54405fa73cf3185b58d6cde", "apply awbprio88_a7r5_v1 (FX2-style AWB priority fx2-stock-88: -1/0/88, exact FX2 1.01 BK4 factory; OFFLINE-EMULATED ONLY)"),
    "AE17": ("libJit_a7r5_awb88p.so", "5b6a6236a7bd920089f6a1828ddc3182e6b2d669d5e83f1409133c26487fc0e2", "put back awbprio88_a7r5_v1 (restore stock AWB priority LDRB.W sites; OFFLINE-EMULATED ONLY)"),
    "LC16": ("libJit_a7r5_lensca.so", "617a6ac4e853708803b5e7ab8906f847e3037522aaab0fce3bd43d74573e7df3", "apply lensaf_a7r5_v1 (third-party lens AF filter bypass, 4B volatile CP RAM; OFFLINE-EMULATED ONLY; no guarantee of faster AF/fps)"),
    "LC17": ("libJit_a7r5_lenscp.so", "f0fe61790d9449ba9e659ae6f7ef81a9f1fd3337de9b326996d93cbc1a3c650a", "put back lensaf_a7r5_v1 (restore stock cp_Mount_IsModelIdFiltered; OFFLINE-EMULATED ONLY)"),
    "LK16": ("libJit_a7r5_lutck_apply.so", "ea0fb85e17f8aaf5bf8ab3d00a40f9b40638e49bf090a39d9869dd686814ade3", "apply lutck_a7r5_v1 (Display LUT Switch 0x59c + Select LUT 0x1f5; Still=0; OFFLINE-EMULATED ONLY)"),
    "LK17": ("libJit_a7r5_lutck_putback.so", "c982d11a4b637e964c70cf21f2df4ac7a4d72116eed695ffe5425934dea77c0f", "put back lutck_a7r5_v1 (restore stock Custom Key LUT flags; OFFLINE-EMULATED ONLY)"),
    "HL16": ("libJit_a7r5_histlvl_apply.so", "2f63e3d0c2941ea86ab26610fdd446734cef1ebeef5204d9d9aedc4332271b3a", "apply histlvl_a7r5_v1 (electronic level on EVF/LCD Histogram DISP; 2 .rodata bytes; OFFLINE-EMULATED ONLY)"),
    "HL17": ("libJit_a7r5_histlvl_putback.so", "f328a071137877e1bba08f3b9820b63f461a773c1ba94ece75b8d77212e5a5eb", "put back histlvl_a7r5_v1 (restore stock Histogram DISP visibility; OFFLINE-EMULATED ONLY)"),
    "DC16": ("libJit_a7r5_lcddcal_apply.so", "432996b8e87e59092301495f83b5cff2f6b657b2b1f7b56d2b72ac8666826fde", "apply lcddcal_a7r5_v1 (LCD-only r4==0 warm-d65 VPH P1 cal, 132 B stub @ 0x00bef168..0x00bef1f0, +4 B spare, EVF stock; OFFLINE-EMULATED ONLY)"),
    "DC17": ("libJit_a7r5_lcddcal_putback.so", "2b3c94cdbac83f830ee6cafc70b28794e497b98381d6fc3e1a66461f797240d0", "put back lcddcal_a7r5_v1 (restore stock VPH P1 hooks and cave; OFFLINE-EMULATED ONLY)"),
    "VN16": ("libJit_a7r5_vnroff_apply.so", "ddc060295519f6b7ac90068e9ec4e076554774b8a0f741d5de14b46db3abe9b8", "apply vnroff_a7r5_v1 (Video NR Off Temporal+Spatial Gen-2, 3x1 B in cpapp-b.bin; OFFLINE-EMULATED ONLY)"),
    "VN17": ("libJit_a7r5_vnroff_putback.so", "1758fce8f3672a6618a09062b4b0ccb0c1defa2d74d00f8b0074049a562fe7c6", "put back vnroff_a7r5_v1 (restore stock CamNrv/CAMNRS/IsCamNrsDisabled; OFFLINE-EMULATED ONLY)"),
    # Wave 28B: og-remaintime-300m (og_rt300_a7r5_v1; libmpr.so, DT_NEEDED=[], 100 B cave @ 0x2e82a4 + 1 bl hook @ 0x12ba84).
    # STRICTLY for hbr_a7r5_v1 300M subset (11/16 23.98p/25p 300.0M keys); no 300M Open Gate design exists for ILCE-7RM5 4.00; never pair w/ --rate100. OFFLINE-EMULATED ONLY.
    "RT16": ("libJit_a7r5_rt300_apply.so", "986e82a460f37eeef15485f0c7f1b5059748766f8e5719efcd86ade0800e28b1", "apply og_rt300_a7r5_v1 (MovieRemain::CalcRecordableTime 300M fix; STRICTLY hbr_a7r5_v1 300M subset, never pair w/ --rate100; OFFLINE-EMULATED ONLY)"),
    "RT17": ("libJit_a7r5_rt300_putback.so", "3eb3a212503574a07b538bde409ab1a1246ce915da7df957fb0e8dfdf6713887", "put back og_rt300_a7r5_v1 (restore stock CalcRecordableTime call in libmpr.so; OFFLINE-EMULATED ONLY)"),
    # HEVC 25p (2026-12-09): the FX2 kit's s4khevc ported as hevc25p_a7r5_v1. XAVC S 4K 4:2:2 10-bit records HEVC (VideoParamComb 7, the
    # XAVC HS 4K 4:2:2 stream) instead of AVC (VPC 2): for PAL, where Sony offers XAVC HS 4K at 50p only, this gives HEVC at 25p (and with
    # the open gate 3840x2560 HEVC 25p: descriptor 428 is one of L19's). Two code words of appFw.so (mov w0,#2 -> #7: the record path
    # 0x358a880 and the status path 0x3584d50), 9 guards. helper/readcheck.c levels 36/37/38 with -DPB_H="expected_pb_hevc25p_a7r5_v1.h"
    # exactly as the Big 6 (source: modding/a7r5/hevc25p/). Emulated (emu_hevc25p_a7r5.py, 23/23); ran on an A7R V 4.00 set to PAL (2026-12-09). Main-processor
    # memory only; independent of every other step.
    "H36": ("libJit_a7r5_H36.so", "b7f66610055b28d5b9e915e3c5a86de3870a48179740f21f908f15e75ee3a08b",
            "check (read-only) the HEVC 25p step hevc25p_a7r5_v1: its 2 code words and 9 guards in appFw.so; nothing is written"),
    "H37": ("libJit_a7r5_H37.so", "a5b620f3b64a066a069ce804b4659b5a5e273fa60bfa876791658bab6b8445d5",
            "apply the HEVC 25p step hevc25p_a7r5_v1 (XAVC S 4K 4:2:2 10-bit records HEVC: 2 code words of appFw.so)"),
    "H38": ("libJit_a7r5_H38.so", "4c1557de93497ce5aaaaed7529b19209b4dbc5f34d2fef051935c4f183b4f669",
            "put back the HEVC 25p step hevc25p_a7r5_v1 (XAVC S 4K records AVC again)"),
    # The 4K 59.94p / 50p open gate (og60, 2026-12-16; apply/putback --og60, or og60 / og60-putback on top of an applied open gate).
    # m5/m6: og60_a7r5_v6, levels 5/6 with MULTI_REC (one mode): mode 0x820 (4K 59.94p / 50p) moved from its 2x2 16:9 band (column 10) to
    # column 6 (sensor mode 0x47, the 3x3 movie read of FF HD) opened to the full sensor height by the sensor's fine vertical window (six
    # register-matrix words), 3168x2112; index 21's table rows as 0xb20's at the full height, its two sensor-class rows set to the 3x3 class,
    # its 60 Hz timing row 513 1/3 x 2340 (FF HD's frame time with more rows: the full-height picture records need 2,302); picture records
    # 2/3 (the 4K pipe's left / right halves) made for 3168x2112 -> 3840x2560 (1.21x up, both axes) with every stage size as stock records
    # have them; 0x820's two phase-detect (ZPD) records for the 3x3 read; and the stored record of 0x820 from the camera's own calculator
    # (60 Hz and 50 Hz). 21 table spans + 1 stored record; no byte shared with R5/L5/C16 (it changes neither 0x880 nor 0x8c0). Records 2/3
    # are also the picture records of modes 0x2c2 / 0x282: do not use those while m5 is applied. o19/o20: ogfile2560_60p_a7r5_v1, levels
    # 19/20: the 26 XAVC HS 4K / XAVC S 4K descriptors at 59.94p and 50p and their profiles, height 2160 -> 2560 (AL's build_ogfile at rate
    # codes 0 and 1); it needs an encoder step's per-format bytes (N19 / L19 / M19), which its header lists as guards: o19 refuses unless
    # one is applied, and o20 runs before M20 in a put back. Source: modding/a7r5/og60/gen_og60_a7r5.py (headers from the designs).
    # RAN ON AN A7R V (2026-12-16 / 17, NTSC 59.94p, with h19): 3840x2560 XAVC HS 4K 4:2:2 10-bit 200M, a 6 min 20 s take, no restart.
    "m5": ("libJit_a7r5_m5.so", "459eb1b80effb5ca42d42ddfa622bb0c87c45fc6088a11d0ea35dd8788c6c767",
           "apply the 59.94p / 50p sensor step og60_a7r5_v6 (mode 0x820 on the 3x3 full-height read, 3168x2112 -> 3840x2560: 21 table spans and the stored record of 0x820)"),
    "m6": ("libJit_a7r5_m6.so", "6debd7ed5d128c4680addc2d5fd254b7b88d381cc408d98e9d3e2285ce212053", "put back the 59.94p / 50p sensor step og60_a7r5_v6"),
    "o19": ("libJit_a7r5_o19.so", "a2d0f2db05ffb807262a40244d2aac776134fcc64a4d13f42fbab0c6c3b07918",
            "apply the 59.94p / 50p file step ogfile2560_60p_a7r5_v1 (26 XAVC HS 4K / XAVC S 4K descriptors and their profiles: 90 sites; "
            "needs an encoder step: L19, N19 or M19)"),
    "o20": ("libJit_a7r5_o20.so", "5e7843ce57ee8b2b60f3f2adf22224388ee0912294212dbde9c0ac3e86ce8775", "put back the 59.94p / 50p file step ogfile2560_60p_a7r5_v1"),
    # The encoder memory of XAVC HS 4K 4:2:2 10-bit at 59.94p / 50p (--hs422): at 3840x2560 the stream needs 59.0 MB of one block (LD), the
    # block is 50.8 MB, the encoder refuses the channel and the main processor restarts on REC. h19/h20 = encmem_a7r5_v1, levels 19/20: one
    # word of av-cam.bin, unit-type row 3's LD block id 0x474 -> 0x486 (100.8 MB; no long-GOP 3840x2560 format uses it otherwise). On top
    # of an encoder step (L19 / N19 / M19: guards); after o19, put back before o20 and M20 (they list the row). hs422 / hs422-putback or
    # apply/putback --og60 --hs422. Source: gen_og60_a7r5.py. RAN ON AN A7R V (2026-12-16 / 17, with m5 / o19): see above.
    "h19": ("libJit_a7r5_h19.so", "561a44798f93fad5a97ededfa11235113066a484872b38ccab51b667e3490248",
            "apply encmem_a7r5_v1: the larger encoder block for XAVC HS 4K 4:2:2 10-bit at 59.94p / 50p (one word of av-cam.bin; needs an "
            "encoder step: L19, N19 or M19)"),
    "h20": ("libJit_a7r5_h20.so", "d93953b90e17abe57292cd0f130990fdf010b46e91fc57fdf367e97f9c8201fd", "put back encmem_a7r5_v1 (the encoder step's own block)"),
}
# The build id each level 36/37/38 library prints after its first lines. A library that ran and printed another id, or none, is not the one
# this kit pins: its result counts as not done (ct6_level1_run.DESIGN_BUILD has the same id under the design's name).
DESIGN_BUILD = {"G36": "85df5c95d7bd6633f4fa3a799930af76", "G37": "85df5c95d7bd6633f4fa3a799930af76", "G38": "85df5c95d7bd6633f4fa3a799930af76"}
DESIGN_BUILD.update({"A%d" % n: "07f637c2699cae139986aab817b05265" for n in (36, 37, 38)})    # dsqmenu_v7_a7r5_v3
DESIGN_BUILD.update({"O%d" % n: "136a316df8588a1ae3a1d97bd1019c4d" for n in (36, 37, 38)})    # dsqmenu_v7_a7r5_v3og
DESIGN_BUILD.update({"SA%d" % n: "ac4bc091cad1f1c035b8bd03d34a1a58" for n in (36, 37, 38)})   # shutterangle3_a7r5_v1
DESIGN_BUILD.update({"CE%d" % n: "50ef69ea3b78f234a4caa0c85a902f06" for n in (36, 37, 38)})   # cineei2_a7r5_v1
DESIGN_BUILD.update({"CB%d" % n: "b20e710ed963c7391ab9b9c9e3c4f3bb" for n in (36, 37, 38)})   # ceiiso_a7r5_v1
DESIGN_BUILD.update({"BK%d" % n: "ee15934e141dfae8e2ddae8e006c41bc" for n in (36, 37, 38)})   # bkclamp3_a7r5_v1
DESIGN_BUILD.update({"H%d" % n: "842d01d82b75fbf7c32b05064243a668" for n in (36, 37, 38)})    # hevc25p_a7r5_v1
DESIGN_NAME = {"G": "big6_a7r5_v1", "A": "dsqmenu_v7_a7r5_v3", "O": "dsqmenu_v7_a7r5_v3og", "SA": "shutterangle3_a7r5_v1",
               "CE": "cineei2_a7r5_v1", "CB": "ceiiso_a7r5_v1", "BK": "bkclamp3_a7r5_v1", "H": "hevc25p_a7r5_v1"}    # the level 36/37/38 designs (by step letter)
READ_ONLY_STEPS = ("G36", "A36", "O36", "SA36", "CE36", "CB36", "BK36", "H36")  # in WRITE_STEPS for the pins and the session flow, but they write nothing
PINS.update({k: v[:2] for k, v in WRITE_STEPS.items()})
# G (Big 6) runs as 1236/1237/1238, A and O (De-Squeeze) as 2936-2938 and 3136-3138, H (HEVC 25p) as 3236-3238: the A7 IV runner has level-specific code for 36-38,
# this runner reads the result itself
def _step_split(k):
    for i, ch in enumerate(k):
        if ch.isdigit():
            return k[:i], k[i:]
    raise ValueError(k)


# Disjoint level bases: keep Part 1 (SA), Cine EI (CE/CB/BK), Wave 24B (AW/AE/LC/LK/HL/DC/VN), and PR #9/#10 (H/K/Q/o/m/h) all disjoint.
PREFIX_BASES = {"L": 200, "S": 300, "N": 500, "M": 600, "I": 700, "R": 800, "J": 900, "B": 1000, "T": 1100,
                "G": 1200, "A": 2900, "C": 3000, "O": 3100, "H": 3200, "K": 3300, "Q": 3400, "o": 4200,
                "SA": 5100, "CE": 5400, "CB": 5500, "BK": 5600, "m": 5700, "h": 5800,
                "AW": 7100, "AE": 7200, "LC": 7300, "LK": 7400, "HL": 7500, "DC": 7600, "VN": 7900, "RT": 8500}
STEP_LEVEL_NUM = {"RT16": "8516", "RT17": "8517"}
LEVELS.update({k: PREFIX_BASES[_step_split(k)[0]] + int(_step_split(k)[1]) for k in WRITE_STEPS})
WHICH = "check"
DESIGN_MODES = ("0x880", "0x8c0")
TABLE_SITES = ("crop", "window", "pdaf", "lc", "readout", "geometry", "matrix_flags", "matrix_start", "matrix_half")
RECORD_SITES = ("record_left", "record_right")
PANEL_NAMES = {1: "16:9", 2: "4:3", 3: "3:2"}


def write_result(data):
    """The facts of a write step's result (the A7 IV helper's report format)."""
    text = data.decode("utf8", "replace")
    lines = text.split("\n")
    pick = lambda start: next((ln for ln in lines if ln.startswith(start)), None)
    outcome = ("UNDO INCOMPLETE" if pick("!! UNDO INCOMPLETE") or pick("UNDO INCOMPLETE") else "DONE" if pick("DONE: ") else "NOTHING TO DO" if pick("NOTHING TO DO") else
               "NOT DONE (everything put back)" if pick("NOT DONE: ") else "NOTHING WRITTEN" if any("nothing is written" in ln for ln in lines) else "UNKNOWN")
    problems = [ln for ln in lines if ln.startswith("!!")]
    variant = pick("the stored records are the ")
    verdict = pick("== level 36 verdict: ")
    if WHICH in READ_ONLY_STEPS:                    # level 36: its verdict line is the outcome (READY: stock; APPLIED: the design's bytes)
        outcome = verdict.split(": ")[1] if verdict else "UNKNOWN"
    want_build = DESIGN_BUILD.get(WHICH)
    _, lvl_num = _step_split(WHICH) if WHICH in WRITE_STEPS else ("", "")
    if want_build:                                   # a level 36/37/38 library prints its design's build id after its first lines
        got = next((ln[6:] for ln in lines if ln.startswith("build ") and len(ln) == 38), None)
        if got != want_build:
            problems.append("!! the library reports build %s, not %s: it is not the library this kit pins" % (got or "(none)", want_build))
            outcome = "NOT DONE (not this kit's library)"
    good = ("READY", "APPLIED") if WHICH in READ_ONLY_STEPS else ("DONE", "NOTHING TO DO")
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "header_ok": lines[0].startswith("readcheck 1 level %s" % STEP_LEVEL_NUM.get(WHICH, lvl_num)),
            "euid": "see the result", "sections": [ln for ln in lines if ln.startswith("== ")], "problems": len(problems),
            "complete": any(ln.startswith("== done") for ln in lines[-3:]),
            "s3": {"step": WHICH, "what": WRITE_STEPS[WHICH][2], "outcome": outcome, "ok": outcome in good,
                   "outcome_line": verdict or pick("DONE: ") or pick("NOTHING TO DO") or pick("NOT DONE: ") or pick("!! UNDO INCOMPLETE") or pick("UNDO INCOMPLETE"),
                   "timing_variant": variant, "problem_lines": problems}}


def reference():
    return json.loads((S3 / "a7r5_reference.json").read_text(encoding="utf8"))


def expected():
    return json.loads((S3 / "a7r5_expected.json").read_text(encoding="utf8"))


# ------------------------------------------------------------ reading a result

LOG_BLOCK = re.compile(rb"^== (klog|camlog_last|camlog_first) at (0x[0-9a-f]+) raw (\d+) bytes follow\n", re.M)
LOG_WORDS = ("CamCore", "AIF", "S-Ele", "memsize", "force exception", "Lost CAMOUT", "Refresh ng")


def split_logs(data):
    """The dump's raw log blocks (the kernel log, the camera core's two log areas), cut out of the result by their byte counts; what is
    left is the text the rest of the reader parses, with one line in place of each block."""
    logs, out, pos = {}, [], 0
    while True:
        m = LOG_BLOCK.search(data, pos)
        if not m:
            break
        name, n = m.group(1).decode(), int(m.group(3))
        logs[name] = data[m.end():m.end() + n]
        out.append(data[pos:m.end()] + b"(%d raw bytes, saved as %s.bin)" % (len(logs[name]), name.encode()))
        pos = m.end() + n
    out.append(data[pos:])
    return logs, b"".join(out)


def log_lines(logs, limit=40):
    """The log lines that say why the camera core refreshed or restarted (CamCore, AIF, S-Ele, memsize ...): camera core first, then the
    kernel log; each line once, non-printing bytes dropped."""
    out = []
    for name in ("camlog_first", "camlog_last", "klog"):
        blob = logs.get(name, b"")
        for raw in re.split(rb"[\r\n\x00]+", blob):
            ln = "".join(ch for ch in raw.decode("utf8", "replace") if " " <= ch <= "~").strip()
            if ln and any(w in ln for w in LOG_WORDS):
                ln = "%s: %s" % (name, ln[:200])
                if ln not in out:
                    out.append(ln)
                if len(out) >= limit:
                    return out
    return out


# Restart detection (the A1 kit's, 2026-11-29: on the A1 the bottom-band test applied, the camera restarted by itself 27 s after leaving
# USB and the tester did not notice). On that body every power-on restores a warm-boot snapshot ("WARMBOOT" in the kernel log), coprocessor
# memory included, so ANY restart put the camera back to stock, and a dump taken after one showed the stock state, not the patched one. The
# A7R V's command line has the same warm-boot settings (kemco.txt: warm.mode=2, wbimem); NOT OBSERVED ON AN A7R V. What tells a restart
# apart (observed on the A1):
#   kernel log   a cold boot starts it anew ("klog: initialize logging buffer"); a restart keeps it ("klog: keep logging buffer"), with the
#                reason before it ("REMOTE Exception detected": the coprocessor raised an exception)
#   coprocessor  its print log page 0xe0000 says "Initialize kprint log" after a cold boot and "Detect & keep kprint log" after an
#                exception, with the register dump, the task and the cause (both texts are in the A7R V's image: 0x5dc4e7, 0x5dc510)
# The pc named here is this body's own: the store through address 0 in its S-Ele Refresh function (0x4a2238; text 0x4a235c), read from
# the 4.00 image (evidence/a7r5/dmm/dump_addresses_a7r5.json); the A1's was 0x42b1ba.
CRASH_SITES = {0x4A22BE: "the firmware's own 'S-Ele Refresh ng force exception' (function 0x4a2238): the image stage waited for a frame's "
                         "rows that never came, 11 times (counter 0x192a448); the A1's and A1 II's full-height runs ended the same way"}
KLOG_RUN = re.compile(rb"[\x20-\x7e\t]{4,}")
KLOG_TIME = re.compile(r"^\[\s*(\d+\.\d+)\]\s?(.*)$")
CRASH_WORDS = ("REMOTE Exception", "Kernel panic", "Internal error", "Oops", "watchdog", "Exception detected")


def text_runs(blob):
    return [m.group().decode("ascii").strip() for m in KLOG_RUN.finditer(blob)]


def restart_evidence(logs, pages):
    """Did the camera restart since its last cold boot? From the kernel log (dump only) and the coprocessor's print log pages.
    state: "restarted", "no restart" or "not known" (no kernel log: the read-only check does not copy it)."""
    out = {"state": "not known", "boots_in_kernel_log": 0, "restarts": 0, "events": [], "crash_lines": [], "coprocessor": None,
           "kernel_log_read": bool(logs.get("klog"))}
    klog = logs.get("klog")
    if klog:
        runs = text_runs(klog)
        for i, ln in enumerate(runs):
            m = KLOG_TIME.match(ln)
            t, msg = (float(m.group(1)), m.group(2)) if m else (None, ln)
            if msg.strip() == "WARMBOOT":
                kept = any("keep logging buffer" in x for x in runs[i + 1:i + 3])
                out["boots_in_kernel_log"] += 1
                out["restarts"] += kept
                out["events"].append("[%s] boot, %s" % ("%.1f" % t if t is not None else "?", "the log KEPT: a restart" if kept else "the log started anew: a cold boot"))
            elif any(w in msg for w in CRASH_WORDS):
                out["crash_lines"].append(ln[:160])
                out["events"].append("[%s] %s" % ("%.1f" % t if t is not None else "?", msg[:140]))
    kp = b"".join(blob for _, (name, blob) in sorted(pages.items()) if name == "kprint")
    if kp:
        runs = text_runs(kp)
        cp = {"kept_after_exception": any("Detect & keep kprint log" in x for x in runs), "records": []}
        for i, ln in enumerate(runs):
            if ln.startswith("[register dump]"):
                body = " ".join(runs[i + 1:i + 40])
                rec = {k: (re.search(p, body).group(1) if re.search(p, body) else None) for k, p in
                       (("pc", r"pc: (0x[0-9a-f]+)"), ("lr", r"lr: (0x[0-9a-f]+)"), ("task", r"Running Task: (\S+)"), ("cause", r"cause: ([^\[]+?)(?: translation| permission| alignment| \[|$| Detect)"),
                        ("dfar", r"DFAR: (0x[0-9a-f]+)"), ("r4", r"r4: (0x[0-9a-f]+)"))}
                if rec["pc"]:
                    rec["meaning"] = CRASH_SITES.get(int(rec["pc"], 16), "not a site this kit knows")
                cp["records"].append(rec)
        out["coprocessor"] = cp
    cp = out["coprocessor"] or {}
    if out["restarts"] or cp.get("kept_after_exception"):
        out["state"] = "restarted"
    elif out["boots_in_kernel_log"] and not out["crash_lines"] and not cp.get("records"):
        out["state"] = "no restart"
    return out


def restart_lines(r):
    """The report's lines about a restart, printed first: a dump after a restart shows the camera's stock state."""
    if r["state"] == "not known":
        if r.get("kernel_log_read"):                 # the log's form was seen on the A1 only: say so, do not guess
            return ["restart since the last cold boot: not known (the kernel log was copied, but it has no boot line in the form this kit knows",
                    "  from the A1; no coprocessor exception record either: please send this folder, klog.bin tells)"]
        return ["restart since the last cold boot: not known (only dump_info copies the logs that tell)"]
    if r["state"] == "no restart":
        return ["restart since the last cold boot: none (the kernel log has one boot, started anew; no coprocessor exception record)"]
    lines = ["!! THE CAMERA RESTARTED BY ITSELF since its last cold boot (%d restart(s) in the kernel log). A restart returns the camera to stock:" % max(1, r["restarts"]),
             "!!   this dump shows the state AFTER the restart, not the patched state. A restart can be quick (about 3 seconds on the A1) and easy to miss."]
    lines += ["  kernel log: " + e for e in r["events"]]
    for rec in (r["coprocessor"] or {}).get("records", []):
        lines.append("  coprocessor exception: task %s, %s, pc %s (lr %s, fault address %s)" % (rec["task"], (rec["cause"] or "?").strip(), rec["pc"], rec["lr"], rec["dfar"]))
        if rec.get("meaning"):
            lines.append("    pc %s = %s" % (rec["pc"], rec["meaning"]))
    if not r["crash_lines"] and not (r["coprocessor"] or {}).get("records"):
        lines.append("  no reason in the logs: the camera may also have been switched off and on")
    return lines


def sensor_state(sites, records):
    """Which sensor step the hard sensor sites show: from the nine table/matrix sites and the two picture records."""
    st = {s["name"]: s["state"] for s in sites}
    tab = [st.get(n, "") for n in TABLE_SITES]
    rec = [st.get(n, "") for n in RECORD_SITES]
    band = {"readout", "matrix_flags", "matrix_start", "matrix_half"}
    if all(x == "STOCK" for x in tab + rec):
        return "stock"
    if all(x == "TARGET" for x in tab + rec):
        return "open gate (L5)"
    if all(st.get(n) == ("TARGET" if n in band else "STOCK") for n in TABLE_SITES) and all(x == "STOCK" for x in rec):
        return "test0 (B5: the sensor window only)"
    if all(x == "TARGET" for x in tab) and records and len(set(records.values())) == 1:
        return {"ogh2560_a7r5_v1": "open gate, real rows (R5)", "ogbb_a7r5_v1": "test5 (T5: the bottom band)"}.get(next(iter(records.values())), "other")
    return "other (a mix of stock and changed sites)"


def check_result(data):
    """The facts of a result file. Keys the A7 IV runner prints, plus this helper's own under "s3"."""
    if WHICH in WRITE_STEPS:
        return write_result(data)
    raw_bytes = data
    logs, data = split_logs(data)
    text = data.decode("utf8", "replace")
    lines = text.split("\n")
    head = lines[0] if lines else ""
    count = lambda pat: sum(1 for ln in lines if re.search(pat, ln))
    verdict = next((ln for ln in lines if ln.startswith("VERDICT ")), "no verdict line")
    pages = {}
    for ln in lines:
        if ln.startswith("cppage "):
            _, name, addr, hx = ln.split(" ", 3)
            pages[int(addr, 16)] = (name, bytes.fromhex(hx.strip()))
    sites, other = [], {}
    for ln in lines:
        m = re.match(r"site (\S+) (0x[0-9a-f]+) len (\d+)(?: bytes (?:differing from stock )?(\S+))?  (STOCK|TARGET|OTHER.*|NOT READ)$", ln)
        if m:
            sites.append({"name": m.group(1), "address": m.group(2), "length": int(m.group(3)), "shown": m.group(4), "state": m.group(5)})
        m = re.match(r"other (\S+) ([0-9a-f]+)$", ln)
        if m:
            other[m.group(1)] = bytes.fromhex(m.group(2))
    s3 = {"header": head, "verdict": verdict, "ready": verdict.startswith("VERDICT READY"),
          "identity_same": count(r"SAME as the 4\.00 update$"), "identity_differs": count(r"DIFFERS from the 4\.00 update$"),
          "coprocessor_sites": sites, "libmpr_sites": [ln for ln in lines if ln.startswith("lm ")],
          "avcam_stock": count(r"^av .*  STOCK$"), "avcam_target": count(r"^av .*  TARGET$"), "avcam_other": count(r"^av .*  OTHER$"),
          "avcam_guards": [ln for ln in lines if ln.startswith("guard ")], "problem_lines": [ln for ln in lines if ln.startswith("!!")],
          "pages": len(pages)}
    s3["stored_records"] = stored_record_states(sites, other)
    # a picture record that is neither stock nor the default design's: which of the kit's other sensor designs it is (by its SHA-256)
    known = reference().get("picture_records", {})
    s3["picture_records"] = {n: known.get(n, {}).get(hashlib.sha256(other[n]).hexdigest(), "not a design of this kit") for n in RECORD_SITES if n in other}
    s3["sensor_state"] = sensor_state(sites, s3["picture_records"]) if sites else None
    pm = re.search(r"^panel rear (\d+) viewfinder (\d+)$", text, re.M)
    s3["panel"] = {"rear": int(pm.group(1)), "evf": int(pm.group(2))} if pm else None
    cmd = re.search(r"== file /proc/cmdline\n(.*?)\n== end", text, re.S)
    ver = re.search(r"== file /proc/version\n(.*?)\n== end", text, re.S)
    s3["kernel_command_line"], s3["kernel_version"] = (cmd.group(1).strip() if cmd else None), (ver.group(1).strip() if ver else None)
    if pages:
        s3["decoded"] = decode_pages(pages)
    s3["logs"] = {k: len(v) for k, v in logs.items()}
    s3["log_headers"] = [ln for ln in lines if ln.startswith("camlog ")]
    s3["log_lines"] = log_lines(logs)
    s3["restart"] = restart_evidence(logs, pages)
    return {"bytes": len(raw_bytes), "sha256": hashlib.sha256(raw_bytes).hexdigest(), "header_ok": head.startswith("a7r5read ") and "ILCE-7RM5 4.00" in head,
            "euid": "not read", "sections": [ln for ln in lines if ln.startswith("== ")], "problems": len(s3["problem_lines"]), "complete": "== done" in lines[-3:],
            "s3": s3, "_pages": pages, "_logs": logs}


RECORD_DESIGNS = (("applied", "stored_records_design"), ("test5", "stored_records_design_test5"), ("test0", "stored_records_design_test0"))


def record_state(mode, rec):
    """What one stored record holds at the designs' offsets: stock, applied (L5 and R5 write the same stored-record bytes), test5 (T5) or
    test0 (B5), and in which timing variant (NTSC 60 Hz / PAL 50 Hz)."""
    ref = reference()
    every = sorted({int(x, 16) for _, key in RECORD_DESIGNS for x in ref[key][mode]["offsets_that_differ"]})
    got = bytes(rec[k] for k in every)
    for label, key in RECORD_DESIGNS:
        sr = ref[key][mode]
        for v in ("ntsc", "pal"):
            for what, k2 in (("stock", "stock"), (label, "design")):
                if got == bytes(bytes.fromhex(sr[v][k2])[k] for k in every):
                    return f"{what} ({v.upper()})"
    return "other"


def stored_record_states(sites, other):
    out = {}
    for s in sites:
        if not s["name"].startswith("stored_record_"):
            continue
        mode = s["name"][len("stored_record_"):]
        if s["state"] in ("STOCK", "TARGET"):
            out[mode] = "stock (NTSC)" if s["state"] == "STOCK" else "applied (NTSC)"
        elif s["name"] in other:
            out[mode] = record_state(mode, other[s["name"]])
        else:
            out[mode] = "not read"
    return out


def decode_pages(pages):
    """What the dump's coprocessor pages say, set against the firmware file's tables."""
    ref, out = reference(), {}

    def mem(addr, n):
        b = bytearray()
        while n:
            page = pages.get(addr & ~0xFFF)
            if page is None:
                return None
            take = min(n, 4096 - (addr & 0xFFF))
            b += page[1][addr & 0xFFF:(addr & 0xFFF) + take]
            addr, n = addr + take, n - take
        return bytes(b)

    # the sensor register shadow against each column of the register matrix (20 columns; the open gate changes three cells of column 11,
    # the column of the two FF 4K modes, in place: flags 4 -> 0, start block 5 -> 0, half height 28 -> 0)
    rows = [(a, bytes.fromhex(h)) for a, h in ref["matrix"]]
    ncol, og_col = ref["matrix_columns"], ref["open_gate_column"]
    shadow = [(a, mem(a, 1)) for a, _ in rows]
    if all(v is not None for _, v in shadow):
        score = [sum(1 for (a, cols), (_, v) in zip(rows, shadow) if cols[k] == v[0]) for k in range(ncol)]
        best = max(range(ncol), key=lambda k: score[k])
        users = [ref["mode_ids"][i] for i, col in enumerate(ref["column_map"]) if col == best]
        out["sensor_registers"] = {"rows": len(rows), "rows_equal_per_column": score, "closest_column": best, "modes_using_it": users,
                                   "columns_with_the_same_score": [k for k in range(ncol) if score[k] == score[best]],
                                   "rows_differing_from_it": [[i, hex(a), cols[best], v[0]] for i, ((a, cols), (_, v)) in enumerate(zip(rows, shadow)) if cols[best] != v[0]][:64]}
        cells = {}
        for name, cdef in ref["window_cells"].items():
            cells[name] = {"shadow": shadow[cdef["row"]][1][0], "stock": cdef["stock"], "open_gate": cdef["open_gate"]}
        out["sensor_window_registers_now"] = cells
    m0 = int(ref["matrix_address"], 16)
    got = mem(m0, ref["matrix_row_bytes"] * len(rows)) if (m0 & ~0xFFF) in pages else None
    if got is not None:
        want = b"".join(struct.pack("<I", a) + cols for a, cols in rows)
        out["matrix_equals_file"] = got == want
        col = {name: got[ref["matrix_row_bytes"] * cdef["row"] + 4 + og_col] for name, cdef in ref["window_cells"].items()}
        state = "stock" if all(col[n] == cdef["stock"] for n, cdef in ref["window_cells"].items()) else \
            "open gate" if all(col[n] == cdef["open_gate"] for n, cdef in ref["window_cells"].items()) else "other"
        out["matrix_window_cells"] = dict(col, state=state, column=og_col)
    # the stored drive-parameter records against the emulated ones, and the window the two design modes' records program
    r0, size = int(ref["records_address"], 16), ref["record_size"]
    recs, window = {}, {}
    wo = {k: int(v, 16) for k, v in ref["window"]["record_offsets"].items()}
    for i, mid in enumerate(ref["mode_ids"]):
        b = mem(r0 + i * size, size)
        if b is None:
            continue
        emu = bytes.fromhex(ref["emulated_stock_records"][mid])
        diff = [o for o in range(size) if b[o] != emu[o]]
        recs[mid] = {"index": i, "all_zero": not any(b), "bytes_differing_from_emulation": len(diff), "offsets": [hex(o) for o in diff[:48]], "record": b.hex()}
        if mid in DESIGN_MODES:
            u = lambda k: struct.unpack_from("<H", b, wo[k])[0]
            s = wo["sampling_ratio"]
            window[mid] = {"state": record_state(mid, b), "height": u("height"), "pdaf_rows": u("pdaf_rows"), "band_row": u("band"),
                           "lc": [u("lc4"), u("lc6")], "readout_line_periods": u("readout_length"), "sampling_ratio": [b[s], b[s + 1], b[s + 2], b[s + 3]]}
    out["stored_records"] = recs
    out["design_mode_windows"] = window
    t = mem(int(ref["size_table_address"], 16), 128)
    if t is not None:
        out["size_table"] = [list(struct.unpack_from("<HHI", t, 8 * k)) for k in range(16)]
    # the resize set-up's view (context 0x164eef0 + 0x1974 = 0x1650864, 0x54 bytes; set-up 0x4b5830, caller 0x4ba8ae): the first stage
    # block +0x14 (memory width, rows, 0, 0, width, rows, x0, y0, crop width, crop rows), first-scaler size +0x3c (what the second scaler is
    # told it gets), output +0x48, drive mode +0x4c (emulated: build/emu_rcinput_a7r5.py; never read on a camera). This body has no
    # override flag and no margin table (modding/A7R5_PORT_DMM_SIZE.md).
    view = int(ref["ram"]["view"], 16)
    v = mem(view, 0x54)
    if v is not None:
        hh = lambda o: list(struct.unpack_from("<HH", v, o))
        out["resize_view"] = {"address": hex(view), "stage": hh(0x14), "stage_crop": hh(0x24), "first_scaler": hh(0x3C), "output": hh(0x48),
                              "mode": hex(struct.unpack_from("<I", v, 0x4C)[0]), "raw": v.hex()}
    se = mem(int(ref["ram"]["s_ele_counters"], 16), 8)
    if se is not None:
        out["s_ele_counters"] = list(struct.unpack("<2I", se))
    # The resize state page (where the S-Ele counters sit), the view page and the resize object's page: searched for known sizes.
    st, seen = {}, {}
    pairs = {(4752, 3168), (4752, 2672), (4764, 3188), (4764, 2692), (4800, 3188), (4800, 2692), (4336, 2438), (4336, 2560), (3840, 2560), (3840, 2160),
             (2176, 2438), (2160, 2438), (2176, 2560), (2160, 2560), (1920, 1080)}
    for addr, (name, blob) in sorted(pages.items()):
        if name not in ("view", "resizestate", "resizeobject"):
            continue
        for o in range(0, 4096 - 3, 2):
            p = struct.unpack_from("<HH", blob, o)
            if p in pairs:
                seen.setdefault("%dx%d" % p, []).append(hex(addr + o))
    st["where_sizes_occur"] = {k: v[:40] for k, v in sorted(seen.items())}
    if any(n in ("view", "resizestate", "resizeobject") for n, _ in pages.values()):
        out["scaler_state"] = st
    # The display (modding/A7R5_PORT_SCREEN.md): panel-type bytes rear 0x19e5ba8 (expected 3 = 3:2) and viewfinder 0x19e5cd8 (expected
    # 2 = 4:3); the fit word of a 16:9 picture on a 3:2 panel 0x1f0ea8 (3 letterbox stock, 0 fill with S16); the frame tables' 16:9 entries;
    # the picture-ratio function's two 16:9 constant words 0x1f10a0 (no step of this kit writes them).
    disp = {}
    types = mem(int(ref["panel_type"]["rear"], 16), 1), mem(int(ref["panel_type"]["evf"], 16), 1)
    if None not in types:
        disp["panel_types"] = {"rear": types[0][0], "rear_aspect": PANEL_NAMES.get(types[0][0], "unknown"), "evf": types[1][0], "evf_aspect": PANEL_NAMES.get(types[1][0], "unknown")}
    fit = mem(int(ref["fit_word_16x9_on_3x2_panel"], 16), 4)
    if fit is not None:
        v = struct.unpack_from("<I", fit)[0]
        disp["fit_16x9_on_3x2_panel"] = {"word": v, "state": {3: "letterbox (stock)", 0: "fill (S16 applied)"}.get(v, "other")}
    rc = mem(int(ref["ratio_constants"]["address"], 16), 8)
    if rc is not None:
        n_, d_ = rc[2], rc[4]                        # mov.w lr, #n (byte 2 of the first word) / movs r0, #d (byte 0 of the second)
        disp["ratio_constants"] = "%d/%d (%s)" % (n_, d_, "stock 16:9" if rc.hex() == ref["ratio_constants"]["stock"] else "NOT the file's words: " + rc.hex())
    rws = {}
    for w in ref["screen_words"]:
        a = int(w["address"], 16)
        b = mem(a, 4)
        if b is not None:
            rws[w["address"]] = "stock" if b.hex() == w["stock"] else "applied" if b.hex() == w["new"] else "other " + b.hex()
    if rws:
        disp["screen_words"] = {"stock": sum(v == "stock" for v in rws.values()), "new": sum(v == "applied" for v in rws.values()),
                                "other": sum(v.startswith("other") for v in rws.values()), "each": rws}
    if disp:
        out["display"] = disp
    return out


# ------------------------------------------------------------ the A7 IV runner, pointed at this camera

def known_answer(session, camera):
    want = (S3 / "DeviceInfo.xml").read_bytes()
    there, data = R.read_known(session, camera, R.KNOWN_PATH)
    if not there or data != want:
        raise c.StopTest("DeviceInfo.xml is not the file of the 4.00 update (%s); nothing else is sent"
                         % ("the camera returned no file" if not there else "%d bytes, SHA-256 %s" % (len(data), c.sha256(data)[:16])))
    session.say("Known-answer read: DeviceInfo.xml equals the 4.00 file (the A7 IV, A1 and others have the same file: the helper itself checks which camera this is)")


CANNED_CHECK = ("a7r5read a7r5read_v1 %s for ILCE-7RM5 4.00; read-only\n== file /proc/version\nLinux (simulated)\n\n== end 18 bytes\n"
                "== panel types (3 = 3:2, 2 = 4:3, 1 = 16:9)\npanel rear 3 viewfinder 2\n== summary\nVERDICT READY (canned)\n== done\n")


def run_helper(data):
    """What loading the uploaded bytes gives on a model A7R V: the real AArch64 code in Unicorn if it is installed, else a canned text."""
    if WHICH in WRITE_STEPS:                        # the write libraries are emulated by helper_a7r5/emu_a7r5_write.py; here only the session flow is simulated
        pfx, lvl_num = _step_split(WHICH)
        if WHICH in DESIGN_BUILD:                   # the real libraries' first lines (the map's emu_pb.py runs their code)
            head = "readcheck 1 level %s\neuid 0\n== level %s: %s the sites of %s in appFw.so\nbuild %s\n" % (
                lvl_num, lvl_num, {"36": "check (read-only)", "37": "apply", "38": "put back"}[lvl_num], DESIGN_NAME[pfx], DESIGN_BUILD[WHICH])
            tail = ("== level 36 verdict: READY: every guard is as in the file and every site holds the stock bytes (canned)\n" if WHICH in READ_ONLY_STEPS
                    else "DONE: every site holds the target bytes (%s) (canned)\n" % ("apply" if lvl_num == "37" else "put back"))
            return (head + tail + "== done, bytes written before this line: 0\n").encode(), "canned"
        text = "readcheck 1 level %s\neuid 0\n== level %s\nDONE: every site holds the target bytes (canned)\n== done, bytes written before this line: 0\n" % (STEP_LEVEL_NUM.get(WHICH, lvl_num), STEP_LEVEL_NUM.get(WHICH, lvl_num))
        return text.encode(), "canned"
    try:
        import emu_a7r5
    except Exception:
        return (CANNED_CHECK % WHICH).encode(), "canned"
    r, text = emu_a7r5.run(bytes(data))
    if r.bad:
        raise AssertionError("the emulated helper stopped: %s" % r.bad)
    return r.writes.get(emu_a7r5.E.RESULT, b""), "emulated"           # the bytes as written (the dump holds raw logs)


def make_sim(lib, files=None, fault=None):
    sim = _make_sim(lib, files, fault)
    if "/usr/share/pmbp/DeviceInfo.xml" not in (files or {}):
        sim.fs["/usr/share/pmbp/DeviceInfo.xml"] = (S3 / "DeviceInfo.xml").read_bytes()
    return sim


def use(which):
    """Point the runner's module state at one of this camera's libraries."""
    global WHICH
    WHICH = which
    name, sha = PINS[which]
    if not (S3 / name).is_file():
        raise SystemExit("%s is not in this kit%s. Nothing was sent." % (name, " (the write steps are not published yet)" if which in WRITE_STEPS else ""))
    R.LEVEL, R.DESIGN, R.LIB, R.LIB_SHA256 = LEVELS[which], "og4k_data_v1", S3 / name, sha
    R.check_result, R.known_answer, R.run_helper, R.make_sim = check_result, known_answer, run_helper, make_sim
    c.EXPECTED_FIRMWARE = FIRMWARE
    return R.library()


_make_sim = R.make_sim


def selftest(lib):
    done = []

    def check(cond, what):
        if not cond:
            raise AssertionError("self-test failed: " + what)
        done.append(what)

    W, D = "SET_FILE2", "FILE_DELETE2"
    s, sim, stopped = R.simulate(lib, R.body_run)
    r = s.results.get("ct6", {})
    check(not stopped and not sim.unexpected and R.sent(s).count(W) == 1 and R.sent(s).count(D) == 1, "normal run: one write, one delete, nothing off the list")
    check(R.sent(s).index(D) < len(R.sent(s)) - 2 and R.sent(s)[-1] == "GET_FILE2", "normal run: the delete comes before the result is read")
    check(R.LIB_PATH.decode() not in sim.fs and sim.loads == 1, "normal run: the library was loaded once and is gone afterwards")
    f = r.get("result", {}).get("s3", {})
    if WHICH in WRITE_STEPS:
        check(f.get("ok") and r["result"]["header_ok"], "normal run: the step's result is read as %s" % ("READY" if WHICH in READ_ONLY_STEPS else "DONE"))
        if WHICH in DESIGN_BUILD:                  # a library that prints another build id is not this kit's: its result is not done
            canned = run_helper(lib)[0].decode()
            other = write_result(canned.replace("build " + DESIGN_BUILD[WHICH], "build " + "0" * 32).encode())
            none = write_result("\n".join(ln for ln in canned.split("\n") if not ln.startswith("build ")).encode())
            check(not other["s3"]["ok"] and not none["s3"]["ok"] and other["problems"] == none["problems"] == 1,
                  "a result with another build id, or none, is read as not done (the library is not the one this kit pins)")
    else:
        check(f.get("ready") and not f.get("identity_differs"), "normal run: the %s helper reports a stock 4.00 camera as READY" % sim.how)
        check(f.get("panel") == {"rear": 3, "evf": 2}, "normal run: the panel-type line is read (rear 3 = 3:2, viewfinder 2 = 4:3 on the model)")
    if sim.how == "emulated":
        check(len(f["coprocessor_sites"]) == len(expected()["cp_sites"]) == 23 and f["avcam_stock"] == 101 and len(f["libmpr_sites"]) == expected()["lm_sites"] == 6,
              "normal run: every coprocessor site (23), 6 libmpr (4 rows, 2 MP4 header heights) and 101 av-cam sites are reported")
        check(f.get("stored_records") == {m: "stock (NTSC)" for m in DESIGN_MODES} and f.get("sensor_state") == "stock",
              "normal run: the two stored records read as stock (NTSC), the sensor sites as stock")
        if WHICH == "dump":
            d = f.get("decoded", {})
            check(d.get("matrix_equals_file") and len(d.get("stored_records", {})) == 37 and d.get("size_table"), "dump: the pages decode (matrix, 37 records, size table)")
            check(d.get("matrix_window_cells", {}).get("state") == "stock" and d["matrix_window_cells"]["half_height"] == 28,
                  "dump: the register matrix's column 11 holds the stock 16:9 window cells (flags 4, start block 5, half height 28)")
            check(all(v["height"] == 2672 and v["band_row"] == 248 and v["state"] == "stock (NTSC)" for v in d.get("design_mode_windows", {}).values())
                  and len(d.get("design_mode_windows", {})) == 2, "dump: the two design modes' records program the stock 4752x2672 window, band row 248")
            dp = d.get("display", {})
            check(dp.get("fit_16x9_on_3x2_panel", {}).get("state") == "letterbox (stock)" and dp.get("screen_words", {}).get("stock") == 7
                  and dp.get("panel_types", {}).get("rear") == 3 and dp.get("ratio_constants", "").startswith("9/16 (stock"),
                  "dump: the display pages decode (fit word, the 7 screen words, panel types, the picture-ratio constants)")
            lg = r.get("result", {}).get("_logs", {})
            check(f.get("logs") == {"klog": 0x40000, "camlog_last": 0x2000, "camlog_first": 0xA020} and len(lg.get("klog", b"")) == 0x40000
                  and len(f.get("log_headers", [])) == 3 and all("as expected" in ln for ln in f["log_headers"])
                  and any("CamCore: AIF0 out[3840x2560] > memsize[3840x2462]" in ln for ln in f.get("log_lines", []))
                  and f["log_lines"][0].startswith("camlog_first: "),
                  "dump: the kernel log and the camera core's two log areas are cut out by their byte counts, the CamCore lines found")
            check(f.get("restart", {}).get("state") != "restarted", "dump: the emulated camera's logs are not read as a restart")
    # which sensor step the sites show, on canned site lines (the emulator's cases, helper_a7r5/emu_a7r5.py, cover the real helper)
    mk = lambda tg, rec: [{"name": n, "state": "TARGET" if n in tg else "STOCK"} for n in TABLE_SITES] + [{"name": n, "state": rec} for n in RECORD_SITES]
    check(sensor_state(mk((), "STOCK"), {}) == "stock" and sensor_state(mk(TABLE_SITES, "TARGET"), {}) == "open gate (L5)"
          and sensor_state(mk(("readout", "matrix_flags", "matrix_start", "matrix_half"), "STOCK"), {}).startswith("test0")
          and sensor_state(mk(TABLE_SITES, "OTHER"), {n: "ogbb_a7r5_v1" for n in RECORD_SITES}).startswith("test5")
          and sensor_state(mk(TABLE_SITES, "OTHER"), {n: "ogh2560_a7r5_v1" for n in RECORD_SITES}).endswith("(R5)")
          and sensor_state(mk(("crop",), "STOCK"), {}).startswith("other"), "the sensor sites are read as stock, L5, R5, test0, test5 or other")
    ref = reference()
    for mode in DESIGN_MODES:
        for label, key in RECORD_DESIGNS:
            for v in ("ntsc", "pal"):
                sr = ref[key][mode][v]
                if record_state(mode, bytes.fromhex(sr["stock"])) != "stock (%s)" % v.upper() or record_state(mode, bytes.fromhex(sr["design"])) != "%s (%s)" % (label, v.upper()):
                    raise AssertionError("self-test failed: stored record %s %s %s is not told apart" % (mode, label, v))
    done.append("the stored records of each sensor step (L5/R5, test5, test0) are told apart, NTSC and PAL")
    # restart detection, on log text in the form the tester's A1 wrote it (2026-11-29), with this body's addresses: a cold boot, a restart
    # after a coprocessor exception
    cold = b"\x00\x00[    0.107833] WARMBOOT\x00\x00[    0.108047] klog: initialize logging buffer: 0x40000@0x400040000, magic wrong\x00[  560.6] dwc3 connect\x00"
    crash = (cold + b"\x00[  268.713186] REMOTE Exception detected:irq93 remote_mode=2\x00[  268.713248] remote_intr tmonitor_stop\x00"
             b"[    2.732939] WARMBOOT\x00[    2.733155] klog: keep logging buffer: 0x40000@0x400040000, magic wrong nbit: 0\x00")
    kp_cold = b"GOLK\x00Initialize kprint log @ 0x000E0000\x00FirmVer: 39185_14\x00"
    kp_crash = (b"GOLK\x00Initialize kprint log @ 0x000E0000\x00[register dump]\x00r0: 0x00000000  r1: 0x0192a44c\x00"
                b"r4: 0x0165d758  r5: 0x0192a448\x00ip: 0x00e8d5c6  sp: 0x02c37f18  lr: 0x004a22b1  pc: 0x004a22be\x00"
                b"Running Task: CAM_VD_SEQUENCE (tid:0x00000094)\x00[Exception Syndrome]\x00cause: 4(data abort)\x00"
                b"translation fault, page (DFSR: 0x00000807, DFAR: 0x00000000)\x00Detect & keep kprint log @ 0x000E0000\x00")
    r = restart_evidence({"klog": cold}, {0xE0000: ("kprint", kp_cold)})
    check(r["state"] == "no restart" and r["boots_in_kernel_log"] == 1, "restart check: a cold boot's logs read as no restart")
    r = restart_evidence({"klog": crash}, {0xE0000: ("kprint", kp_crash)})
    rec = (r["coprocessor"] or {}).get("records", [{}])[0]
    check(r["state"] == "restarted" and r["restarts"] == 1 and r["crash_lines"] and rec.get("pc") == "0x004a22be"
          and rec.get("task") == "CAM_VD_SEQUENCE" and "S-Ele Refresh ng" in rec.get("meaning", "")
          and restart_lines(r)[0].startswith("!! THE CAMERA RESTARTED"),
          "restart check: a kept kernel log after 'REMOTE Exception' and the coprocessor's exception record read as a restart, with its cause (pc 0x4a22be)")
    check(restart_evidence({"klog": crash}, {})["state"] == "restarted" and restart_evidence({}, {0xE0000: ("kprint", kp_crash)})["state"] == "restarted",
          "restart check: either log alone is enough to see the restart")
    check(restart_evidence({}, {})["state"] == "not known", "restart check: without the logs (the read-only check) it says not known")
    s, sim, stopped = R.simulate(lib, R.body_run, files={R.LIB_PATH.decode(): b"someone else's"})
    check(stopped and W not in R.sent(s) and D not in R.sent(s), "a foreign libJit.so on the camera: stops, nothing written, nothing deleted")
    s, sim, stopped = R.simulate(lib, R.body_run, files={"/tmp_wbshd/readcheck_result.txt": b"old"})
    check(stopped and W not in R.sent(s), "a result already on the RAM disk: stops, nothing written")
    s, sim, stopped = R.simulate(lib, R.body_run, files={"/tmp/jbusy": b""})
    check(stopped and W not in R.sent(s), "/tmp/jbusy present: stops, nothing written")
    s, sim, stopped = R.simulate(lib, R.body_run, files={"/usr/share/pmbp/DeviceInfo.xml": b"<other camera/>"})
    check(stopped and len(R.sent(s)) == 2, "another DeviceInfo.xml: stops after the known-answer read")
    s, sim, stopped = R.simulate(lib, R.body_run, fault="load")
    check(stopped and R.sent(s).count(D) == 1 and R.LIB_PATH.decode() not in sim.fs, "a camera that cannot load the library: it is still deleted")
    s, sim, stopped = R.simulate(lib, R.body_run, fault="nomount")
    names = R.sent(s)
    check(not stopped and not sim.unexpected and names.count("JIRITSU_MOUNT") == 2 and sim.mount_log == ["0000", "0001"] and not sim.mounted
          and names.index("JIRITSU_MOUNT") < names.index(W) and names[-1] == "JIRITSU_MOUNT",
          "unit without /tmp/jiritsu: mounted once after 0x10000004, run completes, unmounted last")
    note = readonly_closing_note(s)
    check("/tmp/jiritsu was temporarily created and removed" in note and "no camera settings, firmware, or memory were modified" in note,
          "unit without /tmp/jiritsu: read-only closing note mentions temporary /tmp/jiritsu")
    s, sim, stopped = R.simulate(lib, R.body_run, fault="mountfail")
    check(bool(stopped) and "JIRITSU_MOUNT" in stopped and sim.mount_log == ["0000"] and W not in R.sent(s)
          and R.sent(s) == ["SET_FILE_PATH", "GET_FILE2", "JIRITSU_MOUNT"],
          "unit without /tmp/jiritsu where mount fails: stops with mount status, nothing written, no unmount sent")
    s, sim, stopped = R.simulate(lib, R.body_run, fault="unmountfail")
    note = readonly_closing_note(s)
    check(not stopped and sim.mount_log == ["0000", "0001"] and "0x1000000e" in note and "/tmp/jiritsu may remain" in note,
          "unit without /tmp/jiritsu where unmount fails: read-only closing note warns /tmp/jiritsu may remain")
    check(len(R.refusals(lib)) == 19, "the guard refuses the 19 listed packets (changed library, other paths, backup, flash and debug writes ...)")
    return done


def view_plausible(rv):
    """The resize view's words are judged only when they are those of the full-frame 4K movie mode: drive mode 0x880 or 0x8c0, an output
    of 3840x2160, 3840x2438 or 3840x2560 and a first-scaler size of a 4K front end."""
    return (rv["mode"] in DESIGN_MODES and tuple(rv["output"]) in ((3840, 2160), (3840, 2438), (3840, 2560))
            and 1920 <= rv["first_scaler"][0] <= 4800 and 1080 <= rv["first_scaler"][1] <= 3200)


def panel_lines(panel):
    """The report's lines about the two panel-type bytes: `panel types: rear N (aspect), viewfinder N (aspect)`, and what follows for the
    screen step (lcdfill_a7r5_v1 is for a 3:2 rear panel, type 3)."""
    if not panel:
        return ["panel types: not read"]
    rear, evf = panel["rear"], panel["evf"]
    lines = ["panel types: rear %d (%s), viewfinder %d (%s)" % (rear, PANEL_NAMES.get(rear, "unknown"), evf, PANEL_NAMES.get(evf, "unknown"))]
    if rear == 3:
        lines.append("  rear 3 = 3:2, as expected: the screen step (S16) fits this camera" + ("" if evf == 2 else "; the viewfinder is NOT the expected 4:3 type 2: please report"))
    elif rear == 2:
        lines.append("  !! rear 2 = 4:3, NOT the expected 3:2: the screen step's words would never be read on this panel. The apply does not send S16: use --no-screen, and report this.")
    else:
        lines.append("  !! rear %d is not the expected 3 (3:2): the apply does not send the screen step S16. Use --no-screen, and report this." % rear)
    return lines


def report(session, facts, which):
    f = facts["s3"]
    if which in WRITE_STEPS:
        lines = ["A7R V 4.00 step %s: %s" % (which, f["what"]), "OUTCOME: %s" % f["outcome"], str(f["outcome_line"])]
        if f.get("timing_variant"):
            lines.append(f["timing_variant"])
        lines += ["  " + ln for ln in f["problem_lines"]]
        session.save_bytes("a7r5_report.txt", ("\n".join(lines) + "\n").encode())
        for ln in lines:
            session.say(ln)
        return
    lines = ["A7R V 4.00 %s, %s" % (which, time.strftime("%Y-%m-%d %H:%M:%S")), f["header"], f["verdict"]]
    rl = restart_lines(f["restart"]) if f.get("restart") else []
    lines += rl
    pl = panel_lines(f.get("panel"))
    lines += pl
    if f.get("sensor_state"):
        lines.append("sensor sites: %s" % f["sensor_state"])
        pl = pl + [lines[-1]]
    if f.get("logs") or f.get("log_headers"):           # the dump: what the camera core and the kernel printed, first
        lines.append("logs copied: %s" % (", ".join("%s %d bytes" % kv for kv in f.get("logs", {}).items()) or "none"))
        lines += ["  " + ln for ln in f.get("log_headers", [])]
        if any("NOT AS EXPECTED" in ln for ln in f.get("log_headers", [])) or (f.get("logs") and not f.get("log_lines")):
            lines.append("  (the camera core's log areas are a best effort: their addresses are inferred for this body and were never read on an A7R V;")
            lines.append("   on the A1 the same inference read zeros. The kernel log and the coprocessor's print log are what the restart check uses.)")
        lines += (["log lines (CamCore / AIF / S-Ele / memsize ...), camera core first:"] + ["  " + ln for ln in f["log_lines"]]
                  if f.get("log_lines") else ["log lines: none with CamCore / AIF / S-Ele / memsize"])
    lines += ["identity: %d same, %d differ" % (f["identity_same"], f["identity_differs"]),
              "kernel: %s" % f["kernel_version"], "command line: %s" % f["kernel_command_line"]]
    for s in f["coprocessor_sites"]:
        lines.append("  coprocessor %-22s %s len %-4d %s%s" % (s["name"], s["address"], s["length"], s["state"], "" if s["shown"] is None else "  (" + s["shown"] + ")"))
    for n, what in (f.get("picture_records") or {}).items():
        lines.append("  %s holds: %s" % (n, what))
    lines.append("stored records of the two open-gate modes: " + ", ".join("%s %s" % kv for kv in f.get("stored_records", {}).items()))
    lines += ["  " + ln for ln in f["libmpr_sites"]] + ["  " + ln for ln in f["avcam_guards"]]
    lines.append("  av-cam.bin sites: %d stock, %d target, %d other" % (f["avcam_stock"], f["avcam_target"], f["avcam_other"]))
    lines += ["problem lines:"] + ["  " + ln for ln in f["problem_lines"]] if f["problem_lines"] else ["no problem lines"]
    d = f.get("decoded")
    if d:
        sr = d.get("sensor_registers")
        if sr:
            lines.append("sensor register shadow: closest matrix column %d (%d of %d rows equal; columns with the same score %s; modes %s)"
                         % (sr["closest_column"], sr["rows_equal_per_column"][sr["closest_column"]], sr["rows"], sr["columns_with_the_same_score"], ", ".join(sr["modes_using_it"])))
        lines.append("register matrix equals the file: %s" % d.get("matrix_equals_file"))
        mc = d.get("matrix_window_cells")
        if mc:
            lines.append("register matrix column %d (the two FF 4K modes' sensor settings): flags %s, start block %s, half height %s -> %s"
                         % (mc["column"], mc["flags"], mc["start_block"], mc["half_height"], mc["state"]))
        sw = d.get("sensor_window_registers_now")
        if sw:
            lines.append("sensor register shadow now: " + ", ".join("%s %d (stock %d, open gate %d)" % (k, v["shadow"], v["stock"], v["open_gate"]) for k, v in sw.items()))
        zero = [m for m, v in d.get("stored_records", {}).items() if v["all_zero"]]
        same = [m for m, v in d.get("stored_records", {}).items() if not v["bytes_differing_from_emulation"]]
        lines.append("stored drive-parameter records: %d read, %d equal to the emulated ones, %d all zero" % (len(d.get("stored_records", {})), len(same), len(zero)))
        for m, v in d.get("design_mode_windows", {}).items():
            lines.append("  mode %s: %s; window %d rows, band row %d, %d phase-detect rows, LC %s, read-out %d line periods, sampling %s"
                         % (m, v["state"], v["height"], v["band_row"], v["pdaf_rows"], v["lc"], v["readout_line_periods"], v["sampling_ratio"]))
        if d.get("size_table"):
            lines.append("movie size table: " + "; ".join("%dx%d id %#x" % tuple(r) for r in d["size_table"]))
        rv = d.get("resize_view")
        if rv and not view_plausible(rv):              # in stills (or any state but the FF 4K movie mode) these words are something else
            lines.append("resize view %s: not in the full-frame 4K movie state (mode %s, first-scaler size %dx%d, output %dx%d): not judged"
                         % (rv["address"], rv["mode"], *rv["first_scaler"], *rv["output"]))
        elif rv:
            # what the picture records deliver (emulated, evidence/a7r5/rcinput_emu_a7r5.json): stock and the default design 4336 x 2438
            # (stage 4800 x 2692 stock, 4800 x 3188 with L5); the real-rows design 4336 x 2560; test0 and test5 as stock
            ss = f.get("sensor_state") or ""
            deliver = [4336, 2560] if ss.endswith("(R5)") else None if ss.startswith("other") else [4336, 2438]
            agree = deliver is not None and rv["first_scaler"] == deliver
            lines.append("resize view %s: stage %dx%d (crop %dx%d), first-scaler size %dx%d, output %dx%d, mode %s"
                         % (rv["address"], *rv["stage"], *rv["stage_crop"], *rv["first_scaler"], *rv["output"], rv["mode"]))
            lines.append("  the picture records deliver %s: %s" % ("%dx%d" % tuple(deliver) if deliver else "(unknown records)",
                         "the view AGREES" if agree else "the view DIFFERS (the second scaler would wait for rows that do not come)" if deliver else "not compared"))
            if rv["output"] == [3840, 2438]:
                lines.append("  OUTPUT LIMITED to the first-scaler height (2438): the file would hold 3840x2438 picture rows: report this, and try the real-rows form")
        if d.get("s_ele_counters"):
            lines.append("S-Ele refresh counters (0x192a448, 0x192a44c): %d, %d (the forced restart comes at 11)" % tuple(d["s_ele_counters"]))
        ss = d.get("scaler_state")
        if ss:
            lines.append("resize state, view and object pages (known sizes found):")
            for k, v in ss.get("where_sizes_occur", {}).items():
                lines.append("  %s at %s%s" % (k, ", ".join(v[:10]), " ..." if len(v) > 10 else ""))
        dp = d.get("display")
        if dp:
            lines.append("display (what the screen step changes):")
            if "fit_16x9_on_3x2_panel" in dp:
                lines.append("  fit word of a 16:9 picture on a 3:2 panel (acts only if the rear panel is type 3): %(word)d, %(state)s" % dp["fit_16x9_on_3x2_panel"])
            if "ratio_constants" in dp:
                lines.append("  picture-ratio constants (0x1f10a0; no step of this kit writes them): %s" % dp["ratio_constants"])
            if "screen_words" in dp:
                lines.append("  screen step words: %(stock)d stock, %(new)d applied, %(other)d other" % dp["screen_words"])
    session.save_bytes("a7r5_report.txt", ("\n".join(lines) + "\n").encode())
    for ln in lines[:3] + rl + pl + lines[3 + len(rl) + len(pl):8 + len(rl) + len(pl) + len(f.get("log_headers", [])) + len(f.get("log_lines", []))] + lines[-6:]:
        session.say(ln)


def last_saved_sha():
    """The SHA-256 of the result the newest saved session of this kit fetched, or None."""
    root = c.PRIVATE_ROOT
    if not root.is_dir():
        return None
    for folder in sorted((p for p in root.iterdir() if p.is_dir() and p.name.startswith("CT6_")), reverse=True):
        try:
            return json.loads((folder / "manifest.json").read_text(encoding="utf8"))["results"]["ct6"]["result"]["sha256"]
        except (OSError, KeyError, TypeError, ValueError):
            continue
    return None


def readonly_closing_note(session):
    """Summary line printed after a read-only run (check / dump)."""
    tail = "Unplug and replug the USB cable before another run; a cold boot (battery out) clears the result file."
    ct6 = session.results.get("ct6", {})
    lib_sent = ct6.get("library_sent")
    lib_after = ct6.get("library_on_camera_after")
    if lib_after is True or (lib_sent and lib_after is None):
        lib_note = "/tmp/jiritsu/libJit.so may still be on the service partition (run with --remove-only to remove it)"
    elif lib_sent:
        lib_note = "the temporary helper /tmp/jiritsu/libJit.so was written to and removed from the service partition, and the result file is on the RAM disk"
    else:
        lib_note = "no helper library was written"
    jm = session.results.get("jiritsu_mount")
    if not jm:
        return "No camera settings, firmware, or memory were modified (%s). %s" % (lib_note, tail)
    status = jm.get("status")
    if status != R.ST_OK:
        return ("JIRITSU_MOUNT (mount) did not succeed: status %s; no camera settings, firmware, or memory "
                "were modified. Unplug and replug the USB cable before another run." % R.text(status))
    if jm.get("unmount_status") == R.ST_OK and not jm.get("unmount_error"):
        return ("/tmp/jiritsu was temporarily created and removed to mount the service partition (%s); "
                "no camera settings, firmware, or memory were modified. %s" % (lib_note, tail))
    if jm.get("unmount_error"):
        return ("No camera settings, firmware, or memory were modified (%s), but JIRITSU_MOUNT (unmount) "
                "failed (%s); /tmp/jiritsu may remain on the camera. %s" % (lib_note, jm["unmount_error"], tail))
    if "unmount_status" in jm:
        return ("No camera settings, firmware, or memory were modified (%s), but JIRITSU_MOUNT (unmount) "
                "returned %s; /tmp/jiritsu may remain on the camera. %s" % (lib_note, R.text(jm.get("unmount_status")), tail))
    return ("No camera settings, firmware, or memory were modified (%s), but JIRITSU_MOUNT (unmount) "
            "did not run; /tmp/jiritsu may remain on the camera. %s" % (lib_note, tail))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("which", choices=sorted(PINS))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--go", action="store_true")
    ap.add_argument("--remove-only", action="store_true")
    ap.add_argument("--clear-result", metavar="SHA256", help="first delete the result file of an earlier run from the RAM disk, only if its SHA-256 is this")
    ap.add_argument("--firmware-shown")
    ap.add_argument("--writes-memory", action="store_true", help="needed for a write step (%s): it changes the running camera's memory" % ", ".join(WRITE_STEPS))
    a = ap.parse_args()
    if a.which in WRITE_STEPS and a.which not in READ_ONLY_STEPS and a.go and not (a.dry_run or a.selftest) and not a.writes_memory:
        raise SystemExit("%s is a write step: %s. It needs --writes-memory as well. Use a7r5_apply.py. Nothing was sent." % (a.which, WRITE_STEPS[a.which][2]))
    lib = use(a.which)
    if a.dry_run or a.selftest:
        if a.selftest:                              # --dry-run and --selftest win over --go (the launchers always pass --go): nothing is sent
            for line in selftest(lib):
                print("PASS  " + line)
            print("all checks passed; nothing was sent to any device")
        else:
            print("\n".join(R.dry_run_lines(lib)))
        return
    if not a.go or a.firmware_shown != FIRMWARE:
        raise SystemExit("A live run needs --go and --firmware-shown %s (the version the camera's menu shows). Nothing was sent." % FIRMWARE)
    R.refusals(lib)
    selftest(lib)                                   # the flow must pass on the simulated camera on the day, before the real one
    import ct1_stage2_service as service
    R.CLEAR_SHA = a.clear_result or last_saved_sha()
    body = R.body_remove_only if a.remove_only else R.body_run
    with c.Session("remove_only" if a.remove_only else "a7r5_%s" % a.which, test="CT6") as session:
        session.results.update(firmware_shown_on_camera=a.firmware_shown, model=MODEL, which=a.which, library_sha256=PINS[a.which][1],
                               kit_version=c.KIT_VERSION, kit_build=c.KIT_BUILD,
                               pc={"platform": platform.platform(), "python": sys.version.split()[0]})
        inner = service.connect(session)
        try:
            R.service_session(session, inner, lambda cam: body(session, cam, lib), lib)
            facts = session.results.get("ct6", {}).get("result")
            if facts and not a.remove_only:
                pages = facts.pop("_pages", {})
                for addr, (name, blob) in sorted(pages.items()):
                    session.save_bytes("cp_%s_%08x.bin" % (name, addr), blob)
                for name, blob in sorted(facts.pop("_logs", {}).items()):          # klog.bin, camlog_first.bin, camlog_last.bin
                    session.save_bytes("%s.bin" % name, blob)
                report(session, facts, a.which)
        finally:
            time.sleep(3)
            c.print_pnp(session, "after the stop request")
            out = session.results.get("ct6", {})
            print("Library sent: %s. On the camera now: %s." % (
                "yes" if out.get("library_sent") else "no",
                {False: "no (confirmed)", True: "YES", None: "not sent" if not out.get("library_sent") and not a.remove_only else "UNKNOWN"}[out.get("library_on_camera_after")]))
            if a.which in WRITE_STEPS and a.which not in READ_ONLY_STEPS:
                print("This was a WRITE step. A cold boot (battery out for 10 seconds) undoes everything written. Whether the power switch alone does is not known on the A7R V (on the A1 it did): keep the camera on between steps.")
            else:
                print(readonly_closing_note(session))


if __name__ == "__main__":
    main()
