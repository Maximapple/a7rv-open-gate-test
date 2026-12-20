# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
"""A7R V (ILCE-7RM5) firmware 4.00: apply, or put back, the open-gate state in the camera's MEMORY.

  python a7r5_apply.py test0 | test5 | test1 | test2  [--dry-run]                 (the diagnostics: run test0 first, then test5)
  python a7r5_apply.py putback-test0 | putback-test5  [--dry-run]                 (B6 / T6: put back test0 or test5 only)
  python a7r5_apply.py apply    [--no-screen] [--no-meta] [--no-si] [--real-rows] [--rate30] [--full-window [--no-real-rows]] [--dry-run]
  python a7r5_apply.py putback  [--no-screen] [--no-si] [--real-rows] [--full-window [--no-real-rows]] [--dry-run]
  python a7r5_apply.py screen | screen-putback  [--dry-run]
  python a7r5_apply.py --big6-only | --big6-putback  [--dry-run]                  (the Big 6 Home Screen step alone: G37 / G38)
  python a7r5_apply.py big6-check  [--dry-run]                                    (G36: the Big 6 step's own read-only check)
  apply and putback also take --big6 (the Big 6 step last in the apply, first in the put back)
  apply and putback also take --dsq (the open-gate De-Squeeze Display step O37 after the screen step, O38 first in the put back):
      apply --full-window --dsq is the whole package in ONE session (open_gate_full_apply)
  apply and putback also take --xmlmeta (K19 after the other steps, K20 first in the put back): the clip XML of an open-gate recording
      says numOfVerticalLine 2560 and aspectRatio 3:2 (xmlmeta_a7r5_v1); not with --no-meta
  python a7r5_apply.py xmlmeta | xmlmeta-putback  [--dry-run]                     (the clip-XML step alone, on top of an applied open gate)
  apply and putback also take --codeclevel (Q19 after the other steps, Q20 first in the put back): the MP4 avcC / hvcC level of an
      open-gate recording is the 4K one (hvcC 5.0 instead of 4.1; codeclevel_a7r5_v1); not with --no-meta
  python a7r5_apply.py codeclevel | codeclevel-putback  [--dry-run]               (the MP4 level step alone, on top of an applied open gate)
  python a7r5_apply.py dsq | dsq-putback | dsq-check  [--dry-run]                  (De-Squeeze Display: A37 / A38 / A36)
  python a7r5_apply.py dsq-og | dsq-og-putback | dsq-og-check  [--dry-run]         (De-Squeeze Display for the open gate: O37 / O38 / O36)
  python a7r5_apply.py hevc25p | hevc25p-putback | hevc25p-check  [--dry-run]      (HEVC 25p: XAVC S 4K 4:2:2 records HEVC: H37 / H38 / H36)
  apply and putback also take --hevc25p (H37 after the other steps and before G37, H38 first in the put back, after G38)
  python a7r5_apply.py og60 | og60-putback  [--dry-run]                         (4K 59.94p / 50p open gate alone, on top of an applied open gate: m5 + o19 / o20 + m6)
  apply and putback also take --og60 (m5 after the sensor steps, o19 after the encoder step; o20 before M20 and m6 before C17 / L6 / R6 in the
      put back): mode 0x820 (4K 59.94p / 50p) on the 3x3 full-height read, 3168x2112 -> 3840x2560 (og60_a7r5_v6 + ogfile2560_60p_a7r5_v1)
  python a7r5_apply.py hs422 | hs422-putback  [--dry-run]                       (encoder memory for XAVC HS 4K 4:2:2 10-bit at 59.94p / 50p, on top of og60: h19 / h20)
  apply and putback also take --hs422 (with --og60: h19 after o19; h20 before o20 in the put back): encmem_a7r5_v1
  every one also takes --selftest (each step's self-test, nothing sent), --replug and --movie-check (below)

RUN ON AN A7R V 4.00 (2026-12-08/09): open_gate_full (apply --full-window --dsq: R5, C16, L16, L19, I19, S16, O37) and its put back,
De-Squeeze (A37/A38) and Big 6 (G37), recording XAVC HS 4K at 23.98p. Every other step and option (the plain apply L5, --no-meta, --rate30,
the tests) was built from the 4.00 firmware files and checked in emulation only; the script names them before it writes.

ONE USB SESSION: every step of a run goes to the camera in ONE service session (one_session.py): one wait for the camera as a USB drive,
no unplugging between steps. A run that writes (apply, screen, the tests) starts that session with the kit's READ-ONLY check
(check_readonly's library): nothing is written unless it says VERDICT READY, so no separate check_readonly run is needed first. Each step
is still the pinned library, run by a7r5_run.py's own per-library code; the session stops at the first step that does not end in DONE or
NOTHING TO DO. Before the camera, the whole plan runs on the simulated camera.
  --replug       the old way: each step in its own USB session, with an unplug and replug in between (and the newest saved
                 check_readonly must say READY first)
  --movie-check  after apply, screen or a test: the closing read-only dump in Movie (a second connection; see below). Off by default;
                 the test launchers pass it: a camera-core restart can be quick and easy to miss, and that dump reads the logs that show one.
  --dry-run / --selftest also run the whole plan as ONE simulated session (not with --replug).

The A7R V port (2026-11-29) of the open-gate state that works on the A7 IV, A7S III and FX3: a true 3840x2560 file of the whole 3:2 sensor,
shown at 3:2 on the rear screen. How it is built (modding/A7R5_PORT.md and its part notes):
  - The A7R V reads its full-frame 4K picture 2x2-binned from a 16:9 band of the sensor (4752x2672 of 4752x3168). The sensor sets that band
    with three register-matrix cells (window flags, start block, half height); L5 sets them to the full height in the 4K mode's own sensor
    setting, keeps the 4K mode's binning and line timing, and squeezes the taller picture into the stock 4336x2438 first-scaler picture
    (the A7 IV's ogsq_v3 method), in the two drive modes that share the 4K picture records (0x880 and 0x8c0).
    --real-rows uses R5 instead: the same window, and the first scaler makes a 4336x2560 picture (the A7 IV's ogh2560_v1 shape).
  - L16 makes the 4K output 3840x2560; L19 sets up the XAVC HS 4K and XAVC S 4K encoders and the MP4 headers for it at 23.98p and 25p; I19
    does the same for XAVC S-I 4K (--no-si leaves it out). --rate30 uses M19 and J19 in their places: the same with 29.97p as well.
  - S16 fills the 3:2 rear screen with the picture and moves the focus frames with it (the A7 IV's lcdfill_v2). It is sent only if the
    read-only check reads rear panel type 3 (3:2), which is what this camera is expected to have. The viewfinder is left as it is.
  - No raw-write-buffer step (the stock buffer holds the taller first stage), no C-key preview routine on this kit.

  WHY THE DIAGNOSTICS COME FIRST. No stock mode of this sensor reads its 2x2-binned movie mode at full height. On the A1 and A1 II (a
  different sensor) the same kind of change applied cleanly, and then the camera core restarted itself as soon as the 4K movie pipeline
  ran: the image stage waited for rows that never arrived ('S-Ele Refresh ng'). A restart is harmless (the patch is memory only; the
  camera comes back stock), but it means the open gate does not work this way on that sensor. Whether the A7R V's sensor delivers the full
  height is the first thing to find out:
    test0  B5 only (fhband_a7r5_v1): only the sensor's window registers and the read-out length; the picture records and every other table
           stay stock, so the image stage asks only for its stock rows. EXPECTED if the sensor follows the registers: a normal 16:9
           picture framed about 9% HIGHER than stock (more visible above, less below). Exactly the stock framing: the sensor keeps its band.
    test5  T5 only (ogbb_a7r5_v1): the full-height sensor step with the stock-size 2,692-row picture taken from the BOTTOM of the frame:
           a normal 16:9 picture framed about 9% LOWER than stock if rows below the stock band arrive; a purple/black band at the bottom
           and/or a restart if they do not.
    test1  L5 only (the squeezed full-height sensor step, nothing else)
    test2  R5 only (the same window, the first scaler makes 4336x2560)
  each followed by the closing read-only dump (the launchers pass --movie-check).

  apply    L5 sensor side (ogsq_a7r5_v1), L16 output size (outsz2560_a7r5_v1), L19 encoder side (ogfile2560_hs_s_a7r5_v2), I19 XAVC S-I 4K
           (ogfilesi2560_a7r5_v1), S16 screen at 3:2 (lcdfill_a7r5_v1), after the read-only check in the same session. --no-screen leaves
           out S16; --no-meta uses N19 (the MP4 headers keep 3840x2160); --no-si leaves out I19; --real-rows uses R5 for L5; --rate30 uses
           M19 and J19 (29.97p as well). A step that finds its bytes already applied says NOTHING TO DO and counts as passed.
  putback  the reverse: S17, J20, M20, L17, L6 (R6 with --real-rows; steps that find stock say NOTHING TO DO). J20 and M20 put back
           whichever encoder steps were applied (I19 or J19; L19, N19 or M19). A cold boot (battery out for 10 seconds) also undoes everything.
  screen / screen-putback   only the screen step or its put back.
  --big6   (kit 0.3) one more step at the end of apply: G37, Sony's HOME function on the movie custom keys (big6_a7r5_v1, the A7 IV
           kit's big6_v1 on the A7R V's tables). Then MENU > Setup > Custom Key (movie), any key > HOME: in movie that key opens Sony's
           Big 6 Home Screen, the FX2's (frame rate, shutter, ISO, white balance, iris, picture look). Three bytes of the custom-key table
           in main-processor memory; independent of every other step. With putback it puts the step back first (G38).
  --big6-only / --big6-putback   the Big 6 step alone (standalone, or on top of an open-gate state), or its put back. They do not
           start with the open-gate read-only check (which says NOT READY while an open-gate state is applied): the library checks its
           own sites and guards and refuses, writing nothing, unless every guard holds the firmware file's bytes. big6-check runs G36,
           the same check without writing.
           Ran on an A7R V: works (as on an A7 IV). A key set to HOME keeps that setting after a cold boot and still opens the Big 6
           screen; the Custom Key menu may show it as blank. To stop it, set the key to another function.

The closing session (--movie-check: apply, screen and the tests): the script asks for Movie and an unplug and replug and runs the read-only
dump itself, which reads whether the camera restarted (kernel log, coprocessor log), what the two stored records program (the window), the
register matrix's window cells, the resize view, the panel types and the screen state. Nothing is written in that session.

Rules it keeps:
- It writes only after the read-only check of this kit says VERDICT READY: in the same session (the default), or, with --replug, the
  newest saved check_readonly.
- The screen step S16 is sent only if that check reads rear panel type 3 (3:2). Any other value stops the run before anything is written,
  with the line to use --no-screen.
- It stops at the first step that does not end in DONE or NOTHING TO DO, and says what state that leaves.
- Each step is one pinned library; the runner (a7r5_run.py) refuses any other bytes (in one session: each write must be that step's
  pinned library, in the planned order).
Nothing is written to a firmware file or to the camera's settings. What is written lives in the running camera's memory. A cold boot
(battery out for 10 seconds) removes it; so does a restart of the camera core. The power switch alone does NOT on the A7R V: switched off,
it suspends (2026-12-17: the sensor-side steps came back stock, the encoder steps in av-cam.bin stayed applied), so keep the camera
switched on from the first step to the last, and pull the battery to return to stock.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "CT1_usb_first_contact"))
sys.path.insert(0, str(HERE))
import ct1_common as c  # noqa: E402
import a7r5_run  # noqa: E402

FIRMWARE = a7r5_run.FIRMWARE
KIT_NAME, KIT_VERSION, KIT_BUILD = c.KIT_NAME, c.KIT_VERSION, c.KIT_BUILD   # "0.3": shown by every launcher and by this script's first lines
CREDIT = ["%s %s (build %s) - Copyright (C) 2026 Arcane Lantern, https://github.com/ArcaneLantern" % (KIT_NAME, KIT_VERSION, KIT_BUILD),
          "GPL-3.0-only with additional terms (see NOTICE). No warranty: patching a camera is at your own risk."]
STEPS = {"apply": ("L5", "L16", "L19", "I19"), "putback": ("J20", "M20", "L17", "L6"), "screen": ("S16",), "screen-putback": ("S17",),
         # the diagnostics (README.md): the sensor window alone, the bottom band, the squeezed sensor step alone, the real-rows sensor step alone
         "test0": ("B5",), "putback-test0": ("B6",), "test5": ("T5",), "putback-test5": ("T6",), "test1": ("L5",), "test2": ("R5",),
         # the Big 6 Home Screen step (kit 0.3): --big6-only, --big6-putback, and its read-only check
         "big6": ("G37",), "big6-putback": ("G38",), "big6-check": ("G36",),
         # the De-Squeeze Display step: stock gate (A) and open gate (O, the open-gate 3:2 preview rectangles)
         "dsq": ("A37",), "dsq-putback": ("A38",), "dsq-check": ("A36",),
         "dsq-og": ("O37",), "dsq-og-putback": ("O38",), "dsq-og-check": ("O36",),
         # Cine EI / Base ISO (bkclamp3_a7r5_v1 + ceiiso_a7r5_v1 + cineei2_a7r5_v1): OFFLINE-EMULATED ONLY — not yet tested on physical hardware
         "cineei": ("BK37", "CB37", "CE37"), "cineei-putback": ("CE38", "CB38", "BK38"), "cineei-check": ("BK36", "CB36", "CE36"),
         # the full-height fine window alone (on top of an applied open gate; it rides apply/putback as --full-window)
         "fullwin": ("C16",), "fullwin-putback": ("C17",),
         # Shutter Angle (shutterangle3_a7r5_v1): OFFLINE-EMULATED ONLY — not yet tested on physical hardware
         "shutter": ("SA37",), "shutter-putback": ("SA38",), "shutter-check": ("SA36",),
         # FX2-style AWB priority & third-party lens AF filter bypass (volatile CP RAM only; OFFLINE-EMULATED ONLY)
         "awbprio": ("AW16",), "awbprio-putback": ("AW17",),
         "awbprio-88": ("AE16",), "awbprio-88-putback": ("AE17",),
         "lenscompat": ("LC16",), "lenscompat-putback": ("LC17",),
         "lut-custom-keys": ("LK16",), "lut-custom-keys-putback": ("LK17",),
         "histogram-level-overlay": ("HL16",), "histogram-level-overlay-putback": ("HL17",),
         "lcd-display-cal": ("DC16",), "lcd-display-cal-putback": ("DC17",),
         "video-nr-off": ("VN16",), "video-nr-off-putback": ("VN17",),
         # Wave 28B: remaining-time 300M fix — STRICTLY for hbr_a7r5_v1 300M subset (no 300M Open Gate design exists for ILCE-7RM5 4.00; OFFLINE-EMULATED ONLY)
         "og-remaintime-300m": ("RT16",), "og-remaintime-300m-putback": ("RT17",),
         # the clip-XML step alone (on top of an applied open gate; it rides apply/putback as --xmlmeta)
         "xmlmeta": ("K19",), "xmlmeta-putback": ("K20",),
         # the MP4 codec-level step alone (on top of an applied open gate; it rides apply/putback as --codeclevel)
         "codeclevel": ("Q19",), "codeclevel-putback": ("Q20",),
         # the HEVC 25p step (XAVC S 4K 4:2:2 10-bit records HEVC; standalone, or riding apply/putback as --hevc25p), and its read-only check
         "hevc25p": ("H37",), "hevc25p-putback": ("H38",), "hevc25p-check": ("H36",),
         # the 4K 59.94p / 50p open gate (m5 / m6 + the file step, or riding apply/putback as --og60)
         "og60": ("m5", "o19"), "og60-putback": ("o20", "m6"),
         # the encoder memory of XAVC HS 4K 4:2:2 10-bit at 59.94p / 50p (on top of og60, or riding apply/putback --og60 as --hs422)
         "hs422": ("h19",), "hs422-putback": ("h20",)}
BIG6 = ("big6", "big6-putback", "big6-check")
DSQ = ("dsq", "dsq-putback", "dsq-check", "dsq-og", "dsq-og-putback", "dsq-og-check")
SHUTTER = ("shutter", "shutter-putback", "shutter-check")
CINEEI = ("cineei", "cineei-putback", "cineei-check")
HEVC25P = ("hevc25p", "hevc25p-putback", "hevc25p-check")
AWB_LENS = ("awbprio", "awbprio-putback", "awbprio-88", "awbprio-88-putback", "lenscompat", "lenscompat-putback", "lut-custom-keys", "lut-custom-keys-putback",
            "histogram-level-overlay", "histogram-level-overlay-putback", "lcd-display-cal", "lcd-display-cal-putback", "video-nr-off", "video-nr-off-putback",
            "og-remaintime-300m", "og-remaintime-300m-putback")
PB_ALONE = BIG6 + DSQ + SHUTTER + CINEEI + HEVC25P + AWB_LENS  # level 36/37/38 steps alone: no open-gate read-only check first (the library guards itself)
PB_CHECKS = ("big6-check", "dsq-check", "dsq-og-check", "shutter-check", "cineei-check", "hevc25p-check")
PB_APPLY = ("big6", "dsq", "dsq-og", "shutter", "cineei", "hevc25p", "awbprio", "awbprio-88", "lenscompat", "lut-custom-keys",
            "histogram-level-overlay", "lcd-display-cal", "video-nr-off", "og-remaintime-300m")
SHUTTER_STATUS = ("OFFLINE-EMULATED ONLY — not yet tested on physical hardware (full ELF lifecycle and real A7R V 4.00 "
                  "appFw.so Unicorn emulation passed).")
SHUTTER_NOTES = [
    "Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.",
    "Active in Movie (S / M / Flex Manual Tv) and S&Q (S / M / Flex Manual Tv); Stills runs stock.",
    "Shutter dial steps shutter angle across 19 cine stops (360°..5.6°, default 180°); FPS / File Format changes recalculate shutter speed.",
    "C1 toggles Shutter Angle mode ON/OFF in active Movie/S&Q Tv/M modes (passes straight through in Stills).",
    "Volatile RAM-only .bss state (0x08E83800) + RX cave (0x016B0020): zero flash writes; cold boot (battery out 10s) returns to stock.",
]
DSQ_STATUS = ("Run on an A7R V 4.00 (2026-12-09): applied, used (menu, all nine ratios, preview) and put back; dsq-og the same inside "
              "apply/putback --full-window --dsq.")
BIG6_STATUS = ("Ran on an A7R V: works (as on an A7 IV).")
HEVC25P_STATUS = ("Ran on an A7R V 4.00 set to PAL (2026-12-09): XAVC S 4K 25p 4:2:2 recorded HEVC, on the stock gate (3840x2160) and "
                  "the open gate (3840x2560); put back byte-clean. The same change records HEVC on an FX2 set to PAL.")
HEVC25P_NOTES = ["File Format XAVC S 4K, 4:2:2 10-bit (the menu's 4:2:2 setting): the camera records an HEVC (XAVC HS) file instead of",
                 "  AVC, at the same frame rate and bit rate. On a camera set to PAL that is HEVC at 25p (140M), which Sony's XAVC HS 4K",
                 "  menu does not offer (50p only). XAVC S 4K 4:2:0 8-bit and every other format are not changed.",
                 "With the open gate applied, 25p 140M records 3840x2560 HEVC.",
                 "Two code words of the camera application in main-processor memory; a cold boot (battery out for 10 seconds) or",
                 "  hevc25p-putback undoes them.",
                 HEVC25P_STATUS]
# Steps that have run on a physical A7R V 4.00 (README.md): the open_gate_full package and its put back (PR 6, 2026-12-08/09),
# De-Squeeze on the stock gate, and the Big 6 key. Every other step was checked in emulation only.
RAN_ON_BODY = frozenset(("R5", "C16", "L16", "L19", "I19", "S16", "O37",
                         "O38", "S17", "J20", "M20", "L17", "C17", "R6",
                         "A37", "A38", "G37",
                         "K19", "K20", "Q19", "Q20", "H37", "H38",
                         "m5", "o19", "h19"))
# apply --full-window --dsq --xmlmeta --codeclevel --og60 --hs422 (2026-12-16 / 17: applied and recorded with; its put back has not run)
OG60_RUN = ("R5", "C16", "m5", "L16", "L19", "o19", "h19", "I19", "S16", "O37", "K19", "Q19")
# The runs that ran as a whole (each step in context matters: R5 has only run together with C16). G37/G38 ride on any of them.
RAN_ON_BODY_RUNS = frozenset((("R5", "C16", "L16", "L19", "I19", "S16", "O37"),
                              ("O38", "S17", "J20", "M20", "L17", "C17", "R6"),
                              ("R5", "C16", "L16", "L19", "I19", "S16", "O37", "K19", "Q19"),
                              ("Q20", "K20", "O38", "S17", "J20", "M20", "L17", "C17", "R6"),
                              ("R5", "C16", "L16", "L19", "I19", "S16", "O37", "K19", "Q19", "H37"),
                              ("H38", "Q20", "K20", "O38", "S17", "J20", "M20", "L17", "C17", "R6"),
                              OG60_RUN,
                              ("A37",), ("A38",), ("G37",), ("H37",), ("H38",)))
OG60 = ("og60", "og60-putback")
OG60_STATUS = ("Ran on an A7R V 4.00 (2026-12-16 / 17, NTSC, with --hs422): 3840x2560 at 59.94p in XAVC HS 4K 4:2:2 10-bit 200M, a 6 min 20 s "
               "take among the clips, with no restart. Not tested: 50p (PAL), other formats and bit rates, scenes with motion or highlights, "
               "takes longer than about 6 minutes. Playing these clips back in the camera stops with \"Movie file error\" (the files are whole).")
OG60_NOTES = ["Movie, File Format XAVC HS 4K, 59.94p (NTSC), 4:2:2 10-bit, with --hs422: the combination that ran. The sensor reads its whole 3:2",
              "  area 3x3-binned on FF HD's movie read (3168x2112) and the file is 3840x2560 (1.21x up, softer than the 24p open gate). The",
              "  open gate's 23.98p / 25p (/ 29.97p) settings are not changed by this step.",
              "BEFORE the apply, in Movie: that format, 59.94p, full frame (APS-C S35 Shooting Off), SteadyShot Off, Proxy Off; then the dial",
              "  on Still, a cold boot, and the apply. Afterwards switch to Movie and change NO setting there (a 29.97p -> 59.94p change with the",
              "  step applied restarted the camera core once).",
              "Not XAVC HS 4K 4:2:2 10-bit without --hs422: it needs more encoder memory than it gets (REC restarts the camera). Not XAVC S-I 4K",
              "  at 59.94p / 50p: the encoder steps do not cover it, so REC restarts the camera.",
              "While it is applied, use ONLY the 4K settings above and the open gate's own: no 8K, no 4K 100p / 120p, no S&Q, no S35 / APS-C,",
              "  no Proxy, and no XAVC S HD 59.94p / 50p / 23.98p either (FF HD shares the sensor read: it would read the full height with its",
              "  stock tables). The picture records it changes are shared with two other drive modes (0x2c2 / 0x282).",
              "Before recording, CHECK THE FRAMING: the whole 3:2 sensor (taller than 16:9, full width) = live; stock 16:9 framing = the camera",
              "  already restarted (harmless: memory only, it comes back stock).",
              "Six sensor-window cells, tables, picture records and one stored record of the image coprocessor, in its memory, and the 59.94p /",
              "  50p file descriptors; a cold boot (battery out for 10 seconds) or og60-putback undoes them.",
              OG60_STATUS]
HS422 = ("hs422", "hs422-putback")
HS422_STATUS = ("Ran on an A7R V 4.00 (2026-12-16 / 17, NTSC) with og60: XAVC HS 4K 4:2:2 10-bit 59.94p 200M recorded 3840x2560, a 6 min 20 s "
                "take among the clips, with no restart.")
HS422_NOTES = ["For XAVC HS 4K 4:2:2 10-bit at 59.94p / 50p on top of og60: the stream needs 59.0 MB of encoder memory and the camera gives it",
               "  50.8 MB, so without this step REC restarts the camera. One word gives it a 100.8 MB block that no other open-gate format uses.",
               "Goes after the 59.94p / 50p file step and is put back before it (hs422-putback, or the putback with --hs422): og60-putback",
               "  refuses while it is applied. A cold boot (battery out for 10 seconds) undoes everything.",
               HS422_STATUS]
BIG6_NOTES = ["MENU > Setup > Custom Key (movie): set a key to HOME. Any movie custom key will do, C3 as well: this kit has no C-key",
              "  routine (on the A7 IV the kit's de-squeeze cycle keeps C3, so its users take another key).",
              "In movie, that key opens Sony's Big 6 Home Screen (the FX2's): frame rate, shutter, ISO, white balance, iris and the picture look.",
              "The same key, or the dial on stills, leaves it. Sony shows a caution where it is not allowed (stills, Direct Rec).",
              "Three bytes of the camera's custom-key table in main-processor memory; independent of every other step of this kit.",
              "Ran on an A7R V: works (as on an A7 IV).",
              "A key set to HOME keeps that setting after a cold boot and still opens the Big 6 screen; set it to another function to stop it."]
WHOLE = ("apply", "putback")
APPLYING = ("apply", "screen", "test0", "test1", "test2", "test5")
RUNNER = HERE / "a7r5_run.py"
LISTER = HERE.parent / "CT1_usb_first_contact" / "ct1_stage2_service.py"
STILL = "still images (the Still/Movie/S&Q dial under the mode dial on Still; the mode dial on P, A, S or M)"
MOVIE = ("Movie (the Still/Movie/S&Q dial on Movie; File Format XAVC HS 4K, XAVC S 4K or XAVC S-I 4K at 24p (23.98p), or 25p on a PAL camera; "
         "full frame: APS-C S35 Shooting Off; Proxy Recording off)")


def say(text=""):
    print(text, flush=True)


def sessions():
    """Saved sessions of this kit, newest first: (folder, manifest)."""
    root = c.PRIVATE_ROOT
    out = []
    if root.is_dir():
        for folder in sorted((p for p in root.iterdir() if p.is_dir() and p.name.startswith("CT6_")), reverse=True):
            try:
                out.append((folder, json.loads((folder / "manifest.json").read_text(encoding="utf8"))))
            except (OSError, ValueError):
                continue
    return out


def last_check():
    """The newest saved read-only check of this kit that fetched a result: (folder name, ready?, panel) or None. A check that stopped before
    the camera answered says nothing and is skipped. A check made with another kit does not count: its header is not this helper's."""
    for folder, man in sessions():
        res = man.get("results", {})
        f = (res.get("ct6", {}).get("result") or {}).get("s3")
        if res.get("which") in ("check", "dump") and f:       # a dump makes every check the check makes, and gives the same verdict
            current = HELPER_LABEL in f.get("header", "") and "ILCE-7RM5 4.00" in f.get("header", "")      # this kit's helper only
            return folder.name, current and bool(f.get("ready")) and not f.get("identity_differs"), f.get("panel")
    return None


