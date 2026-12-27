#!/usr/bin/env python3
"""Offline redetect: replay a placement2 video at three detection thresholds.

This never touches the camera, the touchpad or Hyprland. It refuses to run
without the saved video. For each cell it compares frames with a hand at
min_hand_detection_confidence 0.6 (current), 0.4 and 0.3, with every other
HandLandmarker option fixed, and writes labelled contact sheets (up to 12
recovered frames per cell per lower threshold) for eye confirmation.

    .venv/bin/python redetect.py ~/.local/share/campad/recordings/placement2_<epoch>

Pre-registered rule (trial_criteria.md, 2026-12-20 13:35 IST): a lower threshold
counts as helping only if it recovers frames AND the user confirms by eye on
the contact sheet that a hand is really there. False positives are reported
after that eye review; nothing is adopted automatically.
"""
import argparse
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import calibrate
import campad
import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

THRESHOLDS = (0.6, 0.4, 0.3)
BASE_THRESHOLD = 0.6
LOWER_THRESHOLDS = tuple(t for t in THRESHOLDS if t < BASE_THRESHOLD)
SHEET_MAX = 12
VIDEO_NAME = "placement2.avi"
META_NAME = "frames.npz"

# Pre-registered tracking/presence variants: name, detection, presence, tracking.
VARIANTS = (
    ("V0", 0.6, 0.5, 0.5),
    ("V1", 0.6, 0.3, 0.3),
    ("V2", 0.4, 0.3, 0.3),
    ("V3", 0.3, 0.3, 0.3),
)


def make_landmarker(threshold):
    """Same options as calibrate/site, only detection confidence changes."""
    return calibrate.make_landmarker(min_hand_detection_confidence=float(threshold))


def make_variant_landmarker(detection, presence, tracking):
    """Same options as calibrate/site, with the three confidence values given."""
    return vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=campad.MODEL_PATH),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=2,
        min_hand_detection_confidence=float(detection),
        min_hand_presence_confidence=float(presence),
        min_tracking_confidence=float(tracking)))


def resolve_paths(path):
    """Return (video_path, meta_path, outdir) or raise ValueError."""
    p = os.path.abspath(path)
    if os.path.isdir(p):
        video = os.path.join(p, VIDEO_NAME)
        meta = os.path.join(p, META_NAME)
    else:
        video = p
        meta = os.path.join(os.path.dirname(p), META_NAME)
    if not os.path.isfile(video):
        raise ValueError(f"video not found: {video}")
    if not os.path.isfile(meta):
        raise ValueError(f"metadata not found next to the video: {meta}")
    return video, meta, os.path.dirname(video)


def load_meta(meta_path):
    """Per-video-frame cell and scored flags from frames.npz."""
    with np.load(meta_path, allow_pickle=False) as d:
        cell = np.asarray(d["cell"], dtype=int).reshape(-1)
        scored = np.asarray(d["scored"], dtype=bool).reshape(-1)
    return cell, scored


def replay_video(video_path, thresholds=THRESHOLDS, landmarker_factory=None,
                 cap_factory=None, fps=None):
    """Replay the video once per threshold; return {threshold: bool array}."""
    landmarker_factory = landmarker_factory or make_landmarker
    cap_factory = cap_factory or cv2.VideoCapture
    fps = float(fps or campad.CAM_FPS)
    has = {}
    n_frames = None
    for thr in thresholds:
        cap = cap_factory(video_path)
        if not cap.isOpened():
            raise RuntimeError(f"cannot open video: {video_path}")
        landmarker = landmarker_factory(thr)
        flags = []
        try:
            last_ms = 0
            i = 0
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                ms = max(int(round(i * 1000.0 / fps)), last_ms + 1)
                last_ms = ms
                res = landmarker.detect_for_video(
                    mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ms)
                try:
                    n = len(res.hand_landmarks)
                except (AttributeError, TypeError):
                    n = 0
                flags.append(bool(n > 0))
                i += 1
        finally:
            try:
                landmarker.close()
            except Exception:                     # noqa: BLE001 - keep cleanup
                pass
            cap.release()
        if n_frames is None:
            n_frames = len(flags)
        elif len(flags) != n_frames:
            raise RuntimeError(f"video frame count changed between thresholds "
                               f"({n_frames} vs {len(flags)})")
        has[float(thr)] = np.asarray(flags, dtype=bool)
    return has, (0 if n_frames is None else n_frames)


