#!/usr/bin/env python3
"""
campad - use your webcam as a touchpad (Wayland / Hyprland friendly).

    webcam -> MediaPipe hand landmarks -> finger logic
           -> virtual multitouch touchpad (uinput) -> libinput -> Hyprland

The virtual device looks like a *real* touchpad to libinput, so everything a
normal touchpad does (pointer acceleration, two-finger scroll, pinch, 3/4-finger
swipes, tap-to-click, your Hyprland `gesture` binds) works with no extra code.

Hand language (works with either hand):
    fist ................. fingers lifted (use it as a clutch to reposition)
    1 finger (index) ..... move pointer
    thumb+index pinch .... left click (hold + move = drag)
    2 fingers ............ scroll / pinch-zoom (spread or close the fingers)
    3 fingers ............ 3-finger swipe
    4 fingers ............ 4-finger swipe

Usage:
    python campad.py --dry-run --preview     # test tracking only, no uinput needed
    python campad.py --preview               # real thing, with debug window
    python campad.py                         # headless
"""
import argparse
import glob
import json
import math
import os
import signal
import sys
import time
import urllib.request
from collections import deque

# OpenCV's bundled Qt only ships the X11 plugin. Many Hyprland setups export
# QT_QPA_PLATFORM=wayland, which breaks cv2.imshow, so force xcb (via XWayland).
os.environ["QT_QPA_PLATFORM"] = "xcb"

import cv2  # noqa: E402
import mediapipe as mp  # noqa: E402
from mediapipe.tasks import python as mp_python  # noqa: E402
from mediapipe.tasks.python import vision  # noqa: E402

# =============================== configuration ===============================
MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
             "hand_landmarker/float16/1/hand_landmarker.task")
MODEL_PATH = os.path.expanduser("~/.cache/campad/hand_landmarker.task")

# ================================ data storage ================================
# Recordings live outside the repo. The directory is 0700 because the snapshots
# are camera frames (they can show your face and room). CAMPAD_DATA_DIR overrides
# the base directory.
DATA_DIR = os.path.abspath(os.environ.get("CAMPAD_DATA_DIR")
                           or os.path.expanduser("~/.local/share/campad"))
REC_DIR = os.path.join(DATA_DIR, "recordings")
SNAP_SUBDIR = "snapshots"
# Old recordings used /tmp; still look there in case some reappear.
LEGACY_GLOBS = ("/tmp/campad_dyn_*.npz", "/tmp/campad_calib_*.npz")


def ensure_private_dir(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def snapshots_dir(out_dir):
    """The snapshots/ folder inside a recording folder (created mode 700)."""
    return ensure_private_dir(os.path.join(out_dir, SNAP_SUBDIR))


def new_run_dir(prefix):
    """A fresh folder under REC_DIR named <prefix>_<epoch> (mode 700)."""
    base = os.path.join(REC_DIR, f"{prefix}_{int(time.time())}")
    path, k = base, 1
    while os.path.exists(path):
        path = f"{base}_{k}"
        k += 1
    return ensure_private_dir(path)


def recording_files():
    """Recording .npz files: data dir first, then the old /tmp fallback globs.

    Partial files (saved from an aborted run) are skipped.
    """
    files = (sorted(glob.glob(os.path.join(REC_DIR, "campad_dyn_*.npz")))
             + sorted(glob.glob(os.path.join(REC_DIR, "campad_calib_*.npz")))
             + sorted(glob.glob(os.path.join(REC_DIR, "set_*", "campad_dyn_*.npz")))
             + sorted(glob.glob(os.path.join(REC_DIR, "set_*", "campad_calib_*.npz")))
             + sorted(f for g in LEGACY_GLOBS for f in glob.glob(g)))
    return [f for f in files if not f.endswith("_partial.npz")]


def save_npz(path, partial=False, verify=True, **arrays):
    """Write an .npz atomically (temp file + rename), then verify it by loading it back.

    A partial save gets `_partial` before the extension, and `partial=True` is
    stored inside as well. Returns (ok, path_or_error). With verify=False the
    load-back check is skipped (the live logger checks only at exit).
    """
    import numpy as np
    path = os.path.abspath(path)
    if partial:
        stem, ext = os.path.splitext(path)
        path = f"{stem}_partial{ext}"
    tmp = path + ".tmp.npz"
    try:
        ensure_private_dir(os.path.dirname(path))
        np.savez_compressed(tmp, partial=np.bool_(partial), **arrays)
        if verify:
            with np.load(tmp, allow_pickle=False) as d:
                for k, v in arrays.items():
                    if k not in d.files:
                        raise ValueError(f"key {k!r} missing after save")
                    if d[k].shape != np.asarray(v).shape:
                        raise ValueError(f"{k!r}: shape {d[k].shape} != {np.asarray(v).shape}")
        os.replace(tmp, path)
    except Exception as exc:                      # noqa: BLE001 - reported to the user
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False, repr(exc)
    return True, path

CAM_W, CAM_H, CAM_FPS = 640, 480, 30

# Part of the camera image (x0, y0, x1, y1 as fractions) that maps onto the whole
# virtual touchpad. Smaller box = more sensitive, less arm movement.
ROI = (0.15, 0.15, 0.85, 0.85)

# Virtual touchpad. Its *physical* size matters: libinput scales pointer speed and
# gesture thresholds by it. Keep the aspect ratio equal to the ROI's (4:3 here).
PAD_W_MM, PAD_H_MM, PAD_RES = 100, 75, 20          # PAD_RES = units per mm
PAD_W, PAD_H = PAD_W_MM * PAD_RES, PAD_H_MM * PAD_RES
PAD_MARGIN = 0.10          # stay away from pad edges (libinput palm-rejection zones)
MAX_CONTACTS = 4
# Hand stickiness (pre-registered 2026-12-17 16:04 +0530). Default OFF.
# Keep the previously chosen hand while a hand is within HAND_STICKY_RADIUS ROI
# of its last centre; switch only after it has been absent for
# HAND_STICKY_ABSENT_FRAMES consecutive frames. Do not tune on data.
HAND_STICKY = False
HAND_STICKY_RADIUS = 0.25
HAND_STICKY_ABSENT_FRAMES = 10
SPREAD_GAIN = 3.0          # exaggerate finger spacing so libinput sees "real" touchpad spacing
ROI_SLACK = 0.02           # how far outside ROI a hand's centre may still be accepted

# Where the contact centroid comes from. libinput follows the centroid of the
# contacts, so if the flagged finger set flickers (3<->4 for one frame) the centroid
# itself moves even when the hand does not, which shows up as a swipe spike.
# ANCHOR_DECOUPLE centres the contacts on the palm (mean of MCPs 5/9/13/17) and only
# the *offsets* between the selected tips are spread by SPREAD_GAIN, so the centroid
# no longer depends on which fingers are flagged. Off = the old tip-centroid rule.
ANCHOR_DECOUPLE = False
# One contact has no spacing, so it is placed on a single point. "tip" = index
# fingertip (points where you point); "mcp" = index knuckle (landmark 5), which is
# steadier during a pinch but changes how pointing feels: the cursor leads the
# fingertip by the whole index finger.
ANCHOR_ONE = "tip"         # "tip" | "mcp"
# What the spread offsets are measured from. "mean" = centroid of the selected tips,
# so every contact moves when the flagged set changes. "index" = the index tip, so
# slot 0 sits exactly on the anchor and adding/removing a finger cannot move the
# pointer at all (the spacing between the other contacts still absorbs it).
SPREAD_REF = "mean"        # "mean" | "index"
# Filtered offsets no longer average to zero, so the group centroid drifts away from
# the palm anchor for a few frames every time a finger joins or leaves. Subtracting
# their mean puts the centroid back on the anchor; spacing is unaffected.
OFFSET_RENORM = False
# Rigid-body placement (off by default). Filter only the palm anchor and build the
# group from zero-mean offsets of the selected tips, so the group centroid equals
# the filtered anchor. "A" leaves the offsets unfiltered (spacing is then exactly
# SPREAD_GAIN x tip spacing). "B" smooths the offsets with ONE shared one-euro
# state that is reset for every contact when the finger count changes.
RIGID_BODY = "off"        # "off" | "A" | "B"
GUIDED_SECS = (5.0, 5.0)   # guided static check: transition (discarded), then recorded

# Finger detection
TIPS = (8, 12, 16, 20)     # index, middle, ring, pinky fingertips
PIPS = (6, 10, 14, 18)
DIPS = (7, 11, 15, 19)
MCPS = (5, 9, 13, 17)

# Fingers pointing at the camera (scroll, spread, any tilted pose) foreshorten the
# wrist->tip / wrist->pip ratio to ~1.0-1.17, so a single 1.18 cut rejects fingers
# that are demonstrably up. Worse, a curled finger folded across the palm *raises*
# that ratio (measured p95 2.53), so the ratio alone cannot separate the two.
# The bend angle at the PIP joint tolerates a lot more of it than the wrist ratio
# (measured idx/mid 7-18 deg while extended, ring/pinky 42-46 deg while curled,
# 162-172 deg when folded hard), but it is not projection-invariant: once the finger
# points at the lens the distal segment collapses to a few pixels and the angle
# degrades, measuring 40-78 deg for fingers that are demonstrably straight (guided
# pose check, hand tilted at the camera). World landmarks are the only sound fix; a
# 2D threshold cannot separate those frames from a curled finger.
# Per-finger Schmitt trigger, values from those two populations:
ANGLE_ON, ANGLE_OFF = 20.0, 35.0      # deg, 0 = straight
RATIO_FLOOR_ON, RATIO_FLOOR_OFF = 0.85, 0.75   # veto against a hard fist
IDX_MIN = 0.85             # index ratio needed to start a pinch. Measured on a real
                           # thumb-to-index tip pinch: p5/median = 0.89/0.91, while a
                           # fist sits at 0.74 - so 0.85 admits real pinches and still
                           # rejects the closed hand.
STABLE_FRAMES = 3          # frames a new finger count must persist before applying
TRACK_WHILE_UNDECIDED = False  # measure-only alternative to freezing the output:
                           # keep the current count and keep following the fingertips
                           # (missing ones stay where they were) during the debounce
MIN_CONTACT_S = 0.25       # a contact may not lift sooner than this after touching
                           # down, so a < 180 ms tap cannot exist by construction
LOST_FRAMES = 8            # frames without a hand before lifting all fingers
                           # (~250ms at 30fps; MediaPipe drops isolated frames, and a
                           # 4-frame lift used to cancel clicks/drags on a single miss)

# Pinch-to-click (thumb tip to index tip distance / palm length)
# Measured: pinch pose 0.14 / 0.17 / 0.20 (p5/med/p95); no other pose went below 0.48.
# 0.24 leaves margin on both sides, and the 0.11 gap to PINCH_OFF gives hysteresis so a
# click does not chatter at the boundary. (A fist can briefly drop to 0.08 while the thumb
# rolls over the index, which is why 0.28 produced false clicks and 0.24 does not.)
PINCH_ON, PINCH_OFF = 0.24, 0.35
PINCH_HOLD_S = 0.12        # freeze the pointer briefly when pinch toggles (hand drifts)
PINCH_QUIET_S = 0.30       # a pinch may only START after this long at <= 1 contact
                           # (a 4-finger swipe records 1 false press without it)
# PINCH_ARMED_S: candidate rule for session C, default 0 = off. When > 0, a
# pinch may start while the engine active contact count is 0 only if the
# index finger flag (flags[0]) was ON at some frame in the previous
# PINCH_ARMED_S seconds. A pinch start while count > 0 is unchanged.
PINCH_ARMED_S = 0.0
# PINCH_MIN_HOLD_S: candidate rule, default 0 = off. When > 0, the click is
# emitted (BTN_LEFT down) only after the pinch has been true for at least
# PINCH_MIN_HOLD_S seconds. A pinch released earlier produces no click.
PINCH_MIN_HOLD_S = 0.0
# CLICK_FOLLOWS_PINCH: candidate rule, default False. When True, a tracked hand
# with pinch False gives click = False at once, even if contacts are held
# (held last output). The hand-loss hold (lm is None) is unchanged.
CLICK_FOLLOWS_PINCH = False
# PINCH_CLICK: camera pinch click. Default True. When False (--no-click), click
# is always False; the pinch state is still computed and logged, and contacts,
# counts, scroll and pointer behaviour are identical to the default.
PINCH_CLICK = True
# Foreshortening gate for the pinch. Measured as 2D palm length (wrist 0 -> index MCP
# 9) / palm width (index MCP 5 -> pinky MCP 17): on the guided session it reads
# 0.77-0.90 for fingers pointing at the lens and >= 1.42 for every real pinch frame.
# When FORESHORTEN_GATE is True a pinch may not START while the ratio is below
# FORESHORTEN_MIN.
FORESHORTEN_GATE = False
FORESHORTEN_MIN = 1.0

# ---- candidate fixes (all default OFF; tested offline, not enabled) ----
# Touch-down gate: no touch-down from n=0, and no pinch start, while the hand is
# edge-on (2D palm length / width below the minimum). It also blocks fingers
# pointing at the lens, which are unsupported anyway.
TOUCHDOWN_GATE = False
TOUCHDOWN_RATIO_MIN = 1.0
# Pinch release persistence: release only after this many release frames in a row.
# PINCH_OTHERS_MIN is how many other fingers ON count as a release while pinched.
PINCH_RELEASE_FRAMES = 1       # 1 = release at once (current rule)
PINCH_OTHERS_MIN = 1
# Swipe count latch: while n >= 3 is active and the hand is moving, a +-1 count
# change must persist SWIPE_LATCH_FRAMES frames before it is applied.
SWIPE_LATCH = False
SWIPE_LATCH_FRAMES = 8
SWIPE_MOVE_SPEED = 0.10        # ROI units/s above which the hand counts as moving
# Index-only hand patterns: the hand language uses I, IM, IMR, IMRP and the pinch.
# INDEX_REQUIRED_TOUCHDOWN: no touch-down from 0 contacts unless the index flag is ON
# (or the pinch latch is on). On by default: the two fist stretches touched down with
# ring + pinky flags only (0011, 0001) and the index flag OFF.
INDEX_REQUIRED_TOUCHDOWN = True
# PREFIX_ONLY: outside a pinch, a count > 0 is only accepted when the ON flags are a
# contiguous prefix from the index (1000, 1100, 1110, 1111). Other patterns hold the
# previous output (no count change, no touch-down).
PREFIX_ONLY = False
# TOUCHDOWN_SETTLE: a touch-down from 0 contacts also needs the hand centre to stay
# slower than TOUCHDOWN_SETTLE_SPEED (ROI units/s) for TOUCHDOWN_SETTLE_S seconds.
TOUCHDOWN_SETTLE = False
TOUCHDOWN_SETTLE_SPEED = 0.20
TOUCHDOWN_SETTLE_S = 0.15
# SETTLE_MIN_CONTACTS: the settle gate applies only to touch-downs with at least
# this many contacts. 1 = all touch-downs (default). 3 = only 3/4-finger swipes,
# so pointer (1) and 2-finger scroll touch-downs are not delayed.
SETTLE_MIN_CONTACTS = 1

# One-euro filter (smooths jitter at rest, stays responsive when moving fast)
ONE_EURO = dict(min_cutoff=1.2, beta=6.0)
# Optional slower filter for the spread offsets when ANCHOR_DECOUPLE is on: the group
# position may move fast, the rigid arrangement of the fingers should not. None keeps
# ONE_EURO for both.
OFFSET_FILTER = None       # e.g. dict(min_cutoff=1.0, beta=0.0)

HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9),
    (9, 10), (10, 11), (11, 12), (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (17, 18), (18, 19), (19, 20), (0, 17),
]


