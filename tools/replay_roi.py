#!/usr/bin/env python3
"""Offline ROI replay study (pre-registered in trial_criteria.md).

    .venv/bin/python replay_roi.py [live_*.npz ...]

Reads logs that contain raw_lm / raw_accepted.  It reuses campad.pick_hand()
and campad.in_roi() (no copy of the ROI rule) to replay five variants:

  V0  current behaviour (ROI + ROI_SLACK, as logged)
  V1  an already-tracked hand is rejected only if its centre is more than
      0.05 ROI units outside the ROI
  V2  the same with 0.10 ROI units
  V3  the same ROI size shifted down by 0.10 of the frame (V0 rule on the
      shifted ROI; same ROI size, so pad mapping and gain are unchanged)
  V4  the same ROI size shifted down by 0.15 of the frame

V3/V4 shifts were chosen post-hoc from the five Trial v2 logs (see
 trial_criteria.md, 2026-12-19 amendment).
No picker or engine behaviour is changed.  The output is a proposal only.

raw_lm stores only the best raw hand per frame.  Frames with n_hands == 2
are excluded from the replay and reported; two-hand effects cannot be
replayed.  If V0 does not reproduce the logged accepted flags and counts
exactly, the comparison is INVALID and no support is claimed.
"""
import contextlib
import glob
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import campad  # noqa: E402

MARGINS = (0.05, 0.10)          # ROI-normalised units outside the ROI edge
ROI_SHIFTS = (("V3", 0.10), ("V4", 0.15))   # frame-height fractions, downward
JUMP_LIMIT_MM = 5.0
LIFT_WITHIN_FRAMES = 3


class FakePoint:
    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x = float(x)
        self.y = float(y)


class FakeHandedness:
    def __init__(self, score=1.0):
        self.score = float(score)


class FakeResult:
    def __init__(self, lm):
        self.hand_landmarks = [[FakePoint(x, y) for x, y in lm]]
        self.handedness = [[FakeHandedness(1.0)]]


@contextlib.contextmanager
def _slack(value):
    old = campad.ROI_SLACK
    campad.ROI_SLACK = value
    try:
        yield
    finally:
        campad.ROI_SLACK = old


@contextlib.contextmanager
def _roi(value):
    old = campad.ROI
    campad.ROI = value
    try:
        yield
    finally:
        campad.ROI = old


def _margin_to_image_slack(margin):
    """ROI-normalised outside margin -> image-coordinate slack for in_roi()."""
    return margin * (campad.ROI[2] - campad.ROI[0])


def shifted_roi(shift):
    """ROI shifted down by shift (frame-height fraction); same ROI size."""
    return (campad.ROI[0], campad.ROI[1] + shift,
            campad.ROI[2], campad.ROI[3] + shift)


def pick_in_roi(lm, slack=None, roi=None):
    """Run the real campad.pick_hand() with current/given slack and ROI."""
    res = FakeResult(lm)
    with contextlib.ExitStack() as stack:
        if slack is not None:
            stack.enter_context(_slack(slack))
        if roi is not None:
            stack.enter_context(_roi(roi))
        out_lm, hi = campad.pick_hand(res)
    return out_lm is not None and hi is not None


def load(path):
    with np.load(path, allow_pickle=False) as d:
        data = {k: d[k] for k in d.files}
    if "constants" in data:
        try:
            data["constants"] = json.loads(str(data["constants"]))
        except (ValueError, TypeError):
            data["constants"] = {}
    else:
        data["constants"] = {}
    return data


def raw_finite(raw):
    """A frame has a usable raw hand when all 21 (x, y) pairs are finite."""
    return np.isfinite(raw[:, :, 0]).all(axis=1) & np.isfinite(raw[:, :, 1]).all(axis=1)


