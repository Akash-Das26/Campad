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
from unittest import mock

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


class ControlledClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


def timed_sleep(clock, overshoot):
    def sleep(seconds):
        clock.t += max(0.0, seconds) + overshoot
    return sleep


def _args(block="default", dry_run=False, sensitivity=0.5):
    return argparse.Namespace(block=block, dry_run=dry_run,
                              sensitivity=sensitivity)


def _summary_row(block="sensitivity", speed=20.0, axis="horizontal",
                 gain=10.0, clamped=False, late=False, cross_axis=False):
    return dict(block=block, speed=speed, axis=axis, gain=gain,
                clamped=clamped, late=late, cross_axis=cross_axis,
                lateness_ms=[0.0, 0.0])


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

    def _dispatches(self, hypr):
        return [c for c in hypr.calls if c and c[0] == "dispatch"]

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
        self.assertIn("movecursor->screen centre", text)
        self.assertIn("planned movecursor calls per block: 2", text)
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
        self.assertEqual(gain_probe.centre_point((1920, 1200)), (960, 600))
        self.assertTrue(gain_probe.near_edge((1919, 600), (1920, 1200)))
        self.assertTrue(gain_probe.near_edge((2, 600), (1920, 1200)))
        self.assertFalse(gain_probe.near_edge((1915, 600), (1920, 1200)))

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
            ["/usr/bin/python3", "/home/user/campad.py", "--dry-run"]))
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
        self.assertEqual(self._dispatches(hypr), [])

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
        self.assertEqual(self._dispatches(hypr), [])

    def test_preflight_refuses_existing_device(self):
        hypr = FakeHypr(present=True)
        rc, text, pad = self._run(_args(), hypr)
        self.assertEqual(rc, 2)
        self.assertIn("REFUSE: device campad-virtual-touchpad already exists", text)
        self.assertEqual(hypr.pad_created_at, [])
        self.assertFalse(pad.updates)
        self.assertEqual(self._dispatches(hypr), [])

    def test_initial_cursor_outside_is_recentred_after_preflight(self):
        hypr = FakeHypr(cursors=[(5, 5), (960, 600), (960, 600), (1060, 600)])
        rc, text, _pad = self._run(_args(), hypr)
        self.assertEqual(rc, 0, text)
        self.assertIn("initial cursor is outside", text)
        self.assertIn(("dispatch", "movecursor", "960", "600"), hypr.calls)
        dispatches = self._dispatches(hypr)
        self.assertTrue(dispatches)
        self.assertTrue(all(c[:2] == ("dispatch", "movecursor")
                            for c in dispatches))
        first_devices = hypr.calls.index(("devices",))
        first_dispatch = hypr.calls.index(dispatches[0])
        self.assertLess(first_devices, first_dispatch)
        self.assertFalse(any(c and c[0] == "keyword" for c in hypr.calls))

    def test_every_warmup_and_stroke_recentres_only_movecursor(self):
        gain_probe.SPEEDS_MM_S = (100.0,)
        gain_probe.REPS = 2
        gain_probe.AXES = ("horizontal", "vertical")
        hypr = FakeHypr(cursors=[(960, 600)])
        rc, text, _pad = self._run(_args(), hypr)
        self.assertEqual(rc, 0, text)
        dispatches = self._dispatches(hypr)
        self.assertEqual(len(dispatches), 2 * (1 + 2))
        self.assertTrue(all(c == ("dispatch", "movecursor", "960", "600")
                            for c in dispatches))
        self.assertTrue(gain_probe.in_centre((960, 600), (1920, 1200)))

    def test_stroke_and_cleanup(self):
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (960, 600), (1060, 600)])
        rc, text, pad = self._run(_args(), hypr)
        self.assertEqual(rc, 0, text)
        self.assertIn(("dispatch", "movecursor", "960", "600"), hypr.calls)
        self.assertTrue(any(c == ("keyword",) or (c and c[0] == "keyword")
                            for c in hypr.calls) is False)
        self.assertIn("gain=2.500 px/mm", text)
        self.assertTrue(pad.closed)
        self.assertEqual(pad.updates[-1][0], [])
        self.assertTrue(any(c == ("reload",) for c in hypr.calls))
        self.assertTrue(all(click is False for _c, click in pad.updates))
        self.assertTrue(all(len(contacts) <= 1 for contacts, _c in pad.updates))
        self.assertTrue(all(c[:2] == ("dispatch", "movecursor")
                            for c in self._dispatches(hypr)))

    def test_option_is_applied_before_device_creation(self):
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (960, 600), (1000, 600)])
        rc, text, _pad = self._run(_args(block="sensitivity"), hypr)
        self.assertEqual(rc, 0, text)
        kw = ("keyword", "device[campad-virtual-touchpad]:sensitivity", "0.5")
        self.assertIn(kw, hypr.calls)
        self.assertLess(hypr.calls.index(kw), hypr.pad_created_at[0])
        reload_i = hypr.calls.index(("reload",))
        self.assertLess(reload_i, hypr.calls.index(kw))
        self.assertIn("NOTE block sensitivity", text)
        self.assertIn("cannot confirm from hyprctl", text)

    def test_sensitivity_keyword_and_getoption_note(self):
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (960, 600), (1000, 600)])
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

    def test_sensitivity_block_uses_15mm_strokes_and_value(self):
        gain_probe.SPEEDS_MM_S = (5.0, 20.0, 100.0)
        gain_probe.REPS = 1
        gain_probe.AXES = ("horizontal",)
        hypr = FakeHypr(cursors=[(960, 600)])
        rc, text, _pad = self._run(
            _args(block="sensitivity", sensitivity=0.3), hypr)
        self.assertEqual(rc, 0, text)
        self.assertIn(
            ("keyword", "device[campad-virtual-touchpad]:sensitivity", "0.3"),
            hypr.calls)
        self.assertIn("sensitivity=0.3", text)
        with open(self._csv_files()[0], newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 3)
        self.assertEqual({r["length_mm"] for r in rows}, {"15.0"})
        self.assertEqual([r["duration_s"] for r in rows],
                         ["3.0", "0.75", "0.15"])
        self.assertEqual({r["sensitivity"] for r in rows}, {"0.3"})
        self.assertEqual({r["cross_axis"] for r in rows}, {"False"})

    def test_cli_sensitivity_default_and_override(self):
        out = io.StringIO()
        with mock.patch("sys.argv", ["gain_probe.py", "--dry-run",
                                     "--sensitivity", "0.3"]), \
                contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                gain_probe.main()
        self.assertEqual(cm.exception.code, 0)
        text = out.getvalue()
        self.assertIn("device[campad-virtual-touchpad]:sensitivity' 0.3",
                      text)
        self.assertIn("length=15 mm", text)
        out = io.StringIO()
        with mock.patch("sys.argv", ["gain_probe.py", "--dry-run",
                                     "--block", "sensitivity"]), \
                contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                gain_probe.main()
        self.assertEqual(cm.exception.code, 0)
        self.assertIn("device[campad-virtual-touchpad]:sensitivity' 0.5",
                      out.getvalue())

    def test_build_blocks_sensitivity_values(self):
        b = {x[0]: x for x in gain_probe.build_blocks(0.4)}
        self.assertEqual(b["sensitivity"][2], "0.4")
        self.assertEqual(b["sensitivity"][3], 15.0)
        self.assertEqual(b["default"][2], None)
        self.assertEqual(b["default"][3], None)
        self.assertEqual(b["flat"][2], "flat")
        self.assertEqual(b["flat"][3], None)
        b = {x[0]: x for x in gain_probe.build_blocks()}
        self.assertEqual(b["sensitivity"][2], "0.5")

    def test_is_cross_axis_threshold(self):
        self.assertFalse(gain_probe.is_cross_axis("horizontal", 100.0, 5.0))
        self.assertTrue(gain_probe.is_cross_axis("horizontal", 100.0, 6.0))
        self.assertFalse(gain_probe.is_cross_axis("vertical", 5.0, 100.0))
        self.assertTrue(gain_probe.is_cross_axis("vertical", 6.0, 100.0))
        self.assertFalse(gain_probe.is_cross_axis("horizontal", 0.0, 0.0))

    def test_cross_axis_flagged_excluded_and_counted(self):
        gain_probe.SPEEDS_MM_S = (20.0,)
        gain_probe.REPS = 3
        gain_probe.AXES = ("horizontal",)
        hypr = FakeHypr(cursors=[
            (960, 600),  # initial cursor read
            (960, 600), (960, 600), (1060, 600),
            (960, 600), (1060, 570),
            (960, 600), (1040, 600),
        ])
        rc, text, _pad = self._run(_args(), hypr)
        self.assertEqual(rc, 0, text)
        with open(self._csv_files()[0], newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual([r["cross_axis"] for r in rows],
                         ["False", "True", "False"])
        self.assertEqual([r["clamped"] for r in rows],
                         ["False", "False", "False"])
        self.assertIn("CROSS_AXIS(other=-30.0px)", text)
        lines = [ln for ln in text.splitlines()
                 if ln.startswith("SUMMARY default")
                 and "20.0" in ln and "horizontal" in ln]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].split()[4], "2")
        self.assertAlmostEqual(float(lines[0].split()[5]), 4.5)
        self.assertEqual(lines[1].split()[4], "2")
        cross = [ln for ln in text.splitlines()
                 if ln.startswith("CROSS_AXIS default")]
        self.assertEqual(len(cross), 1)
        self.assertEqual(cross[0].split()[-1], "1")

    def test_flat_keyword(self):
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (960, 600), (1000, 600)])
        rc, text, _pad = self._run(_args(block="flat"), hypr)
        self.assertEqual(rc, 0, text)
        self.assertIn((("keyword", "device[campad-virtual-touchpad]:accel_profile",
                        "flat")), hypr.calls)
        self.assertIn((("reload",)), hypr.calls)
        self.assertIn("NOTE block flat", text)

    def test_csv_and_summary_spread(self):
        gain_probe.SPEEDS_MM_S = (20.0,)
        gain_probe.REPS = 2
        # two 20 mm strokes from centre: dx 100 (5.0 px/mm) and dx 60 (3.0 px/mm)
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (960, 600), (1060, 600),
                                 (960, 600), (1020, 600)])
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
        self.assertEqual(rows[0]["clamped"], "False")
        self.assertEqual(rows[1]["clamped"], "False")
        self.assertTrue(rows[0]["event_mono_s"])
        self.assertIn("CSV: " + files[0], text)
        self.assertIn(
            "SUMMARY (late strokes included; clamped and cross-axis excluded)",
            text)
        self.assertIn("spread_px_per_mm", text)
        self.assertIn("4.000", text)   # median of 5 and 3
        self.assertIn("2.000", text)   # spread max - min
        self.assertIn("NOTE block default", text)

    def test_clamped_strokes_flagged_excluded_and_counted(self):
        gain_probe.SPEEDS_MM_S = (20.0,)
        gain_probe.REPS = 3
        # centre cursor before each stroke; after: 1060 (dx100), 1919 (edge),
        # 980 (dx20, low travel)
        hypr = FakeHypr(cursors=[(960, 600), (960, 600),
                                 (960, 600), (1060, 600),
                                 (960, 600), (1919, 600),
                                 (960, 600), (980, 600)])
        rc, text, _pad = self._run(_args(), hypr)
        self.assertEqual(rc, 0, text)
        files = self._csv_files()
        self.assertEqual(len(files), 1, files)
        with open(files[0], newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["clamped"], "False")
        self.assertEqual(rows[1]["clamped"], "True")
        self.assertEqual(rows[1]["clamp_reason"], "edge")
        self.assertEqual(rows[2]["clamped"], "True")
        self.assertEqual(rows[2]["clamp_reason"], "low_travel")
        self.assertIn("CLAMPED(edge)", text)
        self.assertIn("CLAMPED(low_travel)", text)
        self.assertIn("CLAMPED default", text)
        clamped_lines = [ln for ln in text.splitlines()
                         if ln.startswith("CLAMPED ")]
        self.assertTrue(clamped_lines)
        self.assertEqual(clamped_lines[0].split()[-1], "2")
        included = [ln for ln in text.splitlines()
                    if ln.startswith("SUMMARY default")
                    and "20.0" in ln and "horizontal" in ln]
        self.assertEqual(len(included), 2)
        self.assertEqual(included[0].split()[4], "1")
        self.assertAlmostEqual(float(included[0].split()[5]), 5.0)

    def test_summary_with_and_without_late_strokes(self):
        rows = [
            _summary_row(gain=10.0),
            _summary_row(gain=12.0),
            _summary_row(gain=100.0, late=True),
            _summary_row(gain=999.0, clamped=True),
        ]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gain_probe.summarize(rows)
        text = out.getvalue()
        lines = [ln for ln in text.splitlines()
                 if ln.startswith("SUMMARY sensitivity")
                 and "20.0" in ln and "horizontal" in ln]
        self.assertEqual(len(lines), 2)
        inc, exc = lines
        self.assertEqual(inc.split()[4], "3")
        self.assertAlmostEqual(float(inc.split()[5]), 12.0)
        self.assertEqual(exc.split()[4], "2")
        self.assertAlmostEqual(float(exc.split()[5]), 11.0)
        clamped = [ln for ln in text.splitlines()
                   if ln.startswith("CLAMPED ")]
        late = [ln for ln in text.splitlines() if ln.startswith("LATE ")]
        self.assertEqual(clamped[0].split()[-1], "1")
        self.assertEqual(late[0].split()[-1], "1")
        self.assertIn("NOTE block sensitivity", text)
        self.assertIn("cannot confirm from hyprctl", text)

    def test_block_notes_printed_for_each_block(self):
        rows = [_summary_row(block="default"), _summary_row(block="flat")]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gain_probe.summarize(rows)
        text = out.getvalue()
        self.assertIn("NOTE block default", text)
        self.assertIn("NOTE block flat", text)
        for ln in text.splitlines():
            if ln.startswith("NOTE block "):
                self.assertIn("cannot confirm from hyprctl", ln)
                self.assertIn("block-to-block change in measured gain", ln)

    def test_validity_check_valid_invalid_and_not_applicable(self):
        old_axes = gain_probe.AXES
        gain_probe.AXES = ("horizontal", "vertical")
        try:
            rows = []
            for speed in gain_probe.VALIDITY_SPEEDS:
                for axis in gain_probe.AXES:
                    rows.append(_summary_row(block="default", speed=speed,
                                             axis=axis, gain=10.0))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                gain_probe.summarize(rows)
            self.assertIn("PROBE VALID", out.getvalue())
            rows[-1]["gain"] = 7.0
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                gain_probe.summarize(rows)
            self.assertIn("PROBE INVALID", out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                gain_probe.summarize(rows[:-1])
            self.assertIn("PROBE INVALID", out.getvalue())
            self.assertIn("no non-clamped strokes", out.getvalue())
        finally:
            gain_probe.AXES = old_axes
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gain_probe.summarize([_summary_row(block="sensitivity")])
        self.assertIn("VALIDITY not applicable", out.getvalue())

    def test_event_times_and_late_flag_recorded(self):
        gain_probe.SPEEDS_MM_S = (20.0,)
        gain_probe.TIMEOUT_S = 1000.0
        clock = ControlledClock(1000.0)
        hypr = FakeHypr(cursors=[(960, 600), (960, 600),
                                 (960, 600), (1060, 600)])
        rc, text, _pad = self._run(
            _args(), hypr, clock=clock, sleep=timed_sleep(clock, 0.030))
        self.assertEqual(rc, 0, text)
        files = self._csv_files()
        with open(files[0], newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["late"], "True")
        self.assertGreater(float(row["lateness_max_ms"]), 20.0)
        events = [float(v) for v in row["event_mono_s"].split(";") if v]
        lateness = [float(v) for v in row["lateness_ms"].split(";") if v]
        self.assertEqual(len(events), 60)
        self.assertEqual(len(lateness), 60)
        self.assertEqual(events, sorted(events))
        self.assertIn("LATE(max=", text)
        late_lines = [ln for ln in text.splitlines() if ln.startswith("LATE ")]
        self.assertEqual(late_lines[0].split()[-1], "1")
        self.assertIn("LATENCY default", text)
        self.assertIn("LATENCY block speed_mm_s n_events p50_ms p95_ms max_ms",
                      text)

    def test_lateness_below_threshold_not_late(self):
        gain_probe.SPEEDS_MM_S = (20.0,)
        gain_probe.TIMEOUT_S = 1000.0
        clock = ControlledClock(2000.0)
        hypr = FakeHypr(cursors=[(960, 600), (960, 600),
                                 (960, 600), (1060, 600)])
        rc, text, _pad = self._run(
            _args(), hypr, clock=clock, sleep=timed_sleep(clock, 0.005))
        self.assertEqual(rc, 0, text)
        files = self._csv_files()
        with open(files[0], newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(rows[0]["late"], "False")
        self.assertLessEqual(float(rows[0]["lateness_max_ms"]), 20.0)
        self.assertNotIn("LATE(max=", text)
        late_lines = [ln for ln in text.splitlines() if ln.startswith("LATE ")]
        self.assertEqual(late_lines[0].split()[-1], "0")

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