# ================================= helpers ===================================
def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def clamp(x, lo=0.0, hi=1.0):
    return lo if x < lo else hi if x > hi else x


def to_uv(p):
    """Camera-normalised point -> ROI-normalised (0..1 inside the ROI)."""
    return ((p[0] - ROI[0]) / (ROI[2] - ROI[0]), (p[1] - ROI[1]) / (ROI[3] - ROI[1]))


def pad_limits():
    """Inner rectangle of the pad, in pad units, away from libinput's palm zones."""
    m = PAD_MARGIN
    return (m * (PAD_W - 1), (1 - m) * (PAD_W - 1),
            m * (PAD_H - 1), (1 - m) * (PAD_H - 1))


def to_pad(u, v):
    """ROI-normalised -> virtual touchpad units (with edge margin), unclipped.

    Clipping is done once per frame by rigid_clamp(), never per contact: pulling one
    contact back on its own changes the spacing inside the group, and libinput reads
    the distance between touches 0 and 1 as the pinch scale.
    """
    m = PAD_MARGIN
    return ((m + u * (1 - 2 * m)) * (PAD_W - 1),
            (m + v * (1 - 2 * m)) * (PAD_H - 1))


def rigid_clamp(pts):
    """Move the whole group so its outermost contact stays inside the pad margin.

    Spacing inside the group is preserved; the group itself stops at the edge, the
    way a hand running off a real touchpad does. A group wider than the pad is
    centred instead (nothing better can be done with it).
    """
    if not pts:
        return pts
    lo_x, hi_x, lo_y, hi_y = pad_limits()
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    dx = dy = 0.0
    if max(xs) - min(xs) > hi_x - lo_x:
        dx = 0.5 * (lo_x + hi_x - min(xs) - max(xs))
    elif min(xs) < lo_x:
        dx = lo_x - min(xs)
    elif max(xs) > hi_x:
        dx = hi_x - max(xs)
    if max(ys) - min(ys) > hi_y - lo_y:
        dy = 0.5 * (lo_y + hi_y - min(ys) - max(ys))
    elif min(ys) < lo_y:
        dy = lo_y - min(ys)
    elif max(ys) > hi_y:
        dy = hi_y - max(ys)
    return [(x + dx, y + dy) for x, y in pts]


def bend(a, b, c):
    """Angle in degrees at b between a->b and b->c (0 = straight finger)."""
    v1 = (b[0] - a[0], b[1] - a[1])
    v2 = (c[0] - b[0], c[1] - b[1])
    n1, n2 = math.hypot(*v1), math.hypot(*v2)
    if n1 < 1e-6 or n2 < 1e-6:
        return 180.0
    return math.degrees(math.acos(clamp(
        (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2), -1.0, 1.0)))


def in_roi(lm):
    """True when the hand's centre lies inside ROI (plus a little slack)."""
    cu = sum(p[0] for p in lm) / len(lm)
    cv = sum(p[1] for p in lm) / len(lm)
    return (ROI[0] - ROI_SLACK <= cu <= ROI[2] + ROI_SLACK
            and ROI[1] - ROI_SLACK <= cv <= ROI[3] + ROI_SLACK)


def hand_centres_uv(result, roi=ROI):
    """ROI-normalised centres of the detected hands: [u0, v0, u1, v1].

    Order matches result.hand_landmarks (the same index as hand_i). Missing
    hands are NaN. The centre is the mean of the 21 landmarks.
    """
    out = [float("nan")] * 4
    try:
        hands = list(result.hand_landmarks)[:2]
    except (AttributeError, TypeError):
        hands = []
    for i, landmarks in enumerate(hands):
        try:
            xs = [float(p.x) for p in landmarks]
            ys = [float(p.y) for p in landmarks]
        except (AttributeError, TypeError, ValueError):
            continue
        if not xs:
            continue
        cu = sum(xs) / len(xs)
        cv = sum(ys) / len(ys)
        out[2 * i] = (cu - roi[0]) / (roi[2] - roi[0])
        out[2 * i + 1] = (cv - roi[1]) / (roi[3] - roi[1])
    return out


