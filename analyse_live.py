#!/usr/bin/env python3
"""Analyse one live log written by `campad.py --log`.

    .venv/bin/python analyse_live.py                      # newest live_*.npz
    .venv/bin/python analyse_live.py <path/to/live.npz>
    .venv/bin/python analyse_live.py <path/to/live.npz> --hypr-events <hypr.log>

Offline only. It reads the .npz, never the camera.
"""
import glob
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import campad  # noqa: E402

MIN_MOVE = 1.5          # mm, libinput: min movement per touch (both touches)
PINCH_TIMEOUT = 0.30    # s, libinput DEFAULT_GESTURE_PINCH_TIMEOUT
PINCH_MOVE = 1.5        # mm, libinput PINCH_DISAMBIGUATION_MOVE_THRESHOLD


def newest_log():
    rec = os.path.expanduser("~/.local/share/campad/recordings")
    cand = glob.glob(os.path.join(rec, "live_*.npz"))
    if not cand:
        return None
    return max(cand, key=os.path.getmtime)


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


# --- libinput 2-finger scroll/pinch rule (port, same as the step-4 check) ---
def xy_dir(x, y):
    if abs(x) < 2.0 and abs(y) < 2.0:
        N, NE, E, SE, S, SW, W, NW = 1, 2, 4, 8, 16, 32, 64, 128
        if x > 0 and y > 0: return S | SE | E
        if x > 0 and y < 0: return N | NE | E
        if x < 0 and y > 0: return S | SW | W
        if x < 0 and y < 0: return N | NW | W
        if x > 0: return NE | E | SE
        if x < 0: return NW | W | SW
        if y > 0: return SE | S | SW
        if y < 0: return NE | N | NW
        return 0xff
    r = (math.atan2(y, x) + 2.5 * math.pi) % (2 * math.pi)
    r *= 4.0 / math.pi
    return (1 << (int(r + 0.9) % 8)) | (1 << (int(r + 0.1) % 8))


def same_dirs(a, b):
    return bool(((a | (a >> 1)) & b) or ((b | (b >> 1)) & a)
                or ((a & 0x80) and (b & 0x01)) or ((b & 0x80) and (a & 0x01)))


def libinput_class(seq):
    """seq: [(t, [(x_mm, y_mm), (x_mm, y_mm)])], seq[0] = gesture start.
    Returns ('scroll'|'pinch'|'none', decision time or None)."""
    if len(seq) < 2:
        return "short", None
    t0 = seq[0][0]
    p0, p1 = seq[0][1][0], seq[0][1][1]
    state, dec_t = None, None
    for t, pts in seq[1:]:
        d0 = (pts[0][0] - p0[0], pts[0][1] - p0[1])
        d1 = (pts[1][0] - p1[0], pts[1][1] - p1[1])
        m0, m1 = math.hypot(*d0), math.hypot(*d1)
        if state is None:
            if m0 >= MIN_MOVE and m1 >= MIN_MOVE:
                if same_dirs(xy_dir(*d0), xy_dir(*d1)):
                    state, dec_t = "scroll", t
                else:
                    return "pinch", t
        elif (t - t0) < PINCH_TIMEOUT:
            if m0 >= PINCH_MOVE and m1 >= PINCH_MOVE and not same_dirs(
                    xy_dir(*d0), xy_dir(*d1)):
                return "pinch", t
    return (state or "none"), dec_t