def replay(data):
    """Return per-variant replay results, or raise ValueError when invalid."""
    for key in ("raw_lm", "raw_accepted", "count"):
        if key not in data:
            raise ValueError("log has no %r (old log, or no raw_lm session yet)" % key)
    raw = data["raw_lm"]
    logged_acc = data["raw_accepted"].astype(bool)
    n_hands = (data["n_hands"].astype(int) if "n_hands" in data
               else np.where(data["det"].astype(bool), 1, 0))
    hand_i = (data["hand_i"].astype(int) if "hand_i" in data
              else np.where(logged_acc, 0, -1))
    finite = raw_finite(raw)
    n = len(raw)
    two_hand = n_hands == 2
    replayable = ~two_hand

    # V0 must reproduce the logged accepted flags on every replayable frame.
    v0 = np.zeros(n, dtype=bool)
    for k in range(n):
        if replayable[k] and finite[k]:
            v0[k] = pick_in_roi([(float(x), float(y)) for x, y in raw[k]])
    mismatches = int(np.sum(v0[replayable] != logged_acc[replayable]))
    if mismatches:
        raise ValueError(
            "V0 replay mismatch: %d of %d replayable frames differ from logged "
            "raw_accepted; comparison INVALID" % (mismatches, int(replayable.sum())))
    # Count check (accepted total on the replayable set).
    acc_replay = int(np.sum(v0[replayable]))
    acc_logged = int(np.sum(logged_acc[replayable]))
    if acc_replay != acc_logged:
        raise ValueError("V0 replay accepted count %d != logged %d; comparison INVALID"
                         % (acc_replay, acc_logged))

    variants = {"V0": v0.copy()}
    for name, margin in zip(("V1", "V2"), MARGINS):
        slack = _margin_to_image_slack(margin)
        out = np.zeros(n, dtype=bool)
        tracked = False
        for k in range(n):
            if not replayable[k]:
                out[k] = bool(hand_i[k] >= 0)
                continue
            if not finite[k]:
                out[k] = False
                tracked = False
                continue
            lm = [(float(x), float(y)) for x, y in raw[k]]
            if tracked:
                ok = pick_in_roi(lm, slack=slack)
            else:
                ok = pick_in_roi(lm)
            out[k] = ok
            if ok:
                tracked = True
            # A rejected but detected hand stays tracked (drift out and back).
        variants[name] = out
    for name, shift in ROI_SHIFTS:
        roi_shift = shifted_roi(shift)
        out = np.zeros(n, dtype=bool)
        for k in range(n):
            if not replayable[k]:
                out[k] = bool(hand_i[k] >= 0)
                continue
            if not finite[k]:
                out[k] = False
                continue
            lm = [(float(x), float(y)) for x, y in raw[k]]
            out[k] = pick_in_roi(lm, roi=roi_shift)
        variants[name] = out

    # Accepted flags for excluded (two-hand) frames stay as logged: use hand_i.
    accepted = {}
    for name, flags in variants.items():
        acc = flags.copy()
        acc[two_hand] = hand_i[two_hand] >= 0
        accepted[name] = acc
    return dict(raw=raw, finite=finite, n_hands=n_hands, hand_i=hand_i,
                logged_acc=logged_acc, two_hand=two_hand,
                replayable=replayable, variants=variants, accepted=accepted,
                mismatches=mismatches, acc_replay=acc_replay,
                acc_logged=acc_logged)


def _centroid(contacts_row, res_mm):
    pts = [(float(x), float(y)) for x, y in contacts_row
           if np.isfinite(x) and np.isfinite(y)]
    if not pts:
        return None
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    return cx / res_mm, cy / res_mm


def _contact_frame(data, k):
    if k < 0 or int(data["count"][k]) <= 0:
        return None
    if "contacts" not in data:
        return None
    return _centroid(data["contacts"][k], campad.PAD_RES)


def metrics(data, accepted):
    """Replay measurements for one accepted-flag vector."""
    count = data["count"].astype(int)
    n = len(count)
    n_hands = (data["n_hands"].astype(int) if "n_hands" in data
               else np.where(data["det"].astype(bool), 1, 0))
    hand_i = (data["hand_i"].astype(int) if "hand_i" in data
              else np.where(data["raw_accepted"].astype(bool), 0, -1))
    rejected = (n_hands > 0) & ~accepted
    # longest run of consecutive rejected frames
    longest = cur = 0
    for k in range(n):
        if rejected[k]:
            cur += 1
            longest = max(longest, cur)
        else:
            cur = 0
    # contact lifts (count > 0 -> 0) within 3 frames after a rejection
    lifts = 0
    for j in range(1, n):
        if count[j - 1] > 0 and count[j] == 0:
            if any(rejected[k] for k in range(max(0, j - LIFT_WITHIN_FRAMES), j + 1)):
                lifts += 1
    # re-acceptance: accepted now, rejected (detected) on the previous frame
    jumps = []
    reaccept = 0
    for k in range(1, n):
        if accepted[k] and rejected[k - 1]:
            reaccept += 1
            a = None
            for m in range(k - 1, -1, -1):
                a = _contact_frame(data, m)
                if a is not None:
                    break
            b = None
            for m in range(k, n):
                b = _contact_frame(data, m)
                if b is not None:
                    break
            if a is not None and b is not None:
                jumps.append(float(np.hypot(b[0] - a[0], b[1] - a[1])))
    return dict(rejected=int(rejected.sum()), longest=longest, lifts=lifts,
                reaccept=reaccept, jumps=jumps,
                jump_max=max(jumps) if jumps else None)