def last_result_sha():
    """The SHA-256 of the result the newest session fetched: the runner deletes a result left on the RAM disk only if it has this hash."""
    for _, man in sessions():
        try:
            return man["results"]["ct6"]["result"]["sha256"]
        except (KeyError, TypeError):
            continue
    return None


def usb_state():
    r = subprocess.run([sys.executable, "-I", "-B", str(LISTER), "--list"], capture_output=True, text=True, encoding="utf8", errors="replace", cwd=str(LISTER.parent))
    import re
    m = re.search(r"libusb sees: (\d+) Sony mass-storage device\(s\).*?, (\d+) Sony service device\(s\)", r.stdout)
    if not m:
        return "other"
    return "drive" if int(m.group(1)) == 1 and int(m.group(2)) == 0 else "service" if int(m.group(2)) else "other"


def wait_for_drive(first, timeout=600):
    asked, end = False, time.time() + timeout
    while usb_state() != "drive":
        if not asked:
            say()
            if first:
                say("The camera is not showing as a USB drive. Turn it on, set %s, connect USB (USB Connection Mode: Mass Storage (MSC))." % STILL)
            else:
                say(">>> Unplug the USB cable from the camera and plug it in again.")
                say(">>> Do NOT power the camera off or pull the battery: that would leave the steps half done.")
            say("Waiting for the camera (Ctrl+C to stop) ...")
            asked = True
        if time.time() > end:
            return False
        time.sleep(2)
    return True


