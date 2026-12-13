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
import math
import os
import signal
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
GUIDED_SECS = (3.0, 7.0)   # guided static check: transition (discarded), then recorded

# Finger detection
TIPS = (8, 12, 16, 20)     # index, middle, ring, pinky fingertips
PIPS = (6, 10, 14, 18)
DIPS = (7, 11, 15, 19)
MCPS = (5, 9, 13, 17)

# Fingers pointing at the camera (scroll, spread, any tilted pose) foreshorten the
# wrist->tip / wrist->pip ratio to ~1.0-1.17, so a single 1.18 cut rejects fingers
# that are demonstrably up. Worse, a curled finger folded across the palm *raises*
# that ratio (measured p95 2.53), so the ratio alone cannot separate the two.
# The bend angle at the PIP joint does not suffer from foreshortening: a straight
# finger projects straight (measured idx/mid 7-18 deg while extended, ring/pinky
# 42-46 deg while curled, 162-172 deg when folded hard).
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


def to_pad(u, v):
    """ROI-normalised -> virtual touchpad units (with edge margin)."""
    m = PAD_MARGIN
    return ((m + clamp(u) * (1 - 2 * m)) * (PAD_W - 1),
            (m + clamp(v) * (1 - 2 * m)) * (PAD_H - 1))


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


def pick_hand(result):
    """Best detected hand whose centre is inside the ROI, as [(x, y)] or None.

    MediaPipe will happily label a foot, knee or phone as a hand and returns the
    single highest-scoring one, so with num_hands=1 a hand held up in view can lose
    to a foot at the bottom of the frame. Ask for two hands and keep the one that is
    actually in the working area.
    """
    best, best_score = None, -1.0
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
            best, best_score = lm, score
    return best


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
        w(e.EV_KEY, e.BTN_LEFT, 1 if click else 0)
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
        self.anchor_filt = (OneEuro(**ONE_EURO), OneEuro(**ONE_EURO))
        off = OFFSET_FILTER or ONE_EURO
        self.off_filt = [(OneEuro(**off), OneEuro(**off)) for _ in range(MAX_CONTACTS)]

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
        # Fingers drift while the thumb closes/opens: rewind to where the pointer was
        # just before, and hold it there for a moment.
        old = [p for ts, p in self.hist if ts <= t - PINCH_HOLD_S]
        self.hold_pos = old[-1] if old else (self.hist[-1][1] if self.hist else None)
        self.hold_until = t + PINCH_HOLD_S

    def _quiet(self, t):
        """True when the pad has been at <= 1 contact for PINCH_QUIET_S."""
        return all(n <= 1 for ts, n in self.count_hist if ts >= t - PINCH_QUIET_S)

    def _update_pinch(self, ratios, flags, pinch, t):
        others = any(flags[1:])
        if self.pinched:
            if others or pinch > PINCH_OFF:
                self._set_pinch(False, t)
            self.pinch_frames = 0
        else:
            ok = ((not others) and sum(flags) < 2 and ratios[0] > IDX_MIN
                  and pinch < PINCH_ON and self._quiet(t))
            self.pinch_frames = self.pinch_frames + 1 if ok else 0
            if self.pinch_frames >= 2:
                self._set_pinch(True, t)

    # -- main entry ----------------------------------------------------------
    def update(self, lm, t):
        """lm: 21 (x, y) camera-normalised landmarks (already mirrored) or None.
        Returns (contacts_in_pad_units, click, info)."""
        info = {"fingers": [], "pinch": 0.0, "flags": [], "angles": []}

        if lm is None:
            self.lost += 1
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
        self.dbg = (ratios, flags, pinch)
        self._update_pinch(ratios, flags, pinch, t)
        fingers = [0] if self.pinched else [i for i, f in enumerate(flags) if f]
        tips_uv = [to_uv(lm[TIPS[i]]) for i in fingers]
        info["fingers"], info["pinch"] = fingers, pinch
        info["flags"], info["angles"] = flags, self.angles
        want = len(fingers)

        # debounce the finger count
        if want == self.cand:
            self.cand_frames += 1
        else:
            self.cand, self.cand_frames = want, 1
        if self.cand != self.active:
            if self.cand_frames < STABLE_FRAMES:
                if not TRACK_WHILE_UNDECIDED or not self.active:
                    return (*self.last_out, info)         # undecided: hold last output
            elif self.cand < self.active and t - self.last_add_t < MIN_CONTACT_S:
                return (*self.last_out, info)             # too young to lift: hold it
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

        click = self.pinched and n == 1
        self.last_out = (contacts, click)
        self._remember(t, contacts)
        return contacts, click, info

    def _place(self, uvs, lm, t):
        """ROI-normalised contact positions -> pad units, in the current anchor mode."""
        n = len(uvs)
        if not ANCHOR_DECOUPLE:
            cu = sum(u for u, _ in uvs) / n
            cv = sum(v for _, v in uvs) / n
            return [to_pad(self.filt[i][0](cu + SPREAD_GAIN * (u - cu), t),
                           self.filt[i][1](cv + SPREAD_GAIN * (v - cv), t))
                    for i, (u, v) in enumerate(uvs)]
        if n == 1 and ANCHOR_ONE == "tip":
            u, v = uvs[0]
            return [to_pad(self.filt[0][0](u, t), self.filt[0][1](v, t))]
        # palm anchor: the mean of all four MCPs, so the flagged set cannot move it
        mp = [to_uv(lm[m]) for m in MCPS]
        au = self.anchor_filt[0](sum(u for u, _ in mp) / 4.0, t)
        av = self.anchor_filt[1](sum(v for _, v in mp) / 4.0, t)
        if n == 1:
            return [to_pad(au, av)]
        if SPREAD_REF == "index":
            cu, cv = uvs[0]
        else:
            cu = sum(u for u, _ in uvs) / n
            cv = sum(v for _, v in uvs) / n
        return [to_pad(au + self.off_filt[i][0](SPREAD_GAIN * (u - cu), t),
                       av + self.off_filt[i][1](SPREAD_GAIN * (v - cv), t))
                for i, (u, v) in enumerate(uvs)]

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
        self.active = new