def pick_hand(result):
    """(best hand inside the ROI as [(x, y)] or None, its index in the result).

    MediaPipe will happily label a foot, knee or phone as a hand and returns the
    single highest-scoring one, so with num_hands=1 a hand held up in view can lose
    to a foot at the bottom of the frame. Ask for two hands and keep the one that is
    actually in the working area.
    """
    best, best_i, best_score = None, None, -1.0
    for i, landmarks in enumerate(result.hand_landmarks):
        lm = [(p.x, p.y) for p in landmarks]
        if not in_roi(lm):
            continue
        score = 1.0
        try:
            score = result.handedness[i][0].score
        except (IndexError, AttributeError, TypeError):
            pass
        if score > best_score:
            best, best_i, best_score = lm, i, score
    return best, best_i


def best_raw_hand(result):
    """(best detected hand as [(x, y)], index) by score, without the ROI check.

    This is the candidate hand before pick_hand() applies the ROI. It is only used
    for logging, so rejected frames keep the landmarks needed to replay them.
    """
    best, best_i, best_score = None, None, -1.0
    try:
        hands = list(result.hand_landmarks)
    except (AttributeError, TypeError):
        return None, None
    handed = getattr(result, "handedness", None)
    for i, landmarks in enumerate(hands):
        try:
            lm = [(float(p.x), float(p.y)) for p in landmarks]
        except (AttributeError, TypeError, ValueError):
            continue
        if not lm:
            continue
        score = 1.0
        try:
            score = float(handed[i][0].score)
        except (IndexError, AttributeError, TypeError, ValueError):
            pass
        if score > best_score:
            best, best_i, best_score = lm, i, score
    return best, best_i


class StickyHandPicker:
    """Keep the previously chosen hand until it is absent for N frames."""

    def __init__(self, radius=HAND_STICKY_RADIUS,
                 absent_frames=HAND_STICKY_ABSENT_FRAMES):
        self.radius = float(radius)
        self.absent_frames = int(absent_frames)
        self.last_centre = None
        self.absent = 0

    def pick(self, result):
        """Return (landmarks, index) like pick_hand(), with the sticky rule."""
        hands = []
        try:
            landmarks_list = list(result.hand_landmarks)
        except (AttributeError, TypeError):
            landmarks_list = []
        for i, landmarks in enumerate(landmarks_list):
            try:
                lm = [(float(p.x), float(p.y)) for p in landmarks]
            except (AttributeError, TypeError, ValueError):
                continue
            if not lm:
                continue
            cu = sum(p[0] for p in lm) / len(lm)
            cv = sum(p[1] for p in lm) / len(lm)
            u = (cu - ROI[0]) / (ROI[2] - ROI[0])
            v = (cv - ROI[1]) / (ROI[3] - ROI[1])
            hands.append((i, lm, u, v))
        if self.last_centre is not None:
            best = None
            for i, lm, u, v in hands:
                d = math.hypot(u - self.last_centre[0], v - self.last_centre[1])
                if d <= self.radius and (best is None or d < best[0]):
                    best = (d, i, lm, u, v)
            if best is not None:
                self.absent = 0
                self.last_centre = (best[3], best[4])
                return best[2], best[1]
            self.absent += 1
            if self.absent < self.absent_frames:
                return None, None
        lm, hi = pick_hand(result)
        if lm is not None and hi is not None:
            cu = sum(p[0] for p in lm) / len(lm)
            cv = sum(p[1] for p in lm) / len(lm)
            self.last_centre = ((cu - ROI[0]) / (ROI[2] - ROI[0]),
                                (cv - ROI[1]) / (ROI[3] - ROI[1]))
            self.absent = 0
        else:
            self.last_centre = None
            self.absent = 0
        return lm, hi


def replay_sticky_hand(hand_centres, default_hand_i,
                       radius=HAND_STICKY_RADIUS,
                       absent_frames=HAND_STICKY_ABSENT_FRAMES):
    """Replay the sticky rule from logged hand_centres and the default hand_i.

    hand_centres: (N, 4) array [u0, v0, u1, v1], NaN for a missing hand.
    default_hand_i: (N,) array of the default rule's choice (-1 if none).
    Returns a list of chosen hand indices (-1 if none).
    """
    n = len(hand_centres)
    out = []
    last_centre = None
    absent = 0
    for k in range(n):
        row = hand_centres[k]
        hands = []
        for i in range(2):
            u, v = float(row[2 * i]), float(row[2 * i + 1])
            if not (math.isnan(u) or math.isnan(v)):
                hands.append((i, u, v))
        chosen = -1
        if last_centre is not None:
            best = None
            for i, u, v in hands:
                d = math.hypot(u - last_centre[0], v - last_centre[1])
                if d <= radius and (best is None or d < best[0]):
                    best = (d, i, u, v)
            if best is not None:
                chosen = best[1]
                last_centre = (best[2], best[3])
                absent = 0
            else:
                absent += 1
                if absent < absent_frames:
                    chosen = -1
                else:
                    chosen = int(default_hand_i[k]) if default_hand_i is not None else -1
                    if chosen >= 0:
                        u, v = float(row[2 * chosen]), float(row[2 * chosen + 1])
                        if not (math.isnan(u) or math.isnan(v)):
                            last_centre = (u, v)
                            absent = 0
                        else:
                            last_centre = None
                            absent = 0
                    else:
                        last_centre = None
                        absent = 0
        else:
            chosen = int(default_hand_i[k]) if default_hand_i is not None else -1
            if chosen >= 0:
                u, v = float(row[2 * chosen]), float(row[2 * chosen + 1])
                if not (math.isnan(u) or math.isnan(v)):
                    last_centre = (u, v)
                    absent = 0
                else:
                    last_centre = None
                    absent = 0
            else:
                last_centre = None
                absent = 0
        out.append(chosen)
    return out


class OneEuro:
    def __init__(self, min_cutoff=1.0, beta=0.0, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.reset()

    def reset(self):
        self.x = self.dx = self.t = None

    @staticmethod
    def _alpha(dt, cutoff):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x, t):
        if self.t is None:
            self.x, self.dx, self.t = x, 0.0, t
            return x
        dt = max(t - self.t, 1e-3)
        self.dx += self._alpha(dt, self.d_cutoff) * ((x - self.x) / dt - self.dx)
        a = self._alpha(dt, self.min_cutoff + self.beta * abs(self.dx))
        self.x += a * (x - self.x)
        self.t = t
        return self.x


class VecOneEuro:
    """One one-euro state shared by a list of 2D offsets (one alpha for all).

    The speed that sets the cutoff is the mean speed of every offset, so all
    contacts are smoothed with the same alpha and there is only one state to reset.
    """

    def __init__(self, min_cutoff=1.0, beta=0.0, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.reset()

    def reset(self):
        self.x = self.dx = self.t = None

    def __call__(self, pts, t):
        if self.t is None or self.x is None or len(self.x) != len(pts):
            self.x = [(p[0], p[1]) for p in pts]
            self.dx, self.t = 0.0, t
            return list(self.x)
        dt = max(t - self.t, 1e-3)
        speed = sum(math.hypot((p[0] - q[0]) / dt, (p[1] - q[1]) / dt)
                    for p, q in zip(pts, self.x)) / len(pts)
        self.dx += OneEuro._alpha(dt, self.d_cutoff) * (speed - self.dx)
        a = OneEuro._alpha(dt, self.min_cutoff + self.beta * abs(self.dx))
        self.x = [(q[0] + a * (p[0] - q[0]), q[1] + a * (p[1] - q[1]))
                  for p, q in zip(pts, self.x)]
        self.t = t
        return list(self.x)


# ============================ virtual touchpad ===============================
class VirtualTouchpad:
    """A uinput device that libinput classifies as a multitouch touchpad."""
    TOOL_BTNS = ("BTN_TOOL_FINGER", "BTN_TOOL_DOUBLETAP", "BTN_TOOL_TRIPLETAP",
                 "BTN_TOOL_QUADTAP", "BTN_TOOL_QUINTTAP")
    SLOTS = 5

    def __init__(self):
        from evdev import AbsInfo, UInput, ecodes as e
        self.e = e
        self.tool_codes = [getattr(e, n) for n in self.TOOL_BTNS]
        caps = {
            e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_TOUCH] + self.tool_codes,
            e.EV_ABS: [
                (e.ABS_X, AbsInfo(0, 0, PAD_W, 0, 0, PAD_RES)),
                (e.ABS_Y, AbsInfo(0, 0, PAD_H, 0, 0, PAD_RES)),
                (e.ABS_MT_SLOT, AbsInfo(0, 0, self.SLOTS - 1, 0, 0, 0)),
                (e.ABS_MT_TRACKING_ID, AbsInfo(0, 0, 65535, 0, 0, 0)),
                (e.ABS_MT_POSITION_X, AbsInfo(0, 0, PAD_W, 0, 0, PAD_RES)),
                (e.ABS_MT_POSITION_Y, AbsInfo(0, 0, PAD_H, 0, 0, PAD_RES)),
            ],
        }
        self.ui = UInput(caps, name="CamPad Virtual Touchpad", vendor=0x1209,
                         product=0xCA11, version=1,
                         input_props=[e.INPUT_PROP_POINTER])
        self.ids = [-1] * self.SLOTS
        self.next_id = 0
        self.left = 0

    def update(self, contacts, click=False):
        e, w = self.e, self.ui.write
        n = len(contacts)
        for slot in range(self.SLOTS):
            if slot < n:
                if self.ids[slot] < 0:
                    self.ids[slot] = self.next_id
                    self.next_id = (self.next_id + 1) % 65535
                x, y = int(contacts[slot][0]), int(contacts[slot][1])
                w(e.EV_ABS, e.ABS_MT_SLOT, slot)
                w(e.EV_ABS, e.ABS_MT_TRACKING_ID, self.ids[slot])
                w(e.EV_ABS, e.ABS_MT_POSITION_X, x)
                w(e.EV_ABS, e.ABS_MT_POSITION_Y, y)
            elif self.ids[slot] >= 0:
                w(e.EV_ABS, e.ABS_MT_SLOT, slot)
                w(e.EV_ABS, e.ABS_MT_TRACKING_ID, -1)
                self.ids[slot] = -1
        if n:
            w(e.EV_ABS, e.ABS_X, int(contacts[0][0]))
            w(e.EV_ABS, e.ABS_Y, int(contacts[0][1]))
        w(e.EV_KEY, e.BTN_TOUCH, 1 if n else 0)
        for i, code in enumerate(self.tool_codes):
            w(e.EV_KEY, code, 1 if n == i + 1 else 0)
        want_left = 1 if click else 0
        if want_left != self.left:
            w(e.EV_KEY, e.BTN_LEFT, want_left)
            self.left = want_left
        self.ui.syn()

    def close(self):
        try:
            self.update([], False)
        finally:
            self.ui.close()


