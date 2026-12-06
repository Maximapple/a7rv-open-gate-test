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
  python a7r5_apply.py dsq | dsq-putback | dsq-check  [--dry-run]                  (De-Squeeze Display: A37 / A38 / A36)
  python a7r5_apply.py dsq-og | dsq-og-putback | dsq-og-check  [--dry-run]         (De-Squeeze Display for the open gate: O37 / O38 / O36)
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
dump itself. It says whether the steps are still in place and, if the camera restarted by itself, shows its crash record (kernel log, coprocessor
log); it also reads what the two stored records program (the window), the register matrix's window cells, the resize view, the panel types and the
screen state. Nothing is written in that session.

WHAT DONE IS WORTH (kit 0.4, 2026-12-24; found with zve10ii-open-gate-test issue 17): every place was written, and read back from the camera, in
that USB session. It holds until the camera restarts: then the steps are gone. A camera that restarts by itself leaves USB and comes back, which
looks like an unplug from here if it is away for GONE seconds or more. So the texts say to run dump_info before the camera is switched off or the
battery comes out: its last lines tell the two apart. The sentences stand in what_it_says.py.

Rules it keeps:
- It writes only after the read-only check of this kit says VERDICT READY: in the same session (the default), or, with --replug, the
  newest saved check_readonly.
- The screen step S16 is sent only if that check reads rear panel type 3 (3:2). Any other value stops the run before anything is written,
  with the line to use --no-screen.
- It stops at the first step that does not end in DONE or NOTHING TO DO, and says what state that leaves.
- Each step is one pinned library; the runner (a7r5_run.py) refuses any other bytes (in one session: each write must be that step's
  pinned library, in the planned order).
Nothing is written to a firmware file or to the camera's settings. What is written lives in the running camera's memory. A cold boot
(battery out for 10 seconds) removes it; so does a restart of the camera core. Whether the power switch alone removes it on the A7R V is
not known (on the A1 it did, on the A7 IV it does not): keep the camera switched on from the first step to the last.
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
import what_it_says  # noqa: E402

FIRMWARE = a7r5_run.FIRMWARE
KIT_NAME, KIT_VERSION, KIT_BUILD = c.KIT_NAME, c.KIT_VERSION, c.KIT_BUILD   # "0.4": shown by every launcher and by this script's first lines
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
         # the full-height fine window alone (on top of an applied open gate; it rides apply/putback as --full-window)
         "fullwin": ("C16",), "fullwin-putback": ("C17",),
         # Non-InfoLITHIUM battery % + caution bypass (battpct_a7r5_v1; OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE)
         "battpct": ("P37",), "battpct-putback": ("P38",), "battpct-check": ("P36",),
         # Focus Magnifier during Bright Monitoring (brightmag_a7r5_v1; OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE)
         "brightmag": ("F37",), "brightmag-putback": ("F38",), "brightmag-check": ("F36",),
         # Video Noise Reduction Off suite (nroff_a7r5_v1; OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE)
         "nr-off": ("W16", "Y16"), "nr-putback": ("Y17", "W17")}
BIG6 = ("big6", "big6-putback", "big6-check")
DSQ = ("dsq", "dsq-putback", "dsq-check", "dsq-og", "dsq-og-putback", "dsq-og-check")
BATTPCT = ("battpct", "battpct-putback", "battpct-check")
BRIGHTMAG = ("brightmag", "brightmag-putback", "brightmag-check")
NR_STATES = ("nr-off", "nr-putback")
BATTPCT_NOTES = [
    "Non-InfoLITHIUM battery percentage display + caution #0x462 bypass (16 sites + 8 guards in appFw.so; P37).",
    "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE. A cold boot (battery out for 10 seconds) restores stock.",
]
BRIGHTMAG_NOTES = [
    "Focus Magnifier enabled during Bright Monitoring (A7R V model_idx=2 table entry 0x37273a0 + 6 guards in appFw.so; F37).",
    "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE. A cold boot (battery out for 10 seconds) restores stock.",
]
NR_NOTES = [
    "Video NR Off levers in cpapp-b.bin .text (< 0xbf0000): temporal 3DNR (W16/W17), spatial NR (Y16/Y17), LIM28 (U16/U17), spatial+LIM28 (Z16/Z17).",
    "OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE. A cold boot (battery out for 10 seconds) restores stock.",
]


