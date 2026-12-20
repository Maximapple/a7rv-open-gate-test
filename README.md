# Sony A7R V (ILCE-7RM5) open gate test kit — firmware 4.00

**PARTLY TESTED. What has run on an A7R V 4.00 (it works): `open_gate_full` (the open gate with the full-height window and De-Squeeze, and its put back; XAVC HS 4K at 23.98p), De-Squeeze on its own, the Big 6 Home Screen key, and with `open_gate_full` the clip-XML step (`--xmlmeta`), the MP4 codec-level step (`--codeclevel`) and HEVC at 25p (`--hevc25p`, also on its own; XAVC S 4K 25p on a camera set to PAL), and the 4K 59.94p open gate (`open_gate_60p_apply`: `--og60 --hs422` with the steps above; XAVC HS 4K 4:2:2 10-bit 200M on an NTSC camera). Everything else (the plain `open_gate_apply`, its other options and frame rates, XAVC S-I, the tests) has not run on an A7R V:** it was built from the A7R V's own firmware 4.00 files and checked in
emulation only, and the script names those steps before it writes. It is a test kit for people who accept that. This is kit 0.3; every launcher shows the kit version and build id when it starts.

**Tested on an A7R V body:** the full-height window and De-Squeeze Display additions ([below](#full-height-window-and-de-squeeze-display-optional-tested-on-an-a7r-v-400-body))
were run on a physical A7R V 4.00, together with the open-gate steps they ride on (check, R5, L16, L19, I19, S16).

What it aims for: a true **3840 x 2560 (3:2) recording of the whole sensor** in XAVC HS 4K, XAVC S 4K and XAVC S-I 4K at 24p (23.98p), or
25p on a PAL camera, with the rear screen showing the picture at 3:2. (The full-frame 4K mode reads the sensor 2x2-binned: 4752 x 3168
for the whole 3:2 frame, of which the camera normally uses a 16:9 band of 4752 x 2672.)

Everything is written into the running camera's **memory** over USB. Nothing is written to the firmware or to the settings. A cold boot
(battery out for 10 seconds) returns the camera to stock.

## Read this first: what to expect

The same open gate works on the A7 IV, A7S III, FX3 and others, and the A7R V's picture pipeline is the A7 IV's. But two things are
different here, and that is why the kit starts with two small tests instead of the full apply:

- **No stock mode of this sensor reads its 2x2-binned movie mode at full height.** The kit sets the 4K mode's own window registers to
  the full height. Whether the sensor then really delivers the extra rows can only be seen on a camera.
- **On the A1 and A1 II (a different sensor) the same kind of change did not work.** Every step applied cleanly, the sensor took the new
  window, and then the camera core restarted itself as soon as the 4K movie view ran: it waited for rows that never arrived. That
  restart is harmless (the change is in memory only, and the camera comes back completely stock), but it is quick and easy to miss.

So please run, in this order: **`check_readonly`**, **`dump_info`**, **`test0_sensor_band`**, then **`test5_bottom_band`**, and only
then **`open_gate_apply`**. Report what you see after each. test0 is the gentle one: it changes only the sensor's window, and the rest of
the camera keeps asking for its usual rows.

**A restart is easy to miss.** Watch the screen when you set Movie (an odd or black picture for a few seconds, then a normal one). The
tests end with a read-only session that reads the camera's logs and prints `THE CAMERA RESTARTED BY ITSELF` with the reason when that
happened. After a restart the camera is stock again; nothing needs putting back.

## Requirements

- A7R V with firmware **4.00** exactly (Menu, Setup, Version).
- A charged battery, a USB cable that carries data, a memory card in the camera.
- Camera: **USB Connection Mode = Mass Storage (MSC)**, the Still/Movie/S&Q dial on **Still**, mode dial on P, A, S or M, SteadyShot **Off**.
- Start from a cold boot (battery out for 10 seconds) that has not been in Movie since.

## Setup

| System | Do once | Launchers |
|---|---|---|
| Windows | `windows\setup.cmd` (Python 3.10+ and the libusb driver: it explains) | `windows\*.cmd` |
| macOS | `macos/setup.command` | `macos/*.command` |
| Linux | `linux/setup.sh` | `linux/*.sh` (live runs ask for your password: the card's USB driver has to be taken over) |
| Android | install `android/A7RV-OpenGate.apk`, connect the camera with a USB-C cable (phone as host) | buttons in the app |

**App 0.2 (2026-11-29): USB fix.** The app now sends every USB write to the camera in pieces of 16 KB, as a PC does. Before, a phone often failed to send the larger programs (about 50 KB) in one go: the run stopped with "The write got no answer" and the camera dropped off USB (seen on an A7S III tester's phone). The camera receives exactly the same data, and the kit's files are unchanged. Not run on a phone yet.

**App 0.3 (2026-12-06): kit 0.3.** The Big 6 Home Screen step (an option for the open gate, *Apply Big 6 only*, *Put back Big 6* and *Big 6 check*; see below) and an About section. Not run on a phone yet.

**App 0.4 (2026-12-09): PR 6 on the phone.** *Open gate full apply* / *Open gate full put back* (the `open_gate_full` launchers: the run that has run on an A7R V), a *De-Squeeze Display* section (stock gate and open gate: apply, put back, check) and *Dry run (Open gate full)*. The plain apply stays under *Camera*. Same kit files as the PC; checked on a PC with the app's own payload (74/74). Not run on a phone yet.

Every launcher accepts `--dry-run` (shows what would be sent; sends nothing) and `--selftest`.

**Windows driver (once):** install the libusb-win32 driver for the camera with [Zadig](https://zadig.akeo.ie): Options, List All
Devices, pick the camera, choose libusb-win32, Replace Driver. The first run switches the camera to service mode, where it shows up as a
new device: install the driver for that one too, then run the step again.

**macOS:** each live run asks for your Mac password (it hands the camera's USB connection to the script). If macOS refuses to open a
`.command` file: System Settings, Privacy & Security, "Open Anyway".

**The desktop window:** `windows/open_gate_window.cmd`, `macos/open_gate_window.command` and `linux/open_gate_window.sh` open a window
with every write launcher as a button, the boxes *Replug between steps* and *Movie check after apply*, the extra options, Self-test and
Dry run. It runs the same script as the launchers and asks its questions in dialogs. It needs a Python with Tk; more in
`desktop/README.md`.

If a run stops, it prints the reason and whether anything was sent. Two common ones: *the camera is in service mode but that device has
no libusb driver yet* (do the Zadig step for the new device and run again); *a libJit.so is already on the service partition* (a session
broke half-way: replug and run the same step with `--remove-only`).

## One USB connection

Every write launcher sends all its steps in **one** USB connection: plug in once and leave the cable in until the script says it is
finished. It starts with this kit's read-only check (the program `check_readonly` runs) in that connection and writes nothing unless it
says `VERDICT READY`. Each step is one pinned program, checked against its hash before it is sent, and the run stops at the first step
that does not end in DONE or NOTHING TO DO. If a run stops at its second step saying the camera may not take a second program in one
session, cold boot and run it again with `--replug` added (one connection per step, with an unplug and replug between, after a saved
READY check).

## Order of work

1. **`check_readonly`**: reads only. It must end in `VERDICT READY`. It also prints `panel types: rear N (...), viewfinder N (...)`;
   expected is `rear 3 (3:2), viewfinder 2 (4:3)`.
2. **`dump_info`**: reads only. It saves the camera's logs and some tables: the stock state, to compare later dumps with.
3. **`test0_sensor_band`** (run this first of the tests). In Movie (XAVC HS 4K or XAVC S 4K at 24p, or 25p on PAL; full frame), on a
   tripod, compare the framing with the stock view of the same scene:
   - **Expected:** a normal 16:9 picture framed about 9% **higher** than stock (more visible above, less below): the sensor reads its
     full height in this mode.
   - Exactly the stock framing: the sensor keeps its 16:9 band.
   - A restart or a band: report it.

   Put back with `test0_putback` or a cold boot.
4. **`test5_bottom_band`**. The full-height sensor step, with the usual-size picture taken from the **bottom** of the frame. Compare the
   **bottom edge** with the stock view:
   - **A)** a normal 16:9 picture framed about 9% **lower** than stock, no band, no restart: the rows below the usual band reach the
     camera. Good news: go on to the open gate.
   - **B)** a purple/black band at the bottom (about 18% of the height) and/or a restart: those rows do not arrive (what the A1 and
     A1 II did).

   Stripes or a colour cast in the extra rows are possible and are not the question. Put back with `test5_putback` or a cold boot.
   Optional: `test1_sensor_only` (the open gate's sensor step alone: the whole 3:2 picture squeezed into the 16:9 view) and
   `test2_real_rows_only`.
5. **`open_gate_apply`**: the full state: the read-only check and five steps in ONE USB connection (leave the cable in); with
   `--movie-check` (or the window's box) then one closing read-only session in Movie. Variants: `open_gate_apply_rate30` (29.97p as
   well), `open_gate_apply_no_screen`, `open_gate_apply_real_rows` (the first scaler makes a 4336 x 2560 picture; only after the default
   has worked), `open_gate_apply_no_meta` (MP4 headers left at 3840x2160).
6. **`open_gate_putback`** (or a cold boot) returns to stock.

The screen step is sent only if the check reads **rear panel type 3** (3:2). If it reads anything else the run stops before writing
anything and tells you to use `open_gate_apply_no_screen`; please report the panel line.

If the camera restarts or freezes: do **not** pull the battery or switch it off (that wipes the logs). Replug USB and run `dump_info`,
then send the folder (see below). The dump copies the camera's own logs, which name the cause and show whether a restart happened.

## While it is applied

- Use only XAVC HS 4K, XAVC S 4K or XAVC S-I 4K, **full frame**, at **24p (23.98p)** on an NTSC camera or **25p** on a PAL camera.
- **29.97p (30p) will not record correctly** after `open_gate_apply`: it shares the sensor's tall window, but its encoder is not set up.
  `open_gate_apply_rate30` sets it up as well (untested like everything else).
- **8K (7680x4320) cannot record** while the encoder step is applied (it gives the 8K memory class to the 4K modes): do not try it. Put
  the kit back, or restart the camera from a cold boot, for 8K.
- Do not record 50p/60p (except with `--og60`: see [4K 59.94p open gate](#4k-5994p-open-gate-optional---og60---hs422)), 100p/120p, S&Q, with APS-C
  S35 Shooting or with Proxy Recording.
- Keep the camera switched on between the steps. A cold boot clears the patch, and so does a restart of the camera core. The power
  switch alone does not: on the A7R V it suspends the camera, and the encoder steps (av-cam) stay applied (2026-12-17). Take the
  battery out for 10 seconds to return to stock.
- With the screen step every 16:9 picture on the rear screen is stretched over the 3:2 panel (the open-gate live view is then right;
  other movie formats and 16:9 playback look stretched until the put back). The viewfinder is not changed: it shows the open-gate picture
  squeezed into 16:9.
- The MP4 headers say 3840x2560; Sony's XML metadata still says 3840x2160.
- Playing the 3840x2560 clips in the camera is **expected** to work (the A7R V's playback code is the A7 IV's, which plays them), but it
  was never shown on an A7R V: try one clip, and if the camera says it cannot display it, check clips on a computer.

## Big 6 Home Screen (optional, kit 0.3, works on an A7R V)

Sony's **Big 6 Home Screen** (the FX2's: frame rate, shutter, ISO, white balance, iris and the picture look on one screen) on a movie
custom key. The step (G37, design `big6_a7r5_v1`) puts Sony's own HOME function on the A7R V's movie custom keys: three bytes of the
camera's custom-key table, in memory only, independent of every other step.

- **`big6_apply`** (`--big6-only`): the step alone, from stock or on top of an applied open gate. It does not start with the open-gate
  check (which says NOT READY while the open gate is applied): the program checks its own three bytes and their neighbours and writes
  nothing unless they are as in the 4.00 firmware.
- **`big6_putback`** (`--big6-putback`): HOME leaves the movie custom-key lists. A cold boot does the same. A key already set to HOME
  keeps that setting (below).
- `--big6` with `open_gate_apply` (or the window's *Big 6 Home Screen* box) adds it as the last step; with `open_gate_putback` it is put
  back first. `a7r5_apply.py big6-check` (the window's *Big 6 check*) only reads and reports READY, APPLIED or NOT READY.

Then **MENU > Setup > Custom Key (movie)**, pick a key and set it to **HOME**. Any movie key will do, C3 as well: this kit has no C-key
routine (the A7 IV kit keeps C3 for its de-squeeze cycle). In movie that key opens the Big 6 Home Screen; the same key, or the dial on
stills, leaves it.

Status: **works on an A7R V** (2026-12-09), as on the A7 IV. It was built and emulated first (30/30 on the A7R V's own firmware).

A key set to HOME keeps that setting after a cold boot and still opens the Big 6 screen, even before the step is applied again. The
Custom Key menu may then show that key as blank. To stop it, set the key to another function.

## Full-height window and De-Squeeze Display (optional; TESTED ON AN A7R V 4.00 BODY)

Unlike the rest of this kit, these two additions were **tested on a physical A7R V (firmware 4.00)** by their contributor
(2026-12-08/09): applied, used, recorded with, put back, and checked back to stock with the read-only check. Memory only, like
everything else here:

- **The full-height fine sensor window** (C16/C17, design `vwin_a7r5_v2`). The plain open gate scales the sensor's 16:9 band (and the
  sensor's fine readout window, unused in this mode) into the taller picture; C16 switches that window on for the full-frame 4K mode
  and places it where Sony's own rules put it for the open gate's tables (start 73, size 1595). The result: a 3840 x 2560 recording of
  the **whole 3:2 sensor**, no band at the bottom, no fixed-row line pattern. It goes with real rows (R5: the first scaler makes
  4336 x 2560), which `--full-window` turns on by itself (`--no-real-rows` goes back to L5).
- **De-Squeeze Display** (A36-38 `dsqmenu_v7_a7r5_v3`, O36-38 `dsqmenu_v7_a7r5_v3og`): the A7 IV kit's `dsqmenu_v7`, ported.
  **MENU > Setup > Display Option > De-Squeeze Display**, nine ratios. **After picking a ratio, cover the eye sensor (by the viewfinder)
  for a moment:** the rear screen is set up again and then shows the picture unsqueezed. Display only: the recording is not changed
  (desqueeze in post). The `og` build has the open-gate 3:2 preview rectangles. Like the Big 6 it runs on readcheck.c levels 36/37/38
  and checks its own sites and guards, so it needs no open-gate check first.

Launchers:

- **`open_gate_full_apply`** (`apply --full-window --dsq`): the read-only check, then R5, C16, L16, L19, I19, S16, O37, all in ONE USB
  connection. **`open_gate_full_putback`** (`putback --full-window --dsq`): O38, S17, J20, M20, L17, C17, R6. `--big6` rides with both.
- **`desqueeze_apply`** / **`desqueeze_putback`** (`dsq` / `dsq-putback`): De-Squeeze alone on the stock 16:9 gate (A37 / A38).
  `dsq-check` only reads. `dsq-og` / `dsq-og-putback` put the open-gate build on top of an open gate that is already applied.
- `apply --full-window` / `putback --full-window` without `--dsq`, and `fullwin` / `fullwin-putback` (the window alone, on top of an
  applied open gate), are there as well; the window's *Open gate full apply* and *De-Squeeze* actions run the same.

Tested on the body: XAVC HS 4K (HEVC 4:2:2 10-bit) at 23.98p, full frame; De-Squeeze applied, used and put back in both builds, and
every put back checked back to READY. **XAVC S 4K and XAVC S-I 4K with the full window are not tested yet.** Never switch between `dsq`
and `dsq-og` in one power-on (put one back, or cold boot, first), and put back with the same `--no-real-rows` choice as the apply.
Sony's XML metadata of these clips still says 3840x2160 / 16:9 unless `--xmlmeta` is added ([below](#clip-xml-metadata-optional---xmlmeta)). Sources:
`windows/tools/modding/a7r5/dsqmenu/` (README there) and `windows/tools/modding/a7r5/gen_vwin_a7r5.py`; offline tests in `tests/`
(`test_dsqmenu_a7rv.py`, `test_vwin_a7rv.py`; they run the real libraries in Unicorn when the firmware files are given).

## Shutter Angle (Movie & S&Q, OFFLINE-EMULATED ONLY)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.** Built from A7R V 4.00 `appFw.so` and verified in full Unicorn emulation (AArch64 ELF helper lifecycle + real `appFw.so` execution), ported from the hardware-verified A7 IV `shutterangle3` design (`windows/tools/modding/a7r5/shutter3/`):

- **`shutter_angle_apply`** / **`shutter_angle_putback`** / **`shutter_angle_check`** (`shutter` / `shutter-putback` / `shutter-check`, steps `SA37` / `SA38` / `SA36`): standalone RAM-only shutter angle mode (19 stops `360°`..`5.6°`, default `180°`) in Movie and S&Q `S` / `M` / `Flex Manual Tv`; C1 toggles ON/OFF in active Movie/S&Q modes (passes straight through in Stills); `--shutter` also rides `apply` / `putback`. Uses volatile RAM-only `.bss` state (`0x08E83800`) and a disjoint `.rela.dyn` RX cave (`0x016B0020`); zero flash/NVRAM writes, cold boot returns to stock.

## Clip XML metadata (optional, `--xmlmeta`)

With the open gate, Sony's clip XML (`CLIP/Cxxxx M01.XML` and the copy inside the MP4) still says `numOfVerticalLine="2160"
aspectRatio="16:9"`. `--xmlmeta` with `apply` adds one step, **K19** (design `xmlmeta_a7r5_v1`): a 152-byte cave and two hooks in
`libmpr.so`, in memory only. A new open-gate recording's XML then says
`<VideoLayout pixel="3840" numOfVerticalLine="2560" aspectRatio="3:2"/>`. Nothing changes for other sizes, or without the encoder step
L19. With `putback`, **K20** goes first. On its own: `a7r5_apply.py xmlmeta` / `xmlmeta-putback` (on top of an applied open gate).
`--xmlmeta` does not go with `--no-meta`.

- `apply --full-window --dsq --xmlmeta` = check, R5, C16, L16, L19, I19, S16, O37, K19; `putback --full-window --dsq --xmlmeta` = K20, O38, S17,
  J20, M20, L17, C17, R6.
- A stock camera reads `3:2` as no aspect and plays the clip.
- Not changed: the codec name in the clip XML (`HEVC_3840_2160_…`, a fixed list in `libmpr.so` with no 2560 entry), and `MEDIAPRO.XML`'s
  `aspectRatio` (fixed per recording mode; its `videoType` already says `3840_2560`).
- The MP4's codec level is not changed by this step (the `hvcC` says 4.1 on open-gate clips): that is `--codeclevel`, below.
- Status: **ran on an A7R V 4.00** (2026-12-09, these exact libraries, inside `apply/putback --full-window --dsq --xmlmeta
  --codeclevel`, with and without `--hevc25p`): open-gate clips in XAVC HS 4K 23.98p and XAVC S 4K 25p (HEVC 4:2:2 and AVC 4:2:0)
  say `numOfVerticalLine="2560" aspectRatio="3:2"`; every put back byte-clean. (The same header built with zig 0.17.1 ran on
  2026-12-08; stock playback after a cold boot.)
- Source: `windows/tools/modding/a7r5/xmlmeta/` (`gen_xmlmeta_a7r5.py` writes the header and the design; `emu_xmlmeta_a7r5.py` runs
  `libmpr.so`'s own code stock and patched, 24 checks); tests: `tests/test_xmlmeta_a7rv.py`.

## MP4 codec level (optional, `--codeclevel`)

The MP4 of an open-gate clip carries the wrong codec level. Its `hvcC` says Level 4.1 (an AVC clip's `avcC` says 4.0), while the
bitstream's own SPS says 5.0 and stock 4K clips say 5.0 in both. The cause is `CalcCodecLevel` (`libmpr.so` 0x2225b8): it knows 1080,
2160 and 4320 rows, and any other height gets its fallback. `--codeclevel` with `apply` adds one step, **Q19** (design
`codeclevel_a7r5_v1`, in memory only). It sends a height above 2160 (other than 4320) to the 2160 path:

- AVC: one word, 0x2225f4 `b.eq` -> `b.hs`. This is the same site as the other bodies' `L2-lvl-avc` and PR #3; the A7R V has no 8K AVC.
- HEVC: the other bodies' one-word fix at the 2160 compare would also catch 8K here. Instead, a one-word hook on the default return
  (0x222830) jumps to a 24-byte cave in `.rela.dyn`. The cave sends the 2160 path height > 2160, and otherwise returns the stock 4.1.

A 3840x2560 clip then says HEVC 5.0 (5.1 at 50/59.94p, 5.2 at 100/119.88p), matching its SPS. Long-GOP AVC says 5.1 (5.2, 6.0).
XAVC S-I and every stock size (480 through 4320) keep their levels. The level is a label only; the picture is not changed. Strictly,
3840x2560 is above Level 5.x's picture-size limit, and the standard's answer would be 6.0. The step copies Sony's own 4K levels so that the
MP4 header and the bitstream agree.

- With `putback`, **Q20** goes first (after G38). On its own: `a7r5_apply.py codeclevel` / `codeclevel-putback`. It does not go with
  `--no-meta`.
- `apply --full-window --dsq --xmlmeta --codeclevel` = check, R5, C16, L16, L19, I19, S16, O37, K19, Q19.
- Both words that change behaviour are single aligned words, and the cave is written before the hook. The emulation checks every state the
  apply and the put back pass through: no stock size changes level at any point.
- Status: emulated on `libmpr.so`'s own code (24 checks), and **ran on an A7R V 4.00** (2026-12-09, inside the same runs as
  `--xmlmeta`): an open-gate XAVC HS 4K 23.98p clip's `hvcC` says 5.0 (was 4.1; the only byte of the box that changed), an XAVC S 4K
  25p 4:2:0 clip's `avcC` 5.1, an XAVC S 4K 25p 4:2:2 clip with `--hevc25p` `hvcC` 5.0; every put back byte-clean. That stock sizes
  keep their levels is checked in emulation only.
- Source: `windows/tools/modding/a7r5/codeclevel/` (`gen_codeclevel_a7r5.py`, `emu_codeclevel_a7r5.py`); tests:
  `tests/test_codeclevel_a7rv.py`.

## HEVC at 25p (optional, `--hevc25p`)

On a camera set to PAL, Sony offers **XAVC HS 4K at 50p only**, so there is no HEVC at 25p (and no HEVC open gate on PAL: the
open gate's full-sensor read does not fit a 50p frame). XAVC S 4K offers 25p. This step, **H37** (design `hevc25p_a7r5_v1`, the FX2
kit's `s4khevc` ported to the A7R V), makes the **XAVC S 4K 4:2:2 10-bit** setting record **HEVC** (the XAVC HS 4K stream) instead of AVC.

- What changes: two code words of the camera application (`appFw.so`), `mov w0,#2` -> `mov w0,#7`. That value is the VideoParamComb
  the camera picks for the file format: 2 is AVC 3840x2160 4:2:2 10-bit, 7 is the same with HEVC (XAVC HS 4K 4:2:2). One word is
  in the record path (0x358a880, the parameters every recording is opened with) and one in the status path (0x3584d50, what the
  REC status and remaining-time code ask for). The FX2 needed both: with the record path alone REC took several presses to stop.
- Frame rates and bit rates: the encoder needs an HEVC 4:2:2 3840x2160 descriptor at the menu's frame rate and bit-rate class. Sony's
  XAVC S 4K 4:2:2 rates all have one: 25p 140M (descriptor 428), 23.98p 100M, 29.97p 140M, 50p / 59.94p 200M. On NTSC this also
  gives HEVC at 29.97p, which XAVC HS 4K does not offer there.
- With the open gate (`apply ... --hevc25p`, or H37 on top of an applied open gate), PAL 25p 140M records **3840x2560 HEVC**:
  descriptor 428 is one of L19's, and L19 gives VideoParamComb 7 the same 2560 rows as 2. `--xmlmeta` and `--codeclevel` work on it
  as on XAVC HS (HEVC level 5.0).
- XAVC S 4K 4:2:0 8-bit and every other format are not changed. A cold boot (battery out for 10 seconds) undoes it.
- **Card speed:** the camera does not check the card's speed for this HEVC recording (Sony's HEVC 4K rate table,
  `libmpr.so` 0x30d9f0, has no 25p rows), so it will not warn about a slow card. Use a card rated for 140 Mb/s (V60 or faster).
- **`hevc25p_apply`** (`a7r5_apply.py hevc25p`): the step alone, from stock or on top of an applied open gate; no open-gate check
  first (the program checks its two words and nine guard runs around them and writes nothing unless they are as in the 4.00
  firmware). **`hevc25p_putback`** (`hevc25p-putback`): XAVC S 4K records AVC again. `hevc25p-check` only reads. `--hevc25p` with
  `apply` adds H37 after the other steps (before G37); with `putback` H38 goes first (after G38).
- Status: emulated on the A7R V's own `appFw.so` (both switches, in every state the apply and the put back pass through),
  `libmpr.so` (VideoParamComb 7 = 2 with HEVC for AVC) and `av-cam.bin` (the descriptor match), 23 checks, and **ran on an A7R V
  4.00 set to PAL** (2026-12-09): on its own (stock gate), XAVC S 4K 25p 4:2:2 recorded HEVC Rext 4:2:2 10-bit 3840x2160 25p
  (~142 Mb/s); with `apply --full-window --dsq --xmlmeta --codeclevel --hevc25p`, 3840x2560 HEVC 25p (~152 Mb/s, every frame
  decodes, `hvcC` 5.0, clip XML 2560 / 3:2). Check, apply, put back and check again: READY, DONE, DONE, READY; every put back
  byte-clean. A 3-minute take with the same package (2026-12-11): 4572 of 4572 frames, 138-148 Mb/s in every second, a keyframe
  every 24 frames throughout, no restart. Not run: NTSC (HEVC 29.97p), 23.98p, 50p / 59.94p. The same change records HEVC on an
  FX2 set to PAL.
- Source: `windows/tools/modding/a7r5/hevc25p/` (`gen_hevc25p_a7r5.py`, `emu_hevc25p_a7r5.py`); tests: `tests/test_hevc25p_a7rv.py`.

## 4K 59.94p open gate (optional, `--og60`, `--hs422`)

The open gate above is 23.98p / 25p (and 29.97p with `--rate30`). These steps give **4K 59.94p (50p on PAL) from the whole 3:2
sensor**: the drive mode of 4K 59.94p / 50p (0x820) reads the sensor as FF HD does, 3x3-binned, opened to the full height, 3168x2112,
and the camera scales it to **3840x2560** (1.21x up, so softer than the 24p open gate).

- **m5** (design `og60_a7r5_v6`, image coprocessor, levels 5/6): mode 0x820 on FF HD's movie read (sensor mode 0x47) with the fine
  vertical window at full height (six register-matrix words); its table rows are FF HD's (0xb20) at the full height, its two
  sensor-class rows the 3x3 class, and its 60 Hz timing row 513 1/3 x 2340: FF HD's frame time (525 x 2288) with 52 more rows, which
  the 2,302-row picture records need (2,288 restarted the camera on REC). 21 table spans and the stored record of 0x820.
- **o19** (`ogfile2560_60p_a7r5_v1`, av-cam, levels 19/20): the 26 XAVC HS 4K / XAVC S 4K 59.94p / 50p file descriptors and their
  profiles at 2560 rows (90 sites). It needs an encoder step (L19, N19 or M19) and goes after it; o20 goes before M20 in a put back.
- **h19** (`encmem_a7r5_v1`, `--hs422`, av-cam): XAVC HS 4K 4:2:2 10-bit at 59.94p / 50p needs 59.0 MB of encoder memory and the
  camera gives it 50.8 MB, so without this step REC restarts the camera. One word (unit-type row 3, block 0x474 -> 0x486) gives it a
  100.8 MB block that no other open-gate format uses.
- **`open_gate_60p_apply`** (`apply --full-window --dsq --xmlmeta --codeclevel --og60 --hs422`): the read-only check, then R5, C16,
  m5, L16, L19, o19, h19, I19, S16, O37, K19, Q19 in one session. **`open_gate_60p_putback`**: Q20, K20, O38, S17, J20, h20, o20,
  M20, L17, m6, C17, R6. `og60` / `og60-putback` and `hs422` / `hs422-putback` are the steps alone, on top of an applied open gate
  (they check their own sites and write nothing unless they find what they expect); alone they have not run on an A7R V.
- **Before the apply**, in Movie: XAVC HS 4K, 59.94p, 4:2:2 10-bit, full frame (APS-C S35 Shooting Off), SteadyShot Off, Proxy Off;
  then the dial on Still, a cold boot, and the apply. Afterwards switch to Movie and **change no setting there** (a 29.97p -> 59.94p
  change with the step applied restarted the camera core once). Check the framing before you record: the whole 3:2 sensor (taller
  than 16:9) = applied; the stock 16:9 framing = the camera already restarted (harmless, it is stock again).
- **While it is applied**: only those 4K settings and the open gate's own. Not XAVC S-I 4K at 59.94p / 50p (no encoder step covers
  it: REC restarts the camera), not XAVC HS 4K 4:2:2 10-bit without `--hs422`; no 8K, 100p / 120p, S&Q, S35 / APS-C or Proxy, and no
  XAVC S HD 59.94p / 50p / 23.98p (FF HD shares the sensor read).
- **Status**: built from the A7R V's own 4.00 files; `emu_og60_libs.py` runs the six libraries on the camera's own `cpapp-b.bin`,
  `av-cam.bin` and `libmpr.so` (89 checks: m5/m6 32, o19/o20 17, h19/h20 40). **Ran on an A7R V 4.00 set to NTSC** (2026-12-16 / 17)
  with `open_gate_60p_apply`: XAVC HS 4K 4:2:2 10-bit 59.94p 200M recorded 3840x2560, a 6 min 20 s take among the clips (22,800
  frames, no restart, no heat warning). Not run: 50p (PAL), other formats and bit rates, scenes with fast motion or bright highlights,
  longer takes, and the put back (the body was returned to stock by a cold boot; the put back is emulated only).
- **Known**: playing these clips in the camera stops with "Movie file error"; the files are whole and play on a computer.
- Source: `windows/tools/modding/a7r5/og60/` (`gen_og60_a7r5.py`, `emu_og60_libs.py`, `emu_cp_a7r5.py`); designs
  `og60_a7r5_v6`, `ogfile2560_60p_a7r5_v1`, `encmem_a7r5_v1`; tests: `tests/test_og60_a7rv.py`.

## What to send back

Zip `windows/camera_private` (every OS writes there; the Android app has an Export logs button) and say:

- what the screen showed in Movie after each test (a phone photo helps), and whether the camera restarted,
- for a recording: the file's resolution and whether the picture is the whole 3:2 frame,
- the `panel types:` line.

## What is inside

`windows/tools` holds everything every OS runs: the session scripts, 47 pinned helper libraries with their C source and build scripts,
the designs (JSON: every byte each step changes, with the stock bytes it must find first), the builders and emulations that produced
them, and a pinned copy of Sony-PMCA-RE for the USB service login. `PORT_NOTES.md` has the technical summary.

Safety rules the scripts keep: each library is checked against its pinned hash before it is sent; each step first compares the camera's
bytes with the stock firmware's and writes nothing if anything differs; a step that fails half way puts back what it wrote; the camera's
identity is checked by four code pages unique to A7R V 4.00 (another camera, or another firmware version, is refused).

## Licence and credit

Copyright (C) 2026 Arcane Lantern — https://github.com/ArcaneLantern

Licensed under the GNU General Public License, version 3 only (GPL-3.0-only), with additional terms under section 7. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

If you use this work, or anything taken from it (code, designs, patch sites and values, helper libraries, findings), including a port to another camera:

- keep the copyright line and the link above, and the LICENSE and NOTICE files;
- credit **Arcane Lantern** with a link to https://github.com/ArcaneLantern, in your source, your README and where your program shows its legal notices;
- mark your changes, and don't present this work, or a work based on it, as your own original work or claim copyright in it;
- keep the licence: a work based on this one stays GPL-3.0-only with the NOTICE terms, so it can't be relicensed (MIT, Apache or closed source);
- don't use the name Arcane Lantern, or our contributors' names, to promote your work or in its name: "based on Arcane Lantern's work" with the link is the credit to give.

Contributors keep the copyright in their own contributions (see NOTICE). Not affiliated with Sony. This kit comes with ABSOLUTELY NO WARRANTY; patching a camera is at your own risk.

The USB service login uses a pinned copy of Sony-PMCA-RE by ma1co (MIT licence, `windows/tools/third_party/sony-pmca-re`).

## Optional: Third-Party E-Mount Lens Filter Bypass (`lensaf_a7r5_v1`)

> **OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Optional, strictly RAM-only coprocessor step (`readcheck.c` LEVEL 16 apply / LEVEL 17 put back) that makes `cp_Mount_IsModelIdFiltered` always return `0` (ILCE-7RM5 4.00, site `0xa6bce8` (getter `0xa6bce2+6`), `9c100078` -> `9c100020`, 12 callers). Zero flash writes; cleared on battery pull / cold boot. Wired as `a7r5_apply.py lenscompat` / `lenscompat-putback` (`LC16`/`LC17`, `libJit_a7r5_lensca.so` / `libJit_a7r5_lenscp.so`). No guarantee of faster AF, burst fps, or first-party parity. See [`contrib/a7r5/lensaf/README.md`](contrib/a7r5/lensaf/README.md).

## Optional: FX2-Style AWB Priority (`awbprio97_a7r5_v1` / `awbprio88_a7r5_v1`)

> **OFFLINE-EMULATED ONLY — not yet tested on physical hardware.**

Volatile `cpapp-b.bin` RX `LDRB.W` overrides (`0x24adfa` White / `0x24ae04` Ambience, 3 aligned 4-byte words; zero BK4/backup writes). `a7r5_apply.py awbprio` (`AW16`/`AW17`, `erlla-97` `-1/0/97`, default) or `awbprio-88` (`AE16`/`AE17`, `fx2-stock-88` `-1/0/88`, exact official `ILME-FX2 1.01` BK4 factory values), with `-putback`. No guarantee of improved white balance in every scene.

## Cine EI / Cine EI Quick / Dual Base ISO (OFFLINE-EMULATED ONLY)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.** Built from A7R V 4.00 `appFw.so` and verified in full Unicorn emulation (AArch64 ELF helper lifecycles + real `appFw.so` execution, including live `Backup_write` clamp across all 6 callers and all 11 Cine EI / Base ISO BKIDs chained cleanly after `CK37`), in `windows/tools/modding/a7r5/cineei/`:

- **`cineei_apply`** / **`cineei_putback`** / **`cineei_check`** (`cineei` / `cineei-putback` / `cineei-check`, steps `BK37` + `CB37` + `CE37` / `CE38` + `CB38` + `BK38` / `BK36` + `CB36` + `CE36`): **`ceiiso_a7r5_v1`** (`CB37`) clears HAITA rule `0x053CA630` `slot[1]` (`0x05AE9598 := 0`); **`cineei2_a7r5_v1`** (`CE37`) unlocks `Log Shooting` (`Cine EI Quick` / `Cine EI`), `Base ISO` (`800` / `2500`, `0x0E` / `0x13`), `Switch EI`, lowers 76 inhibit counters, and hooks `bk4_clamp_1`/`2` and `step8_seq_1`/`2` in disjoint Part 3 RX cave `0x016BC020..0x016C2020` + RW `.bss` `0x08E83C00..0x08E83D00`. `--cineei` also rides `apply` / `putback`.
- **`bkclamp3_a7r5_v1`** (`BK37`) hooks `Backup_write` at `STUB+4` (`0x016DB044`, chaining cleanly after `CK37` at `STUB+0` `0x016DB040`) so all 11 Cine EI / Base ISO BKIDs are clamped back to stock before flash save without mutating live RAM. If combining with `camid`, apply `camid` (`CK37`) before `cineei` (`BK37`), and put back `cineei` (`BK38`) before `camid` (`CK38`); cold boot returns to stock.