def _sheet_indices(indices, limit=SHEET_MAX):
    """Pick up to `limit` recovered frame numbers, spread across the list."""
    idx = [int(i) for i in indices]
    if len(idx) <= limit:
        return idx
    pos = np.linspace(0, len(idx) - 1, limit).round().astype(int)
    return [idx[int(p)] for p in pos]


def _grab_frames(video_path, wanted, cap_factory=None):
    """Read only the requested frame numbers from the video."""
    cap_factory = cap_factory or cv2.VideoCapture
    remaining = set(int(i) for i in wanted)
    got = {}
    if not remaining:
        return got
    cap = cap_factory(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"cannot open video: {video_path}")
    try:
        i = 0
        while remaining:
            ok, frame = cap.read()
            if not ok:
                break
            if i in remaining:
                got[i] = frame.copy()
                remaining.remove(i)
            i += 1
    finally:
        cap.release()
    return got


def _labelled_tile(frame, frame_idx, width=320, height=240):
    tile = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
    cv2.rectangle(tile, (0, 0), (150, 26), (0, 0, 0), -1)
    cv2.putText(tile, f"frame {frame_idx}", (4, 19), cv2.FONT_HERSHEY_SIMPLEX,
                0.55, (0, 255, 255), 1, cv2.LINE_AA)
    return tile


def write_contact_sheet(frames_by_idx, labels, path, cols=4):
    """Write a labelled contact sheet; return path or None if no frames."""
    tiles = [_labelled_tile(frames_by_idx[int(i)], int(i))
             for i in labels if int(i) in frames_by_idx]
    if not tiles:
        return None
    rows = (len(tiles) + cols - 1) // cols
    tile_h, tile_w = tiles[0].shape[:2]
    canvas = np.zeros((rows * tile_h, cols * tile_w, 3), dtype=np.uint8)
    for k, tile in enumerate(tiles):
        r, c = divmod(k, cols)
        canvas[r * tile_h:(r + 1) * tile_h, c * tile_w:(c + 1) * tile_w] = tile
    campad.ensure_private_dir(os.path.dirname(os.path.abspath(path)))
    if not cv2.imwrite(path, canvas):
        raise RuntimeError(f"could not write contact sheet: {path}")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return path


def _frame_list(indices, limit=24):
    vals = [str(int(i)) for i in indices]
    if len(vals) <= limit:
        return ", ".join(vals)
    return ", ".join(vals[:limit]) + f", ... ({len(vals)} total)"


def analyze(video_path, meta_path, outdir, thresholds=THRESHOLDS,
            landmarker_factory=None, cap_factory=None, sheets=True):
    """Replay and report; return (report_text, {sheet_key: path})."""
    cell, scored = load_meta(meta_path)
    has, n_frames = replay_video(video_path, thresholds=thresholds,
                                 landmarker_factory=landmarker_factory,
                                 cap_factory=cap_factory)
    if n_frames != len(cell):
        raise RuntimeError(f"metadata has {len(cell)} rows but the video has "
                           f"{n_frames} frames")
    base = has[float(BASE_THRESHOLD)]
    lower = [float(t) for t in thresholds if float(t) < float(BASE_THRESHOLD)]
    sheetdir = os.path.join(outdir, "redetect")
    lines = [
        "Placement v2 redetect (offline replay; scored frames only)",
        f"video: {video_path}",
        f"frames: {n_frames}",
        "threshold = min_hand_detection_confidence; all other HandLandmarker "
        "options fixed.",
        "Rule: a lower threshold helps only if it recovers frames AND you "
        "confirm by eye on the contact sheet that a hand is really there. "
        "Report any labelled frame with no real hand as a false positive.",
    ]
    sheets_out = {}
    recovered = {}
    for i, (key, title, _desc, _rect) in enumerate(calibrate.PLACEMENT2_CELLS):
        mask = scored & (cell == i)
        n = int(mask.sum())
        lines.append("")
        lines.append(f"cell {i + 1} {title}: scored={n} frames")
        counts = []
        for thr in thresholds:
            thr = float(thr)
            count = int((has[thr] & mask).sum())
            pct = 100.0 * count / n if n else float("nan")
            counts.append(f"{thr:.1f} = {count}/{n} ({pct:.1f}%)")
        lines.append("  with hand: " + "; ".join(counts))
        for thr in lower:
            rec = np.flatnonzero(mask & (~base) & has[thr])
            recovered[(i, thr)] = rec
            lines.append(f"  {thr:.1f} recovered vs 0.6: {len(rec)} frames")
            if len(rec) == 0:
                lines.append("    contact sheet: none (0 recovered)")
                lines.append("    false positives: none possible without "
                             "recovered frames")
                continue
            lines.append(f"    recovered frame numbers: {_frame_list(rec)}")
            pick = _sheet_indices(rec)
            sheet_path = os.path.join(sheetdir, f"c{i:02d}_{int(round(thr * 100)):03d}.png")
            if sheets:
                got = _grab_frames(video_path, pick, cap_factory=cap_factory)
                missing = [int(x) for x in pick if int(x) not in got]
                if missing:
                    lines.append(f"    WARNING: could not read frames {missing}")
                written = write_contact_sheet(
                    got, [int(x) for x in pick if int(x) in got], sheet_path)
                if written:
                    sheets_out[(i, thr)] = written
                    lines.append(f"    contact sheet (up to {SHEET_MAX} "
                                 f"recovered frames): {written}")
                else:
                    lines.append("    contact sheet: not written")
            else:
                lines.append(f"    contact sheet: disabled ({sheet_path})")
            lines.append("    false positives: check the sheet by eye; "
                         "report any tile labelled frame N with no real hand.")
    return "\n".join(lines) + "\n", sheets_out


