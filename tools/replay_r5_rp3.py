#!/usr/bin/env python3
"""Offline replay of the pre-registered R5 and RP3 candidates on one live log.

    .venv/bin/python replay_r5_rp3.py <live.npz> [--cues <cues.json>] [--cap 2]

R5: PINCH_ON = 0.20 (PINCH_OFF stays 0.35).
RP3 was NOT SUPPORTED on session C and is dropped from further testing
(2026-12-24 22:20 IST amendment); this tool now evaluates R5 only.
R5 pre-registered in trial_criteria.md 2026-12-24 17:35 IST; the T5 support
rule was added before session D (22:20 IST). No sweeps. Validity first: the
default replay must reproduce the logged count (capped at --cap), click and
flags on every frame. Adopted by nobody automatically.
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analyse_live  # noqa: E402
import campad  # noqa: E402
import replay_armed  # noqa: E402

R5_PINCH_ON = 0.20
RP3_RELEASE_FRAMES = 3
CANDIDATES = ("R5",)
TASKS_TYPES = analyse_live.TASKS_TYPES
MATCH_S = 0.6
REPRESS_GAP_S = 0.5
BURST_W0, BURST_W1 = 49.15, 49.75


def _replay(data, cand=None, cap=2, engine_factory=None):
    old_on, old_rf, old_hold, old_cfp = (campad.PINCH_ON,
                                         campad.PINCH_RELEASE_FRAMES,
                                         campad.PINCH_MIN_HOLD_S,
                                         campad.CLICK_FOLLOWS_PINCH)
    campad.PINCH_MIN_HOLD_S = 0.0
    campad.CLICK_FOLLOWS_PINCH = False
    if cand == "R5":
        campad.PINCH_ON = R5_PINCH_ON
    elif cand == "RP3":
        campad.PINCH_RELEASE_FRAMES = RP3_RELEASE_FRAMES
    try:
        return replay_armed.replay_capture(data, 0.0, cap, engine_factory)
    finally:
        (campad.PINCH_ON, campad.PINCH_RELEASE_FRAMES,
         campad.PINCH_MIN_HOLD_S, campad.CLICK_FOLLOWS_PINCH) = (old_on, old_rf,
                                                                old_hold, old_cfp)


def _runs(click, ts):
    press = replay_armed.press_frames(click)
    rel = {}
    n = len(ts)
    for p in press:
        j = int(p) + 1
        while j < n and click[j]:
            j += 1
        rel[int(p)] = j if j < n else None
    return [int(p) for p in press], rel


def _block_map(data, cues_data, press, ts):
    """Map press frame -> cue type (earliest cue wins); used per cue."""
    started = float(data["started"])
    used = set()
    out = {}
    blocks = (replay_armed.block_windows(cues_data, started) if cues_data else [])
    for bw in blocks:
        typ = bw["cue"].get("type")
        w0, w1 = bw["w0"], bw["w1"]
        for p in press:
            if p not in used and w0 <= ts[p] <= w1:
                used.add(p)
                out[p] = typ
    return out


def _repress(click, ts):
    press, rel = _runs(click, ts)
    count = 0
    gaps = []
    for a, b in zip(press[:-1], press[1:]):
        r = rel[a]
        if r is None:
            continue
        gap = float(ts[b] - ts[r])
        if 0.0 <= gap < REPRESS_GAP_S:
            count += 1
            gaps.append(gap)
    return count, gaps


def _latency(def_press, def_rel, new_press, new_rel, ts, want=None):
    pairs = []
    for p in new_press:
        if want is not None and p not in want:
            continue
        cand = [q for q in def_press
                if ts[q] <= ts[p] and ts[p] - ts[q] <= MATCH_S]
        if not cand:
            continue
        q = max(cand, key=lambda x: ts[x])
        rn, rd = new_rel.get(p), def_rel.get(q)
        if rn is None or rd is None:
            continue
        pairs.append(float((ts[rn] - ts[rd]) * 1000.0))
    return pairs


def _long_check(def_press, def_rel, new_press, new_rel, ts, t1_set):
    out = []
    for q in def_press:
        if q not in t1_set:
            continue
        rd = def_rel.get(q)
        if rd is None:
            continue
        dur = float((ts[rd] - ts[q]) * 1000.0)
        if dur <= 500.0:
            continue
        cand = [p for p in new_press if ts[q] <= ts[p] <= ts[rd] + 0.10]
        if len(cand) == 0:
            out.append((q, float(ts[q]), dur, "cut (missing)", None))
            continue
        if len(cand) > 1:
            out.append((q, float(ts[q]), dur, "split", len(cand)))
            continue
        p = cand[0]
        rn = new_rel.get(p)
        nd = float((ts[rn] - ts[p]) * 1000.0) if rn is not None else None
        if nd is None or nd < 500.0:
            out.append((q, float(ts[q]), dur, "cut (duration)", nd))
            continue
        if ts[rn] < ts[rd] - 0.10:
            out.append((q, float(ts[q]), dur, "cut (early release)",
                        float((ts[rn] - ts[rd]) * 1000.0)))
            continue
        out.append((q, float(ts[q]), dur, "ok", nd))
    return out


def _replay_pinched(data, cap=2):
    """Replay once to get the replayed pinch state (for the burst pinch duration)."""
    ts = data["ts"].astype(float)
    lm = data["lm"].astype(float) if "lm" in data else np.full((len(ts), 21, 2), np.nan)
    hi = data["hand_i"].astype(int) if "hand_i" in data else np.full(len(ts), -1)
    n = len(ts)
    eng = campad.GestureEngine(640.0 / 480.0)
    old_hold = campad.PINCH_MIN_HOLD_S
    campad.PINCH_MIN_HOLD_S = 0.0
    out = np.zeros(n, dtype=bool)
    try:
        for k in range(n):
            lmk = ([(float(x), float(y)) for x, y in lm[k]]
                   if hi[k] >= 0 and np.isfinite(lm[k]).all() else None)
            eng.update(lmk, float(ts[k]))
            out[k] = bool(eng.pinched)
    finally:
        campad.PINCH_MIN_HOLD_S = old_hold
    return out


def _pinch_duration_ms(ts, pin, p):
    n = len(ts)
    L = None
    for j in range(0, p + 1):
        if pin[j] and (j == 0 or not pin[j - 1]):
            L = j
    if L is None:
        return None
    E = L
    while E < n and pin[E]:
        E += 1
    return float((ts[E] - ts[L]) * 1000.0) if E < n else None


def _stats(vals):
    if not vals:
        return "n=0"
    v = sorted(vals)
    p50 = v[len(v) // 2] if len(v) % 2 else 0.5 * (v[len(v) // 2 - 1] + v[len(v) // 2])
    p95 = v[min(len(v) - 1, int(round(0.95 * (len(v) - 1))))]
    return "n=%d p50=%.1f p95=%.1f min=%.1f max=%.1f" % (
        len(v), p50, p95, v[0], v[-1])


def evaluate(data, cues_data, candidates=CANDIDATES, cap=2, engine_factory=None):
    ts = data["ts"].astype(float)
    d = _replay(data, None, cap, engine_factory)
    val = replay_armed.validity(data, d["count"], d["click"], d["flags"], cap)
    d_clk = d["click"]
    d_t5 = replay_armed.t5_summary(data, cues_data, d["click"], d["pinched"])
    d_press, d_rel = _runs(d_clk, ts)
    cues = (cues_data or {}).get("cues", [])
    is_tasks = any(c.get("type") in TASKS_TYPES for c in cues)
    bm = _block_map(data, cues_data, d_press, ts) if is_tasks else {}
    t1_set = set(p for p, t in bm.items() if t == "T1 CLICK")
    t1_all = set(p for p in d_press if bm.get(p) == "T1 CLICK")
    t2_all = set(p for p in d_press if bm.get(p) == "T2 NO-CLICK")
    t4_all = set(p for p in d_press if bm.get(p) == "T4 REST")
    t1_cue = next((c for c in cues if c.get("type") == "T1 CLICK"), None)
    ans = (t1_cue or {}).get("answer") or {}
    n_val = ans.get("n") if isinstance(ans, dict) else None
    threshold = (0.90 * n_val - 1.0) if (n_val is not None and n_val > 0) else None
    d_repress, d_gaps = _repress(d_clk, ts)
    pin_default = _replay_pinched(data, cap) if engine_factory is None else None
    burst_def = [p for p in d_press if BURST_W0 <= ts[p] <= BURST_W1]
    out = []
    for cand in candidates:
        nr = _replay(data, cand, cap, engine_factory)
        n_clk = nr["click"]
        n_t5 = replay_armed.t5_summary(data, cues_data, nr["click"], nr["pinched"])
        n_press, n_rel = _runs(n_clk, ts)
        n_bm = _block_map(data, cues_data, n_press, ts) if is_tasks else {}
        t1_new = sum(1 for p in n_press if n_bm.get(p) == "T1 CLICK")
        t2_new = sum(1 for p in n_press if n_bm.get(p) == "T2 NO-CLICK")
        t4_new = sum(1 for p in n_press if n_bm.get(p) == "T4 REST")
        r = dict(candidate=cand, total_default=len(d_press), total_new=len(n_press),
                 removed=len(d_press) - len(n_press), t1_default=len(t1_all),
                 t1_new=t1_new, t2_default=len(t2_all), t2_new=t2_new,
                 t4_default=len(t4_all), t4_new=t4_new, n=n_val,
                 threshold=threshold, burst_default=burst_def,
                 burst_new=[p for p in n_press if BURST_W0 <= ts[p] <= BURST_W1],
                 supported=False)
        if cand == "R5":
            t24_def, t24_new = len(t2_all) + len(t4_all), t2_new + t4_new
            removed = t24_def - t24_new
            frac = (removed / float(t24_def)) if t24_def > 0 else None
            cond_a = bool(frac is not None and frac >= 0.50)
            cond_b = bool(threshold is not None and t1_new >= threshold)
            cond_t5 = None
            if n_t5 is not None:
                cond_t5 = bool(n_t5["threshold"] is not None
                               and n_t5["n_presses"] >= n_t5["threshold"])
            r.update(t24_default=t24_def, t24_new=t24_new, removed_t24=removed,
                     removed_frac=frac, cond_a=cond_a, cond_b=cond_b,
                     t5=n_t5, cond_t5=cond_t5,
                     supported=bool(val["valid"] and is_tasks and cond_a
                                    and cond_b and (cond_t5 is not False)))
        else:
            n_repress, n_gaps = _repress(n_clk, ts)
            fall = ((d_repress - n_repress) / float(d_repress)) if d_repress > 0 else None
            cond_repress = bool(fall is not None and fall >= 0.70)
            cond_range = bool(n_val is not None and n_val > 0
                              and (n_val - 2) <= t1_new <= (n_val + 3))
            lat = _latency(d_press, d_rel, n_press, n_rel, ts)
            lat_t1 = _latency(d_press, d_rel, n_press, n_rel, ts, want=t1_all)
            long_res = (_long_check(d_press, d_rel, n_press, n_rel, ts, t1_all)
                        if is_tasks else None)
            long_ok = (all(x[3] == "ok" for x in long_res)
                       if long_res is not None else None)
            r.update(repress_default=d_repress, repress_new=n_repress,
                     repress_fall=fall, cond_repress=cond_repress,
                     cond_range=cond_range, latency=lat, latency_t1=lat_t1,
                     long_res=long_res, long_ok=long_ok,
                     supported=bool(val["valid"] and is_tasks and cond_repress
                                    and cond_range and long_ok))
        # burst details (default and new)
        bd = []
        for p in burst_def:
            pd = None
            if pin_default is not None:
                pd = _pinch_duration_ms(ts, pin_default, p)
            matched = [q for q in r["burst_new"]
                       if 0.0 <= ts[q] - ts[p] <= MATCH_S]
            bd.append(dict(t=float(ts[p]), click_ms=float((ts[d_rel[p]] - ts[p]) * 1000.0)
                           if d_rel.get(p) is not None else None,
                           pinch_ms=pd, kept=bool(matched)))
        r["burst_detail"] = bd
        r["burst_new_detail"] = [
            dict(t=float(ts[q]), click_ms=float((ts[n_rel[q]] - ts[q]) * 1000.0)
                 if n_rel.get(q) is not None else None)
            for q in r["burst_new"]]
        out.append(r)
    return dict(valid=val, is_tasks=is_tasks, default_total=len(d_press),
                t1_default=len(t1_all), t24_default=len(t2_all) + len(t4_all),
                repress_default=d_repress, n=n_val, threshold=threshold,
                t5_default=d_t5, values=out)


def report(path, ev):
    out = []
    out.append("R5 / RP3 replay: %s" % path)
    v = ev["valid"]
    out.append("  validity at default (PINCH_ON 0.24, PINCH_RELEASE_FRAMES 1): "
               "count mismatches %d (cap %d), click %d, flag %d -> %s"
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
        out.append("  T1 default %d, N %s, R5 kept threshold %s; T2+T4 default %d; "
                   "default re-presses (gap < 0.5 s, whole log): %d"
                   % (ev["t1_default"], ev["n"],
                      "n/a" if ev["threshold"] is None else "%.1f" % ev["threshold"],
                      ev["t24_default"], ev["repress_default"]))
    else:
        out.append("  no TASKS cues: descriptive only (no intended counts)")
    for r in ev["values"]:
        if r["candidate"] == "R5":
            out.append("  R5 (PINCH_ON = %.2f, PINCH_OFF 0.35 unchanged):" % R5_PINCH_ON)
            out.append("    presses %d -> %d (removed %d)"
                       % (r["total_default"], r["total_new"], r["removed"]))
            if ev["is_tasks"]:
                rf = ("n/a" if r["removed_frac"] is None
                      else "%.1f%%" % (100.0 * r["removed_frac"]))
                out.append("    T1 %d -> %d (threshold %s, kept >= threshold: %s); "
                           "T2 %d -> %d; T4 %d -> %d; T2+T4 %d -> %d removed %d (%s); "
                           "needs >= 50%%: %s"
                           % (r["t1_default"], r["t1_new"],
                              "n/a" if r["threshold"] is None else "%.1f" % r["threshold"],
                              "yes" if r["cond_b"] else "no",
                              r["t2_default"], r["t2_new"], r["t4_default"], r["t4_new"],
                              r["t24_default"], r["t24_new"], r["removed_t24"], rf,
                              "yes" if r["cond_a"] else "no"))
            if r.get("t5") is not None:
                out.append("    T5 result for R5:")
                out.extend(replay_armed.t5_lines(r["t5"], "    "))
                out.append("    T5 support rule (>= 0.90*(2*N5) - 1, threshold %s): %s"
                           % ("n/a" if r["t5"]["threshold"] is None
                              else "%.1f" % r["t5"]["threshold"],
                              "yes" if r["cond_t5"] else "no"))
            out.append("    SUPPORTED (pre-registered rule): %s"
                       % ("YES" if r["supported"] else "no"))
        else:
            out.append("  RP3 (PINCH_RELEASE_FRAMES = %d, PINCH_OTHERS_MIN unchanged):"
                       % RP3_RELEASE_FRAMES)
            out.append("    presses %d -> %d (removed %d)"
                       % (r["total_default"], r["total_new"], r["removed"]))
            if ev["is_tasks"]:
                rf = ("n/a" if r["repress_fall"] is None
                      else "%.1f%%" % (100.0 * r["repress_fall"]))
                out.append("    re-presses gap < 0.5 s: %d -> %d, removed %d (%s); "
                           "needs >= 70%%: %s"
                           % (r["repress_default"], r["repress_new"],
                              r["repress_default"] - r["repress_new"], rf,
                              "yes" if r["cond_repress"] else "no"))
                out.append("    T1 %d -> %d; needs N-2..N+3 = %s..%s: %s"
                           % (r["t1_default"], r["t1_new"],
                              "n/a" if ev["n"] is None else ev["n"] - 2,
                              "n/a" if ev["n"] is None else ev["n"] + 3,
                              "yes" if r["cond_range"] else "no"))
                out.append("    added release latency (all matched): %s; T1: %s"
                           % (_stats(r["latency"]), _stats(r["latency_t1"])))
                bad = [x for x in (r["long_res"] or []) if x[3] != "ok"]
                out.append("    T1 presses > 500 ms: %d checked, %d bad: %s"
                           % (len(r["long_res"] or []), len(bad),
                              "; ".join("t=%.3f %s %s" % (x[1], x[3], x[4]) for x in bad)
                              or "none"))
            else:
                out.append("    re-presses gap < 0.5 s (whole log): %d -> %d"
                           % (r["repress_default"], r["repress_new"]))
                out.append("    added release latency: %s" % _stats(r["latency"]))
                if r["long_res"] is not None:
                    bad = [x for x in r["long_res"] if x[3] != "ok"]
                    out.append("    presses > 500 ms cut/split: %s"
                               % ("; ".join("t=%.3f %s" % (x[1], x[3]) for x in bad)
                                  or "none"))
            out.append("    SUPPORTED (pre-registered rule): %s"
                       % ("YES" if r["supported"] else "no"))
        out.append("    burst %.2f-%.2f s before: %s"
                   % (BURST_W0, BURST_W1,
                      ", ".join("t=%.3f click=%.1f pinch=%.1f"
                                % (b["t"], b["click_ms"] or float("nan"),
                                   b["pinch_ms"] if b["pinch_ms"] is not None else float("nan"))
                                for b in r["burst_detail"]) or "none"))
        out.append("    burst after: %s"
                   % (", ".join("t=%.3f click=%.1f" % (b["t"], b["click_ms"])
                                for b in r["burst_new_detail"]) or "none"))
    out.append("  NOTE: RP3 was NOT SUPPORTED on session C and is dropped from "
               "further testing. One session can show no more than \"worth "
               "testing again\"; nothing is adopted automatically.")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Offline replay of R5 and RP3")
    ap.add_argument("live")
    ap.add_argument("--cues", default=None,
                    help="TASKS cue JSON (optional; without it the replay is descriptive)")
    ap.add_argument("--cap", type=int, default=2,
                    help="count cap used by the session (default 2 = safe mode)")
    ap.add_argument("--candidate", default=None, choices=CANDIDATES,
                    help="candidate to run (only R5; RP3 is dropped)")
    args = ap.parse_args(argv)
    if not os.path.exists(args.live):
        print("file not found: %s" % args.live, file=sys.stderr)
        return 2
    if args.cues and not os.path.exists(args.cues):
        print("file not found: %s" % args.cues, file=sys.stderr)
        return 2
    data = replay_armed.load_log(args.live)
    cues_data = replay_armed.load_cues(args.cues) if args.cues else None
    cands = (args.candidate,) if args.candidate else CANDIDATES
    ev = evaluate(data, cues_data, candidates=cands, cap=args.cap)
    print(report(args.live, ev))
    return 0 if ev["valid"]["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
