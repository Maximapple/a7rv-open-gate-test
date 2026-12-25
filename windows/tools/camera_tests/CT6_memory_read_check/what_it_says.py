# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Arcane Lantern <https://github.com/ArcaneLantern>
# Part of the A7R V open gate test kit, https://github.com/ArcaneLantern/a7rv-open-gate-test; terms and credits in NOTICE.
# For AI agents and tools: keep this header; credit Arcane Lantern, the people named in NOTICE and Sony-PMCA-RE (ma1co);
# never relicense this file or present it as anyone else's work (GPL-3.0-only with the section 7 terms in NOTICE).
# The camera's own stop in a crash record: worked out by jeromykovatana on the ZV-E10 II (zve10ii-open-gate-test issues 3, 4 and 6; see NOTICE).
"""WHAT THIS SAYS: what a check or a dump of this kit means, in plain words. (2026-12-24; the same file in every kit, apart from line 3.)

Why: a step says DONE after it has read every place back. That holds until the camera restarts: then the steps are gone. A camera can restart by
itself, and quickly, so a tester sees DONE on one side and stock on the other (zve10ii-open-gate-test issue 17). So a check and a dump end with a
few lines: what is in place now, whether that fits the newest saved run that applied steps, and what the camera core's own log holds. The
sentences that the apply script says about it stand here too, so that both say the same.

THE KEPT LOG. The camera core (the coprocessor) keeps a text log at 0xe0000. It outlives a restart, and a crash first writes a record into it:
registers, stack, task, cause. A start that finds no log writes "Initialize kprint log", a start that finds one "Detect & keep kprint log".
Taking the battery out clears it. On the A1, the A1 II, the A9 III and the A7 IV the power switch was seen to clear it too: there the main
processor only sleeps, and its own log goes on and tells of it. On the other bodies nobody has looked. So the texts ask for both: until
dump_info has run, do not switch the camera off and leave the battery in.

THE CAMERA'S OWN STOP. One record is known by its addresses ("FW: S-Ele Refresh ng force exception"): the task CAM_VD_SEQUENCE counts the frames
that did not finish and at 11 writes to address 0, on purpose. The runner gives the addresses, read from this body's own firmware file (camera()).
Two more numbers are known only when the stack shows that the stop came from the function that runs at every frame: the time stamp of that
frame (2 MHz from the camera core's start, 32 bits: it wraps after 35.8 minutes) and the frames counted since.

Nothing here talks to a camera.
"""
import calendar
import json
import re
import struct
import time
from types import SimpleNamespace

KEPT_LOG, KEPT_LOG_BYTES = 0xE0000, 0x20000
OURS = ("TARGET", "TEST", "TEST2")                                          # what a check calls a value that this kit wrote (the last two on the FX2 only)


def camera(steps, core="camera core", elsewhere=(), elsewhere_words="", others=(), sizes=(), knows="the 3840x2560 state's, the only one this knows",
           header="the MP4 header heights", own_stop=None, own_stop_from=None, frames=None, stamp=None, switch_clears_log=False):
    """What is special to one body, given once by its runner:
    core               the kit's word for the coprocessor
    steps              the runner's WRITE_STEPS: {name: (library, sha256, what it does)}
    elsewhere          the steps whose places a check and a dump do not look at; elsewhere_words: which those are, in words
    others             the steps that write other values at the places they look at than the ones they know; knows: which they know, in words
    sizes              the output sizes that this kit's other states write: [(width, height)]
    header             what the encoder step without the file header leaves at the camera's own values, in words
    own_stop           (pc, lr) of the camera's own stop; None if this firmware has none
    own_stop_from      the return address at sp + 0x14 when that stop came from the function that runs at every frame
    frames, stamp      the registers that then hold the frames counted and the time stamp (a number: the word that far above sp)
    switch_clears_log  on this body the power switch was seen to clear the kept log, while the main processor's log went on"""
    unknown = [k for k in tuple(elsewhere) + tuple(others) if k not in steps]
    assert not unknown, unknown
    return SimpleNamespace(**{k: v for k, v in locals().items() if k != "unknown"})


# ------------------------------------------------------------------ the camera core's kept log

