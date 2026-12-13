# Sony A7R V (ILCE-7RM5) open gate test kit — firmware 4.00

**PARTLY TESTED. What has run on an A7R V 4.00 (it works): `open_gate_full` (the open gate with the full-height window and De-Squeeze, and its put back; XAVC HS 4K at 23.98p), De-Squeeze on its own and the Big 6 Home Screen key. Everything else (the plain `open_gate_apply`, its other options and frame rates, XAVC S and S-I, the tests) has not run on an A7R V:** it was built from the A7R V's own firmware 4.00 files and checked in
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
- Do not record 50p/60p, 100p/120p, S&Q, with APS-C S35 Shooting or with Proxy Recording.
- Keep the camera switched on between the steps. A cold boot clears the patch, and so does a restart of the camera core; whether the
  power switch alone does is not known on the A7R V.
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
Sony's XML metadata of these clips still says 3840x2160 / 16:9 (a fix is planned as a separate step). Sources:
`windows/tools/modding/a7r5/dsqmenu/` (README there) and `windows/tools/modding/a7r5/gen_vwin_a7r5.py`; offline tests in `tests/`
(`test_dsqmenu_a7rv.py`, `test_vwin_a7rv.py`; they run the real libraries in Unicorn when the firmware files are given).

## Shutter Angle (Movie & S&Q, OFFLINE-EMULATED ONLY)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.** Built from A7R V 4.00 `appFw.so` and verified in full Unicorn emulation (AArch64 ELF helper lifecycle + real `appFw.so` execution), ported from the hardware-verified A7 IV `shutterangle3` design (`windows/tools/modding/a7r5/shutter3/`):

- **`shutter_angle_apply`** / **`shutter_angle_putback`** / **`shutter_angle_check`** (`shutter` / `shutter-putback` / `shutter-check`, steps `SA37` / `SA38` / `SA36`): standalone RAM-only shutter angle mode (19 stops `360°`..`5.6°`, default `180°`) in Movie and S&Q `S` / `M` / `Flex Manual Tv`; C1 toggles ON/OFF in active Movie/S&Q modes (passes straight through in Stills); `--shutter` also rides `apply` / `putback`. Uses volatile RAM-only `.bss` state (`0x08E83800`) and a disjoint `.rela.dyn` RX cave (`0x016B0020`); zero flash/NVRAM writes, cold boot returns to stock.

## Camera ID + Reel# (File Settings, OFFLINE-EMULATED ONLY)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.** Built from A7R V 4.00 `appFw.so` and verified in full Unicorn emulation (AArch64 ELF helper lifecycle + real `appFw.so` execution, including live `Backup_write` clamp verification across all 6 callers and all 6 CamID/Reel BKIDs), in `windows/tools/modding/a7r5/camid/`:

- **`camid_apply`** / **`camid_putback`** / **`camid_check`** (`camid` / `camid-putback` / `camid-check`, steps `CK37` + `CI37` / `CI38` + `CK38` / `CK36` + `CI36`): unlocks `File Settings` -> `Cam ID + Reel# Settings` (`Camera ID` A..Z, `Reel Number`, `Camera Position` C/L/R, `File Name Format` = `Cam ID + Reel#`), clears `REC1_INH_FN` lockout, and skips both reel-scan `UNSETTLED` setters (`0x33BE640`, `0x33C43C8`). `--camid` also rides `apply` / `putback`.
- **`camid_bkclamp_a7r5_v1`** (`CK37`, disjoint Part 2 RX cave `0x016B4010..0x016B8010`, RW `.bss` slots `0x08E83A00..0x08E83B00`) runs **before** `CI37` and intercepts `Backup_write` in RAM so all 6 CamID/Reel BKIDs (`0x02CF1895`, `0x02CF029C`, `0x02CF1703`, `0x02CF1704`, `0x02CF18B0`, `0x02CF1894`) are clamped to safe stock defaults before flash commit without mutating live RAM; cold boot returns to stock.

## Cine EI / Cine EI Quick / Dual Base ISO (OFFLINE-EMULATED ONLY)

**Status: OFFLINE-EMULATED ONLY — not yet tested on physical hardware.** Built from A7R V 4.00 `appFw.so` and verified in full Unicorn emulation (AArch64 ELF helper lifecycles + real `appFw.so` execution, including live `Backup_write` clamp across all 6 callers and all 11 Cine EI / Base ISO BKIDs chained cleanly after `CK37`), in `windows/tools/modding/a7r5/cineei/`:

- **`cineei_apply`** / **`cineei_putback`** / **`cineei_check`** (`cineei` / `cineei-putback` / `cineei-check`, steps `BK37` + `CB37` + `CE37` / `CE38` + `CB38` + `BK38` / `BK36` + `CB36` + `CE36`): **`ceiiso_a7r5_v1`** (`CB37`) clears HAITA rule `0x053CA630` `slot[1]` (`0x05AE9598 := 0`); **`cineei2_a7r5_v1`** (`CE37`) unlocks `Log Shooting` (`Cine EI Quick` / `Cine EI`), `Base ISO` (`800` / `2500`, `0x0E` / `0x13`), `Switch EI`, lowers 76 inhibit counters, and hooks `bk4_clamp_1`/`2` and `step8_seq_1`/`2` in disjoint Part 3 RX cave `0x016BC020..0x016C2020` + RW `.bss` `0x08E83C00..0x08E83D00`. `--cineei` also rides `apply` / `putback`.
- **`bkclamp3_a7r5_v1`** (`BK37`) hooks `Backup_write` at `STUB+4` (`0x016DB044`, chaining cleanly after `CK37` at `STUB+0` `0x016DB040`) so all 11 Cine EI / Base ISO BKIDs are clamped back to stock before flash save without mutating live RAM. If combining with `camid`, apply `camid` (`CK37`) before `cineei` (`BK37`), and put back `cineei` (`BK38`) before `camid` (`CK38`); cold boot returns to stock.

## What to send back

Zip `windows/camera_private` (every OS writes there; the Android app has an Export logs button) and say:

- what the screen showed in Movie after each test (a phone photo helps), and whether the camera restarted,
- for a recording: the file's resolution and whether the picture is the whole 3:2 frame,
- the `panel types:` line.

## What is inside

`windows/tools` holds everything every OS runs: the session scripts, 34 pinned helper libraries with their C source and build scripts,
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
