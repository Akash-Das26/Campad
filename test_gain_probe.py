#!/usr/bin/env python3
"""Offline tests for gain_probe.py with a fake hyprctl and fake touchpad."""
import argparse
import contextlib
import csv
import glob
import io
import json
import os
import signal
import tempfile
import unittest

import gain_probe


class FakeHypr:
    def __init__(self, cursors=None, present=False):
        self.calls = []
        self.cursors = list(cursors or [(960, 600)])
        self.present = present
        self.pad_created_at = []

    def __call__(self, *args):
        self.calls.append(args)
        if args == ("cursorpos",):
            pos = self.cursors.pop(0) if len(self.cursors) > 1 else self.cursors[0]
            return 0, f"{pos[0]}, {pos[1]}", ""
        if args == ("monitors", "-j"):
            return 0, json.dumps([{"width": 1920, "height": 1200, "focused": True}]), ""
        if args == ("devices",):
            if self.present:
                return 0, "Touch Devices:\n\tcampad-virtual-touchpad", ""
            return 0, "Mice:\n\tMouse at x", ""
        if args and args[0] == "getoption":
            return 0, "no such option", ""
        if args and args[0] in ("reload", "keyword", "dispatch"):
            return 0, "ok", ""
        return 1, "", "unknown"


class FakePad:
    def __init__(self):
        self.updates = []
        self.closed = False

    def update(self, contacts, click=False):
        self.assert_no_click(click)
        if len(contacts) > 1:
            raise AssertionError("more than one contact")
        self.updates.append((list(contacts), click))

    @staticmethod
    def assert_no_click(click):
        if click:
            raise AssertionError("click sent")

    def close(self):
        self.closed = True


class FakeClock:
    def __init__(self, step=0.001):
        self.t = 0.0
        self.step = step

    def __call__(self):
        self.t += self.step
        return self.t


def _args(block="default", dry_run=False, move_cursor=False):
    return argparse.Namespace(block=block, dry_run=dry_run, move_cursor=move_cursor)