def wait_for_replug(timeout=900):
    """Wait until the camera has been unplugged and shows up as a USB drive again. False on timeout."""
    end = time.time() + timeout
    while usb_state() != "other":                    # still plugged in, as a drive or in service mode
        if time.time() > end:
            return False
        time.sleep(1)
    while usb_state() != "drive":
        if time.time() > end:
            return False
        time.sleep(2)
    return True


def movie_session(what):
    """The closing read-only session, taken in movie mode."""
    say()
    say("=" * 78)
    say("One more session, and it only READS: it records what the camera holds after the steps, for the report.")
    say(">>> 1. Unplug the USB cable.")
    say(">>> 2. Set %s." % MOVIE)
    say("       Look at the rear screen for ten seconds and remember it: a normal picture, or anything odd (a band, lines, colours, a")
    say("       black screen for a moment)? Compare the framing with what the test's text above says to expect.")
    say(">>> 3. Plug the USB cable in again, still in Movie (if the camera asks which USB mode, choose Mass Storage / MSC).")
    say(">>> Do NOT switch the camera off: that may remove the patch, and it would hide whether the camera restarted by itself.")
    say("Waiting for the unplug and the replug (Ctrl+C to stop; the patch stays applied either way) ...")
    if not wait_for_replug():
        say("The camera did not come back as a USB drive. The steps are applied all the same.")
        return
    cmd = [sys.executable, "-I", "-B", str(RUNNER), "dump", "--go", "--firmware-shown", FIRMWARE]
    clear = last_result_sha()
    if clear:
        cmd += ["--clear-result", clear]
    rc = subprocess.run(cmd).returncode
    which, f = step_outcome()
    say()
    if rc or which != "dump" or not f:
        say("The read-only session did not finish. The steps are applied all the same.")
        return
    rs = f.get("restart") or {}
    if rs.get("state") == "restarted":
        say("!" * 78)
        say("THE CAMERA RESTARTED BY ITSELF after the steps (a restart can take only a few seconds and is easy to miss). A restart of the")
        say("camera core returns the camera to stock, so the camera is now STOCK and what you saw after it was the stock picture.")
        for ln in a7r5_run.restart_lines(rs)[2:]:
            say(ln)
        say("This is a result, not a fault of the run: please send the newest folders in camera_private and say what the screen did")
        say("right after you set Movie (a few seconds of an odd picture, then black, then a normal picture is what a restart looks like).")
        say("!" * 78)
        say(">>> Unplug USB now. Nothing needs putting back: the restart already did that (the dump above shows what the camera holds).")
        return "restarted"
    if rs.get("state") == "no restart":
        say("No restart since the cold boot (kernel log and coprocessor log agree).")
    else:
        say("Whether the camera restarted is not known from this dump (%s)." % rs.get("state", "no log read"))
    if f.get("sensor_state"):
        say("The sensor sites now hold: %s." % f["sensor_state"])
    decoded = f.get("decoded") or {}
    w = (decoded.get("design_mode_windows") or {}).get("0x8c0")
    if w:
        say("The 4K 24p mode's stored record programs a %d-row window, band row %d (%s; stock 2672 rows from band row 248)." % (w["height"], w["band_row"], w["state"]))
    mc = decoded.get("matrix_window_cells")
    if mc:
        say("The sensor's window cells in the 4K setting: flags %s, start block %s, half height %s (%s; stock 4, 5, 28; full height 0, 0, 0)."
            % (mc["flags"], mc["start_block"], mc["half_height"], mc["state"]))
    sw = decoded.get("sensor_window_registers_now")
    if sw:
        say("The sensor's registers now: " + ", ".join("%s %d" % (k, v["shadow"]) for k, v in sw.items()) + " (what the sensor was last programmed with).")
    for ln in a7r5_run.panel_lines(f.get("panel")):
        say(ln)
    state = f.get("sensor_state") or ""
    if what == "test2" or state.endswith("(R5)") or state.startswith("test5"):
        say("(After test5, test2 or --real-rows the read-only check counts the two picture records as OTHER and says NOT READY: that is")
        say(" expected, they hold that step's bytes; the report names the design.)")
    say(">>> Unplug USB now.")