def nr_steps(applying, nr_off, nrv_off, nrs_off, lim28_off, standalone=False):
    """Noise-reduction steps in apply (16) or put-back (17, reversed) order; spatial + LIM28 share Z16/Z17."""
    any_flag = nr_off or nrv_off or nrs_off or lim28_off
    nrv = nrv_off or nr_off or (standalone and not any_flag)
    nrs = nrs_off or nr_off or (standalone and not any_flag)
    lim = lim28_off
    seq = (("W16",) if nrv else ()) + (("Z16",) if (nrs and lim) else ("Y16",) if nrs else ("U16",) if lim else ())
    return seq if applying else tuple(k[:-2] + "17" for k in reversed(seq))


PB_ALONE = BIG6 + DSQ + BATTPCT + BRIGHTMAG      # level 36/37/38 steps alone: no open-gate read-only check first (the library guards itself)
PB_CHECKS = ("big6-check", "dsq-check", "dsq-og-check", "battpct-check", "brightmag-check")
PB_APPLY = ("big6", "dsq", "dsq-og", "battpct", "brightmag")
DSQ_STATUS = ("Run on an A7R V 4.00 (2026-12-09): applied, used (menu, all nine ratios, preview) and put back; dsq-og the same inside "
              "apply/putback --full-window --dsq.")
BIG6_STATUS = ("Ran on an A7R V: works (as on an A7 IV).")
# Steps that have run on a physical A7R V 4.00 (README.md): the open_gate_full package and its put back (PR 6, 2026-12-08/09),
# De-Squeeze on the stock gate, and the Big 6 key. Every other step was checked in emulation only.
RAN_ON_BODY = frozenset(("R5", "C16", "L16", "L19", "I19", "S16", "O37",
                         "O38", "S17", "J20", "M20", "L17", "C17", "R6",
                         "A37", "A38", "G37"))
# The runs that ran as a whole (each step in context matters: R5 has only run together with C16). G37/G38 ride on any of them.
RAN_ON_BODY_RUNS = frozenset((("R5", "C16", "L16", "L19", "I19", "S16", "O37"),
                              ("O38", "S17", "J20", "M20", "L17", "C17", "R6"),
                              ("A37",), ("A38",), ("G37",)))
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


GONE = 8                                          # seconds in a row without the camera on USB that count as an unplug
AWAY = ("(A camera that restarts by itself leaves USB and comes back too. If that takes %d seconds or more, this goes on before you have unplugged "
        "anything, and the dump says so.)" % GONE)


def wait_for_replug(timeout=900, state=None, clock=time):
    """Wait until the cable was out (no camera on USB for GONE seconds in a row) and the camera shows up as a USB drive again. False on
    timeout. When a session ends, the camera leaves USB by itself and is back as a drive within 1 to 3 seconds: that is not a replug. A camera that
    restarts by itself leaves USB and comes back too; when that takes longer it looks like a replug, and the dump tells the two apart."""
    state = state or usb_state
    end, since, out = clock.time() + timeout, None, False
    while clock.time() <= end:
        seen = state()
        if seen == "other":
            since = clock.time() if since is None else since
            out = out or clock.time() - since >= GONE
        elif seen == "drive" and out:
            return True
        elif since is not None and not out:
            since = None
            say("(The camera is back on USB after a moment. After a session it does that by itself, and a camera that restarts does it too: the closing check will")
            say(" say so. Still waiting: unplug the cable and leave it out while you look.)")
        clock.sleep(1)
    return False


class FakeBus:
    """A clock and a USB bus that play a list of (seconds, state): the offline check of wait_for_replug()."""

    def __init__(self, *script):
        self.now, self.script = 0.0, script

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def state(self):
        end = 0
        for seconds, seen in self.script:
            end += seconds
            if self.now < end:
                return seen
        return self.script[-1][1]