def compass8(dx, dy):
    if math.hypot(dx, dy) < 1e-9:
        return "none"
    ang = math.degrees(math.atan2(dy, dx))       # pad space: x right, y down
    names = ["right", "down-right", "down", "down-left", "left", "up-left", "up", "up-right"]
    return names[int(((ang + 22.5) % 360) // 45)]


def fourway(dx, dy):
    if abs(dx) >= abs(dy):
        return "right" if dx > 0 else "left"
    return "down" if dy > 0 else "up"


def first300(seq):
    """Displacement from the first entry to the last entry within 300 ms."""
    t0 = seq[0][0]
    last = seq[0]
    for s in seq:
        if s[0] - t0 <= PINCH_TIMEOUT + 1e-6:
            last = s
    return (last[1][0][0] - seq[0][1][0][0], last[1][0][1] - seq[0][1][0][1],
            last[0] - t0)


def hand_speed(lm, ts, roi):
    """ROI-normalised hand-centre speed (ROI units/s) per frame; NaN if no hand."""
    n = len(ts)
    out = np.full(n, np.nan, np.float64)
    prev = None
    for k in range(n):
        if np.all(np.isnan(lm[k])):
            prev = None
            continue
        x = float(np.nanmean(lm[k][:, 0]))
        y = float(np.nanmean(lm[k][:, 1]))
        u = (x - roi[0]) / (roi[2] - roi[0])
        v = (y - roi[1]) / (roi[3] - roi[1])
        if prev is not None:
            dt = ts[k] - prev[0]
            if dt > 1e-3:
                out[k] = math.hypot(u - prev[1], v - prev[2]) / dt
        prev = (ts[k], u, v)
    return out


def contact_runs(count):
    """Maximal stretches with count > 0."""
    runs, cur = [], None
    for k, n in enumerate(count):
        if n > 0 and cur is None:
            cur = [k]
        elif n > 0:
            cur.append(k)
        elif cur is not None:
            runs.append((cur[0], cur[-1]))
            cur = None
    if cur is not None:
        runs.append((cur[0], cur[-1]))
    return runs


def analyse(data):
    ts = data["ts"]
    count = data["count"].astype(int)
    click = data["click"].astype(bool)
    contacts = data["contacts"].astype(np.float64)
    res_mm = float(data["constants"].get("PAD_RES", campad.PAD_RES)) if data["constants"] else float(campad.PAD_RES)
    roi = data["constants"].get("ROI", campad.ROI) if data["constants"] else campad.ROI
    res = {}

    # (c) fps and frame gaps
    n = len(ts)
    dur = float(ts[-1]) if n else 0.0
    gaps = np.diff(ts) * 1000.0 if n > 1 else np.zeros(0)
    res["fps"] = dict(frames=n, duration=dur,
                      mean_fps=(n / dur if dur > 0 else float("nan")),
                      gap_p50=float(np.percentile(gaps, 50)) if len(gaps) else float("nan"),
                      gap_p95=float(np.percentile(gaps, 95)) if len(gaps) else float("nan"),
                      gap_max=float(gaps.max()) if len(gaps) else float("nan"),
                      gaps_gt100=int((gaps > 100).sum()),
                      gaps_gt250=int((gaps > 250).sum()))

    # (a) contact runs
    runs = []
    for a, b in contact_runs(count):
        idx = list(range(a, b + 1))
        tt = ts[idx]
        nn = count[idx]
        pts = contacts[idx] / res_mm                          # mm, NaN where no contact
        valid = ~np.all(np.isnan(pts[:, :, :]), axis=2)       # (frames, MAX_CONTACTS)
        # centroid per frame over real contacts
        cen = []
        for j, k in enumerate(idx):
            v = valid[j]
            if v.any():
                cen.append((float(pts[j][v][:, 0].mean()), float(pts[j][v][:, 1].mean())))
            else:
                cen.append(None)
        first = next(j for j in range(len(idx)) if cen[j] is not None)
        last = len(idx) - 1
        while cen[last] is None:
            last -= 1
        dx = cen[last][0] - cen[first][0]
        dy = cen[last][1] - cen[first][1]
        # first 300 ms centroid direction
        t0 = tt[first]
        last300 = first
        for j in range(first, len(idx) + 1 - 1):
            if tt[j] - t0 <= PINCH_TIMEOUT + 1e-6:
                last300 = j
        d3 = (cen[last300][0] - cen[first][0], cen[last300][1] - cen[first][1])
        # count changes inside the run
        changes = []
        prev_n = count[a - 1] if a > 0 else 0
        for k in range(a, b + 1):
            if count[k] != prev_n:
                changes.append((float(ts[k]), int(prev_n), int(count[k])))
                prev_n = count[k]
        # press/release counts inside the run
        presses = releases = 0
        prev_c = False
        for k in range(a, b + 1):
            c = bool(click[k])
            if c and not prev_c:
                presses += 1
            if prev_c and not c:
                releases += 1
            prev_c = c
        # libinput class for n == 2 (from the first frame with 2 contacts)
        cls, cls_t = "-", None
        two = []
        for k in idx:
            if count[k] == 2:
                v = ~np.isnan(contacts[k][:, 0])
                if v.sum() == 2:
                    two.append((float(ts[k]), [(float(x) / res_mm, float(y) / res_mm)
                                               for x, y in contacts[k][v]]))
            elif two:
                break
        if len(two) >= 1 and max(nn) >= 2:
            cls, cls_t = libinput_class(two)
        # swipe direction for n >= 3 (first 300 ms centroid)
        swipe = "-"
        three = []
        for k in idx:
            if count[k] >= 3:
                v = ~np.isnan(contacts[k][:, 0])
                if v.sum() == count[k]:
                    x = float(contacts[k][v][:, 0].mean()) / res_mm
                    y = float(contacts[k][v][:, 1].mean()) / res_mm
                    three.append((float(ts[k]), [(x, y)]))
            elif three:
                break
        if len(three) >= 2:
            sx, sy, _ = first300(three)
            swipe = fourway(sx, sy) if math.hypot(sx, sy) >= 0.5 else "none"
        runs.append(dict(start=float(ts[a]), end=float(ts[b]), dur=float(ts[b] - ts[a]),
                         counts=sorted(set(int(x) for x in nn)),
                         n_first=int(nn[0]), dx=dx, dy=dy, dist=math.hypot(dx, dy),
                         dir_full=compass8(dx, dy),
                         dir300=compass8(*d3), mm300=math.hypot(*d3),
                         cls=cls, cls_t=(None if cls_t is None else float(cls_t - two[0][0])),
                         swipe=swipe, changes=changes, presses=presses, releases=releases,
                         frames=len(idx)))
    res["runs"] = runs

    # (b) short runs and presses without a preceding pinch
    res["short"] = [r for r in runs if r["dur"] < 0.25]
    cst = data["constants"] if data["constants"] else {}
    p_on = float(cst.get("PINCH_ON", campad.PINCH_ON))
    no_pinch = []
    for k in range(1, n):
        if click[k] and not click[k - 1]:
            near = [j for j in range(max(0, k - 15), k + 1)
                    if ts[k] - ts[j] <= 0.5 and not np.isnan(data["pinch"][j])]
            vals = [float(data["pinch"][j]) for j in near]
            if not vals:
                continue
            if min(vals) >= p_on:
                no_pinch.append(dict(t=float(ts[k]), min_pinch=min(vals),
                                     pinch_now=float(data["pinch"][k]) if not np.isnan(data["pinch"][k]) else None))
    res["press_no_pinch"] = no_pinch

    # (d) pointer jitter at rest (n == 1, hand speed < 0.05 ROI/s)
    sp = hand_speed(data["lm"], ts, roi)
    step = []
    for k in range(1, n):
        if count[k] == 1 and count[k - 1] == 1:
            if not np.isnan(sp[k]) and sp[k] < 0.05:
                p0, p1 = contacts[k - 1][0], contacts[k][0]
                if not (np.isnan(p0[0]) or np.isnan(p1[0])):
                    step.append(math.hypot(p1[0] - p0[0], p1[1] - p0[1]) / res_mm)
    res["jitter"] = dict(n=len(step),
                         p50=float(np.percentile(step, 50)) if step else None,
                         p95=float(np.percentile(step, 95)) if step else None,
                         max=float(max(step)) if step else None,
                         threshold=float(cst.get("PINCH_ON", campad.PINCH_ON)))
    # (e) timeline events
    events = []
    prev_n, prev_c = 0, False
    for k in range(n):
        c = bool(click[k])
        if count[k] != prev_n:
            events.append((float(ts[k]), "count", f"{prev_n} -> {count[k]}"))
            prev_n = int(count[k])
        if c != prev_c:
            events.append((float(ts[k]), "press" if c else "release", ""))
            prev_c = c
    for r in res["short"]:
        events.append((r["start"], "short run", f"{r['dur'] * 1000:.0f} ms, n={r['counts']}"))
    for p in no_pinch:
        events.append((p["t"], "press without pinch", f"min pinch {p['min_pinch']:.2f}"))
    events.sort(key=lambda e: e[0])
    res["timeline"] = events
    return res


def report(path, data, res):
    lines = []
    f = res["fps"]
    lines.append(f"log: {path}")
    lines.append(f"frames: {f['frames']}  duration: {f['duration']:.2f} s  mean fps: {f['mean_fps']:.1f}  "
                 f"partial: {bool(data.get('partial', False))}")
    lines.append(f"(c) frame gaps ms: p50 {f['gap_p50']:.1f}  p95 {f['gap_p95']:.1f}  max {f['gap_max']:.1f}  "
                 f">100 ms: {f['gaps_gt100']}  >250 ms: {f['gaps_gt250']}")
    cst = data.get("constants") or {}
    if cst:
        keys = ("ANGLE_ON", "ANGLE_OFF", "PINCH_ON", "PINCH_OFF", "PINCH_RELEASE_FRAMES",
                "TOUCHDOWN_SETTLE", "INDEX_REQUIRED_TOUCHDOWN", "PREFIX_ONLY", "TOUCHDOWN_GATE",
                "SWIPE_LATCH", "RIGID_BODY", "SPREAD_GAIN")
        lines.append("constants: " + " ".join(f"{k}={cst.get(k)}" for k in keys if k in cst))
    else:
        lines.append("constants: (not stored in this log)")
    lines.append("(a) contact runs:")
    lines.append("  #  start     dur s  counts  first  centroid mm     dir300        class/swipe     changes  prs rel")
    for i, r in enumerate(res["runs"], 1):
        ch = " ".join(f"{t - r['start']:.2f}s:{a}->{b}" for t, a, b in r["changes"])
        cls = r["cls"]
        if r["cls_t"] is not None:
            cls += f"@{r['cls_t']:.2f}s"
        sw = r["swipe"]
        lines.append(f"  {i:<2d} {r['start']:7.2f} {r['dur']:6.2f} {str(r['counts']):7s} {r['n_first']:^5d} "
                     f"({r['dx']:+6.1f},{r['dy']:+6.1f}) d={r['dist']:5.1f} {r['dir_full']:10s} "
                     f"{r['dir300']:10s} {cls:12s} {sw:10s} {ch or '-':24s} {r['presses']:3d} {r['releases']:3d}")
    lines.append(f"(b) runs shorter than 250 ms: {len(res['short'])}")
    for r in res["short"]:
        lines.append(f"    at {r['start']:.2f} s: {r['dur'] * 1000:.0f} ms, counts {r['counts']}, "
                     f"class {r['cls']}, presses {r['presses']}, releases {r['releases']}")
    lines.append(f"    presses without a preceding pinch (< {res['jitter']['threshold']:.2f} in the last 0.5 s): "
                 f"{len(res['press_no_pinch'])}")
    for p in res["press_no_pinch"]:
        lines.append(f"    at {p['t']:.2f} s: min pinch {p['min_pinch']:.2f}")
    j = res["jitter"]
    if j["n"]:
        lines.append(f"(d) pointer jitter at rest (n=1, hand speed < 0.05 ROI/s): frames {j['n']}  "
                     f"p50 {j['p50']:.2f} mm  p95 {j['p95']:.2f} mm  max {j['max']:.2f} mm")
    else:
        lines.append("(d) pointer jitter at rest: no frames with n=1 and hand speed < 0.05 ROI/s")
    lines.append("(e) timeline:")
    for t, kind, detail in res["timeline"]:
        lines.append(f"    [{t:7.2f}] {kind:20s} {detail}")
    return "\n".join(lines)


def load_hypr_events(path):
    """Read hypr_<epoch>.log: '<epoch.3f> <event line>' per line."""
    out = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 1)
            if len(parts) < 2:
                continue
            try:
                t = float(parts[0])
            except ValueError:
                continue
            out.append((t, parts[1]))
    return out


def hypr_align(data, res, events, window=2.0):
    """For each n>=3 touch-down (n_first >= 3), list Hyprland events 0..window s after it.

    Clock alignment: live-log wall time = log['started'] + frame ts.
    Accuracy is about one camera frame (frame gap p95), plus the time from
    LiveLogger init to the first camera frame, which is not stored.
    """
    started = data.get("started")
    rows = []
    if started is None:
        return dict(started=None, rows=rows, window=window, events=len(events))
    started = float(started)
    for i, r in enumerate(res["runs"], 1):
        if r["n_first"] < 3:
            continue
        w0 = started + r["start"]
        near = [(t, ev) for t, ev in events if 0.0 <= t - w0 <= window]
        rows.append(dict(run=i, start=r["start"], wall=w0, n_first=r["n_first"],
                         swipe=r["swipe"], events=near))
    return dict(started=started, rows=rows, window=window, events=len(events))


def report_hypr(data, res, hypr, path):
    lines = []
    lines.append("(f) Hyprland events within %.1f s after each n>=3 touch-down: %s"
                 % (hypr["window"], path))
    if hypr.get("started") is None:
        lines.append("    cannot align: this live log has no 'started' start time")
        return "\n".join(lines)
    f = res["fps"]
    lines.append("    clock alignment: wall time = started (%.3f) + log ts; accuracy about "
                 "one frame (frame gap p50 %.1f ms, p95 %.1f ms) plus logger-init to "
                 "first-frame delay (not stored)"
                 % (hypr["started"], f["gap_p50"], f["gap_p95"]))
    matched = sum(1 for r in hypr["rows"] if r["events"])
    lines.append("    n>=3 touch-downs: %d, with at least one event in the window: %d, "
                 "events in file: %d" % (len(hypr["rows"]), matched, hypr["events"]))
    for r in hypr["rows"]:
        lines.append("    run %-2d t=%7.2f s (wall %.3f) n=%d swipe=%-5s events: %d"
                     % (r["run"], r["start"], r["wall"], r["n_first"], r["swipe"],
                        len(r["events"])))
        for t, ev in r["events"]:
            lines.append("        +%.3f s  %s" % (t - r["wall"], ev))
    return "\n".join(lines)


def main(argv):
    args = list(argv[1:])
    hypr_path = None
    path = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--hypr-events":
            if i + 1 >= len(args):
                print("--hypr-events needs a file path", file=sys.stderr)
                return 2
            hypr_path = args[i + 1]
            i += 2
        elif a.startswith("--hypr-events="):
            hypr_path = a.split("=", 1)[1]
            i += 1
        elif path is None:
            path = a
            i += 1
        else:
            print("unexpected argument: %s" % a, file=sys.stderr)
            return 2
    path = path or newest_log()
    if not path or not os.path.exists(path):
        print("no live log found (use: analyse_live.py <live_*.npz>)")
        return 2
    data = load(path)
    res = analyse(data)
    print(report(path, data, res))
    if hypr_path is not None:
        if not os.path.exists(hypr_path):
            print("hypr events file not found: %s" % hypr_path, file=sys.stderr)
            return 2
        events = load_hypr_events(hypr_path)
        hypr = hypr_align(data, res, events)
        print(report_hypr(data, res, hypr, hypr_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