# ================================== main =====================================
def ensure_model():
    if os.path.exists(MODEL_PATH):
        return
    os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
    print(f"Downloading hand model to {MODEL_PATH} ...")
    urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)


def draw_preview(frame, lm, contacts, click, info, fps):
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
    cv2.imshow("campad (q / Esc to quit)", frame)
    return cv2.waitKey(1) & 0xFF in (27, ord("q"))


# ============================== guided pose check =============================
GUIDED_POSES = [
    ("fist", 0),
    ("index only", 1),
    ("index + middle", 2),
    ("index + middle + ring", 3),
    ("all four", 4),
    ("thumb-index pinch (closed)", 1),
    ("index + middle tilted at lens", 2),
]


def draw_guided(frame, phase, pose, left):
    h, w = frame.shape[:2]
    txt = f"{phase}: {pose} ({max(left, 0):.0f} s)"
    cv2.rectangle(frame, (0, h - 58), (w, h), (0, 0, 0), -1)
    cv2.putText(frame, txt, (12, h - 18), cv2.FONT_HERSHEY_SIMPLEX, 0.9,
                (0, 255, 255) if phase == "HOLD" else (200, 200, 200), 2)
    if phase == "HOLD":
        cv2.putText(frame, "REC", (w - 70, 90), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)


def run_guided(cap, landmarker):
    """Hold each pose; record the last GUIDED_SECS[1] s of it and print a table."""
    trans, rec_s = GUIDED_SECS
    print("Guided static check: 3 s to get into each pose (discarded), then 7 s recorded.")
    print("Keep the whole hand inside the blue box. 'q' or Esc aborts. Total ~70 s.")
    t0 = time.monotonic()
    engine, rows, last_ts = None, [], -1
    for pose, want in GUIDED_POSES:
        for phase, dur in (("GET READY", trans), ("HOLD", rec_s)):
            start = time.monotonic()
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
                lm = pick_hand(res)
                contacts, click, info = engine.update(lm, now)
                if phase == "HOLD" and lm is not None:
                    rows.append(dict(pose=pose, want=want, t=now - start,
                                     n=len(contacts), click=bool(click),
                                     det=lm is not None, pinch=info["pinch"],
                                     flags=list(info["flags"]),
                                     angles=list(info["angles"])))
                draw_preview(frame, lm, contacts, click, info, 0.0)
                draw_guided(frame, phase, pose, left)
                if cv2.waitKey(1) & 0xFF in (27, ord("q")):
                    print("aborted")
                    return
            if phase == "GET READY":
                print(f"HOLD now: {pose}")
    guided_report(rows)


