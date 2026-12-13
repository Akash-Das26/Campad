#!/usr/bin/env python3
"""Offline comparison of contact-placement rules. No uinput, no camera.

libinput does not use contact 0 for multi-finger input: pointer motion, two-finger
scroll and swipes are all computed from the *average* delta of every active touch
(`tp_get_average_touches_delta`, src/evdev-mt-touchpad-gestures.c), and pinch scale
from the distance between touches[0] and touches[1]. Contact 0 only drives the
pointer while exactly one finger is down. So for n >= 2 the quantity to measure is
the group centroid, and contact-0 numbers are only meaningful for n == 1.

Metrics
  usual p50/p95      per-frame centroid motion in frames with no count change
  spike              centroid motion on the frame a count change is applied
  ratio              worst spike / usual p95  (target: <= 2)
  pointer (n=1)      contact-0 per-frame motion and its jump on a change to/from 1
  spacing            pairwise contact distances against the current rule

Nothing here changes a default: modes are set on the campad module per run.
"""
import glob
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import campad  # noqa: E402

ASPECT = campad.CAM_W / campad.CAM_H
RES = campad.PAD_RES                      # pad units per mm
SLOW = [0.5, 0.8, 1.2, 2.0]

SLOW2 = dict(min_cutoff=2.0, beta=0.0)
VARIANTS = [
    ("current (tip centroid, freeze)", False, False, "mean", None, False),
    ("current + track", False, True, "mean", None, False),
    ("anchor (palm), freeze", True, False, "mean", None, False),
    ("anchor (palm) + track", True, True, "mean", None, False),
    ("anchor + track, offsets @ 2 Hz", True, True, "mean", SLOW2, False),
    ("anchor + track, 2 Hz + zero-mean", True, True, "mean", SLOW2, True),
]
# same rules with the smoothing switched off: the clamp and the geometry on their own,
# so filter lag can be separated from distortion of the group
UNFILTERED = [
    ("current, no filter", False, False, "mean", None, False),
    ("anchor + track, 2 Hz + zero-mean, no filter", True, True, "mean", SLOW2, True),
]


def name_of(path):
    n = os.path.basename(path).replace(".npz", "")
    if n.startswith("campad_dyn_"):
        return n[len("campad_dyn_"):]
    if n.startswith("campad_calib_"):
        return "pose_" + n[len("campad_calib_"):]
    return n


def load(path):
    d = np.load(path)
    return dict(ts=[float(x) for x in d["ts"]], lm=d["lm"],
                det=[bool(x) for x in d["det"]])


def run(data, decouple, track, ref, off, renorm=False, nofilter=False):
    campad.ANCHOR_DECOUPLE = decouple
    campad.TRACK_WHILE_UNDECIDED = track
    campad.ANCHOR_ONE = "tip"
    campad.SPREAD_REF = ref
    campad.OFFSET_FILTER = off
    campad.OFFSET_RENORM = renorm
    eng = campad.GestureEngine(ASPECT)
    if nofilter:
        class _Plain:
            def __init__(self, **_kw):
                pass

            def reset(self):
                pass

            def __call__(self, x, t):
                return x
        eng.filt = [(_Plain(), _Plain()) for _ in range(campad.MAX_CONTACTS)]
        eng.off_filt = [(_Plain(), _Plain()) for _ in range(campad.MAX_CONTACTS)]
        eng.anchor_filt = (_Plain(), _Plain())
    rows = []
    for i, t in enumerate(data["ts"]):
        frame_lm = None if not data["det"][i] else [(float(x), float(y))
                                                    for x, y in data["lm"][i]]
        contacts, click, _info = eng.update(frame_lm, t)
        cen = None
        if contacts:
            cen = (sum(c[0] for c in contacts) / len(contacts),
                   sum(c[1] for c in contacts) / len(contacts))
        anchor = None
        if frame_lm is not None:
            mp = [campad.to_uv(frame_lm[m]) for m in campad.MCPS]
            anchor = campad.to_pad(sum(u for u, _v in mp) / 4.0,
                                   sum(v for _u, v in mp) / 4.0)
        rows.append(dict(t=t, n=len(contacts), click=bool(click), cen=cen,
                         pts=[(float(a), float(b)) for a, b in contacts],
                         tips=[campad.to_pad(u, v) for u, v in eng.slot_uv],
                         anchor=anchor,
                         undec=bool(eng.active and eng.cand != eng.active
                                    and eng.cand_frames < campad.STABLE_FRAMES)))
    return rows


def mm(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1]) / RES if a and b else None


def metrics(rows):
    usual, spikes, excess, ptr, jumps1, changes = [], [], [], [], [], 0
    for k, (a, b) in enumerate(zip(rows, rows[1:])):
        same = a["n"] == b["n"]
        if a["n"] >= 2 and same:
            d = mm(a["cen"], b["cen"])
            if d is not None:
                usual.append(d)
        if a["n"] != b["n"]:
            changes += 1
            if a["n"] >= 2 and b["n"] >= 2:
                d = mm(a["cen"], b["cen"])
                if d is not None:
                    spikes.append(d)
                    # local speed: the frames just either side of the change, so a
                    # genuine fast swipe is not counted as an injected jump
                    nb = [mm(rows[k - 1]["cen"], rows[k]["cen"]) if k else None,
                          mm(rows[k + 1]["cen"], rows[k + 2]["cen"])
                          if k + 2 < len(rows) else None]
                    nb = [x for x in nb if x is not None]
                    if nb and max(nb) > 0:
                        excess.append(d / max(nb))
        if a["n"] == 1 and b["n"] == 1:
            d = mm(a["pts"][0], b["pts"][0])
            if d is not None:
                ptr.append(d)
        if a["n"] == 1 and b["n"] != 1:
            d = mm(a["pts"][0], b["cen"] if b["cen"] else None)
            if d is not None:
                jumps1.append(d)
    return dict(usual=usual, spikes=spikes, excess=excess, ptr=ptr, jumps1=jumps1,
                changes=changes)


