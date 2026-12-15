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
    ap.add_argument("--emit", nargs="+", metavar="NPZ",
                    help="replay recordings through a real VirtualTouchpad")
    args = ap.parse_args()

    if args.emit:
        emit(args.emit)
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
