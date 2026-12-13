#!/usr/bin/env python3
"""Offline comparison of contact-placement rules. No uinput, no camera.

Question: a swipe spike may come from the *centroid* of the contacts moving when the
flagged finger set flickers, not from the hand moving. The centroid is what libinput
tracks, so centre the contacts on the palm (mean of MCPs 5/9/13/17) and let only the
tip *offsets* be spread. This script measures, on the same recordings:

  motion/frame       pointer travel during the count debounce (undecided frames)
  settle jump        contact-0 displacement on the frame the new count is applied
  centroid spike     centroid displacement when the count changes between n>=2 counts
  pinch drift        geometric motion of the placement reference (index tip, or the
                     palm anchor) from 150 ms before the press to the press frame.
                     Raw landmarks: at the press there is often no earlier contact to
                     measure, and this is the quantity the anchor is meant to steady.

Nothing here is written back to disk: the modes are set on the campad module for the
duration of a run, and campad's own defaults stay as they are.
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
PINCH_CLIPS = ("pinchdrag", "pose_pinch")
DRIFT_S = 0.15

VARIANTS = [
    ("current (tip centroid, freeze)", False, False, "tip", "mean"),
    ("anchor, freeze", True, False, "tip", "mean"),
    ("anchor, freeze, offsets from index", True, False, "tip", "index"),
    ("current + track", False, True, "tip", "mean"),
    ("anchor + track", True, True, "tip", "mean"),
    ("anchor + track, offsets from index", True, True, "tip", "index"),
    ("anchor + track, n=1 index MCP", True, True, "mcp", "mean"),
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
    return [dict(ts=[float(x) for x in d["ts"]], lm=d["lm"],
                 det=[bool(x) for x in d["det"]])][0]


def run(data, decouple, track, one, ref):
    campad.ANCHOR_DECOUPLE = decouple
    campad.TRACK_WHILE_UNDECIDED = track
    campad.ANCHOR_ONE = one
    campad.SPREAD_REF = ref
    eng = campad.GestureEngine(ASPECT)
    rows = []
    for i, t in enumerate(data["ts"]):
        frame_lm = None if not data["det"][i] else [(float(x), float(y))
                                                   for x, y in data["lm"][i]]
        contacts, click, _info = eng.update(frame_lm, t)
        cen = None
        if contacts:
            cen = (sum(c[0] for c in contacts) / len(contacts),
                   sum(c[1] for c in contacts) / len(contacts))
        rows.append(dict(t=t, n=len(contacts), click=bool(click),
                         det=data["det"][i], p0=contacts[0] if contacts else None,
                         cen=cen,
                         undec=bool(eng.active and eng.cand != eng.active
                                    and eng.cand_frames < campad.STABLE_FRAMES)))
    return rows


def mm(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1]) / RES if a and b else None


def reference(data, i, kind):
    """Pad position of the placement primitive on frame i (raw, unfiltered)."""
    lm = data["lm"][i]
    if kind == "tip":
        p = lm[campad.TIPS[0]]
    else:
        ps = [lm[m] for m in campad.MCPS]
        p = (sum(x for x, _y in ps) / 4.0, sum(y for _x, y in ps) / 4.0)
    return campad.to_pad(*campad.to_uv((float(p[0]), float(p[1]))))


def pinch_drift(data, t_press, kind):
    idx = [i for i, t in enumerate(data["ts"]) if data["det"][i]]
    if not idx:
        return None
    press = min(idx, key=lambda i: abs(data["ts"][i] - t_press))
    before = [i for i in idx if data["ts"][i] <= data["ts"][press] - DRIFT_S]
    if not before:
        return None
    return mm(reference(data, before[-1], kind), reference(data, press, kind))


def metrics(rows, data, pinch_clip, kind):
    moves, jumps, multi, spikes, normal = [], [], [], [], []
    for a, b in zip(rows, rows[1:]):
        if b["undec"]:
            d = mm(a["p0"], b["p0"])
            if d is not None:
                moves.append(d)
        if a["n"] >= 2 and a["n"] == b["n"] and a["cen"] and b["cen"]:
            normal.append(mm(a["cen"], b["cen"]))   # no count change: hand motion only
        if b["n"] != a["n"]:
            d = mm(a["p0"], b["p0"])
            if d is not None:
                jumps.append(d)
            if a["n"] >= 2 and b["n"] >= 2:
                if d is not None:
                    multi.append(d)
                if a["cen"] and b["cen"]:
                    spikes.append(mm(a["cen"], b["cen"]))
    drift = []
    if pinch_clip:
        first = next((r for r in rows if r["click"]), None)
        if first is not None:
            d = pinch_drift(data, first["t"], kind)
            if d is not None:
                drift.append(d)
    return dict(moves=moves, jumps=jumps, multi=multi, spikes=spikes, drift=drift,
                normal=normal)


def pct(vals, q):
    return float(np.percentile(vals, q)) if vals else float("nan")


def main():
    files = (sorted(glob.glob("/tmp/campad_dyn_*.npz"))
             + sorted(glob.glob("/tmp/campad_calib_*.npz")))
    if not files:
        raise SystemExit("no recordings in /tmp")
    data = {f: load(f) for f in files}

    print(f"{len(files)} clips, DRIFT window {DRIFT_S * 1000:.0f} ms, "
          f"STABLE={campad.STABLE_FRAMES}, SPREAD_GAIN={campad.SPREAD_GAIN}\n")
    print(f"{'variant':38s} {'undec fr':>8s} {'mm/fr':>6s} "
          f"{'jump n>=2 mean':>15s} {'p95':>6s} {'max':>6s} {'n':>3s} "
          f"{'jump all mean':>14s} {'centroid spike':>16s} {'pinch drift':>17s}")
    for label, decouple, track, one, ref in VARIANTS:
        allm = dict(moves=[], jumps=[], multi=[], spikes=[], drift=[], normal=[])
        for f in files:
            m = metrics(run(data[f], decouple, track, one, ref), data[f],
                        name_of(f).rsplit("_r", 1)[0] in PINCH_CLIPS, one)
            for k in ("moves", "jumps", "multi", "spikes", "drift", "normal"):
                allm[k] += m[k]
        mv, dr = allm["moves"], allm["drift"]
        mu = allm["multi"]
        print(f"{label:38s} {len(mv):8d} {np.mean(mv) if mv else 0:6.2f} "
              f"{np.mean(mu) if mu else 0:15.2f} "
              f"{pct(mu, 95):6.2f} {max(mu, default=0):6.2f} {len(mu):3d} "
              f"{np.mean(allm['jumps']) if allm['jumps'] else 0:14.2f} "
              f"{len(allm['spikes']):5d}/{max(allm['spikes'], default=0):7.2f} mm "
              f"(usual p95 {pct(allm['normal'], 95) if allm['normal'] else 0:4.2f}) "
              f"{np.mean(dr) if dr else float('nan'):8.2f}/{max(dr, default=0):6.2f} mm (n={len(dr)})")

    print("\nsettle jump = contact-0 (the pointer) motion on the frame a new count is "
          "applied; the freeze rule parks that motion on one frame by design.")
    print("centroid spike = centroid motion over a count change with n>=2 on both sides, "
          "i.e. what a 3<->4 flicker does to a swipe.")
    print("pinch drift = index tip vs palm anchor motion while the thumb closes "
          "(raw landmarks, 150 ms before the press).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
