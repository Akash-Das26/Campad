"""End-to-end smoke test for main() with a fake camera and landmarker."""
import contextlib
import io
import os
import signal
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import campad


class FakeCap:
    """Fake camera. Signals 'action' (signal number or 'raise') after `at` frames."""

    def __init__(self, action=None, at=0):
        self.action = action
        self.at = at
        self.n = 0
        self.released = False

    def set(self, *a, **k):
        return True

    def isOpened(self):
        return True

    def read(self):
        self.n += 1
        if self.action is not None and self.n >= self.at:
            act, self.action = self.action, None
            if act == "raise":
                raise KeyboardInterrupt
            os.kill(os.getpid(), act)
        return True, np.zeros((480, 640, 3), np.uint8)

    def release(self):
        self.released = True


class FakeLandmarker:
    closed = False

    def detect_for_video(self, img, ts):
        return types.SimpleNamespace(hand_landmarks=[], hand_world_landmarks=[],
                                     handedness=[])

    def close(self):
        self.closed = True


class OneHandLandmarker:
    def detect_for_video(self, img, ts):
        lm = [types.SimpleNamespace(x=0.45 + 0.01 * i, y=0.45 + 0.005 * i)
              for i in range(21)]
        lmw = [types.SimpleNamespace(x=0.0, y=0.0, z=0.02 * i) for i in range(21)]
        hd = types.SimpleNamespace(category_name="Right", score=0.95)
        return types.SimpleNamespace(hand_landmarks=[lm], hand_world_landmarks=[lmw],
                                     handedness=[[hd]])

    def close(self):
        self.closed = True


class TwoHandLandmarker:
    def __init__(self):
        self.closed = False

    def detect_for_video(self, img, ts):
        lm1 = [types.SimpleNamespace(x=0.3, y=0.4) for _ in range(21)]
        lm2 = [types.SimpleNamespace(x=0.7, y=0.6) for _ in range(21)]
        lmw = [types.SimpleNamespace(x=0.0, y=0.0, z=0.02 * i) for i in range(21)]
        hd1 = types.SimpleNamespace(category_name="Right", score=0.9)
        hd2 = types.SimpleNamespace(category_name="Left", score=0.8)
        return types.SimpleNamespace(hand_landmarks=[lm1, lm2],
                                     hand_world_landmarks=[lmw, lmw],
                                     handedness=[[hd1], [hd2]])

    def close(self):
        self.closed = True


class RejectedHandLandmarker:
    """One detected hand well outside the ROI, at the bottom of the image."""

    def detect_for_video(self, img, ts):
        lm = [types.SimpleNamespace(x=0.50 + 0.002 * i, y=0.96 + 0.001 * i)
              for i in range(21)]
        lmw = [types.SimpleNamespace(x=0.0, y=0.0, z=0.02 * i) for i in range(21)]
        hd = types.SimpleNamespace(category_name="Right", score=0.95)
        return types.SimpleNamespace(hand_landmarks=[lm], hand_world_landmarks=[lmw],
                                     handedness=[[hd]])

    def close(self):
        self.closed = True


class FakePad:
    closed = False

    def __init__(self):
        self.closed = False
        self.clicks = []

    def update(self, contacts, click=False):
        self.clicks.append(bool(click))

    def close(self):
        self.closed = True


class PinchLandmarker:
    """One hand with thumb and index tips touching, other fingers relaxed."""

    POINTS = [
        (0.50, 0.75),                         # 0 wrist
        (0.47, 0.70), (0.46, 0.65), (0.46, 0.60), (0.505, 0.44),   # thumb 1-4
        (0.50, 0.60), (0.50, 0.54), (0.50, 0.48), (0.51, 0.44),   # index 5-8
        (0.52, 0.62), (0.52, 0.68), (0.54, 0.62), (0.54, 0.60),   # middle 9-12
        (0.48, 0.63), (0.48, 0.69), (0.46, 0.63), (0.46, 0.61),   # ring 13-16
        (0.46, 0.65), (0.46, 0.71), (0.44, 0.65), (0.44, 0.63),   # pinky 17-20
    ]

    def detect_for_video(self, img, ts):
        lm = [types.SimpleNamespace(x=x, y=y) for x, y in self.POINTS]
        lmw = [types.SimpleNamespace(x=0.0, y=0.0, z=0.02 * i) for i in range(21)]
        hd = types.SimpleNamespace(category_name="Right", score=0.95)
        return types.SimpleNamespace(hand_landmarks=[lm], hand_world_landmarks=[lmw],
                                     handedness=[[hd]])

    def close(self):
        self.closed = True


