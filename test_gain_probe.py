#!/usr/bin/env python3
"""Offline tests for gain_probe.py with a fake hyprctl and fake touchpad."""
import argparse
import contextlib
import io
import json
import unittest

import gain_probe


class FakeHypr:
    def __init__(self, cursors=None):
        self.calls = []
        self.cursors = list(cursors or [(960, 600)])

    def __call__(self, *args):
        self.calls.append(args)
        if args == ("cursorpos",):
            pos = self.cursors.pop(0) if len(self.cursors) > 1 else self.cursors[0]
            return 0, f"{pos[0]}, {pos[1]}", ""
        if args == ("monitors", "-j"):
            return 0, json.dumps([{"width": 1920, "height": 1200, "focused": True}]), ""
        if args == ("devices",):
            return 0, "Mouse at x:\n\tcampad-virtual-touchpad", ""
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

    def _restore(self):
        (gain_probe.SPEEDS_MM_S, gain_probe.REPS, gain_probe.AXES,
         gain_probe.STROKE_MM, gain_probe.TIMEOUT_S) = self._saved

    def _run(self, args, hypr, pad=None, clock=None):
        pad = pad or FakePad()
        out = io.StringIO()
        old_hypr, old_pad = gain_probe.hyprctl, gain_probe.make_pad
        gain_probe.hyprctl = hypr
        gain_probe.make_pad = lambda: pad
        try:
            with contextlib.redirect_stdout(out):
                rc = gain_probe.run_probe(args, clock=clock or FakeClock(),
                                          sleep=lambda _s: None)
        finally:
            gain_probe.hyprctl, gain_probe.make_pad = old_hypr, old_pad
        return rc, out.getvalue(), pad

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

    def test_parse_and_centre(self):
        self.assertEqual(gain_probe.parse_cursorpos("960, 600\n"), (960, 600))
        self.assertTrue(gain_probe.in_centre((960, 600), (1920, 1200)))
        self.assertFalse(gain_probe.in_centre((100, 600), (1920, 1200)))

    def test_refuses_cursor_outside_centre(self):
        hypr = FakeHypr(cursors=[(5, 5)])
        old_pad = gain_probe.make_pad
        gain_probe.make_pad = lambda: (_ for _ in ()).throw(AssertionError("pad!"))
        try:
            rc, text, _pad = self._run(_args(), hypr)
        finally:
            gain_probe.make_pad = old_pad
        self.assertEqual(rc, 2)
        self.assertIn("REFUSE", text)
        self.assertFalse(any(c and c[0] == "keyword" for c in hypr.calls))

    def test_move_cursor_then_stroke_and_cleanup(self):
        hypr = FakeHypr(cursors=[(5, 5), (960, 600), (960, 600), (1060, 600)])
        rc, text, pad = self._run(_args(move_cursor=True), hypr)
        self.assertEqual(rc, 0, text)
        self.assertIn(("dispatch", "movecursor", "960", "600"), hypr.calls)
        self.assertTrue(any(c == ("keyword",) or (c and c[0] == "keyword")
                            for c in hypr.calls) is False)
        self.assertIn("gain=5.000 px/mm", text)
        self.assertTrue(pad.closed)
        self.assertEqual(pad.updates[-1][0], [])
        self.assertTrue(any(c == ("reload",) for c in hypr.calls))
        # every update is either one contact or no contact, never a click
        self.assertTrue(all(click is False for _c, click in pad.updates))
        self.assertTrue(all(len(contacts) <= 1 for contacts, _c in pad.updates))

    def test_sensitivity_keyword_and_getoption_note(self):
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (1000, 600)])
        rc, text, _pad = self._run(_args(block="sensitivity"), hypr)
        self.assertEqual(rc, 0, text)
        kw = ("keyword", "device[campad-virtual-touchpad]:sensitivity", "0.5")
        self.assertIn(kw, hypr.calls)
        self.assertIn(("getoption", "device[campad-virtual-touchpad]:sensitivity"),
                      hypr.calls)
        self.assertIn("cannot tell", text)
        self.assertIn(("reload",), hypr.calls)

    def test_flat_keyword(self):
        hypr = FakeHypr(cursors=[(960, 600), (960, 600), (1000, 600)])
        rc, text, _pad = self._run(_args(block="flat"), hypr)
        self.assertEqual(rc, 0, text)
        self.assertIn(("keyword", "device[campad-virtual-touchpad]:accel_profile", "flat"),
                      hypr.calls)
        self.assertIn(("reload",), hypr.calls)

    def test_timeout_lifts_contacts_closes_pad_reloads(self):
        gain_probe.TIMEOUT_S = 0.5
        hypr = FakeHypr(cursors=[(960, 600)])
        rc, text, pad = self._run(_args(), hypr, clock=FakeClock(step=1.0))
        self.assertEqual(rc, 3, text)
        self.assertIn("TIMEOUT", text)
        self.assertTrue(pad.closed)
        self.assertEqual(pad.updates[-1][0], [])
        self.assertTrue(pad.updates[-1] == ([], False))
        self.assertIn(("reload",), hypr.calls)


if __name__ == "__main__":
    unittest.main()