class DryPad:
    """Same interface, does nothing (for testing tracking without uinput)."""
    def update(self, contacts, click=False):
        pass

    def close(self):
        pass


# ============================== gesture engine ===============================
class GestureEngine:
    """Turns hand landmarks into touchpad contacts (+ a click flag)."""

    def __init__(self, aspect):
        self.aspect = aspect                      # frame width / height
        self.filt = [(OneEuro(**ONE_EURO), OneEuro(**ONE_EURO)) for _ in range(MAX_CONTACTS)]
        self.active = 0                           # contacts currently "on the pad"
        self.cand, self.cand_frames = 0, 0        # debounce state for finger count
        self.lost = 0
        self.pinched, self.pinch_frames = False, 0
        self.hold_until, self.hold_pos = 0.0, None
        self.hist = deque()                       # (t, pad_pos) of contact 0
        self.last_out = ([], False)
        self.finger_on = [False] * 4              # per-finger Schmitt state
        self.dbg = None                           # (ratios, flags, pinch) of last frame
        self.count_hist = deque()                 # (t, contacts) for the pinch guard
        self.last_add_t = -1e9                    # when a contact last touched down
        self.slot_uv = []                         # ROI-normalised position per slot
        self.angles = [0.0] * 4                   # last PIP bend angles, for the HUD
        self.palm_ratio = 0.0                     # 2D palm length / palm width
        self.anchor_filt = (OneEuro(**ONE_EURO), OneEuro(**ONE_EURO))
        off = OFFSET_FILTER or ONE_EURO
        self.off_filt = [(OneEuro(**off), OneEuro(**off)) for _ in range(MAX_CONTACTS)]
        self.off_shared = VecOneEuro(**ONE_EURO)   # RIGID_BODY "B"
        self.pinch_rel_frames = 0                 # release-persistence counter
        self.hand_speed = 0.0                     # ROI units / s
        self._hand_prev = None                    # (t, u, v) of the hand centre
        self.cur_flags = [False] * 4              # ON flags of the last analysed frame
        self.slow_since = None                    # t when the hand became slow (settle)
        self.index_on_hist = deque()              # frame times with flags[0] ON (PINCH_ARMED_S)
        self.pinch_since = None                   # t when the pinch went True (PINCH_MIN_HOLD_S)

    # -- hand analysis -------------------------------------------------------
    def _analyse(self, lm):
        pts = [(x * self.aspect, y) for x, y in lm]       # aspect-correct space
        wrist = pts[0]
        ratios = [dist(wrist, pts[t]) / max(dist(wrist, pts[p]), 1e-6)
                  for t, p in zip(TIPS, PIPS)]
        angles = [bend(pts[m], pts[p], pts[d])
                  for m, p, d in zip(MCPS, PIPS, DIPS)]
        self.angles = angles
        flags = [self._finger(j, ratios[j], angles[j]) for j in range(4)]
        palm = max(dist(wrist, pts[9]), 1e-6)
        pinch = dist(pts[4], pts[8]) / palm
        self.palm_ratio = palm / max(dist(pts[5], pts[17]), 1e-6)
        return ratios, flags, pinch

    def _finger(self, j, ratio, angle):
        """Per-finger Schmitt trigger: straight enough AND not a hard fist."""
        if self.finger_on[j]:
            on = angle <= ANGLE_OFF and ratio >= RATIO_FLOOR_OFF
        else:
            on = angle < ANGLE_ON and ratio >= RATIO_FLOOR_ON
        self.finger_on[j] = on
        return on

    def _set_pinch(self, state, t):
        if state == self.pinched:
            return
        self.pinched = state
        self.pinch_since = t if state else None
        # Fingers drift while the thumb closes/opens: rewind to where the pointer was
        # just before, and hold it there for a moment.
        old = [p for ts, p in self.hist if ts <= t - PINCH_HOLD_S]
        self.hold_pos = old[-1] if old else (self.hist[-1][1] if self.hist else None)
        self.hold_until = t + PINCH_HOLD_S

    def _quiet(self, t):
        """True when the pad has been at <= 1 contact for PINCH_QUIET_S."""
        return all(n <= 1 for ts, n in self.count_hist if ts >= t - PINCH_QUIET_S)

    def _foreshort_ok(self):
        """False when the pinch gate is on and the hand is too foreshortened."""
        return (not FORESHORTEN_GATE) or self.palm_ratio >= FORESHORTEN_MIN

    def _settled(self, t):
        """True when the settle gate is off or the hand has been slow long enough."""
        return ((not TOUCHDOWN_SETTLE) or (self.slow_since is not None
                                           and t - self.slow_since >= TOUCHDOWN_SETTLE_S))

    def _hand_motion(self, lm, t):
        """Hand-centre speed (ROI units/s) from the mean of all landmarks."""
        us = [(p[0] - ROI[0]) / (ROI[2] - ROI[0]) for p in lm]
        vs = [(p[1] - ROI[1]) / (ROI[3] - ROI[1]) for p in lm]
        u, v = sum(us) / len(us), sum(vs) / len(vs)
        self.hand_speed = 0.0
        if self._hand_prev is not None:
            t0, u0, v0 = self._hand_prev
            dt = t - t0
            if dt > 1e-3:
                self.hand_speed = math.hypot(u - u0, v - v0) / dt
        self._hand_prev = (t, u, v)

    def _update_pinch(self, ratios, flags, pinch, t):
        others = sum(flags[1:])
        if self.pinched:
            rel = (pinch > PINCH_OFF) or (others >= PINCH_OTHERS_MIN)
            if PINCH_RELEASE_FRAMES <= 1:
                if rel:
                    self._set_pinch(False, t)
                self.pinch_rel_frames = 0
            else:
                self.pinch_rel_frames = self.pinch_rel_frames + 1 if rel else 0
                if self.pinch_rel_frames >= PINCH_RELEASE_FRAMES:
                    self._set_pinch(False, t)
                    self.pinch_rel_frames = 0
            self.pinch_frames = 0
        else:
            self.pinch_rel_frames = 0
            ok = (others == 0 and sum(flags) < 2 and ratios[0] > IDX_MIN
                  and pinch < PINCH_ON and self._quiet(t) and self._foreshort_ok())
            if ok and PINCH_ARMED_S > 0 and self.active == 0:
                ok = any(ts >= t - PINCH_ARMED_S for ts in self.index_on_hist)
            if ok and TOUCHDOWN_GATE and self.palm_ratio < TOUCHDOWN_RATIO_MIN:
                ok = False
            self.pinch_frames = self.pinch_frames + 1 if ok else 0
            if self.pinch_frames >= 2:
                self._set_pinch(True, t)

    def _held(self, info, tracked):
        """Held last output; CLICK_FOLLOWS_PINCH needs a pinch for click."""
        contacts, click = self.last_out
        if (not PINCH_CLICK) and click:
            click = False
            self.last_out = (contacts, False)
        elif CLICK_FOLLOWS_PINCH and tracked and not self.pinched and click:
            click = False
            self.last_out = (contacts, False)
        return contacts, click, info

    # -- main entry ----------------------------------------------------------
    def update(self, lm, t):
        """lm: 21 (x, y) camera-normalised landmarks (already mirrored) or None.
        Returns (contacts_in_pad_units, click, info)."""
        info = {"fingers": [], "pinch": 0.0, "flags": [], "angles": []}

        if lm is None:
            self.lost += 1
            self._hand_prev = None
            self.slow_since = None
            if self.lost < LOST_FRAMES and self.active:
                self._remember(t, self.last_out[0])
                return (*self.last_out, info)             # brief dropout: keep holding
            self._set_pinch(False, t)
            if self.active and t - self.last_add_t < MIN_CONTACT_S:
                self._remember(t, self.last_out[0])
                return (*self.last_out, info)             # too young to lift: hold it
            self._apply_count(0, t)
            self.cand, self.cand_frames = 0, STABLE_FRAMES
            self.hist.clear()
            self.last_out = ([], False)
            self._remember(t, [])
            return ([], False, info)

        self.lost = 0
        ratios, flags, pinch = self._analyse(lm)
        self._hand_motion(lm, t)
        if self.hand_speed < TOUCHDOWN_SETTLE_SPEED:
            if self.slow_since is None:
                self.slow_since = t
        else:
            self.slow_since = None
        self.dbg = (ratios, flags, pinch)
        self.cur_flags = list(flags)
        if flags[0]:
            self.index_on_hist.append(t)
        while (self.index_on_hist
               and self.index_on_hist[0] < t - max(PINCH_ARMED_S, 1.0)):
            self.index_on_hist.popleft()
        self._update_pinch(ratios, flags, pinch, t)
        fingers = [0] if self.pinched else [i for i, f in enumerate(flags) if f]
        tips_uv = [to_uv(lm[TIPS[i]]) for i in fingers]
        info["fingers"], info["pinch"] = fingers, pinch
        info["flags"], info["angles"] = flags, self.angles
        want = len(fingers)
        if PREFIX_ONLY and not self.pinched and want > 0:
            # outside a pinch, only a prefix from the index is a valid pose
            if not (all(flags[:want]) and not any(flags[want:])):
                self._remember(t, self.last_out[0])
                return self._held(info, True)             # non-prefix: hold output
        # debounce the finger count
        if want == self.cand:
            self.cand_frames += 1
        else:
            self.cand, self.cand_frames = want, 1
        need = STABLE_FRAMES
        if (SWIPE_LATCH and self.active >= 3 and abs(want - self.active) == 1
                and self.hand_speed >= SWIPE_MOVE_SPEED):
            need = max(STABLE_FRAMES, SWIPE_LATCH_FRAMES)
        if self.cand != self.active:
            if self.cand_frames < need:
                if not TRACK_WHILE_UNDECIDED or not self.active:
                    return self._held(info, True)         # undecided: hold last output
            elif self.cand < self.active and t - self.last_add_t < MIN_CONTACT_S:
                return self._held(info, True)             # too young to lift: hold it
            elif (TOUCHDOWN_GATE and self.active == 0 and self.cand > 0
                  and self.palm_ratio < TOUCHDOWN_RATIO_MIN):
                return self._held(info, True)             # edge-on: no touch-down
            elif (INDEX_REQUIRED_TOUCHDOWN and self.active == 0 and self.cand > 0
                  and not self.pinched and not self.cur_flags[0]):
                return self._held(info, True)             # no index: no touch-down
            elif (TOUCHDOWN_SETTLE and self.active == 0 and self.cand > 0
                  and self.cand >= SETTLE_MIN_CONTACTS and not self._settled(t)):
                return self._held(info, True)             # hand still moving: wait
            else:
                self._apply_count(self.cand, t)

        n = self.active
        contacts = []
        if n:
            uvs = list(tips_uv[:n])
            while len(uvs) < n:              # undecided: keep the slots we had
                uvs.append(self.slot_uv[len(uvs)] if len(uvs) < len(self.slot_uv)
                           else uvs[-1])
            contacts = self._place(uvs, lm, t)
            self.slot_uv = uvs
            if n == 1:
                self.hist.append((t, contacts[0]))
                while self.hist and self.hist[0][0] < t - 0.6:
                    self.hist.popleft()
                if t < self.hold_until and self.hold_pos is not None:
                    contacts[0] = self.hold_pos
        else:
            self.hist.clear()

        click = (PINCH_CLICK and self.pinched and n == 1
                 and (PINCH_MIN_HOLD_S <= 0
                      or (self.pinch_since is not None
                          and t - self.pinch_since >= PINCH_MIN_HOLD_S)))
        self.last_out = (contacts, click)
        self._remember(t, contacts)
        return contacts, click, info

    def _place(self, uvs, lm, t):
        """ROI-normalised contact positions -> pad units, in the current anchor mode."""
        n = len(uvs)
        if RIGID_BODY in ("A", "B"):
            mp = [to_uv(lm[m]) for m in MCPS]
            au = self.anchor_filt[0](sum(u for u, _ in mp) / 4.0, t)
            av = self.anchor_filt[1](sum(v for _, v in mp) / 4.0, t)
            if n == 1:
                return rigid_clamp([to_pad(au, av)])
            cu = sum(u for u, _ in uvs) / n
            cv = sum(v for _, v in uvs) / n
            offs = [(SPREAD_GAIN * (u - cu), SPREAD_GAIN * (v - cv)) for u, v in uvs]
            if RIGID_BODY == "B":
                offs = self.off_shared(offs, t)
            mu = sum(o[0] for o in offs) / n
            mv = sum(o[1] for o in offs) / n
            return rigid_clamp([to_pad(au + a - mu, av + b - mv) for a, b in offs])
        if not ANCHOR_DECOUPLE:
            cu = sum(u for u, _ in uvs) / n
            cv = sum(v for _, v in uvs) / n
            return rigid_clamp([to_pad(self.filt[i][0](cu + SPREAD_GAIN * (u - cu), t),
                                       self.filt[i][1](cv + SPREAD_GAIN * (v - cv), t))
                                for i, (u, v) in enumerate(uvs)])
        if n == 1 and ANCHOR_ONE == "tip":
            u, v = uvs[0]
            return rigid_clamp([to_pad(self.filt[0][0](u, t), self.filt[0][1](v, t))])
        # palm anchor: the mean of all four MCPs, so the flagged set cannot move it
        mp = [to_uv(lm[m]) for m in MCPS]
        au = self.anchor_filt[0](sum(u for u, _ in mp) / 4.0, t)
        av = self.anchor_filt[1](sum(v for _, v in mp) / 4.0, t)
        if n == 1:
            return rigid_clamp([to_pad(au, av)])
        if SPREAD_REF == "index":
            cu, cv = uvs[0]
        else:
            cu = sum(u for u, _ in uvs) / n
            cv = sum(v for _, v in uvs) / n
        offs = [(self.off_filt[i][0](SPREAD_GAIN * (u - cu), t),
                 self.off_filt[i][1](SPREAD_GAIN * (v - cv), t))
                for i, (u, v) in enumerate(uvs)]
        if OFFSET_RENORM:
            mu = sum(o[0] for o in offs) / n
            mv = sum(o[1] for o in offs) / n
            offs = [(a - mu, b - mv) for a, b in offs]
        return rigid_clamp([to_pad(au + a, av + b) for a, b in offs])

    def _remember(self, t, contacts):
        self.count_hist.append((t, len(contacts)))
        while self.count_hist and self.count_hist[0][0] < t - 1.0:
            self.count_hist.popleft()

    def _apply_count(self, new, t):
        for slot in range(self.active, new):              # newly touching slots
            self.filt[slot][0].reset()
            self.filt[slot][1].reset()
            self.off_filt[slot][0].reset()
            self.off_filt[slot][1].reset()
        if new > self.active:
            self.last_add_t = t
        if RIGID_BODY == "B" and new != self.active:
            self.off_shared.reset()             # one state for all contacts
        self.active = new


