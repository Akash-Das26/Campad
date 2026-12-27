#!/usr/bin/env python3
"""Unit tests for the candidate fixes. Offline, synthetic.

All candidates are OFF by default except INDEX_REQUIRED_TOUCHDOWN.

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
            "SWIPE_LATCH", "INDEX_REQUIRED_TOUCHDOWN", "PREFIX_ONLY",
            "TOUCHDOWN_SETTLE", "TOUCHDOWN_SETTLE_SPEED", "TOUCHDOWN_SETTLE_S",
            "SETTLE_MIN_CONTACTS", "PINCH_ARMED_S", "PINCH_MIN_HOLD_S",
            "CLICK_FOLLOWS_PINCH", "PINCH_CLICK")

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
    def test_candidate_defaults(self):
        self.assertFalse(campad.TOUCHDOWN_GATE)
        self.assertEqual(campad.PINCH_RELEASE_FRAMES, 1)
        self.assertEqual(campad.PINCH_OTHERS_MIN, 1)
        self.assertFalse(campad.SWIPE_LATCH)
        self.assertEqual(campad.SWIPE_LATCH_FRAMES, 8)
        self.assertTrue(campad.INDEX_REQUIRED_TOUCHDOWN)     # on by default
        self.assertFalse(campad.PREFIX_ONLY)
        self.assertFalse(campad.TOUCHDOWN_SETTLE)
        self.assertEqual(campad.TOUCHDOWN_SETTLE_SPEED, 0.20)
        self.assertEqual(campad.TOUCHDOWN_SETTLE_S, 0.15)
        self.assertEqual(campad.SETTLE_MIN_CONTACTS, 1)
        self.assertEqual(campad.PINCH_ARMED_S, 0.0)
        self.assertEqual(campad.PINCH_MIN_HOLD_S, 0.0)
        self.assertFalse(campad.CLICK_FOLLOWS_PINCH)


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


class TestIndexPatterns(Base):
    def test_index_required_touchdown(self):
        campad.INDEX_REQUIRED_TOUCHDOWN = False                 # old rule, for comparison
        eng, st = self.engine([False, False, True, True])        # 0011: ring + pinky
        for k in range(5):
            c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertEqual(len(c), 2, "old rule: 0011 touches down (2 contacts)")
        campad.INDEX_REQUIRED_TOUCHDOWN = True
        eng, st = self.engine([False, False, True, True])
        for k in range(6):
            c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * k)
            self.assertEqual(len(c), 0, "no index flag: no touch-down")
        st["flags"] = [True, False, False, False]               # 1000: index ON
        for k in range(3):                                      # debounce 3 frames
            c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * (6 + k))
        self.assertEqual(len(c), 1)

    def test_pinch_latch_allows_touchdown_without_index_flag(self):
        campad.INDEX_REQUIRED_TOUCHDOWN = True
        eng, st = self.engine([False] * 4, pinch=0.10)
        for k in range(6):
            c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertTrue(eng.pinched)
        self.assertEqual(len(c), 1)

    def test_prefix_only_holds_non_prefix_patterns(self):
        campad.PREFIX_ONLY = True
        eng, st = self.engine([True, True, False, False])        # 1100
        for k in range(4):
            c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertEqual(eng.active, 2)
        for pat in ([True, False, False, True], [False, False, True, True],
                    [False, True, False, False], [True, True, False, True]):
            st["flags"] = pat
            for k in range(5):
                c, _click, _info = eng.update(frame(LM), 0.3 + 0.033 * k)
                self.assertEqual(eng.active, 2, f"{pat} must hold the output")
        st["flags"] = [True, True, True, True]                   # 1111 is a prefix
        for k in range(3):
            c, _click, _info = eng.update(frame(LM), 0.6 + 0.033 * k)
        self.assertEqual(eng.active, 4)

    def test_prefix_only_blocks_touchdown_on_non_prefix(self):
        campad.PREFIX_ONLY = True
        eng, st = self.engine([False, True, True, False])        # 0110
        for k in range(6):
            c, _click, _info = eng.update(frame(LM), 0.1 + 0.033 * k)
            self.assertEqual(len(c), 0)

    def test_prefix_rule_does_not_apply_during_pinch(self):
        campad.PREFIX_ONLY = True
        campad.PINCH_RELEASE_FRAMES = 10                # keep the pinch latched
        eng, st = self.engine([False] * 4, pinch=0.10)
        for k in range(4):
            eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertTrue(eng.pinched)
        st["flags"] = [False, False, True, True]                 # non-prefix flags while pinched
        for k in range(4, 8):
            eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertTrue(eng.pinched)
        self.assertEqual(eng.active, 1)


class TestPinchArmed(Base):
    def test_off_by_default_allows_pinch_without_index(self):
        campad.PINCH_ARMED_S = 0.0
        eng, st = self.engine([False] * 4, pinch=0.10)
        for k in range(3):
            eng.update(frame(LM), 0.1 + 0.033 * k)
        self.assertTrue(eng.pinched)

    def test_blocks_pinch_from_count_0_without_recent_index(self):
        campad.PINCH_ARMED_S = 1.0
        eng, st = self.engine([True, False, False, False], pinch=0.50)
        eng.update(frame(LM), 0.10)                    # index ON at 0.10 s only
        st["flags"] = [False] * 4
        st["pinch"] = 0.10
        for k in range(3):                             # t >= 1.3 s: index ON too old
            eng.update(frame(LM), 1.30 + 0.033 * k)
        self.assertFalse(eng.pinched)
        self.assertEqual(eng.active, 0)

    def test_allows_pinch_when_index_was_on_within_window(self):
        campad.PINCH_ARMED_S = 1.0
        eng, st = self.engine([True, False, False, False], pinch=0.50)
        eng.update(frame(LM), 0.50)                    # index ON at 0.50 s
        st["flags"] = [False] * 4
        st["pinch"] = 0.10
        for k in range(3):                             # t = 1.0..1.066 s: within 1.0 s
            eng.update(frame(LM), 1.00 + 0.033 * k)
        self.assertTrue(eng.pinched)

    def test_pinch_start_while_count_positive_is_unchanged(self):
        campad.PINCH_ARMED_S = 1.0
        eng, st = self.engine([True, False, False, False], pinch=0.50)
        for k in range(4):                             # 1 contact active, index ON
            c, _cl, _i = eng.update(frame(LM), 0.10 + 0.033 * k)
        self.assertEqual(len(c), 1)
        st["flags"] = [False] * 4                      # index OFF, pad still at 1
        st["pinch"] = 0.10
        for k in range(3):                             # > 1.0 s later: index ON too old
            eng.update(frame(LM), 2.00 + 0.033 * k)
        self.assertTrue(eng.pinched, "active count > 0: existing pinch rules apply")

    def test_arm_window_starts_at_count_0(self):
        campad.PINCH_ARMED_S = 1.0
        eng, st = self.engine([True, False, False, False], pinch=0.50)
        for k in range(4):
            eng.update(frame(LM), 0.10 + 0.033 * k)
        self.assertEqual(eng.active, 1)
        # lift to 0, then wait > 1 s with index OFF, then try a pinch
        st["flags"] = [False] * 4
        for k in range(8):
            eng.update(frame(LM), 0.50 + 0.033 * k)
        self.assertEqual(eng.active, 0)
        st["pinch"] = 0.10
        for k in range(3):
            eng.update(frame(LM), 2.00 + 0.033 * k)
        self.assertFalse(eng.pinched)


class TestPinchMinHold(Base):
    def _run(self, eng, st, n, pinch=0.10, flags=(False,) * 4, start=0.1):
        out = []
        for k in range(n):
            st["flags"] = list(flags)
            st["pinch"] = pinch
            t = start + 0.033 * k
            c, click, _info = eng.update(frame(LM), t)
            out.append((t, len(c), bool(click), eng.pinched))
        return out

    def test_off_by_default_click_starts_with_pinch(self):
        eng, st = self.engine([False] * 4, pinch=0.10)
        rows = self._run(eng, st, 6)
        self.assertTrue(rows[-1][2])
        first_click = next(r[0] for r in rows if r[2])
        first_pinch = next(r[0] for r in rows if r[3])
        self.assertLess(first_click - first_pinch, 0.15)

    def test_min_hold_delays_the_click(self):
        campad.PINCH_MIN_HOLD_S = 0.20
        eng, st = self.engine([False] * 4, pinch=0.10)
        rows = self._run(eng, st, 12)
        first_pinch = next(r[0] for r in rows if r[3])
        clicks = [r for r in rows if r[2]]
        self.assertTrue(clicks)
        self.assertGreaterEqual(clicks[0][0] - first_pinch, 0.20 - 1e-9)
        early = [r for r in rows if r[2] and r[0] - first_pinch < 0.20 - 1e-9]
        self.assertEqual(early, [])

    def test_short_pinch_makes_no_click_and_no_stuck_press(self):
        campad.PINCH_MIN_HOLD_S = 0.30
        eng, st = self.engine([False] * 4, pinch=0.10)
        self._run(eng, st, 3)                 # pinch starts, then released early
        st["pinch"] = 0.40
        t = 0.1 + 0.033 * 3
        c, click, _info = eng.update(frame(LM), t)
        self.assertFalse(eng.pinched)
        self.assertFalse(click)
        rows = self._run(eng, st, 10, pinch=0.40, start=0.1 + 0.033 * 4)
        self.assertTrue(all(not r[2] for r in rows))
        self.assertFalse(eng.pinched)

    def test_long_pinch_clicks_then_releases(self):
        campad.PINCH_MIN_HOLD_S = 0.20
        eng, st = self.engine([False] * 4, pinch=0.10)
        rows = self._run(eng, st, 12)
        self.assertTrue(any(r[2] for r in rows))
        rows = self._run(eng, st, 5, pinch=0.40, start=0.1 + 0.033 * 12)
        self.assertTrue(all(not r[2] for r in rows[-2:]))

    def test_second_pinch_starts_a_new_hold(self):
        campad.PINCH_MIN_HOLD_S = 0.20
        eng, st = self.engine([False] * 4, pinch=0.10)
        self._run(eng, st, 3)
        st["pinch"] = 0.40
        eng.update(frame(LM), 0.199)
        self.assertFalse(eng.pinched)
        rows = self._run(eng, st, 12, pinch=0.10, start=0.1 + 0.033 * 4)
        first_pinch = next(r[0] for r in rows if r[3])
        clicks = [r[0] for r in rows if r[2]]
        self.assertTrue(clicks)
        self.assertGreaterEqual(clicks[0] - first_pinch, 0.20 - 1e-9)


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


class TestTouchdownSettle(Base):
    def _run(self, eng, st, ts, dy=0.0):
        out = []
        for k, t in enumerate(ts):
            st["flags"] = [True, False, False, False]
            c, _click, _info = eng.update(frame(LM, dy * k), t)
            out.append(len(c))
        return out

    def test_off_by_default_does_not_delay_fast_hand(self):
        ts = [0.1 + 0.033 * k for k in range(6)]
        eng, st = self.engine([True, False, False, False])
        # hand moves fast every frame (0.08 image y per 0.033 s)
        n = self._run(eng, st, ts, dy=0.08)
        self.assertEqual(n[-1], 1)

    def test_moving_hand_blocks_touchdown(self):
        campad.TOUCHDOWN_SETTLE = True
        ts = [0.1 + 0.033 * k for k in range(8)]
        eng, st = self.engine([True, False, False, False])
        n = self._run(eng, st, ts, dy=0.08)
        self.assertEqual(max(n), 0, "hand moves above the speed limit: no touch-down")

    def test_still_hand_touches_down_after_the_settle_time(self):
        campad.TOUCHDOWN_SETTLE = True
        ts = [0.1 + 0.03 * k for k in range(8)]      # 0, 30, 60 ... ms
        eng, st = self.engine([True, False, False, False])
        n = self._run(eng, st, ts, dy=0.0)
        # slow from the first frame; settle needs 150 ms; cand needs 3 frames
        self.assertEqual(n[3], 0)                    # t = 0.19, 90 ms slow
        self.assertEqual(n[4], 0)                    # t = 0.22, 120 ms slow
        self.assertEqual(n[5], 1)                    # t = 0.25, 150 ms slow: allowed

    def test_absence_resets_settle(self):
        campad.TOUCHDOWN_SETTLE = True
        ts = [0.1 + 0.03 * k for k in range(8)]
        eng, st = self.engine([True, False, False, False])
        for k in range(4):                           # hand still in view for 90 ms
            eng.update(frame(LM), ts[k])
        eng.update(None, ts[4])                      # hand gone
        self.assertIsNone(eng.slow_since)
        n = []
        for k in range(5, 8):
            c, _click, _info = eng.update(frame(LM), ts[k])
            n.append(len(c))
        self.assertEqual(n, [0, 0, 0])               # only 60 ms slow since return

    def test_non_zero_touchdowns_are_not_delayed(self):
        campad.TOUCHDOWN_SETTLE = True
        ts = [0.1 + 0.03 * k for k in range(14)]
        eng, st = self.engine([True, True, False, False])
        for k in range(8):                           # still hand: settled at t = 0.25
            c, _click, _info = eng.update(frame(LM), ts[k])
        self.assertEqual(len(c), 2)
        # grow from 2 to 3 while the hand moves fast: no settle check
        for k in range(8, 14):
            st["flags"] = [True, True, True, False]
            c, _click, _info = eng.update(frame(LM, 0.08 * k), ts[k])
        self.assertEqual(len(c), 3)

    def test_settle_min_contacts_3_leaves_one_and_two_fingers_alone(self):
        campad.TOUCHDOWN_SETTLE = True
        campad.SETTLE_MIN_CONTACTS = 3
        ts = [0.1 + 0.033 * k for k in range(8)]
        for flags, want in (([True, False, False, False], 1),
                            ([True, True, False, False], 2),
                            ([True, True, True, False], 0)):
            eng, st = self.engine(flags)
            n = [len(eng.update(frame(LM, 0.08 * k), t)[0])
                 for k, t in enumerate(ts)]
            self.assertEqual(max(n), want, f"flags {flags}")

    def test_settle_min_contacts_1_gates_all(self):
        campad.TOUCHDOWN_SETTLE = True
        campad.SETTLE_MIN_CONTACTS = 1
        ts = [0.1 + 0.033 * k for k in range(8)]
        for flags in ([True, False, False, False], [True, True, False, False]):
            eng, st = self.engine(flags)
            n = [len(eng.update(frame(LM, 0.08 * k), t)[0])
                 for k, t in enumerate(ts)]
            self.assertEqual(max(n), 0, f"flags {flags}")


class TestClickFollowsPinch(Base):
    def _click_engine(self, follows):
        campad.CLICK_FOLLOWS_PINCH = follows
        eng, st = self.engine([True, False, False, False], pinch=0.10)
        t = 0.1
        for k in range(3):
            c, click, _info = eng.update(frame(LM), t)
            t += 0.033
        self.assertEqual(len(c), 1)
        self.assertTrue(click)
        self.assertTrue(eng.pinched)
        return eng, st, t

    def test_pinch_click_off_keeps_engine_output_only_click_is_false(self):
        self.assertTrue(campad.PINCH_CLICK)
        self.assertIn("PINCH_CLICK", campad.engine_constants())
        self.assertIs(campad.engine_constants()["PINCH_CLICK"], True)
        campad.CLICK_FOLLOWS_PINCH = False

        def run(pinch_click):
            campad.PINCH_CLICK = pinch_click
            eng, _st = self.engine([True, False, False, False], pinch=0.10)
            out = []
            t = 0.1
            for _k in range(12):
                c, clk, info = eng.update(frame(LM), t)
                out.append((len(c), [tuple(p) for p in c], bool(clk),
                            list(info["flags"]), list(info["fingers"]),
                            info["pinch"], bool(eng.pinched), eng.active))
                t += 0.033
            return eng, out, t

        eng_on, out_on, t = run(True)
        eng_off, out_off, _t = run(False)
        self.assertTrue(any(row[2] for row in out_on), "default: pinch emits a click")
        self.assertFalse(any(row[2] for row in out_off),
                         "PINCH_CLICK False: click is always False")
        for a, b in zip(out_on, out_off):
            self.assertEqual(a[0], b[0])
            self.assertEqual(a[1], b[1])
            self.assertEqual(a[3], b[3])
            self.assertEqual(a[4], b[4])
            self.assertEqual(a[5], b[5])
            self.assertEqual(a[6], b[6])
            self.assertEqual(a[7], b[7])
        self.assertTrue(eng_off.pinched, "pinch state is still computed and logged")
        # Hand-loss hold keeps click False too.
        c1, click1, _ = eng_off.update(None, t)
        c2, click2, _ = eng_off.update(None, t + 0.033)
        self.assertEqual(len(c1), 1)
        self.assertFalse(click1)
        self.assertFalse(click2)
        self.assertIn("PINCH_CLICK", campad.engine_constants())
        self.assertIs(campad.engine_constants()["PINCH_CLICK"], False)

    def test_pinch_end_during_count_debounce_gives_click_false_same_frame(self):
        eng, st, t = self._click_engine(True)
        st["flags"] = [False] * 4
        st["pinch"] = 0.40
        c, click, _info = eng.update(frame(LM), t)
        self.assertFalse(eng.pinched)
        self.assertEqual(len(c), 1, "contacts are still held")
        self.assertFalse(click, "candidate: click False the same frame")
        self.assertEqual(eng.cand, 0)
        self.assertLess(eng.cand_frames, campad.STABLE_FRAMES)
        # default holds the click during the same debounce
        eng2, st2, t2 = self._click_engine(False)
        st2["flags"] = [False] * 4
        st2["pinch"] = 0.40
        c2, click2, _info = eng2.update(frame(LM), t2)
        self.assertEqual(len(c2), 1)
        self.assertTrue(click2)

    def test_hand_lost_hold_is_unchanged(self):
        eng, st, t = self._click_engine(True)
        c, click, _info = eng.update(None, t)
        self.assertEqual(len(c), 1)
        self.assertTrue(click, "hand-loss hold still keeps the click")
        # after a tracked pinch-off masked click to False, the hold stays False
        st["flags"] = [False] * 4
        st["pinch"] = 0.40
        eng.update(frame(LM), t + 0.033)
        c2, click2, _info = eng.update(None, t + 0.066)
        self.assertEqual(len(c2), 1)
        self.assertFalse(click2)

    def test_pinch_end_during_min_contact_s_gives_click_false_contact_held(self):
        eng, st, t = self._click_engine(True)
        st["flags"] = [False] * 4
        st["pinch"] = 0.40
        seen = None
        for k in range(6):
            c, click, _info = eng.update(frame(LM), t + 0.033 * k)
            if (not eng.pinched and eng.cand == 0
                    and eng.cand_frames >= campad.STABLE_FRAMES):
                seen = (len(c), click, t + 0.033 * k - eng.last_add_t)
                break
        self.assertIsNotNone(seen, "MIN_CONTACT_S branch not reached")
        n, click, age = seen
        self.assertEqual(n, 1, "contact is held during MIN_CONTACT_S")
        self.assertFalse(click)
        self.assertLess(age, campad.MIN_CONTACT_S)
        # default holds the click in the same branch
        eng2, st2, t2 = self._click_engine(False)
        st2["flags"] = [False] * 4
        st2["pinch"] = 0.40
        clicks = []
        for k in range(6):
            c2, click2, _info = eng2.update(frame(LM), t2 + 0.033 * k)
            clicks.append((len(c2), click2))
        self.assertIn((1, True), clicks)

    def test_long_drag_is_not_split(self):
        eng, st, t = self._click_engine(True)
        st["flags"] = [False] * 4
        st["pinch"] = 0.15
        clicks = []
        for k in range(20):
            c, click, _info = eng.update(frame(LM, 0.002 * (k + 1)), t + 0.033 * k)
            self.assertEqual(len(c), 1)
            clicks.append(click)
        c, click, _info = eng.update(None, t + 0.033 * 20)      # brief hand loss
        self.assertEqual(len(c), 1)
        clicks.append(click)
        for k in range(5):
            c, click, _info = eng.update(frame(LM, 0.05 + 0.002 * k),
                                          t + 0.033 * (21 + k))
            self.assertEqual(len(c), 1)
            clicks.append(click)
        self.assertTrue(all(clicks), "long drag must not be split")


if __name__ == "__main__":
    unittest.main()