def replug_selftest():
    global say
    keep, said = say, []
    say = lambda text="": said.append(text)
    cases = []
    try:
        own = ((2, "service"), (3, "other"))                  # the end of a session: testers' A1, A1 II and A9 III were away for 0.8 to 3.1 s
        bus = FakeBus(*own, (999, "drive"))
        cases.append((not wait_for_replug(60, bus.state, bus) and len(said) == 2, "the camera's own re-connect after a session is not taken for a replug"))
        bus = FakeBus(*own, (10, "drive"), (20, "other"), (999, "drive"))
        cases.append((wait_for_replug(60, bus.state, bus) and bus.now >= 35, "a real unplug and replug after it is"))
        bus = FakeBus((1, "service"), (30, "other"), (999, "drive"))
        cases.append((wait_for_replug(60, bus.state, bus) and bus.now >= 31, "a cable pulled at once counts too"))
        bus = FakeBus((5, "drive"), (4, "other"), (10, "drive"), (15, "other"), (999, "drive"))
        cases.append((wait_for_replug(60, bus.state, bus) and bus.now >= 34, "a cable out for 4 seconds does not count, the next time does"))
        bus = FakeBus((5, "drive"), (999, "other"))
        cases.append((not wait_for_replug(60, bus.state, bus), "a camera that does not come back ends in the timeout"))
    finally:
        say = keep
    for ok, what in cases:
        say("%s  closing check: %s" % ("PASS" if ok else "FAIL", what))
    if not all(ok for ok, _ in cases):
        raise SystemExit("STOP: the replug check's self-test failed. Nothing was sent to any device.")


