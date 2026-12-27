#!/usr/bin/env python3
"""Analyse one live log written by `campad.py --log`.

    .venv/bin/python analyse_live.py                      # newest live_*.npz
    .venv/bin/python analyse_live.py <path/to/live.npz>
    .venv/bin/python analyse_live.py <path/to/live.npz> --hypr-events <hypr.log>
    .venv/bin/python analyse_live.py <path/to/live.npz> --cues <cues.json> [--hypr-events <hypr.log>]
    .venv/bin/python analyse_live.py <path/to/live.npz> --marks <marks_<epoch>.txt> [--cursor <cursor.csv>]
    .venv/bin/python analyse_live.py <path/to/live.npz> --intended-clicks N

Offline only. It reads the .npz, never the camera.
"""
import csv
import glob
import json
import math
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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


def load_cursor(path):
    """Read cursor_<epoch>.csv: wall_time,x,y (header optional)."""
    out = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for row in csv.reader(fh):
            if not row or row[0].startswith("#"):
                continue
            try:
                t = float(row[0])
                x = float(row[1])
                y = float(row[2])
            except (ValueError, IndexError):
                continue
            out.append((t, x, y))
    return out


def monitor_size(hyprctl="hyprctl"):
    """Read the first monitor size from `hyprctl monitors` (read-only)."""
    try:
        out = subprocess.run([hyprctl, "monitors"], capture_output=True,
                             text=True, timeout=2.0, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    import re
    m = re.search(r"(\d+)x(\d+)", out.stdout)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def cursor_stats(cursor, started, w0, w1, monitor=None):
    """Cursor displacement, range and jitter in px over log-time [w0, w1]."""
    if not cursor:
        return None
    a, b = started + w0, started + w1
    pts = [(x, y) for t, x, y in cursor if a <= t <= b]
    if len(pts) < 2:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    dx = xs[-1] - xs[0]
    dy = ys[-1] - ys[0]
    rx = max(xs) - min(xs)
    ry = max(ys) - min(ys)
    steps = [math.hypot(xs[i] - xs[i - 1], ys[i] - ys[i - 1])
             for i in range(1, len(xs))]
    stats = dict(n=len(pts), dx=dx, dy=dy, dist=math.hypot(dx, dy),
                 range_x=rx, range_y=ry,
                 jitter_p50=float(np.percentile(steps, 50)) if steps else None,
                 jitter_p95=float(np.percentile(steps, 95)) if steps else None,
                 jitter_max=float(max(steps)) if steps else None)
    if monitor:
        stats["range_pct_w"] = 100.0 * rx / monitor[0]
        stats["range_pct_h"] = 100.0 * ry / monitor[1]
    return stats


def window_hand_switches(data, w0, w1):
    """Chosen-hand index switches between consecutive detected frames in [w0, w1]."""
    if "hand_i" not in data:
        return None
    ts = data["ts"]
    det = data["det"].astype(bool)
    hi = data["hand_i"].astype(int)
    n = 0
    for k in range(1, len(ts)):
        if not (w0 <= ts[k] <= w1):
            continue
        if det[k] and det[k - 1] and hi[k] >= 0 and hi[k - 1] >= 0 and hi[k] != hi[k - 1]:
            n += 1
    return n


def window_contact_lifts(data, w0, w1):
    """Count transitions from >0 contacts to 0 in [w0, w1]."""
    ts = data["ts"]
    count = data["count"].astype(int)
    n = 0
    for k in range(1, len(ts)):
        if w0 <= ts[k] <= w1 and count[k - 1] > 0 and count[k] == 0:
            n += 1
    return n


def window_contact_disp(data, w0, w1, res_mm):
    """Contact-centroid displacement in mm from first to last valid frame in [w0, w1]."""
    ts = data["ts"]
    contacts = data["contacts"].astype(float)
    pts = []
    for k in range(len(ts)):
        if not (w0 <= ts[k] <= w1):
            continue
        c = contacts[k]
        v = ~np.isnan(c[:, 0])
        if v.any():
            pts.append((float(c[v][:, 0].mean()) / res_mm,
                        float(c[v][:, 1].mean()) / res_mm))
    if len(pts) < 2:
        return None
    return math.hypot(pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1])


