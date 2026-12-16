#!/usr/bin/env python3
"""Unit tests for the candidate fixes (all default OFF). Offline, synthetic.

    .venv/bin/python -m unittest test_candidates -v
"""
import unittest

import campad

ASPECT = campad.CAM_W / campad.CAM_H
LM = [(0.5 + 0.001 * i, 0.5 + 0.002 * i) for i in range(21)]   # any valid 21 points


def frame(lm, dy=0.0):
    return [(x, y + dy) for x, y in lm]


class Base(unittest.TestCase):
    KEYS = ("TOUCHDOWN_GATE", "PINCH_RELEASE_FRAMES", "PINCH_OTHERS_MIN",
            "PINCH_START_FRAMES", "PINCH_DOWN_SPEED_MAX", "PINCH_ARMED",
            "SWIPE_LATCH")

    def setUp(self):
        self._saved = {k: getattr(campad, k) for k in self.KEYS}

    def tearDown(self):
        for k, v in self._saved.items():
            setattr(campad, k, v)

    def engine(self, flags, ratios=(1.2, 1.2, 0.7, 0.7), pinch=0.20, palm=1.5):
        eng = campad.GestureEngine(ASPECT)
        state = dict(flags=list(flags), ratios=list(ratios), pinch=pinch, palm=palm)

        def analyse(_lm):
            eng.palm_ratio = state["palm"]
            return state["ratios"], state["flags"], state["pinch"]
        eng._analyse = analyse
        return eng, state


class TestDefaults(Base):
    def test_all_candidates_are_off(self):
        self.assertFalse(campad.TOUCHDOWN_GATE)
        self.assertEqual(campad.PINCH_RELEASE_FRAMES, 1)
        self.assertEqual(campad.PINCH_OTHERS_MIN, 1)
        self.assertEqual(campad.PINCH_START_FRAMES, 2)
        self.assertIsNone(campad.PINCH_DOWN_SPEED_MAX)
        self.assertFalse(campad.PINCH_ARMED)
        self.assertFalse(campad.SWIPE_LATCH)
        self.assertEqual(campad.SWIPE_LATCH_FRAMES, 8)


class TestTouchdownGate(Base):
    def test_gate_blocks_touchdown_when_edge_on(self):
        eng, st = self.engine([True, False, False, False], palm=0.8)
        for k in range(4):
            c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertEqual(len(c), 1, "default: no gate, touch-down applies")
        campad.TOUCHDOWN_GATE = True
        eng, st = self.engine([True, False, False, False], palm=0.8)
        for k in range(6):
            c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * k)
            self.assertEqual(len(c), 0, "gate must block touch-down while edge-on")
        st["palm"] = 1.2                       # hand turns face-on
        c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * 6)
        self.assertEqual(len(c), 1)

    def test_gate_does_not_block_existing_contacts(self):
        campad.TOUCHDOWN_GATE = True
        eng, st = self.engine([True, False, False, False], palm=1.5)
        for k in range(3):
            c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertEqual(len(c), 1)
        st["palm"] = 0.7
        c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * 3)
        self.assertEqual(len(c), 1)

    def test_gate_blocks_pinch_start_when_edge_on(self):
        campad.TOUCHDOWN_GATE = True
        eng, st = self.engine([False] * 4, pinch=0.10, palm=0.8)
        for k in range(6):
            eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertFalse(eng.pinched)


class TestPinchReleasePersistence(Base):
    def pinch_engine(self):
        eng, st = self.engine([False] * 4, pinch=0.10)
        for k in range(2):
            eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertTrue(eng.pinched)
        return eng, st

    def test_default_releases_on_one_frame(self):
        eng, st = self.pinch_engine()
        st["pinch"] = 0.40
        eng.update(frame(LM), 0.3)
        self.assertFalse(eng.pinched)

    def test_persistence_needs_three_frames(self):
        campad.PINCH_RELEASE_FRAMES = 3
        campad.PINCH_OTHERS_MIN = 2
        eng, st = self.pinch_engine()
        st["pinch"] = 0.40
        eng.update(frame(LM), 0.30)
        self.assertTrue(eng.pinched)
        st["pinch"] = 0.30                     # drop back: counter resets
        eng.update(frame(LM), 0.333)
        st["pinch"] = 0.40
        eng.update(frame(LM), 0.366)
        eng.update(frame(LM), 0.399)
        self.assertTrue(eng.pinched)
        eng.update(frame(LM), 0.432)
        self.assertFalse(eng.pinched)

    def test_single_other_finger_flicker_is_ignored(self):
        campad.PINCH_RELEASE_FRAMES = 3
        campad.PINCH_OTHERS_MIN = 2
        eng, st = self.pinch_engine()
        st["pinch"] = 0.20
        st["flags"] = [False, True, False, False]      # one "other" for 1 frame
        eng.update(frame(LM), 0.30)
        st["flags"] = [False] * 4
        eng.update(frame(LM), 0.333)
        self.assertTrue(eng.pinched)
        st["flags"] = [False, True, True, False]       # two others for 3 frames
        eng.update(frame(LM), 0.366)
        eng.update(frame(LM), 0.399)
        self.assertTrue(eng.pinched)
        eng.update(frame(LM), 0.432)
        self.assertFalse(eng.pinched)


