#!/usr/bin/env python3
"""Offline tests for label_tiles.py (fake display and fake image path)."""
import contextlib
import csv
import io
import os
import tempfile
import unittest
from unittest import mock

import numpy as np

import cv2
import label_tiles


class FakeDisplay:
    """Stand-in for the cv2 window: replays keys and records shown frames."""

    def __init__(self, keys, on_show=None, on_wait=None):
        self.keys = list(keys)
        self.shown = []
        self.on_show = on_show
        self.on_wait = on_wait
        self.closed = False

    def show(self, image):
        self.shown.append(image)
        if self.on_show is not None:
            self.on_show(len(self.shown), image)

    def wait(self, ms=30):
        if self.on_wait is not None:
            self.on_wait(len(self.shown))
        if not self.keys:
            return 255
        key = self.keys.pop(0)
        if isinstance(key, BaseException):
            raise key
        if isinstance(key, str):
            return ord(key)
        return int(key)

    def close(self):
        self.closed = True


class TestLabelTiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.batch = os.path.join(self.tmp.name, "fp_check2")
        self.out = os.path.join(self.tmp.name, "fp_check3")
        os.makedirs(self.batch)
        self.n = 5
        with open(os.path.join(self.batch, "key.csv"), "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["index", "tile", "frame", "row", "cell", "group", "checks"])
            for k in range(self.n):
                w.writerow([k, f"x{k:03d}.png", 100 + k, 100 + k, 1,
                            "recovered" if k < 3 else "negative", "V2" if k < 2 else ""])
        for k in range(self.n):
            img = np.zeros((240, 320, 3), np.uint8)
            img[:, :, 0] = 20 * (k + 1)
            cv2.imwrite(os.path.join(self.batch, f"x{k:03d}.png"), img)

    def _rows(self):
        return label_tiles.build_batch(self.batch, self.out)

    def test_build_batch_new_order_new_names_and_separate_key(self):
        rows = self._rows()
        self.assertEqual(len(rows), self.n)
        self.assertEqual(sorted(r["tile"] for r in rows),
                         [f"y{k:03d}.png" for k in range(self.n)])
        self.assertEqual(sorted(r["source_index"] for r in rows),
                         list(range(self.n)))
        # a new order, not the source order
        self.assertNotEqual([r["source_index"] for r in rows], list(range(self.n)))
        for r in rows:
            got = cv2.imread(os.path.join(self.out, r["tile"]))
            src = cv2.imread(os.path.join(self.batch, r["source_tile"]))
            self.assertTrue(np.array_equal(got, src))
            self.assertEqual(os.stat(os.path.join(self.out, r["tile"])).st_mode & 0o777,
                             0o600)
        # key is a separate file; the labels file starts empty with a header
        self.assertTrue(os.path.isfile(os.path.join(self.out, "key.csv")))
        self.assertTrue(os.path.isfile(os.path.join(self.out, "labels.csv")))
        with open(os.path.join(self.out, "labels.csv"), newline="") as fh:
            self.assertEqual(list(csv.reader(fh)), [["index", "tile", "label"]])

    def test_display_canvas_enlarges_3x_with_no_overlay_on_tile(self):
        tile = np.zeros((240, 320, 3), np.uint8)
        tile[:, :, 1] = 77
        canvas = label_tiles.display_canvas(tile, 3, 143)
        big = cv2.resize(tile, (960, 720), interpolation=cv2.INTER_NEAREST)
        self.assertEqual(canvas.shape[1], 960)
        self.assertEqual(canvas.shape[0], 720 + label_tiles.BAR_H)
        # the tile area is unchanged: no text, name or number drawn on it
        self.assertTrue(np.array_equal(canvas[:720], big))
        # the legend has every key, and no label is stored in the window text
        for token in ("h = real hand", "p = only part of a hand", "n = no hand",
                      "u = unclear", "b = back one tile", "q = save and quit"):
            self.assertIn(token, label_tiles.LEGEND)

    def test_labels_saved_after_every_tile(self):
        rows = self._rows()
        counts = []

        def on_show(n, _img):
            with open(os.path.join(self.out, "labels.csv"), newline="") as fh:
                counts.append(len(list(csv.DictReader(fh))))

        disp = FakeDisplay(["h", "p", "n", "u", "q"], on_show=on_show)
        labels = label_tiles.run_session(self.out, disp, key_rows=rows)
        # before tile 1: 0 saved; before tile 2: 1; ...; before tile 5: 4
        self.assertEqual(counts, [0, 1, 2, 3, 4])
        self.assertEqual(len(labels), 4)
        self.assertEqual(labels[rows[0]["index"]], "real hand")
        self.assertEqual(labels[rows[1]["index"]], "part of a hand")
        self.assertEqual(labels[rows[2]["index"]], "not a hand")
        self.assertEqual(labels[rows[3]["index"]], "unclear")

    def test_crash_keeps_labels_and_resume_continues(self):
        rows = self._rows()
        disp = FakeDisplay(["h", "p", RuntimeError("window died")])
        with self.assertRaises(RuntimeError):
            label_tiles.run_session(self.out, disp, key_rows=rows)
        saved = label_tiles.load_labels(os.path.join(self.out, "labels.csv"))
        self.assertEqual(len(saved), 2)
        self.assertEqual(saved[rows[0]["index"]], "real hand")
        self.assertEqual(saved[rows[1]["index"]], "part of a hand")

        disp2 = FakeDisplay(["n", "u", "q"])
        labels = label_tiles.run_session(self.out, disp2, key_rows=rows)
        self.assertEqual(len(labels), 4)
        self.assertEqual(labels[rows[0]["index"]], "real hand")
        self.assertEqual(labels[rows[2]["index"]], "not a hand")
        self.assertEqual(labels[rows[3]["index"]], "unclear")
        # resume started at the first unlabelled tile (tile 3 of 5)
        self.assertEqual(len(disp2.shown), 3)

    def test_back_relabels_previous_tile(self):
        rows = self._rows()
        disp = FakeDisplay(["h", "b", "n", "q"])
        labels = label_tiles.run_session(self.out, disp, key_rows=rows)
        self.assertEqual(labels[rows[0]["index"]], "not a hand")
        self.assertEqual(len(labels), 1)
        self.assertEqual(len(disp.shown), 4)   # tile 1, tile 1 again, tile 2

    def test_atomic_save_keeps_old_file_on_error(self):
        rows = self._rows()
        labels = {rows[0]["index"]: "real hand"}
        label_tiles.save_labels(self.out, rows, labels)
        old = open(os.path.join(self.out, "labels.csv"), "rb").read()
        with mock.patch.object(label_tiles.os, "replace",
                               side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                label_tiles.save_labels(self.out, rows,
                                        {**labels, rows[1]["index"]: "unclear"})
        self.assertEqual(open(os.path.join(self.out, "labels.csv"), "rb").read(), old)
        self.assertFalse(os.path.exists(
            os.path.join(self.out, "labels.csv.tmp")))

    def test_main_first_run_then_resume_with_fake_display(self):
        keys1 = ["h", "p", "q"]
        with mock.patch.object(label_tiles, "Cv2Display",
                               lambda: FakeDisplay(keys1)):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = label_tiles.main(["--batch", self.batch, "--out", self.out])
        self.assertEqual(rc, 0)
        self.assertIn("built 5 shuffled tiles", out.getvalue())
        self.assertIn("saved 2 of 5 labels", out.getvalue())
        # no label text is printed to the terminal
        self.assertNotIn("real hand", out.getvalue())
        self.assertNotIn("part of a hand", out.getvalue())
        self.assertIn("sha256", out.getvalue())

        # a second run without --resume refuses and keeps the saved labels
        with mock.patch.object(label_tiles, "Cv2Display",
                               lambda: FakeDisplay([])):
            with self.assertRaises(SystemExit):
                label_tiles.main(["--batch", self.batch, "--out", self.out])

        keys2 = ["n", "u", "q"]
        with mock.patch.object(label_tiles, "Cv2Display",
                               lambda: FakeDisplay(keys2)):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = label_tiles.main(["--batch", self.batch, "--out", self.out,
                                       "--resume"])
        self.assertEqual(rc, 0)
        self.assertIn("resuming: 2 of 5 tiles labelled", out.getvalue())
        self.assertIn("saved 4 of 5 labels", out.getvalue())
        labels = label_tiles.load_labels(os.path.join(self.out, "labels.csv"))
        self.assertEqual(len(labels), 4)

    def test_print_labels_info_prints_sha256_and_mtime(self):
        rows = self._rows()
        path = label_tiles.save_labels(self.out, rows, {rows[0]["index"]: "unclear"})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            label_tiles.print_labels_info(path)
        text = out.getvalue()
        self.assertIn("sha256", text)
        self.assertIn("mtime", text)


if __name__ == "__main__":
    unittest.main()