def window_net_dir(data, w0, w1, res_mm, want_count=2):
    """Net centroid direction over frames in [w0, w1] with count == want_count."""
    ts = data["ts"]
    count = data["count"].astype(int)
    contacts = data["contacts"].astype(float)
    pts = []
    for k in range(len(ts)):
        if not (w0 <= ts[k] <= w1) or count[k] != want_count:
            continue
        c = contacts[k]
        v = ~np.isnan(c[:, 0]) & ~np.isnan(c[:, 1])
        if int(v.sum()) != want_count:
            continue
        pts.append((float(ts[k]),
                    float(c[v][:, 0].mean()) / res_mm,
                    float(c[v][:, 1].mean()) / res_mm))
    if len(pts) < 2:
        return dict(frames=len(pts), dx=0.0, dy=0.0, dist=0.0, dir="none")
    dx = pts[-1][1] - pts[0][1]
    dy = pts[-1][2] - pts[0][2]
    dist = math.hypot(dx, dy)
    return dict(frames=len(pts), dx=dx, dy=dy, dist=dist,
                dir=fourway(dx, dy) if dist >= 0.5 else "none")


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
        # Trial v2 net direction: first to last frame with count == n_first.
        net_dx = net_dy = 0.0
        net_dir = "-"
        peak500_dir = "-"
        peak500_mm = 0.0
        swipe_begin_dir = "-"
        lower_frames = 0
        lower_any_n = None
        if nn[0] >= 3:
            nf = int(nn[0])
            nf_j = [j for j in range(len(idx))
                    if count[idx[j]] == nf and cen[j] is not None]
            if len(nf_j) >= 2:
                net_dx = cen[nf_j[-1]][0] - cen[nf_j[0]][0]
                net_dy = cen[nf_j[-1]][1] - cen[nf_j[0]][1]
                net_dir = (fourway(net_dx, net_dy)
                           if math.hypot(net_dx, net_dy) >= 0.5 else "none")
            pts = [(float(tt[j]), cen[j][0], cen[j][1]) for j in nf_j]
            peak500_dir = "none"
            peak_end_j = None
            best = -1.0
            if len(pts) >= 2:
                for a_i in range(len(pts)):
                    b_i = a_i
                    while (b_i + 1 < len(pts)
                           and pts[b_i + 1][0] - pts[a_i][0] <= 0.5 + 1e-6):
                        b_i += 1
                    if b_i > a_i:
                        d = math.hypot(pts[b_i][1] - pts[a_i][1],
                                       pts[b_i][2] - pts[a_i][2])
                        if d > best:
                            best = d
                            peak_end_j = nf_j[b_i]
                            peak_dx = pts[b_i][1] - pts[a_i][1]
                            peak_dy = pts[b_i][2] - pts[a_i][2]
                if best >= 0.0:
                    peak500_mm = best
                    peak500_dir = fourway(peak_dx, peak_dy) if best >= 0.5 else "none"
            swipe_begin_dir = "none"
            cum = 0.0
            for q in range(1, len(pts)):
                cum += math.hypot(pts[q][1] - pts[q - 1][1],
                                  pts[q][2] - pts[q - 1][2])
                if cum >= 2.0 - 1e-9:
                    bdx = pts[q][1] - pts[0][1]
                    bdy = pts[q][2] - pts[0][2]
                    swipe_begin_dir = (fourway(bdx, bdy)
                                       if math.hypot(bdx, bdy) > 1e-9 else "none")
                    break
            if peak_end_j is not None:
                lower = [j for j in range(peak_end_j + 1, len(idx))]
                lower_frames = len(lower)
                lower_any_n = any(count[idx[j]] >= nf for j in lower)
            else:
                lower_any_n = False
        runs.append(dict(start=float(ts[a]), end=float(ts[b]), dur=float(ts[b] - ts[a]),
                         counts=sorted(set(int(x) for x in nn)),
                         n_first=int(nn[0]), dx=dx, dy=dy, dist=math.hypot(dx, dy),
                         dir_full=compass8(dx, dy),
                         dir300=compass8(*d3), mm300=math.hypot(*d3),
                         cls=cls, cls_t=(None if cls_t is None else float(cls_t - two[0][0])),
                         swipe=swipe, net_dx=net_dx, net_dy=net_dy, net_dir=net_dir,
                         peak500_dir=peak500_dir, peak500_mm=peak500_mm,
                         swipe_begin_dir=swipe_begin_dir,
                         lower_frames=lower_frames, lower_any_n=lower_any_n,
                         changes=changes, presses=presses, releases=releases,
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
    res["hand_identity"] = hand_identity(data, res)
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
    hid = res.get("hand_identity")
    lines.append("(h) hand identity:")
    if hid is None:
        lines.append("    not stored in this log (old log format)")
    else:
        if hid["frames_two"] is not None:
            lines.append("    frames with 2 hands: %d of %d" % (hid["frames_two"], hid["frames"]))
        else:
            lines.append("    frames with 2 hands: not stored")
        lines.append("    chosen-hand index switches between consecutive detected frames: %d"
                     % len(hid["switches"]))
        for s in hid["switches"][:20]:
            lines.append("        at log t=%.2f s: index %d -> %d"
                         % (s["t"], s["prev"], s["now"]))
        if len(hid["switches"]) > 20:
            lines.append("        ... %d more" % (len(hid["switches"]) - 20))
        lines.append("    handedness label switches: %d" % len(hid["label_switches"]))
        lines.append("    hand-centre jumps > %.2f ROI: %d (gap %d, consecutive %d); "
                     "with a chosen-hand index switch: %d (gap %d, consecutive %d)"
                     % (HAND_JUMP_ROI, len(hid["jumps"]), hid["gap_jumps"],
                        hid["con_jumps"], len(hid["switch_jumps"]),
                        hid["gap_switch_jumps"], hid["con_switch_jumps"]))
        if hid.get("sticky_diff") is not None:
            lines.append("    sticky replay (0.25 ROI, 10 frames): frames where the choice "
                         "differs from the logged default: %d; switches: %d"
                         % (hid["sticky_diff"], hid["sticky_switches"]))
    return "\n".join(lines)


MARK_WINDOW_S = 3.0
CURSOR_OUTLIER_PX = 100.0


def load_marks(path):
    """Read a marks file: one wall-clock epoch per line (blank lines ignored)."""
    out = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                out.append(float(line))
            except ValueError:
                continue
    return out


def marks_timeline(data, marks, cursor=None, window=MARK_WINDOW_S,
                   outlier_px=CURSOR_OUTLIER_PX):
    """Compact timeline of engine events in the window before each mark."""
    started = data.get("started")
    ts = data["ts"]
    count = data["count"].astype(int)
    click = data["click"].astype(bool)
    n = len(ts)
    n_hands = data.get("n_hands")
    hand_i = data.get("hand_i")
    det = data["det"].astype(bool)
    if started is None:
        return dict(started=None, marks=list(marks), window=window, items=[],
                    ranking=[], cursor_used=bool(cursor))
    started = float(started)
    wall = started + ts
    out = []
    for mi, mark in enumerate(marks, 1):
        lo, hi = mark - window, mark
        items = []
        for k in range(n):
            if not (lo <= wall[k] <= hi):
                continue
            rel = wall[k] - mark
            if k > 0:
                if count[k] > 0 and count[k - 1] == 0:
                    items.append((rel, "touch-down", "count 0 -> %d" % count[k]))
                elif count[k] == 0 and count[k - 1] > 0:
                    items.append((rel, "lift", "count %d -> 0" % count[k - 1]))
                elif count[k] != count[k - 1]:
                    items.append((rel, "count-change",
                                  "count %d -> %d" % (count[k - 1], count[k])))
                if click[k] and not click[k - 1]:
                    items.append((rel, "press", ""))
                elif not click[k] and click[k - 1]:
                    items.append((rel, "release", ""))
                if (hand_i is not None and det[k] and det[k - 1]
                        and int(hand_i[k]) >= 0 and int(hand_i[k - 1]) >= 0
                        and int(hand_i[k]) != int(hand_i[k - 1])):
                    items.append((rel, "hand-switch",
                                  "index %d -> %d" % (int(hand_i[k - 1]), int(hand_i[k]))))
            if (n_hands is not None and hand_i is not None
                    and int(n_hands[k]) > 0 and int(hand_i[k]) == -1):
                items.append((rel, "rejected-frame", "n_hands=%d" % int(n_hands[k])))
        # collapse rejected frames into bursts
        keep = []
        burst = []
        for it in items:
            if it[1] == "rejected-frame":
                if burst and it[0] - burst[-1][0] > 0.15:
                    keep.append((burst[0][0], "rejected-frames",
                                 "%d frame(s) %.3f..%.3f s" % (len(burst), burst[0][0], burst[-1][0])))
                    burst = []
                burst.append(it)
            else:
                if burst:
                    keep.append((burst[0][0], "rejected-frames",
                                 "%d frame(s) %.3f..%.3f s" % (len(burst), burst[0][0], burst[-1][0])))
                    burst = []
                keep.append(it)
        if burst:
            keep.append((burst[0][0], "rejected-frames",
                         "%d frame(s) %.3f..%.3f s" % (len(burst), burst[0][0], burst[-1][0])))
        if cursor:
            pts = [(t, x, y) for t, x, y in cursor if lo <= t <= hi]
            for i in range(1, len(pts)):
                step = math.hypot(pts[i][1] - pts[i - 1][1], pts[i][2] - pts[i - 1][2])
                if step > outlier_px:
                    keep.append((pts[i][0] - mark, "outlier-cursor-step",
                                 "%.1f px" % step))
        keep.sort(key=lambda x: x[0])
        inside = (wall[0] - window <= mark <= wall[-1] + 0.5)
        out.append(dict(mark=mark, log_t=mark - started, items=keep, inside=inside))
    types = ("touch-down", "lift", "count-change", "press", "release",
             "rejected-frames", "hand-switch", "outlier-cursor-step")
    tally = {t: [0, 0] for t in types}       # marks with type, occurrences
    for item in out:
        seen = set()
        for rel, kind, detail in item["items"]:
            if kind not in tally:
                continue
            if kind == "rejected-frames":
                m = detail.split(" ", 1)[0]
                try:
                    occ = int(m)
                except ValueError:
                    occ = 1
            else:
                occ = 1
            tally[kind][1] += occ
            if kind not in seen:
                tally[kind][0] += 1
                seen.add(kind)
    ranking = sorted(tally.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))
    return dict(started=started, marks=list(marks), window=window, items=out,
                ranking=ranking, cursor_used=bool(cursor))


def marks_span(data, marks):
    """Count marks inside the log's time span [started, started + last ts]."""
    started = data.get("started")
    if started is None:
        return None, None, 0, len(marks)
    started = float(started)
    ts = data["ts"]
    end = started + float(ts[-1]) if len(ts) else started
    inside = sum(1 for m in marks if started <= m <= end)
    return started, end, inside, len(marks) - inside


def report_marks(data, res, marks, cursor=None, path=None):
    an = marks_timeline(data, marks, cursor=cursor)
    lines = []
    lines.append("(m) marks%s: n = %d (window %.1f s before each mark)"
                 % ((" from %s" % path) if path else "", len(marks), an["window"]))
    if not marks:
        lines.append("    no marks in this file")
        return "\n".join(lines)
    if an["started"] is None:
        lines.append("    cannot align: this live log has no 'started' start time")
        return "\n".join(lines)
    n = len(marks)
    started, end, inside, outside = marks_span(data, marks)
    lines.append("    inside the log's time span (%.3f .. %.3f): %d; outside: %d"
                 % (started, end, inside, outside))
    if inside == 0:
        lines.append("    WARNING: NONE of the %d marks fall inside this log's time span. "
                     "This marks file belongs to another log (check the epoch)." % n)
    if n < 10:
        lines.append("    n = %d is small: no inference; list only, exploratory" % n)
    if not an["cursor_used"]:
        lines.append("    cursor not given: outlier cursor steps not checked")
    else:
        lines.append("    outlier cursor step threshold: > %.0f px between samples"
                     % CURSOR_OUTLIER_PX)
    for i, item in enumerate(an["items"], 1):
        where = "" if item["inside"] else "  [OUTSIDE LOG WINDOW]"
        lines.append("    mark %d: wall %.3f  log t %.2f s  events %d%s"
                     % (i, item["mark"], item["log_t"], len(item["items"]), where))
        for rel, kind, detail in item["items"]:
            lines.append("        %+7.3f s  %-20s %s" % (rel, kind, detail))
    lines.append("    event types that precede marks (marks with type / occurrences):")
    for kind, (nm, occ) in an["ranking"]:
        lines.append("        %-20s %2d/%d marks  %d occurrence(s)" % (kind, nm, n, occ))
    return "\n".join(lines)


def press_count(data):
    """Number of presses in the log (click false -> true frames)."""
    click = data["click"].astype(bool)
    if len(click) == 0:
        return 0
    prev = np.r_[False, click[:-1]]
    return int(np.sum(click & ~prev))


def report_intended_clicks(data, intended):
    """Self-reported intended clicks vs presses in the log (descriptive)."""
    p = press_count(data)
    lines = []
    lines.append("(i) intended clicks (self-reported): %d" % int(intended))
    lines.append("    presses in log (click false -> true): %d" % p)
    lines.append("    difference (presses - intended): %+d" % (p - int(intended)))
    lines.append("    self-reported only: there is no automatic count of unintended presses")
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


def hypr_log_end(path):
    """Latest time the hypr log is known to cover (last event or '# stopped')."""
    end = None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                if line.startswith("# stopped"):
                    parts = line.split()
                    if len(parts) >= 3:
                        try:
                            t = float(parts[2])
                        except ValueError:
                            continue
                        end = t if end is None else max(end, t)
                    continue
                if line.startswith("#"):
                    continue
                parts = line.split(None, 1)
                if len(parts) < 2:
                    continue
                try:
                    t = float(parts[0])
                except ValueError:
                    continue
                end = t if end is None else max(end, t)
    except OSError:
        return None
    return end


HYPR_PAIR_S = 0.05


def hypr_start_workspace(path):
    """Read '# start_workspace <id>' from a hypr log, or None."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line.startswith("# start_workspace"):
                    continue
                parts = line.split()
                if len(parts) >= 3:
                    try:
                        return int(parts[2])
                    except ValueError:
                        return None
    except OSError:
        return None
    return None


def workspace_id_from_event(event):
    """Workspace id from workspace>>id or workspacev2>>id,name, else None."""
    for prefix in ("workspacev2>>", "workspace>>"):
        if event.startswith(prefix):
            first = event[len(prefix):].split(",", 1)[0].strip()
            try:
                return int(first)
            except ValueError:
                return None
    return None


def workspace_transitions(events, start_workspace=None, pair_window=HYPR_PAIR_S):
    """Workspace switches with from -> to ids, using the logged start id."""
    prev = start_workspace
    out = []
    for t, ev in workspace_switches(events, pair_window=pair_window):
        to = workspace_id_from_event(ev)
        if to is None:
            continue
        out.append(dict(t=t, event=ev, frm=prev, to=to))
        prev = to
    return out


def workspace_switches(events, pair_window=HYPR_PAIR_S):
    """Count one workspace switch per workspacev2 line.

    Hyprland emits both workspace>> and workspacev2>> for one switch.  Use
    workspacev2 alone for a pair, and fall back to workspace>> only when no
    workspacev2 line is near it.  Never double-count a pair.
    """
    v2 = [(t, ev) for t, ev in events if ev.startswith("workspacev2>>")]
    out = list(v2)
    for t, ev in events:
        if not ev.startswith("workspace>>"):
            continue
        if any(abs(t - t2) <= pair_window for t2, _ in v2):
            continue
        out.append((t, ev))
    out.sort(key=lambda x: x[0])
    return out


HAND_JUMP_ROI = 0.25


def hand_centre_uv(lm_k, roi):
    """Hand-centre (mean of 21 landmarks) in ROI-normalised coordinates."""
    x = float(np.mean(lm_k[:, 0]))
    y = float(np.mean(lm_k[:, 1]))
    return ((x - roi[0]) / (roi[2] - roi[0]),
            (y - roi[1]) / (roi[3] - roi[1]))


def hand_jumps(data, roi, threshold=HAND_JUMP_ROI):
    """Hand-centre jumps > threshold ROI between detected frames."""
    ts = data["ts"]
    lm = data["lm"]
    det = data["det"].astype(bool)
    idx = [k for k in range(len(ts)) if det[k]]
    out = []
    prev = None
    for k in idx:
        if prev is not None:
            c0 = hand_centre_uv(lm[prev], roi)
            c1 = hand_centre_uv(lm[k], roi)
            d = math.hypot(c1[0] - c0[0], c1[1] - c0[1])
            if d > threshold:
                gap = any(not det[m] for m in range(prev + 1, k))
                out.append(dict(k=k, prev=prev, t=float(ts[k]), dist_mm=float(d),
                                gap=bool(gap)))
        prev = k
    return out


def hand_identity(data, res):
    """Report hand count, chosen-hand switches and jump coincidence."""
    keys = ("n_hands", "hand_i", "hand_label", "hand_score")
    if not any(k in data for k in keys):
        return None
    ts = data["ts"]
    det = data["det"].astype(bool)
    n = len(ts)
    cst = data.get("constants") or {}
    roi = cst.get("ROI", campad.ROI)
    n_hands = data.get("n_hands")
    hand_i = data.get("hand_i")
    hand_label = data.get("hand_label")
    frames_two = int(np.sum(n_hands == 2)) if n_hands is not None else None
    switches, label_switches = [], []
    hi = hand_i.astype(int) if hand_i is not None else None
    labels = [str(x) for x in hand_label] if hand_label is not None else None
    for k in range(1, n):
        if not det[k] or not det[k - 1]:
            continue
        if hi is not None and hi[k] >= 0 and hi[k - 1] >= 0 and hi[k] != hi[k - 1]:
            switches.append(dict(t=float(ts[k]), prev=int(hi[k - 1]), now=int(hi[k])))
        if (labels is not None and labels[k] and labels[k - 1]
                and labels[k] != labels[k - 1]):
            label_switches.append(dict(t=float(ts[k]), prev=labels[k - 1], now=labels[k]))
    jumps = hand_jumps(data, roi)
    sw_jumps = [j for j in jumps
                if hi is not None and hi[j["k"]] >= 0 and hi[j["prev"]] >= 0
                and hi[j["k"]] != hi[j["prev"]]]
    sticky_diff = sticky_switches = None
    if "hand_centres" in data and hi is not None:
        try:
            replay = campad.replay_sticky_hand(data["hand_centres"], hi)
            sticky_diff = sum(1 for k in range(n) if int(replay[k]) != int(hi[k]))
            sticky_switches = sum(1 for k in range(1, n)
                                  if replay[k] >= 0 and replay[k - 1] >= 0
                                  and replay[k] != replay[k - 1])
        except Exception:                              # noqa: BLE001
            sticky_diff = sticky_switches = None
    return dict(frames=n, frames_two=frames_two, switches=switches,
                label_switches=label_switches, jumps=jumps, switch_jumps=sw_jumps,
                gap_jumps=sum(1 for j in jumps if j["gap"]),
                con_jumps=sum(1 for j in jumps if not j["gap"]),
                gap_switch_jumps=sum(1 for j in sw_jumps if j["gap"]),
                con_switch_jumps=sum(1 for j in sw_jumps if not j["gap"]),
                sticky_diff=sticky_diff, sticky_switches=sticky_switches)


def window_hand(data, a, b):
    """Counts of (hand index, handedness) over detected frames in [a, b]."""
    if "hand_i" not in data:
        return None
    ts = data["ts"]
    det = data["det"].astype(bool)
    hi = data["hand_i"].astype(int)
    labels = ([str(x) for x in data["hand_label"]] if "hand_label" in data
              else [""] * len(ts))
    counts = {}
    for k in range(len(ts)):
        if a <= ts[k] <= b and det[k] and hi[k] >= 0:
            key = (int(hi[k]), labels[k])
            counts[key] = counts.get(key, 0) + 1
    return counts


def hypr_align(data, res, events, window=2.0, start_workspace=None):
    """For each n>=3 touch-down (n_first >= 3), list Hyprland events 0..window s after it.

    Clock alignment: live-log wall time = log['started'] + frame ts.
    Accuracy is about one camera frame (frame gap p95), plus the time from
    LiveLogger init to the first camera frame, which is not stored.
    """
    started = data.get("started")
    rows = []
    transitions = workspace_transitions(events, start_workspace)
    if started is None:
        return dict(started=None, rows=rows, window=window, events=len(events),
                    start_workspace=start_workspace, transitions=transitions)
    started = float(started)
    for i, r in enumerate(res["runs"], 1):
        if r["n_first"] < 3:
            continue
        w0 = started + r["start"]
        near = [(t, ev) for t, ev in events if 0.0 <= t - w0 <= window]
        rows.append(dict(run=i, start=r["start"], wall=w0, n_first=r["n_first"],
                         swipe=r["swipe"], events=near))
    return dict(started=started, rows=rows, window=window, events=len(events),
                start_workspace=start_workspace, transitions=transitions)


def report_hypr(data, res, hypr, path):
    lines = []
    lines.append("(f) Hyprland events within %.1f s after each n>=3 touch-down: %s"
                 % (hypr["window"], path))
    if hypr.get("start_workspace") is not None:
        lines.append("    start workspace: %s" % hypr["start_workspace"])
    if hypr.get("started") is None:
        lines.append("    cannot align: this live log has no 'started' start time")
        return "\n".join(lines)
    trans = {(x["t"], x["event"]): x for x in hypr.get("transitions", [])}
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
            tr = trans.get((t, ev))
            extra = ("  [workspace %s -> %s]" % (tr["frm"], tr["to"])
                     if tr else "")
            lines.append("        +%.3f s  %s%s" % (t - r["wall"], ev, extra))
    return "\n".join(lines)


BINDS = {3: {"left", "right", "up", "down"}, 4: {"up", "down"}}
REACTION_S = 2.0


def load_cues(path):
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    cues = data.get("cues", []) if isinstance(data, dict) else data
    return dict(started=data.get("started") if isinstance(data, dict) else None,
                script_version=(int(data.get("script_version", 1) or 1)
                                if isinstance(data, dict) else 1),
                cues=list(cues))


def press_release_times(data):
    ts = data["ts"]
    click = data["click"].astype(bool)
    presses, releases = [], []
    for k in range(len(ts)):
        on = bool(click[k])
        prev = bool(click[k - 1]) if k > 0 else False
        if on and not prev:
            presses.append(float(ts[k]))
        if prev and not on:
            releases.append(float(ts[k]))
    return presses, releases


def press_release_pairs(data):
    """Attribute each release to the press that opened its click run."""
    ts = data["ts"]
    click = data["click"].astype(bool)
    pairs = []
    open_t = None
    for k in range(len(ts)):
        on = bool(click[k])
        prev = bool(click[k - 1]) if k > 0 else False
        if on and not prev:
            open_t = float(ts[k])
        if prev and not on and open_t is not None:
            pairs.append((open_t, float(ts[k])))
            open_t = None
    if open_t is not None:
        pairs.append((open_t, None))
    return pairs


TASKS_TYPES = ("T1 CLICK", "T2 NO-CLICK", "T3 NATURAL", "T4 REST",
               "T5 DOUBLE-CLICK")


def replay_latch_frames(data):
    """Replay GestureEngine on logged accepted lm for TASKS pinch-latch detail."""
    if "lm" not in data or "hand_i" not in data:
        return None
    ts = data["ts"].astype(float)
    lm = data["lm"].astype(float)
    hi = data["hand_i"].astype(int)
    n = len(ts)
    eng = campad.GestureEngine(640.0 / 480.0)
    r_cnt = np.zeros(n, dtype=int)
    r_clk = np.zeros(n, dtype=bool)
    r_flg = np.zeros((n, 4), dtype=bool)
    latch = np.full(n, -1, dtype=int)
    cur = -1
    prev = False
    for k in range(n):
        lmk = ([(float(x), float(y)) for x, y in lm[k]]
               if hi[k] >= 0 and np.isfinite(lm[k]).all() else None)
        contacts, click, info = eng.update(lmk, float(ts[k]))
        r_cnt[k] = len(contacts)
        r_clk[k] = bool(click)
        fl = info.get("flags") if lmk is not None else None
        r_flg[k] = np.array(fl, bool) if fl else np.zeros(4, bool)
        if eng.pinched and not prev:
            cur = k
        if not eng.pinched:
            cur = -1
        latch[k] = cur
        prev = eng.pinched
    cnt = data["count"].astype(int)
    cap = int(cnt.max()) if n else 0
    m_clk = int(np.sum(r_clk != data["click"].astype(bool)))
    m_flg = int(np.sum(np.any(r_flg != data["flags"].astype(bool), axis=1)))
    m_cnt = int(np.sum(np.minimum(r_cnt, cap) != cnt))
    return dict(valid=(m_clk == 0 and m_flg == 0 and m_cnt == 0),
                m_clk=m_clk, m_flg=m_flg, m_cnt=m_cnt, cap=cap,
                latch=latch, r_cnt=r_cnt, r_clk=r_clk)


def _in(t, a, b):
    return a <= t <= b


def _pair_times(times, gap_s=0.6):
    """Greedy pairs of consecutive press times less than gap_s apart."""
    t = sorted(float(x) for x in times)
    pairs = []
    i = 0
    while i + 1 < len(t):
        if t[i + 1] - t[i] < gap_s:
            pairs.append((t[i], t[i + 1]))
            i += 2
        else:
            i += 1
    return pairs


def _tasks_window(cue, next_start, started):
    """Cue window [w0, w1] in log time. T5 starts at its 60 s task phase."""
    w0 = float(cue["start"]) - started
    if cue.get("type") == "T5 DOUBLE-CLICK":
        phases = cue.get("phases") or []
        if phases:
            w0 = float(phases[-1]["start"]) - started
    w1 = float(cue["end"]) + REACTION_S - started
    if next_start is not None:
        w1 = min(w1, next_start - started)
    return w0, w1


def _jitter(data, a, b):
    """Centroid step in mm per frame inside log-time window [a, b]."""
    ts = data["ts"]
    count = data["count"].astype(int)
    contacts = data["contacts"].astype(np.float64)
    det = data.get("det")
    res_mm = float(data["constants"].get("PAD_RES", campad.PAD_RES)) if data.get("constants") else float(campad.PAD_RES)
    steps = []
    prev = None
    for k in range(len(ts)):
        if not (a <= ts[k] <= b):
            prev = None
            continue
        tracked = bool(det[k]) if det is not None else True
        if not tracked or count[k] <= 0:
            prev = None
            continue
        pts = contacts[k]
        valid = ~np.isnan(pts[:, 0]) & ~np.isnan(pts[:, 1])
        if not valid.any():
            prev = None
            continue
        cen = (float(pts[valid][:, 0].mean()), float(pts[valid][:, 1].mean()))
        if prev is not None and prev[0] == count[k]:
            steps.append(math.hypot(cen[0] - prev[1][0], cen[1] - prev[1][1]) / res_mm)
        prev = (int(count[k]), cen)
    return steps


def score_cues(data, res, cues_data, hypr_events=None, cursor=None, monitor=None,
               hypr_end=None, swipe_net=None, hypr_start_ws=None):
    """Score a live log against a cues JSON (rules: trial_criteria.md)."""
    started = data.get("started")
    if started is None:
        raise ValueError("live log has no 'started' start time")
    started = float(started)
    ts = data["ts"]
    count = data["count"].astype(int)
    runs = res["runs"]
    res_mm = (float(data["constants"].get("PAD_RES", campad.PAD_RES))
              if data.get("constants") else float(campad.PAD_RES))
    script_version = int(cues_data.get("script_version", 1) or 1)
    if swipe_net is None:
        swipe_net = script_version >= 2
    presses, releases = press_release_times(data)
    pair_map = {p: r for p, r in press_release_pairs(data)}
    cues = cues_data["cues"]
    out = []
    next_starts = [float(cues[i + 1]["start"]) if i + 1 < len(cues) else None
                   for i in range(len(cues))]
    tasks_cues = any(c.get("type") in TASKS_TYPES for c in cues)
    replay = replay_latch_frames(data) if tasks_cues else None
    tasks_used_presses = set()
    for ci, c in enumerate(cues):
        w0, w1 = _tasks_window(c, next_starts[ci], started)
        wruns = [r for r in runs if _in(r["start"], w0, w1)]
        wp = [t for t in presses if _in(t, w0, w1)]
        wrel = [t for t in releases if _in(t, w0, w1)]
        ctype = c.get("type", "")
        exp = c.get("expect") or {}
        row = dict(cue_id=c.get("cue_id"), type=ctype, text=c.get("text", ""),
                   start=float(c["start"]), end=float(c["end"]),
                   w0=w0, w1=w1, runs=wruns, presses=wp, releases=wrel)
        row["cursor"] = (cursor_stats(cursor, started, w0, w1, monitor)
                         if cursor is not None else None)
        row["contact_disp_mm"] = window_contact_disp(data, w0, w1, res_mm)
        row["contact_lifts"] = window_contact_lifts(data, w0, w1)
        row["hand_switches"] = window_hand_switches(data, w0, w1)
        inwin = (ts >= w0) & (ts <= w1)
        row["frames_window"] = int(inwin.sum())
        row["frames_contact"] = int(np.sum(count[inwin] > 0))
        if "n_hands" in data and "hand_i" in data:
            nh = data["n_hands"].astype(int)
            hi = data["hand_i"].astype(int)
            row["frames_no_detection"] = int(np.sum(nh[inwin] == 0))
            row["frames_rejected_hand"] = int(np.sum((nh[inwin] > 0) & (hi[inwin] == -1)))
            row["rejected_stored"] = True
        else:
            det = data.get("det")
            row["frames_no_detection"] = (int(np.sum(~det[inwin].astype(bool)))
                                           if det is not None else None)
            row["frames_rejected_hand"] = None
            row["rejected_stored"] = False
        exp_contacts = exp.get("contacts")
        if exp_contacts is not None:
            imax = int(exp_contacts)
        else:
            imax = {"DRAG": 1, "SCROLL": 2, "SWIPE3": 3, "SWIPE4": 4}.get(ctype)
        row["intended_max"] = imax
        if imax is not None:
            row["extra_finger_frames"] = int(np.sum(count[inwin] > imax))
        else:
            row["extra_finger_frames"] = None
        row["hand_counts"] = window_hand(data, w0, w1)
        if ctype in TASKS_TYPES:
            row["success"] = None
            wp = [t for t in wp if float(t) not in tasks_used_presses]
            tasks_used_presses.update(float(t) for t in wp)
            row["presses"] = wp
            dur_s = max(float(w1 - w0), 1e-9)
            row["block_s"] = dur_s
            row["presses_per_min"] = len(wp) / (dur_s / 60.0)
            row["touchdowns"] = len(wruns)
            lifts = row["contact_lifts"]
            row["lifts_per_min"] = ((lifts / (dur_s / 60.0))
                                    if lifts is not None else None)
            fw = row["frames_window"]
            nd = row.get("frames_no_detection")
            rj = row.get("frames_rejected_hand")
            row["pct_detected"] = row["pct_rejected"] = row["pct_lost"] = None
            if fw > 0 and nd is not None and rj is not None:
                row["pct_detected"] = 100.0 * (fw - nd - rj) / fw
                row["pct_rejected"] = 100.0 * rj / fw
                row["pct_lost"] = 100.0 * nd / fw
            click_arr = data["click"].astype(bool)
            pidx = np.flatnonzero(click_arr & ~np.r_[False, click_arr[:-1]])
            nh_arr = data["n_hands"].astype(int) if "n_hands" in data else None
            hi_arr = data["hand_i"].astype(int) if "hand_i" in data else None
            fl_arr = data["flags"].astype(bool) if "flags" in data else None
            details = []
            for p in pidx:
                tp = float(ts[p])
                if not _in(tp, w0, w1):
                    continue
                j = int(p) + 1
                while j < len(ts) and click_arr[j]:
                    j += 1
                dms = (float(ts[j]) - tp) * 1000.0 if j < len(ts) else None
                latched = None
                if replay is not None and replay["valid"]:
                    lf = int(replay["latch"][p])
                    latched = bool(lf >= 0 and count[lf] == 0)
                details.append(dict(
                    t=round(tp, 3),
                    frame=int(p),
                    dur_ms=None if dms is None else round(dms, 1),
                    index_flag=(bool(fl_arr[p, 0]) if fl_arr is not None else None),
                    latched_zero=latched,
                    n_hands=None if nh_arr is None else int(nh_arr[p]),
                    hand_i=None if hi_arr is None else int(hi_arr[p]),
                    count=int(count[p]),
                    flags=("".join("1" if v else "0" for v in fl_arr[p])
                           if fl_arr is not None else None)))
            row["press_details"] = details
            ans = c.get("answer") or {}
            row["n_answer"] = ans.get("n") if isinstance(ans, dict) else None
            row["n_answer_text"] = ans.get("text") if isinstance(ans, dict) else None
            row["presses_minus_n"] = ((len(wp) - row["n_answer"])
                                      if (ctype == "T1 CLICK"
                                          and row["n_answer"] is not None) else None)
            if ctype == "T5 DOUBLE-CLICK":
                pairs = _pair_times(wp)
                row["pairs"] = pairs
                intended = (2 * row["n_answer"]
                            if row["n_answer"] is not None else None)
                row["intended_presses"] = intended
                row["extra_presses"] = (max(0, len(wp) - intended)
                                         if intended is not None else None)
                row["missing_presses"] = (max(0, intended - len(wp))
                                           if intended is not None else None)
                trigs = []
                if replay is not None and replay["valid"] and "pinch" in data:
                    pinch_log = data["pinch"].astype(float)
                    for pdd in details:
                        p = int(pdd["frame"])
                        L = (int(replay["latch"][p])
                             if replay["latch"][p] >= 0 else -1)
                        if L < 0:
                            for j in range(p, -1, -1):
                                if replay["latch"][j] >= 0:
                                    L = int(replay["latch"][j])
                                    break
                        vals = []
                        if L >= 0:
                            if L >= 1:
                                vals.append(float(pinch_log[L - 1]))
                            vals.append(float(pinch_log[L]))
                        vals = [v for v in vals if np.isfinite(v)]
                        mt = float(min(vals)) if vals else None
                        pdd["min_trigger_ratio"] = mt
                        if mt is not None:
                            trigs.append(mt)
                row["trigger_ratios"] = trigs
        elif ctype == "OUT":
            row["success"] = len(wruns) == 0
        elif ctype == "ENTER":
            want = int(exp.get("contacts", 0))
            hit = [r for r in wruns if r["n_first"] == want]
            bad3 = (want < 3 and any(r["n_first"] >= 3 for r in wruns))
            row["success"] = bool(hit) and not bad3
            row["want"] = want
            row["reached"] = bool(hit)
            row["unintended_n3"] = bad3
        elif ctype == "CLICK":
            old_ok = len(wp) == 1 and len(wrel) >= 1
            attr = [(float(p), pair_map.get(float(p))) for p in wp]
            attr_ok = bool(len(wp) == 1 and pair_map.get(float(wp[0])) is not None)
            row["click_attributed"] = attr
            row["click_attributed_ok"] = attr_ok
            row["click_old_success"] = old_ok
            row["success"] = attr_ok if script_version >= 2 else old_ok
            row["missed"] = len(wp) == 0
            row["extra"] = len(wp) > 1
        elif ctype == "DOUBLE-CLICK":
            row["success"] = len(wp) == 2 and len(wrel) >= 2
            row["missed"] = len(wp) < 2
            row["extra"] = len(wp) > 2
            row["released_between"] = bool(len(wp) >= 2 and any(t < wp[1] for t in wrel))
        elif ctype == "DRAG":
            hold = next((p for p in c.get("phases", []) if "HOLD" in p.get("text", "").upper()), None)
            hs = float(hold["start"]) - started if hold else w0
            he = float(hold["end"]) - started if hold else w1
            he_lim = he + REACTION_S
            if next_starts[ci] is not None:
                he_lim = min(he_lim, next_starts[ci] - started)
            rel_ok = [t for t in wrel if hs <= t <= he_lim]
            changes = sum(1 for r in wruns for ch in r.get("changes", []) if ch[1] > 0)
            row["success"] = (len(wp) == 1 and len(rel_ok) == 1 and len(wruns) == 1
                              and changes == 0)
            row["hold"] = (hs, he)
            row["release_in_hold"] = bool(rel_ok)
            row["changes"] = changes
            row["split"] = len(wruns) > 1 or changes > 0
        elif ctype == "SCROLL":
            scroll = [r for r in wruns if r.get("cls") == "scroll"]
            want = exp.get("direction")
            net = window_net_dir(data, w0, w1, res_mm, 2)
            old_ok = bool(scroll)
            old_match = bool(scroll and want and want in scroll[0].get("dir300", ""))
            new_ok = bool(want and net.get("dir") == want)
            row["scroll_net"] = net
            row["scroll_old_success"] = old_ok
            row["scroll_old_direction_match"] = old_match
            if script_version >= 2:
                row["success"] = new_ok
                row["direction_match"] = new_ok
            else:
                row["success"] = old_ok
                row["direction_match"] = old_match
            row["fragments"] = len(wruns)
        elif ctype in ("SWIPE3", "SWIPE4"):
            want_n = int(exp.get("contacts", 3 if ctype == "SWIPE3" else 4))
            want_d = exp.get("swipe")
            dir_key = "net_dir" if swipe_net else "swipe"
            matched = [r for r in wruns if r["n_first"] == want_n and r[dir_key] == want_d]
            wrong = [r for r in wruns if r["n_first"] == want_n and r[dir_key] not in (want_d, "none")]
            row["matched"] = matched
            row["wrong_direction"] = len(wrong) > 0
            row["runs_per_swipe"] = len(wruns)
            row["split"] = len(wruns) > 1
            row["missed"] = len(matched) == 0
            row["extra_in_window"] = sum(1 for r in wruns if r["n_first"] >= 3) > 1
            row["swipe_net"] = bool(swipe_net)
            ws = []
            ws_trans = []
            ws_evaluable = None
            ws_note = None
            if matched and hypr_events is not None:
                m0 = started + matched[0]["start"]
                tr_map = {(x["t"], x["event"]): x for x in
                          workspace_transitions(hypr_events, hypr_start_ws)}
                ws = [(t, ev) for t, ev in workspace_switches(hypr_events)
                      if 0.0 <= t - m0 <= REACTION_S]
                ws_trans = [tr_map[(t, ev)] for t, ev in ws if (t, ev) in tr_map]
                end = hypr_end
                if end is None and hypr_events:
                    end = max(t for t, _ in hypr_events)
                if end is not None and end < m0 + REACTION_S:
                    ws_evaluable = False
                    ws_note = ("hypr log ends at %.2f s, before the 2 s window"
                               % (end - started))
                else:
                    ws_evaluable = True
            row["workspace_events"] = ws
            row["workspace_transitions"] = ws_trans
            row["workspace_evaluable"] = ws_evaluable
            row["workspace_note"] = ws_note
            if matched:
                m = matched[0]
                row["peak500_dir"] = m.get("peak500_dir")
                row["swipe_begin_dir"] = m.get("swipe_begin_dir")
                row["lower_frames"] = m.get("lower_frames")
                row["lower_any_n"] = m.get("lower_any_n")
            need_ws = bool(exp.get("workspace_event"))
            if need_ws and hypr_events is not None and ws_evaluable is False:
                ws_ok = True                    # not evaluable, not a fail
            else:
                ws_ok = (len(ws) > 0) if (need_ws and hypr_events is not None) else True
            row["success"] = bool(matched) and len(wruns) == 1 and ws_ok
        elif ctype == "HOLD STILL":
            steps = _jitter(data, w0, w1)
            row["jitter_n"] = len(steps)
            row["jitter_p50"] = float(np.percentile(steps, 50)) if steps else None
            row["jitter_p95"] = float(np.percentile(steps, 95)) if steps else None
            row["jitter_max"] = float(max(steps)) if steps else None
            row["count_changes"] = sum(1 for r in wruns
                                       for ch in r.get("changes", []) if ch[1] > 0)
            row["not_evaluable"] = row["frames_contact"] == 0
            row["success"] = (None if row["not_evaluable"]
                              else len(wp) == 0 and row["count_changes"] == 0)
        elif ctype in ("SWEEP", "DISTRACTOR"):
            row["success"] = None
        else:
            row["success"] = None
        out.append(row)
    # global counts
    def _win(i):
        return _tasks_window(cues[i], next_starts[i], started)
    swipe_windows = [_win(i) for i, c in enumerate(cues)
                     if c.get("type") in ("SWIPE3", "SWIPE4")]
    nonswipe = [_win(i) for i, c in enumerate(cues)
                if c.get("type") not in ("SWIPE3", "SWIPE4")]
    nonswipe_s = sum(b - a for a, b in nonswipe)
    unintended_n3 = [r for r in runs if r["n_first"] >= 3
                     and any(_in(r["start"], a, b) for a, b in nonswipe)]
    extra_swipes = [r for r in runs if r["n_first"] >= 3
                    and any(_in(r["start"], a, b) for a, b in nonswipe)]
    for i, c in enumerate(cues):
        if c.get("type") not in ("SWIPE3", "SWIPE4"):
            continue
        a, b = _win(i)
        n3 = [r for r in runs if r["n_first"] >= 3 and _in(r["start"], a, b)]
        if len(n3) > 1:
            extra_swipes.extend(n3[1:])
    click_windows = [_win(i) for i, c in enumerate(cues)
                     if c.get("type") in ("CLICK", "DOUBLE-CLICK", "DRAG")]
    stray = [t for t in presses if not any(_in(t, a, b) for a, b in click_windows)]
    pooled = {}
    for r in out:
        if r["type"] == "HOLD STILL":
            # recompute pooled by contact count later from per-cue steps is not kept;
            # pool the per-cue stats by expected count using raw windows
            pass
    # pooled jitter per contact count over HOLD STILL cues
    for i, c in enumerate(cues):
        if c.get("type") != "HOLD STILL":
            continue
        a, b = _win(i)
        steps = _jitter(data, a, b)
        want = int((c.get("expect") or {}).get("contacts", 0))
        pooled.setdefault(want, []).extend(steps)
    pooled_stats = {}
    for want, steps in pooled.items():
        pooled_stats[want] = dict(n=len(steps),
                                  p50=float(np.percentile(steps, 50)) if steps else None,
                                  p95=float(np.percentile(steps, 95)) if steps else None,
                                  max=float(max(steps)) if steps else None)
    fragmentation = {}
    for ctype in ("SCROLL", "DRAG", "SWIPE3", "SWIPE4", "HOLD STILL"):
        rows = [r for r in out if r["type"] == ctype]
        if not rows:
            continue
        runs_n = [len(r["runs"]) for r in rows]
        extra_n = [r["extra_finger_frames"] or 0 for r in rows]
        fragmentation[ctype] = dict(
            n=len(rows), runs=runs_n, extra=extra_n,
            cues_extra=sum(1 for r in rows if (r["extra_finger_frames"] or 0) > 0))
    max_count = int(data["count"].max()) if len(data["count"]) else 0
    expects_n3 = (any(int((c.get("expect") or {}).get("contacts", 0)) >= 3 for c in cues)
                  or any(c.get("type") in ("SWIPE3", "SWIPE4") for c in cues))
    if max_count < 3:
        n3_status = "not applicable (log max count %d)" % max_count
    elif expects_n3:
        n3_status = "not applicable (script expects n>=3 contacts)"
    else:
        n3_status = "ok"
    whole_n3 = []
    whole_span_s = 0.0
    whole_per_min = None
    if n3_status == "ok" and cues:
        span0 = min(float(c["start"]) for c in cues) - started
        span1 = max(float(c["end"]) for c in cues) + REACTION_S - started
        if len(ts):
            span1 = min(span1, float(ts[-1]))
        span0 = max(span0, 0.0)
        whole_span_s = max(span1 - span0, 0.0)
        whole_n3 = [r for r in runs if r["n_first"] >= 3
                    and _in(r["start"], span0, span1)]
        if whole_span_s > 0:
            whole_per_min = len(whole_n3) / (whole_span_s / 60.0)
    return dict(started=started, rows=out, stray=stray,
                unintended_n3=unintended_n3, extra_swipes=extra_swipes,
                nonswipe_s=nonswipe_s,
                unintended_n3_per_min=(len(unintended_n3) / (nonswipe_s / 60.0)
                                       if nonswipe_s > 0 else None),
                n3_metric_status=n3_status,
                whole_script_n3=whole_n3,
                whole_script_span_s=whole_span_s,
                whole_script_n3_per_min=whole_per_min,
                pooled_jitter=pooled_stats, fragmentation=fragmentation,
                frame_gap_p50=res["fps"]["gap_p50"],
                frame_gap_p95=res["fps"]["gap_p95"], replay=replay)


def report_cues(data, res, sc, cues_path, hypr_path=None, cursor_path=None,
                monitor=None):
    lines = []
    lines.append("(g) scripted cues: %s" % cues_path)
    lines.append("    clock alignment: wall time = started (%.3f) + log ts; accuracy about "
                 "one frame (frame gap p50 %.1f ms, p95 %.1f ms) plus logger-init to "
                 "first-frame delay (not stored); reaction allowance %.1f s"
                 % (sc["started"], sc["frame_gap_p50"], sc["frame_gap_p95"], REACTION_S))
    if hypr_path is None:
        lines.append("    Hyprland events: not given (workspace events not scored)")
    else:
        lines.append("    Hyprland events: %s" % hypr_path)
    ok = sum(1 for r in sc["rows"] if r.get("success") is True)
    fail = sum(1 for r in sc["rows"] if r.get("success") is False)
    lines.append("    cues: %d  pass: %d  fail: %d" % (len(sc["rows"]), ok, fail))
    rep = sc.get("replay")
    if rep is not None:
        lines.append("    engine replay (TASKS press latch): count mismatches %d (cap %d), "
                     "click mismatches %d, flag mismatches %d -> %s"
                     % (rep["m_cnt"], rep["cap"], rep["m_clk"], rep["m_flg"],
                        "VALID" if rep["valid"] else "INVALID"))
    lines.append("    stray presses outside CLICK/DOUBLE-CLICK/DRAG windows: %d" % len(sc["stray"]))
    for t in sc["stray"]:
        lines.append("        at log t=%.2f s" % t)
    if sc.get("n3_metric_status") == "ok":
        lines.append("    unintended n>=3 touch-downs across the whole script: %d in %.1f s "
                     "(%.2f per minute)"
                     % (len(sc["whole_script_n3"]), sc["whole_script_span_s"],
                        sc["whole_script_n3_per_min"] or 0.0))
        for r in sc["whole_script_n3"]:
            lines.append("        at log t=%.2f s n=%d" % (r["start"], r["n_first"]))
    else:
        lines.append("    unintended n>=3 per minute: %s"
                     % sc.get("n3_metric_status", "not applicable"))
    lines.append("    extra swipes (n>=3 runs not matched to a swipe cue): %d" % len(sc["extra_swipes"]))
    for r in sc["extra_swipes"]:
        lines.append("        at log t=%.2f s n=%d dir=%s" % (r["start"], r["n_first"], r["swipe"]))
    for want, st in sorted(sc["pooled_jitter"].items()):
        if st["n"]:
            lines.append("    HOLD STILL pooled n=%d: frames %d  p50 %.3f mm  p95 %.3f mm  max %.3f mm"
                         % (want, st["n"], st["p50"], st["p95"], st["max"]))
    frag = sc.get("fragmentation") or {}
    if frag:
        lines.append("    fragmentation (contact runs per cue window; extra-finger frames):")
        for ctype in ("SCROLL", "DRAG", "SWIPE3", "SWIPE4", "HOLD STILL"):
            f = frag.get(ctype)
            if not f:
                continue
            lines.append("        %-10s cues=%d  runs per cue mean=%.2f median=%.1f max=%d"
                         "  extra-finger frames=%d  cues with extra=%d"
                         % (ctype, f["n"], float(np.mean(f["runs"])),
                            float(np.median(f["runs"])), int(max(f["runs"])),
                            int(sum(f["extra"])), f["cues_extra"]))
    for r in sc["rows"]:
        tag = "PASS" if r.get("success") is True else ("FAIL" if r.get("success") is False else
              ("NOT EVAL" if r.get("not_evaluable") else "----"))
        lines.append("    cue %-2s %-12s %s  t=%.2f-%.2f  runs=%d presses=%d releases=%d"
                     % (r["cue_id"], r["type"], tag, r["start"], r["end"],
                        len(r["runs"]), len(r["presses"]), len(r["releases"])))
        if r["type"] in TASKS_TYPES:
            lines.append("        block duration=%.1f s presses=%d (%.2f/min) touchdowns=%d "
                         "lifts=%s (%.2f/min)"
                         % (r["block_s"], len(r["presses"]), r["presses_per_min"],
                            r["touchdowns"],
                            "n/a" if r["contact_lifts"] is None else r["contact_lifts"],
                            r["lifts_per_min"] or 0.0))
            if r.get("pct_detected") is not None:
                lines.append("        frames=%d detected=%.1f%% rejected=%.1f%% lost=%.1f%%"
                             % (r["frames_window"], r["pct_detected"],
                                r["pct_rejected"], r["pct_lost"]))
            if r["type"] == "T1 CLICK":
                if r.get("n_answer") is not None:
                    lines.append("        N (typed)=%d presses-N=%+d"
                                 % (r["n_answer"], r["presses_minus_n"]))
                else:
                    lines.append("        N (typed)=no answer (%s); presses-N not computable"
                                 % (r["n_answer_text"]))
            if r["type"] == "T5 DOUBLE-CLICK":
                if r.get("n_answer") is not None:
                    lines.append("        N5 (typed, not truth)=%d intended presses=2 x N5=%d "
                                 "presses=%d extra=%d missing=%d"
                                 % (r["n_answer"], r["intended_presses"],
                                    len(r["presses"]), r["extra_presses"],
                                    r["missing_presses"]))
                else:
                    lines.append("        N5 (typed, not truth)=no answer (%s); intended "
                                 "presses, extra and missing not computable"
                                 % r.get("n_answer_text"))
                lines.append("        pairs (press gap < 0.6 s)=%d vs N5=%s"
                             % (len(r.get("pairs") or []),
                                "n/a" if r.get("n_answer") is None else r["n_answer"]))
                durs = [pd.get("dur_ms") for pd in r.get("press_details", [])
                        if pd.get("dur_ms") is not None]
                if durs:
                    lines.append("        press durations ms: n=%d min=%.1f p50=%.1f "
                                 "p95=%.1f max=%.1f"
                                 % (len(durs), min(durs),
                                    float(np.percentile(durs, 50)),
                                    float(np.percentile(durs, 95)), max(durs)))
                trigs = r.get("trigger_ratios") or []
                if trigs:
                    lines.append("        min pinch trigger ratio: n=%d min=%.4f "
                                 "p50=%.4f p95=%.4f max=%.4f"
                                 % (len(trigs), min(trigs),
                                    float(np.percentile(trigs, 50)),
                                    float(np.percentile(trigs, 95)), max(trigs)))
                else:
                    lines.append("        min pinch trigger ratio: n=0 (no pinch "
                                 "column or replay invalid)")
            for pd in r.get("press_details", []):
                trigtxt = (" min_trig=%.4f" % pd["min_trigger_ratio"]
                           if pd.get("min_trigger_ratio") is not None else "")
                lines.append("        press t=%.3fs dur=%s ms index=%s latch_count0=%s "
                             "n_hands=%s hand_i=%s count=%d flags=%s%s"
                             % (pd["t"],
                                "none" if pd["dur_ms"] is None else "%.1f" % pd["dur_ms"],
                                pd["index_flag"], pd["latched_zero"],
                                pd["n_hands"], pd["hand_i"], pd["count"],
                                pd["flags"], trigtxt))
        extra = r.get("extra_finger_frames")
        if extra is not None:
            lines.append("        intended_max=%d extra_finger_frames=%d"
                         % (r["intended_max"], extra))
        fw = r.get("frames_window")
        if fw is not None:
            nd = r.get("frames_no_detection")
            rj = r.get("frames_rejected_hand")
            lines.append("        window frames: %d contact=%s no_detection=%s rejected_hand=%s"
                         % (fw,
                            ("n/a" if r.get("frames_contact") is None else r["frames_contact"]),
                            ("n/a" if nd is None else nd),
                            ("not stored" if rj is None else rj)))
        hc = r.get("hand_counts")
        if hc is None:
            lines.append("        hand: not stored in this log")
        elif hc:
            lines.append("        hand: " + ", ".join(
                "index %d %s %d frames" % (k, lab or "?", v)
                for (k, lab), v in sorted(hc.items())))
        else:
            lines.append("        hand: none tracked in window")
        cur = r.get("cursor")
        if cur:
            lines.append("        cursor: n=%d dx=%.1f dy=%.1f dist=%.1f px"
                         % (cur["n"], cur["dx"], cur["dy"], cur["dist"]))
            if r["type"] == "HOLD STILL":
                lines.append("        cursor jitter: p50=%.2f p95=%.2f max=%.2f px"
                             % (cur["jitter_p50"], cur["jitter_p95"], cur["jitter_max"]))
            if r["type"] == "SWEEP":
                if "range_pct_w" in cur:
                    lines.append("        cursor range: x=%.1f px (%.1f%% of W) "
                                 "y=%.1f px (%.1f%% of H)"
                                 % (cur["range_x"], cur["range_pct_w"],
                                    cur["range_y"], cur["range_pct_h"]))
                else:
                    lines.append("        cursor range: x=%.1f px y=%.1f px "
                                 "(monitor size unknown)"
                                 % (cur["range_x"], cur["range_y"]))
        if r["type"] == "DISTRACTOR":
            lines.append("        distractor: contact_disp=%s mm contact_lifts=%s "
                         "hand_switches=%s"
                         % (("%.2f" % r["contact_disp_mm"])
                            if r["contact_disp_mm"] is not None else "n/a",
                            r["contact_lifts"], r["hand_switches"]))
        for run in r["runs"]:
            lines.append("        run t=%.2f dur=%.2f n=%d counts=%s cls=%s swipe=%s "
                         "net_dir=%s dir300=%s changes=%d"
                         % (run["start"], run["dur"], run["n_first"], run["counts"],
                            run["cls"], run["swipe"], run.get("net_dir", "-"),
                            run["dir300"], len(run["changes"])))
            if run.get("peak500_dir") not in (None, "-"):
                lines.append("        secondary: peak500=%s (%.1f mm) swipe_begin=%s "
                             "lowering_frames=%d lowering_count_ge_n=%s"
                             % (run["peak500_dir"], run.get("peak500_mm", 0.0),
                                run.get("swipe_begin_dir", "-"),
                                run.get("lower_frames", 0),
                                run.get("lower_any_n")))
        if r["type"] == "ENTER":
            lines.append("        want n=%d reached=%s" % (r["want"], r["reached"]))
        elif r["type"] in ("CLICK", "DOUBLE-CLICK"):
            lines.append("        missed=%s extra=%s%s" % (r["missed"], r["extra"],
                         (" released_between=%s" % r["released_between"])
                         if r["type"] == "DOUBLE-CLICK" else ""))
            if r["type"] == "CLICK":
                pairs = ", ".join("%.3f->%s" % (p, "none" if q is None else "%.3f" % q)
                                  for p, q in r.get("click_attributed", []))
                lines.append("        click attributed=%s old_rule_success=%s"
                             % (pairs or "none", r.get("click_old_success")))
        elif r["type"] == "DRAG":
            lines.append("        release_in_hold=%s changes=%d split=%s"
                         % (r["release_in_hold"], r["changes"], r["split"]))
        elif r["type"] == "SCROLL":
            lines.append("        fragments=%d direction_match=%s"
                         % (r["fragments"], r["direction_match"]))
            sn = r.get("scroll_net")
            if sn:
                lines.append("        scroll_net: dir=%s dist=%.2f mm frames=%d old_rule_success=%s"
                             % (sn.get("dir"), sn.get("dist", 0.0), sn.get("frames", 0),
                                r.get("scroll_old_success")))
        elif r["type"] in ("SWIPE3", "SWIPE4"):
            ws = r["workspace_events"]
            lines.append("        missed=%s wrong_direction=%s runs_per_swipe=%d split=%s "
                         "workspace_events=%d swipe_net=%s workspace_evaluable=%s"
                         % (r["missed"], r["wrong_direction"], r["runs_per_swipe"],
                            r["split"], len(ws), r.get("swipe_net"),
                            r.get("workspace_evaluable")))
            if r.get("workspace_note"):
                lines.append("        workspace: %s" % r["workspace_note"])
            tr_map = {(x["t"], x["event"]): x for x in r.get("workspace_transitions", [])}
            for t, ev in ws:
                tr = tr_map.get((t, ev))
                extra = (" [workspace %s -> %s]" % (tr["frm"], tr["to"])
                         if tr else "")
                lines.append("            +%.3f s %s%s"
                             % (t - (sc["started"] + r["matched"][0]["start"]), ev, extra))
        elif r["type"] == "HOLD STILL":
            if r.get("not_evaluable"):
                lines.append("        not evaluable: no contact frames in the cue window")
            if r["jitter_n"]:
                lines.append("        jitter frames=%d p50=%.3f mm p95=%.3f mm max=%.3f mm count_changes=%d"
                             % (r["jitter_n"], r["jitter_p50"], r["jitter_p95"],
                                r["jitter_max"], r["count_changes"]))
            else:
                lines.append("        jitter: no frames count_changes=%d" % r["count_changes"])
    return "\n".join(lines)


def main(argv):
    args = list(argv[1:])
    hypr_path = None
    cues_path = None
    cursor_path = None
    marks_path = None
    intended_clicks = None
    monitor = None
    swipe_net = None
    path = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--hypr-events", "--cues", "--cursor", "--monitor-size", "--marks",
                 "--intended-clicks"):
            if i + 1 >= len(args):
                print("%s needs a value" % a, file=sys.stderr)
                return 2
            val = args[i + 1]
            if a == "--hypr-events":
                hypr_path = val
            elif a == "--cues":
                cues_path = val
            elif a == "--cursor":
                cursor_path = val
            elif a == "--marks":
                marks_path = val
            elif a == "--intended-clicks":
                try:
                    intended_clicks = int(val)
                except ValueError:
                    intended_clicks = -1
                if intended_clicks < 0:
                    print("--intended-clicks needs a non-negative integer",
                          file=sys.stderr)
                    return 2
            else:
                try:
                    w, h = val.lower().split("x", 1)
                    monitor = (int(w), int(h))
                except ValueError:
                    print("--monitor-size needs WxH, e.g. 1920x1080", file=sys.stderr)
                    return 2
            i += 2
        elif a.startswith("--hypr-events="):
            hypr_path = a.split("=", 1)[1]
            i += 1
        elif a.startswith("--cues="):
            cues_path = a.split("=", 1)[1]
            i += 1
        elif a.startswith("--cursor="):
            cursor_path = a.split("=", 1)[1]
            i += 1
        elif a.startswith("--marks="):
            marks_path = a.split("=", 1)[1]
            i += 1
        elif a.startswith("--monitor-size="):
            val = a.split("=", 1)[1]
            try:
                w, h = val.lower().split("x", 1)
                monitor = (int(w), int(h))
            except ValueError:
                print("--monitor-size needs WxH, e.g. 1920x1080", file=sys.stderr)
                return 2
            i += 1
        elif a.startswith("--intended-clicks="):
            val = a.split("=", 1)[1]
            try:
                intended_clicks = int(val)
            except ValueError:
                intended_clicks = -1
            if intended_clicks < 0:
                print("--intended-clicks needs a non-negative integer",
                      file=sys.stderr)
                return 2
            i += 1
        elif a == "--swipe-net":
            swipe_net = True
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
    if intended_clicks is not None:
        print(report_intended_clicks(data, intended_clicks))
    events = None
    hypr_start_ws = None
    if hypr_path is not None:
        if not os.path.exists(hypr_path):
            print("hypr events file not found: %s" % hypr_path, file=sys.stderr)
            return 2
        events = load_hypr_events(hypr_path)
        hypr_start_ws = hypr_start_workspace(hypr_path)
        hypr = hypr_align(data, res, events, start_workspace=hypr_start_ws)
        print(report_hypr(data, res, hypr, hypr_path))
    cursor = None
    if cursor_path is not None:
        if not os.path.exists(cursor_path):
            print("cursor file not found: %s" % cursor_path, file=sys.stderr)
            return 2
        cursor = load_cursor(cursor_path)
        if monitor is None:
            monitor = monitor_size()
    if marks_path is not None:
        if not os.path.exists(marks_path):
            print("marks file not found: %s" % marks_path, file=sys.stderr)
            return 2
        marks_vals = load_marks(marks_path)
        started, end, inside, outside = marks_span(data, marks_vals)
        if marks_vals and started is not None and inside == 0:
            print("WARNING: none of the %d marks in %s fall inside this log's "
                  "time span (%.3f .. %.3f). Wrong marks file for this log? "
                  "marks_<epoch>.txt belongs to live_<epoch>.npz."
                  % (len(marks_vals), marks_path, started, end), file=sys.stderr)
        tasks_cd = None
        if cues_path is not None and os.path.exists(cues_path):
            cd = load_cues(cues_path)
            if any(c.get("type") == "T3 NATURAL" for c in cd["cues"]):
                tasks_cd = cd
        if tasks_cd is not None and started is not None:
            cl = tasks_cd["cues"]
            i3 = next(i for i, c in enumerate(cl) if c.get("type") == "T3 NATURAL")
            w0 = float(cl[i3]["start"]) - started
            w1 = float(cl[i3]["end"]) + REACTION_S - started
            if i3 + 1 < len(cl):
                w1 = min(w1, float(cl[i3 + 1]["start"]) - started)
            a3, b3 = started + w0, started + w1
            in_t3 = [m for m in marks_vals if a3 <= m <= b3]
            print("(m) T3 NATURAL window %.1f..%.1f s: %d of %d marks are in T3"
                  % (w0, w1, len(in_t3), len(marks_vals)))
            marks_vals = in_t3
        print(report_marks(data, res, marks_vals,
                           cursor=cursor, path=marks_path))
    if cues_path is not None:
        if not os.path.exists(cues_path):
            print("cues file not found: %s" % cues_path, file=sys.stderr)
            return 2
        cues_data = load_cues(cues_path)
        hypr_end = hypr_log_end(hypr_path) if hypr_path is not None else None
        sc = score_cues(data, res, cues_data, events, cursor=cursor,
                        monitor=monitor, hypr_end=hypr_end, swipe_net=swipe_net,
                        hypr_start_ws=hypr_start_ws)
        print(report_cues(data, res, sc, cues_path, hypr_path,
                          cursor_path=cursor_path, monitor=monitor))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
