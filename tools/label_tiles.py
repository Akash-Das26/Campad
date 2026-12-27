#!/usr/bin/env python3
"""Blinded tile labeller for the placement v2 decoy batch.

Offline only: no camera, no uinput, no pointer moves, no config change, nothing
deleted. Shows the raw 320x240 tiles from an fp_check batch one at a time, in a
new shuffled order with new index names, enlarged 3x with no overlay on the
tile. The window shows only "tile N of M" and the key legend. The key file and
the labels file stay separate and no label is shown to the labeller.

Keys: h = real hand, p = only part of a hand, n = no hand, u = unclear,
b = back one tile, q = save and quit. The labels file is saved after every
tile (temp file + rename), so nothing is lost on a crash. --resume continues
from the first unlabelled tile.

    .venv/bin/python label_tiles.py            # first run (builds fp_check3/)
    .venv/bin/python label_tiles.py --resume   # continue after a break
"""
import argparse
import csv
import glob
import hashlib
import os
import random
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import campad  # noqa: F401 - sets QT_QPA_PLATFORM=xcb before cv2, as campad.py
import cv2

SCALE = 3
SEED = 20261222
BATCH_NAME = "fp_check2"
OUT_NAME = "fp_check3"
KEY_FILE = "key.csv"
LABELS_FILE = "labels.csv"
KEY_HEADER = ["index", "tile", "source_tile", "source_index", "frame", "row",
              "cell", "group", "checks"]
LABEL_HEADER = ["index", "tile", "label"]
LEGEND = ("h = real hand    p = only part of a hand    n = no hand    "
          "u = unclear    b = back one tile    q = save and quit")
KEY_TO_LABEL = {"h": "real hand", "p": "part of a hand",
                "n": "not a hand", "u": "unclear"}
LABEL_KEYS = tuple(ord(k) for k in KEY_TO_LABEL)
BAR_H = 86
WINDOW = "label tiles"


def find_batch(batch=None):
    """Return the fp_check2 folder to read tiles and the source key from."""
    if batch:
        p = os.path.abspath(batch)
        if not os.path.isfile(os.path.join(p, KEY_FILE)):
            sub = os.path.join(p, BATCH_NAME)
            if os.path.isfile(os.path.join(sub, KEY_FILE)):
                return sub
        return p
    pattern = os.path.join(campad.REC_DIR, "placement2_*", BATCH_NAME, KEY_FILE)
    cands = sorted(os.path.dirname(p) for p in glob.glob(pattern))
    if not cands:
        raise SystemExit(f"no {BATCH_NAME} batch found under {campad.REC_DIR}")
    return cands[-1]