def load_variant_meta(meta_path):
    """Full per-video-frame metadata needed for variant metrics."""
    with np.load(meta_path, allow_pickle=False) as d:
        needed = ("cell", "scored", "rep", "phase", "t", "video_frame")
        missing = [k for k in needed if k not in d.files]
        if missing:
            raise RuntimeError(f"metadata missing fields: {missing}")
        out = {}
        for key in needed:
            arr = np.asarray(d[key])
            if key in ("cell", "rep", "video_frame"):
                out[key] = arr.astype(int).reshape(-1)
            elif key == "scored":
                out[key] = arr.astype(bool).reshape(-1)
            elif key == "phase":
                out[key] = arr.astype(str).reshape(-1)
            else:
                out[key] = arr.astype(float).reshape(-1)
    return out


def replay_variants(video_path, variants=VARIANTS, landmarker_factory=None,
                    cap_factory=None, fps=None):
    """Replay video for each variant; return {name: dict(has, lm)}, n_frames."""
    landmarker_factory = landmarker_factory or make_variant_landmarker
    cap_factory = cap_factory or cv2.VideoCapture
    fps = float(fps or campad.CAM_FPS)
    out = {}
    n_frames = None
    for name, det, pres, track in variants:
        cap = cap_factory(video_path)
        if not cap.isOpened():
            raise RuntimeError(f"cannot open video: {video_path}")
        landmarker = landmarker_factory(det, pres, track)
        flags, coords = [], []
        try:
            last_ms = 0
            i = 0
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                ms = max(int(round(i * 1000.0 / fps)), last_ms + 1)
                last_ms = ms
                res = landmarker.detect_for_video(
                    mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ms)
                try:
                    hands = list(res.hand_landmarks)[:1]
                except (AttributeError, TypeError):
                    hands = []
                flags.append(bool(hands))
                if hands:
                    try:
                        coords.append([(float(p.x), float(p.y)) for p in hands[0]])
                    except (AttributeError, TypeError, ValueError):
                        coords.append([(float("nan"), float("nan"))] * 21)
                        flags[-1] = False
                else:
                    coords.append([(float("nan"), float("nan"))] * 21)
                i += 1
        finally:
            try:
                landmarker.close()
            except Exception:                     # noqa: BLE001 - keep cleanup
                pass
            cap.release()
        if n_frames is None:
            n_frames = len(flags)
        elif len(flags) != n_frames:
            raise RuntimeError(f"video frame count changed between variants "
                               f"({n_frames} vs {len(flags)})")
        lm = np.asarray(coords, dtype=float).reshape((-1, 21, 2))
        out[name] = dict(has=np.asarray(flags, dtype=bool), lm=lm)
    return out, (0 if n_frames is None else n_frames)


def _ordered(indices, t):
    idx = np.asarray(indices, dtype=int).reshape(-1)
    if len(idx) == 0:
        return idx
    return idx[np.argsort(t[idx])]


def _lost_gap_duration(seq, has, t):
    """Longest lost run in an ordered frame list; duration first-to-last lost."""
    longest = 0.0
    cur = []
    for k in seq:
        if not has[int(k)]:
            cur.append(int(k))
        elif cur:
            dur = float(t[cur[-1]] - t[cur[0]]) if len(cur) > 1 else 0.0
            longest = max(longest, dur)
            cur = []
    if cur:
        dur = float(t[cur[-1]] - t[cur[0]]) if len(cur) > 1 else 0.0
        longest = max(longest, dur)
    return longest