class TestGainProbe(unittest.TestCase):
    def setUp(self):
        self._saved = (gain_probe.SPEEDS_MM_S, gain_probe.REPS, gain_probe.AXES,
                       gain_probe.STROKE_MM, gain_probe.TIMEOUT_S)
        gain_probe.SPEEDS_MM_S = (150.0,)
        gain_probe.REPS = 1
        gain_probe.AXES = ("horizontal",)
        gain_probe.STROKE_MM = 20.0
        gain_probe.TIMEOUT_S = 5.0
        self.addCleanup(self._restore)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._rec = gain_probe.campad.REC_DIR
        gain_probe.campad.REC_DIR = self.tmp.name
        self.addCleanup(lambda: setattr(gain_probe.campad, "REC_DIR", self._rec))

    def _restore(self):
        (gain_probe.SPEEDS_MM_S, gain_probe.REPS, gain_probe.AXES,
         gain_probe.STROKE_MM, gain_probe.TIMEOUT_S) = self._saved

    def _run(self, args, hypr, pad=None, clock=None, sleep=None,
             processes=None, services=None):
        pad = pad or FakePad()
        old_hypr, old_pad = gain_probe.hyprctl, gain_probe.make_pad
        old_proc, old_svc = gain_probe.campad_processes, gain_probe.service_active
        gain_probe.hyprctl = hypr

        def fake_make_pad():
            hypr.present = True
            hypr.pad_created_at.append(len(hypr.calls))
            return pad

        gain_probe.make_pad = fake_make_pad
        gain_probe.campad_processes = processes or (lambda: [])
        gain_probe.service_active = services or (lambda _name: (False, "inactive"))
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                rc = gain_probe.run_probe(args, clock=clock or FakeClock(),
                                          sleep=sleep or (lambda _s: None))
        finally:
            gain_probe.hyprctl, gain_probe.make_pad = old_hypr, old_pad
            gain_probe.campad_processes = old_proc
            gain_probe.service_active = old_svc
        return rc, out.getvalue(), pad

    def _csv_files(self):
        return sorted(glob.glob(os.path.join(self.tmp.name, "gain_*.csv")))

    def test_dry_run_prints_plan_and_makes_no_calls(self):
        def no_calls(*a):
            raise AssertionError("hyprctl called in dry run")
        old_hypr, old_pad = gain_probe.hyprctl, gain_probe.make_pad
        gain_probe.hyprctl = no_calls
        gain_probe.make_pad = lambda: (_ for _ in ()).throw(AssertionError("pad!"))
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                rc = gain_probe.run_probe(_args(dry_run=True))
        finally:
            gain_probe.hyprctl, gain_probe.make_pad = old_hypr, old_pad
        text = out.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("DRY RUN", text)
        self.assertIn("speed=150.0 mm/s", text)
        self.assertIn("axis=horizontal", text)
        self.assertIn("warm-up", text)
        self.assertIn("length=40 mm", text)
        self.assertIn("hard timeout per block", text)

    def test_plan_has_full_matrix(self):
        gain_probe.SPEEDS_MM_S = (5.0, 20.0, 50.0, 100.0, 150.0)
        gain_probe.REPS = 3
        gain_probe.AXES = ("horizontal", "vertical")
        gain_probe.STROKE_MM = 20.0
        plan = gain_probe.plan_strokes()
        self.assertEqual(len(plan), 5 * 2 * 3)
        self.assertEqual({p["speed"] for p in plan}, {5.0, 20.0, 50.0, 100.0, 150.0})
        self.assertEqual({p["axis"] for p in plan}, {"horizontal", "vertical"})
        self.assertTrue(all(20.0 <= p["length_mm"] <= 40.0 for p in plan))
        by_speed = {p["speed"]: p["length_mm"] for p in plan}
        self.assertEqual(by_speed[150.0], 40.0)
        self.assertEqual(by_speed[50.0], 20.0)
        w = gain_probe.warmup_stroke(150.0, "horizontal")
        self.assertEqual(w["length_mm"], 37.5)
        self.assertAlmostEqual(w["duration_s"], 0.25)

    def test_parse_and_centre(self):
        self.assertEqual(gain_probe.parse_cursorpos("960, 600\n"), (960, 600))
        self.assertTrue(gain_probe.in_centre((960, 600), (1920, 1200)))
        self.assertFalse(gain_probe.in_centre((100, 600), (1920, 1200)))

    def test_parse_default_speed(self):
        text = ("Mice:\n\tMouse at x\nTouch Devices:\n"
                "\tcampad-virtual-touchpad\n"
                "\t\tdefault speed: 0.50000\n"
                "\t\tsupported: yes\n")
        self.assertAlmostEqual(gain_probe.parse_default_speed(text), 0.5)
        self.assertIsNone(gain_probe.parse_default_speed(
            "Touch Devices:\n\tcampad-virtual-touchpad\n\t\tno speed line\n"))
        self.assertIsNone(gain_probe.parse_default_speed("Mice:\n\tMouse at x\n"))

    def test_campad_cmdline_detection(self):
        self.assertTrue(gain_probe.is_campad_cmdline(
            ["/usr/bin/python3", "/home/sage/campad.py", "--dry-run"]))
        self.assertFalse(gain_probe.is_campad_cmdline(
            ["/usr/bin/python3", "gain_probe.py"]))
        self.assertFalse(gain_probe.is_campad_cmdline(
            ["/usr/bin/python3", "not_campad.py"]))

    def test_preflight_refuses_campad_running(self):
        hypr = FakeHypr()
        rc, text, pad = self._run(_args(), hypr, processes=lambda: [4242])
        self.assertEqual(rc, 2)
        self.assertIn("REFUSE: campad.py is running", text)
        self.assertEqual(hypr.pad_created_at, [])
        self.assertFalse(pad.updates)

    def test_preflight_refuses_active_service(self):
        hypr = FakeHypr()
        rc, text, pad = self._run(
            _args(), hypr,
            services=lambda name: (name == "campad-full.service",
                                   "active" if name == "campad-full.service"
                                   else "inactive"))
        self.assertEqual(rc, 2)
        self.assertIn("REFUSE: campad-full.service is active", text)
        self.assertEqual(hypr.pad_created_at, [])
        self.assertFalse(pad.updates)

    def test_preflight_refuses_existing_device(self):
        hypr = FakeHypr(present=True)
        rc, text, pad = self._run(_args(), hypr)
        self.assertEqual(rc, 2)
        self.assertIn("REFUSE: device campad-virtual-touchpad already exists", text)
        self.assertEqual(hypr.pad_created_at, [])
        self.assertFalse(pad.updates)

    def test_refuses_cursor_outside_centre(self):
        hypr = FakeHypr(cursors=[(5, 5)])
        rc, text, _pad = self._run(_args(), hypr)
        self.assertEqual(rc, 2)
        self.assertIn("REFUSE", text)
        self.assertEqual(hypr.pad_created_at, [])
        self.assertFalse(any(c and c[0] == "keyword" for c in hypr.calls))

    def test_move_cursor_then_stroke_and_cleanup(self):
        hypr = FakeHypr(cursors=[(5, 5), (960, 600), (960, 600), (1060, 600)])
        rc, text, pad = self._run(_args(move_cursor=True), hypr)
        self.assertEqual(rc, 0, text)
        self.assertIn(("dispatch", "movecursor", "960", "600"), hypr.calls)
        self.assertTrue(any(c == ("keyword",) or (c and c[0] == "keyword")
                            for c in hypr.calls) is False)
        self.assertIn("gain=2.500 px/mm", text)
        self.assertTrue(pad.closed)
        self.assertEqual(pad.updates[-1][0], [])
        self.assertTrue(any(c == ("reload",) for c in hypr.calls))
        # every update is either one contact or no contact, never a click
        self.assertTrue(all(click is False for _c, click in pad.updates))
        self.assertTrue(all(len(contacts) <= 1 for contacts, _c in pad.updates))

    def test_option_is_applied_before_device_creation(self):
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (1000, 600)])
        rc, text, _pad = self._run(_args(block="sensitivity"), hypr)
        self.assertEqual(rc, 0, text)
        kw = ("keyword", "device[campad-virtual-touchpad]:sensitivity", "0.5")
        self.assertIn(kw, hypr.calls)
        self.assertLess(hypr.calls.index(kw), hypr.pad_created_at[0])

    def test_sensitivity_keyword_and_getoption_note(self):
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (1000, 600)])
        rc, text, _pad = self._run(_args(block="sensitivity"), hypr)
        self.assertEqual(rc, 0, text)
        kw = ("keyword", "device[campad-virtual-touchpad]:sensitivity", "0.5")
        self.assertIn(kw, hypr.calls)
        self.assertIn(("getoption", "device[campad-virtual-touchpad]:sensitivity"),
                      hypr.calls)
        self.assertIn("cannot tell", text)
        self.assertIn("not shown", text)
        self.assertIn("change in measured gain", text)
        self.assertIn((("reload",)), hypr.calls)

    def test_flat_keyword(self):
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (1000, 600)])
        rc, text, _pad = self._run(_args(block="flat"), hypr)
        self.assertEqual(rc, 0, text)
        self.assertIn((("keyword", "device[campad-virtual-touchpad]:accel_profile",
                        "flat")), hypr.calls)
        self.assertIn((("reload",)), hypr.calls)

    def test_csv_and_summary_spread(self):
        gain_probe.SPEEDS_MM_S = (20.0,)
        gain_probe.REPS = 2
        # two strokes of 20 mm: dx 100 (5.0 px/mm) and dx 60 (3.0 px/mm)
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (1060, 600),
                                 (1060, 600), (1120, 600)])
        rc, text, _pad = self._run(_args(), hypr)
        self.assertEqual(rc, 0, text)
        files = self._csv_files()
        self.assertEqual(len(files), 1, files)
        with open(files[0], newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 2)
        self.assertEqual(tuple(rows[0].keys()), gain_probe.CSV_FIELDS)
        self.assertAlmostEqual(float(rows[0]["gain_px_per_mm"]), 5.0)
        self.assertAlmostEqual(float(rows[1]["gain_px_per_mm"]), 3.0)
        self.assertIn("CSV: " + files[0], text)
        self.assertIn("SUMMARY block speed_mm_s axis n median_px_per_mm", text)
        self.assertIn("spread_px_per_mm", text)
        self.assertIn("4.000", text)   # median of 5 and 3
        self.assertIn("2.000", text)   # spread max - min

    def test_timeout_lifts_contacts_closes_pad_reloads(self):
        gain_probe.TIMEOUT_S = 0.5
        hypr = FakeHypr(cursors=[(960, 600)])
        rc, text, pad = self._run(_args(), hypr, clock=FakeClock(step=1.0))
        self.assertEqual(rc, 3, text)
        self.assertIn("TIMEOUT", text)
        self.assertTrue(pad.closed)
        self.assertEqual(pad.updates[-1][0], [])
        self.assertTrue(pad.updates[-1] == ([], False))
        self.assertIn((("reload",)), hypr.calls)
        self.assertEqual(len(self._csv_files()), 1)

    def _signal_cleanup(self, sig):
        hypr = FakeHypr(cursors=[(960, 600)])
        pad = FakePad()
        sent = [False]

        def sleepy(_s):
            if not sent[0]:
                sent[0] = True
                os.kill(os.getpid(), sig)

        with self.assertRaises(gain_probe.ProbeInterrupted) as cm:
            self._run(_args(), hypr, pad=pad, sleep=sleepy)
        self.assertEqual(cm.exception.signum, sig)
        self.assertTrue(sent[0])
        self.assertTrue(pad.closed)
        self.assertEqual(pad.updates[-1], ([], False))
        self.assertIn((("reload",)), hypr.calls)

    def test_sigint_cleanup(self):
        self._signal_cleanup(signal.SIGINT)

    def test_sigterm_cleanup(self):
        self._signal_cleanup(signal.SIGTERM)


if __name__ == "__main__":
    unittest.main()