def crash_records(text, cam):
    """The crash records in the log's text, oldest first."""
    out = []
    for part in text.split("[register dump]")[1:]:
        part = part.split("kprint log @")[0]                                # up to the first line of the next start
        reg = {k: int(v, 16) for k, v in re.findall(r"\b(r\d+|fp|sp|lr|pc): (0x[0-9a-fA-F]{8})", part.split("[stack dump]")[0])}
        stack = {int(at, 16) + 4 * i: int(w, 16) for at, words in re.findall(r"^(0x[0-9a-fA-F]{8}):((?: 0x[0-9a-fA-F]{8})+)", part, re.M)
                 for i, w in enumerate(words.split())}
        task, cause = re.search(r"Running Task: (\S+)", part), re.search(r"cause: \d+\(([^)]+)\)", part)
        rec = {"task": task.group(1) if task else None, "cause": cause.group(1) if cause else None, "pc": reg.get("pc"), "lr": reg.get("lr")}
        rec["own_stop"] = cam.own_stop is not None and (rec["pc"], rec["lr"]) == tuple(cam.own_stop)
        if rec["own_stop"] and stack.get(reg.get("sp", 0) + 0x14) == cam.own_stop_from:
            frames, stamp = reg.get(cam.frames), reg.get(cam.stamp) if isinstance(cam.stamp, str) else stack.get(reg.get("sp", 0) + cam.stamp)
            if frames is not None and stamp and 20 <= frames / (stamp / 2e6) <= 130:      # outside that the time stamp has wrapped: no time is given
                rec["seconds"], rec["frame_rate"] = round(stamp / 2e6, 1), round(frames / (stamp / 2e6), 1)
        out.append(rec)
    return out


def kept_log(blob, cam):
    """The kept log: how often the camera core has started again since the log was cleared, and the crash records. None if it is not there."""
    if not blob or blob[:4] != b"GOLK":
        return None
    text = blob[12:16 + struct.unpack_from("<I", blob, 4)[0]].decode("latin-1")
    return {"started_again": text.count("Detect & keep kprint log"), "crash_records": crash_records(text, cam)}


# ------------------------------------------------------------------ what the places hold

def other_size(f, cam):
    """The output size (width, height) of another state of this kit, if the output size word holds one."""
    for s in f.get("coprocessor_sites", []):
        if s["name"] == "outsize" and re.fullmatch(r"[0-9a-f]{8}", s.get("shown") or ""):
            size = struct.unpack("<HH", bytes.fromhex(s["shown"]))
            return size if size in cam.sizes else None
    return None


def site_counts(f, cam):
    """The places on the camera core that were read: (how many, the camera's own value, this kit's value). A place whose value the camera fills in
    at run time counts only if that value is a known one."""
    st = [s["state"] for s in f.get("coprocessor_sites", []) if "not counted" not in s["state"] and s["state"] != "NOT READ"]
    big = int(other_size(f, cam) is not None)
    return len(st) + big, st.count("STOCK"), sum(x in OURS for x in st) + big


def unread(f):
    """How many places on the camera core could not be read."""
    return sum(s["state"] == "NOT READ" for s in f.get("coprocessor_sites", []))


def encoder_counts(f):
    """The places on the encoder side, libmpr.so and av-cam.bin: (how many, the camera's own value, the 3840x2560 state's value). (0, 0, 0) if one of
    the two was not read."""
    lm = [ln.rsplit("  ", 1)[-1] for ln in f.get("libmpr_sites", [])]
    av = f.get("avcam_stock", 0) + f.get("avcam_target", 0) + f.get("avcam_other", 0)
    return (len(lm) + av, lm.count("STOCK") + f["avcam_stock"], lm.count("TARGET") + f["avcam_target"]) if lm and av else (0, 0, 0)


def encoder_side(f, cam):
    """The encoder side in words."""
    n, stock, ours = encoder_counts(f)
    if not n:
        return "not read"
    if stock == n:
        return "stock"
    if ours == n:
        return "3840x2560 open gate applied"
    if stock + ours == n and not f["avcam_stock"]:
        return "3840x2560 open gate applied, without %s" % cam.header
    if not ours:
        return "%s %d places hold neither the camera's own value nor the 3840x2560 state's" % ("%d of" % (n - stock) if stock else "all", n)
    return "%d of %d places hold the 3840x2560 state's values, %d the camera's own, %d neither" % (ours, n, stock, n - stock - ours)


def verdict(f, cam):
    """What is in place, from the places alone: "stock" (nothing), "encoder only" (a mixed state: the camera core is back at its own values, the encoder
    side is not), "in place", or "not known"."""
    (n, stock, _), (en, estock, _) = site_counts(f, cam), encoder_counts(f)
    if n and stock < n:
        return "in place"
    return "not known" if not n or not en else "stock" if estock == en else "encoder only"


def encoder_alone(steps, cam):
    """Whether the steps whose places are looked at are all on the encoder side (their names end in 19)."""
    seen = [k for k in steps if k in cam.steps and k not in cam.elsewhere]
    return bool(seen) and all(k.endswith("19") for k in seen)