# ============================== live logging =================================
class LiveLogger:
    """Per-frame log of a live session (no images).

    Frames go into preallocated numpy buffers. Periodic flushes run on a
    background thread without the load-back check, so the camera loop does not
    wait for the write. The load-back check and the atomic temp+rename happen
    on every save; the final save at exit runs synchronously with the check
    (same partial-file rules as the recorders).
    """

    def __init__(self, path, flush_s=10.0, clock=time.monotonic, background=True,
                 detect_conf=0.6, presence_conf=0.5, tracking_conf=0.5, note=""):
        import threading
        import numpy as np
        self._np = np
        self._threading = threading
        self.path = path
        self.detect_conf = float(detect_conf)
        self.presence_conf = float(presence_conf)
        self.tracking_conf = float(tracking_conf)
        self.note = str(note or "")
        self.flush_s = flush_s
        self.clock = clock
        self.background = background
        self.started = float(time.time())
        self.t_start = None
        self.last_flush = None
        self.last_result = None
        self.n = 0
        self.cap = 0
        self.bufs = {}
        self._grow(256)
        self._lock = threading.Lock()
        self._worker = None
        self.flush_ms = []                       # (frames, ms) of background flushes

    _SHAPES = {"ts": (), "lm": (21, 2), "lmw": (21, 3), "det": (), "flags": (4,),
               "angles": (4,), "pinch": (), "palm": (), "count": (), "click": (),
               "contacts": (MAX_CONTACTS, 2), "n_hands": (), "hand_i": (),
               "hand_label": (), "hand_score": (), "hand_centres": (4,),
               "raw_lm": (21, 2), "raw_accepted": ()}
    _DTYPES = {"ts": "float64", "lm": "float32", "lmw": "float32", "det": "bool",
               "flags": "bool", "angles": "float32", "pinch": "float32",
               "palm": "float32", "count": "int16", "click": "bool",
               "contacts": "float32", "n_hands": "int8", "hand_i": "int8",
               "hand_label": "U8", "hand_score": "float32",
               "hand_centres": "float32", "raw_lm": "float16",
               "raw_accepted": "bool"}

    def _grow(self, need):
        np = self._np
        cap = 256
        while cap < need:
            cap *= 2
        old = self.bufs
        bufs = {}
        for k, shape in self._SHAPES.items():
            a = np.empty((cap,) + shape, np.dtype(self._DTYPES[k]))
            if self.n and old:
                a[:self.n] = old[k][:self.n]
            bufs[k] = a
        self.bufs = bufs
        self.cap = cap

    def add(self, t, lm, lmw, flags, angles, pinch, palm, count, click, contacts,
            n_hands=0, hand_i=-1, hand_label="", hand_score=float("nan"),
            hand_centres=None, raw_lm=None, raw_accepted=False):
        np = self._np
        if self.t_start is None:
            self.t_start = t
            self.last_flush = t
        if self.n >= self.cap:
            self._grow(self.cap + 1)
        i = self.n
        self.n += 1
        b = self.bufs
        b["ts"][i] = t - self.t_start
        if lm is None:
            b["lm"][i] = np.nan
            b["det"][i] = False
            b["flags"][i] = flags
            b["angles"][i] = angles
            b["pinch"][i] = np.nan
            b["palm"][i] = np.nan
        else:
            b["lm"][i] = lm
            b["det"][i] = True
            b["flags"][i] = flags
            b["angles"][i] = angles
            b["pinch"][i] = pinch
            b["palm"][i] = palm
        if lmw is None:
            b["lmw"][i] = np.nan
        else:
            b["lmw"][i] = lmw
        c = b["contacts"][i]
        c[:] = np.nan
        for j, (x, y) in enumerate(list(contacts)[:MAX_CONTACTS]):
            c[j] = (float(x), float(y))
        b["count"][i] = int(count)
        b["click"][i] = bool(click)
        b["n_hands"][i] = int(n_hands)
        b["hand_i"][i] = -1 if hand_i is None else int(hand_i)
        b["hand_label"][i] = str(hand_label or "")[:8]
        b["hand_score"][i] = np.nan if hand_score is None else float(hand_score)
        if hand_centres is None:
            b["hand_centres"][i] = np.nan
        else:
            vals = [float(x) for x in list(hand_centres)[:4]]
            vals += [float("nan")] * (4 - len(vals))
            b["hand_centres"][i] = vals
        raw = np.full((21, 2), np.nan, dtype=np.float16)
        if raw_lm is not None:
            arr = np.asarray(raw_lm, dtype=np.float16)
            if arr.ndim == 2 and arr.shape[1] >= 2:
                m = min(arr.shape[0], 21)
                raw[:m] = arr[:m, :2]
        b["raw_lm"][i] = raw
        b["raw_accepted"][i] = bool(raw_accepted)

    def arrays(self, n=None, bufs=None):
        n = self.n if n is None else n
        b = self.bufs if bufs is None else bufs
        return {k: b[k][:n] for k in self._SHAPES}

    def _write(self, bufs, n, partial, verify):
        arr = self.arrays(n, bufs)
        arr["started"] = self._np.float64(self.started)
        arr["detect_conf"] = self._np.float64(self.detect_conf)
        arr["presence_conf"] = self._np.float64(self.presence_conf)
        arr["tracking_conf"] = self._np.float64(self.tracking_conf)
        arr["note"] = self._np.array(str(self.note or ""))
        arr["constants"] = self._np.array(json.dumps(engine_constants()))
        return save_npz(self.path, partial=partial, verify=verify, **arr)

    def _wait_worker(self):
        w = self._worker
        if w is not None and w.is_alive():
            w.join()

    def flush(self, partial=True, verify=True):
        """Synchronous flush (with the load-back check by default)."""
        self._wait_worker()
        with self._lock:
            bufs, n = self.bufs, self.n
            self._worker = None
        ok, info = self._write(bufs, n, partial, verify)
        self.last_result = (ok, info)
        self.last_flush = self.clock()
        return self.last_result

    def _bg_flush(self, bufs, n):
        t0 = time.perf_counter()
        try:
            res = self._write(bufs, n, True, False)
        except Exception as exc:                 # noqa: BLE001 - reported at close
            res = (False, repr(exc))
        self.flush_ms.append((n, (time.perf_counter() - t0) * 1000.0))
        self.last_result = res
        with self._lock:
            if self._worker is self._threading.current_thread():
                self._worker = None

    def maybe_flush(self):
        """Start a background flush when the interval has passed. Does not wait."""
        if self.t_start is None or self.clock() - self.last_flush < self.flush_s:
            return None
        self.last_flush = self.clock()
        if not self.background:
            return self.flush(partial=True)
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return None                      # previous flush still running: skip
            bufs, n = self.bufs, self.n         # old buffers stay alive in the worker
            t = self._threading.Thread(target=self._bg_flush, args=(bufs, n), daemon=True)
            self._worker = t
            t.start()
        return ("queued", self.path)

    def close(self, ok=True):
        """Wait for any background flush, then save once with the load-back check."""
        return self.flush(partial=not ok, verify=True)