def movie_session(what, steps):
    """The closing read-only session, taken in movie mode: whether the steps are still in place, and the crash record of a camera that restarted by
    itself. True / False: still in place or not; None: not known."""
    say()
    say("=" * 78)
    say("One more session, and it only READS: whether the steps are still in place, and what the camera holds, for the report.")
    say(">>> 1. Unplug the USB cable. Leave it out until step 3.")
    say(">>> 2. Set %s." % MOVIE)
    say("       Look at the rear screen for ten seconds and remember it: a normal picture, or anything odd (a band, lines, colours, a")
    say("       black screen for a moment)? Compare the framing with what the test's text above says to expect.")
    say(">>> 3. Plug the USB cable in again, still in Movie (if the camera asks which USB mode, choose Mass Storage / MSC).")
    say(">>> Do NOT switch the camera off: that may remove the patch, and it would hide whether the camera restarted by itself.")
    say(AWAY)
    say(what_it_says.WAITING)
    if not wait_for_replug():
        say(what_it_says.NOT_BACK)
        return None
    cmd = [sys.executable, "-I", "-B", str(RUNNER), "dump", "--go", "--firmware-shown", FIRMWARE]
    clear = last_result_sha()
    if clear:
        cmd += ["--clear-result", clear]
    rc = subprocess.run(cmd).returncode
    which, f = step_outcome()
    say()
    if rc or which != "dump" or not f:
        say(what_it_says.NOT_FINISHED)
        return None
    rs = f.get("restart") or {}
    in_place, answer = what_it_says.closing(f, steps, a7r5_run.SAYS)
    by_itself = what_it_says.verdict(f, a7r5_run.SAYS) == "stock" and what_it_says.restarted(f)
    if in_place is False and not by_itself:          # half gone; or gone, and the camera's own log does not say that it restarted by itself
        for ln in answer + what_it_says.TRY_AGAIN:
            say(ln)
        say(">>> Unplug USB now.")
        return False
    if in_place is False:
        say("!" * 78)
        say("THE CAMERA RESTARTED BY ITSELF after the steps (a restart can take only a few seconds and is easy to miss). A restart of the")
        say("camera core returns the camera to stock, so the camera is now STOCK and what you saw after it was the stock picture.")
        for ln in a7r5_run.restart_lines(rs)[2:]:
            say(ln)
        say("This is a result, not a fault of the run: please send the newest folders in camera_private and say what the screen did")
        say("right after you set Movie (a few seconds of an odd picture, then black, then a normal picture is what a restart looks like).")
        say("!" * 78)
        say(">>> Unplug USB now. Nothing needs putting back: the restart already did that (the dump above shows what the camera holds).")
        return False
    for ln in answer:
        say(ln)
    if rs.get("state") == "no restart":
        say("No restart since the cold boot (kernel log and coprocessor log agree).")
    elif rs.get("state") == "restarted":
        for ln in a7r5_run.restart_lines(rs, in_place is True):
            say(ln)
    elif what_it_says.verdict(f, a7r5_run.SAYS) == "in place":
        say("A restart would have undone them: the camera has not restarted since they were applied.")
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
    return in_place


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
    if getattr(a, "dsq", False) and a.what in WHOLE:    # O37 after S16; O38 first in the put back
        steps = steps + STEPS["dsq-og"] if a.what == "apply" else STEPS["dsq-og-putback"] + steps
    if getattr(a, "big6", False) and a.what in WHOLE:   # last in the apply (nothing depends on it), first in the put back
        steps = steps + STEPS["big6"] if a.what == "apply" else STEPS["big6-putback"] + steps
    if getattr(a, "batt_pct", False) and a.what in WHOLE:
        steps = steps + STEPS["battpct"] if a.what == "apply" else STEPS["battpct-putback"] + steps
    if getattr(a, "bright_mag", False) and a.what in WHOLE:
        steps = steps + STEPS["brightmag"] if a.what == "apply" else STEPS["brightmag-putback"] + steps
    any_nr = getattr(a, "nr_off", False) or getattr(a, "nrv_off", False) or getattr(a, "nrs_off", False) or getattr(a, "lim28_off", False)
    if a.what in NR_STATES:
        steps = nr_steps(a.what == "nr-off", a.nr_off, a.nrv_off, a.nrs_off, a.lim28_off, standalone=True)
    elif any_nr and a.what in WHOLE:
        extra_nr = nr_steps(a.what == "apply", a.nr_off, a.nrv_off, a.nrs_off, a.lim28_off, standalone=False)
        steps = steps + extra_nr if a.what == "apply" else extra_nr + steps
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
    elif what == "battpct-check":
        say("The battery % check (P36) did not say READY or APPLIED, or did not finish. It only reads: nothing was written. Its lines are above.")
    elif what == "brightmag-check":
        say("The Bright Monitoring check (F36) did not say READY or APPLIED, or did not finish. It only reads: nothing was written. Its lines are above.")
    elif what in PB_CHECKS:
        say("The check (%s) did not say READY or APPLIED, or did not finish. It only reads: nothing was written. Its lines are above." % plan[0])
    elif written == 0:
        say("No step of this run was %s. To be sure of the camera's state: cold boot it (battery out for 10 seconds)." % ("applied" if applying or what in PB_APPLY else "put back"))
        say(what_it_says.IF_IT_RESTARTED)
    else:
        say("Steps before it are %s, the rest are not. To be sure of the camera's state: cold boot it (battery out for 10 seconds)."
            % ("applied" if applying or what in PB_APPLY else "put back"))
        say(what_it_says.IF_IT_RESTARTED)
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
    ap.add_argument("--rate30", action="store_true", help="with apply: the encoder steps with 29.97p as well (M19 for L19, J19 for I19); the put back is the same either way")
    ap.add_argument("--big6", action="store_true", help="with apply: one more step at the end, Sony's HOME function on the movie custom keys (MENU > Setup > "
                                                        "Custom Key, movie), which opens the FX2's Big 6 Home Screen (G37, big6_a7r5_v1); with putback: its put back first (G38)")
    ap.add_argument("--big6-only", action="store_true", help="apply only the Big 6 step (G37; standalone or on top of an open-gate state)")
    ap.add_argument("--big6-putback", action="store_true", help="put back only the Big 6 step (G38)")
    ap.add_argument("--batt-pct", action="store_true", help="with apply: add third-party battery % display & caution bypass (P37, battpct_a7r5_v1); with putback: put it back first (P38)")
    ap.add_argument("--battpct-only", action="store_true", help="apply only the battery % step (P37; standalone or on top of an open-gate state)")
    ap.add_argument("--battpct-putback", action="store_true", help="put back only the battery % step (P38)")
    ap.add_argument("--bright-mag", action="store_true", help="with apply: unlock Focus Magnifier during Bright Monitoring (F37, brightmag_a7r5_v1); with putback: put it back first (F38)")
    ap.add_argument("--brightmag-only", action="store_true", help="apply only the Bright Monitoring Focus Magnifier step (F37; standalone or on top of an open-gate state)")
    ap.add_argument("--brightmag-putback", action="store_true", help="put back only the Bright Monitoring Focus Magnifier step (F38)")
    ap.add_argument("--nr-off", action="store_true", help="disable temporal 3DNR (W16/W17) and spatial NR (Y16/Y17) in video")
    ap.add_argument("--nrv-off", action="store_true", help="disable temporal 3DNR (W16/W17) in video")
    ap.add_argument("--nrs-off", action="store_true", help="disable spatial NR (Y16/Y17, or Z16/Z17 with --lim28-off) in video")
    ap.add_argument("--lim28-off", action="store_true", help="disable high-ISO LIM28 spatial clamping (U16/U17, or Z16/Z17 with --nrs-off/--nr-off)")
    a = ap.parse_args()
    say("A7R V open gate kit %s (firmware %s): a7r5_apply.py %s" % (KIT_VERSION, FIRMWARE, " ".join(sys.argv[1:])))
    for line in CREDIT:                                 # Appropriate Legal Notices (GPL-3.0 section 0; NOTICE term 1b)
        say(line)
    if a.big6_only and a.big6_putback:
        raise SystemExit("--big6-only and --big6-putback do not go together. Nothing was sent.")
    if a.big6_only or a.big6_putback:
        alone = "big6" if a.big6_only else "big6-putback"
        if a.what not in (None, alone):
            raise SystemExit("--%s runs the Big 6 step alone: it does not go with %s (use --big6 with apply or putback). Nothing was sent."
                             % ("big6-only" if a.big6_only else "big6-putback", a.what))
        a.what = alone
    if a.battpct_only and a.battpct_putback:
        raise SystemExit("--battpct-only and --battpct-putback do not go together. Nothing was sent.")
    if a.battpct_only or a.battpct_putback:
        if a.big6_only or a.big6_putback:
            raise SystemExit("--battpct-only/--battpct-putback and --big6-only/--big6-putback do not go together. Nothing was sent.")
        alone = "battpct" if a.battpct_only else "battpct-putback"
        if a.what not in (None, alone):
            raise SystemExit("--%s runs the battery %% step alone: it does not go with %s (use --batt-pct with apply or putback). Nothing was sent."
                             % ("battpct-only" if a.battpct_only else "battpct-putback", a.what))
        a.what = alone
    if a.brightmag_only and a.brightmag_putback:
        raise SystemExit("--brightmag-only and --brightmag-putback do not go together. Nothing was sent.")
    if a.brightmag_only or a.brightmag_putback:
        if a.big6_only or a.big6_putback or a.battpct_only or a.battpct_putback:
            raise SystemExit("--brightmag-only/--brightmag-putback cannot combine with another standalone flag. Nothing was sent.")
        alone = "brightmag" if a.brightmag_only else "brightmag-putback"
        if a.what not in (None, alone):
            raise SystemExit("--%s runs the Bright Monitoring step alone: it does not go with %s (use --bright-mag with apply or putback). Nothing was sent."
                             % ("brightmag-only" if a.brightmag_only else "brightmag-putback", a.what))
        a.what = alone
    if a.what is None:
        ap.error("say what to run: one of %s, or --big6-only / --big6-putback" % ", ".join(sorted(STEPS)))
    if a.big6 and a.what not in WHOLE + ("big6", "big6-putback"):       # (with the Big 6 step alone the box changes nothing)
        raise SystemExit("--big6 goes with apply or putback (the Big 6 step alone: --big6-only or --big6-putback). Nothing was sent.")
    if a.batt_pct and a.what not in WHOLE + ("battpct", "battpct-putback"):
        raise SystemExit("--batt-pct goes with apply or putback (alone: battpct / battpct-putback). Nothing was sent.")
    if a.bright_mag and a.what not in WHOLE + ("brightmag", "brightmag-putback"):
        raise SystemExit("--bright-mag goes with apply or putback (alone: brightmag / brightmag-putback). Nothing was sent.")
    any_nr = a.nr_off or a.nrv_off or a.nrs_off or a.lim28_off
    if any_nr and a.what not in WHOLE + NR_STATES:
        raise SystemExit("NR flags (--nr-off/--nrv-off/--nrs-off/--lim28-off) go with apply, putback, nr-off or nr-putback. Nothing was sent.")
    if a.movie_check and a.no_movie_session:
        raise SystemExit("--movie-check and --no-movie-session say opposite things. Nothing was sent.")
    whole = a.what in WHOLE
    if (a.no_screen or a.no_si) and not whole:
        raise SystemExit("--no-screen and --no-si go with apply or putback. Nothing was sent.")
    if a.real_rows and not whole:
        raise SystemExit("--real-rows goes with apply or putback (test2 is the real-rows test). Nothing was sent.")
    if a.full_window and not whole:
        raise SystemExit("--full-window goes with apply or putback (the window step alone: fullwin / fullwin-putback). Nothing was sent.")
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
    if a.what == "battpct" or (a.batt_pct and a.what == "apply"):
        for line in BATTPCT_NOTES:
            say("     " + line)
    if a.what == "brightmag" or (a.bright_mag and a.what == "apply"):
        for line in BRIGHTMAG_NOTES:
            say("     " + line)
    if a.what == "nr-off" or ((a.nr_off or a.nrv_off or a.nrs_off or a.lim28_off) and a.what == "apply"):
        for line in NR_NOTES:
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
        if movie:
            replug_selftest()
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
    elif a.what == "battpct-check":
        say("This only READS: P36 reports what the 16 battpct sites and 8 guards in appFw.so hold now. Nothing is written.")
    elif a.what == "brightmag-check":
        say("This only READS: F36 reports what the Bright Monitoring site and 6 guards in appFw.so hold now. Nothing is written.")
    elif a.what in PB_CHECKS:
        say("This only READS: %s reports what the De-Squeeze sites, guards, pointers and menu-tree links in appFw.so hold now. Nothing is written." % steps[0])
    else:
        say("This WRITES into the running camera's memory (not its firmware, not its settings).")
    if a.what in ("big6", "big6-putback"):
        say("The Big 6 step alone (%s): no open-gate read-only check first; the library checks its own sites and guards and refuses,"
            % ("G37" if a.what == "big6" else "G38"))
        say("  writing nothing, unless every guard holds the firmware file's bytes. " + BIG6_STATUS)
        if a.what == "big6-putback":
            say("  A key already set to HOME keeps that setting and still opens the Big 6 screen; set it to another function to stop it.")
    if a.what in ("dsq", "dsq-putback", "dsq-og", "dsq-og-putback"):
        say("The De-Squeeze step alone (%s): no open-gate read-only check first, so dsq-og also goes on top of an applied open gate; the"
            % steps[0])
        say("  library checks its own guards and every site and refuses, writing nothing, unless each holds the firmware file's bytes (or, to")
        say("  put back, the design's). " + DSQ_STATUS)
        say("  Never switch between dsq and dsq-og in one power-on: put one back, or cold boot, before the other.")
    if applying:
        own = tuple(k for k in steps if k not in ("check", "G37", "G38"))
        untested = [k for k in steps if k != "check" and k not in RAN_ON_BODY]
        if not own or own in RAN_ON_BODY_RUNS:
            say("This run (%s) has run on an A7R V 4.00 as it is (2026-12-08/09: the open_gate_full package, applied, recorded"
                % ", ".join(k for k in steps if k != "check"))
            say("  with and put back). Tested there: XAVC HS 4K at 23.98p. Other formats and frame rates have not run yet.")
        else:
            if untested:
                say("NOT YET RUN ON AN A7R V: %s. These were checked against the A7R V's own firmware code and tables in emulation only."
                    % ", ".join(untested))
            else:
                say("NOT YET RUN ON AN A7R V IN THIS COMBINATION (%s): each of these steps has run, but only inside open_gate_full"
                    % ", ".join(own))
                say("  (R5 only together with C16). This combination was checked in emulation only.")
            say("  What has run on an A7R V 4.00: open_gate_full (R5, C16, L16, L19, I19, S16, O37 and its put back), De-Squeeze and Big 6.")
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
        if a.rate30:
            say("  --rate30: the encoder steps cover 29.97p as well as 23.98p and 25p. Not run on an A7R V yet (only 23.98p has).")
    elif a.what not in PB_ALONE + NR_STATES:
        say("It has to follow an apply or a test of this kit (with the same --real-rows choice; the encoder and screen steps put back whatever was applied).")
        if a.full_window:
            say("  With --full-window this puts back C17 and %s (an apply made with --no-real-rows needs --no-real-rows here too)."
                % ("R6" if a.real_rows else "L6"))
    say("A cold boot (battery out for 10 seconds) returns the camera to stock. Whether the power switch alone does is not known on the A7R V:")
    say("so KEEP THE CAMERA SWITCHED ON from now until the script says it is finished.")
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
            say(what_it_says.IF_IT_RESTARTED)
            say("Please send the newest folders in camera_private.")
            raise SystemExit(1)
    say()
    say("All %d steps passed (%s)." % (len(steps), a.what))
    alone = a.what in PB_APPLY + ("fullwin",)          # one step on its own: it has no closing session
    if applying or alone:
        for line in what_it_says.done_means(steps, a7r5_run.SAYS, screen=a.what == "screen"):
            say(line)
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
    if "P37" in steps:
        say("The battery %% step (P37, battpct_a7r5_v1) is applied: OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.")
    if "P38" in steps:
        say("The battery %% step (P38, battpct_a7r5_v1) is put back: stock battery %% suppression and #0x462 caution reads restored.")
    if a.what == "battpct-check":
        f = step_outcome()[1] or {}
        say("The battery %% sites: %s." % (f.get("outcome_line") or "see the lines above"))
    if "F37" in steps:
        say("The Bright Monitoring Focus Magnifier step (F37, brightmag_a7r5_v1) is applied: OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE.")
    if "F38" in steps:
        say("The Bright Monitoring Focus Magnifier step (F38, brightmag_a7r5_v1) is put back: stock exclusion at 0x37273a0 restored.")
    if a.what == "brightmag-check":
        f = step_outcome()[1] or {}
        say("The Bright Monitoring Focus Magnifier site: %s." % (f.get("outcome_line") or "see the lines above"))
    if any(k[0] in "WYUZ" for k in steps):
        say("Video NR Off levers %s: %s (OFFLINE-EMULATED ONLY — NOT YET RUN ON PHYSICAL HARDWARE; cold boot restores stock)."
            % ("applied" if any(k.endswith("16") for k in steps if k[0] in "WYUZ") else "put back", ", ".join(k for k in steps if k[0] in "WYUZ")))
    if a.what in ("apply", "screen") and "S16" in steps:
        say("The screen step: in Movie the rear screen should now show the whole picture over the 3:2 panel, with the focus frames in the")
        say("  right places. A circle should look round. The viewfinder is NOT changed: it shows the picture squeezed into 16:9.")
        say("  While it is applied every 16:9 picture on the rear screen is stretched to 3:2 (other movie formats, 16:9 playback).")
        say("  Please report: the rear screen (a photo of something round helps) and whether the focus frames and touch focus sit right.")
    if alone:
        for line in what_it_says.if_it_restarts("Replug USB"):
            say(line)
    if applying:
        say("Watch the screen when you set Movie: a restart of the camera core (an odd or black picture for a few seconds, then the normal")
        say("  one) returns the camera to stock. The closing session (--movie-check, or dump_info) reads the logs and says whether one happened.")
        if not movie:
            say(">>> BEFORE you unplug: set %s. Then unplug USB." % MOVIE)
            for line in what_it_says.TO_FIND_OUT:
                say(line)
        elif movie_session(a.what, steps) is False:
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
        for line in what_it_says.if_it_restarts("Replug USB"):
            say(line)
        say("To return to stock: battery out for 10 seconds.")
    say("(A7R V open gate kit %s, a7r5_apply.py %s: finished)" % (KIT_VERSION, a.what))


if __name__ == "__main__":
    main()