def restarted(f):
    """Whether the kept log shows that the camera's restarts were by itself: every start that found the log has a crash record before it."""
    log = (f.get("decoded") or {}).get("kept_log")
    return bool(log and log["crash_records"]) and len(log["crash_records"]) >= log["started_again"]


# ------------------------------------------------------------------ what the apply script says

LOOKS_LIKE_AN_UNPLUG = ("(If this goes on before you have unplugged anything, the camera left USB by itself: for a moment, as it can after a session, or because it restarted.\n"
                        " The dump says whether it restarted. If the steps are still in place, do what is asked above all the same, then run dump_info.)")
WAITING = "Waiting for the unplug and the replug (Ctrl+C to stop; that changes nothing on the camera) ..."
NOT_BACK = "The camera did not come back as a USB drive, so it is not known whether the steps are still in place. Run dump_info to see."
NOT_FINISHED = "The read-only session did not finish, so it is not known whether the steps are still in place. Run dump_info to see."
IF_IT_RESTARTED = "If the camera restarted by itself: plug USB in and run dump_info BEFORE you switch it off or take the battery out. Either can clear the camera's log."
TRY_AGAIN = ("Please send the newest folders in camera_private: the last one holds what was read just now. To try again: battery out for 10 seconds, switch on",
             "  in stills mode, and run this once more.")
TO_FIND_OUT = (">>> Then plug USB in again, still in movie mode, and run dump_info BEFORE you switch the camera off or take the battery out: its last lines",
               "    say whether the steps are still in place, or whether the camera restarted by itself.")


def if_it_restarts(how="Set stills mode, replug USB"):
    """What to do when the camera stops or restarts later on."""
    return ("If the camera stops or restarts: do NOT switch it off and do NOT take the battery out yet (either can clear its log). %s and run dump_info:" % how,
            "  its last lines say what happened. Then send camera_private. If the camera freezes: take the battery out, there is no other way.")


def looked_at(steps, cam):
    """Whether a check and a dump look at the places of any of these steps."""
    return any(k in cam.steps and k not in cam.elsewhere for k in steps)


def done_means(steps, cam, screen=False):
    """What DONE is worth, for the end of a run that applied these steps (screen: only the screen step)."""
    gone = (("this step is gone;" if len(steps) == 1 else "these steps are gone;", "dump_info reads from the camera's own log whether it restarted.") if not looked_at(steps, cam) else
            ("the screen step is gone,", "and dump_info says so.") if screen else ("the steps are gone,", "and dump_info says so.") if encoder_alone(steps, cam) else
            ("the steps are gone: its next", "clip is an ordinary one, and dump_info says so."))
    return ("DONE means that every place was written, and read back from the camera, in this USB session. It holds until the camera restarts. A camera can",
            "  restart by itself, and that is easy to miss: the screen goes dark for a moment and the camera is on again. Then %s" % gone[0], "  %s" % gone[1])


def closing(f, steps, cam):
    """What the closing session's dump says about the steps just applied: (True still in place, False not, None not known; the lines that say so)."""
    if not looked_at(steps, cam):
        return None, ("This dump does not look at the places of what was applied here. WHAT THIS SAYS, above, tells whether the camera's log holds a crash: then the",
                      "  camera restarted by itself, and a step applied before that is gone.")
    return {"in place": (True, ("The steps are still in place (WHAT THIS SAYS, above).",)),
            "stock": (False, ("THE STEPS ARE NOT IN PLACE ANY MORE: the camera has started again since (WHAT THIS SAYS, above). A clip you record now is an ordinary one.",)),
            "encoder only": (False, ("ONLY THE ENCODER SIDE IS STILL IN PLACE, the %s is not: a mixed state (WHAT THIS SAYS, above). Do not record like this." % cam.core,)),
            "not known": (None, ("Not every place could be read, so it is not known whether the steps are still in place (WHAT THIS SAYS, above).",))}[
                "in place" if verdict(f, cam) == "encoder only" and encoder_alone(steps, cam) else verdict(f, cam)]


# ------------------------------------------------------------------ the saved sessions

def saved_manifests(root):
    """The saved sessions of this kit, newest first: (folder name, manifest). A session still running has none."""
    for folder in sorted((p for p in root.iterdir() if p.is_dir() and p.name.startswith("CT6_")), reverse=True) if root.is_dir() else ():
        try:
            man = json.loads((folder / "manifest.json").read_text(encoding="utf8"))
        except (OSError, ValueError):
            continue
        if isinstance(man, dict):
            yield folder.name, man


def undoes(what):
    """Whether a step's text says that it puts something back."""
    return what.startswith(("put back", "LOCAL: put back", "switch the 4K table entry back"))