def evaluate(data):
    r = replay(data)
    accepted = r["accepted"]
    v0 = metrics(data, accepted["V0"])
    rows = {}
    names = ("V0", "V1", "V2") + tuple(n for n, _ in ROI_SHIFTS)
    for name in names:
        m = metrics(data, accepted[name])
        m["recovered"] = int(np.sum(accepted[name] & ~accepted["V0"]))
        if v0["lifts"] > 0:
            m["removed_frac"] = (v0["lifts"] - m["lifts"]) / float(v0["lifts"])
        else:
            m["removed_frac"] = None
        jump_ok = (m["reaccept"] == 0
                   or (m["jump_max"] is not None and m["jump_max"] <= JUMP_LIMIT_MM))
        m["jump_ok"] = jump_ok
        m["supported"] = bool(
            name != "V0" and v0["lifts"] > 0
            and m["removed_frac"] is not None and m["removed_frac"] >= 0.5
            and jump_ok)
        rows[name] = m
    return dict(replay=r, rows=rows)


def report(path, ev):
    r = ev["replay"]
    rows = ev["rows"]
    out = []
    out.append("ROI replay (offline, pre-registered study): %s" % path)
    out.append("  frames %d  replayable %d  two-hand frames excluded %d"
               % (len(r["raw"]), int(r["replayable"].sum()), int(r["two_hand"].sum())))
    out.append("  validity: V0 mismatches %d; accepted count replay %d vs logged %d (%s)"
               % (r["mismatches"], r["acc_replay"], r["acc_logged"],
                  "VALID" if r["mismatches"] == 0 and r["acc_replay"] == r["acc_logged"]
                  else "INVALID"))
    out.append("  logged rejected frames (n_hands > 0, hand_i = -1): %d"
               % int(np.sum((r["n_hands"] > 0) & (r["hand_i"] < 0))))
    out.append("  variant  rejected longest_run lifts_after_rej removed_frac "
               "recovered reaccept jump_max_mm jump_ok supported")
    for name in ("V0", "V1", "V2") + tuple(n for n, _ in ROI_SHIFTS):
        m = rows[name]
        jm = "-" if m["jump_max"] is None else "%.2f" % m["jump_max"]
        rf = "-" if m["removed_frac"] is None else "%.0f%%" % (100.0 * m["removed_frac"])
        out.append("  %-7s %8d %11d %15d %12s %9d %8d %11s %7s %s"
                   % (name, m["rejected"], m["longest"], m["lifts"], rf,
                      m["recovered"], m["reaccept"], jm,
                      "yes" if m["jump_ok"] else "no",
                      "YES" if m["supported"] else "no"))
    out.append("  rule: supported = removes >= 50%% of rejection-caused contact lifts and "
               "no measured re-acceptance pointer jump > %.1f mm." % JUMP_LIMIT_MM)
    out.append("  V3/V4 = V0 rule on the ROI shifted down 0.10/0.15 of the frame "
               "(same ROI size, gain unchanged; post-hoc values from the five Trial v2 logs).")
    out.append("  NOTE: raw_lm holds only the best raw hand per frame; two-hand effects "
               "cannot be replayed. Proposal only; nothing adopted.")
    return "\n".join(out)


def main(argv):
    paths = [a for a in argv[1:] if not a.startswith("-")]
    if not paths:
        rec = os.path.join(os.path.expanduser("~/.local/share/campad"), "recordings")
        cand = glob.glob(os.path.join(rec, "live_*.npz"))
        cand = [p for p in cand if not p.endswith("_partial.npz")]
        if not cand:
            print("no live log found", file=sys.stderr)
            return 2
        paths = [max(cand, key=os.path.getmtime)]
    rc = 0
    for path in paths:
        if not os.path.exists(path):
            print("file not found: %s" % path, file=sys.stderr)
            rc = 2
            continue
        try:
            ev = evaluate(load(path))
        except ValueError as exc:
            print("%s: %s" % (path, exc))
            rc = 2
            continue
        print(report(path, ev))
    return rc


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
