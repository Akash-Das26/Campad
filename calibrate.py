#!/usr/bin/env python3
"""Pose recorder and offline replay for campad threshold tuning.

Records landmark sequences for a fixed set of hand poses, then replays them
through campad's real GestureEngine so the constants can be chosen from measured
numbers instead of guesswork.

    .venv/bin/python calibrate.py             # record every pose (follow the countdown)
    .venv/bin/python calibrate.py --pose fist # record a single pose
    .venv/bin/python calibrate.py --replay    # offline table from what was recorded

Captures are written to ~/.local/share/campad/recordings/ (outside the repo;
override the base with CAMPAD_DATA_DIR). Camera stills go to snapshots/ inside it.
"""
import argparse
import glob
import os
import sys
import time

import numpy as np

import campad  # reuse the exact constants, landmarker options and engine
import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

POSES = [
    ("fist", "closed fist", 0),
    ("index", "index finger only", 1),
    ("two", "index + middle", 2),
    ("three", "index + middle + ring", 3),
    ("four", "all four fingers", 4),
    ("pinch", "thumb + index pinch", 1),
    ("out", "hand out of frame", 0),
]
# Dynamic gestures, recorded for event-level testing (swipes, scroll, pinch, drag).
DYNAMIC = [
    ("swipe3_left", "3 fingers: swipe LEFT", 1.8),
    ("swipe3_right", "3 fingers: swipe RIGHT", 1.8),
    ("swipe4_left", "4 fingers: swipe LEFT", 1.8),
    ("scroll2_up", "2 fingers: slide UP together", 1.8),
    ("scroll2_down", "2 fingers: slide DOWN together", 1.8),
    ("spread2", "2 fingers: spread apart, then close", 2.0),
    ("pinchdrag", "pinch, hold, then drag sideways", 2.4),
]

OUT_DIR = campad.REC_DIR
PREFIX = "campad_calib_"


class _Abort(Exception):
    pass
ASPECT = campad.CAM_W / campad.CAM_H

# detect_for_video() requires strictly increasing timestamps for the lifetime of
# the landmarker, which is created once and reused for every pose. Per-pose clocks
# restart at 0 and trip the check, so keep one process-wide clock.
_CLOCK = [0]


def paths(out_dir=OUT_DIR):
    return {p: os.path.join(out_dir, f"{PREFIX}{p}.npz") for p, _, _ in POSES}


def make_camera():
    cap = cv2.VideoCapture(0, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, campad.CAM_W)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, campad.CAM_H)
    cap.set(cv2.CAP_PROP_FPS, campad.CAM_FPS)
    if not cap.isOpened():
        raise SystemExit("cannot open camera 0")
    return cap


def make_landmarker():
    return vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=campad.MODEL_PATH),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=2,                      # same as campad: ROI picks the hand
        min_hand_detection_confidence=0.6,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5))


def unique_path(path):
    """Never overwrite a recording: return path, or path_2, path_3 ... if it exists."""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    k = 2
    while os.path.exists(f"{stem}_{k}{ext}") or os.path.exists(f"{stem}_{k}_partial{ext}"):
        k += 1
    return f"{stem}_{k}{ext}"


def new_set_dir(base_dir):
    """A fresh set folder under base_dir: set_<YYYYmmdd_HHMMSS>[_k] (mode 700)."""
    base = os.path.join(os.path.abspath(base_dir), time.strftime("set_%Y%m%d_%H%M%S"))
    path, k = base, 1
    while os.path.exists(path):
        path = f"{base}_{k}"
        k += 1
    return campad.ensure_private_dir(path)