def _atomic_write_csv(path, header, rows):
    """Write a CSV to a temp file in the same folder, then rename it."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(header)
            w.writerows(rows)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def build_batch(batch_dir, out_dir, seed=SEED):
    """Copy the batch tiles under new shuffled index names; write a new key.

    Returns the new key rows ordered by index. The key file and the empty
    labels file are separate; no label is written here.
    """
    src_key_path = os.path.join(batch_dir, KEY_FILE)
    if not os.path.isfile(src_key_path):
        raise SystemExit(f"source key not found: {src_key_path}")
    with open(src_key_path, newline="", encoding="utf-8") as fh:
        src_rows = list(csv.DictReader(fh))
    if not src_rows:
        raise SystemExit(f"source key is empty: {src_key_path}")
    src_rows.sort(key=lambda r: int(r["index"]))
    order = list(range(len(src_rows)))
    rng = random.Random(seed)
    rng.shuffle(order)
    if len(order) > 1 and order == list(range(len(src_rows))):
        rng.shuffle(order)                    # a new order must not match the old
    campad.ensure_private_dir(out_dir)
    rows = []
    for k, pos in enumerate(order):
        src = src_rows[pos]
        src_tile = src["tile"]
        src_path = os.path.join(batch_dir, src_tile)
        if not os.path.isfile(src_path):
            raise SystemExit(f"source tile not found: {src_path}")
        tile = f"y{k:03d}.png"
        dst_path = os.path.join(out_dir, tile)
        shutil.copyfile(src_path, dst_path)
        os.chmod(dst_path, 0o600)
        rows.append({
            "index": k,
            "tile": tile,
            "source_tile": src_tile,
            "source_index": int(src["index"]),
            "frame": src.get("frame", ""),
            "row": src.get("row", ""),
            "cell": src.get("cell", ""),
            "group": src.get("group", ""),
            "checks": src.get("checks", ""),
        })
    key_path = os.path.join(out_dir, KEY_FILE)
    _atomic_write_csv(key_path, KEY_HEADER,
                      [[r[h] for h in KEY_HEADER] for r in rows])
    labels_path = os.path.join(out_dir, LABELS_FILE)
    _atomic_write_csv(labels_path, LABEL_HEADER, [])
    return rows


def load_key(out_dir):
    """New key rows ordered by index."""
    path = os.path.join(out_dir, KEY_FILE)
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    rows.sort(key=lambda r: int(r["index"]))
    for r in rows:
        r["index"] = int(r["index"])
    return rows


def load_labels(path):
    """Saved labels: {index: label text}. Missing file -> empty dict."""
    out = {}
    if not os.path.isfile(path):
        return out
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            lab = (row.get("label") or "").strip()
            if lab:
                out[int(row["index"])] = lab
    return out


def save_labels(out_dir, key_rows, labels):
    """Write labels.csv atomically. Only rows with a label are written."""
    path = os.path.join(out_dir, LABELS_FILE)
    rows = [[r["index"], r["tile"], labels[r["index"]]]
            for r in key_rows if r["index"] in labels]
    _atomic_write_csv(path, LABEL_HEADER, rows)
    return path


def next_unlabelled(key_rows, labels, start=0):
    """Position of the first unlabelled row at or after `start`, or None."""
    for pos in range(max(0, int(start)), len(key_rows)):
        if key_rows[pos]["index"] not in labels:
            return pos
    return None


def display_canvas(tile, number, total):
    """3x enlarged tile with no overlay; text sits in a bar below it."""
    if tile is None:
        raise ValueError("tile image is None")
    h, w = tile.shape[:2]
    big = cv2.resize(tile, (w * SCALE, h * SCALE),
                     interpolation=cv2.INTER_NEAREST)
    canvas = cv2.copyMakeBorder(big, 0, BAR_H, 0, 0, cv2.BORDER_CONSTANT,
                                value=(0, 0, 0))
    y0 = big.shape[0]
    cv2.putText(canvas, f"tile {number} of {total}", (12, y0 + 32),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(canvas, LEGEND, (12, y0 + 66), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                (220, 220, 220), 1, cv2.LINE_AA)
    return canvas


class Cv2Display:
    """Real cv2 window. Keys are read with cv2.waitKey."""

    def show(self, image):
        cv2.imshow(WINDOW, image)

    def wait(self, ms=30):
        key = cv2.waitKey(ms) & 0xFF
        if key == 255:
            try:
                visible = cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE)
            except cv2.error:
                visible = 0
            if visible < 1:
                return ord("q")           # window closed: save and quit
        return key

    def close(self):
        try:
            cv2.destroyAllWindows()
        except Exception:                 # noqa: BLE001 - keep exit clean
            pass


def run_session(out_dir, display, key_rows=None, labels=None):
    """Show tiles and save the labels file after every labelled tile."""
    if key_rows is None:
        key_rows = load_key(out_dir)
    labels_path = os.path.join(out_dir, LABELS_FILE)
    if labels is None:
        labels = load_labels(labels_path)
    pos = next_unlabelled(key_rows, labels)
    if pos is None:
        save_labels(out_dir, key_rows, labels)
        print(f"all {len(key_rows)} tiles are already labelled")
        return labels
    try:
        while pos is not None:
            row = key_rows[pos]
            tile_path = os.path.join(out_dir, row["tile"])
            tile = cv2.imread(tile_path, cv2.IMREAD_COLOR)
            if tile is None:
                raise RuntimeError(f"cannot read tile: {tile_path}")
            display.show(display_canvas(tile, pos + 1, len(key_rows)))
            key = display.wait(30)
            if key in LABEL_KEYS:
                labels[row["index"]] = KEY_TO_LABEL[chr(key)]
                save_labels(out_dir, key_rows, labels)
                print(f"tile {pos + 1} of {len(key_rows)} saved", flush=True)
                pos = next_unlabelled(key_rows, labels, start=pos + 1)
            elif key == ord("b"):
                if pos > 0:
                    pos -= 1
            elif key == ord("q"):
                break
    finally:
        try:
            save_labels(out_dir, key_rows, labels)
        except Exception:                 # noqa: BLE001 - already saved per tile
            pass
    return labels


def print_labels_info(path):
    """Print the labels file sha256 and mtime (same format as the join)."""
    with open(path, "rb") as fh:
        data = fh.read()
    mt = os.path.getmtime(path)
    print("labels file", path)
    print("sha256", hashlib.sha256(data).hexdigest())
    print("mtime", mt, time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mt)))


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="label placement v2 decoy tiles one at a time (offline)")
    ap.add_argument("--batch", help="fp_check2 folder (default: newest one)")
    ap.add_argument("--out", help="output folder (default: fp_check3 next to it)")
    ap.add_argument("--resume", action="store_true",
                    help="continue after the last saved label")
    args = ap.parse_args(argv)
    batch_dir = find_batch(args.batch)
    out_dir = (os.path.abspath(args.out) if args.out
               else os.path.join(os.path.dirname(batch_dir), OUT_NAME))
    key_path = os.path.join(out_dir, KEY_FILE)
    labels_path = os.path.join(out_dir, LABELS_FILE)
    if os.path.isfile(key_path):
        if not args.resume:
            raise SystemExit(f"refusing: {key_path} exists; use --resume to continue")
        if not os.path.isfile(labels_path):
            raise SystemExit(f"refusing: labels file missing: {labels_path}")
        key_rows = load_key(out_dir)
        labels = load_labels(labels_path)
        print(f"resuming: {len(labels)} of {len(key_rows)} tiles labelled")
    else:
        if args.resume:
            print("no saved batch to resume; building a new one")
        key_rows = build_batch(batch_dir, out_dir)
        labels = {}
        print(f"built {len(key_rows)} shuffled tiles in {out_dir}")
    display = Cv2Display()
    try:
        labels = run_session(out_dir, display, key_rows=key_rows, labels=labels)
    finally:
        display.close()
    print_labels_info(labels_path)
    print(f"saved {len(labels)} of {len(key_rows)} labels -> {labels_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