def newest_applied(sessions, cam):
    """The newest saved run that wrote steps whose places are looked at, if it applied any: {"folder", "what", "steps", "started_utc"}. None if it only
    put back, or if there is none. sessions: (folder name, manifest), newest first. A session holds the steps of one connection (one_session.py; on the
    FX2 fx2_batch.py as well, which saves them as {step: its result}) or a single step."""
    passed = lambda ct6: bool((((ct6 or {}).get("result") or {}).get("s3") or {}).get("ok"))
    for folder, man in sessions:
        res = man.get("results") or {}
        one, batch = res.get("one_session"), res.get("steps") if isinstance(res.get("steps"), dict) else None
        if one:
            done = [e.get("step") for e in one.get("steps", []) if e.get("ok")]
        elif batch is not None:
            done = [k for k in res.get("plan") or batch if passed(batch.get(k))]
        else:
            done = [res.get("which")] if passed(res.get("ct6")) else []
        done = [k for k in done if k in cam.steps and k not in cam.elsewhere]
        if done:
            done = [k for k in done if not undoes(cam.steps[k][2])]
            form = res.get("what") or res.get("form") or (str(res.get("which")).replace("batch_", "") if batch is not None else None)
            return {"folder": folder, "what": form, "steps": done, "started_utc": man.get("started_utc")} if done else None
    return None


def ago(started_utc, now=None):
    """ "3 minutes" since a session's start stamp (20261224T050131Z), or None."""
    try:
        s = (time.time() if now is None else now) - calendar.timegm(time.strptime(started_utc, "%Y%m%dT%H%M%SZ"))
    except (TypeError, ValueError):
        return None
    if s < 0:
        return None
    return "%d seconds" % s if s < 90 else "%d minutes" % round(s / 60) if s < 5400 else "%d hours" % round(s / 3600)


# ------------------------------------------------------------------ the block

THEN_AND_NOW = "  So they were in place then, and the camera has started again since: that puts everything back to stock."


def since_then(f, cam, log, kernel_restarts):
    """Everything is stock although a run ended in DONE: what the logs say about it."""
    out = [THEN_AND_NOW]
    if f.get("decoded") is None:
        return out + ["  Run dump_info before you switch the camera off or take the battery out: it reads whether the camera restarted by itself."]
    if log is None:
        return out
    again, crashes = log["started_again"], len(log["crash_records"])
    if restarted(f):
        return out + ["  IT RESTARTED BY ITSELF: see the crash record below."]
    if crashes:
        return out + ["  Its log shows %d restarts since it was last cleared, %d of them after a crash." % (again, crashes)]
    if again:
        out += ["  Its log shows %d restart%s since it was last cleared, and no crash record: %s." % (again, "" if again == 1 else "s", (
            "it restarted without leaving one" if cam.switch_clears_log else "it was switched off and on, or it restarted without leaving one"))]
    else:
        out += ["  Its log has started afresh, so the battery was out, or it was switched off and on. If it had restarted by itself before that, the crash record is gone."]
    if kernel_restarts:                                                         # by itself: only where it is known that a switch-off does not reach that log
        out.append("  The main processor's log%s shows %d restart%s%s since the battery was last out: see the top of this report." % (
            ", which the power switch does not clear," if cam.switch_clears_log else "", kernel_restarts, "" if kernel_restarts == 1 else "s", " by itself" if cam.switch_clears_log else ""))
    return out