def pct(vals, q):
    return float(np.percentile(vals, q)) if vals else float("nan")


def geometry(runs):
    """Spacing vs SPREAD_GAIN x tip spacing, and the motion floor set by the palm.

    Every mean-offset rule emits anchor + gain*(tip_i - mean), so the distance between
    contacts i and j is gain*|tip_i - tip_j| whatever the reference is: pinch scale,
    which libinput reads from touches[0] to touches[1], cannot change. Anything left
    is the one-euro filter acting on each contact separately.
    """
    m = campad.PAD_MARGIN
    lo_x, hi_x = m * (campad.PAD_W - 1), (1 - m) * (campad.PAD_W - 1)
    lo_y, hi_y = m * (campad.PAD_H - 1), (1 - m) * (campad.PAD_H - 1)

    def at_edge(pts):
        # the group parked against the pad margin: positions stall there, so those
        # frames are counted rather than silently averaged in
        return any(x <= lo_x + 1 or x >= hi_x - 1 or y <= lo_y + 1 or y >= hi_y - 1
                   for x, y in pts)

    rows = []
    for label, *_rest in VARIANTS + UNFILTERED:
        dev, ancor, nframes, nedge = [], [], 0, 0
        for clip in runs[label]:
            for r in clip:
                if len(r["pts"]) >= 2 and len(r["tips"]) == len(r["pts"]):
                    nframes += 1
                    nedge += at_edge(r["pts"])
                    for i in range(len(r["pts"])):
                        for j in range(i + 1, len(r["pts"])):
                            d = math.hypot(r["pts"][i][0] - r["pts"][j][0],
                                           r["pts"][i][1] - r["pts"][j][1])
                            t = math.hypot(r["tips"][i][0] - r["tips"][j][0],
                                           r["tips"][i][1] - r["tips"][j][1])
                            dev.append(abs(d - campad.SPREAD_GAIN * t) / RES)
            for a, b in zip(clip, clip[1:]):
                if a["n"] >= 2 and b["n"] >= 2 and a["n"] != b["n"]:
                    d = mm(a["anchor"], b["anchor"])
                    if d is not None:
                        ancor.append(d)
        rows.append((label, len(dev), np.median(dev) if dev else float("nan"),
                     pct(dev, 99), 100.0 * nedge / max(nframes, 1), pct(ancor, 95),
                     max(ancor, default=float("nan"))))
    return rows


def main():
    files = (sorted(glob.glob("/tmp/campad_dyn_*.npz"))
             + sorted(glob.glob("/tmp/campad_calib_*.npz")))
    if not files:
        raise SystemExit("no recordings in /tmp")
    data = {f: load(f) for f in files}
    runs = {}
    for label, dec, track, ref, off, ren in VARIANTS:
        runs[label] = [run(data[f], dec, track, ref, off, ren) for f in files]
    for label, dec, track, ref, off, ren in UNFILTERED:
        runs[label] = [run(data[f], dec, track, ref, off, ren, nofilter=True)
                       for f in files]

    print(f"{len(files)} clips, STABLE={campad.STABLE_FRAMES}, "
          f"SPREAD_GAIN={campad.SPREAD_GAIN}, pad {campad.PAD_RES} units/mm\n")
    print(f"{'variant':32s} {'usual p50':>9s} {'p95':>6s} {'spike p95':>9s} {'max':>6s} "
          f"{'ratio':>6s} {'local':>6s} {'n>=2 chg':>8s} {'ptr mm/fr':>9s} {'n=1 jump':>8s}")
    for label, *_rest in VARIANTS + UNFILTERED:
        allm = dict(usual=[], spikes=[], excess=[], ptr=[], jumps1=[], changes=0)
        for r in runs[label]:
            m = metrics(r)
            for k in ("usual", "spikes", "excess", "ptr", "jumps1"):
                allm[k] += m[k]
            allm["changes"] += m["changes"]
        u = allm["usual"]
        up95 = pct(u, 95)
        ratio = max(allm["spikes"], default=0) / up95 if up95 else float("nan")
        print(f"{label:32s} {pct(u, 50):9.2f} {up95:6.2f} {pct(allm['spikes'], 95):9.2f} "
              f"{max(allm['spikes'], default=0):6.2f} {ratio:6.1f} "
              f"{pct(allm['excess'], 95):6.1f} {allm['changes']:8d} "
              f"{np.mean(allm['ptr']) if allm['ptr'] else 0:9.2f} "
              f"{max(allm['jumps1'], default=0):8.2f}")

    print(f"\n{'spacing check':32s} {'pairs':>7s} {'med dev':>8s} {'p99':>7s} "
          f"{'at edge':>8s} {'palm p95':>9s} {'palm max':>8s}   (mm; dev = "
          f"|contact-contact| - {campad.SPREAD_GAIN:.0f} x |tip-tip|)")
    for label, n, med, p99, edge, p95, pmax in geometry(runs):
        print(f"{label:32s} {n:7d} {med:8.3f} {p99:7.2f} {edge:7.1f}% {p95:9.2f} {pmax:8.2f}")
    print("palm p95/max = motion of the palm anchor itself on frames where the count "
          "changes: the floor for any rule that re-centres the contacts on the anchor.")

    print("\ntargets for n>=2: usual p95 <= 1.79 mm (anchor + track) and "
          "max spike <= 2x usual p95.")
    print("pinch scale is set by the distance between touches[0] and [1], so it "
          "follows the spacing column; pinch drift is left out until the phased recording.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
