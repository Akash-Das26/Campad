#!/usr/bin/env python3
"""Offline evaluator for campad recordings. No uinput, no camera.

    python eval_offline.py            # per-clip table
    python eval_offline.py --split    # extra fit (r1,r2) vs holdout (r3) rows

Definitions (identical for every run so before/after is comparable):
  in-gesture frames  phased clips: only the MOVE and HOLD phases. Old flat clips:
                     detected frames minus the first 0.30 s and last 0.25 s.
  lift latency       only between frames that are consecutive *detected* frames. A
                     drop separated by an undetected frame is counted in "gap" and
                     left out of p50/p95: with no landmarks in between, the gap is
                     not a delay the engine chose, it is the camera tracker.
  @intended          share of in-gesture frames whose count equals the label.
  @stable            share of frames where the strict estimate has said "intended"
                     for 3 frames running: this is self-consistency, not accuracy,
                     because a clip can hold the wrong pose throughout.
  count changes      applied-contact-count changes inside that window.
  false press        a pinch press in a clip whose gesture never intends a pinch.
  tap-like contact   contact sequence shorter than 180 ms, travel < 1.5 mm, no press.
  stray press        non-pinch clip: any press. Pinch clip: any press after the first
                     release (the intended release).
  re-press within 1 s (double click or broken drag)
                     release then re-press within 1 s while the hand stays tracked
                     (no dropout of LOST_FRAMES or more between them).
  end down           the click is still pressed on the last detected frame.
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import campad  # noqa: E402

ASPECT = campad.CAM_W / campad.CAM_H
LEAD, TAIL = 0.30, 0.25
TAP_S, TAP_MM = 0.18, 1.5
STABLE = campad.STABLE_FRAMES

INTENDED = {
    "swipe3_left": 3, "swipe3_right": 3, "swipe4_left": 4,
    "scroll2_up": 2, "scroll2_down": 2, "spread2": 2, "pinchdrag": 1,
    "pose_fist": 0, "pose_index": 1, "pose_two": 2, "pose_three": 3,
    "pose_four": 4, "pose_pinch": 1, "pose_out": 0,
}
PINCH_CLIPS = {"pinchdrag", "pose_pinch"}
REASONS = ["no_fingers_extended", "undecided_hold", "other_empty", "hand_missing"]


class Tracer(campad.GestureEngine):
    """Real engine plus the state needed to name why a frame emitted nothing."""

    def update(self, lm, t):
        out = super().update(lm, t)
        self.last_reason = self._reason(lm, out[0])
        return out

    def _reason(self, lm, contacts):
        if contacts:
            return None
        if lm is None:
            return "hand_missing"
        _r, flags, _p = self.dbg          # do not call _analyse: it advances hysteresis
        want = 1 if self.pinched else sum(flags)
        if want == 0:
            return "no_fingers_extended"
        if self.active == 0 and self.cand_frames < STABLE:
            return "undecided_hold"
        return "other_empty"


def clip_name(path):
    name = os.path.basename(path).replace(".npz", "")
    if name.startswith("campad_dyn_"):
        name = name[len("campad_dyn_"):]
    elif name.startswith("campad_calib_"):
        name = "pose_" + name[len("campad_calib_"):]
    # key clips by folder so that same-named clips from different sets stay apart
    folder = os.path.basename(os.path.dirname(path))
    if folder.startswith("set_"):
        return folder + "/" + name
    return name


def clip_base(name):
    """Clip name without its folder and rep suffix (for INTENDED lookup)."""
    return name.split("/")[-1].rsplit("_r", 1)[0]


def tight_count(lm):
    """Strict, independent pose estimate: 0..4 confidently straight fingers.

    Used only to decide whether the hand is actually holding the intended pose, so
    the engine is not graded on frames where the pose is still forming.
    """
    pts = [(x * ASPECT, y) for x, y in lm]
    wrist = pts[0]
    n = 0
    for mcp, pip, dip, tip in zip(campad.MCPS, campad.PIPS, campad.DIPS, campad.TIPS):
        a = campad.bend(pts[mcp], pts[pip], pts[dip])
        r = np.hypot(pts[tip][0] - wrist[0], pts[tip][1] - wrist[1]) / max(
            np.hypot(pts[pip][0] - wrist[0], pts[pip][1] - wrist[1]), 1e-6)
        n += 1 if (a < 18.0 and r > 1.05) else 0
    return n


def run_clip(path):
    d = np.load(path)
    ts, lm, det = d["ts"], d["lm"], d["det"]
    pnames = [str(x) for x in d["phase_names"]] if "phase_names" in d.files else None
    phase = d["phase"] if "phase" in d.files else None
    eng = Tracer(ASPECT)
    rec = []
    for i in range(len(ts)):
        frame_lm = None if not det[i] else [(float(x), float(y)) for x, y in lm[i]]
        contacts, click, _info = eng.update(frame_lm, float(ts[i]))
        rec.append(dict(t=float(ts[i]), n=len(contacts), click=bool(click),
                        det=bool(det[i]), reason=eng.last_reason,
                        pname=(pnames[int(phase[i])]
                               if pnames is not None and phase is not None else None),
                        ref=None if frame_lm is None else tight_count(frame_lm),
                        pos=contacts[0] if contacts else None))
    return clip_name(path), rec


def walk(rec):
    """Yield (index, record) for detected frames, as one continuous timeline."""
    return [(i, r) for i, r in enumerate(rec) if r["det"]]


def analyse(name, rec, intended):
    pairs = walk(rec)
    det_all = pairs
    det = [r for _i, r in pairs]
    if any(r["pname"] for _i, r in pairs):
        inside = [(i, r) for i, r in pairs if r["pname"] in ("MOVE", "HOLD")] or pairs
    else:
        t_end = det[-1]["t"] if det else 0.0
        inside = [(i, r) for i, r in pairs if LEAD <= r["t"] <= t_end - TAIL] or pairs
    ok = sum(1 for _i, r in inside if r["n"] == intended)
    changes = sum(1 for a, b in zip(inside, inside[1:]) if a[1]["n"] != b[1]["n"])
    # settled frames: the strict estimate has said "intended" for 3 frames running
    settled = []
    run = 0
    for _i, r in inside:
        run = run + 1 if r["ref"] == intended else 0
        if run >= 3:
            settled.append(r)
    settled_ok = sum(1 for r in settled if r["n"] == intended)

    # lift latency: for every count drop, how long after the hand really left the
    # pose did the pad lift the contact? Only pairs with no undetected frame between
    # them are timed, so a tracking dropout cannot masquerade as the engine waiting.
    lifts, lift_gaps = [], 0
    for k in range(1, len(inside)):
        a, b = inside[k - 1][1]["n"], inside[k][1]["n"]
        if b < a:
            last_high = None
            for j in range(k - 1, -1, -1):
                ref = inside[j][1]["ref"]
                if ref is not None and ref >= a:
                    last_high = j
                    break
            if last_high is None:
                continue
            gap = any(not rec[m]["det"]
                      for m in range(inside[last_high][0], inside[k][0]))
            if gap:
                lift_gaps += 1
            else:
                lifts.append(inside[k][1]["t"] - inside[last_high][1]["t"])

    presses, releases, prev = [], [], False
    ev = []                       # (t, "press"|"release", record index), detected frames
    for i, r in det_all:
        if r["click"] and not prev:
            presses.append(r["t"])
            ev.append((r["t"], "press", i))
        elif prev and not r["click"]:
            releases.append(r["t"])
            ev.append((r["t"], "release", i))
        prev = r["click"]
    end_down = bool(det and det[-1]["click"])

    seqs, cur = [], None
    for r in det:
        if r["n"] > 0:
            if cur is None:
                cur = dict(t0=r["t"], p0=None, moved=0.0, pinch=False)
            if r["pos"] is not None:
                x, y = r["pos"]
                if cur["p0"] is None:
                    cur["p0"] = (x, y)
                else:
                    cur["moved"] = max(cur["moved"],
                                        float(np.hypot(x - cur["p0"][0], y - cur["p0"][1])))
            cur["pinch"] = cur["pinch"] or r["click"]
        elif cur is not None:
            cur["dur"] = r["t"] - cur["t0"]
            seqs.append(cur)
            cur = None
    # a sequence still touching down when the clip ends has no observed lift, so it
    # cannot be graded as a tap (its duration is unknown, not zero)
    taps = [s for s in seqs if s["dur"] < TAP_S and s["moved"] < TAP_MM * campad.PAD_RES
            and not s["pinch"]]

    hist = {k: 0 for k in REASONS}
    for r in det:
        if r["n"] == 0 and r["reason"] in hist:
            hist[r["reason"]] += 1
    base = clip_base(name)
    pinch_clip = base in PINCH_CLIPS
    false_press = 0 if pinch_clip else len(presses)
    first_release = releases[0] if releases else None
    if pinch_clip:
        stray = sum(1 for tp in presses if first_release is not None and tp > first_release)
    else:
        stray = len(presses)
    # re-press within 1 s (double click or broken drag): release then re-press
    # within 1 s while the hand stays tracked
    broken = 0
    for k in range(1, len(ev)):
        if ev[k - 1][1] == "release" and ev[k][1] == "press" and ev[k][0] - ev[k - 1][0] <= 1.0:
            a, b = ev[k - 1][2], ev[k][2]
            run = longest = 0
            for m in range(a + 1, b):
                run = 0 if rec[m]["det"] else run + 1
                longest = max(longest, run)
            if longest < campad.LOST_FRAMES:
                broken += 1
    return dict(clip=name, frames=len(rec), det=len(det), n_in=len(inside),
                pct=100.0 * ok / max(len(inside), 1), changes=changes,
                n_stable=len(settled),
                pct_stable=100.0 * settled_ok / max(len(settled), 1), lifts=lifts,
                lift_gaps=lift_gaps,
                presses=len(presses), releases=len(releases), false=false_press,
                stray=stray, broken=broken, end_down=int(end_down), taps=len(taps),
                hist=hist)


def use_baseline():
    """Restore the pre-C1 rule (extended iff wrist ratio > 1.18) in-process."""
    def old_analyse(self, lm):
        pts = [(x * self.aspect, y) for x, y in lm]
        wrist = pts[0]
        ratios = [np.hypot(wrist[0] - pts[t][0], wrist[1] - pts[t][1]) / max(
            np.hypot(wrist[0] - pts[p][0], wrist[1] - pts[p][1]), 1e-6)
            for t, p in zip(campad.TIPS, campad.PIPS)]
        flags = [r > 1.18 for r in ratios]
        palm = max(np.hypot(wrist[0] - pts[9][0], wrist[1] - pts[9][1]), 1e-6)
        pinch = np.hypot(pts[4][0] - pts[8][0], pts[4][1] - pts[8][1]) / palm
        return ratios, flags, pinch
    campad.GestureEngine._analyse = old_analyse
    campad.GestureEngine._finger = lambda self, j, r, a: r > 1.18
    del campad.GestureEngine._finger


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", action="store_true")
    ap.add_argument("--baseline", action="store_true")
    args = ap.parse_args()
    if args.baseline:
        use_baseline()

    files = campad.recording_files()
    if not files:
        raise SystemExit(f"no recordings in {campad.REC_DIR} (or the old /tmp globs)")

    rows = []
    for f in files:
        name, rec = run_clip(f)
        base = clip_base(name)
        intended = INTENDED.get(base)
        if intended is None:
            continue
        rows.append(analyse(name, rec, intended))

    print(f"constants: ANGLE_ON={campad.ANGLE_ON} ANGLE_OFF={campad.ANGLE_OFF} "
          f"RATIO_ON={campad.RATIO_FLOOR_ON} IDX_MIN={campad.IDX_MIN} "
          f"PINCH_ON={campad.PINCH_ON} PINCH_OFF={campad.PINCH_OFF} "
          f"STABLE={campad.STABLE_FRAMES} LOST={campad.LOST_FRAMES}")
    print(f"in-gesture = MOVE+HOLD phases for phased clips, else detected frames "
          f"minus {LEAD}s / {TAIL}s; tap-like < {TAP_S * 1000:.0f} ms and < {TAP_MM} mm\n")
    print(f"{'clip (folder/name)':36s} {'fr':>4s} {'det':>4s} {'ing':>4s} {'@exp%':>6s} {'set':>4s} "
          f"{'@stab%':>6s} {'chg':>4s} {'prs':>4s} {'fals':>5s} {'tap':>4s} | "
          f"{'rel':>3s} {'str':>3s} {'brk':>3s} {'end':>3s}  reasons")
    for r in rows:
        h = " ".join(f"{k[:4]}={v}" for k, v in r["hist"].items() if v)
        print(f"{r['clip']:36s} {r['frames']:4d} {r['det']:4d} {r['n_in']:4d} "
              f"{r['pct']:6.0f} {r['n_stable']:4d} {r['pct_stable']:6.0f} "
              f"{r['changes']:4d} {r['presses']:4d} {r['false']:5d} "
              f"{r['taps']:4d} | {r['releases']:3d} {r['stray']:3d} {r['broken']:3d} "
              f"{r['end_down']:3d}  {h}")

    def agg(sel):
        s = [r for r in rows if sel(r["clip"])]
        if not s:
            return None
        w = sum(r["n_in"] for r in s)
        ws = sum(r["n_stable"] for r in s)
        lifts = [d for r in s for d in r["lifts"]]
        return dict(n=len(s), pct=sum(r["pct"] * r["n_in"] for r in s) / max(w, 1),
                    setpct=sum(r["pct_stable"] * r["n_stable"] for r in s) / max(ws, 1),
                    chg=float(np.mean([r["changes"] for r in s])),
                    false=sum(r["false"] for r in s), taps=sum(r["taps"] for r in s),
                    presses=sum(r["presses"] for r in s),
                    releases=sum(r["releases"] for r in s),
                    stray=sum(r["stray"] for r in s),
                    broken=sum(r["broken"] for r in s),
                    end_down=sum(r["end_down"] for r in s),
                    lift_gap=sum(r["lift_gaps"] for r in s),
                    lift50=1000 * float(np.median(lifts)) if lifts else float("nan"),
                    lift95=1000 * float(np.percentile(lifts, 95)) if lifts else float("nan"))

    print(f"\n{'group':22s} {'clips':>5s} {'@exp%':>6s} {'@stab%':>6s} {'chg/clip':>8s} "
          f"{'false':>5s} {'taps':>4s} {'presses':>7s} {'lift ms p50/p95':>15s} {'gap':>4s}")
    print("(lift latency is timed only between consecutive detected frames; drops with a "
          "tracking gap in between are counted under gap and excluded)")
    print("press accounting (old columns: false/taps/presses; new: rel=releases, "
          "str=stray presses, brk=re-press within 1 s (double click or broken drag), "
          "end=press still down at clip end)")
    groups = [("all", lambda c: True)]
    if args.split:
        groups = [("fit (r1+r2)", lambda c: c.endswith(("_r1", "_r2"))),
                  ("holdout (r3)", lambda c: c.endswith("_r3")),
                  ("all", lambda c: True)]
    for label, sel in groups:
        a = agg(sel)
        if a:
            lift = (f"{a['lift50']:7.0f}/{a['lift95']:.0f}" if a["lift50"] == a["lift50"]
                    else "              -")
            print(f"{label:22s} {a['n']:5d} {a['pct']:6.0f} {a['setpct']:6.0f} "
                  f"{a['chg']:8.1f} {a['false']:5d} {a['taps']:4d} {a['presses']:7d} "
                  f"{lift:>15s} {a['lift_gap']:4d} | rel={a['releases']} str={a['stray']} "
                  f"brk={a['broken']} end={a['end_down']}")

    print("\nper gesture (@exp% by rep):")
    for gesture in INTENDED:
        sel = [r for r in rows if clip_base(r["clip"]) == gesture]
        if sel:
            parts = []
            for r in sel:
                if "/" in r["clip"]:
                    folder, nm = r["clip"].split("/", 1)
                    tag = f"{folder.replace('set_', '')}/{nm.rsplit('_r', 1)[-1]}"
                else:
                    tag = r["clip"].rsplit("_r", 1)[-1]
                parts.append(f"{tag}:{r['pct']:.0f}%")
            print(f"  {gesture:14s} " + " | ".join(parts))


if __name__ == "__main__":
    main()