def step_outcome():
    for _, man in sessions():
        f = man.get("results", {}).get("ct6", {}).get("result", {}).get("s3")
        return (man.get("results", {}).get("which"), f) if f else (None, None)
    return None, None


def plan(a):
    """The steps of one run, in order."""
    steps = STEPS[a.what]
    if a.rate30:
        steps = tuple({"L19": "M19", "I19": "J19"}.get(k, k) for k in steps)
    if a.no_meta:
        steps = tuple("N19" if k == "L19" else k for k in steps)
    if a.no_si:
        steps = tuple(k for k in steps if k not in ("I19", "J19", "J20"))
    if a.real_rows:
        steps = tuple({"L5": "R5", "L6": "R6"}.get(k, k) for k in steps)
    if getattr(a, "full_window", False):            # C16 straight after L5/R5; C17 straight before L6/R6 (L6/R6 refuse while C16 is in place)
        out = []
        for k in steps:
            if k in ("L6", "R6"):
                out.append("C17")
            out.append(k)
            if k in ("L5", "R5"):
                out.append("C16")
        steps = tuple(out)
    if a.what in WHOLE and not a.no_screen:
        steps = steps + STEPS["screen"] if a.what == "apply" else STEPS["screen-putback"] + steps
    if getattr(a, "og60", False) and a.what in WHOLE:    # m5 after the sensor steps (after C16), o19 (+ h19) straight after the encoder step;
        out = []                                         # o20 straight before M20 (o20 refuses once M20 has run), h20 before o20, m6 before C17 / L6 / R6
        sensor_pb = next((k for k in steps if k in ("C17", "L6", "R6")), None)
        for k in steps:
            if k == "M20":                               # h20 (--hs422) before o20, which lists the row h19 changes
                out += ["h20", "o20"] if getattr(a, "hs422", False) else ["o20"]
            if k == sensor_pb:
                out.append("m6")
            out.append(k)
            if k in ("L19", "N19", "M19"):
                out += ["o19", "h19"] if getattr(a, "hs422", False) else ["o19"]
        if a.what == "apply":
            last_sensor = max(i for i, k in enumerate(out) if k in ("L5", "R5", "C16"))
            out.insert(last_sensor + 1, "m5")
        steps = tuple(out)
    if getattr(a, "dsq", False) and a.what in WHOLE:    # O37 after S16; O38 first in the put back
        steps = steps + STEPS["dsq-og"] if a.what == "apply" else STEPS["dsq-og-putback"] + steps
    if getattr(a, "xmlmeta", False) and a.what in WHOLE:   # K19 after the other open-gate steps (its own sites, in libmpr.so); K20 first in the put back
        steps = steps + STEPS["xmlmeta"] if a.what == "apply" else STEPS["xmlmeta-putback"] + steps
    if getattr(a, "codeclevel", False) and a.what in WHOLE:   # Q19 after K19 (its own sites, in libmpr.so); Q20 first in the put back
        steps = steps + STEPS["codeclevel"] if a.what == "apply" else STEPS["codeclevel-putback"] + steps
    if getattr(a, "hevc25p", False) and a.what in WHOLE:   # H37 after the other steps (before G37); H38 first in the put back (after G38)
        steps = steps + STEPS["hevc25p"] if a.what == "apply" else STEPS["hevc25p-putback"] + steps
    if getattr(a, "big6", False) and a.what in WHOLE:   # last in the apply (nothing depends on it), first in the put back
        steps = steps + STEPS["big6"] if a.what == "apply" else STEPS["big6-putback"] + steps
    if getattr(a, "shutter", False) and a.what in WHOLE:
        steps = steps + STEPS["shutter"] if a.what == "apply" else STEPS["shutter-putback"] + steps
    if getattr(a, "cineei", False) and a.what in WHOLE:
        steps = steps + STEPS["cineei"] if a.what == "apply" else STEPS["cineei-putback"] + steps
    return steps


# ------------------------------------------------------------ one USB session (one_session.py)

HELPER_LABEL = 'a7r5read_v1 '                  # the read-only helper last_check() accepts

NOT_READY_TEXT = b"a7r5read a7r5read_v1 check for ILCE-7RM5 4.00; read-only\n== summary\nVERDICT NOT READY (simulated)\n== done\n"
PANEL_4X3_TEXT = (a7r5_run.CANNED_CHECK % "check").replace("panel rear 3 viewfinder 2", "panel rear 2 viewfinder 2").encode()


def panel_ok(panel):
    """The screen step is for a 3:2 rear panel: (ok, text) from the panel-type line of a read-only check."""
    if not panel:
        return False, "the read-only check has no panel-type line: the screen step S16 is not sent. Run again with --no-screen"
    if panel.get("rear") != 3:
        return False, ("the rear panel reads type %s (%s), not 3 (3:2): the screen step S16 does not fit it and is not sent. Run again with "
                       "--no-screen, and please report this" % (panel.get("rear"), a7r5_run.PANEL_NAMES.get(panel.get("rear"), "unknown")))
    return True, "rear panel type 3 (3:2)"


def check_ready(facts, screen=False):
    """The read-only check as last_check() reads a saved one: this kit's helper, this camera's software, VERDICT READY; and, for a plan with
    the screen step, rear panel type 3. (ok, text)"""
    f = facts.get("s3") or {}
    head = f.get("header", "")
    current = HELPER_LABEL in head and "ILCE-7RM5 4.00" in head
    ok = bool(facts.get("header_ok")) and current and bool(f.get("ready")) and not f.get("identity_differs")
    if not ok:
        return False, "%s: nothing is written unless the read-only check says READY" % f.get("verdict", "no verdict line")
    if screen:
        pok, ptext = panel_ok(f.get("panel"))
        if not pok:
            return False, "%s, but %s. Nothing is written" % (f.get("verdict"), ptext)
        return True, "%s; %s" % (f.get("verdict"), ptext)
    return True, f.get("verdict", "VERDICT READY")


def one_session_plan(steps, applying):
    """The read-only check first for a run that writes (nothing is written unless it says READY), then the steps."""
    return (("check",) if applying else ()) + tuple(steps)


def kit_adapter(plan):
    import one_session as osn
    screen = "S16" in plan
    return osn, osn.KitAdapter(a7r5_run.R, a7r5_run.c, a7r5_run, check_ok=lambda facts: check_ready(facts, screen), name="a7r5_one_session_%dsteps" % len(plan))