class TestPinchStartGuards(Base):
    def test_dwell_four_frames(self):
        campad.PINCH_START_FRAMES = 4
        eng, st = self.engine([False] * 4, pinch=0.10)
        for k in range(3):
            eng.update(frame(LM), 0.1 + 0.033 * k)
            self.assertFalse(eng.pinched)
        eng.update(frame(LM), 0.1 + 0.033 * 3)
        self.assertTrue(eng.pinched)

    def test_block_start_while_moving_down(self):
        campad.PINCH_DOWN_SPEED_MAX = 0.10
        eng, st = self.engine([False] * 4, pinch=0.10)
        eng.update(frame(LM, 0.0), 0.10)
        for k in range(1, 6):                  # hand moves down fast: +0.01 per frame
            eng.update(frame(LM, 0.01 * k), 0.10 + 0.033 * k)
        self.assertFalse(eng.pinched)
        for k in range(6, 12):                 # stops
            eng.update(frame(LM, 0.05), 0.10 + 0.033 * k)
        self.assertTrue(eng.pinched)

    def test_armed_state_requires_recent_open_pinch(self):
        campad.PINCH_ARMED = True
        eng, st = self.engine([False] * 4, pinch=0.10)
        for k in range(5):
            eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertFalse(eng.pinched, "no armed state yet")
        # arm: index ON, pinch open (>0.35), slow hand
        st["flags"] = [True, False, False, False]
        st["pinch"] = 0.42
        eng.update(frame(LM), 0.3)
        st["flags"] = [False] * 4
        st["pinch"] = 0.10
        eng.update(frame(LM), 0.333)
        eng.update(frame(LM), 0.366)
        self.assertTrue(eng.pinched, "armed 0.07 s ago")
        # without a fresh arm the start is blocked
        eng, st = self.engine([False] * 4, pinch=0.10)
        eng.update(frame(LM, 0.0), 0.0)
        for k in range(1, 25):                 # 0.8 s later: armed too long ago
            eng.update(frame(LM, 0.0), 0.033 * k)
        self.assertFalse(eng.pinched)


class TestSwipeLatch(Base):
    def three_fingers(self, eng, t0):
        for k in range(4):
            eng.update(frame(LM), t0 + 0.033 * k)

    def test_latch_needs_eight_frames_while_moving(self):
        campad.SWIPE_LATCH = True
        eng, st = self.engine([True, True, True, False])
        self.three_fingers(eng, 0.0)
        self.assertEqual(eng.active, 3)
        st["flags"] = [True, True, True, True]          # 4th finger appears
        for k in range(7):
            eng.update(frame(LM, -0.02 * (k + 1)), 0.2 + 0.033 * k)   # moving
            self.assertEqual(eng.active, 3, "count must hold for 7 frames")
        eng.update(frame(LM, -0.02 * 8), 0.2 + 0.033 * 7)
        self.assertEqual(eng.active, 4)

    def test_short_flicker_is_ignored_while_moving(self):
        campad.SWIPE_LATCH = True
        eng, st = self.engine([True, True, True, False])
        self.three_fingers(eng, 0.0)
        st["flags"] = [True, True, True, True]
        for k in range(4):
            eng.update(frame(LM, -0.02 * (k + 1)), 0.2 + 0.033 * k)
        st["flags"] = [True, True, True, False]
        for k in range(4, 8):
            eng.update(frame(LM, -0.02 * (k + 1)), 0.2 + 0.033 * k)
        self.assertEqual(eng.active, 3)

    def test_still_hand_uses_normal_debounce(self):
        campad.SWIPE_LATCH = True
        eng, st = self.engine([True, True, True, False])
        self.three_fingers(eng, 0.0)
        st["flags"] = [True, True, True, True]
        for k in range(3):
            eng.update(frame(LM), 0.2 + 0.033 * k)      # no motion
        self.assertEqual(eng.active, 4)


if __name__ == "__main__":
    unittest.main()