def engine_constants():
    """Tuning constants of this build, for the live-log metadata."""
    skip = {"MODEL_URL", "MODEL_PATH", "DATA_DIR", "REC_DIR", "SNAP_SUBDIR", "LEGACY_GLOBS"}
    out = {}
    for name, val in list(globals().items()):
        if not name.isupper() or name in skip or name.startswith("_"):
            continue
        if isinstance(val, (bool, int, float, str)) or val is None:
            out[name] = val
        elif isinstance(val, (tuple, list)) and all(isinstance(x, (int, float, str)) for x in val):
            out[name] = list(val)
        elif isinstance(val, dict) and all(
                isinstance(x, (int, float, str, bool)) or x is None for x in val.values()):
            out[name] = dict(val)
    return out


def live_log_path():
    """Unique path REC_DIR/live_<epoch>.npz."""
    epoch = int(time.time())
    while True:
        path = os.path.join(REC_DIR, f"live_{epoch}.npz")
        if not os.path.exists(path) and not os.path.exists(
                os.path.join(REC_DIR, f"live_{epoch}_partial.npz")):
            return path
        epoch += 1


def run_loop(cap, landmarker, pad, clock=time.monotonic, preview=False, log=None,
             log_events=False, should_run=None, max_frames=None, engine=None,
             max_contacts=MAX_CONTACTS, sticky=HAND_STICKY):
    """The per-frame loop of the live tool. Returns the GestureEngine."""
    t0, last_ts, last_n, last_click = clock(), -1, 0, False
    picker = StickyHandPicker() if sticky else None
    fps, last_t, rel0, frames = 0.0, t0, None, 0
    while (should_run() if should_run else True):
        if max_frames is not None and frames >= max_frames:
            break
        ok, frame = cap.read()
        if not ok:
            continue
        frame = cv2.flip(frame, 1)                       # mirror: moving right = right
        h, w = frame.shape[:2]
        if engine is None:
            engine = GestureEngine(w / h)

        now = clock()
        if rel0 is None:
            rel0 = now
        ts = max(int((now - t0) * 1000), last_ts + 1)    # must strictly increase
        last_ts = ts
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        res = landmarker.detect_for_video(
            mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
        n_hands = len(res.hand_landmarks)
        raw_lm, raw_i = best_raw_hand(res)
        lm, hi = picker.pick(res) if picker is not None else pick_hand(res)
        raw_accepted = bool(hi is not None and raw_i == hi)
        hand_label, hand_score = "", float("nan")
        if hi is not None:
            try:
                hd = res.handedness[hi][0]
                hand_label = str(hd.category_name)
                hand_score = float(hd.score)
            except (IndexError, AttributeError, TypeError):
                pass
        lmw = None
        if lm is not None and hi is not None:
            try:
                lmw = [(float(p.x), float(p.y), float(p.z))
                       for p in res.hand_world_landmarks[hi]]
            except (IndexError, AttributeError, TypeError):
                lmw = None

        contacts, click, info = engine.update(lm, now)
        if len(contacts) > max_contacts:
            contacts = contacts[:max_contacts]           # cap emitted contacts
        pad.update(contacts, click)

        if log is not None:
            detected = bool(info.get("flags"))
            log.add(now, lm, lmw,
                    info["flags"] if detected else [False] * 4,
                    info["angles"] if detected else [float("nan")] * 4,
                    info["pinch"], engine.palm_ratio, len(contacts), click, contacts,
                    n_hands=n_hands, hand_i=(-1 if hi is None else hi),
                    hand_label=hand_label, hand_score=hand_score,
                    hand_centres=hand_centres_uv(res),
                    raw_lm=raw_lm, raw_accepted=raw_accepted)
            log.maybe_flush()

        if log_events:
            rt = now - rel0
            if len(contacts) != last_n:
                print(f"[{rt:8.3f}s] count {last_n} -> {len(contacts)}", flush=True)
            if bool(click) != last_click:
                print(f"[{rt:8.3f}s] {'press' if click else 'release'}", flush=True)
        elif len(contacts) != last_n:
            print(f"contacts: {len(contacts)}", flush=True)
        last_n, last_click = len(contacts), bool(click)

        fps = 0.9 * fps + 0.1 / max(now - last_t, 1e-6)
        last_t = now
        frames += 1
        if preview and draw_preview(frame, lm, contacts, click, info, fps,
                                    raw_lm=raw_lm):
            break
    return engine


# ================================== main =====================================
def ensure_model():
    if os.path.exists(MODEL_PATH):
        return
    os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
    print(f"Downloading hand model to {MODEL_PATH} ...", flush=True)
    urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)


def hand_height_readout(frame, lm, raw_lm=None):
    """Preview-only hand-height readout text and BGR colour (no engine/log effect).

    wrist v = y of landmark 0, tip v = y of the index fingertip (landmark 8), in
    image-normalised units. GREEN: wrist v < 0.95 and tip v < 0.90. RED: wrist
    v >= 0.95 (wrist at/beyond the bottom edge). AMBER: wrist in view but tip
    v >= 0.90. Amber "outside box" when a raw hand exists (raw_lm) but the ROI
    rejected it (lm None). Light grey "no hand" only when nothing is detected.
    """
    h, w = frame.shape[:2]
    # Thin line at v 0.95 (wrist limit).
    cv2.line(frame, (0, int(0.95 * h)), (w - 1, int(0.95 * h)), (0, 200, 255), 1)
    if not lm:
        if raw_lm:
            return "outside box", (0, 200, 255)     # AMBER: raw hand, ROI reject
        return "no hand", (220, 220, 220)
    wrist_v = float(lm[0][1])
    tip_v = float(lm[8][1])
    text = f"wrist v {wrist_v:.2f} / tip v {tip_v:.2f}"
    if wrist_v >= 0.95:
        return text, (0, 0, 255)           # RED
    if tip_v < 0.90:
        return text, (0, 255, 0)           # GREEN
    return text, (0, 200, 255)             # AMBER: wrist in view, tip too low