class FakeUInput:
    """Fake evdev UInput that records every written event."""

    instances = []

    def __init__(self, caps, **kw):
        self.caps = caps
        self.kw = kw
        self.events = []
        self.closed = False
        FakeUInput.instances.append(self)

    def write(self, etype, code, value):
        self.events.append((etype, code, value))

    def syn(self):
        pass

    def close(self):
        self.closed = True


def fake_evdev():
    import types as _types
    e = _types.SimpleNamespace(
        EV_KEY=1, EV_ABS=3, BTN_LEFT=272, BTN_RIGHT=273, BTN_TOUCH=330,
        BTN_TOOL_FINGER=325, BTN_TOOL_DOUBLETAP=326, BTN_TOOL_TRIPLETAP=327,
        BTN_TOOL_QUADTAP=328, BTN_TOOL_QUINTTAP=329,
        ABS_X=0, ABS_Y=1, ABS_MT_SLOT=47, ABS_MT_POSITION_X=53,
        ABS_MT_POSITION_Y=54, ABS_MT_TRACKING_ID=57, INPUT_PROP_POINTER=0)
    mod = _types.ModuleType("evdev")
    mod.AbsInfo = lambda *a, **k: a
    mod.UInput = FakeUInput
    mod.ecodes = e
    return mod, e


class HandHeightLandmarker:
    """One hand with a chosen wrist v (landmark 0) and index-tip v (landmark 8).

    Other landmarks sit between the two so the hand centre stays inside ROI.
    """

    def __init__(self, wrist_y, tip_y):
        self.wrist_y = wrist_y
        self.tip_y = tip_y

    def detect_for_video(self, img, ts):
        ys = [0.50] * 21
        ys[0], ys[8] = self.wrist_y, self.tip_y
        lm = [types.SimpleNamespace(x=0.50, y=y) for y in ys]
        lmw = [types.SimpleNamespace(x=0.0, y=0.0, z=0.02 * i) for i in range(21)]
        hd = types.SimpleNamespace(category_name="Right", score=0.95)
        return types.SimpleNamespace(hand_landmarks=[lm], hand_world_landmarks=[lmw],
                                     handedness=[[hd]])

    def close(self):
        self.closed = True


