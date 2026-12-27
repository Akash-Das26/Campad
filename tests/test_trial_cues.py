"""Offline tests for trial_cues.py using a fake clock (no waiting)."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import trial_cues


class TestTrialCues(unittest.TestCase):
    def test_script_a_plan(self):
        cues = trial_cues.script_a()
        types = [c["type"] for c in cues]
        self.assertEqual(types[0], "OUT")
        self.assertEqual(types[-1], "OUT")
        self.assertEqual(types.count("ENTER"), 3)
        self.assertEqual(types.count("HOLD STILL"), 2)
        self.assertEqual(types.count("POINTER"), 1)
        self.assertEqual(types.count("CLUTCH"), 3)
        self.assertEqual(types.count("CLICK"), 3)
        self.assertEqual(types.count("DOUBLE-CLICK"), 2)
        self.assertEqual(types.count("DRAG"), 3)
        self.assertEqual(types.count("SCROLL"), 6)
        self.assertEqual(sum(1 for c in cues if c["type"] == "SCROLL"
                             and c["expect"]["direction"] == "up"), 3)
        self.assertEqual(sum(1 for c in cues if c["type"] == "SCROLL"
                             and c["expect"]["direction"] == "down"), 3)
        drag = next(c for c in cues if c["type"] == "DRAG")
        self.assertTrue(any("HOLD" in p["text"] for p in drag["phases"]))
        self.assertEqual(sum(p["duration"] for p in drag["phases"]), drag["duration"])

    def test_script_a2_plan(self):
        cues = trial_cues.script_a2()
        types = [c["type"] for c in cues]
        self.assertEqual(types[0], "OUT")
        self.assertEqual(types[-1], "OUT")
        self.assertEqual(types.count("SWEEP"), 2)
        self.assertEqual(types.count("DISTRACTOR"), 2)
        self.assertEqual(types.count("ENTER"), 3)
        self.assertEqual(types.count("CLICK"), 3)
        self.assertEqual([c["cue_id"] for c in cues], list(range(1, len(cues) + 1)))
        sweep = next(c for c in cues if c["type"] == "SWEEP")
        self.assertEqual(sweep["expect"]["contacts"], 1)
        self.assertEqual(len(sweep["phases"]), 2)
        dist = next(c for c in cues if c["type"] == "DISTRACTOR")
        self.assertEqual(dist["expect"]["contacts"], 1)
        self.assertEqual(len(dist["phases"]), 3)

    def test_script_b2_same_as_b(self):
        self.assertEqual([c["type"] for c in trial_cues.script_b2()],
                         [c["type"] for c in trial_cues.script_b()])
        self.assertEqual([c["type"] for c in trial_cues.script_b2(with_4finger=True)],
                         [c["type"] for c in trial_cues.script_b(with_4finger=True)])

    def test_script_b_defaults_and_flags(self):
        base = trial_cues.script_b()
        types = [c["type"] for c in base]
        self.assertEqual(types[0], "OUT")
        self.assertEqual(types[-1], "OUT")
        self.assertEqual(types.count("ENTER"), 6)
        self.assertEqual(types.count("SWIPE3"), 6)
        self.assertEqual(types.count("SWIPE4"), 0)
        self.assertFalse(any(c["expect"].get("swipe") in ("up", "down") for c in base))
        self.assertEqual(types.count("HOLD STILL"), 1)
        self.assertEqual(base[-1]["duration"], 10)
        with4 = trial_cues.script_b(with_4finger=True)
        self.assertEqual([c["type"] for c in with4].count("SWIPE4"), 6)
        withv = trial_cues.script_b(with_vertical=True)
        self.assertEqual(sum(1 for c in withv if c["type"] == "SWIPE3"
                             and c["expect"].get("swipe") in ("up", "down")), 6)

    def test_fake_clock_run_writes_contiguous_json(self):
        cues = trial_cues.script_a()
        state = {"t": 1000.0}

        def clock():
            return state["t"]

        def sleep(dt):
            state["t"] += dt
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cues_test.json")
            data, out = trial_cues.run_plan(cues, out_path=path, clock=clock,
                                            sleep=sleep, notify=seen.append,
                                            printer=lambda _t: None)
            self.assertEqual(out, path)
            with open(path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            self.assertEqual(len(loaded["cues"]), len(cues))
            self.assertEqual(loaded["started"], 1000.0)
            prev_end = 1000.0
            for c, src in zip(loaded["cues"], cues):
                self.assertAlmostEqual(c["start"], prev_end)
                self.assertAlmostEqual(c["end"] - c["start"], src["duration"])
                self.assertEqual(c["type"], src["type"])
                self.assertEqual(c["expect"], src["expect"])
                self.assertEqual(len(c["phases"]), len(src["phases"]))
                prev_end = c["end"]
            self.assertAlmostEqual(loaded["finished"], prev_end)
            self.assertEqual(len(seen), sum(len(c["phases"]) for c in cues))

    def test_countdown_is_printed_one_second_at_a_time(self):
        cues = [trial_cues.cue(1, "OUT", "OUT: hand down", 3)]
        state = {"t": 100.0}
        out = []

        def clock():
            return state["t"]

        def sleep(dt):
            state["t"] += dt
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cues.json")
            trial_cues.run_plan(cues, out_path=path, clock=clock, sleep=sleep,
                                notify=lambda _t: False, printer=out.append)
        text = "\n".join(out)
        self.assertIn("OUT: HAND DOWN", text)          # large banner, uppercase
        self.assertIn("TIME LEFT:  3 s", text)
        self.assertIn("TIME LEFT:  2 s", text)
        self.assertIn("TIME LEFT:  1 s", text)
        self.assertEqual(sum(1 for line in out if "TIME LEFT:" in line), 3)

    def test_ready_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "nope.ready")
            with mock.patch.object(trial_cues, "campad_log_processes", lambda: []):
                self.assertIsNotNone(trial_cues.ready_reason(missing))
                self.assertIsNone(trial_cues.ready_reason(missing, force=True))
                open(missing, "w").close()
                self.assertIsNone(trial_cues.ready_reason(missing))
            with mock.patch.object(trial_cues, "campad_log_processes",
                                   lambda: [(1, ["python", "campad.py", "--log"])]):
                self.assertIsNone(trial_cues.ready_reason(os.path.join(tmp, "other")))

    def test_cli_refuses_without_ready_or_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "cues.json")
            missing = os.path.join(tmp, "missing.ready")
            err = io.StringIO()
            with mock.patch.object(trial_cues, "campad_log_processes", lambda: []), \
                 mock.patch.object(sys, "stderr", err):
                rc = trial_cues.main(["--script", "A", "--out", out,
                                      "--ready-file", missing])
            self.assertEqual(rc, 3)
            self.assertIn("refused to start", err.getvalue())
            self.assertFalse(os.path.exists(out))

    def test_incremental_writes_and_partial_flag(self):
        cues = [trial_cues.cue(1, "OUT", "OUT: hand down", 1),
                trial_cues.cue(2, "OUT", "OUT: hand down", 1)]
        state = {"t": 100.0}

        def clock():
            return state["t"]

        def sleep(dt):
            state["t"] += dt
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cues.json")

            def printer(text):
                if "done:" in text:
                    with open(path, encoding="utf-8") as fh:
                        d = json.load(fh)
                    seen.append((len(d["cues"]), d["partial"]))
            data, _ = trial_cues.run_plan(cues, out_path=path, clock=clock,
                                          sleep=sleep, notify=lambda _t: False,
                                          printer=printer)
            self.assertEqual(seen, [(1, True), (2, True)])
            self.assertFalse(data["partial"])
            with open(path, encoding="utf-8") as fh:
                self.assertFalse(json.load(fh)["partial"])

    def test_ctrl_c_saves_partial_cue_file(self):
        cues = [trial_cues.cue(1, "OUT", "OUT: hand down", 1),
                trial_cues.cue(2, "OUT", "OUT: hand down", 3)]
        state = {"t": 100.0}

        def clock():
            return state["t"]

        def sleep(dt):
            state["t"] += dt
            if state["t"] > 102.5:
                raise KeyboardInterrupt
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cues.json")
            with self.assertRaises(KeyboardInterrupt):
                trial_cues.run_plan(cues, out_path=path, clock=clock, sleep=sleep,
                                    notify=lambda _t: False, printer=lambda _t: None)
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
            self.assertTrue(d["partial"])
            self.assertEqual(len(d["cues"]), 1)

    def test_cli_fake_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cues_cli.json")
            out = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "tools", "trial_cues.py"), "--script", "B",
                "--fake-clock", "--out", path], capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("fake-clock run saved", out.stdout)
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(len(data["cues"]), len(trial_cues.script_b()))
            self.assertEqual(data["script_version"], 1)

    def test_script_tasks_plan(self):
        cues = trial_cues.script_tasks()
        self.assertEqual([c["type"] for c in cues],
                         ["T1 CLICK", "T2 NO-CLICK", "T3 NATURAL", "T4 REST",
                          "T5 DOUBLE-CLICK"])
        self.assertEqual([c["duration"] for c in cues], [120, 120, 180, 45, 70])
        self.assertEqual(cues[0]["text"],
                         "Click on purpose, about 20 times, anywhere on an empty "
                         "workspace. Count your clicks.")
        self.assertEqual(cues[1]["text"],
                         "Move the pointer and scroll with two fingers. Do NOT click.")
        self.assertEqual(cues[2]["text"],
                         "Use the computer as usual with the camera pointer. Press the "
                         "mark key when something unwanted happens.")
        self.assertEqual(cues[3]["text"], "Hands off, in your lap, out of the frame.")
        self.assertEqual(cues[0]["ask"]["text"],
                         "How many clicks did you make on purpose?")
        self.assertEqual(cues[0]["ask"]["timeout"], 60.0)
        self.assertTrue(all("ask" not in c for c in cues[1:4]))
        t5 = cues[4]
        self.assertEqual(t5["text"],
                         "Double-click 10 times: two quick clicks each, about 3 s "
                         "between doubles. Count your doubles.")
        self.assertEqual(t5["ask"]["text"],
                         "How many double-clicks did you make?")
        self.assertEqual(t5["ask"]["timeout"], 60.0)
        self.assertEqual([p["duration"] for p in t5["phases"]], [10.0, 60.0])
        self.assertIn("GET READY", t5["phases"][0]["text"])
        self.assertIn("DOUBLE-CLICK", t5["phases"][1]["text"])
        self.assertEqual(sum(c["duration"] for c in cues), 535)

    def test_script_tasks_t5_fake_clock_timeline(self):
        cues = trial_cues.script_tasks()
        state = {"t": 1000.0}

        def clock():
            return state["t"]

        def sleep(dt):
            state["t"] += dt
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cues_t5.json")
            data, _ = trial_cues.run_plan(cues, out_path=path, clock=clock,
                                          sleep=sleep, notify=lambda _t: False,
                                          printer=lambda _t: None,
                                          script_version=4)
        t5 = data["cues"][4]
        self.assertEqual(t5["type"], "T5 DOUBLE-CLICK")
        self.assertAlmostEqual(t5["start"], 1000.0 + 465.0)
        self.assertEqual(len(t5["phases"]), 2)
        self.assertAlmostEqual(t5["phases"][0]["start"], 1000.0 + 465.0)
        self.assertAlmostEqual(t5["phases"][0]["end"], 1000.0 + 475.0)
        self.assertAlmostEqual(t5["phases"][1]["start"], 1000.0 + 475.0)
        self.assertAlmostEqual(t5["phases"][1]["end"], 1000.0 + 535.0)
        self.assertAlmostEqual(t5["end"], 1000.0 + 535.0)

    def _run_tasks_prompt(self, response, advance=0.0, response2="", advance2=0.0):
        state = {"t": 1000.0}

        def clock():
            return state["t"]

        def sleep(dt):
            state["t"] += dt

        def asker(question, timeout):
            self.assertEqual(timeout, 60.0)
            if question == "How many clicks did you make on purpose?":
                state["t"] += advance
                return response
            self.assertEqual(question, "How many double-clicks did you make?")
            state["t"] += advance2
            return response2
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cues_tasks.json")
            data, _ = trial_cues.run_plan(trial_cues.script_tasks(), out_path=path,
                                          clock=clock, sleep=sleep,
                                          notify=lambda _t: False,
                                          printer=lambda _t: None, script_version=4,
                                          asker=asker)
            with open(path, encoding="utf-8") as fh:
                loaded = json.load(fh)
        item = data["cues"][0]
        return data, loaded, item, path

    def test_prompt_typed_number_saved_with_timestamp(self):
        data, loaded, item, path = self._run_tasks_prompt("18", advance=2.5)
        ans = item["answer"]
        self.assertEqual(ans["n"], 18)
        self.assertEqual(ans["text"], "18")
        self.assertEqual(ans["status"], "answered")
        self.assertEqual(ans["question"], "How many clicks did you make on purpose?")
        self.assertGreater(ans["asked_at"], 1000.0)
        self.assertAlmostEqual(ans["answered_at"] - ans["asked_at"], 2.5)
        self.assertEqual(loaded["cues"][0]["answer"]["n"], 18)
        self.assertEqual(loaded["script_version"], 4)
        self.assertEqual(len(loaded["cues"]), 5)

    def test_prompt_empty_is_no_answer(self):
        _data, _loaded, item, _path = self._run_tasks_prompt("")
        ans = item["answer"]
        self.assertIsNone(ans["n"])
        self.assertEqual(ans["text"], "no answer")
        self.assertEqual(ans["status"], "empty")

    def test_prompt_timeout_is_no_answer(self):
        _data, _loaded, item, _path = self._run_tasks_prompt(None, advance=60.0)
        ans = item["answer"]
        self.assertIsNone(ans["n"])
        self.assertEqual(ans["text"], "no answer")
        self.assertEqual(ans["status"], "timeout")
        self.assertAlmostEqual(ans["answered_at"] - ans["asked_at"], 60.0)

    def test_t5_prompt_typed_number_saved_with_timestamp(self):
        data, loaded, _item, _path = self._run_tasks_prompt(
            "18", advance=2.5, response2="7", advance2=3.0)
        ans = data["cues"][4]["answer"]
        self.assertEqual(ans["question"],
                         "How many double-clicks did you make?")
        self.assertEqual(ans["n"], 7)
        self.assertEqual(ans["text"], "7")
        self.assertEqual(ans["status"], "answered")
        self.assertAlmostEqual(ans["answered_at"] - ans["asked_at"], 3.0)
        self.assertEqual(loaded["cues"][4]["answer"]["n"], 7)

    def test_t5_prompt_empty_is_no_answer(self):
        data, _loaded, _item, _path = self._run_tasks_prompt(
            "18", response2="")
        ans = data["cues"][4]["answer"]
        self.assertIsNone(ans["n"])
        self.assertEqual(ans["text"], "no answer")
        self.assertEqual(ans["status"], "empty")

    def test_t5_prompt_timeout_is_no_answer(self):
        data, _loaded, _item, _path = self._run_tasks_prompt(
            "18", response2=None, advance2=60.0)
        ans = data["cues"][4]["answer"]
        self.assertIsNone(ans["n"])
        self.assertEqual(ans["text"], "no answer")
        self.assertEqual(ans["status"], "timeout")
        self.assertAlmostEqual(ans["answered_at"] - ans["asked_at"], 60.0)

    def test_prompt_without_asker_is_no_answer(self):
        state = {"t": 1000.0}

        def clock():
            return state["t"]

        def sleep(dt):
            state["t"] += dt
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cues_tasks.json")
            data, _ = trial_cues.run_plan(trial_cues.script_tasks(), out_path=path,
                                          clock=clock, sleep=sleep,
                                          notify=lambda _t: False,
                                          printer=lambda _t: None, script_version=3)
        ans = data["cues"][0]["answer"]
        self.assertIsNone(ans["n"])
        self.assertEqual(ans["text"], "no answer")

    def test_cli_tasks_fake_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "cues_TASKS.json")
            out = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "tools", "trial_cues.py"), "--script", "TASKS",
                "--fake-clock", "--out", path], capture_output=True, text=True,
                timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("fake-clock run saved", out.stdout)
            self.assertIn("535.0 s total", out.stdout)
            self.assertIn("max total 655.0 s", out.stdout)
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(data["script_version"], 4)
            self.assertEqual(len(data["cues"]), 5)
            self.assertEqual(data["cues"][0]["answer"]["text"], "no answer")
            self.assertEqual(data["cues"][4]["answer"]["text"], "no answer")

    def test_cli_fake_clock_a2_and_b2_version_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            for script, fn in (("A2", trial_cues.script_a2),
                               ("B2", trial_cues.script_b2)):
                path = os.path.join(tmp, "cues_%s.json" % script)
                out = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "tools", "trial_cues.py"), "--script", script,
                    "--fake-clock", "--out", path], capture_output=True, text=True,
                    timeout=60)
                self.assertEqual(out.returncode, 0, out.stderr)
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                self.assertEqual(data["script_version"], 2)
                self.assertEqual(len(data["cues"]), len(fn()))


if __name__ == "__main__":
    unittest.main()
