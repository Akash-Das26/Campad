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
import os
import sys

import numpy as np

import calibrate
import campad
import cv2
import mediapipe as mp

THRESHOLDS = (0.6, 0.4, 0.3)
BASE_THRESHOLD = 0.6
LOWER_THRESHOLDS = tuple(t for t in THRESHOLDS if t < BASE_THRESHOLD)
SHEET_MAX = 12
VIDEO_NAME = "placement2.avi"
META_NAME = "frames.npz"


def make_landmarker(threshold):
    """Same options as calibrate/site, only detection confidence changes."""
    return calibrate.make_landmarker(min_hand_detection_confidence=float(threshold))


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


def main(argv=None):
    ap = argparse.ArgumentParser(description="offline redetect on a placement2 video")
    ap.add_argument("path", nargs="?",
                    help="placement2_<epoch> folder or its placement2.avi video")
    ap.add_argument("--no-sheets", action="store_true",
                    help="skip writing contact sheet images (counts only)")
    args = ap.parse_args(argv)
    if not args.path:
        ap.error("video path required (placement2_<epoch> folder or placement2.avi)")
    try:
        video, meta, outdir = resolve_paths(args.path)
    except ValueError as exc:
        raise SystemExit(f"refusing to run: {exc}") from exc
    try:
        report, sheets = analyze(video, meta, outdir, sheets=not args.no_sheets)
    except RuntimeError as exc:
        raise SystemExit(f"redetect failed: {exc}") from exc
    print(report, end="")
    reportdir = campad.ensure_private_dir(os.path.join(outdir, "redetect"))
    report_path = os.path.join(reportdir, "report.txt")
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