class TestMainSmoke(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._rec = campad.REC_DIR
        campad.REC_DIR = self.tmp.name
        self.addCleanup(lambda: setattr(campad, "REC_DIR", self._rec))

    def _run(self, argv, cap, kmi=None, clean_exit=True, name="live", expect_hand=False,
             landmarker=None):
        pad = FakePad()
        lm = landmarker or (OneHandLandmarker() if expect_hand else FakeLandmarker())
        self._cap = cap
        self._pad = pad
        self._lm = lm
        real_loop = campad.run_loop

        def loop(*a, **kw):
            kw.setdefault("max_frames", 300)
            if kmi:
                kw["clock"] = kmi
            return real_loop(*a, **kw)

        out = io.StringIO()
        with mock.patch.object(campad, "ensure_model", lambda: None), \
             mock.patch.object(campad, "VirtualTouchpad", lambda: pad), \
             mock.patch.object(campad, "DryPad", lambda: pad), \
             mock.patch.object(campad.cv2, "VideoCapture", lambda *a, **k: cap), \
             mock.patch.object(campad.vision.HandLandmarker, "create_from_options",
                               lambda *a, **k: lm), \
             mock.patch.object(campad.cv2, "destroyAllWindows", lambda: None), \
             mock.patch.object(campad, "run_loop", loop), \
             mock.patch.object(sys, "argv", ["campad.py"] + argv), \
             contextlib.redirect_stdout(out):
            if clean_exit:
                campad.main()
            else:
                with self.assertRaises(KeyboardInterrupt):
                    campad.main()
        text = out.getvalue()
        self.assertIn("log saved:", text)
        self.assertNotIn("Traceback", text)
        self.assertTrue(cap.released, "camera not released")
        self.assertTrue(lm.closed, "landmarker not closed")
        self.assertTrue(pad.closed, "pad not closed")
        files = [f for f in os.listdir(self.tmp.name) if f.startswith("live_")]
        self.assertEqual(len(files), 1, files)
        path = os.path.join(self.tmp.name, files[0])
        if clean_exit:
            self.assertFalse(files[0].endswith("_partial.npz"), files[0])
        data = np.load(path, allow_pickle=False)
        self.assertIn("ts", data)
        self.assertGreater(len(data["ts"]), 0)
        self.assertIn("constants", data)
        for k in ("n_hands", "hand_i", "hand_label", "hand_score", "hand_centres",
                  "raw_lm", "raw_accepted"):
            self.assertIn(k, data.files)
        self.assertEqual(data["raw_lm"].dtype, np.dtype("float16"))
        if expect_hand:
            self.assertTrue((data["n_hands"] == 1).all())
            self.assertTrue((data["hand_i"] == 0).all())
            self.assertTrue(all(str(x) == "Right" for x in data["hand_label"]))
            self.assertTrue(np.allclose(data["hand_score"], 0.95, atol=1e-5))
            self.assertTrue(np.isfinite(data["hand_centres"][:, :2]).all())
            self.assertTrue(np.isnan(data["hand_centres"][:, 2:]).all())
            self.assertTrue(np.isfinite(data["raw_lm"]).all())
            self.assertTrue(bool(data["raw_accepted"].all()))
        elif landmarker is None:
            self.assertTrue((data["n_hands"] == 0).all())
            self.assertTrue((data["hand_i"] == -1).all())
            self.assertTrue(all(str(x) == "" for x in data["hand_label"]))
            self.assertTrue(np.isnan(data["hand_centres"]).all())
            self.assertTrue(np.isnan(data["raw_lm"]).all())
            self.assertFalse(bool(data["raw_accepted"].any()))
        return path

    def test_normal_end(self):
        path = self._run(["--dry-run", "--log"], FakeCap(), clean_exit=True)
        with np.load(path, allow_pickle=False) as d:
            self.assertEqual(str(d["note"]), "")

    def test_note_in_log_metadata(self):
        path = self._run(["--dry-run", "--log", "--note", "screen tilted forward"],
                         FakeCap(), clean_exit=True)
        with np.load(path, allow_pickle=False) as d:
            self.assertEqual(str(d["note"]), "screen tilted forward")

    def test_hand_identity_through_main(self):
        self._run(["--dry-run", "--log"], FakeCap(), clean_exit=True,
                  expect_hand=True)

    def test_no_click_main_click_off_pinch_logged(self):
        old_click = campad.PINCH_CLICK
        self.addCleanup(lambda: setattr(campad, "PINCH_CLICK", old_click))
        path = self._run(["--dry-run", "--log", "--no-click"], FakeCap(),
                         clean_exit=True, landmarker=PinchLandmarker())
        self.assertFalse(any(self._pad.clicks), "--no-click: pad never asked for a click")
        with np.load(path, allow_pickle=False) as d:
            self.assertFalse(bool(d["click"].any()))
            self.assertEqual(str(d["constants"]) and
                             __import__("json").loads(str(d["constants"]))["PINCH_CLICK"],
                             False)
            self.assertTrue(np.isfinite(d["pinch"]).any())
            self.assertLess(float(np.nanmin(d["pinch"])), campad.PINCH_ON)
            self.assertGreater(int(d["count"].max()), 0)
        os.remove(path)
        path_on = self._run(["--dry-run", "--log"], FakeCap(),
                            clean_exit=True, landmarker=PinchLandmarker())
        self.assertTrue(any(self._pad.clicks), "default: pinch emits a click")
        with np.load(path_on, allow_pickle=False) as d:
            self.assertTrue(bool(d["click"].any()))
            self.assertEqual(__import__("json").loads(str(d["constants"]))["PINCH_CLICK"],
                             True)

    def test_virtual_touchpad_no_btn_left_events_when_click_false(self):
        fake, e = fake_evdev()
        FakeUInput.instances = []
        with mock.patch.dict(sys.modules, {"evdev": fake}):
            pad = campad.VirtualTouchpad()
            for _ in range(3):
                pad.update([(100, 100)], click=False)
            ui = FakeUInput.instances[0]
            self.assertFalse([ev for ev in ui.events if ev[1] == e.BTN_LEFT],
                             "no BTN_LEFT events when click is False")
            pad.update([(100, 100)], click=True)
            self.assertIn((e.EV_KEY, e.BTN_LEFT, 1), ui.events)
            pad.update([(100, 100)], click=True)
            self.assertEqual(sum(1 for ev in ui.events
                                 if ev[1] == e.BTN_LEFT and ev[2] == 1), 1)
            pad.update([(100, 100)], click=False)
            self.assertEqual([ev for ev in ui.events if ev[1] == e.BTN_LEFT],
                             [(e.EV_KEY, e.BTN_LEFT, 1), (e.EV_KEY, e.BTN_LEFT, 0)])
            pad.close()
            self.assertTrue(ui.closed)

    def test_two_hand_centres_through_main(self):
        path = self._run(["--dry-run", "--log"], FakeCap(), clean_exit=True,
                         landmarker=TwoHandLandmarker())
        with np.load(path, allow_pickle=False) as data:
            self.assertTrue((data["n_hands"] == 2).all())
            self.assertTrue((data["hand_i"] == 0).all())
            c = data["hand_centres"][0]
            self.assertAlmostEqual(float(c[0]), (0.3 - 0.15) / 0.7, places=5)
            self.assertAlmostEqual(float(c[1]), (0.4 - 0.15) / 0.7, places=5)
            self.assertAlmostEqual(float(c[2]), (0.7 - 0.15) / 0.7, places=5)
            self.assertAlmostEqual(float(c[3]), (0.6 - 0.15) / 0.7, places=5)
            self.assertTrue(bool(data["raw_accepted"].all()))
            self.assertAlmostEqual(float(data["raw_lm"][0, 0, 0]), 0.3, places=3)
            self.assertAlmostEqual(float(data["raw_lm"][0, 0, 1]), 0.4, places=3)

    def test_rejected_hand_keeps_raw_landmarks_through_main(self):
        path = self._run(["--dry-run", "--log"], FakeCap(), clean_exit=True,
                         landmarker=RejectedHandLandmarker())
        with np.load(path, allow_pickle=False) as data:
            self.assertTrue((data["n_hands"] == 1).all())
            self.assertTrue((data["hand_i"] == -1).all())
            self.assertFalse(bool(data["det"].any()))
            self.assertTrue(np.isnan(data["lm"]).all())
            self.assertTrue(np.isfinite(data["raw_lm"]).all())
            self.assertAlmostEqual(float(data["raw_lm"][0, 0, 0]), 0.50, places=3)
            self.assertAlmostEqual(float(data["raw_lm"][0, 0, 1]), 0.96, places=3)
            self.assertFalse(bool(data["raw_accepted"].any()))

    def test_sigterm(self):
        self._run(["--dry-run", "--log"],
                  FakeCap(action=signal.SIGTERM, at=100), clean_exit=True)

    def test_sigint(self):
        self._run(["--dry-run", "--log"],
                  FakeCap(action=signal.SIGINT, at=100), clean_exit=True)

    def test_keyboard_interrupt_is_partial_and_cleans_up(self):
        self._run(["--dry-run", "--log"],
                  FakeCap(action="raise", at=100), clean_exit=False)

    def test_ready_file_created_when_loop_starts_and_removed(self):
        ready = os.path.join(self.tmp.name, "ready.txt")
        cap = FakeCap()
        pad = FakePad()
        lm = FakeLandmarker()
        real_loop = campad.run_loop
        seen = {}

        def loop(*a, **kw):
            seen["exists"] = os.path.exists(ready)
            with open(ready, encoding="utf-8") as fh:
                seen["text"] = fh.read()
            kw.setdefault("max_frames", 3)
            return real_loop(*a, **kw)

        out = io.StringIO()
        with mock.patch.object(campad, "ensure_model", lambda: None), \
             mock.patch.object(campad, "VirtualTouchpad", lambda: pad), \
             mock.patch.object(campad, "DryPad", lambda: pad), \
             mock.patch.object(campad.cv2, "VideoCapture", lambda *a, **k: cap), \
             mock.patch.object(campad.vision.HandLandmarker, "create_from_options",
                               lambda *a, **k: lm), \
             mock.patch.object(campad.cv2, "destroyAllWindows", lambda: None), \
             mock.patch.object(campad, "run_loop", loop), \
             mock.patch.object(sys, "argv", ["campad.py", "--dry-run", "--log",
                                              "--ready-file", ready]), \
             contextlib.redirect_stdout(out):
            campad.main()
        self.assertTrue(seen.get("exists"))
        self.assertIn("pid ", seen.get("text", ""))
        self.assertIn("log ", seen.get("text", ""))
        self.assertFalse(os.path.exists(ready))
        text = out.getvalue()
        self.assertIn("log -> ", text)
        self.assertIn("campad running. Ctrl-C to quit.", text)

    def test_max_contacts_cli_validation(self):
        import subprocess
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "campad.py")
        for bad in ("0", "5"):
            out = subprocess.run([sys.executable, script, "--max-contacts", bad],
                                 capture_output=True, text=True, timeout=120)
            self.assertEqual(out.returncode, 2, out.stderr)
            self.assertIn("--max-contacts must be 1..", out.stderr)

    def _run_conf(self, argv):
        captured = {}
        pad = FakePad()
        lm = FakeLandmarker()
        cap = FakeCap()
        real_loop = campad.run_loop

        def loop(*a, **kw):
            kw.setdefault("max_frames", 3)
            return real_loop(*a, **kw)

        def create(opts):
            captured["opts"] = opts
            return lm

        out = io.StringIO()
        with mock.patch.object(campad, "ensure_model", lambda: None), \
             mock.patch.object(campad, "VirtualTouchpad", lambda: pad), \
             mock.patch.object(campad, "DryPad", lambda: pad), \
             mock.patch.object(campad.cv2, "VideoCapture", lambda *a, **k: cap), \
             mock.patch.object(campad.vision.HandLandmarker, "create_from_options",
                               create), \
             mock.patch.object(campad.cv2, "destroyAllWindows", lambda: None), \
             mock.patch.object(campad, "run_loop", loop), \
             mock.patch.object(sys, "argv", ["campad.py"] + argv), \
             contextlib.redirect_stdout(out):
            campad.main()
        files = [f for f in os.listdir(self.tmp.name) if f.startswith("live_")]
        self.assertEqual(len(files), 1, files)
        return captured["opts"], os.path.join(self.tmp.name, files[0])

    def test_conf_defaults_through_main(self):
        opts, path = self._run_conf(["--dry-run", "--log"])
        self.assertAlmostEqual(opts.min_hand_detection_confidence, 0.6)
        self.assertAlmostEqual(opts.min_hand_presence_confidence, 0.5)
        self.assertAlmostEqual(opts.min_tracking_confidence, 0.5)
        with np.load(path, allow_pickle=False) as d:
            for k, v in (("detect_conf", 0.6), ("presence_conf", 0.5),
                         ("tracking_conf", 0.5)):
                self.assertIn(k, d.files)
                self.assertAlmostEqual(float(d[k]), v)

    def test_conf_flags_through_main(self):
        opts, path = self._run_conf(["--dry-run", "--log",
                                     "--detect-conf", "0.4",
                                     "--presence-conf", "0.3",
                                     "--tracking-conf", "0.3"])
        self.assertAlmostEqual(opts.min_hand_detection_confidence, 0.4)
        self.assertAlmostEqual(opts.min_hand_presence_confidence, 0.3)
        self.assertAlmostEqual(opts.min_tracking_confidence, 0.3)
        with np.load(path, allow_pickle=False) as d:
            self.assertAlmostEqual(float(d["detect_conf"]), 0.4)
            self.assertAlmostEqual(float(d["presence_conf"]), 0.3)
            self.assertAlmostEqual(float(d["tracking_conf"]), 0.3)

    def test_conf_cli_validation(self):
        import subprocess
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "campad.py")
        for flag in ("--detect-conf", "--presence-conf", "--tracking-conf"):
            for bad in ("0", "1.5"):
                out = subprocess.run([sys.executable, script, flag, bad],
                                     capture_output=True, text=True, timeout=120)
                self.assertEqual(out.returncode, 2, out.stderr)
                self.assertIn("must be in (0, 1]", out.stderr)