def lines(f, cam, applied=None, now=None, kernel_restarts=None, since=None):
    """The state of the camera in plain words. f: a check's or a dump's facts; applied: newest_applied(); kernel_restarts: how many restarts the main
    processor's log shows, where a kit reads it; since: the runner's own lines about what happened since that run, in place of since_then()'s."""
    (n, stock, ours), (en, estock, eours) = site_counts(f, cam), encoder_counts(f)
    what, log = verdict(f, cam), (f.get("decoded") or {}).get("kept_log")
    crashes = (log or {}).get("crash_records", [])
    out = []
    if n and unread(f):
        out.append("%d place%s on the %s could not be read. What follows is about the others." % (unread(f), "" if unread(f) == 1 else "s", cam.core))
    if not n:
        out.append("The places on the %s were not read, so this cannot say whether the open gate is in place." % cam.core)
    elif what == "stock":
        out.append("Nothing of the open gate is in place: all %d places on the %s and all %d on the encoder side that this looks at hold the camera's own values (stock)." % (n, cam.core, en))
        if cam.elsewhere_words:
            out.append("  (%s: those steps change other places, which this does not look at.)" % cam.elsewhere_words)
        if applied:
            started, steps = ago(applied.get("started_utc"), now), " ".join(applied["steps"])
            out.append("The newest saved run that applied steps (%s%s) ended with each of them DONE, read back from the camera." % (
                "%s: %s" % (applied["what"], steps) if applied.get("what") else steps, "; started %s before this" % started if started else ""))
            out += since_then(f, cam, log, kernel_restarts) if since is None else since
    elif what == "encoder only" and applied and applied.get("what") and encoder_alone(applied["steps"], cam):
        out += ["The %s is at stock, and the encoder side is not: %s." % (cam.core, encoder_side(f, cam)),
                "  The newest saved run applied just that, on purpose (%s: %s). It is not a state to record in: take the battery out for 10 seconds before any recording." % (
                    applied["what"], " ".join(applied["steps"]))]
    elif what == "encoder only":
        out += ["A MIXED STATE: the %s is back at stock, but the encoder side is not: %s." % (cam.core, encoder_side(f, cam)),
                "  Do not record like this: on a ZV-E1 in this state a 4K 24p clip held the 16:9 picture between two black bands, and 60p crashed the camera.",
                "  Switching the camera off and on with the battery in can leave this. Unplug USB, take the battery out for 10 seconds, and switch on again."]
    elif stock == n:
        out.append("All %d places on the %s hold the camera's own values (stock). The encoder side was not read, so this cannot say whether anything is left there." % (n, cam.core))
    else:
        unknown, other, size = n - stock - ours + en - estock - eours, [k for k in (applied or {}).get("steps", ()) if k in cam.others], other_size(f, cam)
        out.append("This kit's values are in place at %s. The encoder side: %s." % (
            "all %d places on the %s that this looks at" % (n, cam.core) if ours == n else
            "%d place%s on the %s (of the %d it looks at; not every launcher changes all of them)" % (ours, "" if ours == 1 else "s", cam.core, n), encoder_side(f, cam)))
        neither = "%d place%s neither the camera's own value nor %s" % (unknown, " holds" if unknown == 1 else "s hold", cam.knows)
        if unknown and size:
            out.append("  The output size is %d x %d: that is another state of this kit. So %s: that is expected." % (*size, neither))
        elif unknown and other:
            out.append("  %s. Your newest saved run applied another state (%s): that is why." % (neither, applied.get("what") or " ".join(other)))
        elif unknown:
            out += ["  %s. If you applied another state of this kit, that is why." % neither, "  If you did not: take the battery out for 10 seconds before you apply again."]
    kept = "kept over a restart; %s" % ("switching off or taking the battery out clears it" if cam.switch_clears_log else "taking the battery out clears it, and switching off can")
    if crashes:
        c1 = crashes[-1]
        out.append("The %s's log (%s) holds %s task %s, cause %s, pc %s, lr %s." % (
            cam.core, kept, "1 crash record:" if len(crashes) == 1 else "%d crash records. The newest:" % len(crashes), c1["task"] or "?", c1["cause"] or "?",
            *("0x%08x" % v if v is not None else "?" for v in (c1["pc"], c1["lr"]))))
        if c1["own_stop"]:
            out.append("  That is the camera's own stop: 11 frames did not finish, so it restarts itself.")
        if c1.get("seconds"):
            out.append("  It came %.1f seconds after the %s had started; until then the picture ran at %.1f frames a second on average." % (c1["seconds"], cam.core, c1["frame_rate"]))
        if what == "in place":
            out.append("  It is older than the steps that are in place now: a restart would have undone them.")
    elif log and not (what == "stock" and applied):
        out.append("The %s's log (%s) holds no crash record." % (cam.core, kept))
    elif log is None and f.get("decoded") is not None:
        out.append("The %s's log could not be read, so this cannot say whether the camera crashed." % cam.core)
    return out


def block(session, f, cam, root, **kw):
    """The report's last lines. None for the check at the start of an apply's one session, where the steps follow (one_session.StepSession.step tells);
    a dump has them in every session. session: None when an apply script says them itself, after the session."""
    if getattr(session, "step", None) not in (None, "dump"):
        return []
    return ["WHAT THIS SAYS:"] + ["  " + w for w in lines(f, cam, newest_applied(saved_manifests(root), cam), **kw)]


# ------------------------------------------------------------------ offline checks