def _variant_raise(meta, has, lm):
    cell, rep, scored, t = meta["cell"], meta["rep"], meta["scored"], meta["t"]
    sel = np.flatnonzero((cell == 1) & scored)
    details = []
    for r in sorted(set(int(x) for x in rep[sel])):
        rr = _ordered(sel[rep[sel] == r], t)
        start = None
        for pos, k in enumerate(rr):
            k = int(k)
            if has[k] and np.isfinite(lm[k]).all():
                cv = float(np.mean(lm[k, :, 1]))
                if math.isfinite(cv) and cv <= 0.85:
                    start = pos
                    break
        if start is None:
            details.append(dict(rep=r, reached=False, longest=0.0, ok=False))
            continue
        longest = _lost_gap_duration(rr[start:], has, t)
        details.append(dict(rep=r, reached=True, longest=longest,
                            ok=bool(longest <= 0.2)))
    passed = sum(1 for d in details if d["ok"])
    return dict(reps=details, passed=passed, ok=bool(passed >= 4))


def _variant_flicks(meta, has):
    cell, rep, scored, t = meta["cell"], meta["rep"], meta["scored"], meta["t"]
    sel = np.flatnonzero((cell == 2) & scored)
    longest = 0.0
    for r in sorted(set(int(x) for x in rep[sel])):
        rr = _ordered(sel[rep[sel] == r], t)
        longest = max(longest, _lost_gap_duration(rr, has, t))
    return float(longest)


def _variant_jitter(meta, has, lm):
    cell, scored, t = meta["cell"], meta["scored"], meta["t"]
    rr = _ordered(np.flatnonzero((cell == 0) & scored), t)
    steps = []
    for a, b in zip(rr[:-1], rr[1:]):
        a, b = int(a), int(b)
        if not (has[a] and has[b]):
            continue
        if not (np.isfinite(lm[a, 8]).all() and np.isfinite(lm[b, 8]).all()):
            continue
        dx = (lm[b, 8, 0] - lm[a, 8, 0]) * 640.0
        dy = (lm[b, 8, 1] - lm[a, 8, 1]) * 480.0
        steps.append(float(math.hypot(dx, dy)))
    if not steps:
        return dict(p50=float("nan"), p95=float("nan"), n=0)
    p50, p95 = np.percentile(np.asarray(steps, dtype=float), [50, 95])
    return dict(p50=float(p50), p95=float(p95), n=len(steps))


