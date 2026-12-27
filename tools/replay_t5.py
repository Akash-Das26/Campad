#!/usr/bin/env python3
"""Offline T5 DOUBLE-CLICK replay: default, R5, PINCH_MIN_HOLD_S, CLICK_FOLLOWS_PINCH.

    .venv/bin/python replay_t5.py <live.npz> --cues <cues.json>

Pre-registered in trial_criteria.md 2026-12-24 22:20 IST. Metrics: presses
versus 2 x N5, pairs (two presses less than 0.6 s apart) versus N5, extra and
missing presses, press durations, per-press pinch trigger ratio. Validity
first: the default replay must reproduce the logged count (capped at --cap),
click and flags exactly. The T5 support rules are applied here; the T1/T2/T4
base rules are applied by replay_min_hold.py and replay_r5_rp3.py. The typed
N5 is not truth. Nothing is adopted automatically.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import campad  # noqa: E402
import replay_armed  # noqa: E402

R5_PINCH_ON = 0.20
MIN_HOLD_VALUES = (0.12, 0.20, 0.30)
CANDIDATES = (("R5", "R5"),) + \
             tuple(("PINCH_MIN_HOLD_S=%.2f" % v, v) for v in MIN_HOLD_VALUES) + \
             (("CLICK_FOLLOWS_PINCH", "CLICK_FOLLOWS_PINCH"),)


def _replay(data, cand=None, cap=2, engine_factory=None):
    old = (campad.PINCH_ON, campad.PINCH_RELEASE_FRAMES,
           campad.PINCH_MIN_HOLD_S, campad.CLICK_FOLLOWS_PINCH,
           campad.PINCH_ARMED_S)
    campad.PINCH_ARMED_S = 0.0
    campad.PINCH_RELEASE_FRAMES = 1
    campad.PINCH_MIN_HOLD_S = 0.0
    campad.CLICK_FOLLOWS_PINCH = False
    if cand == "R5":
        campad.PINCH_ON = R5_PINCH_ON
    elif cand == "CLICK_FOLLOWS_PINCH":
        campad.CLICK_FOLLOWS_PINCH = True
    elif cand is not None and cand.startswith("PINCH_MIN_HOLD_S="):
        campad.PINCH_MIN_HOLD_S = float(cand.split("=", 1)[1])
    try:
        return replay_armed.replay_capture(data, 0.0, cap, engine_factory)
    finally:
        (campad.PINCH_ON, campad.PINCH_RELEASE_FRAMES,
         campad.PINCH_MIN_HOLD_S, campad.CLICK_FOLLOWS_PINCH,
         campad.PINCH_ARMED_S) = old


def evaluate(data, cues_data, cap=2, engine_factory=None):
    d = _replay(data, None, cap, engine_factory)
    val = replay_armed.validity(data, d["count"], d["click"], d["flags"], cap)
    d_t5 = replay_armed.t5_summary(data, cues_data, d["click"], d["pinched"])
    if d_t5 is None:
        return dict(valid=val, has_t5=False, default=None, values=[])
    rows = []
    for label, _cand in CANDIDATES:
        r = _replay(data, label, cap, engine_factory)
        t5 = replay_armed.t5_summary(data, cues_data, r["click"], r["pinched"])
        if label == "CLICK_FOLLOWS_PINCH":
            cond = bool(t5["n_presses"] >= d_t5["n_presses"]
                        and t5["n_pairs"] >= d_t5["n_pairs"])
            rule = "T5 rule: no T5 press lost and pair count not lower"
        else:
            cond = bool(t5["threshold"] is not None
                        and t5["n_presses"] >= t5["threshold"])
            rule = "T5 rule: T5 presses >= 0.90*(2*N5) - 1"
        rows.append(dict(candidate=label, t5=t5, cond=cond, rule=rule,
                         supported=bool(val["valid"] and cond)))
    return dict(valid=val, has_t5=True, default=d_t5, values=rows)


def report(path, ev):
    out = []
    out.append("T5 DOUBLE-CLICK replay: %s" % path)
    v = ev["valid"]
    out.append("  validity at default: count mismatches %d (cap %d), click %d, "
               "flag %d -> %s"
               % (v["m_cnt"], v["cap"], v["m_clk"], v["m_flg"],
                  "VALID" if v["valid"] else "INVALID"))
    if not ev["has_t5"]:
        out.append("  no T5 DOUBLE-CLICK cue in this cue file: nothing to evaluate")
        return "\n".join(out)
    out.append("  T5 default:")
    out.extend(replay_armed.t5_lines(ev["default"], "    "))
    if not v["valid"]:
        out.append("  result: INVALID replay; no claim")
        return "\n".join(out)
    for r in ev["values"]:
        out.append("  %s:" % r["candidate"])
        out.extend(replay_armed.t5_lines(r["t5"], "    "))
        out.append("    %s: %s (T5-only verdict; base rules in the other tools)"
                   % (r["rule"], "yes" if r["cond"] else "no"))
    out.append("  NOTE: N5 is typed, not truth. One session can show no more "
               "than \"worth testing again\"; nothing is adopted automatically.")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Offline T5 DOUBLE-CLICK replay")
    ap.add_argument("live")
    ap.add_argument("--cues", required=True, help="TASKS cue JSON with T5")
    ap.add_argument("--cap", type=int, default=2,
                    help="count cap used by the session (default 2 = safe mode)")
    args = ap.parse_args(argv)
    if not os.path.exists(args.live):
        print("file not found: %s" % args.live, file=sys.stderr)
        return 2
    if not os.path.exists(args.cues):
        print("file not found: %s" % args.cues, file=sys.stderr)
        return 2
    data = replay_armed.load_log(args.live)
    cues_data = replay_armed.load_cues(args.cues)
    ev = evaluate(data, cues_data, cap=args.cap)
    print(report(args.live, ev))
    return 0 if ev["valid"]["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
