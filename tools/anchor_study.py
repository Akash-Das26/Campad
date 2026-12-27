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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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

# Rigid-body model: filter only the palm anchor; contacts are anchor + zero-mean
# offsets of the selected tips. A = offsets raw (spacing = gain x tip spacing),
# B = offsets through ONE shared one-euro state, reset for all contacts when the
# finger count changes. Compared against the current rule (tip centroid, one
# filter per contact).
RIGID = [
    ("current rule (tip centroid)", dict(decouple=False, track=False, ref="mean",
                                         off=None, renorm=False, rigid="off")),
    ("rigid A (anchor only, raw offsets)", dict(rigid="A")),
    ("rigid B (anchor + shared offset filter)", dict(rigid="B")),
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
    pnames = [str(x) for x in d["phase_names"]] if "phase_names" in d.files else None
    phase = [int(x) for x in d["phase"]] if "phase" in d.files else None
    return dict(ts=[float(x) for x in d["ts"]], lm=d["lm"],
                det=[bool(x) for x in d["det"]], phase=phase, phase_names=pnames)


def discover():
    """All clips as (key, data): recordings plus each pose of every guided run."""
    items = [(name_of(f), load(f)) for f in campad.recording_files()]
    for g in sorted(glob.glob(os.path.join(campad.REC_DIR, "guided_*", "frames.npz"))):
        try:
            z = np.load(g, allow_pickle=False)
        except Exception:                         # noqa: BLE001 - not a guided file
            continue
        if "pose_ix" not in z.files:
            continue
        tag = os.path.basename(os.path.dirname(g))
        for i in sorted(set(int(x) for x in z["pose_ix"].tolist())):
            m = z["pose_ix"] == i
            items.append((f"{tag}_p{i}", dict(
                ts=[float(x) for x in z["t"][m]], lm=z["lm"][m],
                det=[True] * int(m.sum()), phase=None, phase_names=None)))
    return items


def run(data, decouple=False, track=False, ref="mean", off=None, renorm=False,
        nofilter=False, rigid="off"):
    campad.ANCHOR_DECOUPLE = decouple
    campad.TRACK_WHILE_UNDECIDED = track
    campad.ANCHOR_ONE = "tip"
    campad.SPREAD_REF = ref
    campad.OFFSET_FILTER = off
    campad.OFFSET_RENORM = renorm
    campad.RIGID_BODY = rigid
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
        pnames = data.get("phase_names")
        pname = (pnames[int(data["phase"][i])]
                 if pnames and data.get("phase") is not None else None)
        rows.append(dict(t=t, n=len(contacts), click=bool(click), cen=cen,
                         pts=[(float(a), float(b)) for a, b in contacts],
                         tips=[campad.to_pad(u, v) for u, v in eng.slot_uv],
                         anchor=anchor, pname=pname,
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



def _rigid_metrics(clips):
    """clips: list of (key, rows) for one variant. Returns the rigid-model table row."""
    usual, spikes = [], []
    dev, noise_rel, noise_std = [], [], []
    spread = []
    gain = campad.SPREAD_GAIN
    for key, rows in clips:
        phased = any(r["pname"] for r in rows)
        win = [r for r in rows if r["pname"] in ("MOVE", "HOLD")] if phased else rows

        for a, b in zip(win, win[1:]):
            same = a["n"] == b["n"]
            if a["n"] >= 2 and same:
                d = mm(a["cen"], b["cen"])
                if d is not None:
                    usual.append(d)
            if a["n"] != b["n"] and a["n"] >= 2 and b["n"] >= 2:
                d = mm(a["cen"], b["cen"])
                if d is not None:
                    spikes.append(d)
            if a["n"] >= 2 and same and len(a["pts"]) == a["n"] and len(a["tips"]) == a["n"]:
                for i in range(a["n"]):
                    for j in range(i + 1, a["n"]):
                        dc = math.hypot(a["pts"][i][0] - a["pts"][j][0],
                                        a["pts"][i][1] - a["pts"][j][1])
                        dt = math.hypot(a["tips"][i][0] - a["tips"][j][0],
                                        a["tips"][i][1] - a["tips"][j][1])
                        dev.append(abs(dc - gain * dt) / RES)
        # spacing noise: constant-n segments (>= 10 frames); HOLD only when phases exist
        hold_rows = ([r for r in win if r["pname"] == "HOLD"] if phased else win)
        segs, cur = [], []
        for r in hold_rows:
            if cur and r["n"] != cur[-1]["n"]:
                segs.append(cur)
                cur = []
            cur.append(r)
        if cur:
            segs.append(cur)
        for seg in segs:
            if len(seg) < 10 or seg[0]["n"] < 2 or seg[0]["n"] != seg[-1]["n"]:
                continue
            n = seg[0]["n"]
            if not all(len(r["pts"]) == n and len(r["tips"]) == n for r in seg):
                continue
            for i in range(n):
                for j in range(i + 1, n):
                    ds = [math.hypot(r["pts"][i][0] - r["pts"][j][0],
                                     r["pts"][i][1] - r["pts"][j][1]) for r in seg]
                    noise_rel.append(float(np.std(ds)))
                    noise_std.append(float(np.std(np.array(ds) / RES)))
        if "spread2" in key:
            for r in win:
                if r["n"] >= 2 and len(r["tips"]) == r["n"] and len(r["pts"]) == r["n"]:
                    dc = math.hypot(r["pts"][0][0] - r["pts"][1][0],
                                    r["pts"][0][1] - r["pts"][1][1]) / RES
                    dt = math.hypot(r["tips"][0][0] - r["tips"][1][0],
                                    r["tips"][0][1] - r["tips"][1][1]) / RES
                    want = gain * dt
                    if want > 1e-6:
                        spread.append(abs(dc - want) / want * 100.0)
    u = usual
    up95 = pct(u, 95)
    return dict(usual=u, spikes=spikes, dev=dev, noise=noise_std, spread=spread,
                up95=up95, ratio=(max(spikes, default=0) / up95 if up95 else float("nan")))


def rigid_table(items, runs_by_label):
    print(f"\nrigid-body model (mm; spacing err = |contact-contact| - {campad.SPREAD_GAIN:.0f} x "
          f"|tip-tip| on steady frames; noise = std of a pairwise distance inside a steady "
          f"hold; spread2 = pinch-scale error 0-1 vs gain x tip spacing)")
    print(f"{'rule':32s} {'usual p50':>9s} {'p95':>6s} {'spike p95':>9s} {'max':>6s} "
          f"{'ratio':>6s} {'sp err med':>10s} {'p99':>7s} {'noise med':>9s} {'p95':>6s} "
          f"{'spread2':>9s} {'med%':>6s} {'max%':>6s}")
    for label, *_r in RIGID:
        clips = list(zip([k for k, _d in items], runs_by_label[label]))
        m = _rigid_metrics(clips)
        sp = m["spread"]
        if sp:
            sp_txt = f"{len(sp):9d} {np.median(sp):6.2f} {max(sp):6.2f}"
        else:
            sp_txt = f"{'no clips':>9s} {'-':>6s} {'-':>6s}"
        print(f"{label:32s} {pct(m['usual'], 50):9.2f} {m['up95']:6.2f} "
              f"{pct(m['spikes'], 95):9.2f} {max(m['spikes'], default=0):6.2f} {m['ratio']:6.1f} "
              f"{np.median(m['dev']) if m['dev'] else float('nan'):10.3f} {pct(m['dev'], 99):7.2f} "
              f"{pct(m['noise'], 50):9.3f} {pct(m['noise'], 95):6.3f} {sp_txt}")
    if not any("spread2" in k for k, _d in items):
        print("spread2 clips are not recorded yet; that column fills in after the phased recording.")


def main():
    items = discover()
    if not items:
        raise SystemExit(f"no recordings in {campad.REC_DIR} (or the old /tmp globs)")
    files = [k for k, _d in items]
    data = {k: d for k, d in items}
    runs = {}
    for label, dec, track, ref, off, ren in VARIANTS:
        runs[label] = [run(data[f], dec, track, ref, off, ren) for f in files]
    for label, dec, track, ref, off, ren in UNFILTERED:
        runs[label] = [run(data[f], dec, track, ref, off, ren, nofilter=True)
                       for f in files]
    rigid_runs = {}
    for label, kw in RIGID:
        kw = dict(kw)
        rigid_runs[label] = [run(data[f], **kw) for f in files]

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

    rigid_table(items, rigid_runs)

    print("\ntargets for n>=2: usual p95 <= 1.79 mm (anchor + track) and "
          "max spike <= 2x usual p95.")
    print("pinch scale is set by the distance between touches[0] and [1], so it "
          "follows the spacing column; pinch drift is left out until the phased recording.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