def draw_preview(frame, lm, contacts, click, info, fps, raw_lm=None):
    h, w = frame.shape[:2]
    cv2.rectangle(frame, (int(ROI[0] * w), int(ROI[1] * h)),
                  (int(ROI[2] * w), int(ROI[3] * h)), (255, 200, 0), 1)
    if lm:
        px = [(int(x * w), int(y * h)) for x, y in lm]
        for a, b in HAND_CONNECTIONS:
            cv2.line(frame, px[a], px[b], (120, 120, 120), 1)
        for i in info["fingers"]:
            cv2.circle(frame, px[TIPS[i]], 8, (0, 255, 0), -1)
        if info["pinch"] and click:
            cv2.line(frame, px[4], px[8], (0, 0, 255), 3)
    text = f"contacts: {len(contacts)}   click: {'YES' if click else 'no'}   {fps:4.1f} fps"
    cv2.putText(frame, text, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
    if info.get("angles"):
        line = "  ".join(f"{nm}:{'ON ' if on else 'off'} {a:3.0f}deg"
                         for nm, on, a in zip(("I", "M", "R", "P"),
                                              info["flags"], info["angles"]))
        cv2.putText(frame, line, (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 2)
    readout, read_col = hand_height_readout(frame, lm, raw_lm)
    cv2.putText(frame, readout, (10, 76), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                read_col, 2)
    cv2.imshow("campad (q / Esc to quit)", frame)
    return cv2.waitKey(1) & 0xFF in (27, ord("q"))


# ============================== guided pose check =============================
# (key, pose label in reports, expected count, big title, one-line description)
GUIDED_V2 = [
    ("fist", "fist", 0, "FIST", "all fingers curled"),
    ("index", "index only", 1, "INDEX ONLY", "one finger up: index"),
    ("two", "index + middle", 2, "TWO FINGERS", "index and middle up"),
    ("three", "index + middle + ring", 3, "THREE FINGERS", "index, middle and ring up"),
    ("four", "all four", 4, "FOUR FINGERS", "all four fingers up"),
    ("pinch", "thumb-index pinch (closed)", 1, "PINCH", "thumb and index together"),
    ("tilt", "index + middle tilted mildly (~30 deg to camera)", 2, "TILT",
     "two fingers, hand turned ~30 deg"),
    ("lens", "index + middle pointing straight at the lens", 2, "LENS",
     "two fingers pointing at the camera"),
]
GUIDED_KEYS = [g[0] for g in GUIDED_V2]
GUIDED_NEXT_S = 2.0        # name the next pose during the last 2 s of GET READY
SNAP_S = 0.5               # one snapshot per 0.5 s of the recorded window
TRIM = (1.0, 0.5)          # seconds dropped at each end: time-based, no features


def draw_guided(frame, phase, title, want, desc, left, next_line=None):
    h, w = frame.shape[:2]
    cv2.rectangle(frame, (0, h - 160), (w, h), (0, 0, 0), -1)
    colour = (0, 255, 255) if phase == "HOLD" else (210, 210, 210)
    cv2.putText(frame, f"{phase}  {max(left, 0):4.1f} s", (12, h - 134),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, colour, 2)
    cv2.putText(frame, title, (12, h - 92), cv2.FONT_HERSHEY_SIMPLEX, 1.1,
                (255, 255, 255), 2)
    cv2.putText(frame, f"{want} finger{'s' if want != 1 else ''}", (12, h - 62),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (180, 255, 180), 2)
    cv2.putText(frame, desc, (12, h - 30), cv2.FONT_HERSHEY_SIMPLEX, 0.65,
                (220, 220, 220), 1)
    if next_line:
        cv2.putText(frame, next_line, (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                    (0, 215, 255), 2)
    cv2.putText(frame, f"{max(int(-(-left // 1)), 0)}", (w - 90, 96),
                cv2.FONT_HERSHEY_SIMPLEX, 2.6,
                (0, 0, 255) if phase == "HOLD" else (255, 255, 255), 5)


def save_snapshot(frame, lm, contacts, click, path):
    img = cv2.resize(frame, (320, 240), interpolation=cv2.INTER_AREA)
    fx, fy = 320.0 / frame.shape[1], 240.0 / frame.shape[0]
    if lm:
        px = [(int(x * frame.shape[1] * fx), int(y * frame.shape[0] * fy)) for x, y in lm]
        for a, b in HAND_CONNECTIONS:
            cv2.line(img, px[a], px[b], (130, 130, 130), 1)
        for i, _c in enumerate(contacts[:4]):
            cv2.circle(img, px[TIPS[i]], 3, (0, 255, 0), -1)
    cv2.putText(img, f"n={len(contacts)} click={int(click)}", (4, 14),
                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
    cv2.imwrite(path, img)


def contact_sheet(snapdir, idx, pose):
    files = sorted(glob.glob(os.path.join(snapdir, f"p{idx:02d}_*.png")))
    if not files:
        return None
    imgs = [im for im in (cv2.imread(f) for f in files) if im is not None]
    rows = [cv2.hconcat(imgs[k:k + 5]) for k in range(0, len(imgs), 5)]
    width = max(r.shape[1] for r in rows)
    rows = [cv2.copyMakeBorder(r, 0, 0, 0, width - r.shape[1], cv2.BORDER_CONSTANT,
                               value=(0, 0, 0)) for r in rows]
    path = os.path.join(snapdir, f"sheet_{idx:02d}.png")
    cv2.imwrite(path, cv2.vconcat(rows))
    return path


class GuidedAbort(Exception):
    """Raised when the user presses q/Esc during the guided check."""


def guided_todo(only=None):
    """The guided poses to record as (index, key, pose, want, title, desc)."""
    keys = set(only) if only else None
    todo = [(i, g[0], g[1], g[2], g[3], g[4]) for i, g in enumerate(GUIDED_V2)
            if keys is None or g[0] in keys]
    unknown = sorted(set(only or []) - set(GUIDED_KEYS))
    if unknown:
        raise ValueError(f"unknown pose key(s): {', '.join(unknown)}; "
                         f"valid: {', '.join(GUIDED_KEYS)}")
    return todo


def run_guided(cap, landmarker, only=None):
    """Hold each pose; record GUIDED_SECS[1] s of it, snapshots, and print a table.

    `only` is a list of pose keys (see GUIDED_KEYS) to record a subset.
    Every run gets a new folder. Partial results are saved if the run is aborted
    (q/Esc, Ctrl-C) or raises.
    """
    todo = guided_todo(only)
    if not todo:
        raise ValueError("no poses selected")
    outdir = new_run_dir("guided")
    snapdir = snapshots_dir(outdir)
    print(f"Output directory: {outdir}")
    print(f"Snapshots (delete after analysis): {snapdir}")
    print("Poses: " + ", ".join(f"{t[1]} ({t[4]})" for t in todo))
    rows, sheets = [], {}
    partial = True
    try:
        _guided_loop(cap, landmarker, snapdir, rows, sheets, todo)
        partial = False
    except (GuidedAbort, KeyboardInterrupt):
        print("aborted: saving the frames recorded so far", flush=True)
    except Exception as exc:                      # noqa: BLE001 - reported, then re-raised
        print(f"error: {exc!r}: saving the frames recorded so far", flush=True)
        raise
    finally:
        guided_report(rows, outdir, snapdir, sheets, todo, partial)


def _guided_loop(cap, landmarker, snapdir, rows, sheets, todo):
    trans, rec_s = GUIDED_SECS
    print(f"Guided static check: {trans:.0f} s to get into each pose (discarded), then "
          f"{rec_s:.0f} s recorded. {len(todo)} poses, ~"
          f"{len(todo) * (trans + rec_s):.0f} s total.")
    print("Keep the whole hand inside the blue box. 'q' or Esc aborts.")
    t0 = time.monotonic()
    engine, last_ts = None, -1
    for pos, (i, key, pose, want, title, desc) in enumerate(todo):
        nxt = todo[pos + 1] if pos + 1 < len(todo) else None
        next_line = (f"Next: {nxt[4]} - {nxt[5]}" if nxt else "Last pose")
        for phase, dur in (("GET READY", trans), ("HOLD", rec_s)):
            start = time.monotonic()
            snap_at = 0.0
            while True:
                left = dur - (time.monotonic() - start)
                if left <= 0:
                    break
                ok, frame = cap.read()
                if not ok:
                    continue
                frame = cv2.flip(frame, 1)
                h, w = frame.shape[:2]
                if engine is None:
                    engine = GestureEngine(w / h)
                now = time.monotonic()
                ts = max(int((now - t0) * 1000), last_ts + 1)
                last_ts = ts
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                res = landmarker.detect_for_video(
                    mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
                lm, hi = pick_hand(res)
                raw_lm_g, _raw_i = best_raw_hand(res)
                contacts, click, info = engine.update(lm, now)
                rel = now - start
                if phase == "HOLD" and lm is not None:
                    world = res.hand_world_landmarks[hi] if hi is not None else []
                    try:
                        hand = str(res.handedness[hi][0].category_name)
                        score = float(res.handedness[hi][0].score)
                    except (IndexError, AttributeError, TypeError):
                        hand, score = "", 0.0
                    rows.append(dict(i=i, pose=pose, want=want, t=rel,
                                     n=len(contacts), click=bool(click),
                                     pinch=float(info["pinch"]),
                                     flags=list(info["flags"]),
                                     angles=list(info["angles"]), hand=hand,
                                     score=score,
                                     lm=[(float(x), float(y)) for x, y in lm],
                                     lmw=[(float(p.x), float(p.y), float(p.z))
                                          for p in world],
                                     z=[float(p.z) for p in res.hand_landmarks[hi]]))
                    if rel >= snap_at:
                        snap_at += SNAP_S
                        save_snapshot(frame, lm, contacts, click,
                                       os.path.join(snapdir, f"p{i:02d}_{rel:05.2f}.png"))
                draw_preview(frame, lm, contacts, click, info, 0.0,
                             raw_lm=raw_lm_g)
                show_next = next_line if (phase == "GET READY" and left <= GUIDED_NEXT_S) else None
                draw_guided(frame, phase, title, want, desc, left, next_line=show_next)
                if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                    raise GuidedAbort
            if phase == "GET READY":
                print(f"HOLD now: {pose}")
        sheets[i] = contact_sheet(snapdir, i, pose)


def guided_report(rows, outdir, snapdir, sheets, todo, partial=False):
    import statistics
    import numpy as np
    arr = rows
    npz_path = os.path.join(outdir, "frames.npz")
    ok, msg = save_npz(npz_path, partial,
                       t=np.array([r["t"] for r in arr], dtype=float),
                       pose_ix=np.array([r["i"] for r in arr], dtype=int),
                       want=np.array([r["want"] for r in arr], dtype=int),
                       n=np.array([r["n"] for r in arr], dtype=int),
                       click=np.array([r["click"] for r in arr], dtype=bool),
                       pinch=np.array([r["pinch"] for r in arr], dtype=float),
                       flags=np.array([r["flags"] for r in arr], dtype=bool),
                       angles=np.array([r["angles"] for r in arr], dtype=float),
                       lm=np.array([r["lm"] for r in arr], dtype=float),
                       lmw=np.array([r["lmw"] for r in arr], dtype=float),
                       z=np.array([r["z"] for r in arr], dtype=float),
                       score=np.array([r["score"] for r in arr], dtype=float),
                       hand=np.array([r["hand"] for r in arr], dtype=str))

    lo, hi = TRIM
    print(f"\nHOLD window trimmed to {lo:.1f}-{GUIDED_SECS[1] - hi:.1f} s (raw count, "
          f"no feature conditions)")
    print(f"{'pose':48s} {'frames':>6s} {'count%':>6s} {'click%':>6s} {'worst':>7s}  "
          + "  ".join(f"{n:>15s}" for n in ("I deg", "M deg", "R deg", "P deg")))
    for i, _key, pose, want, _title, _desc in todo:
        sel = [r for r in rows if r["i"] == i and lo <= r["t"] <= GUIDED_SECS[1] - hi]
        if not sel:
            print(f"{pose:48s}  (no frames)")
            continue
        good = [r["n"] == want for r in sel]
        run = worst = 0
        for g in good:
            run = 0 if g else run + 1
            worst = max(worst, run)
        ang = "  ".join(
            "%5.0f/%3.0f/%3.0f" % (
                statistics.median([r["angles"][j] for r in sel]),
                min(r["angles"][j] for r in sel),
                max(r["angles"][j] for r in sel))
            for j in range(4))
        print(f"{pose:48s} {len(sel):6d} {100.0 * sum(good) / len(sel):5.0f}% "
              f"{100.0 * sum(r['click'] for r in sel) / len(sel):5.0f}% "
              f"{worst / max(CAM_FPS, 1):6.1f}s  {ang}")

    for i, _key, pose, _want, _title, _desc in todo:
        p = sheets.get(i)
        print(f"  sheet {i} ({pose}): {p or '(no snapshots)'}")
    poses = len({r["i"] for r in rows})
    if ok:
        print(f"\nsaved {len(rows)} frames, {poses} poses"
              f"{' (partial)' if partial else ''} -> {msg}")
    else:
        print(f"\nraw frames NOT saved: {msg}")
    print(f"snapshots -> {snapdir}")
    print(f"folder -> {outdir}")


def main():
    # File redirection is block-buffered by default; a launcher that waits for
    # the "campad running" line must see it at once. Line-buffer when not a TTY.
    if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
        try:
            sys.stdout.reconfigure(line_buffering=True)
        except Exception:                       # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="Webcam hand tracking -> virtual touchpad")
    ap.add_argument("--camera", default="0", help="camera index or /dev/videoN")
    ap.add_argument("--preview", action="store_true", help="show debug window")
    ap.add_argument("--dry-run", action="store_true", help="don't create the uinput device")
    ap.add_argument("--guided", action="store_true",
                    help="guided static pose check (needs --dry-run; prints a table)")
    ap.add_argument("--only", default="",
                    help="with --guided: comma-separated pose keys to record "
                         "(" + ", ".join(GUIDED_KEYS) + ")")
    ap.add_argument("--log", action="store_true",
                    help="write per-frame log to ~/.local/share/campad/recordings/"
                         "live_<epoch>.npz (no images)")
    ap.add_argument("--log-events", action="store_true",
                    help="print only count changes, presses and releases, with timestamps")
    ap.add_argument("--ready-file", default=None, metavar="PATH",
                    help="create PATH when the camera loop starts")
    ap.add_argument("--max-contacts", type=int, default=MAX_CONTACTS,
                    help=f"cap emitted contacts (1..{MAX_CONTACTS}, default {MAX_CONTACTS}); "
                         "2 keeps 3/4-finger gestures unreachable")
    ap.add_argument("--sticky-hand", action="store_true",
                    help="keep the previously chosen hand until it is absent for "
                         "%d frames (HAND_STICKY, default OFF)" % HAND_STICKY_ABSENT_FRAMES)
    ap.add_argument("--no-click", action="store_true",
                    help="pointer and scroll mode: PINCH_CLICK False, click is always "
                         "False; the pinch state is still computed and logged")
    ap.add_argument("--detect-conf", type=float, default=0.6,
                    help="HandLandmarker min_hand_detection_confidence (default 0.6)")
    ap.add_argument("--presence-conf", type=float, default=0.5,
                    help="HandLandmarker min_hand_presence_confidence (default 0.5)")
    ap.add_argument("--tracking-conf", type=float, default=0.5,
                    help="HandLandmarker min_tracking_confidence (default 0.5)")
    ap.add_argument("--note", default="",
                    help="free-text setup note stored in the live log metadata")
    args = ap.parse_args()
    global HAND_STICKY, PINCH_CLICK
    HAND_STICKY = bool(args.sticky_hand)
    PINCH_CLICK = not args.no_click
    if not (1 <= args.max_contacts <= MAX_CONTACTS):
        ap.error(f"--max-contacts must be 1..{MAX_CONTACTS}")
    for name in ("detect_conf", "presence_conf", "tracking_conf"):
        val = getattr(args, name)
        if not (0.0 < val <= 1.0):
            ap.error(f"--{name.replace('_', '-')} must be in (0, 1]")
    if args.guided and not args.dry_run:
        ap.error("--guided tracks poses only; add --dry-run so no touchpad is created")
    if args.only and not args.guided:
        ap.error("--only needs --guided")
    only = [k.strip() for k in args.only.split(",") if k.strip()] if args.only else None
    if only:
        unknown = [k for k in only if k not in GUIDED_KEYS]
        if unknown:
            ap.error(f"unknown pose key(s): {', '.join(unknown)}; "
                     f"valid: {', '.join(GUIDED_KEYS)}")
    if args.guided:
        args.preview = True

    ensure_model()
    pad = DryPad() if args.dry_run else VirtualTouchpad()

    cam = int(args.camera) if args.camera.isdigit() else args.camera
    cap = cv2.VideoCapture(cam, cv2.CAP_V4L2)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))   # more fps over USB
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_W)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_H)
    cap.set(cv2.CAP_PROP_FPS, CAM_FPS)
    if not cap.isOpened():
        raise SystemExit(f"Cannot open camera {args.camera}")

    landmarker = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=MODEL_PATH),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=2,                      # see pick_hand(): the ROI decides which one
        min_hand_detection_confidence=args.detect_conf,
        min_hand_presence_confidence=args.presence_conf,
        min_tracking_confidence=args.tracking_conf,
    ))

    if args.guided:
        # No SIGINT handler here: Ctrl-C must raise KeyboardInterrupt so the guided
        # run can save its partial frames instead of looping on with running=False.
        try:
            run_guided(cap, landmarker, only=only)
        finally:
            landmarker.close()
            cap.release()
            cv2.destroyAllWindows()
        return

    running = True

    def stop(*_):
        nonlocal running
        running = False
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    log = (LiveLogger(live_log_path(), detect_conf=args.detect_conf,
                      presence_conf=args.presence_conf,
                      tracking_conf=args.tracking_conf,
                      note=args.note) if args.log else None)
    if log is not None:
        print(f"log -> {log.path}", flush=True)
    if not PINCH_CLICK:
        print("pointer and scroll mode: camera click off (PINCH_CLICK False)", flush=True)
    print("campad running. Ctrl-C to quit.", flush=True)
    ready_file = args.ready_file
    clean = False
    log_result = None
    try:
        if ready_file:
            folder = os.path.dirname(os.path.abspath(ready_file))
            if folder:
                os.makedirs(folder, exist_ok=True)
            with open(ready_file, "w", encoding="utf-8") as fh:
                fh.write("pid %d\n" % os.getpid())
                if log is not None:
                    fh.write("log %s\n" % log.path)
                fh.flush()
        run_loop(cap, landmarker, pad, preview=args.preview, log=log,
                 log_events=args.log_events, should_run=lambda: running,
                 max_contacts=args.max_contacts, sticky=HAND_STICKY)
        clean = True
    finally:
        # Always release every resource, even when one close() raises.
        errs = []
        for name, fn in (("pad", pad.close), ("landmarker", landmarker.close),
                         ("camera", cap.release), ("windows", cv2.destroyAllWindows)):
            try:
                fn()
            except Exception as exc:             # noqa: BLE001
                errs.append((name, exc))
        if log is not None:
            try:
                log_result = log.close(ok=clean)
            except Exception as exc:             # noqa: BLE001
                log_result = (False, repr(exc))
        if ready_file:
            try:
                os.remove(ready_file)
            except OSError:
                pass
        # Summary printing runs after cleanup; it can never skip cleanup.
        try:
            if log is not None:
                ok, info = log_result
                if ok:
                    print(f"log saved: {info} ({log.n} frames)", flush=True)
                else:
                    print(f"log save FAILED: {info}", flush=True)
            if args.note:
                print(f"note: {args.note}", flush=True)
            for name, exc in errs:
                print(f"cleanup {name} FAILED: {exc}", flush=True)
        except Exception as exc:                 # noqa: BLE001
            print(f"summary print FAILED: {exc}", flush=True)


if __name__ == "__main__":
    main()