def one_session_selftest(plan):
    """The whole plan as ONE session on the simulated camera (one_session.selftest). Nothing is sent to any device."""
    osn, ad = kit_adapter(plan)
    libs = osn.libraries(plan, ad)
    good, bad = osn.selftest(plan, libs, ad)
    if plan[0] == "check":                                         # this kit's gates: a check that does not allow the run stops before any write
        cases = [(NOT_READY_TEXT, "the read-only check says NOT READY: the session stops after it, no write step is sent")]
        if "S16" in plan:
            cases.append((PANEL_4X3_TEXT, "the read-only check says READY but reads rear panel type 2 (4:3): the session stops after it, no write step is sent (the screen step is for a 3:2 panel)"))
        for canned, text in cases:
            keep = a7r5_run.run_helper
            a7r5_run.run_helper = lambda data, canned=canned, keep=keep: (canned, "canned") if a7r5_run.WHICH == "check" else keep(data)   # use() puts it in the runner
            try:
                s, sim, stopped = osn.simulate(plan, libs, ad)
            finally:
                a7r5_run.run_helper = keep
            writes = [e["name"] for e in s.events if e["kind"] == "service_out"].count("SET_FILE2")
            (good if stopped and writes == 1 else bad).append(text)
    for line in good:
        say("PASS  one session: " + line)
    for line in bad:
        say("FAIL  one session: " + line)
    if bad:
        raise SystemExit("STOP: the one-session self-test failed. Nothing was sent to any device.")
    say("The %d steps in ONE session on the simulated camera: every check passed. Nothing was sent to any device." % len(plan))