def analyze_variants(video_path, meta_path, outdir, variants=VARIANTS,
                     landmarker_factory=None, cap_factory=None, sheets=True):
    """Replay the pre-registered V0-V3 variants and report. Report only."""
    meta = load_variant_meta(meta_path)
    has, n_frames = replay_variants(video_path, variants=variants,
                                    landmarker_factory=landmarker_factory,
                                    cap_factory=cap_factory)
    if n_frames != len(meta["cell"]):
        raise RuntimeError(f"metadata has {len(meta['cell'])} rows but the video "
                           f"has {n_frames} frames")
    base_name = variants[0][0]
    base_has = has[base_name]["has"]
    cell, scored, rep, t = meta["cell"], meta["scored"], meta["rep"], meta["t"]
    sheetdir = os.path.join(outdir, "redetect", "variants")
    lines = [
        "Placement v2 tracking/presence variants (offline replay; scored frames only)",
        f"video: {video_path}",
        f"frames: {n_frames}",
        "Variants (detection/presence/tracking): "
        + "; ".join(f"{n}={d:.1f}/{p:.1f}/{k:.1f}" for n, d, p, k in variants),
        "Only those three confidence values change; all other options are fixed.",
        "Helping rule: a variant helps only if it strictly increases RAISE reps "
        "passing or FLICKS pooled detection AND the eye check finds no false "
        "positives. Report only; no campad.py constants changed.",
    ]
    sheets_out = {}
    for i, (key, title, _desc, _rect) in enumerate(calibrate.PLACEMENT2_CELLS):
        mask = scored & (cell == i)
        n = int(mask.sum())
        lines.append("")
        lines.append(f"cell {i + 1} {title}: scored={n} frames")
        counts = []
        for name, _d, _p, _k in variants:
            cnt = int((has[name]["has"] & mask).sum())
            pct = 100.0 * cnt / n if n else float("nan")
            counts.append(f"{name} = {cnt}/{n} ({pct:.1f}%)")
        lines.append("  with hand: " + "; ".join(counts))
        for name, _d, _p, _k in variants:
            h = has[name]["has"]
            rec = np.flatnonzero(mask & (~base_has) & h)
            lost = np.flatnonzero(mask & base_has & (~h))
            net = len(rec) - len(lost)
            sheet_path = None
            if name != base_name and len(rec) > 0:
                pick = _sheet_indices(rec)
                sheet_path = os.path.join(sheetdir, name, f"c{i:02d}.png")
                if sheets:
                    got = _grab_frames(video_path, pick, cap_factory=cap_factory)
                    written = write_contact_sheet(
                        got, [int(x) for x in pick if int(x) in got], sheet_path)
                    if written:
                        sheets_out[(name, i)] = written
                        sheet_path = written
                    else:
                        sheet_path = None
                else:
                    sheet_path = f"disabled ({sheet_path})"
            if name == base_name:
                lines.append(f"  {name}: recovered=0 lost=0 net=0; contact sheet: none")
            else:
                lines.append(f"  {name}: recovered={len(rec)} lost={len(lost)} "
                             f"net={net:+d}; contact sheet: {sheet_path or 'none (0 recovered)'}")
                if len(rec) > 0 and sheets:
                    lines.append(f"    recovered frame numbers: {_frame_list(rec)}")
        if key == "low_hold":
            lines.append("  index-tip jitter at rest (px):")
            for name, _d, _p, _k in variants:
                j = _variant_jitter(meta, has[name]["has"], has[name]["lm"])
                lines.append(f"    {name}: p50={j['p50']:.2f} p95={j['p95']:.2f} "
                             f"(pairs={j['n']})")
        elif key == "raise_below":
            summaries = []
            lines.append("  RAISE reps passing (need >=4/5; no gap >0.2 s after v<=0.85):")
            for name, _d, _p, _k in variants:
                r = _variant_raise(meta, has[name]["has"], has[name]["lm"])
                summaries.append(f"{name} = {r['passed']}/{len(r['reps'])}")
                gaps = "; ".join(
                    f"rep {d['rep']} {'PASS' if d['ok'] else 'FAIL'}"
                    + (f" (gap {d['longest']:.3f} s)" if d["reached"]
                       else " (never reached v<=0.85)")
                    for d in r["reps"])
                lines.append(f"    {name}: {r['passed']}/{len(r['reps'])} -- {gaps}")
            lines.append("  RAISE summary: " + "; ".join(summaries))
        else:
            summaries = []
            for name, _d, _p, _k in variants:
                summaries.append(f"{name} = {_variant_flicks(meta, has[name]['has']):.3f} s")
            lines.append("  FLICKS pooled longest gap: " + "; ".join(summaries))
        lines.append("  false positives: check the contact sheets by eye; report any "
                     "tile labelled frame N with no real hand.")
    return "\n".join(lines) + "\n", sheets_out


def main(argv=None):
    ap = argparse.ArgumentParser(description="offline redetect on a placement2 video")
    ap.add_argument("path", nargs="?",
                    help="placement2_<epoch> folder or its placement2.avi video")
    ap.add_argument("--no-sheets", action="store_true",
                    help="skip writing contact sheet images (counts only)")
    ap.add_argument("--variants", action="store_true",
                    help="replay the pre-registered V0-V3 tracking/presence variants")
    args = ap.parse_args(argv)
    if not args.path:
        ap.error("video path required (placement2_<epoch> folder or placement2.avi)")
    try:
        video, meta, outdir = resolve_paths(args.path)
    except ValueError as exc:
        raise SystemExit(f"refusing to run: {exc}") from exc
    try:
        if args.variants:
            report, sheets = analyze_variants(video, meta, outdir,
                                              sheets=not args.no_sheets)
        else:
            report, sheets = analyze(video, meta, outdir, sheets=not args.no_sheets)
    except RuntimeError as exc:
        raise SystemExit(f"redetect failed: {exc}") from exc
    print(report, end="")
    reportdir = campad.ensure_private_dir(os.path.join(outdir, "redetect"))
    report_name = "variants_report.txt" if args.variants else "report.txt"
    report_path = os.path.join(reportdir, report_name)
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report)
    try:
        os.chmod(report_path, 0o600)
    except OSError:
        pass
    print(f"report saved: {report_path}")
    if sheets:
        print(f"contact sheets saved: {len(sheets)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
