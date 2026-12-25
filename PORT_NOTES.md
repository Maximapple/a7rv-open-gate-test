# A7R V 4.00 open gate: port notes

Status 2026-11-29 (kit 0.1): built from the firmware 4.00 files and emulated. **Not run on a camera.**

## The camera's software, in one paragraph

The A7R V (ILCE-7RM5, firmware 4.00) is the A7 IV's picture pipeline and display code on the FX30 generation's control object: the
picture records have the A7 IV's layout, the first scaler makes the A7 IV's 4336 x 2438 front end, the display (VDF) code is the A7 IV's
moved as one block, the encoder tables (av-cam) are the A7 IV's byte for byte with the 8K memory class of the 8K bodies, and the MP4
writer (libmpr) is the A7 IV's. The sensor is 9504 x 6336. Full-frame 4K (drive modes 0x880 and 0x8c0) reads it 2x2-binned over the full
width: a 16:9 window of 4752 x 2672 out of 4752 x 3168. The sensor's vertical window in that mode is three register-matrix cells of the
mode's own column (window flags, start block, half height).

## Steps

| Step | Design | What it changes |
|---|---|---|
| L5 / L6 | `ogsq_a7r5_v1` | register matrix column 11 (sensor mode 0x45, used by 0x880 and 0x8c0 only): flags 4 -> 0, start block 5 -> 0, half height 28 -> 0; six table spans (crop, receiver window 2672 -> 3168, phase detect, LC, read-out length 1393 -> 1641, geometry); the two picture records (first stage 4764 x 3188, squeezed by the first scaler into the stock 4336 x 2438 front end); the two stored drive-parameter records with the vertical sampling ratio 27/32, in the NTSC or the PAL variant the camera holds |
| R5 / R6 | `ogh2560_a7r5_v1` | the same window; the first scaler makes a 4336 x 2560 picture |
| B5 / B6 | `fhband_a7r5_v1` | diagnostic (test0): only the three matrix cells and the read-out length; two stored-record bytes |
| T5 / T6 | `ogbb_a7r5_v1` | diagnostic (test5): full-height sensor and tables, the stock-size 2,692-row stage taken from active row 496 |
| L16 / L17 | `outsz2560_a7r5_v1` | one word of the movie size table (0x1915bb8): 3840x2160 -> 3840x2560 |
| L19, N19 | `ogfile2560_hs_s_a7r5_v2` / `_v1` | 101 av-cam sites + 4 libmpr rows (XAVC HS 4K and XAVC S 4K encode at 2560 rows, 23.98p and 25p), v2 also the two MP4 header heights |
| M19 / M20 | `ogfile2560_hs_s_a7r5_v3` | v2 plus 29.97p (149 av-cam sites); `--rate30`. M20 is the put back of v1, v2 and v3 (their sites are v3's, with the same bytes) |
| I19 | `ogfilesi2560_a7r5_v1` | XAVC S-I 4K: 16 av-cam sites + 1 libmpr row |
| J19 / J20 | `ogfilesi2560_a7r5_v2` | the same plus 29.97p (24 sites); `--rate30`. J20 is the put back of either |
| S16 / S17 | `lcdfill_a7r5_v1` | the 3:2 rear panel: fit word of a 16:9 picture 3 -> 0 (fill) and the three focus-frame rectangles (7 words; the A7 IV's step). Sent only to rear panel type 3 |

No raw-write-buffer step (the stock unit, 26,040,064 bytes, holds the 4800 x 3188 stage at one byte per pixel), no resize-override step
(this body has none), no C-key preview routine, no playback step (the playback path is the A7 IV's, which plays 3840x2560 clips).

The stored records' timing variant: the write code accepts a camera only if exactly one variant (NTSC or PAL table) fits both records.
The band diagnostic changes two record bytes that are the same in both variants, so its library also lists four record bytes that
differ between the variants (+0xec, +0xed, +0xf0, +0xf1): it checks them and writes them back unchanged.

## Checked offline

- Sensor: the A7 IV's split planner rebuilds every A7R V picture-record pair byte for byte; the stored records come from the A7R V's own
  calculator run in emulation, stock and with the design's cells, NTSC and PAL.
- Encoder: every site ported 1:1 from the A7 IV / A1 designs; 30 emulation checks (20 more for 29.97p); the MP4 writer gives 3840x2560
  for all accepted 3840x2160 requests.
- Resize set-up emulated: first scaler 4336x2438 (the records'), output 3840x2560 with the size word.
- Screen: 33 emulated cases of the A7R V's own display code.
- Helper libraries: 185 emulated write cases (apply, repeat, put back, wrong guard, lost write, each sensor step against every other's
  state, other cameras' kits refused), 46 read cases (7 other bodies refused), 9 other kits' check libraries refused; runner self-tests
  and every launcher's dry run from the published tree.
- The published `helper/readcheck.c` is the source of all 21 write libraries: they rebuild from it byte for byte.

## Not known until an A7R V runs it

1. **Whether sensor mode 0x45 delivers 3,168 rows.** No stock mode reads it at full height (the stock full-height modes are the 3x3 live
   view and the full-resolution stills modes). On the A1 and A1 II (another sensor) the same kind of change left the image stage waiting
   for rows that never came, and the camera core forced a restart ('S-Ele Refresh ng'). test0 and test5 answer this.
2. The panel type bytes (rear 0x19e5ba8, viewfinder 0x19e5cd8; expected 3 = 3:2 and 2 = 4:3). Both read-only programs print them.
3. Whether the power switch alone clears the patch; whether a restart restores the stock state as on the A1 (expected: the command line
   has the same warm-boot settings).
4. The form of this body's kernel log and coprocessor log after a restart (the restart check knows the A1's form; the forced-exception
   address named in it, 0x4a22be, is read from this firmware).
5. The camera core's log areas (their addresses are inferred; on the A1 the same inference read zeros). Best effort.
6. In-camera playback of 3840x2560 clips; 29.97p; that the open-gate live view is a 16:9 frame holding the whole 3:2 area, as on the A7 IV.

## The crash record in a dump (kit 0.4, 2026-12-24)

A check and a dump end with WHAT THIS SAYS (`what_it_says.py`, the same file in every kit; this body's facts are `SAYS` in
`a7r5_run.py`): the steps in place, everything at stock after a run that ended in DONE, or a mixed state (the coprocessor at stock, the
encoder side not). A dump also reads the crash record. Texts and report only: no step, library, design or address of the kit changed.
Checked on the emulated results of the kit's own check and dump libraries (46 states of a model camera) and on made-up logs. The new
report has not run on a camera.

- **The log.** The coprocessor keeps its log at `0xe0000` (128 KB, `GOLK` header; the `cp_kprint_*.bin` files of a dump). It survives a
  restart, and a crash writes a record into it first: registers, stack, task, cause. Taking the battery out clears it. On the A1, A1
  II, A9 III and A7 IV the power switch was seen to clear it as well; on an A7R V nobody has looked. So the texts ask for both: do not
  switch it off, and leave the battery in, until `dump_info` has run.
- **The camera's own stop.** Task `CAM_VD_SEQUENCE`, data abort, pc `0x4a22be`, lr `0x4a22b1`. The function is at `0x4a2238`
  (`cpapp-b.bin`, load base `0x108000`). It counts frames that did not finish, and at 11 it writes to address 0 on purpose, right after
  the call that writes "FW: S-Ele Refresh ng force exception". Read from the firmware file; we have no crash record from an A7R V.
  jeromykovatana worked out the same stop on the ZV-E10 II (zve10ii-open-gate-test issues 3, 4 and 6); donisioloswijk122-oss (issue 3
  there) and preston-inter (issue 9 there) confirmed it from their own cameras' dumps.
- **The time in the text.** On the way from the function that runs at every frame, the word at sp + 4 is the last frame's time stamp (2
  MHz from the coprocessor's start; 32 bits, so it wraps after 35.8 minutes) and `r10` the number of frames counted since that start.
  The report gives a time only if the stack holds that way's return address (`0x4a249f` at sp + `0x14`) and the rate comes out between
  20 and 130 frames a second.
- **Two logs.** The report's first lines count restarts in the main processor's log, which on the A1 and A9 III keeps them until the
  battery is out. When this kit's values are in place, these lines say that the restart came before the steps: a restart would have
  undone them. Otherwise they say that it can have been in an earlier run. The closing session says "after the steps" only when the
  steps are gone and the coprocessor's own log has a crash record before each of its starts.
- **What the block looks at.** The sensor side, the output size, the encoder side and the screen words, each with the 3840 x 2560
  state's value. The real-rows step (R5), test5 (T5) and the full-height window (C16) write other values at some of these places: the
  block then names the run that did it, from the saved sessions, and does not call it a fault. The XAVC S-I, Big 6 and De-Squeeze steps
  change places that neither library reads: the block says so, and a saved run of only those does not count as the newest apply.
- **The closing session waits for a real unplug** (25 December). When a service session ends, the camera leaves USB by itself and
  comes back as a drive. The kernel logs in testers' dumps show how long that takes on the A1, A1 II and A9 III: 0.8 to 3.1 seconds
  (66 session ends). We have no such log from an A7R V. Kits up to 0.3 took any moment without the camera for the unplug, so the
  closing session could read the camera while it was still in Still. `wait_for_replug` in `a7r5_apply.py` now wants a cable that was
  out for 8 seconds in a row (`GONE`), as in the A1 and A1 II kits. A camera that restarts by itself can be away for longer: the
  session then goes on before anybody has unplugged the cable, and the dump says that the camera restarted. Every self-test and dry
  run with a closing session plays the wait against a made-up USB bus (`replug_selftest`): a gap of 3 seconds does not count, a
  longer one does. Not run on a camera.

Pinned library hashes are in `windows/tools/camera_tests/CT6_memory_read_check/a7r5_run.py`.
