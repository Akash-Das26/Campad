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
import math
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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


def make_landmarker(min_hand_detection_confidence=0.6):
    return vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=campad.MODEL_PATH),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=2,                      # same as campad: ROI picks the hand
        min_hand_detection_confidence=min_hand_detection_confidence,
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


PLACEMENT_GET_READY_S = 3.0
PLACEMENT_REC_S = 8.0
PLACEMENT_MAX_SNAPS = 12
# (key, title, description, green guide rectangle in image fractions)
ROI_RECT = campad.ROI
PLACEMENT_CELLS = [
    ("top", "1/8 TOP", "index finger up, hand in the TOP third, hold still",
     (0.0, 0.0, 1.0, 1.0 / 3.0)),
    ("middle", "2/8 MIDDLE", "index finger up, hand in the MIDDLE third, hold still",
     (0.0, 1.0 / 3.0, 1.0, 2.0 / 3.0)),
    ("bottom", "3/8 BOTTOM", "index finger up, hand in the BOTTOM third, hold still",
     (0.0, 2.0 / 3.0, 1.0, 1.0)),
    ("far", "4/8 MIDDLE FAR", "index finger up, MIDDLE third, arm fully extended or lean back, hold still",
     (0.0, 1.0 / 3.0, 1.0, 2.0 / 3.0)),
    ("sweep_ud", "5/8 SWEEP UP/DOWN", "index finger up, slow sweep UP and DOWN through the whole box",
     ROI_RECT),
    ("sweep_lr", "6/8 SWEEP LEFT/RIGHT", "index finger up, slow sweep LEFT and RIGHT through the whole box",
     ROI_RECT),
    ("scroll2", "7/8 TWO-FINGER SCROLL", "two fingers, slow scroll up and down", ROI_RECT),
    ("fist", "8/8 FIST (CONTROL)", "fist, hand in the box, hold still", ROI_RECT),
]