def guided_report(rows):
    import statistics
    path = f"/tmp/campad_guided_{int(time.time())}.npz"
    np_ok = True
    try:
        import numpy as np
        np.savez_compressed(path, **{f"{i}_{k}": np.array([r[k] for r in rows if r["pose"] == p])
                                     for i, (p, _w) in enumerate(GUIDED_POSES)
                                     for k in ("t", "n", "click", "det", "pinch",
                                               "flags", "angles")})
    except Exception as exc:                      # noqa: BLE001 - reporting only
        np_ok, path = False, repr(exc)

    print(f"\n{'pose':30s} {'frames':>6s} {'count%':>6s} {'click%':>6s} {'worst run':>9s}  "
          + "  ".join(f"{n:>15s}" for n in ("I deg", "M deg", "R deg", "P deg")))
    for pose, want in GUIDED_POSES:
        sel = [r for r in rows if r["pose"] == pose]
        if not sel:
            print(f"{pose:30s}  (no frames)")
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
        print(f"{pose:30s} {len(sel):6d} {100.0 * sum(good) / len(sel):5.0f}% "
              f"{100.0 * sum(r['click'] for r in sel) / len(sel):5.0f}% "
              f"{worst:5d} fr  {ang}")

    pinch = [r for r in rows if r["pose"] == GUIDED_POSES[5][0]]
    if pinch:
        on = 100.0 * sum(r["flags"][0] for r in pinch) / len(pinch)
        print(f"\n(a) pinch: index ON in {on:.0f}% of frames "
              f"(median PIP {statistics.median([r['angles'][0] for r in pinch]):.0f} deg, "
              f"gate ANGLE_ON={ANGLE_ON:.0f}); click in "
              f"{100.0 * sum(r['click'] for r in pinch) / len(pinch):.0f}% of frames")
    tilt = [r for r in rows if r["pose"] == GUIDED_POSES[6][0]]
    if tilt:
        print(f"(b) tilted: {100.0 * sum(r['n'] == 2 for r in tilt) / len(tilt):.0f}% of "
              f"frames at 2 contacts, {100.0 * sum(r['n'] == 0 for r in tilt) / len(tilt):.0f}% "
              f"at 0, median contact count {statistics.median([r['n'] for r in tilt]):.0f}")
    if np_ok:
        print(f"\nraw frames -> {path}")
    else:
        print(f"\nraw frames NOT saved: {path}")


def main():
    ap = argparse.ArgumentParser(description="Webcam hand tracking -> virtual touchpad")
    ap.add_argument("--camera", default="0", help="camera index or /dev/videoN")
    ap.add_argument("--preview", action="store_true", help="show debug window")
    ap.add_argument("--dry-run", action="store_true", help="don't create the uinput device")
    ap.add_argument("--guided", action="store_true",
                    help="guided static pose check (needs --dry-run; prints a table)")
    args = ap.parse_args()
    if args.guided and not args.dry_run:
        ap.error("--guided tracks poses only; add --dry-run so no touchpad is created")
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
        min_hand_detection_confidence=0.6,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    ))

    running = True

    def stop(*_):
        nonlocal running
        running = False
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    engine = None
    t0, last_ts, last_n, fps, last_t = time.monotonic(), -1, 0, 0.0, time.monotonic()
    if args.guided:
        try:
            run_guided(cap, landmarker)
        finally:
            landmarker.close()
            cap.release()
            cv2.destroyAllWindows()
        return
    print("campad running. Ctrl-C to quit.")
    try:
        while running:
            ok, frame = cap.read()
            if not ok:
                continue
            frame = cv2.flip(frame, 1)                       # mirror: moving right = right
            h, w = frame.shape[:2]
            if engine is None:
                engine = GestureEngine(w / h)

            now = time.monotonic()
            ts = max(int((now - t0) * 1000), last_ts + 1)    # must strictly increase
            last_ts = ts
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            res = landmarker.detect_for_video(
                mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
            lm = pick_hand(res)

            contacts, click, info = engine.update(lm, now)
            pad.update(contacts, click)

            if len(contacts) != last_n:
                last_n = len(contacts)
                print(f"contacts: {last_n}")
            fps = 0.9 * fps + 0.1 / max(now - last_t, 1e-6)
            last_t = now
            if args.preview and draw_preview(frame, lm, contacts, click, info, fps):
                break
    finally:
        pad.close()
        landmarker.close()
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