class TestPreviewHandHeight(unittest.TestCase):
    """Preview hand-height readout through main() (fake camera and detector)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._rec = campad.REC_DIR
        campad.REC_DIR = self.tmp.name
        self.addCleanup(lambda: setattr(campad, "REC_DIR", self._rec))

    def _run_preview(self, argv, landmarker, frames=4):
        before = set(os.listdir(self.tmp.name))
        pad = FakePad()
        cap = FakeCap()
        put_calls, line_calls = [], []
        real_put = campad.cv2.putText
        real_line = campad.cv2.line

        def put(img, text, org, font, scale, colour, thick, *a, **k):
            put_calls.append((str(text), tuple(int(c) for c in colour)))
            return real_put(img, text, org, font, scale, colour, thick, *a, **k)

        def line(img, p1, p2, colour, thick, *a, **k):
            line_calls.append((tuple(p1), tuple(p2), tuple(int(c) for c in colour),
                               int(thick)))
            return real_line(img, p1, p2, colour, thick, *a, **k)

        tick = {"t": 0.0}

        def clock():
            tick["t"] += 0.033
            return tick["t"]

        real_loop = campad.run_loop

        def loop(*a, **kw):
            kw.setdefault("max_frames", frames)
            kw["clock"] = clock
            return real_loop(*a, **kw)

        out = io.StringIO()
        with mock.patch.object(campad, "ensure_model", lambda: None), \
             mock.patch.object(campad, "VirtualTouchpad", lambda: pad), \
             mock.patch.object(campad, "DryPad", lambda: pad), \
             mock.patch.object(campad.cv2, "VideoCapture", lambda *a, **k: cap), \
             mock.patch.object(campad.vision.HandLandmarker, "create_from_options",
                               lambda *a, **k: landmarker), \
             mock.patch.object(campad.cv2, "imshow", lambda *a, **k: None), \
             mock.patch.object(campad.cv2, "waitKey", lambda *a, **k: 255), \
             mock.patch.object(campad.cv2, "destroyAllWindows", lambda: None), \
             mock.patch.object(campad.cv2, "putText", put), \
             mock.patch.object(campad.cv2, "line", line), \
             mock.patch.object(campad, "run_loop", loop), \
             mock.patch.object(sys, "argv", ["campad.py"] + argv), \
             contextlib.redirect_stdout(out):
            campad.main()
        files = [f for f in os.listdir(self.tmp.name)
                 if f.startswith("live_") and f not in before]
        path = os.path.join(self.tmp.name, files[0]) if files else None
        return put_calls, line_calls, out.getvalue(), path

    def _readout(self, puts):
        want = [c for c in puts if c[0].startswith("wrist v")
                or c[0] in ("no hand", "outside box")]
        self.assertTrue(want, puts)
        return want[0]

    def test_green_red_no_hand_and_line(self):
        # GREEN: wrist v < 0.95 and tip v < 0.90.
        puts, lines, _out, _p = self._run_preview(
            ["--dry-run", "--log", "--preview"], HandHeightLandmarker(0.80, 0.50))
        self.assertEqual(self._readout(puts), ("wrist v 0.80 / tip v 0.50", (0, 255, 0)))
        # Thin line at v 0.95 on the 480-px frame: y = 456.
        self.assertTrue(any(p1 == (0, 456) and p2 == (639, 456) and thick == 1
                            for p1, p2, _col, thick in lines), lines)
        # RED: wrist v >= 0.95, even with the tip high.
        puts, _l, _o, _p = self._run_preview(
            ["--dry-run", "--log", "--preview"], HandHeightLandmarker(0.96, 0.55))
        self.assertEqual(self._readout(puts), ("wrist v 0.96 / tip v 0.55", (0, 0, 255)))
        # AMBER: wrist in view but tip v >= 0.90.
        puts, _l, _o, _p = self._run_preview(
            ["--dry-run", "--log", "--preview"], HandHeightLandmarker(0.80, 0.90))
        self.assertEqual(self._readout(puts), ("wrist v 0.80 / tip v 0.90", (0, 200, 255)))
        # No detection.
        puts, _l, _o, _p = self._run_preview(
            ["--dry-run", "--log", "--preview"], FakeLandmarker())
        self.assertEqual(self._readout(puts), ("no hand", (220, 220, 220)))
        # Detected but ROI-rejected: raw hand exists, so outside box (amber).
        puts, _l, _o, _p = self._run_preview(
            ["--dry-run", "--log", "--preview"], RejectedHandLandmarker())
        self.assertEqual(self._readout(puts), ("outside box", (0, 200, 255)))

    def test_boundaries(self):
        frame = np.zeros((480, 640, 3), np.uint8)
        lm = [(0.5, 0.5)] * 21
        # wrist 0.95 exactly is RED; 0.949 with tip 0.899 is GREEN; tip 0.90 is not.
        lm[0] = (0.5, 0.95)
        lm[8] = (0.5, 0.40)
        text, col = campad.hand_height_readout(frame, lm)
        self.assertEqual((text, col), ("wrist v 0.95 / tip v 0.40", (0, 0, 255)))
        lm[0] = (0.5, 0.949)
        lm[8] = (0.5, 0.899)
        self.assertEqual(campad.hand_height_readout(frame, lm)[1], (0, 255, 0))
        lm[8] = (0.5, 0.90)
        self.assertEqual(campad.hand_height_readout(frame, lm)[1], (0, 200, 255))
        # Raw hand but rejected (lm None): outside box. Nothing detected: no hand.
        raw = [(0.5, 0.96)] * 21
        self.assertEqual(campad.hand_height_readout(frame, None, raw),
                         ("outside box", (0, 200, 255)))
        self.assertEqual(campad.hand_height_readout(frame, None, None),
                         ("no hand", (220, 220, 220)))

    def test_log_and_stdout_unchanged_by_preview(self):
        for make in (lambda: HandHeightLandmarker(0.80, 0.50),
                     RejectedHandLandmarker):
            _p, _l, out_on, path_on = self._run_preview(
                ["--dry-run", "--log", "--preview"], make())
            _p, _l, out_off, path_off = self._run_preview(
                ["--dry-run", "--log"], make())
            self.assertIsNotNone(path_on)
            self.assertIsNotNone(path_off)
            self.assertNotEqual(path_on, path_off)
            # The only stdout difference allowed is the epoch-based log path.
            self.assertEqual(out_on.replace(path_on, "<log>"),
                             out_off.replace(path_off, "<log>"))
            with np.load(path_on, allow_pickle=False) as on, \
                    np.load(path_off, allow_pickle=False) as off:
                self.assertEqual(sorted(on.files), sorted(off.files))
                for k in on.files:
                    if k == "started":       # wall-clock metadata only
                        continue
                    eq = np.array_equal(on[k], off[k],
                                        equal_nan=on[k].dtype.kind == "f")
                    self.assertTrue(eq, k)


if __name__ == "__main__":
    unittest.main()
