"""Offline tests for replay_min_hold.py with a fake engine (no camera)."""
import contextlib
import io
import json
import os
import tempfile
import unittest

import numpy as np

import campad
import replay_min_hold


class FakeEngine:
    frames = []

    def __init__(self):
        self.i = 0
        self.pinched = False

    def update(self, lm, t):
        n, click, flags = self.frames[self.i]
        self.i += 1
        self.pinched = bool(click)
        contacts = [((0.0, 0.0))] * n
        return contacts, bool(click), {"flags": list(flags)}


def make_log(path, frames):
    n = len(frames)
    ts = np.arange(n, dtype=float) * 0.1
    count = np.array([f[0] for f in frames], dtype=int)
    click = np.array([f[1] for f in frames], dtype=bool)
    flags = np.array([f[2] for f in frames], dtype=bool)
    np.savez(path, started=np.float64(1000.0), ts=ts,
             hand_i=np.full(n, -1, dtype=int),
             lm=np.full((n, 21, 2), np.nan), count=count, click=click,
             flags=flags)


def make_cues(path, answer=None, kinds=("T1 CLICK", "T2 NO-CLICK",
                                        "T3 NATURAL", "T4 REST")):
    cues = [
        dict(cue_id=1, type=kinds[0], text="t1", start=1000.0, end=1001.0, expect={}),
        dict(cue_id=2, type=kinds[1], text="t2", start=1001.0, end=1003.0, expect={}),
        dict(cue_id=3, type=kinds[2], text="t3", start=1003.0, end=1006.0, expect={}),
        dict(cue_id=4, type=kinds[3], text="t4", start=1006.0, end=1010.0, expect={}),
    ]
    if answer is not None:
        cues[0]["answer"] = answer
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(dict(script_version=3, started=1000.0, partial=False,
                       cues=cues), fh)


