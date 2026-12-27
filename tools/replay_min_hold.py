#!/usr/bin/env python3
"""Offline replay of PINCH_MIN_HOLD_S on one live log.

    .venv/bin/python replay_min_hold.py <live.npz> [--cues <cues.json>]

Pre-registered in trial_criteria.md (2026-12-24 17:18 IST). Values are fixed:
0.12, 0.20 and 0.30 s. Valid only when the default replay (PINCH_MIN_HOLD_S = 0)
reproduces the logged count (capped at --cap), click and flags on every frame.
The rule is evaluated only by replay and adopted by nobody automatically.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analyse_live  # noqa: E402
import campad  # noqa: E402
import replay_armed  # noqa: E402

VALUES = (0.12, 0.20, 0.30)
TASKS_TYPES = analyse_live.TASKS_TYPES
MATCH_S = 0.6


def _replay(data, hold, cap=2, engine_factory=None):
    old = campad.PINCH_MIN_HOLD_S
    campad.PINCH_MIN_HOLD_S = float(hold)
    try:
        return replay_armed.replay_capture(data, 0.0, cap, engine_factory)
    finally:
        campad.PINCH_MIN_HOLD_S = old


def _press_times(frames, ts):
    return [float(ts[p]) for p in frames]


def _latency(default_t, new_t):
    """Match each new press to the nearest default press at or before it."""
    out = []
    for tn in new_t:
        cand = [td for td in default_t if td <= tn and tn - td <= MATCH_S]
        if cand:
            out.append((tn - max(cand)) * 1000.0)
    return out


def evaluate(data, cues_data, values=VALUES, cap=2, engine_factory=None):
    started = float(data["started"])
    ts = data["ts"].astype(float)
    d = _replay(data, 0.0, cap, engine_factory)
    val = replay_armed.validity(data, d["count"], d["click"], d["flags"], cap)
    d_clk = d["click"]
    d_t5 = replay_armed.t5_summary(data, cues_data, d["click"], d["pinched"])
    d_press = replay_armed.press_frames(d_clk)
    d_t = _press_times(d_press, ts)
    cues = (cues_data or {}).get("cues", [])
    is_tasks = any(c.get("type") in TASKS_TYPES for c in cues)
    blocks = []
    used = set()
    for bw in (replay_armed.block_windows(cues_data, started) if cues_data else []):
        c = bw["cue"]
        w0, w1 = bw["w0"], bw["w1"]
        idx = [int(p) for p in d_press
               if int(p) not in used and w0 <= ts[p] <= w1]
        for p in idx:
            used.add(p)
        blocks.append(dict(cue_id=c.get("cue_id"), type=c.get("type"),
                           w0=w0, w1=w1, default=idx))
    t24_def = sum(len(b["default"]) for b in blocks
                  if b["type"] in ("T2 NO-CLICK", "T4 REST"))
    t1_def = sum(len(b["default"]) for b in blocks if b["type"] == "T1 CLICK")
    t1_cue = next((c for c in cues if c.get("type") == "T1 CLICK"), None)
    ans = (t1_cue or {}).get("answer") or {}
    n_val = ans.get("n") if isinstance(ans, dict) else None
    threshold = (0.90 * n_val - 1.0) if (n_val is not None and n_val > 0) else None
    out = []
    for v in values:
        nr = _replay(data, v, cap, engine_factory)
        n_clk = nr["click"]
        n_t5 = replay_armed.t5_summary(data, cues_data, nr["click"], nr["pinched"])
        cond_t5 = None
        if n_t5 is not None:
            cond_t5 = bool(n_t5["threshold"] is not None
                           and n_t5["n_presses"] >= n_t5["threshold"])
        n_press = replay_armed.press_frames(n_clk)
        n_t = _press_times(n_press, ts)
        # per-block counts for this value using the same block windows
        used = set()
        t1_new = t24_new = t2_new = t4_new = 0
        for b in blocks:
            cnt = 0
            for p in n_press:
                if int(p) not in used and b["w0"] <= ts[p] <= b["w1"]:
                    used.add(int(p))
                    cnt += 1
            if b["type"] == "T1 CLICK":
                t1_new += cnt
            elif b["type"] == "T2 NO-CLICK":
                t2_new += cnt
                t24_new += cnt
            elif b["type"] == "T4 REST":
                t4_new += cnt
                t24_new += cnt
        removed = len(d_t) - len(n_t)
        removed_t24 = t24_def - t24_new
        removed_frac = (removed_t24 / float(t24_def)) if t24_def > 0 else None
        lat = _latency(d_t, n_t)
        cond_a = bool(removed_frac is not None and removed_frac >= 0.50)
        cond_b = bool(threshold is not None and t1_new >= threshold)
        supported = bool(val["valid"] and is_tasks and cond_a and cond_b
                         and (cond_t5 is not False))
        out.append(dict(value=v, total_default=len(d_t), total_new=len(n_t),
                        removed=removed, latency=lat, t1_default=t1_def,
                        t1_new=t1_new, t2_new=t2_new, t4_new=t4_new,
                        t24_default=t24_def, t24_new=t24_new,
                        removed_t24=removed_t24, removed_frac=removed_frac,
                        n=n_val, threshold=threshold, cond_a=cond_a,
                        cond_b=cond_b, t5=n_t5, cond_t5=cond_t5,
                        supported=supported))
    return dict(valid=val, is_tasks=is_tasks, default_total=len(d_t),
                blocks=blocks, t1_default=t1_def, t24_default=t24_def,
                n=n_val, threshold=threshold, t5_default=d_t5,
                values=out)


def report(path, ev):
    out = []
    out.append("PINCH_MIN_HOLD replay: %s" % path)
    v = ev["valid"]
    out.append("  validity at PINCH_MIN_HOLD_S=0: count mismatches %d (cap %d), "
               "click mismatches %d, flag mismatches %d -> %s"
               % (v["m_cnt"], v["cap"], v["m_clk"], v["m_flg"],
                  "VALID" if v["valid"] else "INVALID"))
    out.append("  default presses %d" % ev["default_total"])
    if ev.get("t5_default") is not None:
        out.append("  T5 default:")
        out.extend(replay_armed.t5_lines(ev["t5_default"], "    "))
    if not v["valid"]:
        out.append("  result: INVALID replay; no claim")
        return "\n".join(out)
    if ev["is_tasks"]:
        out.append("  T1 default %d, N %s, kept threshold %s; T2+T4 default %d"
                   % (ev["t1_default"], ev["n"],
                      "n/a" if ev["threshold"] is None else "%.1f" % ev["threshold"],
                      ev["t24_default"]))
    else:
        out.append("  no TASKS cues: descriptive only (no intended counts)")
    for r in ev["values"]:
        lat = r["latency"]
        if lat:
            ltxt = ("n=%d p50=%.1f p95=%.1f max=%.1f ms"
                    % (len(lat), sorted(lat)[len(lat) // 2],
                       sorted(lat)[min(len(lat) - 1, int(round(0.95 * (len(lat) - 1))))],
                       max(lat)))
        else:
            ltxt = "n=0"
        out.append("  PINCH_MIN_HOLD_S = %.2f s: presses %d -> %d (removed %d); "
                   "added click latency %s" % (r["value"], r["total_default"],
                                               r["total_new"], r["removed"], ltxt))
        if ev["is_tasks"]:
            rf = ("n/a" if r["removed_frac"] is None
                  else "%.1f%%" % (100.0 * r["removed_frac"]))
            out.append("    T1 %d -> %d (threshold %s, kept >= threshold: %s); "
                       "T2 %d; T4 %d; T2+T4 %d -> %d removed %d (%s); needs >= 50%%: %s"
                       % (r["t1_default"], r["t1_new"],
                          "n/a" if r["threshold"] is None else "%.1f" % r["threshold"],
                          "yes" if r["cond_b"] else "no",
                          r["t2_new"], r["t4_new"], r["t24_default"], r["t24_new"],
                          r["removed_t24"], rf, "yes" if r["cond_a"] else "no"))
            if r.get("t5") is not None:
                out.append("    T5 result for this value:")
                out.extend(replay_armed.t5_lines(r["t5"], "    "))
                out.append("    T5 support rule (>= 0.90*(2*N5) - 1, threshold %s): %s"
                           % ("n/a" if r["t5"]["threshold"] is None
                              else "%.1f" % r["t5"]["threshold"],
                              "yes" if r["cond_t5"] else "no"))
            out.append("    SUPPORTED (pre-registered rule): %s"
                       % ("YES" if r["supported"] else "no"))
    out.append("  NOTE: the delay applies to every intended click; a drag start is "
               "delayed by the same amount. One session is thin; descriptive only; "
               "nothing is adopted automatically.")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Offline replay of PINCH_MIN_HOLD_S")
    ap.add_argument("live")
    ap.add_argument("--cues", default=None,
                    help="TASKS cue JSON (optional; without it the replay is descriptive)")
    ap.add_argument("--cap", type=int, default=2,
                    help="count cap used by the session (default 2 = safe mode)")
    ap.add_argument("--values", default=None,
                    help="comma list; default is the pre-registered 0.12,0.20,0.30")
    args = ap.parse_args(argv)
    if not os.path.exists(args.live):
        print("file not found: %s" % args.live, file=sys.stderr)
        return 2
    if args.cues and not os.path.exists(args.cues):
        print("file not found: %s" % args.cues, file=sys.stderr)
        return 2
    values = VALUES
    if args.values:
        values = tuple(float(x) for x in args.values.split(","))
    data = replay_armed.load_log(args.live)
    cues_data = replay_armed.load_cues(args.cues) if args.cues else None
    ev = evaluate(data, cues_data, values=values, cap=args.cap)
    print(report(args.live, ev))
    return 0 if ev["valid"]["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
