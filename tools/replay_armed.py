#!/usr/bin/env python3
"""Offline replay of PINCH_ARMED_S on one live log with a TASKS cue file.

    .venv/bin/python replay_armed.py <live.npz> --cues <cues.json> --seconds 1.0

Pre-registered in trial_criteria.md (2026-12-24 16:44 IST). The rule is
evaluated only by replay and adopted by nobody automatically. Validity first:
at PINCH_ARMED_S = 0 the replay must reproduce the logged click and flags on
every frame and the logged count with count capped at --cap on every frame.
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analyse_live  # noqa: E402
import campad  # noqa: E402

REACTION_S = 2.0
TASKS_TYPES = analyse_live.TASKS_TYPES
T5_TYPE = "T5 DOUBLE-CLICK"
PAIR_GAP_S = 0.6


def load_log(path):
    with np.load(path, allow_pickle=False) as d:
        return {k: d[k] for k in d.files}


def load_cues(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def press_frames(click):
    click = np.asarray(click, bool)
    return np.flatnonzero(click & ~np.r_[False, click[:-1]])


def replay_capture(data, seconds=0.0, cap=2, engine_factory=None):
    """Replay and return count, click, flags and the replayed pinch state."""
    ts = data["ts"].astype(float)
    lm = data["lm"].astype(float) if "lm" in data else np.full((len(ts), 21, 2), np.nan)
    hi = data["hand_i"].astype(int) if "hand_i" in data else np.full(len(ts), -1)
    n = len(ts)
    old = campad.PINCH_ARMED_S
    campad.PINCH_ARMED_S = float(seconds)
    try:
        eng = (engine_factory() if engine_factory
               else campad.GestureEngine(640.0 / 480.0))
        r_cnt = np.zeros(n, dtype=int)
        r_clk = np.zeros(n, dtype=bool)
        r_flg = np.zeros((n, 4), dtype=bool)
        r_pin = np.zeros(n, dtype=bool)
        for k in range(n):
            lmk = ([(float(x), float(y)) for x, y in lm[k]]
                   if hi[k] >= 0 and np.isfinite(lm[k]).all() else None)
            contacts, click, info = eng.update(lmk, float(ts[k]))
            r_cnt[k] = len(contacts)
            r_clk[k] = bool(click)
            fl = info.get("flags") if lmk is not None else None
            r_flg[k] = np.array(fl, bool) if fl else np.zeros(4, bool)
            r_pin[k] = bool(getattr(eng, "pinched", False))
    finally:
        campad.PINCH_ARMED_S = old
    return dict(count=r_cnt, click=r_clk, flags=r_flg, pinched=r_pin)


def replay_engine(data, seconds, cap=2, engine_factory=None):
    r = replay_capture(data, seconds, cap, engine_factory)
    return r["count"], r["click"], r["flags"]


def validity(data, r_cnt, r_clk, r_flg, cap):
    cnt = data["count"].astype(int)
    clk = data["click"].astype(bool)
    flg = data["flags"].astype(bool)
    m_clk = int(np.sum(r_clk != clk))
    m_flg = int(np.sum(np.any(r_flg != flg, axis=1)))
    m_cnt = int(np.sum(np.minimum(r_cnt, cap) != cnt))
    return dict(valid=(m_clk == 0 and m_flg == 0 and m_cnt == 0),
                m_clk=m_clk, m_flg=m_flg, m_cnt=m_cnt, cap=int(cap))


def block_windows(cues_data, started):
    cues = cues_data.get("cues", [])
    out = []
    for i, c in enumerate(cues):
        a = float(c["start"]) - started
        if c.get("type") == T5_TYPE:
            phases = c.get("phases") or []
            if phases:
                a = float(phases[-1]["start"]) - started
        b = float(c["end"]) + REACTION_S - started
        if i + 1 < len(cues):
            b = min(b, float(cues[i + 1]["start"]) - started)
        out.append(dict(cue=c, w0=a, w1=b))
    return out


def t5_block(cues_data, started):
    if not cues_data:
        return None
    for bw in block_windows(cues_data, started):
        if bw["cue"].get("type") == T5_TYPE:
            return bw
    return None


def t5_answer(cues_data):
    for c in (cues_data or {}).get("cues", []):
        if c.get("type") == T5_TYPE:
            ans = c.get("answer") or {}
            if isinstance(ans, dict):
                return ans.get("n"), ans.get("text")
    return None, None


def t5_pairs(ts, presses):
    """Greedy pairs of consecutive presses less than PAIR_GAP_S apart."""
    p = [int(x) for x in presses]
    pairs = []
    i = 0
    while i + 1 < len(p):
        gap = float(ts[p[i + 1]] - ts[p[i]])
        if gap < PAIR_GAP_S:
            pairs.append((p[i], p[i + 1], gap))
            i += 2
        else:
            i += 1
    return pairs


def t5_details(data, ts, click, pinched, presses):
    """Per-press duration (ms) and min pinch trigger ratio for T5 presses."""
    n = len(ts)
    pinch_log = data["pinch"].astype(float) if "pinch" in data else None
    rows = []
    for p in presses:
        p = int(p)
        R = p + 1
        while R < n and click[R]:
            R += 1
        dur = float((ts[R] - ts[p]) * 1000.0) if R < n else None
        L = None
        for j in range(0, p + 1):
            if pinched[j] and (j == 0 or not pinched[j - 1]):
                L = j
        trig = None
        if pinch_log is not None and L is not None:
            vals = []
            if L >= 1 and np.isfinite(pinch_log[L - 1]):
                vals.append(float(pinch_log[L - 1]))
            if np.isfinite(pinch_log[L]):
                vals.append(float(pinch_log[L]))
            if vals:
                trig = min(vals)
        rows.append(dict(p=p, t=float(ts[p]), dur_ms=dur, L=L, min_trig=trig))
    return rows


def t5_summary(data, cues_data, click, pinched):
    """T5 presses, pairs, extra/missing, durations and trigger ratios."""
    started = float(data["started"])
    ts = data["ts"].astype(float)
    blk = t5_block(cues_data, started)
    if blk is None:
        return None
    presses = [int(p) for p in press_frames(click)
               if blk["w0"] <= float(ts[p]) <= blk["w1"]]
    pairs = t5_pairs(ts, presses)
    n5, n5_text = t5_answer(cues_data)
    intended = (2 * n5) if n5 is not None else None
    details = t5_details(data, ts, click, pinched, presses)
    durs = [x["dur_ms"] for x in details if x["dur_ms"] is not None]
    trigs = [x["min_trig"] for x in details if x["min_trig"] is not None]
    extra = max(0, len(presses) - intended) if intended is not None else None
    missing = max(0, intended - len(presses)) if intended is not None else None
    threshold = (0.90 * intended - 1.0) if intended is not None else None
    return dict(block=blk, presses=presses, n_presses=len(presses), pairs=pairs,
                n_pairs=len(pairs), n5=n5, n5_text=n5_text, intended=intended,
                extra=extra, missing=missing, details=details,
                durations=durs, triggers=trigs, threshold=threshold)


def _stat_text(vals, fmt="%.1f"):
    if not vals:
        return "n=0"
    v = sorted(vals)
    p50 = v[len(v) // 2] if len(v) % 2 else 0.5 * (v[len(v) // 2 - 1] + v[len(v) // 2])
    p95 = v[min(len(v) - 1, int(round(0.95 * (len(v) - 1))))]
    return (("n=%d p50=" + fmt + " p95=" + fmt + " min=" + fmt + " max=" + fmt)
            % (len(v), p50, p95, v[0], v[-1]))


def t5_lines(s, indent="    "):
    """Report lines for a T5 summary or []. """
    if s is None:
        return []
    out = []
    if s["n5"] is None:
        n5txt = "no answer (%s)" % s["n5_text"]
    else:
        n5txt = "%d (typed, not truth)" % s["n5"]
    out.append("%sT5 DOUBLE-CLICK: presses %d; N5=%s; intended 2 x N5=%s; "
               "extra=%s missing=%s"
               % (indent, s["n_presses"], n5txt,
                  "n/a" if s["intended"] is None else s["intended"],
                  "n/a" if s["extra"] is None else s["extra"],
                  "n/a" if s["missing"] is None else s["missing"]))
    out.append("%spairs (press gap < 0.6 s)=%d vs N5=%s; press durations ms: %s; "
               "min pinch trigger ratio: %s"
               % (indent, s["n_pairs"],
                  "n/a" if s["n5"] is None else s["n5"],
                  _stat_text(s["durations"], "%.1f"),
                  _stat_text(s["triggers"], "%.4f")))
    per = []
    for d in s["details"]:
        per.append("t=%.3f dur=%s min_trig=%s"
                   % (d["t"], "n/a" if d["dur_ms"] is None
                      else "%.1f" % d["dur_ms"],
                      "n/a" if d["min_trig"] is None
                      else "%.4f" % d["min_trig"]))
    out.append("%sper press: %s" % (indent, "; ".join(per) or "none"))
    return out


def evaluate(data, cues_data, seconds=1.0, cap=2, engine_factory=None):
    started = float(data["started"])
    ts = data["ts"].astype(float)
    # default replay (validity check)
    d_cnt, d_clk, d_flg = replay_engine(data, 0.0, cap, engine_factory)
    val = validity(data, d_cnt, d_clk, d_flg, cap)
    # armed replay
    a_cnt, a_clk, a_flg = replay_engine(data, seconds, cap, engine_factory)
    d_press = press_frames(d_clk)
    a_press = press_frames(a_clk)
    blocks = []
    used_d, used_a = set(), set()
    for bw in block_windows(cues_data, started):
        c = bw["cue"]
        w0, w1 = bw["w0"], bw["w1"]
        dp = []
        for p in d_press:
            if int(p) not in used_d and w0 <= ts[p] <= w1:
                dp.append(float(ts[p]))
                used_d.add(int(p))
        ap = []
        for p in a_press:
            if int(p) not in used_a and w0 <= ts[p] <= w1:
                ap.append(float(ts[p]))
                used_a.add(int(p))
        blocks.append(dict(cue_id=c.get("cue_id"), type=c.get("type"),
                           w0=w0, w1=w1, default=dp, armed=ap))
    by_type = {}
    for b in blocks:
        t = b["type"]
        by_type.setdefault(t, dict(default=0, armed=0))
        by_type[t]["default"] += len(b["default"])
        by_type[t]["armed"] += len(b["armed"])
    t24_def = by_type.get("T2 NO-CLICK", {}).get("default", 0) + by_type.get("T4 REST", {}).get("default", 0)
    t24_arm = by_type.get("T2 NO-CLICK", {}).get("armed", 0) + by_type.get("T4 REST", {}).get("armed", 0)
    removed = t24_def - t24_arm
    removed_frac = (removed / float(t24_def)) if t24_def > 0 else None
    t1_def = by_type.get("T1 CLICK", {}).get("default", 0)
    t1_arm = by_type.get("T1 CLICK", {}).get("armed", 0)
    t1_cue = next((c for c in cues_data.get("cues", [])
                   if c.get("type") == "T1 CLICK"), None)
    ans = (t1_cue or {}).get("answer") or {}
    n_val = ans.get("n") if isinstance(ans, dict) else None
    lost = t1_def - t1_arm
    allowed = max(1.0, 0.10 * n_val) if n_val is not None else None
    cond_a = bool(removed_frac is not None and removed_frac >= 0.80)
    cond_b = bool(n_val is not None and n_val > 0 and lost <= allowed)
    supported = bool(val["valid"] and cond_a and cond_b)
    return dict(valid=val, seconds=seconds, blocks=blocks, by_type=by_type,
                t24_default=t24_def, t24_armed=t24_arm, removed=removed,
                removed_frac=removed_frac, t1_default=t1_def, t1_armed=t1_arm,
                n=n_val, n_text=ans.get("text") if isinstance(ans, dict) else None,
                lost=lost, allowed=allowed, cond_a=cond_a, cond_b=cond_b,
                supported=supported)


def report(path, ev):
    out = []
    out.append("PINCH_ARMED replay: %s" % path)
    v = ev["valid"]
    out.append("  validity at PINCH_ARMED_S=0: count mismatches %d (cap %d), "
               "click mismatches %d, flag mismatches %d -> %s"
               % (v["m_cnt"], v["cap"], v["m_clk"], v["m_flg"],
                  "VALID" if v["valid"] else "INVALID"))
    out.append("  evaluated PINCH_ARMED_S = %.2f s (default 0 = off)" % ev["seconds"])
    if not v["valid"]:
        out.append("  result: INVALID replay; no claim")
        return "\n".join(out)
    for b in ev["blocks"]:
        out.append("  %-12s window %.1f..%.1f s  default presses %d  armed presses %d"
                   % (b["type"], b["w0"], b["w1"], len(b["default"]), len(b["armed"])))
    rf = ("n/a" if ev["removed_frac"] is None else "%.1f%%" % (100.0 * ev["removed_frac"]))
    out.append("  T2+T4 pooled: default %d, armed %d, removed %d (%s); needs >= 80%%: %s"
               % (ev["t24_default"], ev["t24_armed"], ev["removed"], rf,
                  "yes" if ev["cond_a"] else "no"))
    if ev["n"] is None:
        out.append("  T1: N = no answer; lost T1 presses not computable; rule not supported")
    else:
        out.append("  T1: default %d, armed %d, N %d, lost %d, allowed loss %.1f "
                   "(max(1, 0.10*N)); needs lost <= allowed: %s"
                   % (ev["t1_default"], ev["t1_armed"], ev["n"], ev["lost"],
                      ev["allowed"], "yes" if ev["cond_b"] else "no"))
    out.append("  SUPPORTED (pre-registered rule): %s" % ("YES" if ev["supported"] else "no"))
    out.append("  NOTE: one session of about 8 minutes is thin; descriptive only, not proof; "
               "nothing is adopted automatically.")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Offline replay of PINCH_ARMED_S on a TASKS session")
    ap.add_argument("live")
    ap.add_argument("--cues", required=True)
    ap.add_argument("--seconds", type=float, default=1.0,
                    help="PINCH_ARMED_S value to evaluate (default 1.0)")
    ap.add_argument("--cap", type=int, default=2,
                    help="count cap used by the session (default 2 = safe mode)")
    args = ap.parse_args(argv)
    if not os.path.exists(args.live):
        print("file not found: %s" % args.live, file=sys.stderr)
        return 2
    if not os.path.exists(args.cues):
        print("file not found: %s" % args.cues, file=sys.stderr)
        return 2
    data = load_log(args.live)
    cues_data = load_cues(args.cues)
    if not any(c.get("type") in TASKS_TYPES for c in cues_data.get("cues", [])):
        print("no TASKS cues in %s" % args.cues, file=sys.stderr)
        return 2
    ev = evaluate(data, cues_data, seconds=args.seconds, cap=args.cap)
    print(report(args.live, ev))
    return 0 if ev["valid"]["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