def draw_placement(frame, phase, title, desc, left, cell_i, total, hand, recording, rect):
    """Preview overlay: big text, a green guide rectangle and the hand status."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = rect
    cv2.rectangle(frame, (int(x0 * w), int(y0 * h)), (int(x1 * w), int(y1 * h)),
                  (0, 255, 0), 3)
    cv2.rectangle(frame, (int(campad.ROI[0] * w), int(campad.ROI[1] * h)),
                  (int(campad.ROI[2] * w), int(campad.ROI[3] * h)), (255, 200, 0), 1)
    cv2.rectangle(frame, (0, h - 158), (w, h), (0, 0, 0), -1)
    colour = (0, 255, 0) if recording else (0, 255, 255)
    cv2.putText(frame, f"{phase}  {max(left, 0):4.1f} s", (12, h - 130),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, colour, 2)
    cv2.putText(frame, title, (12, h - 88), cv2.FONT_HERSHEY_SIMPLEX, 1.1,
                (255, 255, 255), 3)
    cv2.putText(frame, desc, (12, h - 52), cv2.FONT_HERSHEY_SIMPLEX, 0.58,
                (220, 220, 220), 2)
    cv2.putText(frame, f"cell {cell_i + 1}/{total}   hand: {'yes' if hand else 'NO'}",
                (12, h - 16), cv2.FONT_HERSHEY_SIMPLEX, 0.62,
                (0, 255, 0) if hand else (0, 0, 255), 2)
    cv2.putText(frame, f"{max(int(-(-left // 1)), 0)}", (w - 80, 84),
                cv2.FONT_HERSHEY_SIMPLEX, 2.4, colour, 5)


def _pct(num, den):
    return 100.0 * num / den if den else float("nan")


def placement_metrics(rows, frame_w=campad.CAM_W, frame_h=campad.CAM_H):
    """Descriptive per-cell numbers from the recorded rows (no hypothesis tests)."""
    out = []
    for i, (key, _title, _desc, _rect) in enumerate(PLACEMENT_CELLS):
        sel = [r for r in rows if r["i"] == i]
        det = [r for r in sel if r["det"] and r.get("lm") is not None]
        n, nd = len(sel), len(det)
        outside = wrist = 0
        scores, heights, us, vs, jit = [], [], [], [], []
        prev = None
        for r in sel:
            if not r["det"] or r.get("lm") is None:
                prev = None
                continue
            lm = r["lm"]
            if any(not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0) for x, y in lm):
                outside += 1
            wx, wy = lm[0]
            if 0.0 <= wx <= 1.0 and 0.0 <= wy <= 1.0:
                wrist += 1
            scores.append(float(r["score"]))
            xs = [p[0] for p in lm]
            ys = [p[1] for p in lm]
            heights.append((max(ys) - min(ys)) * 100.0)
            us.append(sum(xs) / len(xs))
            vs.append(sum(ys) / len(ys))
            if i <= 3:
                if prev is not None:
                    dx = (lm[8][0] - prev[8][0]) * frame_w
                    dy = (lm[8][1] - prev[8][1]) * frame_h
                    jit.append(math.hypot(dx, dy))
                prev = lm
        m = dict(i=i, key=key, n=n, n_det=nd,
                 det_pct=_pct(nd, n), outside=outside,
                 outside_pct=_pct(outside, nd), wrist_pct=_pct(wrist, nd),
                 score_med=float(np.median(scores)) if scores else None,
                 score_p5=float(np.percentile(scores, 5)) if scores else None,
                 bbox_med=float(np.median(heights)) if heights else None,
                 u_med=float(np.median(us)) if us else None,
                 u_min=float(min(us)) if us else None,
                 u_max=float(max(us)) if us else None,
                 v_med=float(np.median(vs)) if vs else None,
                 v_min=float(min(vs)) if vs else None,
                 v_max=float(max(vs)) if vs else None,
                 jitter_n=len(jit),
                 jitter_p50=float(np.percentile(jit, 50)) if jit else None,
                 jitter_p95=float(np.percentile(jit, 95)) if jit else None)
        out.append(m)
    return out


def placement_sheets(snapdir):
    sheets = {}
    for i in range(len(PLACEMENT_CELLS)):
        files = sorted(glob.glob(os.path.join(snapdir, f"c{i:02d}_*.png")))
        if files:
            sheets[i] = _write_sheet(files, os.path.join(snapdir, f"sheet_c{i:02d}.png"))
    return sheets


def placement_report(rows, outdir, snapdir, partial=False):
    npz_path = os.path.join(outdir, "frames.npz")
    n = len(rows)
    lms = np.full((n, 21, 2), np.nan, dtype=np.float32)
    for k, r in enumerate(rows):
        if r["det"] and r.get("lm") is not None:
            lms[k] = np.asarray(r["lm"], dtype=np.float32)
    ok, msg = campad.save_npz(
        npz_path, partial,
        t=np.array([r["t"] for r in rows], dtype=float),
        cell=np.array([r["i"] for r in rows], dtype=int),
        det=np.array([r["det"] for r in rows], dtype=bool),
        lm=lms,
        score=np.array([r["score"] for r in rows], dtype=float),
        hand=np.array([r["hand"] for r in rows], dtype=str))
    print("\nPlacement results (descriptive only: one person, one session, no tests)")
    for m in placement_metrics(rows):
        print(f"\ncell {m['i'] + 1} {m['key']}: n={m['n']} frames")
        print(f"  detection: {m['n_det']}/{m['n']} ({m['det_pct']:.1f}%)")
        print(f"  any landmark outside image: {m['outside']}/{m['n_det']} "
              f"({m['outside_pct']:.1f}% of detected)")
        print(f"  wrist visible: {m['wrist_pct']:.1f}% of detected")
        if m["score_med"] is None:
            print("  hand score: n/a")
        else:
            print(f"  hand score: median {m['score_med']:.3f}, p5 {m['score_p5']:.3f}")
        if m["i"] <= 3:
            if m["jitter_p50"] is None:
                print("  index-tip jitter at rest: n/a")
            else:
                print(f"  index-tip jitter at rest: p50 {m['jitter_p50']:.2f} px, "
                      f"p95 {m['jitter_p95']:.2f} px (n={m['jitter_n']} pairs)")
        if m["bbox_med"] is None:
            print("  bounding-box height: n/a")
            print("  hand-centre u/v: n/a")
        else:
            print(f"  bounding-box height: median {m['bbox_med']:.1f}% of frame")
            print(f"  hand-centre v: median {m['v_med']:.3f} range {m['v_min']:.3f}..{m['v_max']:.3f}; "
                  f"u: median {m['u_med']:.3f} range {m['u_min']:.3f}..{m['u_max']:.3f}")
    sheets = placement_sheets(snapdir)
    for i, (key, _title, _desc, _rect) in enumerate(PLACEMENT_CELLS):
        print(f"  sheet {i + 1} ({key}): {sheets.get(i) or '(no snapshots)'}")
    if ok:
        print(f"\nsaved {len(rows)} frames{' (partial)' if partial else ''} -> {msg}")
    else:
        print(f"\nraw frames NOT saved: {msg}")
    print(f"snapshots -> {snapdir}")
    print("Snapshots are real camera images outside the repo. Look at the sheets, "
          "then ask to delete them.")
    print(f"folder -> {outdir}")


def _placement_loop(cap, landmarker, snapdir, rows, snap_counts, clock=time.monotonic):
    trans, rec_s = PLACEMENT_GET_READY_S, PLACEMENT_REC_S
    print(f"Placement test: {trans:.0f} s get ready, then {rec_s:.0f} s per cell; "
          f"{len(PLACEMENT_CELLS)} cells, ~{len(PLACEMENT_CELLS) * (trans + rec_s):.0f} s total.")
    print("Follow the green rectangle. 'q' or Esc aborts.")
    t0 = clock()
    last_ts = -1
    for cell_i, (_key, title, desc, rect) in enumerate(PLACEMENT_CELLS):
        print(f"CELL {cell_i + 1}/{len(PLACEMENT_CELLS)}: {desc}", flush=True)
        for phase, dur in (("GET READY", trans), ("RECORDING", rec_s)):
            start = clock()
            snap_at = 0.0
            while True:
                now = clock()
                left = dur - (now - start)
                if left <= 0:
                    break
                ok, frame = cap.read()
                if not ok:
                    continue
                frame = cv2.flip(frame, 1)
                ms = max(int((now - t0) * 1000), last_ts + 1)
                last_ts = ms
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                res = landmarker.detect_for_video(
                    mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ms)
                lm, hi = campad.best_raw_hand(res)
                hand = lm is not None
                score, label = 0.0, ""
                if hand:
                    try:
                        score = float(res.handedness[hi][0].score)
                        label = str(res.handedness[hi][0].category_name)
                    except (IndexError, AttributeError, TypeError):
                        pass
                if phase == "RECORDING":
                    rel = clock() - start
                    rows.append(dict(i=cell_i, t=rel, det=hand,
                                     lm=[(float(x), float(y)) for x, y in lm] if hand else None,
                                     score=score, hand=label))
                    if (not hand and snap_counts.get(cell_i, 0) < PLACEMENT_MAX_SNAPS
                            and rel >= snap_at):
                        k = snap_counts.get(cell_i, 0) + 1
                        snap_counts[cell_i] = k
                        campad.ensure_private_dir(snapdir)
                        img = cv2.resize(frame, (320, 240), interpolation=cv2.INTER_AREA)
                        cv2.imwrite(os.path.join(snapdir, f"c{cell_i:02d}_{k:02d}.png"), img)
                        snap_at = rel + rec_s / PLACEMENT_MAX_SNAPS
                draw_placement(frame, phase, title, desc, left, cell_i,
                               len(PLACEMENT_CELLS), hand, phase == "RECORDING", rect)
                cv2.imshow("campad placement (q / Esc to abort)", frame)
                if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                    raise _Abort


def run_placement(cap, landmarker, clock=time.monotonic):
    """Placement check: 8 cells, descriptive table, snapshots, npz. No touchpad."""
    outdir = campad.new_run_dir("placement")
    snapdir = campad.snapshots_dir(outdir)
    print(f"Output directory: {outdir}")
    print(f"Snapshots (delete after analysis): {snapdir}")
    rows, snap_counts = [], {}
    partial = True
    aborted = False
    try:
        _placement_loop(cap, landmarker, snapdir, rows, snap_counts, clock=clock)
        partial = False
    except (_Abort, KeyboardInterrupt):
        aborted = True
        print("aborted: saving the frames recorded so far", flush=True)
    except Exception as exc:                      # noqa: BLE001 - saved, then raised
        print(f"error: {exc!r}: saving the frames recorded so far", flush=True)
        raise
    finally:
        placement_report(rows, outdir, snapdir, partial)
    if aborted:
        raise SystemExit("aborted by user; partial data saved")


# ---------------------------------------------------------------------------
# Placement v2 (pre-registered 2026-12-20 13:35 IST, see trial_criteria.md)
# ---------------------------------------------------------------------------
PLACEMENT2_LOW_READY_S = 3.0
PLACEMENT2_LOW_REC_S = 8.0
PLACEMENT2_RAISE_READY_S = 2.0
PLACEMENT2_RAISE_REC_S = 4.0
PLACEMENT2_RAISE_LOWER_S = 2.0
PLACEMENT2_RAISE_REPS = 5
PLACEMENT2_FLICK_READY_S = 2.0
PLACEMENT2_FLICK_REC_S = 2.0
PLACEMENT2_FLICK_DIRS = [("LEFT", 3), ("RIGHT", 3), ("UP", 3), ("DOWN", 3)]
PLACEMENT2_LOW_V = (0.95, 1.00)
PLACEMENT2_LOW_WRIST_MIN = 0.95
PLACEMENT2_LOW_TIP_MAX = 0.85
PLACEMENT2_LOW_RECT = (0.05, 0.95, 0.95, 1.00)
# Click-pose cells (pre-registered 2026-12-25 13:36 IST, see trial_criteria.md).
PLACEMENT2_HOLD_READY_S = 3.0
PLACEMENT2_HOLD_REC_S = 8.0
PLACEMENT2_CLICK_READY_S = 3.0
PLACEMENT2_CLICK_REC_S = 40.0
PLACEMENT2_HOLD_KEYS = ("open_hold", "index_hold", "pinch_hold")
PLACEMENT2_DRIFT_KEY = "pinch_hold_drift"
PLACEMENT2_CLICK_KEY = "click10"
# Click-from-rest cells (pre-registered 2026-12-25 14:16 IST, see trial_criteria.md).
PLACEMENT2_REST_KEY = "rest_hold"
PLACEMENT2_CLICK_REST_KEY = "click_from_rest"
PLACEMENT2_CELLS = [
    ("low_hold", "1/10 LOW HOLD",
     "wrist at/beyond bottom edge (v >= 0.95), fingertips in view (v <= 0.85)",
     PLACEMENT2_LOW_RECT),
    ("raise_below", "2/10 RAISE FROM BELOW",
     "start below the frame, raise into the box, hold 2 s, lower", ROI_RECT),
    ("flicks", "3/10 NATURAL FLICKS",
     "flick left/right/up/down through the box at natural speed", ROI_RECT),
    ("open_hold", "4/10 OPEN HAND HOLD",
     "palm toward the camera, fingers up, working position", ROI_RECT),
    ("index_hold", "5/10 INDEX UP HOLD",
     "index finger up, other fingers relaxed, working position", ROI_RECT),
    ("pinch_hold", "6/10 PINCH HOLD",
     "thumb and index tips touching, other fingers relaxed, working position",
     ROI_RECT),
    ("click10", "7/10 CLICK x10",
     "one click about every 3 s, hand staying raised (40 s)", ROI_RECT),
    ("pinch_hold_drift", "8/10 PINCH HOLD (drift)",
     "same as PINCH HOLD, again at the end (drift check)", ROI_RECT),
    ("rest_hold", "9/10 REST HOLD",
     "hand at your natural resting position, natural working posture", ROI_RECT),
    ("click_from_rest", "10/10 CLICK FROM REST x10",
     "one click about every 3 s, 10 clicks; hand at rest between clicks, raised only to click",
     ROI_RECT),
]
PLACEMENT2_NEW_KEYS = set(PLACEMENT2_HOLD_KEYS) | {PLACEMENT2_DRIFT_KEY, PLACEMENT2_CLICK_KEY,
                                                  PLACEMENT2_REST_KEY, PLACEMENT2_CLICK_REST_KEY}


def _placement2_observe(res):
    """Per-frame placement2 observation from a HandLandmarker result."""
    try:
        hands = list(res.hand_landmarks)[:2]
    except (AttributeError, TypeError):
        hands = []
    n_hands = len(hands)
    lm_acc, acc_i = campad.pick_hand(res)
    raw_lm, raw_i = campad.best_raw_hand(res)
    centres = [float("nan")] * 4
    for i, landmarks in enumerate(hands):
        try:
            xs = [float(p.x) for p in landmarks]
            ys = [float(p.y) for p in landmarks]
            if xs:
                centres[2 * i] = sum(xs) / len(xs)
                centres[2 * i + 1] = sum(ys) / len(ys)
        except (AttributeError, TypeError, ValueError):
            continue
    chosen = None
    if lm_acc:
        chosen = (sum(x for x, _ in lm_acc) / len(lm_acc),
                  sum(y for _, y in lm_acc) / len(lm_acc))
    elif raw_lm:
        chosen = (sum(x for x, _ in raw_lm) / len(raw_lm),
                  sum(y for _, y in raw_lm) / len(raw_lm))
    else:
        for i in range(2):
            if math.isfinite(centres[2 * i]) and math.isfinite(centres[2 * i + 1]):
                chosen = (centres[2 * i], centres[2 * i + 1])
                break
    cu, cv_v = chosen if chosen is not None else (float("nan"), float("nan"))
    score = float("nan")
    if acc_i is not None and acc_i >= 0:
        try:
            score = float(res.handedness[acc_i][0].score)
        except (IndexError, AttributeError, TypeError):
            pass
    hand_i = -1 if acc_i is None else int(acc_i)
    wrist_v = float("nan")
    tip_v = float("nan")
    lm_use = lm_acc if lm_acc else raw_lm
    if lm_use and len(lm_use) >= 21:
        try:
            wrist_v = float(lm_use[0][1])
            tip_v = max(float(lm_use[i][1]) for i in (4, 8, 12, 16, 20))
        except (IndexError, TypeError, ValueError):
            wrist_v = tip_v = float("nan")
    outside = False
    if lm_use and len(lm_use) >= 21:
        for x, y in lm_use:
            try:
                if float(x) < 0.0 or float(x) > 1.0 or float(y) < 0.0 or float(y) > 1.0:
                    outside = True
                    break
            except (TypeError, ValueError):
                continue
    return n_hands, hand_i, score, lm_acc, cu, cv_v, centres, wrist_v, tip_v, outside


def box_light(frame):
    """Mean luma, Laplacian-variance sharpness and p95-p5 contrast of the ROI box."""
    try:
        h, w = frame.shape[:2]
        x0, y0 = int(campad.ROI[0] * w), int(campad.ROI[1] * h)
        x1, y1 = int(campad.ROI[2] * w), int(campad.ROI[3] * h)
        box = frame[y0:y1, x0:x1]
        if box.size == 0:
            return float("nan"), float("nan"), float("nan")
        gray = cv2.cvtColor(box, cv2.COLOR_BGR2GRAY)
        luma = float(gray.mean())
        sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        p5, p95 = np.percentile(gray, [5, 95])
        return luma, sharp, float(p95 - p5)
    except Exception:                             # noqa: BLE001 - reported as n/a
        return float("nan"), float("nan"), float("nan")


def draw_placement2(frame, phase, title, desc, left, cell_i, total, hand, recording,
                    rect, extra="", wrist_v=float("nan"), tip_v=float("nan")):
    """Preview overlay: top text panel, guide rectangle and countdown.

    The text panel is at the top and semi-transparent so the bottom LOW HOLD
    guide band (image v 0.95-1.00) stays fully visible. In LOW HOLD the panel
    also shows live wrist v and fingertip v; the readout is green when both
    v2 conditions hold, and says so when there is no detection.
    """
    h, w = frame.shape[:2]
    panel = frame.copy()
    cv2.rectangle(panel, (0, 0), (w, 184), (0, 0, 0), -1)
    cv2.addWeighted(panel, 0.72, frame, 0.28, 0, frame)
    colour = (0, 255, 0) if recording else (0, 255, 255)
    cv2.putText(frame, f"{phase}  {max(left, 0):4.1f} s", (12, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.75, colour, 2)
    cv2.putText(frame, title, (12, 70), cv2.FONT_HERSHEY_SIMPLEX, 1.05,
                (255, 255, 255), 3)
    cv2.putText(frame, desc, (12, 102), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                (220, 220, 220), 2)
    if extra:
        cv2.putText(frame, extra, (12, 128), cv2.FONT_HERSHEY_SIMPLEX, 0.58,
                    (80, 220, 255), 2)
    cv2.putText(frame, f"cell {cell_i + 1}/{total}   hand: {'yes' if hand else 'NO'}",
                (12, 150), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                (0, 255, 0) if hand else (0, 0, 255), 2)
    if cell_i == 0:
        if hand and math.isfinite(wrist_v) and math.isfinite(tip_v):
            ok = (wrist_v >= PLACEMENT2_LOW_WRIST_MIN
                  and tip_v <= PLACEMENT2_LOW_TIP_MAX)
            readout = f"wrist v {wrist_v:.3f}  fingertip v {tip_v:.3f}"
            read_colour = (0, 255, 0) if ok else (0, 200, 255)
        else:
            readout = "no hand detected"
            read_colour = (0, 0, 255)
        cv2.putText(frame, readout, (12, 176), cv2.FONT_HERSHEY_SIMPLEX, 0.58,
                    read_colour, 2)
    cv2.putText(frame, f"{max(int(-(-left // 1)), 0)}", (w - 76, 82),
                cv2.FONT_HERSHEY_SIMPLEX, 2.0, colour, 4)
    # Draw guide rectangle after the panel so it is never hidden (LOW HOLD is
    # in the bottom band, v 0.95-1.00).
    x0, y0, x1, y1 = rect
    cv2.rectangle(frame, (int(x0 * w), int(y0 * h)), (int(x1 * w), int(y1 * h)),
                  (0, 255, 0), 3)
    cv2.rectangle(frame, (int(campad.ROI[0] * w), int(campad.ROI[1] * h)),
                  (int(campad.ROI[2] * w), int(campad.ROI[3] * h)), (255, 200, 0), 1)
    return frame


def _placement2_loop(cap, landmarker, rows, video=None, clock=time.monotonic):
    """Run the placement v2 cells, appending one row per camera frame."""
    t0 = clock()
    last_ts = 0

    def step(cell_i, rep, phase, title, desc, rect, dur, scored, extra=""):
        nonlocal last_ts
        start = clock()
        while True:
            now = clock()
            left = dur - (now - start)
            if left <= 0:
                break
            ok, frame = cap.read()
            if not ok:
                continue
            frame = cv2.flip(frame, 1)
            ms = max(int((now - t0) * 1000), last_ts + 1)
            last_ts = ms
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res = landmarker.detect_for_video(
                mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ms)
            (n_hands, hand_i, score, lm_acc, cu, cv_v, centres,
             wrist_v, tip_v, outside) = _placement2_observe(res)
            luma, sharp, contrast = box_light(frame)
            row = dict(video_frame=len(rows), t=now - t0, cell=cell_i, rep=rep,
                       phase=phase, scored=bool(scored), n_hands=n_hands,
                       hand_i=hand_i, score=score, lm=lm_acc, cu=cu, cv=cv_v,
                       centres=centres, wrist_v=wrist_v, tip_v=tip_v,
                       outside=bool(outside), luma=luma, sharp=sharp,
                       contrast=contrast)
            rows.append(row)
            if video is not None:
                if frame.shape[1] != 640 or frame.shape[0] != 480:
                    video.write(cv2.resize(frame, (640, 480)))
                else:
                    video.write(frame)
            show = frame.copy()
            draw_placement2(show, phase, title, desc, left, cell_i,
                            len(PLACEMENT2_CELLS), n_hands > 0, scored, rect, extra,
                            wrist_v=wrist_v, tip_v=tip_v)
            cv2.imshow("campad placement2 (q / Esc to abort)", show)
            if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                raise _Abort

    total_cells = len(PLACEMENT2_CELLS)
    _key, title, desc, rect = PLACEMENT2_CELLS[0]
    print(f"CELL 1/{total_cells} {title}: {desc}", flush=True)
    step(0, 0, "GET_READY", title, desc, rect, PLACEMENT2_LOW_READY_S, False,
         "wrist at/beyond bottom edge (v >= 0.95), fingertips in view (v <= 0.85)")
    step(0, 0, "HOLD", title, desc, rect, PLACEMENT2_LOW_REC_S, True,
         "hold wrist at bottom edge; keep fingertips in view")

    _key, title, desc, rect = PLACEMENT2_CELLS[1]
    print(f"CELL 2/{total_cells} {title}: {desc}", flush=True)
    reps = PLACEMENT2_RAISE_REPS
    for rep in range(1, reps + 1):
        step(1, rep, "GET_READY", title, desc, rect, PLACEMENT2_RAISE_READY_S, False,
             f"rep {rep}/{reps}: hand BELOW the frame")
        step(1, rep, "RAISE_HOLD", title, desc, rect, PLACEMENT2_RAISE_REC_S, True,
             f"rep {rep}/{reps}: raise into the box, hold 2 s")
        step(1, rep, "LOWER", title, desc, rect, PLACEMENT2_RAISE_LOWER_S, False,
             f"rep {rep}/{reps}: lower the hand below the frame")

    _key, title, desc, rect = PLACEMENT2_CELLS[2]
    print(f"CELL 3/{total_cells} {title}: {desc}", flush=True)
    rep = 0
    total_reps = sum(n for _d, n in PLACEMENT2_FLICK_DIRS)
    for direction, n_dir in PLACEMENT2_FLICK_DIRS:
        for k in range(1, n_dir + 1):
            rep += 1
            step(2, rep, "GET_READY", title, desc, rect, PLACEMENT2_FLICK_READY_S, False,
                 f"rep {rep}/{total_reps}: hand low in box; next flick {direction} {k}/{n_dir}")
            step(2, rep, "FLICK", title, desc, rect, PLACEMENT2_FLICK_REC_S, True,
                 f"rep {rep}/{total_reps}: flick {direction} {k}/{n_dir} through the box")

    # Click-pose cells (pre-registered 2026-12-25 13:36 IST): 8 s holds, 40 s
    # click cell, and the same pinch hold again at the end (drift check).
    for cell_i in (3, 4, 5):
        _key, title, desc, rect = PLACEMENT2_CELLS[cell_i]
        print(f"CELL {cell_i + 1}/{total_cells} {title}: {desc}", flush=True)
        step(cell_i, 0, "GET_READY", title, desc, rect, PLACEMENT2_HOLD_READY_S, False,
             "hand in the working position, inside the box")
        step(cell_i, 0, "HOLD", title, desc, rect, PLACEMENT2_HOLD_REC_S, True,
             "hold the pose; keep the whole hand in view")
    cell_i = 6
    _key, title, desc, rect = PLACEMENT2_CELLS[cell_i]
    print(f"CELL {cell_i + 1}/{total_cells} {title}: {desc}", flush=True)
    step(cell_i, 0, "GET_READY", title, desc, rect, PLACEMENT2_CLICK_READY_S, False,
         "hand raised in the working position")
    step(cell_i, 0, "HOLD", title, desc, rect, PLACEMENT2_CLICK_REC_S, True,
         "one click about every 3 s, 10 clicks; keep the hand raised")
    cell_i = 7
    _key, title, desc, rect = PLACEMENT2_CELLS[cell_i]
    print(f"CELL {cell_i + 1}/{total_cells} {title}: {desc}", flush=True)
    step(cell_i, 0, "GET_READY", title, desc, rect, PLACEMENT2_HOLD_READY_S, False,
         "hand in the working position, inside the box")
    step(cell_i, 0, "HOLD", title, desc, rect, PLACEMENT2_HOLD_REC_S, True,
         "hold the PINCH pose again (drift check)")

    # Click-from-rest cells (pre-registered 2026-12-25 14:16 IST).
    cell_i = 8
    _key, title, desc, rect = PLACEMENT2_CELLS[cell_i]
    print(f"CELL {cell_i + 1}/{total_cells} {title}: {desc}", flush=True)
    step(cell_i, 0, "GET_READY", title, desc, rect, PLACEMENT2_HOLD_READY_S, False,
         "hand at your natural resting position")
    step(cell_i, 0, "HOLD", title, desc, rect, PLACEMENT2_HOLD_REC_S, True,
         "hold your resting position; natural working posture")
    cell_i = 9
    _key, title, desc, rect = PLACEMENT2_CELLS[cell_i]
    print(f"CELL {cell_i + 1}/{total_cells} {title}: {desc}", flush=True)
    step(cell_i, 0, "GET_READY", title, desc, rect, PLACEMENT2_CLICK_READY_S, False,
         "hand at your natural resting position")
    step(cell_i, 0, "HOLD", title, desc, rect, PLACEMENT2_CLICK_REC_S, True,
         "one click about every 3 s, 10 clicks; rest between clicks, raise only to click")


def _lost_runs(rows):
    """Maximal runs of n_hands == 0 in an ordered list of rows."""
    runs, cur = [], []
    for r in rows:
        if int(r["n_hands"]) == 0:
            cur.append(r)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return runs


def _gap_duration(run):
    return float(run[-1]["t"] - run[0]["t"]) if len(run) > 1 else 0.0


def placement2_metrics(rows):
    """Per-cell placement v2 numbers and pre-registered PASS/FAIL flags."""
    out = []
    for i, (key, title, _desc, _rect) in enumerate(PLACEMENT2_CELLS):
        sel = [r for r in rows if r["cell"] == i and r["scored"]]
        n = len(sel)
        n_det = sum(1 for r in sel if int(r["n_hands"]) > 0)
        n_rej = sum(1 for r in sel if int(r["n_hands"]) > 0 and int(r["hand_i"]) < 0)
        det_pct = _pct(n_det, n)
        rej_pct = _pct(n_rej, n)
        m = dict(i=i, key=key, title=title, n=n, n_det=n_det, det_pct=det_pct,
                 n_rej=n_rej, rej_pct=rej_pct)
        # Extra per-cell numbers (descriptive; pre-registered 2026-12-25 13:36 IST).
        d_sel = [r for r in sel if int(r["n_hands"]) > 0]
        m["outside"] = sum(1 for r in sel if bool(r.get("outside", False)))
        wv = [float(r.get("wrist_v", float("nan"))) for r in d_sel]
        tv = [float(r.get("tip_v", float("nan"))) for r in d_sel]
        wv = [x for x in wv if math.isfinite(x)]
        tv = [x for x in tv if math.isfinite(x)]
        m["wrist_p"] = (tuple(float(v) for v in np.percentile(wv, [5, 50, 95]))
                        if wv else (float("nan"),) * 3)
        m["tip_p"] = (tuple(float(v) for v in np.percentile(tv, [5, 50, 95]))
                      if tv else (float("nan"),) * 3)
        sc = [float(r.get("score", float("nan"))) for r in d_sel]
        sc = [x for x in sc if math.isfinite(x)]
        m["score_p"] = (tuple(float(v) for v in np.percentile(sc, [5, 50]))
                        if sc else (float("nan"),) * 2)
        for name in ("luma", "sharp", "contrast"):
            vals = [float(r.get(name, float("nan"))) for r in sel]
            vals = [x for x in vals if math.isfinite(x)]
            m[name] = float(np.mean(vals)) if vals else float("nan")
            m[name + "_n"] = len(vals)
        if key in PLACEMENT2_NEW_KEYS:
            m["pass"] = bool(n > 0 and n_det * 100 >= 95 * n)
            m["result"] = "PASS" if m["pass"] else "FAIL"
        elif key == "low_hold":
            pairs = []
            for r in sel:
                wv = float(r.get("wrist_v", float("nan")))
                tv = float(r.get("tip_v", float("nan")))
                if math.isfinite(wv) and math.isfinite(tv):
                    pairs.append((wv, tv))
            m["n_valid"] = len(pairs)
            m["wrist_med"] = (float(np.median([w for w, _ in pairs]))
                              if pairs else float("nan"))
            m["tip_med"] = (float(np.median([t for _, t in pairs]))
                            if pairs else float("nan"))
            m["valid"] = bool(
                pairs and m["wrist_med"] >= PLACEMENT2_LOW_WRIST_MIN
                and m["tip_med"] <= PLACEMENT2_LOW_TIP_MAX)
            if not m["valid"]:
                m["pass"] = False
                m["result"] = "not tested"
            else:
                m["pass"] = bool(n > 0 and n_det * 100 >= 95 * n)
                m["result"] = "PASS" if m["pass"] else "FAIL"
        elif key == "raise_below":
            reps = sorted(set(int(r["rep"]) for r in sel))
            details = []
            for rep in reps:
                rr = sorted([r for r in sel if int(r["rep"]) == rep], key=lambda r: r["t"])
                start = None
                for k, r in enumerate(rr):
                    if (int(r["n_hands"]) > 0 and math.isfinite(r["cv"])
                            and r["cv"] <= 0.85):
                        start = k
                        break
                reached = start is not None
                longest = 0.0
                if reached:
                    for run in _lost_runs(rr[start:]):
                        longest = max(longest, _gap_duration(run))
                ok = bool(reached and longest <= 0.2)
                details.append(dict(rep=rep, reached=reached, longest=longest, ok=ok))
            m["reps"] = details
            m["reps_passed"] = sum(1 for d in details if d["ok"])
            m["pass"] = bool(m["reps_passed"] >= 4)
        else:
            longest = 0.0
            reps = sorted(set(int(r["rep"]) for r in sel))
            for rep in reps:
                rr = sorted([r for r in sel if int(r["rep"]) == rep], key=lambda r: r["t"])
                for run in _lost_runs(rr):
                    longest = max(longest, _gap_duration(run))
            m["longest_gap"] = longest
            m["pass"] = bool(n > 0 and n_det * 100 >= 95 * n and longest <= 0.2)
        out.append(m)
    return out


def _placement2_save(rows, outdir, partial, note=""):
    n = len(rows)
    lms = np.full((n, 21, 2), np.nan, dtype=np.float32)
    cents = np.full((n, 4), np.nan, dtype=np.float32)
    for k, r in enumerate(rows):
        if r["lm"] is not None:
            lms[k] = np.asarray(r["lm"], dtype=np.float32)
        cents[k] = np.asarray(r["centres"], dtype=np.float32)
    return campad.save_npz(
        os.path.join(outdir, "frames.npz"), partial,
        video_frame=np.array([r["video_frame"] for r in rows], dtype=int),
        t=np.array([r["t"] for r in rows], dtype=float),
        cell=np.array([r["cell"] for r in rows], dtype=int),
        rep=np.array([r["rep"] for r in rows], dtype=int),
        phase=np.array([r["phase"] for r in rows], dtype=str),
        scored=np.array([r["scored"] for r in rows], dtype=bool),
        n_hands=np.array([r["n_hands"] for r in rows], dtype=int),
        hand_i=np.array([r["hand_i"] for r in rows], dtype=int),
        score=np.array([r["score"] for r in rows], dtype=float),
        cu=np.array([r["cu"] for r in rows], dtype=float),
        cv=np.array([r["cv"] for r in rows], dtype=float),
        wrist_v=np.array([r.get("wrist_v", float("nan")) for r in rows], dtype=float),
        tip_v=np.array([r.get("tip_v", float("nan")) for r in rows], dtype=float),
        outside=np.array([bool(r.get("outside", False)) for r in rows], dtype=bool),
        luma=np.array([r.get("luma", float("nan")) for r in rows], dtype=float),
        sharp=np.array([r.get("sharp", float("nan")) for r in rows], dtype=float),
        contrast=np.array([r.get("contrast", float("nan")) for r in rows], dtype=float),
        centres=cents, lm=lms, note=np.array(str(note or "")))


def placement2_report(rows, outdir, partial=False, video_path=None, note=""):
    ok, msg = _placement2_save(rows, outdir, partial, note=note)
    if not ok:
        print(f"WARNING: could not save frames: {msg}", flush=True)
    print("\nPlacement v2 results (descriptive only: one person, one session, no tests)")
    print(f"Note: {note if note else '(none)'}")
    for m in placement2_metrics(rows):
        print(f"\ncell {m['i'] + 1} {m['title']}: scored={m['n']} frames")
        print(f"  detection (n_hands > 0): {m['n_det']}/{m['n']} ({m['det_pct']:.1f}%)")
        print(f"  rejected (n_hands > 0, hand_i == -1): {m['n_rej']}/{m['n']} "
              f"({m['rej_pct']:.1f}% of scored)")
        print(f"  wrist v p5/p50/p95: {m['wrist_p'][0]:.3f} / {m['wrist_p'][1]:.3f} / {m['wrist_p'][2]:.3f}")
        print(f"  tip v p5/p50/p95: {m['tip_p'][0]:.3f} / {m['tip_p'][1]:.3f} / {m['tip_p'][2]:.3f}")
        print(f"  frames with a landmark outside the image: {m['outside']}/{m['n']}")
        print(f"  hand score p5/p50: {m['score_p'][0]:.3f} / {m['score_p'][1]:.3f}")
        print(f"  box mean luma: {m['luma']:.2f} (n={m['luma_n']}); box sharpness "
              f"(Laplacian var): {m['sharp']:.1f}; box contrast (p95-p5): {m['contrast']:.1f}")
        if m["key"] in PLACEMENT2_NEW_KEYS:
            print("  PASS rule: n_hands > 0 in >=95% of scored frames")
            print(f"  result: {m['result']}")
        elif m["key"] == "low_hold":
            if m["n_valid"]:
                print(f"  wrist v median: {m['wrist_med']:.3f} "
                      f"(valid frames={m['n_valid']})")
                print(f"  fingertip v median: {m['tip_med']:.3f}")
            else:
                print("  wrist v median: n/a (no finite frames)")
                print("  fingertip v median: n/a")
            print("  validity: median wrist v >=0.95 and median fingertip v <=0.85")
            print(f"  valid test: {'yes' if m['valid'] else 'no'}")
            print("  PASS rule: valid and n_hands > 0 in >=95% of scored frames")
            print(f"  result: {m['result']}")
        elif m["key"] == "raise_below":
            print(f"  reps passed: {m['reps_passed']}/{len(m['reps'])} "
                  "(need >=4/5; no n_hands=0 gap >0.2 s after centre v<=0.85)")
            for d in m["reps"]:
                if not d["reached"]:
                    print(f"    rep {d['rep']}: FAIL (centre never reached v<=0.85)")
                else:
                    print(f"    rep {d['rep']}: {'PASS' if d['ok'] else 'FAIL'} "
                          f"(longest lost gap {d['longest']:.3f} s)")
            print(f"  result: {'PASS' if m['pass'] else 'FAIL'}")
        else:
            print(f"  longest lost gap: {m['longest_gap']:.3f} s")
            print("  PASS rule: n_hands > 0 in >=95% and no lost gap >0.2 s")
            print(f"  result: {'PASS' if m['pass'] else 'FAIL'}")
    if partial:
        print("\nPartial data saved (frames_partial.npz).")
    return ok


def _open_placement2_video(path):
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"),
                             float(campad.CAM_FPS), (640, 480))
    if not writer.isOpened():
        try:
            writer.release()
        except Exception:
            pass
        raise RuntimeError(f"cannot open video writer: {path}")
    return writer


def run_placement2(cap, landmarker, save_video=False, clock=time.monotonic, note=""):
    """Placement v2: 10 guided cells, dry-run only, optional local MJPG video."""
    outdir = campad.new_run_dir("placement2")
    print(f"Output directory: {outdir}")
    video_path = os.path.join(outdir, "placement2.avi") if save_video else None
    video = None
    if video_path:
        try:
            video = _open_placement2_video(video_path)
        except Exception as exc:
            raise SystemExit(f"could not start video: {exc!r}") from exc
        print(f"Saving video: {video_path}")
        print("Video is local only (can show face and room); 640x480 MJPG, mode 600.")
    else:
        print("Video not saved (add --save-video to save a local 640x480 MJPG video).")
    rows = []
    partial = True
    aborted = False
    try:
        try:
            _placement2_loop(cap, landmarker, rows, video=video, clock=clock)
            partial = False
        except (_Abort, KeyboardInterrupt):
            aborted = True
            print("aborted: saving the frames recorded so far", flush=True)
        except Exception as exc:                  # noqa: BLE001 - saved, then raised
            print(f"error: {exc!r}: saving the frames recorded so far", flush=True)
            raise
    finally:
        if video is not None:
            try:
                video.release()
            except Exception as exc:              # noqa: BLE001 - reported
                print(f"video release error: {exc!r}", flush=True)
            if video_path and os.path.exists(video_path):
                try:
                    os.chmod(video_path, 0o600)
                except OSError as exc:
                    print(f"could not set video mode 600: {exc!r}", flush=True)
        if video_path:
            if os.path.exists(video_path):
                print(f"Video saved: {video_path}")
                print(f"Video size: {os.path.getsize(video_path)} bytes")
            else:
                print(f"Video not written: {video_path}")
        placement2_report(rows, outdir, partial, video_path=video_path, note=note)
    if aborted:
        raise SystemExit("aborted by user; partial data saved")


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
    ap.add_argument("--dry-run", action="store_true",
                    help="with --placement: required; never creates a touchpad")
    ap.add_argument("--placement", action="store_true",
                    help="placement test: 8 guided cells (needs --dry-run; never creates a touchpad)")
    ap.add_argument("--placement2", action="store_true",
                    help="placement v2: 10 guided cells (needs --dry-run; never creates a touchpad)")
    ap.add_argument("--save-video", action="store_true",
                    help="with --placement2: save a local 640x480 MJPG video (mode 600)")
    ap.add_argument("--note", default="",
                    help="with --placement2: lighting/condition note saved in npz and report")
    ap.add_argument("--emit", nargs="+", metavar="NPZ",
                    help="replay recordings through a real VirtualTouchpad")
    args = ap.parse_args()

    if args.placement and not args.dry_run:
        ap.error("--placement tracks the hand only; add --dry-run so no touchpad is created")
    if args.placement2 and not args.dry_run:
        ap.error("--placement2 tracks the hand only; add --dry-run so no touchpad is created")
    if args.save_video and not args.placement2:
        ap.error("--save-video is only for --placement2")
    if args.note and not args.placement2:
        ap.error("--note is only for --placement2")
    if args.placement and args.placement2:
        ap.error("choose one of --placement or --placement2")
    if args.placement2:
        args.preview = True
        campad.ensure_model()
        cap, landmarker = make_camera(), make_landmarker()
        try:
            run_placement2(cap, landmarker, save_video=args.save_video,
                           note=args.note)
        finally:
            landmarker.close()
            cap.release()
            cv2.destroyAllWindows()
        return
    if args.placement:
        args.preview = True
        campad.ensure_model()
        cap, landmarker = make_camera(), make_landmarker()
        try:
            run_placement(cap, landmarker)
        finally:
            landmarker.close()
            cap.release()
            cv2.destroyAllWindows()
        return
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