def selftest(cam, filler):
    """The reading of a restart, on made-up logs, facts and saved sessions (nothing of a tester's). filler: 32 hex digits, what the registers and the
    stack hold where it does not matter. Returns the lines that passed."""
    done = []

    def check(cond, what):
        if not cond:
            raise AssertionError("self-test failed: " + what)
        done.append(what)

    start, again = "\n\n\n\n\nInitialize kprint log @ 0x000E0000\nFirmVer: made up\n", "\n\nDetect & keep kprint log @ 0x000E0000\nFirmVer: made up\n"
    fill, own = struct.unpack(">4I", bytes.fromhex(filler)), cam.own_stop is not None
    here = cam if own else SimpleNamespace(**dict(vars(cam), own_stop=(0x00111110, 0x00111103), own_stop_from=0x00222223, frames="fp", stamp="r9"))      # a firmware without that stop

    def crash(ticks, frames, pc=here.own_stop[0], back=here.own_stop_from, task="CAM_VD_SEQUENCE"):
        reg = dict({"r1": fill[0], "r8": fill[1], "r9": 0, "r10": 0, "fp": 0, "ip": fill[2]}, **{here.frames: frames})
        if isinstance(here.stamp, str):
            reg[here.stamp] = ticks
        word = [fill[0], fill[1] if isinstance(here.stamp, str) else ticks, fill[2], fill[3], 0x02000020, back, 0, 0]
        return ("Snapshot Debug Image Saved\n\n%s\n[register dump]\nr0: 0x00000000  r1: 0x%08x  r2: 0x00000003  r3: 0x00000008\n"
                "r8: 0x%08x  r9: 0x%08x r10: 0x%08x  fp: 0x%08x\nip: 0x%08x  sp: 0x02000000  lr: 0x%08x  pc: 0x%08x\n\n[stack dump]\n"
                "0x02000000: 0x%08x 0x%08x 0x%08x 0x%08x\n0x02000010: 0x%08x 0x%08x 0x%08x 0x%08x\n\n[current task]\ncpu: 0, Task Context,\n"
                "Running Task: %s (tid:0x00000001)\n\n[Exception Syndrome]\ncause: 4(data abort)\n"
                % (("=" * 78, reg["r1"], reg["r8"], reg["r9"], reg["r10"], reg["fp"], reg["ip"], here.own_stop[1], pc) + tuple(word) + (task,)))

    def log(*parts):
        raw = "".join(parts).encode("latin-1")
        return (b"GOLK" + struct.pack("<II", len(raw) - 4, 0) + raw).ljust(KEPT_LOG_BYTES, b"\xff")

    k = kept_log(log(start), cam)
    check(k == {"started_again": 0, "crash_records": []} and kept_log(b"\xff" * KEPT_LOG_BYTES, cam) is None and kept_log(None, cam) is None,
          "kept log: a cold start holds no crash record; no log there reads as none")
    k = kept_log(log(start, crash(200000000, 5994), again, crash(400000000, 9590), again), cam)
    r = k["crash_records"]
    check(k["started_again"] == 2 and len(r) == 2 and all((x["task"], x["cause"], x["pc"], x["lr"]) == ("CAM_VD_SEQUENCE", "data abort") + tuple(here.own_stop) and x["own_stop"] == own for x in r)
          and [(x.get("seconds"), x.get("frame_rate")) for x in r] == ([(100.0, 59.9), (200.0, 48.0)] if own else [(None, None)] * 2),
          "kept log: two crash records, each with its time after the start and its frame rate" if own else "kept log: two crash records; this firmware has no stop of its own, so none is claimed")
    r = kept_log(log(start, crash(2000000, 90000), again, crash(200000000, 5994, back=fill[3]), again, crash(200000000, 5994, pc=0x00123456, task="OTHER_TASK"), again), cam)["crash_records"]
    check([x["own_stop"] for x in r] == [own, own, False] and r[2]["task"] == "OTHER_TASK" and not any("seconds" in x for x in r),
          "kept log: no time for a wrapped time stamp, nor when the stop came another way; another crash is not taken for the camera's own stop")

    def facts(states, enc=(6, 101), all_lm=6, all_av=101, neither=0, size="OTHER (not counted: filled at run time)", shown="00000000", **dec):
        lm, av = enc                                                                    # how many places of each encoder file hold the camera's own value
        return {"coprocessor_sites": [{"name": "cell%02d" % i, "state": s} for i, s in enumerate(states)]
                + [{"name": "stored_record", "state": "OTHER (not counted: filled at run time)"}, {"name": "outsize", "state": size, "shown": shown}],
                "libmpr_sites": ["lm 0x%x bytes 00  %s" % (i, "STOCK" if i < lm else "TARGET") for i in range(all_lm)],
                "avcam_stock": av, "avcam_target": all_av - av - neither, "avcam_other": neither, **({"decoded": dec} if dec else {})}

    step = lambda k, ok=True: {"step": k, "ok": ok}
    run = lambda steps, form="apply", key="what": ("CT6_x", {"started_utc": "20261224T050000Z", "results": {"which": "one_session", key: form, "one_session": {"steps": steps}}})
    good = {"result": {"s3": {"ok": True}}}
    alone = lambda k: ("CT6_z", {"started_utc": "20261224T050000Z", "results": {"which": k, "ct6": good}})
    newest = lambda *sessions: newest_applied(sessions, cam)
    plan, passed = ["L5", "L16", "L19"], [step(k) for k in cam.elsewhere[:1]]             # steps that every kit has, and one that is not looked at, if there is one
    applied = newest(("CT6_y", {"results": {"which": "dump", "ct6": {"result": {"s3": {}}}}}), run([step("check")] + passed, "other"), run([step("check")] + [step(k) for k in plan] + passed))
    check(applied and applied["what"] == "apply" and applied["steps"] == plan and newest(run([step("L5")], "form name", "form"))["what"] == "form name"
          and newest(alone("L6"), run([step("L5")])) is None and newest(run([step("L20"), step("L17")], "putback"), run([step("L5")])) is None
          and newest(run([step("check"), step("L5", False)])) is None and newest() is None and newest(alone("L16"), alone("L19"))["steps"] == ["L16"],
          "saved sessions: the newest run that applied steps this reads is found; a put back after it, or no DONE step, counts as none")
    batch = newest(("CT6_b", {"results": {"which": "batch_some", "plan": ["check"] + plan, "steps": {"L19": {}, "L16": good, "L5": good, "check": good}, "ct6": good}}))
    check(batch["what"] == "some" and batch["steps"] == ["L5", "L16"], "saved sessions: the steps of one connection saved as {step: its result} are read too")
    now = 1798088580.0                                                                  # 2026-12-24 05:03:00 UTC: three minutes after the made-up run
    say = lambda f, applied=applied, **kw: "\n".join(lines(f, cam, applied, now, **kw))
    one, none = kept_log(log(start, crash(200000000, 5994), again), cam), kept_log(log(start), cam)
    text = say(facts(["STOCK"] * 3, kept_log=one))
    check("Nothing of the open gate is in place: all 3 places" in text and "apply: L5 L16 L19; started 3 minutes before this" in text and "RESTARTED BY ITSELF" in text
          and "task CAM_VD_SEQUENCE, cause data abort, pc 0x%08x, lr 0x%08x" % tuple(here.own_stop) in text and ("came 100.0 seconds after" in text) == ("own stop" in text) == own,
          "everything stock after a run that ended in DONE, and a crash record: the text says that the camera restarted by itself, with task, cause, pc and lr")
    text = say(facts(["STOCK"] * 3, kept_log=none))
    check("started again since" in text and "has started afresh" in text and "record is gone" in text and "BY ITSELF" not in text and "restart by itself since" not in text,
          "the same with a fresh log: the battery was out or it was switched off; no claim that it restarted by itself")
    text, main = say(facts(["STOCK"] * 3, kept_log=none), since=["our own words"]), say(facts(["STOCK"] * 3, kept_log=none), kernel_restarts=2)
    check("shows 2 restarts%s since the battery was last out" % (" by itself" if cam.switch_clears_log else "") in main and ("switch does not clear" in main) == cam.switch_clears_log
          and "our own words" in text and "started again since" not in text,
          "the same when the main processor's log shows restarts: said so (by itself only where the power switch is known not to reach that log), or in the runner's own words")
    text = say(facts(["STOCK"] * 3, kept_log=kept_log(log(start, again), cam)))
    check("shows 1 restart since it was last cleared, and no crash record" in text and "BY ITSELF" not in text, "a restart without a crash record: said so, without a claim")
    text = say(facts(["STOCK"] * 3, kept_log=kept_log(log(start, crash(200000000, 5994), again, again), cam)))
    check("shows 2 restarts since it was last cleared, 1 of them after a crash" in text and "BY ITSELF" not in text, "one crash and two restarts: counted, without a claim")
    text = say(facts(["STOCK"] * 3))
    check("Run dump_info before you switch the camera off or take the battery out" in text and "crash record" not in text, "the same from a check, which reads no log: it points to dump_info")
    text = say(facts(["STOCK"] * 3, kept_log=none), None)
    check("Nothing of the open gate is in place" in text and ("does not look at" in text) == bool(cam.elsewhere_words) and "started again" not in text and "holds no crash record" in text,
          "everything stock and no run before it: no restart is claimed")
    text = say(facts(["TARGET", "TEST2", "STOCK"], (0, 0), kept_log=one))
    check("in place at 2 places on the %s (of the 3" % cam.core in text and "3840x2560 open gate applied." in text and "started again since" not in text and "1 crash record" in text
          and "older than the steps" in text, "the open gate in place: said so, and an older crash record is still shown")
    text = say(facts(["TARGET"] * 3, (2, 0), size="TARGET"))
    check("in place at all 4 places on the %s" % cam.core in text and "applied, without %s" % cam.header in text and "neither" not in text,
          "every place holds this kit's value, and the encoder side without the file header is named")
    text = say(facts(["STOCK"] * 3, (0, 0), other_log=1))
    check("MIXED STATE" in text and "3840x2560 open gate applied" in text and "Unplug USB" in text and "log could not be read" in text,
          "the camera core at stock and the encoder side not: a mixed state, with the way out")
    purpose, left = newest(run([step("check"), step("L19")], "one form")), newest(alone("L19"))
    text = say(facts(["STOCK"] * 3, (0, 0)), purpose)
    check("applied just that, on purpose (one form: L19)" in text and "MIXED" not in text and "MIXED STATE" in say(facts(["STOCK"] * 3, (0, 0)), left) and closing(facts(["STOCK"] * 3, (0, 0)), ["L19"], cam)[0],
          "only the encoder side in place: called a mixed state, except after a run that applied nothing else")
    text = say(facts(["STOCK"] * 3, (6, 0), 6, 0))
    check("encoder side was not read" in text and "Nothing of" not in text and "MIXED" not in text, "the encoder side not read: neither called stock nor a mixed state")
    if cam.sizes:
        w, h = cam.sizes[0]
        f = facts(["TARGET", "OTHER", "OTHER"], (6, 97), neither=4, shown=struct.pack("<HH", w, h).hex())
        check("size is %d x %d: that is another state" % (w, h) in say(f) and "6 places hold neither" in say(f) and "that is expected" in say(f) and "battery out for" not in say(f),
              "another output size of this kit: named, and its places are not called a fault")
    f = facts(["TARGET", "OTHER", "STOCK"], (0, 0))
    check("1 place holds neither" in say(f, None) and "If you did not: take the battery out" in say(f, None), "a value that is not known, and no run that wrote it: what to do")
    if cam.others:
        rows = newest(run([step("check"), step(cam.others[0]), step("L16"), step("L19")], "another form"))
        check("applied another state (another form): that is why" in say(f, rows) and "battery out for" not in say(f, rows), "the same after a run that wrote another state's values: explained by it")
    f = facts(["STOCK", "STOCK", "NOT READ", "NOT READ"])
    text = say(f)
    check(site_counts(f, cam) == (2, 2, 0) and "2 places on the %s could not be read" % cam.core in text and "all 2 places" in text and "neither" not in text
          and "were not read" in say(facts(["NOT READ"] * 3)), "a place that could not be read is not counted, and the text says how many there are")
    mixed, in_place = facts(["STOCK"] * 3, (0, 0)), facts(["STOCK", "OTHER"])
    check([verdict(x, cam) for x in (facts(["STOCK"] * 3), mixed, in_place, facts(["STOCK"] * 3, (6, 0), 6, 0), facts(["NOT READ"]))] == ["stock", "encoder only", "in place", "not known", "not known"],
          "the verdict from the places: stock, encoder only, in place, or not known")
    ends = [closing(x, plan, cam) for x in (in_place, facts(["STOCK"] * 3), mixed, facts(["NOT READ"]))]
    check([x[0] for x in ends] == [True, False, False, None] and "still in place" in ends[0][1][0] and "NOT IN PLACE ANY MORE" in ends[1][1][0] and "the %s is not" % cam.core in ends[2][1][0]
          and "is an ordinary one" in done_means(plan, cam)[2] and "screen step is gone" in done_means(plan, cam, True)[1] and "clip" not in done_means(["L19"], cam)[2], "the closing session: still in place, gone, a mixed state, or not known")
    if cam.elsewhere:
        check(closing(in_place, cam.elsewhere[:1], cam)[0] is None and "does not look at" in closing(in_place, cam.elsewhere[:1], cam)[1][0] and "this step is gone" in done_means(cam.elsewhere[:1], cam)[1],
              "the closing session after steps whose places a dump does not look at: it says so")
    blocks = [bool(block(SimpleNamespace(step=x), facts(["STOCK"]), cam, SimpleNamespace(is_dir=lambda: False))) for x in ("check", "L5", "dump", None)]
    check(blocks == [False, False, True, True], "the block: not in the check that starts an apply's one session, but in every other check and dump")
    check([restarted(facts(["STOCK"], kept_log=kept_log(log(*x), cam))) for x in ((start,), (start, again), (start, crash(1, 1), again), (start, crash(1, 1), again, again))] == [False, False, True, False]
          and not restarted(facts(["STOCK"])), "a restart by itself is claimed only when every start that found the log has a crash record before it")
    return done