class TestReplayMinHold(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = os.path.join(self.tmp.name, "live.npz")
        self.cues = os.path.join(self.tmp.name, "cues.json")

    def _frames(self, t1=(1, 3, 5, 7, 9), t2=(12, 14, 16, 18), t4=(62,)):
        presses = set(t1) | set(t2) | set(t4)
        frames = []
        for k in range(120):
            frames.append((1, k in presses, [False] * 4))
        return frames

    def _factory(self, variant):
        default = self._frames()
        alt = [tuple(f) for f in default]
        for k in variant.get("remove", []):
            alt[k] = (alt[k][0], False, alt[k][2])
        for src, dst in variant.get("move", {}).items():
            alt[src] = (alt[src][0], False, alt[src][2])
            alt[dst] = (alt[dst][0], True, alt[dst][2])

        def factory():
            class E(FakeEngine):
                frames = default if campad.PINCH_MIN_HOLD_S == 0 else alt
            return E()
        return factory

    def test_supported_when_removes_all_and_keeps_t1(self):
        make_log(self.log, self._frames())
        make_cues(self.cues, answer=dict(n=5, text="5"))
        fac = self._factory(dict(remove=[12, 14, 16, 18, 62]))
        data = replay_min_hold.replay_armed.load_log(self.log)
        ev = replay_min_hold.evaluate(
            data, replay_min_hold.replay_armed.load_cues(self.cues),
            values=(0.20,), engine_factory=fac)
        self.assertTrue(ev["valid"]["valid"])
        r = ev["values"][0]
        self.assertEqual(r["t24_default"], 5)
        self.assertEqual(r["t24_new"], 0)
        self.assertEqual(r["removed_frac"], 1.0)
        self.assertEqual(r["t1_new"], 5)
        self.assertGreaterEqual(r["t1_new"], r["threshold"])
        self.assertTrue(r["supported"])
        text = replay_min_hold.report(self.log, ev)
        self.assertIn("SUPPORTED (pre-registered rule): YES", text)

    def test_not_supported_when_removes_too_few_phantom(self):
        make_log(self.log, self._frames())
        make_cues(self.cues, answer=dict(n=5, text="5"))
        fac = self._factory(dict(remove=[12, 14]))        # 2 of 5 = 40%
        data = replay_min_hold.replay_armed.load_log(self.log)
        ev = replay_min_hold.evaluate(
            data, replay_min_hold.replay_armed.load_cues(self.cues),
            values=(0.20,), engine_factory=fac)
        r = ev["values"][0]
        self.assertFalse(r["cond_a"])
        self.assertFalse(r["supported"])

    def test_not_supported_when_t1_drops_below_threshold(self):
        make_log(self.log, self._frames())
        make_cues(self.cues, answer=dict(n=5, text="5"))   # threshold 3.5
        fac = self._factory(dict(remove=[1, 3, 12, 14, 16, 18, 62]))
        data = replay_min_hold.replay_armed.load_log(self.log)
        ev = replay_min_hold.evaluate(
            data, replay_min_hold.replay_armed.load_cues(self.cues),
            values=(0.20,), engine_factory=fac)
        r = ev["values"][0]
        self.assertTrue(r["cond_a"])
        self.assertEqual(r["t1_new"], 3)
        self.assertFalse(r["cond_b"])
        self.assertFalse(r["supported"])

    def test_latency_is_reported(self):
        make_log(self.log, self._frames())
        make_cues(self.cues, answer=dict(n=5, text="5"))
        fac = self._factory(dict(move={1: 2, 3: 4}))
        data = replay_min_hold.replay_armed.load_log(self.log)
        ev = replay_min_hold.evaluate(
            data, replay_min_hold.replay_armed.load_cues(self.cues),
            values=(0.20,), engine_factory=fac)
        r = ev["values"][0]
        lat = r["latency"]
        self.assertTrue(lat)
        self.assertTrue(any(abs(x - 100.0) < 1e-6 for x in lat))
        self.assertTrue(all(x >= -1e-9 for x in lat))
        self.assertIn("added click latency", replay_min_hold.report(self.log, ev))

    def test_invalid_default_replay_reports_no_claim(self):
        make_log(self.log, [(1, True, [False] * 4)] * 120)
        make_cues(self.cues, answer=dict(n=5, text="5"))
        data = replay_min_hold.replay_armed.load_log(self.log)
        ev = replay_min_hold.evaluate(
            data, replay_min_hold.replay_armed.load_cues(self.cues),
            values=(0.20,), engine_factory=self._factory(dict(remove=[])))
        self.assertFalse(ev["valid"]["valid"])
        self.assertFalse(ev["values"][0]["supported"])
        self.assertIn("INVALID", replay_min_hold.report(self.log, ev))

    def test_non_tasks_cues_are_descriptive_only(self):
        make_log(self.log, self._frames())
        make_cues(self.cues, answer=dict(n=5, text="5"),
                  kinds=("OUT", "OUT", "OUT", "OUT"))
        data = replay_min_hold.replay_armed.load_log(self.log)
        ev = replay_min_hold.evaluate(
            data, replay_min_hold.replay_armed.load_cues(self.cues),
            values=(0.20,), engine_factory=self._factory(dict(remove=[12, 14, 16, 18])))
        self.assertFalse(ev["is_tasks"])
        r = ev["values"][0]
        self.assertFalse(r["supported"])
        self.assertEqual(r["removed"], 4)
        self.assertIn("descriptive only", replay_min_hold.report(self.log, ev))

    def test_cli(self):
        make_log(self.log, [(0, False, [False] * 4)] * 120)
        make_cues(self.cues, answer=dict(n=5, text="5"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = replay_min_hold.main([self.log, "--cues", self.cues])
        self.assertEqual(rc, 0)
        self.assertIn("PINCH_MIN_HOLD replay", out.getvalue())
        self.assertIn("PINCH_MIN_HOLD_S = 0.12 s", out.getvalue())
        self.assertIn("PINCH_MIN_HOLD_S = 0.30 s", out.getvalue())


if __name__ == "__main__":
    unittest.main()
