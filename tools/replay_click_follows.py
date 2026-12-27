#!/usr/bin/env python3
"""Offline replay of the candidate CLICK_FOLLOWS_PINCH on one live log.

    .venv/bin/python replay_click_follows.py <live.npz> [--cues <cues.json>]

CLICK_FOLLOWS_PINCH (default False in campad.py): with a tracked hand and
pinch False, click is False at once, even if contacts are held. The hand-loss
hold (lm is None) is unchanged. Pre-registered in trial_criteria.md
2026-12-24 22:12 IST. Validity first: the default replay must reproduce the
logged count (capped at --cap), click and flags exactly on every frame.
Adopted by nobody automatically.
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import analyse_live  # noqa: E402
import campad  # noqa: E402
import replay_armed  # noqa: E402

TASKS_TYPES = analyse_live.TASKS_TYPES
LONG_MS = 500.0
OUTLIVE_MAX_FRAMES = 1
OUTLIVE_MIN_FRAC = 0.95


def _replay(data, follows, cap=2, engine_factory=None):
    ts = data["ts"].astype(float)
    lm = data["lm"].astype(float) if "lm" in data else np.full((len(ts), 21, 2), np.nan)
    hi = data["hand_i"].astype(int) if "hand_i" in data else np.full(len(ts), -1)
    n = len(ts)
    old = campad.CLICK_FOLLOWS_PINCH
    old_armed = campad.PINCH_ARMED_S
    campad.CLICK_FOLLOWS_PINCH = bool(follows)
    campad.PINCH_ARMED_S = 0.0
    try:
        eng = (engine_factory() if engine_factory
               else campad.GestureEngine(640.0 / 480.0))
        r_cnt = np.zeros(n, dtype=int)
        r_clk = np.zeros(n, dtype=bool)
        r_flg = np.zeros((n, 4), dtype=bool)
        r_pin = np.zeros(n, dtype=bool)
        r_trk = np.zeros(n, dtype=bool)
        for k in range(n):
            lmk = ([(float(x), float(y)) for x, y in lm[k]]
                   if hi[k] >= 0 and np.isfinite(lm[k]).all() else None)
            contacts, click, info = eng.update(lmk, float(ts[k]))
            r_cnt[k] = len(contacts)
            r_clk[k] = bool(click)
            fl = info.get("flags") if lmk is not None else None
            r_flg[k] = np.array(fl, bool) if fl else np.zeros(4, bool)
            r_pin[k] = bool(getattr(eng, "pinched", False))
            r_trk[k] = lmk is not None
    finally:
        campad.CLICK_FOLLOWS_PINCH = old
        campad.PINCH_ARMED_S = old_armed
    return dict(count=r_cnt, click=r_clk, flags=r_flg, pinched=r_pin, tracked=r_trk)


def _runs(click):
    press = replay_armed.press_frames(click)
    n = len(click)
    rel = {}
    for p in press:
        j = int(p) + 1
        while j < n and click[j]:
            j += 1
        rel[int(p)] = j if j < n else None
    return [int(p) for p in press], rel


def _block_map(data, cues_data, press, ts):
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


def _split_runs(click, p, r_d):
    """True runs of candidate click inside [p, r_d)."""
    runs = []
    k = p
    end = min(r_d, len(click))
    while k < end:
        if click[k]:
            j = k
            while j < end and click[j]:
                j += 1
            runs.append((k, j))
            k = j
        else:
            k += 1
    return runs


def _stats(vals):
    if not vals:
        return "n=0"
    v = sorted(vals)
    p50 = v[len(v) // 2] if len(v) % 2 else 0.5 * (v[len(v) // 2 - 1] + v[len(v) // 2])
    p95 = v[min(len(v) - 1, int(round(0.95 * (len(v) - 1))))]
    return "n=%d p50=%.1f p95=%.1f min=%.1f max=%.1f" % (
        len(v), p50, p95, v[0], v[-1])


def evaluate(data, cues_data, cap=2, engine_factory=None):
    started = float(data["started"])
    ts = data["ts"].astype(float)
    d = _replay(data, False, cap, engine_factory)
    val = replay_armed.validity(data, d["count"], d["click"], d["flags"], cap)
    n_replay = _replay(data, True, cap, engine_factory)
    d_press, d_rel = _runs(d["click"])
    n_press, n_rel = _runs(n_replay["click"])
    d_t5 = replay_armed.t5_summary(data, cues_data, d["click"], d["pinched"])
    n_t5 = replay_armed.t5_summary(data, cues_data, n_replay["click"],
                                   n_replay["pinched"])
    cues = (cues_data or {}).get("cues", [])
    is_tasks = any(c.get("type") in TASKS_TYPES for c in cues)
    bm_d = _block_map(data, cues_data, d_press, ts) if is_tasks else {}
    bm_n = _block_map(data, cues_data, n_press, ts) if is_tasks else {}
    t1_d = [p for p in d_press if bm_d.get(p) == "T1 CLICK"]
    t1_n = [p for p in n_press if bm_n.get(p) == "T1 CLICK"]
    t2_d = [p for p in d_press if bm_d.get(p) == "T2 NO-CLICK"]
    t2_n = [p for p in n_press if bm_n.get(p) == "T2 NO-CLICK"]
    t4_d = [p for p in d_press if bm_d.get(p) == "T4 REST"]
    t4_n = [p for p in n_press if bm_n.get(p) == "T4 REST"]
    t1_cue = next((c for c in cues if c.get("type") == "T1 CLICK"), None)
    ans = (t1_cue or {}).get("answer") or {}
    n_val = ans.get("n") if isinstance(ans, dict) else None
    n = len(ts)
    outlive = []           # candidate outlive frames, tracked-hand presses
    outlive_loss = []      # candidate outlive frames, presses with a hand-loss frame
    detail = []
    splits = []
    long_res = []
    missing_starts = []
    n_press_set = set(n_press)
    for p in d_press:
        r_d = d_rel[p] if d_rel[p] is not None else n
        # last pinch-True frame inside the default press run; E = first frame after
        last_true = None
        for j in range(p, min(r_d, n)):
            if d["pinched"][j]:
                last_true = j
        E = (last_true + 1) if last_true is not None else p
        # candidate first click-False frame at or after p
        r_n = p + 1
        while r_n < n and n_replay["click"][r_n]:
            r_n += 1
        frames_out = max(0, r_n - E)
        rel_lim = min(r_d, n - 1)
        tracked = bool(all(d["tracked"][p:rel_lim + 1]))
        if p not in n_press_set:
            missing_starts.append(p)
        if tracked:
            outlive.append(frames_out)
        else:
            outlive_loss.append(frames_out)
        runs = _split_runs(n_replay["click"], p, min(r_d, n))
        is_split = len(runs) >= 2
        dur_ms = ((float(ts[r_d]) - float(ts[p])) * 1000.0) if r_d < n else None
        gaps = []
        if is_split:
            for a, b in zip(runs[:-1], runs[1:]):
                gaps.append((a[1], b[0],
                             float((ts[b[0]] - ts[a[1]]) * 1000.0)))
            splits.append(dict(p=p, t=float(ts[p]), dur_ms=dur_ms,
                               runs=len(runs),
                               gaps=[(float(ts[g0]), g1 - g0, gms)
                                     for g0, g1, gms in gaps]))
        if dur_ms is not None and dur_ms > LONG_MS:
            long_res.append(dict(p=p, t=float(ts[p]), dur_ms=dur_ms,
                                 split=is_split, runs=len(runs)))
        detail.append(dict(p=p, t=float(ts[p]), dur_ms=dur_ms,
                           tracked=tracked, outlive_frames=frames_out,
                           split=is_split, runs=len(runs)))
    tracked_n = len(outlive)
    tracked_ok = sum(1 for x in outlive if x <= OUTLIVE_MAX_FRAMES)
    frac = (tracked_ok / float(tracked_n)) if tracked_n else None
    cond_outlive = bool(frac is not None and frac >= OUTLIVE_MIN_FRAC)
    cond_no_removed = bool(len(n_press) >= len(d_press) and not missing_starts)
    long_splits = [x for x in long_res if x["split"]]
    cond_no_long_split = len(long_splits) == 0
    cond_t24 = (len(t2_n) == len(t2_d) and len(t4_n) == len(t4_d)) if is_tasks else None
    cond_t1_range = (bool(n_val is not None and n_val > 0
                          and (n_val - 2) <= len(t1_n) <= (n_val + 3))
                     if is_tasks else None)
    cond_t5 = None
    if n_t5 is not None:
        cond_t5 = bool(n_t5["n_presses"] >= d_t5["n_presses"]
                       and n_t5["n_pairs"] >= d_t5["n_pairs"])
    supported = bool(val["valid"] and is_tasks and cond_outlive
                     and cond_no_removed and cond_no_long_split and cond_t24
                     and (cond_t5 is not False))
    return dict(valid=val, is_tasks=is_tasks, default_total=len(d_press),
                new_total=len(n_press), removed=len(d_press) - len(n_press),
                missing_starts=missing_starts,
                tracked_n=tracked_n, tracked_ok=tracked_ok, outlive_frac=frac,
                outlive=outlive, outlive_loss=outlive_loss,
                cond_outlive=cond_outlive, cond_no_removed=cond_no_removed,
                splits=splits, long_res=long_res,
                cond_no_long_split=cond_no_long_split,
                t1_default=len(t1_d), t1_new=len(t1_n), n=n_val,
                cond_t1_range=cond_t1_range,
                t5_default=d_t5, t5=n_t5, cond_t5=cond_t5,
                t2_default=len(t2_d), t2_new=len(t2_n),
                t4_default=len(t4_d), t4_new=len(t4_n), cond_t24=cond_t24,
                detail=detail, supported=supported)


def report(path, ev):
    out = []
    out.append("CLICK_FOLLOWS_PINCH replay: %s" % path)
    v = ev["valid"]
    out.append("  validity at default (CLICK_FOLLOWS_PINCH False): count "
               "mismatches %d (cap %d), click %d, flag %d -> %s"
               % (v["m_cnt"], v["cap"], v["m_clk"], v["m_flg"],
                  "VALID" if v["valid"] else "INVALID"))
    out.append("  default presses %d -> candidate presses %d (removed %d, added %d)"
               % (ev["default_total"], ev["new_total"], ev["removed"],
                  ev["new_total"] - ev["default_total"]))
    if ev.get("t5_default") is not None:
        out.append("  T5 default:")
        out.extend(replay_armed.t5_lines(ev["t5_default"], "    "))
    if not v["valid"]:
        out.append("  result: INVALID replay; no claim")
        return "\n".join(out)
    frac = ("n/a" if ev["outlive_frac"] is None
            else "%.1f%%" % (100.0 * ev["outlive_frac"]))
    out.append("  (i) tracked-hand presses %d: click outlives pinch by <= %d frame "
               "in %d (%s); needs >= 95%%: %s"
               % (ev["tracked_n"], OUTLIVE_MAX_FRAMES, ev["tracked_ok"], frac,
                  "yes" if ev["cond_outlive"] else "no"))
    out.append("      tracked-hand outlive frames: %s"
               % _stats([float(x) for x in ev["outlive"]]))
    if ev["outlive_loss"]:
        out.append("      presses with a hand-loss frame (not in 95%%): n=%d "
                   "outlive frames %s"
                   % (len(ev["outlive_loss"]),
                      _stats([float(x) for x in ev["outlive_loss"]])))
    else:
        out.append("      presses with a hand-loss frame (not in 95%): n=0")
    out.append("  (ii) no press removed (candidate count >= default count, no "
               "lost press start): %s (missing press starts %d)"
               % ("yes" if ev["cond_no_removed"] else "no",
                  len(ev["missing_starts"])))
    out.append("  (iii) presses split in two (previously merged): %d"
               % len(ev["splits"]))
    for s in ev["splits"]:
        gtxt = "; ".join("gap %.0f ms at t=%.3f" % (gms, gt)
                         for gt, _gf, gms in s["gaps"])
        out.append("      t=%.3f s default_dur=%s ms runs=%d %s"
                   % (s["t"], "n/a" if s["dur_ms"] is None else "%.1f" % s["dur_ms"],
                      s["runs"], gtxt))
    if ev["is_tasks"]:
        if ev["n"] is None:
            out.append("      T1 %d -> %d; N = no answer; range not computable"
                       % (ev["t1_default"], ev["t1_new"]))
        else:
            out.append("      T1 %d -> %d; needs N-2..N+3 = %d..%d: %s"
                       % (ev["t1_default"], ev["t1_new"], ev["n"] - 2,
                          ev["n"] + 3, "yes" if ev["cond_t1_range"] else "no"))
    else:
        out.append("      no TASKS cues: T1 range not applicable")
    out.append("  (iv) presses > 500 ms: %d checked, %d split: %s -> %s"
               % (len(ev["long_res"]), len(ev["long_res"]) - len(
                   [x for x in ev["long_res"] if not x["split"]]),
                  ", ".join("t=%.3f" % x["t"] for x in ev["long_res"]
                            if x["split"]) or "none",
                  "yes" if ev["cond_no_long_split"] else "no"))
    if ev["is_tasks"]:
        out.append("  (v) T2 %d -> %d; T4 %d -> %d; unchanged: %s (release-timing "
                   "fix, not a stray-press cure)"
                   % (ev["t2_default"], ev["t2_new"], ev["t4_default"],
                      ev["t4_new"], "yes" if ev["cond_t24"] else "no"))
    else:
        out.append("  (v) no TASKS cues: T2/T4 blocks not applicable")
    if ev.get("t5") is not None:
        out.append("  T5 result for CLICK_FOLLOWS_PINCH:")
        out.extend(replay_armed.t5_lines(ev["t5"], "    "))
        out.append("      T5 rule (no T5 press lost, pair count not lower): %s"
                   % ("yes" if ev["cond_t5"] else "no"))
    if ev["is_tasks"]:
        out.append("  SUPPORTED (pre-registered rule): %s"
                   % ("YES" if ev["supported"] else "no"))
    else:
        out.append("  SUPPORTED: not evaluated (no TASKS cues; descriptive only)")
    out.append("  NOTE: one session can show no more than \"worth testing again\"; "
               "nothing is adopted automatically.")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Offline replay of CLICK_FOLLOWS_PINCH")
    ap.add_argument("live")
    ap.add_argument("--cues", default=None,
                    help="TASKS cue JSON (optional; without it the replay is descriptive)")
    ap.add_argument("--cap", type=int, default=2,
                    help="count cap used by the session (default 2 = safe mode)")
    args = ap.parse_args(argv)
    if not os.path.exists(args.live):
        print("file not found: %s" % args.live, file=sys.stderr)
        return 2
    if args.cues and not os.path.exists(args.cues):
        print("file not found: %s" % args.cues, file=sys.stderr)
        return 2
    data = replay_armed.load_log(args.live)
    cues_data = replay_armed.load_cues(args.cues) if args.cues else None
    ev = evaluate(data, cues_data, cap=args.cap)
    print(report(args.live, ev))
    return 0 if ev["valid"]["valid"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