def one_session_apply(what, plan, shown, applying):
    """Every step in ONE USB session: one wait for the camera, the read-only check first (a run that writes), no replug. Stops at the first
    step that is not done; a step whose undo did not complete always stops."""
    try:
        ready = wait_for_drive(True)
    except KeyboardInterrupt:
        ready = False
    if not ready:
        say()
        say("STOPPED: the camera did not show up as a USB drive. Nothing was sent.")
        raise SystemExit(1)
    osn, ad = kit_adapter(plan)
    libs = osn.libraries(plan, ad)
    say()
    say("All %d steps in ONE USB connection (no replug)%s. Each library is the pinned one; the session stops at the first step that is not"
        % (len(plan), ", the read-only check first" if plan[0] == "check" else ""))
    say("done. Before it, the whole plan runs on the simulated camera, and each library passes its own refusals and self-test.")
    import platform
    res = osn.run_live(plan, libs, ad, shown, first_clear=last_result_sha(),
                       record={"which": "one_session", "model": a7r5_run.MODEL, "what": what, "kit_version": KIT_VERSION, "kit_build": KIT_BUILD,
                               "pc": {"platform": platform.platform(), "python": sys.version.split()[0]}})
    rec = res.get("one_session") or {}
    for n, e in enumerate(rec.get("steps", []), 1):
        say("Step %d (%s): %s." % (n, e.get("step"), e.get("text")))
    if rec.get("done") == len(plan):
        return
    n = rec.get("stopped_at")
    say()
    say("STOPPED %s: %s." % ("at step %d (%s)" % (n, plan[n - 1]) if n else "before the first step", res.get("one_session_stop") or "see the lines above"))
    checked = plan[0] == "check" and rec.get("done", 0) >= 1
    written = rec.get("done", 0) - (1 if checked else 0)          # write steps that passed
    if plan[0] == "check" and not checked:
        say("The read-only check did not allow the run (or did not finish): NOTHING WAS WRITTEN. Its lines are above.")
        say("If it says NOT READY: start from a cold boot (battery out for 10 seconds) in %s, and run this again." % STILL)
        say("(If a state or test of this kit is applied in this power-on, the check says NOT READY: put it back, or pull the battery, first.)")
        say("If it says the rear panel is not type 3: run the same launcher's no-screen form (--no-screen), and report the panel line.")
    elif what in PB_CHECKS:
        say("The check (%s) did not say READY or APPLIED, or did not finish. It only reads: nothing was written. Its lines are above." % plan[0])
    elif written == 0:
        say("No step of this run was %s. To be sure of the camera's state: cold boot it (battery out for 10 seconds)." % ("applied" if applying or what in PB_APPLY else "put back"))
    else:
        say("Steps before it are %s, the rest are not. To be sure of the camera's state: cold boot it (battery out for 10 seconds)."
            % ("applied" if applying or what in PB_APPLY else "put back"))
        say("If the camera does not take a second library in one session, run this again after a cold boot with --replug.")
    ct6 = (rec.get("steps") or [{}])[-1].get("ct6") or {}
    if ct6.get("library_sent") and ct6.get("library_on_camera_after") is not False:
        say("This step's library may still be on the camera's service partition (a cold boot does not remove it). It is not loaded again")
        say("  by itself, and the next run of any launcher of this kit deletes it before doing anything else.")
    say("Please send the newest folders in camera_private.")
    raise SystemExit(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", nargs="?", choices=sorted(STEPS), help="what to run (--big6-only / --big6-putback stand for big6 / big6-putback)")
    ap.add_argument("--dry-run", action="store_true", help="show the steps and what each would send; nothing is sent")
    ap.add_argument("--no-screen", action="store_true", help="with apply or putback: without the screen step (S16 / S17)")
    ap.add_argument("--selftest", action="store_true", help="each step's self-test on the simulated camera, and the whole run as ONE simulated session; nothing is sent")
    ap.add_argument("--replug", action="store_true", help="the old way: each step in its own USB session, with an unplug and replug in between "
                                                          "(and the newest saved check_readonly must say READY first)")
    ap.add_argument("--movie-check", action="store_true", help="after apply, screen or a test: end with the read-only dump in movie mode (a second connection)")
    ap.add_argument("--no-movie-session", action="store_true", help="without the closing read-only session: the default (kept for old launchers)")
    ap.add_argument("--no-meta", action="store_true", help="with apply: the encoder step without the MP4 header heights (N19); the headers keep saying 3840x2160")
    ap.add_argument("--no-si", action="store_true", help="with apply or putback: without the XAVC S-I 4K step (I19 or J19 / J20)")
    ap.add_argument("--real-rows", action="store_true", help="with apply or putback: the real-rows sensor step (R5 / R6) instead of L5 / L6")
    ap.add_argument("--full-window", action="store_true",
                    help="with apply or putback: the full-height fine sensor window (C16 after the sensor step, C17 before its put back; "
                         "vwin_a7r5_v2). Implies --real-rows (R5 / R6) unless --no-real-rows")
    ap.add_argument("--no-real-rows", action="store_true", help="with --full-window: L5 / L6 instead of the default R5 / R6")
    ap.add_argument("--dsq", action="store_true", help="with apply: one more step after the screen step, the open-gate De-Squeeze Display "
                                                       "(O37, dsqmenu_v7_a7r5_v3og); with putback: its put back first (O38)")
    ap.add_argument("--cineei", action="store_true", help="also apply/put back Cine EI + Base ISO (bkclamp3 + ceiiso + cineei2)")
    ap.add_argument("--xmlmeta", action="store_true", help="with apply: one more step, the clip XML of an open-gate recording (Cxxxx M01.XML and its "
                                                           "copy in the MP4) says numOfVerticalLine 2560 and aspectRatio 3:2 (K19, xmlmeta_a7r5_v1); "
                                                           "with putback: its put back first (K20)")
    ap.add_argument("--codeclevel", action="store_true", help="with apply: one more step, the MP4 avcC / hvcC level of an open-gate recording is the "
                                                              "4K one (hvcC 5.0 instead of 4.1; Q19, codeclevel_a7r5_v1); with putback: its put back first (Q20)")
    ap.add_argument("--hevc25p", action="store_true", help="with apply: one more step, XAVC S 4K 4:2:2 10-bit records HEVC (on PAL: HEVC at 25p; with the "
                                                           "open gate 3840x2560 HEVC 25p) (H37, hevc25p_a7r5_v1); with putback: its put back first (H38)")
    ap.add_argument("--og60", action="store_true", help="with apply: the 4K 59.94p / 50p open gate as well (m5 after the sensor steps: mode 0x820 on the "
                                                        "3x3 full-height read, og60_a7r5_v6; o19 after the encoder step: ogfile2560_60p_a7r5_v1); "
                                                        "with putback: o20 before M20 and m6 before the sensor put back")
    ap.add_argument("--hs422", action="store_true", help="with --og60: the encoder memory XAVC HS 4K 4:2:2 10-bit needs at 59.94p / 50p "
                                                         "(h19 after o19, encmem_a7r5_v1); with putback: h20 before o20")
    ap.add_argument("--rate30", action="store_true", help="with apply: the encoder steps with 29.97p as well (M19 for L19, J19 for I19); the put back is the same either way")
    ap.add_argument("--big6", action="store_true", help="with apply: one more step at the end, Sony's HOME function on the movie custom keys (MENU > Setup > "
                                                        "Custom Key, movie), which opens the FX2's Big 6 Home Screen (G37, big6_a7r5_v1); with putback: its put back first (G38)")
    ap.add_argument("--big6-only", action="store_true", help="apply only the Big 6 step (G37; standalone or on top of an open-gate state)")
    ap.add_argument("--big6-putback", action="store_true", help="put back only the Big 6 step (G38)")
    ap.add_argument("--shutter", action="store_true", help="with apply: add Shutter Angle (SA37, shutterangle3_a7r5_v1, OFFLINE-EMULATED ONLY); "
                                                           "with putback: its put back first (SA38)")
    ap.add_argument("--shutter-only", action="store_true", help="apply only the Shutter Angle step (SA37, OFFLINE-EMULATED ONLY)")
    ap.add_argument("--shutter-putback", action="store_true", help="put back only the Shutter Angle step (SA38)")
    ap.add_argument("--cineei-only", action="store_true", help="apply Cine EI + Base ISO only (same as cineei)")
    ap.add_argument("--cineei-putback", action="store_true", help="put back Cine EI + Base ISO only (same as cineei-putback)")
    a = ap.parse_args()
    say("A7R V open gate kit %s (firmware %s): a7r5_apply.py %s" % (KIT_VERSION, FIRMWARE, " ".join(sys.argv[1:])))
    for line in CREDIT:                                 # Appropriate Legal Notices (GPL-3.0 section 0; NOTICE term 1b)
        say(line)
    if a.big6_only and a.big6_putback:
        raise SystemExit("--big6-only and --big6-putback do not go together. Nothing was sent.")
    if a.shutter_only and a.shutter_putback:
        raise SystemExit("--shutter-only and --shutter-putback do not go together. Nothing was sent.")
    if a.cineei_only:
        a.what = "cineei"
    if a.cineei_putback:
        a.what = "cineei-putback"
    if a.big6_only or a.big6_putback:
        alone = "big6" if a.big6_only else "big6-putback"
        if a.what not in (None, alone):
            raise SystemExit("--%s runs the Big 6 step alone: it does not go with %s (use --big6 with apply or putback). Nothing was sent."
                             % ("big6-only" if a.big6_only else "big6-putback", a.what))
        a.what = alone
    if a.shutter_only or a.shutter_putback:
        alone = "shutter" if a.shutter_only else "shutter-putback"
        if a.what not in (None, alone):
            raise SystemExit("--%s runs the Shutter Angle step alone: it does not go with %s (use --shutter with apply or putback). Nothing was sent."
                             % ("shutter-only" if a.shutter_only else "shutter-putback", a.what))
        a.what = alone
    if a.what is None and a.selftest:
        a.what = "apply"
    if a.what is None:
        ap.error("say what to run: one of %s, or --big6-only / --big6-putback / --shutter-only / --shutter-putback" % ", ".join(sorted(STEPS)))
    if a.big6 and a.what not in WHOLE + ("big6", "big6-putback"):       # (with the Big 6 step alone the box changes nothing)
        raise SystemExit("--big6 goes with apply or putback (the Big 6 step alone: --big6-only or --big6-putback). Nothing was sent.")
    if a.shutter and a.what not in WHOLE + ("shutter", "shutter-putback"):
        raise SystemExit("--shutter goes with apply or putback (the Shutter Angle step alone: shutter / shutter-putback). Nothing was sent.")
    if a.movie_check and a.no_movie_session:
        raise SystemExit("--movie-check and --no-movie-session say opposite things. Nothing was sent.")
    whole = a.what in WHOLE
    if (a.no_screen or a.no_si) and not whole:
        raise SystemExit("--no-screen and --no-si go with apply or putback. Nothing was sent.")
    if a.real_rows and not whole:
        raise SystemExit("--real-rows goes with apply or putback (test2 is the real-rows test). Nothing was sent.")
    if a.full_window and not whole:
        raise SystemExit("--full-window goes with apply or putback (the window step alone: fullwin / fullwin-putback). Nothing was sent.")
    if a.xmlmeta and not whole:
        raise SystemExit("--xmlmeta goes with apply or putback (the clip-XML step alone: xmlmeta / xmlmeta-putback). Nothing was sent.")
    if a.xmlmeta and a.no_meta:
        raise SystemExit("--xmlmeta and --no-meta do not go together (--no-meta keeps the MP4 headers at 3840x2160). Nothing was sent.")
    if a.codeclevel and not whole:
        raise SystemExit("--codeclevel goes with apply or putback (the MP4 level step alone: codeclevel / codeclevel-putback). Nothing was sent.")
    if a.codeclevel and a.no_meta:
        raise SystemExit("--codeclevel and --no-meta do not go together (--no-meta keeps the MP4 headers at 3840x2160). Nothing was sent.")
    if a.hevc25p and not whole:
        raise SystemExit("--hevc25p goes with apply or putback (the HEVC 25p step alone: hevc25p / hevc25p-putback). Nothing was sent.")
    if a.og60 and not whole:
        raise SystemExit("--og60 goes with apply or putback (the 59.94p / 50p steps alone: og60 / og60-putback). Nothing was sent.")
    if a.hs422 and not (whole and a.og60):
        raise SystemExit("--hs422 goes with apply or putback and --og60 (the encoder memory step alone: hs422 / hs422-putback). Nothing was sent.")
    if a.dsq and not whole:
        raise SystemExit("--dsq goes with apply or putback (the De-Squeeze step alone: dsq-og / dsq-og-putback, or dsq on a stock gate). Nothing was sent.")
    if a.no_real_rows and (a.real_rows or not a.full_window):
        raise SystemExit("--no-real-rows goes with --full-window only (and not with --real-rows). Nothing was sent.")
    if a.full_window and not a.no_real_rows:        # R5 + C16 is the combination run on the body (the first scaler makes 4336x2560)
        a.real_rows = True
    if (a.no_meta or a.rate30) and a.what != "apply":
        raise SystemExit("--no-meta and --rate30 go with apply (the put back puts back every encoder version). Nothing was sent.")
    if a.no_meta and a.rate30:
        raise SystemExit("--no-meta and --rate30 do not go together (the 29.97p encoder step has the MP4 header heights). Nothing was sent.")
    steps = plan(a)
    applying = a.what in APPLYING
    for k in steps:                                  # every library must be the pinned one before anything starts
        name, sha, _ = a7r5_run.WRITE_STEPS[k]
        p = a7r5_run.S3 / name
        if not p.is_file() or c.sha256(p.read_bytes()) != sha:
            raise SystemExit("%s is missing or is not the pinned build. Nothing was sent." % name)
    movie = applying and a.movie_check
    oplan = one_session_plan(steps, applying)          # (plan() is this script's step list)
    say("A7R V 4.00, %s: %d steps, %s" % (a.what, len(steps), "one USB session per step, with a replug in between" if a.replug else
                                         "all in ONE USB session" + (", after the read-only check in the same session" if applying else "")))
    if not a.replug and applying:
        say("  0. check  %s  (library %s...)" % ("the read-only check: nothing is written unless it says VERDICT READY"
                                                 + (" and reads rear panel type 3 (3:2: the screen step)" if "S16" in steps else ""), a7r5_run.PINS["check"][1][:16]))
    for n, k in enumerate(steps, 1):
        say("  %d. %s  %s  (library %s...)" % (n, k, a7r5_run.WRITE_STEPS[k][2], a7r5_run.WRITE_STEPS[k][1][:16]))
    if a.what == "big6" or (a.big6 and a.what == "apply"):
        for line in BIG6_NOTES:
            say("     " + line)
    if a.what == "shutter" or (a.shutter and a.what == "apply"):
        for line in SHUTTER_NOTES:
            say("     " + line)
    if a.what == "hevc25p" or (a.hevc25p and a.what == "apply"):
        for line in HEVC25P_NOTES:
            say("     " + line)
    if a.what == "og60" or (a.og60 and a.what == "apply"):
        for line in OG60_NOTES:
            say("     " + line)
    if a.what == "hs422" or (a.hs422 and a.what == "apply"):
        for line in HS422_NOTES:
            say("     " + line)
    if movie:
        say("  then one read-only session (dump) in Movie: it records the state for the report. Nothing is written in it.")
    elif a.movie_check:
        say("  (--movie-check goes with apply, screen or a test: there is no closing session after %s)" % a.what)
    if a.dry_run or a.selftest:
        mode = "--selftest" if a.selftest else "--dry-run"
        for k in (oplan if not a.replug else steps):
            say()
            say("--- %s, %s:" % (k, "its self-test on the simulated camera" if a.selftest else "what the session would send"))
            r = subprocess.run([sys.executable, "-I", "-B", str(RUNNER), k, mode], capture_output=True, text=True, encoding="utf8", errors="replace")
            out = (r.stdout.rstrip() or r.stderr.rstrip()).splitlines()
            say("\n".join(out[-4:] if a.selftest else out))
            if r.returncode or (a.selftest and not any("all checks passed" in x for x in out)):
                raise SystemExit("STOP: %s's %s failed:\n%s" % (k, mode, (r.stderr or r.stdout)[-1200:]))
        if not a.replug:
            say()
            one_session_selftest(oplan)
        say()
        say("Self-test only: nothing was sent to any device." if a.selftest else "Dry run only: nothing was sent to any device.")
        return
    chk = last_check()
    if a.replug and applying:                        # in one session the check runs first in the same connection instead
        if chk is None or not chk[1]:
            raise SystemExit("The newest saved read-only check of this kit %s. Run check_readonly first and get VERDICT READY. Nothing was sent."
                             % ("does not exist" if chk is None else "(%s) does not say READY" % chk[0]))
        if "S16" in steps:
            pok, ptext = panel_ok(chk[2])
            if not pok:
                raise SystemExit("The newest saved read-only check (%s): %s. Nothing was sent." % (chk[0], ptext))
    say()
    if a.what == "big6-check":
        say("This only READS: G36 reports what the three Big 6 sites and their guards in appFw.so hold now. Nothing is written.")
    elif a.what == "shutter-check":
        say("This only READS: SA36 reports what the Shutter Angle cave and hook sites in appFw.so hold now. Nothing is written.")
    elif a.what == "hevc25p-check":
        say("This only READS: H36 reports what the two HEVC 25p code words and their guards in appFw.so hold now. Nothing is written.")
    elif a.what in PB_CHECKS:
        say("This only READS: %s reports what the De-Squeeze sites, guards, pointers and menu-tree links in appFw.so hold now. Nothing is written." % steps[0])
    else:
        say("This WRITES into the running camera's memory (not its firmware, not its settings).")
    if a.what in ("shutter", "shutter-putback"):
        say("The Shutter Angle step alone (%s): %s" % (steps[0], SHUTTER_STATUS))
        say("  Checks its own guards and sites in appFw.so and writes nothing unless every guard matches.")
    if a.what in ("big6", "big6-putback"):
        say("The Big 6 step alone (%s): no open-gate read-only check first; the library checks its own sites and guards and refuses,"
            % ("G37" if a.what == "big6" else "G38"))
        say("  writing nothing, unless every guard holds the firmware file's bytes. " + BIG6_STATUS)
        if a.what == "big6-putback":
            say("  A key already set to HOME keeps that setting and still opens the Big 6 screen; set it to another function to stop it.")
    if a.what in OG60:
        say("The 59.94p / 50p steps alone (%s): no open-gate read-only check first, so they go on top of an applied open gate. m5 / m6 check"
            % ", ".join(steps))
        say("  every table span and the stored record of 0x820 and refuse, writing nothing, unless each holds the firmware's bytes (or, to put")
        say("  back, the design's); o19 / o20 refuse unless an encoder step (L19, N19 or M19) is applied. On their own these two steps have")
        say("  not run on an A7R V: they ran inside apply --full-window --dsq --xmlmeta --codeclevel --og60 --hs422 (open_gate_60p_apply).")
    if a.what in HS422:
        say("The encoder memory step alone (%s): no open-gate read-only check first, so it goes on top of an applied open gate. It checks its one"
            % steps[0])
        say("  word and the row around it and refuses, writing nothing, unless an encoder step (L19, N19 or M19) is applied. On its own it has")
        say("  not run on an A7R V: it ran inside apply --full-window --dsq --xmlmeta --codeclevel --og60 --hs422 (open_gate_60p_apply).")
    if a.what in ("hevc25p", "hevc25p-putback"):
        say("The HEVC 25p step alone (%s): no open-gate read-only check first, so it also goes on top of an applied open gate; the library"
            % steps[0])
        say("  checks its 9 guards and both sites and refuses, writing nothing, unless each holds the firmware file's bytes (or, to put back,")
        say("  the design's). " + HEVC25P_STATUS)
    if a.what in ("dsq", "dsq-putback", "dsq-og", "dsq-og-putback"):
        say("The De-Squeeze step alone (%s): no open-gate read-only check first, so dsq-og also goes on top of an applied open gate; the"
            % steps[0])
        say("  library checks its own guards and every site and refuses, writing nothing, unless each holds the firmware file's bytes (or, to")
        say("  put back, the design's). " + DSQ_STATUS)
        say("  Never switch between dsq and dsq-og in one power-on: put one back, or cold boot, before the other.")
    if applying:
        own = tuple(k for k in steps if k not in ("check", "G37", "G38"))
        untested = [k for k in steps if k != "check" and k not in RAN_ON_BODY]
        if own == OG60_RUN:
            say("This run (%s) has run on an A7R V 4.00 as it is (2026-12-16 / 17: applied and recorded with; put back by a cold boot)."
                % ", ".join(own))
            say("  Tested there: XAVC HS 4K 4:2:2 10-bit 200M at 59.94p (NTSC). Other formats, bit rates and 50p have not run in it yet.")
        elif not own or own in RAN_ON_BODY_RUNS:
            say("This run (%s) has run on an A7R V 4.00 as it is (2026-12-08/09: the open_gate_full package, applied, recorded"
                % ", ".join(k for k in steps if k != "check"))
            say("  with and put back). Tested there: %s. Other formats and frame rates have not run yet."
                % ("XAVC S 4K at 25p on a camera set to PAL" if ("H37" in own or "H38" in own) else "XAVC HS 4K at 23.98p"))
        else:
            if untested:
                say("NOT YET RUN ON AN A7R V: %s. These were checked against the A7R V's own firmware code and tables in emulation only."
                    % ", ".join(untested))
            else:
                say("NOT YET RUN ON AN A7R V IN THIS COMBINATION (%s): each of these steps has run, but only inside open_gate_full"
                    % ", ".join(own))
                say("  (R5 only together with C16). This combination was checked in emulation only.")
            say("  What has run on an A7R V 4.00: open_gate_full (R5, C16, L16, L19, I19, S16, O37 and its put back), with --xmlmeta,")
            say("  --codeclevel and --hevc25p, De-Squeeze, Big 6 and HEVC 25p on their own; and with --og60 --hs422 (4K 59.94p).")
            say("  The same method works on the A7 IV, A7S III and FX3. Possible outcomes are listed in README.md.")
        if a.what in ("apply", "test1", "test2", "test5") and not a.full_window:
            say("  No stock mode of this sensor reads its 2x2-binned movie mode at full height. On the A1 and A1 II (a different sensor) the")
            say("  same kind of change made the camera core restart itself in Movie. The --full-window apply (R5 + C16) ran on an A7R V")
            say("  without a restart; this one has not run: run test0, then test5, first if you have not, and report them. A restart is")
            say("  harmless (memory only: the camera comes back stock).")
        if a.full_window:
            say("  --full-window: the sensor reads its whole height through the fine vertical window (C16, start 73, size 1595), with real rows")
            say("  (R5: the first scaler makes 4336x2560) unless --no-real-rows. Run on an A7R V 4.00: 3840x2560 files with the whole 3:2")
            say("  sensor and no band. A later read-only check says NOT READY (the sensor tables are not the plain open gate's): expected.")
        elif a.real_rows:
            say("  --real-rows: the first scaler makes a 4336x2560 picture. Try it only after the default (squeezed) apply has worked on your camera.")
        if a.xmlmeta:
            say("  --xmlmeta: the clip XML of a new open-gate recording (Cxxxx M01.XML and its copy in the MP4) says numOfVerticalLine 2560 and")
            say("  aspectRatio 3:2 (stock: 2160 and 16:9). The codec name in that XML and MEDIAPRO.XML's aspect are not changed. A stock")
            say("  camera reads 3:2 as no aspect and plays the clip (run on an A7R V 4.00 with the same header, 2026-12-08).")
        if a.codeclevel:
            say("  --codeclevel: the MP4 codec level (hvcC / avcC) of a new open-gate recording is the 4K one: HEVC 5.0 (5.1 at 50/60p)")
            say("  instead of 4.1, as the bitstream's own SPS says; AVC 5.1 (5.2) instead of 4.0. A label only: the picture is not changed.")
            say("  Ran on an A7R V 4.00 (2026-12-09): hvcC 5.0 / avcC 5.1 on open-gate clips; stock sizes checked in emulation only.")
        if a.rate30:
            say("  --rate30: the encoder steps cover 29.97p as well as 23.98p and 25p. Not run on an A7R V yet (only 23.98p has).")
        if a.hevc25p:
            say("  --hevc25p: XAVC S 4K 4:2:2 10-bit records HEVC (XAVC HS) instead of AVC: on a camera set to PAL, XAVC S 4K 25p 4:2:2 gives")
            say("  3840x2560 HEVC 25p. Ran on an A7R V 4.00 set to PAL (2026-12-09).")
        if a.og60:
            say("  --og60: 4K 59.94p / 50p reads the whole sensor 3x3-binned (3168x2112) and records 3840x2560. " + OG60_STATUS)
        if a.hs422:
            say("  --hs422: the larger encoder block for XAVC HS 4K 4:2:2 10-bit at 59.94p / 50p. " + HS422_STATUS)
        if a.og60:
            say("  A restart of the camera core in Movie at 59.94p / 50p is possible (harmless: memory only, the camera comes back stock);")
            say("  report it if it happens, and when (on entering 4K 59.94p in live view, or on REC).")
    elif a.what not in PB_ALONE:
        say("It has to follow an apply or a test of this kit (with the same --real-rows choice; the encoder and screen steps put back whatever was applied).")
        if a.full_window:
            say("  With --full-window this puts back C17 and %s (an apply made with --no-real-rows needs --no-real-rows here too)."
                % ("R6" if a.real_rows else "L6"))
    say("A cold boot (battery out for 10 seconds) returns the camera to stock. The power switch alone does not on the A7R V (it suspends:")
    say("the encoder steps stay applied), so KEEP THE CAMERA SWITCHED ON from now until the script says it is finished.")
    if a.what in ("apply", "test0", "test1", "test2", "test5"):
        say("SteadyShot: set it to OFF for every test (and say so in your report if you also try Active).")
        say("Before you go on: %s, a charged battery," % STILL)
        say("and a camera that was cold booted and has not been in Movie or S&Q since. (If it starts in Movie: set the dial to Still,")
        say("pull the battery for 10 seconds, put it back and switch on: it starts in stills.)")
        say("(If the open-gate state is already applied in this power-on, its steps will say NOTHING TO DO: that is fine.)")
    else:
        say("Before you go on: a charged battery, and %s." % STILL)
    if input("Firmware version in the camera's menu: ").strip() != FIRMWARE:
        raise SystemExit("Not %s. Nothing was sent." % FIRMWARE)
    if input("Type YES to %s: " % ("run the read-only check" if a.what in PB_CHECKS else "write to the camera's memory")).strip() != "YES":
        raise SystemExit("Not confirmed. Nothing was sent.")
    if not a.replug:
        one_session_apply(a.what, oplan, FIRMWARE, applying)
    for n, k in enumerate(steps if a.replug else (), 1):
        if not wait_for_drive(n == 1):
            raise SystemExit("The camera did not show up as a USB drive. Stopped before step %d (%s)." % (n, k))
        say()
        say("=" * 78)
        say("Step %d of %d: %s, %s" % (n, len(steps), k, a7r5_run.WRITE_STEPS[k][2]))
        cmd = [sys.executable, "-I", "-B", str(RUNNER), k, "--go", "--writes-memory", "--firmware-shown", FIRMWARE]
        clear = last_result_sha()
        if clear:
            cmd += ["--clear-result", clear]
        rc = subprocess.run(cmd).returncode
        which, f = step_outcome()
        if rc or which != k or not f or not f.get("ok"):
            say()
            say("STOPPED at step %d (%s): %s" % (n, k, "the session did not finish" if rc or which != k or not f else "outcome " + f["outcome"]))
            say("Steps before it are %s. To be sure of the camera's state: cold boot it (battery out for 10 seconds)." % ("applied" if applying else "put back"))
            say("Please send the newest folders in camera_private.")
            raise SystemExit(1)
    say()
    say("All %d steps passed (%s)." % (len(steps), a.what))
    if a.what == "test0":
        say("test0: only the sensor's window registers are at full height; the picture records and every other table are stock.")
        say("  Set MOVIE (XAVC HS 4K or XAVC S 4K, 24p or 25p, full frame, SteadyShot OFF) and compare the framing with the stock view of the")
        say("  same scene (tripod):")
        say("  MOVED (expected): a normal 16:9 picture with clearly MORE visible above (about 9% of the picture height) and less below")
        say("     -> the sensor reads its full height in this mode. Go on to test5.")
        say("  SAME: exactly the stock framing -> the sensor does not read beyond its 16:9 band in this setting.")
        say("  Also report any restart, purple or black band. To put test0 back: test0_putback, or a cold boot.")
    if a.what == "test5":
        say("test5: the full-height sensor step, with the stock-size picture taken from the BOTTOM of the frame (everything else stock).")
        say("  Set MOVIE (XAVC HS 4K or XAVC S 4K, 24p or 25p, full frame, SteadyShot OFF) and compare with the stock view of the same scene")
        say("  (tripod), looking at the BOTTOM edge of the picture:")
        say("  A) a normal 16:9 picture framed about 9% LOWER than stock (more visible below, less above), no band, no restart")
        say("     -> rows below the stock band reach the camera core: the open gate can work on the A7R V. Go on to open_gate_apply.")
        say("  B) a purple or black band at the bottom (about 18% of the height) and/or a restart (a black screen for a few seconds)")
        say("     -> those rows do not arrive (what the A1 and A1 II did).")
        say("  Report A or B (a photo of the screen helps) and whether a 10-second recording works. Stripes or a colour cast in the extra")
        say("  rows are possible (the sensor's fixed-row corrections are stock); report them, they are not the question here.")
        say("  To put test5 back: test5_putback, or a cold boot (battery out for 10 seconds).")
    if a.what in ("test1", "test2"):
        say("%s: only the sensor step is applied. In Movie (XAVC HS 4K or XAVC S 4K, 24p or 25p, full frame), with SteadyShot OFF, look at the rear screen:" % a.what)
        if a.what == "test1":
            say("  EXPECTED if the sensor delivers the full height: the WHOLE 3:2 sensor picture squeezed into the 16:9 view (things look about")
            say("  16% shorter), no purple or black band at the bottom, no restart; a recording is a 3840x2160 file squeezed the same way.")
        else:
            say("  EXPECTED if the sensor delivers the full height: a 16:9 picture from the taller first-scaler picture (what exactly the")
            say("  second scaler takes without the output-size step is not known), no purple or black band at the bottom, no restart.")
        say("  A purple/black band at the bottom or a restart: report it (and whether it happened before or at recording).")
        say("  To put it back: open_gate_putback%s, or a cold boot." % (" with --real-rows (open_gate_putback_real_rows)" if a.what == "test2" else ""))
    if a.what == "apply":
        if a.no_meta:
            say("The files' MP4 headers say 3840x2160 (--no-meta): editors may open them squeezed; a remux to 3840x2560 fixes that.")
        else:
            say("The files' MP4 headers (tkhd, stsd, Sony's PROF) now say 3840x2560: editors should open them at 3:2 without a remux.")
            say("  Sony's XML (in the file and the sidecar) still says 3840x2160, 16:9.")
        say("8K (7680x4320) CANNOT RECORD while this is applied (the encoder step gives the 8K class the 4K memory): do not try it. Put the kit")
        say("  back, or restart the camera from a cold boot, for 8K.")
        say("In-camera playback of the 3840x2560 clips is EXPECTED to work (the A7R V's playback code is the A7 IV's, which plays them), but")
        say("  it was never shown on an A7R V: try ONE clip, and if the camera says it cannot display it, do not retry; check clips on a computer.")
    if "G37" in steps:
        say("The Big 6 step: MENU > Setup > Custom Key (movie), set a key (any; C3 is free on this kit) to HOME. In movie that key opens")
        say("  Sony's Big 6 Home Screen; the same key, or the dial on stills, leaves it. Ran on an A7R V: works.")
        say("  big6_putback, or a cold boot (battery out for 10 seconds), takes HOME off the key lists. A key already set to HOME keeps it")
        say("  and still opens the Big 6 screen; set it to another function to stop that.")
    if "G38" in steps:
        say("The Big 6 step is put back: HOME has left the movie custom-key lists.")
    if "H37" in steps:
        say("The HEVC 25p step: set File Format XAVC S 4K and its 4:2:2 10-bit setting (25p on a camera set to PAL), and record: the file")
        say("  is HEVC (XAVC HS) at the menu's bit rate. Please report: whether REC starts and stops with one press, and send the clip's MP4")
        say("  and XML (or ffprobe's codec line). If the camera refuses to record at some frame rate or bit rate, say which; put it back")
        say("  (hevc25p-putback, or a cold boot) and that setting records AVC again.")
    if "H38" in steps:
        say("The HEVC 25p step is put back: XAVC S 4K records AVC again.")
    if "m5" in steps:
        say("The 59.94p / 50p open gate: applied with the dial ON STILL, the 4K 59.94p format already set. Switch to Movie and change NO setting.")
        say("  Check the live view: the whole 3:2 sensor (taller than 16:9, full width)? If it looks like stock 16:9 4K, the camera has already")
        say("  restarted: report that, do not record. Then record. Please report any restart (and when: on entering Movie, after some seconds,")
        say("  on REC), banding, a seam down the middle, stripes or flicker, and send the clip's MP4 and XML. Use only the settings named above")
        say("  and the open gate's own until it is put back (og60-putback, the putback with --og60, or a cold boot).")
    if "h19" in steps:
        say("The encoder memory step: it is for XAVC HS 4K 59.94p 4:2:2 10-bit, set BEFORE the apply. Please report whether REC started, whether")
        say("  the recording kept running and stopped normally, and send the clip's MP4 and XML (dropped or repeated frames are what to look for).")
    if "h20" in steps:
        say("The encoder memory step is put back: do not record XAVC HS 4K 4:2:2 10-bit at 59.94p / 50p with the open gate.")
    if "m6" in steps:
        say("The 59.94p / 50p open gate is put back: 4K 59.94p / 50p reads its stock 16:9 band again.")
    if a.what == "hevc25p-check":
        f = step_outcome()[1] or {}
        say("The HEVC 25p sites: %s." % (f.get("outcome_line") or "see the lines above"))
    if a.what == "big6-check":
        f = step_outcome()[1] or {}
        say("The Big 6 sites: %s." % (f.get("outcome_line") or "see the lines above"))
    if "A37" in steps or "O37" in steps:
        say("The De-Squeeze step: MENU > Setup > Display Option > De-Squeeze Display, then pick the lens ratio (nine ratios).")
        say("  THE PREVIEW: in Movie, cover the eye sensor (by the viewfinder) for a moment after picking a ratio: the rear screen is set up")
        say("  again and then shows the picture unsqueezed. Display only: the recording is NOT changed (desqueeze in post).")
        say("  To put it back: %s, or a cold boot (battery out for 10 seconds)."
            % ("desqueeze_putback" if "A37" in steps else "open_gate_full_putback (or dsq-og-putback)"))
    if "A38" in steps or "O38" in steps:
        say("The De-Squeeze step is put back: De-Squeeze Display has left the menu.")
    if a.what in ("dsq-check", "dsq-og-check"):
        f = step_outcome()[1] or {}
        say("The De-Squeeze sites: %s." % (f.get("outcome_line") or "see the lines above"))
    if "SA37" in steps:
        say("The Shutter Angle step (SA37): " + SHUTTER_STATUS)
    if "SA38" in steps:
        say("The Shutter Angle step (SA38) is put back: appFw.so sites restored to stock.")
    if a.what == "shutter-check":
        f = step_outcome()[1] or {}
        say("The Shutter Angle sites: %s." % (f.get("outcome_line") or "see the lines above"))
    if a.what in ("apply", "screen") and "S16" in steps:
        say("The screen step: in Movie the rear screen should now show the whole picture over the 3:2 panel, with the focus frames in the")
        say("  right places. A circle should look round. The viewfinder is NOT changed: it shows the picture squeezed into 16:9.")
        say("  While it is applied every 16:9 picture on the rear screen is stretched to 3:2 (other movie formats, 16:9 playback).")
        say("  Please report: the rear screen (a photo of something round helps) and whether the focus frames and touch focus sit right.")
    if applying:
        say("Watch the screen when you set Movie: a restart of the camera core (an odd or black picture for a few seconds, then the normal")
        say("  one) returns the camera to stock. The closing session (--movie-check, or dump_info) reads the logs and says whether one happened.")
        if not movie:
            say(">>> BEFORE you unplug: set %s. Then unplug USB." % MOVIE)
            say("  To find out afterwards whether the camera restarted: run dump_info before you switch it off.")
        elif movie_session(a.what) == "restarted":
            return
        say()
        if a.what == "apply":
            if a.rate30:
                say("Use only XAVC HS 4K, XAVC S 4K or XAVC S-I 4K, full frame, at 24p (23.98p) or 30p (29.97p), or 25p on a PAL camera, while it is applied.")
            else:
                say("Use only XAVC HS 4K, XAVC S 4K or XAVC S-I 4K, full frame, at 24p (23.98p) on an NTSC camera or 25p on a PAL camera, while it is")
                say("  applied. 29.97p (30p) WILL NOT RECORD CORRECTLY: it shares the sensor's tall window and its picture records, but its encoder")
                say("  is not set up (open_gate_apply_rate30 sets it up as well).")
            say("  Do not use 8K, 50p/60p, 100p/120p, S&Q, APS-C S35 Shooting or Proxy Recording.")
        else:
            say("While a test is applied use only full-frame 4K at 24p (23.98p), or 25p on a PAL camera; put it back (or cold boot) before anything else.")
        say("If the camera stops or restarts later: do NOT pull the battery or switch it off. Replug USB and run dump_info (it reads the logs")
        say("  that say why), then send camera_private.")
        say("To return to stock: battery out for 10 seconds.")
    say("(A7R V open gate kit %s, a7r5_apply.py %s: finished)" % (KIT_VERSION, a.what))


if __name__ == "__main__":
    main()