def _overlay(frame, pose, label, recording, remaining, hand, total):
    img = frame.copy()
    h, w = img.shape[:2]
    colour = (0, 220, 0) if hand else (0, 0, 255)
    cv2.rectangle(img, (0, 0), (w - 1, h - 1), colour, 6)
    cv2.putText(img, f"{pose.upper()}  ({label})", (16, 42),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, colour, 2)
    if recording:
        cv2.putText(img, f"REC {remaining:4.1f}s   hand: {'yes' if hand else 'NO'}",
                    (16, 86), cv2.FONT_HERSHEY_SIMPLEX, 0.8, colour, 2)
        frac = 1.0 - remaining / max(total, 1e-6)
        cv2.rectangle(img, (16, 104), (16 + int((w - 32) * frac), 116), colour, -1)
        cv2.rectangle(img, (16, 104), (w - 16, 116), (120, 120, 120), 1)
    else:
        cv2.putText(img, f"get ready: {remaining:3.0f}", (16, 86),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
    return img


def record(cap, landmarker, pose, label, seconds, out_path, preview=False, countdown=2,
           extra=None):
    """Record one clip. Saves partial data on Esc, Ctrl-C or an exception."""
    out_path = os.path.abspath(out_path)
    fresh = unique_path(out_path)
    if fresh != out_path:
        print(f"    clip exists, not overwriting -> {fresh}", flush=True)
        out_path = fresh
    rec_dir = os.path.dirname(out_path)
    campad.ensure_private_dir(rec_dir)
    snap_dir = os.path.join(rec_dir, campad.SNAP_SUBDIR)
    snap_path = os.path.join(snap_dir,
                             os.path.splitext(os.path.basename(out_path))[0] + ".jpg")
    print(f"\n>>> {pose}: {label}", flush=True)
    print(f"    -> {out_path}", flush=True)
    ts, lms, det = [], [], []
    snap_taken = False
    rec_start = time.monotonic() + countdown
    rec_end = rec_start + seconds
    partial, aborted = True, False
    try:
        while True:
            now = time.monotonic()
            if now >= rec_end:
                break
            ok, frame = cap.read()
            if not ok:
                continue
            frame = cv2.flip(frame, 1)                     # same as campad
            ms = int(now * 1000)                           # process-wide, always increasing
            if ms <= _CLOCK[0]:
                ms = _CLOCK[0] + 1
            _CLOCK[0] = ms
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res = landmarker.detect_for_video(
                mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ms)
            picked, _idx = campad.pick_hand(res)
            hand = picked is not None
            recording = now >= rec_start
            if recording:
                ts.append(now - rec_start)
                if hand:
                    lms.append(picked)
                    det.append(True)
                else:
                    lms.append([(np.nan, np.nan)] * 21)
                    det.append(False)
            if recording and not snap_taken and (now - rec_start) >= seconds * 0.5:
                # one annotated still per pose: lets the labels be checked against reality
                snap = frame.copy()
                if hand:
                    px = [(int(p[0] * snap.shape[1]), int(p[1] * snap.shape[0]))
                          for p in picked]
                    for a, b in campad.HAND_CONNECTIONS:
                        cv2.line(snap, px[a], px[b], (0, 255, 0), 1)
                    for j in campad.TIPS:
                        cv2.circle(snap, px[j], 4, (0, 0, 255), -1)
                cv2.putText(snap, f"{pose} / {time.strftime('%H:%M:%S')}", (10, 26),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
                campad.ensure_private_dir(snap_dir)
                cv2.imwrite(snap_path, snap, [cv2.IMWRITE_JPEG_QUALITY, 88])
                snap_taken = True
            if preview:
                remaining = (rec_end - now) if recording else (rec_start - now)
                cv2.imshow("campad calibrate (Esc to abort)",
                           _overlay(frame, pose, label, recording, remaining, hand, seconds))
                if cv2.waitKey(1) & 0xFF == 27:
                    raise _Abort
        partial = False
    except (_Abort, KeyboardInterrupt):
        aborted = True
        print("    aborted: saving the frames recorded so far", flush=True)
    finally:
        arrays = dict(ts=np.asarray(ts, dtype=np.float64),
                      lm=np.asarray(lms, dtype=np.float32),
                      det=np.asarray(det, dtype=bool), pose=pose)
        if extra:
            arrays.update({k: np.asarray(v) for k, v in extra.items()})
        saved, msg = campad.save_npz(out_path, partial, **arrays)
        rate = 100 * sum(det) / max(len(ts), 1)
        if saved:
            print(f"    saved {len(ts)} frames, hand in {rate:.0f}%"
                  f"{' (partial)' if partial else ''} -> {msg}", flush=True)
        else:
            print(f"    NOT saved: {msg}", flush=True)
    if aborted:
        raise SystemExit("aborted by user; partial data saved")
    if rate < 50:
        print("    WARNING: the hand was detected in fewer than half the frames; "
              "re-record this pose", flush=True)


def replay(out_dir=OUT_DIR, verbose=True):
    eng_defaults = campad.GestureEngine(ASPECT)
    del eng_defaults
    rows = []
    for pose, label, expected in POSES:
        path = paths(out_dir)[pose]
        if not os.path.exists(path):
            rows.append((pose, None, expected))
            continue
        d = np.load(path, allow_pickle=False)
        ts, lm, det = d["ts"], d["lm"], d["det"]
        eng = campad.GestureEngine(ASPECT)
        counts, clicks, ratios, pinches = [], 0, [], []
        for i in range(len(ts)):
            frame_lm = None if not det[i] else [(float(x), float(y)) for x, y in lm[i]]
            contacts, click, _info = eng.update(frame_lm, float(ts[i]))
            counts.append(len(contacts))
            clicks += 1 if click else 0
            if frame_lm is not None and eng.dbg is not None:
                r, _f, pc = eng.dbg      # _analyse would advance the Schmitt state
                ratios.append(r)
                pinches.append(pc)
        dist = {k: counts.count(k) for k in range(campad.MAX_CONTACTS + 1)}
        mode = max(dist, key=dist.get) if counts else -1
        med = [float(np.median([r[j] for r in ratios])) for j in range(4)] if ratios else [0] * 4
        pmed = float(np.median(pinches)) if pinches else 0.0
        rows.append((pose, dict(frames=len(ts), detected=int(det.sum()),
                                dist=dist, mode=mode, clicks=clicks, ratios=med,
                                pinch=pmed, expected=expected), expected))

    if not verbose:
        return rows

    print(f"\n{'pose':6s} {'frames':>6s} {'det%':>5s}  {'contacts 0..4 %':22s} "
          f"{'mode':>4s} {'exp':>3s} {'click':>5s}  {'ratios idx/mid/ring/pink':26s} {'pinch':>5s}  verdict")
    for pose, info, expected in rows:
        if info is None:
            print(f"{pose:6s}  (not recorded)")
            continue
        n = info["frames"] or 1
        dist = " ".join(f"{100 * info['dist'][k] / n:5.0f}" for k in range(5))
        verdict = "OK" if info["mode"] == expected else "MISMATCH"
        if pose == "fist" and info["clicks"] > 0:
            verdict = "FALSE CLICKS"
        if pose == "pinch" and info["clicks"] == 0:
            verdict = "NO CLICK"
        r = " ".join(f"{v:.2f}" for v in info["ratios"])
        print(f"{pose:6s} {info['frames']:6d} {100 * info['detected'] / n:5.0f}  {dist:22s} "
              f"{info['mode']:4d} {expected:3d} {info['clicks']:5d}  {r:26s} "
              f"{info['pinch']:.2f}  {verdict}")
    print(f"\nconstants: EXT_RATIO={campad.EXT_RATIO} IDX_MIN={campad.IDX_MIN} "
          f"PINCH_ON={campad.PINCH_ON} PINCH_OFF={campad.PINCH_OFF} "
          f"STABLE_FRAMES={campad.STABLE_FRAMES} LOST_FRAMES={campad.LOST_FRAMES} "
          f"ONE_EURO={campad.ONE_EURO}")
    return rows


def record_dynamic(args):
    """Record every dynamic gesture, args.reps times each."""
    out_dir = os.path.abspath(args.out)
    campad.ensure_private_dir(out_dir)
    print(f"Recordings folder: {out_dir}")
    campad.ensure_model()
    cap, landmarker = make_camera(), make_landmarker()
    try:
        for name, label, secs in DYNAMIC:
            for rep in range(1, args.reps + 1):
                out = os.path.join(out_dir, f"campad_dyn_{name}_r{rep}.npz")
                record(cap, landmarker, name, f"{label}  [rep {rep}/{args.reps}]",
                       secs, out, preview=args.preview)
    finally:
        landmarker.close()
        cap.release()
        cv2.destroyAllWindows()
    print(f"\nrecorded into {out_dir}. now replay with:  "
          f"python calibrate.py --emit {out_dir}/campad_dyn_*.npz")


# ------------------------- phased dynamic recorder -------------------------
# Each rep: REST (1 s) -> RAISE (raise and hold, 1 s) -> MOVE (1.2 s) ->
# HOLD (0.5 s) -> LOWER (1 s). Phase markers are saved next to the timestamps.
# The recorder runs no engine and never creates a VirtualTouchpad; the user
# presses 'r' after a fumbled rep to record it again.
PHASES = [("REST", 1.0), ("RAISE", 1.0), ("MOVE", 1.2), ("HOLD", 0.5), ("LOWER", 1.0)]
PHASED = [
    # gesture, title, intended count, raise hint, move hint, gesture hint
    ("swipe3_left", "SWIPE3 LEFT - 3 fingers", 3, "raise 3 fingers and hold", "move hand LEFT",
     "INDEX + MIDDLE + RING STRAIGHT, MOVE THE WHOLE HAND LEFT"),
    ("swipe3_right", "SWIPE3 RIGHT - 3 fingers", 3, "raise 3 fingers and hold", "move hand RIGHT",
     "INDEX + MIDDLE + RING STRAIGHT, MOVE THE WHOLE HAND RIGHT"),
    ("swipe4_left", "SWIPE4 LEFT - 4 fingers", 4, "raise 4 fingers and hold", "move hand LEFT",
     "ALL 4 FINGERS STRAIGHT, MOVE THE WHOLE HAND LEFT"),
    ("scroll2_up", "SCROLL2 UP - 2 fingers", 2, "raise 2 fingers and hold", "slide both fingers UP",
     "INDEX + MIDDLE STRAIGHT, PALM TO CAMERA, MOVE THE WHOLE FOREARM UP"),
    ("scroll2_down", "SCROLL2 DOWN - 2 fingers", 2, "raise 2 fingers and hold", "slide both fingers DOWN",
     "FINGERS STRAIGHT, PALM TO CAMERA, MOVE YOUR WHOLE FOREARM DOWN"),
    ("spread2", "SPREAD2 - 2 fingers", 2, "raise 2 fingers and hold", "spread apart, then close",
     "INDEX + MIDDLE STRAIGHT AND TOGETHER, THEN SPREAD APART"),
    ("pinchdrag", "PINCHDRAG - thumb + index", 1, "form the thumb-index pinch",
     "drag sideways, keep pinching",
     "PINCH + DRAG RIGHT, then OPEN THE PINCH FULLY in HOLD, then lower"),
]
# Flashing hint during HOLD (start of HOLD = open the pinch now).
HOLD_FLASH = {"pinchdrag": "OPEN PINCH NOW"}
SNAP_EVERY_S = 0.5         # snapshot cadence during MOVE + HOLD
REVIEW_S = 2.5             # window after a rep in which 'r' re-records it


class _Redo(Exception):
    pass


def _skeleton_snapshot(frame, lm, path):
    """320x240 frame with the hand skeleton only: no count, no click, no text."""
    img = cv2.resize(frame, (320, 240), interpolation=cv2.INTER_AREA)
    fx, fy = 320.0 / frame.shape[1], 240.0 / frame.shape[0]
    if lm:
        px = [(int(x * frame.shape[1] * fx), int(y * frame.shape[0] * fy)) for x, y in lm]
        for a, b in campad.HAND_CONNECTIONS:
            cv2.line(img, px[a], px[b], (130, 130, 130), 1)
        for t in campad.TIPS:
            cv2.circle(img, px[t], 3, (0, 255, 0), -1)
    cv2.imwrite(path, img)


def _write_sheet(files, path, cols=4):
    imgs = [im for im in (cv2.imread(f) for f in files) if im is not None]
    if not imgs:
        return None
    rows = [cv2.hconcat(imgs[k:k + cols]) for k in range(0, len(imgs), cols)]
    width = max(r.shape[1] for r in rows)
    rows = [cv2.copyMakeBorder(r, 0, 0, 0, width - r.shape[1], cv2.BORDER_CONSTANT,
                               value=(0, 0, 0)) for r in rows]
    cv2.imwrite(path, cv2.vconcat(rows))
    return path


def _draw_phased(frame, phase, title, left, hint, want, gesture_hint="", flash="",
                 blink=None):
    h, w = frame.shape[:2]
    cv2.rectangle(frame, (0, h - 196), (w, h), (0, 0, 0), -1)
    colour = {"REST": (200, 200, 200), "RAISE": (255, 255, 0), "MOVE": (0, 255, 255),
              "HOLD": (0, 255, 0), "LOWER": (200, 200, 200)}.get(phase, (200, 200, 200))
    cv2.putText(frame, f"{phase}  {max(left, 0):4.1f} s", (12, h - 168),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, colour, 2)
    cv2.putText(frame, title, (12, h - 128), cv2.FONT_HERSHEY_SIMPLEX, 1.0,
                (255, 255, 255), 2)
    if gesture_hint:
        cv2.putText(frame, gesture_hint, (12, h - 90), cv2.FONT_HERSHEY_SIMPLEX, 0.58,
                    (80, 220, 255), 2)
    cv2.putText(frame, hint, (12, h - 54), cv2.FONT_HERSHEY_SIMPLEX, 0.75,
                (220, 220, 220), 2)
    cv2.putText(frame, f"{want} finger{'s' if want != 1 else ''}", (12, h - 16),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (180, 255, 180), 1)
    cv2.putText(frame, f"{max(int(-(-left // 1)), 0)}", (w - 80, 90),
                cv2.FONT_HERSHEY_SIMPLEX, 2.4, colour, 5)
    if flash:
        now = time.monotonic() if blink is None else blink
        if int(now * 8) % 2 == 0:                    # ~4 blinks per second
            size = cv2.getTextSize(flash, cv2.FONT_HERSHEY_SIMPLEX, 1.3, 4)[0][0]
            cv2.putText(frame, flash, ((w - size) // 2, 70),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.3, (0, 0, 255), 4)


def _draw_review(frame, title, rep, reps, secs_left):
    h, w = frame.shape[:2]
    cv2.rectangle(frame, (0, h - 110), (w, h), (0, 0, 0), -1)
    cv2.putText(frame, f"SAVED  {title}  rep {rep}/{reps}", (12, h - 72),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 0), 2)
    cv2.putText(frame, f"press R to redo this rep   (auto next in {max(secs_left, 0):.1f} s)",
                (12, h - 34), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 215, 255), 2)


def record_phased(cap, landmarker, gesture, title, want, raise_hint, move_hint, rep, reps,
                  out_dir, review_s=REVIEW_S, gesture_hint=""):
    """Record one phased rep. Returns True when saved, False when redone with 'r'."""
    out_dir = os.path.abspath(out_dir)
    campad.ensure_private_dir(out_dir)
    # never overwrite an existing clip: move this rep into a new set folder
    if glob.glob(os.path.join(out_dir, f"campad_dyn_{gesture}_r{rep}*.npz")):
        new_dir = new_set_dir(out_dir)
        print(f"    clip exists, not overwriting: new set folder -> {new_dir}", flush=True)
        out_dir = new_dir
    out_path = os.path.join(out_dir, f"campad_dyn_{gesture}_r{rep}.npz")
    snap_dir = os.path.join(out_dir, campad.SNAP_SUBDIR)
    snap_prefix = f"dyn_{gesture}_r{rep}_"
    sheet_path = os.path.join(snap_dir, f"sheet_dyn_{gesture}_r{rep}.png")
    print(f"\n>>> {gesture} rep {rep}/{reps}: {title}", flush=True)
    print(f"    -> {out_path}", flush=True)
    ts, lms, lms3, det, phase_ix = [], [], [], [], []
    phase_names = [p for p, _ in PHASES]
    partial, redone, aborted, error = True, False, False, None
    snap_at = None
    try:
        t0 = time.monotonic()
        start = t0
        for pi, (pname, dur) in enumerate(PHASES):
            p_end = start + dur
            while True:
                now = time.monotonic()
                if now >= p_end:
                    break
                ok, frame = cap.read()
                if not ok:
                    continue
                frame = cv2.flip(frame, 1)
                ms = int(now * 1000)
                if ms <= _CLOCK[0]:
                    ms = _CLOCK[0] + 1
                _CLOCK[0] = ms
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                res = landmarker.detect_for_video(
                    mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ms)
                picked, hi = campad.pick_hand(res)
                hand = picked is not None
                rel = now - t0
                ts.append(rel)
                phase_ix.append(pi)
                det.append(hand)
                if hand:
                    world = (res.hand_world_landmarks[hi] if hi is not None else [])
                    lms.append(picked)
                    lms3.append([(float(p.x), float(p.y), float(p.z)) for p in world]
                                if world else [(float("nan"),) * 3] * 21)
                else:
                    lms.append([(float("nan"), float("nan"))] * 21)
                    lms3.append([(float("nan"), float("nan"), float("nan"))] * 21)
                if pname in ("MOVE", "HOLD"):
                    if snap_at is None:
                        snap_at = rel
                    if rel >= snap_at:
                        snap_at += SNAP_EVERY_S
                        campad.ensure_private_dir(snap_dir)
                        _skeleton_snapshot(frame, picked,
                                           os.path.join(snap_dir, f"{snap_prefix}{rel:05.2f}.png"))
                left = p_end - now
                hint = {"REST": f"hand down - next: {title}",
                        "RAISE": raise_hint, "MOVE": move_hint,
                        "HOLD": "hold still", "LOWER": "lower your hand"}[pname]
                flash = HOLD_FLASH.get(gesture, "") if pname == "HOLD" else ""
                _draw_phased(frame, pname, title, left, hint, want,
                             gesture_hint=gesture_hint, flash=flash)
                cv2.imshow("campad record (r = redo, q = quit)", frame)
                key = cv2.waitKey(1) & 0xFF
                if key in (27, ord("q")):
                    raise _Abort
                if key == ord("r"):
                    raise _Redo
            start = p_end
        # review window: 'r' redoes this rep, 'q'/Esc aborts
        rv0 = time.monotonic()
        while time.monotonic() - rv0 < review_s:
            ok, frame = cap.read()
            if not ok:
                continue
            frame = cv2.flip(frame, 1)
            _draw_review(frame, title, rep, reps, review_s - (time.monotonic() - rv0))
            cv2.imshow("campad record (r = redo, q = quit)", frame)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("r"):
                raise _Redo
            if key in (27, ord("q")):
                raise _Abort
        partial = False
    except _Redo:
        redone = True
    except (KeyboardInterrupt, _Abort):
        aborted = True
        print("    aborted: saving the frames recorded so far", flush=True)
    except Exception as exc:                      # noqa: BLE001 - saved, then raised
        error = exc
        print(f"    error: {exc!r}: saving the frames recorded so far", flush=True)

    if redone:
        for old in glob.glob(os.path.join(snap_dir, snap_prefix + "*.png")):
            os.remove(old)
        print("    r pressed: this rep is discarded and recorded again", flush=True)
        return False

    saved, msg = campad.save_npz(
        out_path, partial,
        ts=np.asarray(ts, dtype=np.float64), lm=np.asarray(lms, dtype=np.float32),
        lmw=np.asarray(lms3, dtype=np.float32), det=np.asarray(det, dtype=bool),
        phase=np.asarray(phase_ix, dtype=np.int8),
        phase_names=np.asarray(phase_names), gesture=gesture, want=want, rep=rep)
    rate = 100.0 * sum(det) / max(len(ts), 1)
    if saved:
        print(f"    saved {len(ts)} frames, hand in {rate:.0f}%"
              f"{' (partial)' if partial else ''} -> {msg}", flush=True)
    else:
        print(f"    NOT saved: {msg}", flush=True)
    if error is not None:
        raise error
    if aborted:
        raise SystemExit("aborted by user; partial data saved")
    files = sorted(glob.glob(os.path.join(snap_dir, snap_prefix + "*.png")))
    sheet = _write_sheet(files, sheet_path)
    print(f"    sheet: {sheet or '(no snapshots)'}", flush=True)
    if rate < 50:
        print("    WARNING: the hand was detected in fewer than half the frames; "
              "press r to redo this rep", flush=True)
    return True


def phased_todo(only=None):
    """The phased gestures to record: all, or the comma-separated keys in `only`."""
    if not only:
        return list(PHASED)
    keys = [k.strip() for k in (only.split(",") if isinstance(only, str) else only) if k.strip()]
    valid = [g[0] for g in PHASED]
    unknown = [k for k in keys if k not in valid]
    if unknown:
        raise SystemExit(f"unknown gesture(s): {', '.join(unknown)}; valid: {', '.join(valid)}")
    return [t for t in PHASED if t[0] in keys]


def record_phased_all(args):
    """Record every phased gesture, args.reps kept reps each ('r' redoes a rep)."""
    todo = phased_todo(getattr(args, "only", None))
    out_dir = os.path.abspath(args.out)
    campad.ensure_private_dir(out_dir)
    # never overwrite: if any target clip already exists, write the whole set
    # into a new set folder
    taken = [f"campad_dyn_{g}_r{r}" for g, *_ in todo for r in range(1, args.reps + 1)
             if glob.glob(os.path.join(out_dir, f"campad_dyn_{g}_r{r}*.npz"))]
    if taken:
        new_dir = new_set_dir(out_dir)
        print(f"Existing clips in {out_dir} ({len(taken)}); not overwriting: "
              f"new set folder -> {new_dir}")
        out_dir = new_dir
    snap_dir = campad.snapshots_dir(out_dir)
    print(f"Recordings folder: {out_dir}")
    print(f"Snapshots (delete after analysis): {snap_dir}")
    print("Phases: " + " -> ".join(f"{p} {d:.1f}s" for p, d in PHASES))
    print("After each rep press r to redo it (or q to abort).")
    campad.ensure_model()
    cap, landmarker = make_camera(), make_landmarker()
    try:
        for gesture, title, want, raise_hint, move_hint, gesture_hint in todo:
            rep = 1
            while rep <= args.reps:
                ok = record_phased(cap, landmarker, gesture, title, want, raise_hint,
                                   move_hint, rep, args.reps, out_dir,
                                   gesture_hint=gesture_hint)
                if ok:
                    rep += 1
    finally:
        landmarker.close()
        cap.release()
        cv2.destroyAllWindows()
    print(f"\nrecorded into {out_dir}. evaluate with:  python eval_offline.py")


def emit(files, gap=1.2):
    """Replay recordings through a real VirtualTouchpad, paced at recorded speed."""
    pad = campad.VirtualTouchpad()
    try:
        for path in files:
            d = np.load(path, allow_pickle=False)
            ts, lm, det = d["ts"], d["lm"], d["det"]
            eng = campad.GestureEngine(ASPECT)
            name = os.path.basename(path).replace("campad_dyn_", "").replace(".npz", "")
            counts, clicks = [], 0
            t0 = time.monotonic()
            for i in range(len(ts)):
                target = t0 + float(ts[i])
                now = time.monotonic()
                if target > now:
                    time.sleep(target - now)
                frame_lm = None if not det[i] else [(float(x), float(y)) for x, y in lm[i]]
                contacts, click, _info = eng.update(frame_lm, float(ts[i]))
                pad.update(contacts, click)
                counts.append(len(contacts))
                clicks += 1 if click else 0
            pad.update([], False)
            print(f"EMIT {name:14s} frames={len(ts):3d} det={int(det.sum()):3d} "
                  f"contact_set={sorted(set(counts))} click_frames={clicks}", flush=True)
            time.sleep(gap)
        pad.update([], False)          # nothing may stay touching or pressed
        print("EMIT DONE: all contacts lifted, no buttons held", flush=True)
    finally:
        pad.close()


def main():
    ap = argparse.ArgumentParser(description="record/replay campad hand poses")
    ap.add_argument("--pose", choices=[p for p, _, _ in POSES], help="record one pose only")
    ap.add_argument("--replay", action="store_true", help="replay recorded poses")
    ap.add_argument("--seconds", type=float, default=4.0, help="record length per pose")
    ap.add_argument("--out", default=OUT_DIR,
                    help=f"where to store .npz captures (default {campad.REC_DIR})")
    ap.add_argument("--preview", action="store_true",
                    help="show the camera with pose hints (needs XWayland)")
    ap.add_argument("--dynamic", action="store_true",
                    help="record the dynamic gestures (swipes/scroll/pinch) instead of poses")
    ap.add_argument("--reps", type=int, default=3, help="repetitions per dynamic gesture")
    ap.add_argument("--phased", action="store_true",
                    help="record the phased dynamic gestures (REST/RAISE/MOVE/HOLD/LOWER); "
                         "press r after a rep to redo it")
    ap.add_argument("--only", default="",
                    help="with --phased: comma-separated gesture keys to record ("
                         + ", ".join(g[0] for g in PHASED) + ")")
    ap.add_argument("--emit", nargs="+", metavar="NPZ",
                    help="replay recordings through a real VirtualTouchpad")
    args = ap.parse_args()

    if args.emit:
        emit(args.emit)
        return
    if args.phased:
        args.preview = True
        record_phased_all(args)
        return
    if args.dynamic:
        record_dynamic(args)
        return
    if args.replay:
        print(f"Recordings folder: {os.path.abspath(args.out)}")
        replay(args.out)
        return

    out_dir = os.path.abspath(args.out)
    campad.ensure_private_dir(out_dir)
    print(f"Recordings folder: {out_dir}")
    campad.ensure_model()
    cap, landmarker = make_camera(), make_landmarker()
    todo = [(p, l, e) for p, l, e in POSES if args.pose in (None, p)]
    try:
        for pose, label, _exp in todo:
            record(cap, landmarker, pose, label, args.seconds, paths(out_dir)[pose],
                   preview=args.preview)
    finally:
        landmarker.close()
        cap.release()
        cv2.destroyAllWindows()
    print(f"\nrecorded into {out_dir}. now run:  python calibrate.py --replay")


if __name__ == "__main__":
    main()
