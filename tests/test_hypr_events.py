"""Tests for the read-only Hyprland event logger (fake Unix socket, no compositor)."""
import ast
import os
import socket
import tempfile
import threading
import time
import unittest

import hypr_events
import analyse_live


def _fake_hyprctl(tmp, ws_id=3, rc=0, output=None):
    path = os.path.join(tmp, "fake_hyprctl.py")
    argv_log = os.path.join(tmp, "hyprctl_argv.txt")
    if output is None:
        output = '{"id": %d, "name": "%d"}\n' % (ws_id, ws_id)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("#!/usr/bin/env python3\nimport sys\n"
                 "open(%r, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
                 "sys.stdout.write(%r)\nsys.exit(%d)\n" % (argv_log, output, rc))
    os.chmod(path, 0o755)
    return path, argv_log


class TestHyprEvents(unittest.TestCase):
    def test_socket_path_uses_env_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = os.path.join(tmp, "hypr", "abc123")
            os.makedirs(d)
            sock = os.path.join(d, ".socket2.sock")
            open(sock, "w").close()
            self.assertEqual(hypr_events.socket_path(sig="abc123", xdg=tmp), sock)
            self.assertEqual(hypr_events.os.path.basename(hypr_events.socket_path(sig="other", xdg=tmp)),
                             ".socket2.sock")

    def test_log_path_name(self):
        p = hypr_events.log_path_for(1797419109.8, rec_dir="/tmp/x")
        self.assertEqual(p, "/tmp/x/hypr_1797419109.log")

    def test_reads_fake_socket_and_never_sends(self):
        with tempfile.TemporaryDirectory() as tmp:
            spath = os.path.join(tmp, "fake.sock")
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(spath)
            srv.listen(1)
            got = []
            errors = []

            def serve():
                try:
                    conn, _ = srv.accept()
                    conn.settimeout(0.3)
                    try:
                        got.append(conn.recv(1024))
                    except socket.timeout:
                        got.append(b"<timeout: no client data>")
                    conn.sendall(b"workspace>>2\n")
                    time.sleep(0.05)
                    conn.sendall(b"changefloatingmode>>1,1\n")
                    time.sleep(0.05)
                    conn.close()
                except Exception as exc:                       # noqa: BLE001
                    errors.append(repr(exc))
                finally:
                    srv.close()

            th = threading.Thread(target=serve, daemon=True)
            th.start()
            out = os.path.join(tmp, "hypr.log")
            log = hypr_events.HyprEventLogger(path=spath, out=out)
            t0 = time.time()
            n = log.run(max_seconds=3.0)
            t1 = time.time()
            th.join(timeout=2.0)
            self.assertEqual(errors, [])
            self.assertEqual(got, [b"<timeout: no client data>"])
            self.assertEqual(n, 2)
            with open(out, encoding="utf-8") as fh:
                lines = [ln.rstrip("\n") for ln in fh
                         if ln.strip() and not ln.startswith("#")]
            self.assertEqual(len(lines), 2)
            self.assertTrue(lines[0].endswith(" workspace>>2"), lines)
            self.assertTrue(lines[1].endswith(" changefloatingmode>>1,1"), lines)
            for ln in lines:
                ts, _ = ln.split(" ", 1)
                self.assertGreaterEqual(float(ts), t0 - 0.1)
                self.assertLessEqual(float(ts), t1 + 0.1)

    def test_stop_after_duration_without_eof(self):
        with tempfile.TemporaryDirectory() as tmp:
            spath = os.path.join(tmp, "fake.sock")
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(spath)
            srv.listen(1)
            keep = []

            def serve():
                conn, _ = srv.accept()
                keep.append(conn)
                conn.sendall(b"activewindow>>a,b\n")
                time.sleep(2.0)
                conn.close()

            th = threading.Thread(target=serve, daemon=True)
            th.start()
            out = os.path.join(tmp, "hypr.log")
            log = hypr_events.HyprEventLogger(path=spath, out=out)
            t0 = time.monotonic()
            n = log.run(max_seconds=0.5)
            dt = time.monotonic() - t0
            self.assertEqual(n, 1)
            self.assertLess(dt, 1.6)
            for c in keep:
                c.close()
            srv.close()
            th.join(timeout=2.0)

    def test_redact_line(self):
        self.assertEqual(
            hypr_events.redact_line("activewindow>>kitty,Secret title, with comma"),
            "activewindow>>kitty,<redacted>")
        self.assertEqual(hypr_events.redact_line("activewindow>>kitty,title"),
                         "activewindow>>kitty,<redacted>")
        self.assertEqual(hypr_events.redact_line("activewindowv2>>62aaaedce4c0"),
                         "activewindowv2>>62aaaedce4c0")
        self.assertEqual(hypr_events.redact_line("workspace>>7"), "workspace>>7")
        self.assertEqual(hypr_events.redact_line("workspacev2>>7,7"), "workspacev2>>7,7")

    def _run_socket_lines(self, redact_titles, lines):
        with tempfile.TemporaryDirectory() as tmp:
            spath = os.path.join(tmp, "fake.sock")
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(spath)
            srv.listen(1)

            def serve():
                conn, _ = srv.accept()
                conn.sendall(("\n".join(lines) + "\n").encode())
                time.sleep(0.05)
                conn.close()
                srv.close()

            th = threading.Thread(target=serve, daemon=True)
            th.start()
            out = os.path.join(tmp, "hypr.log")
            log = hypr_events.HyprEventLogger(path=spath, out=out,
                                              redact_titles=redact_titles)
            n = log.run(max_seconds=2.0)
            th.join(timeout=2.0)
            self.assertEqual(n, len(lines))
            with open(out, encoding="utf-8") as fh:
                got = [ln.rstrip("\n").split(" ", 1)[1] for ln in fh
                       if ln.strip() and not ln.startswith("#")]
            return got

    def test_titles_are_redacted_by_default_and_keep_titles_opts_out(self):
        lines = ["activewindow>>kitty,Secret title, more",
                 "activewindowv2>>62aaaedce4c0",
                 "workspace>>7",
                 "workspacev2>>7,7"]
        got = self._run_socket_lines(True, lines)
        self.assertEqual(got, ["activewindow>>kitty,<redacted>",
                               "activewindowv2>>62aaaedce4c0",
                               "workspace>>7",
                               "workspacev2>>7,7"])
        kept = self._run_socket_lines(False, lines)
        self.assertEqual(kept[0], "activewindow>>kitty,Secret title, more")
        self.assertEqual(kept[1:], got[1:])

    def test_cli_keep_titles_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            spath = os.path.join(tmp, "fake.sock")
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(spath)
            srv.listen(1)

            def serve():
                conn, _ = srv.accept()
                conn.sendall(b"activewindow>>kitty,Keep This Title\n")
                time.sleep(0.05)
                conn.close()
                srv.close()

            th = threading.Thread(target=serve, daemon=True)
            th.start()
            out = os.path.join(tmp, "hypr.log")
            fake, _argv = _fake_hyprctl(tmp)
            rc = hypr_events.main(["--socket", spath, "--out", out,
                                   "--duration", "1", "--keep-titles",
                                   "--hyprctl", fake])
            th.join(timeout=2.0)
            self.assertEqual(rc, 0)
            with open(out, encoding="utf-8") as fh:
                lines = [ln.strip() for ln in fh if ln.strip()]
            with open(out, encoding="utf-8") as fh:
                first = fh.readline().strip()
            self.assertEqual(first, "# start_workspace 3")
            payload = next(ln for ln in lines if not ln.startswith("#"))
            self.assertTrue(payload.endswith(" activewindow>>kitty,Keep This Title"), payload)

    def test_start_workspace_and_from_to_with_fake_hyprctl(self):
        with tempfile.TemporaryDirectory() as tmp:
            spath = os.path.join(tmp, "fake.sock")
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(spath)
            srv.listen(1)

            def serve():
                conn, _ = srv.accept()
                conn.sendall(b"workspacev2>>2,2\n")
                time.sleep(0.05)
                conn.sendall(b"workspacev2>>4,4\n")
                time.sleep(0.05)
                conn.close()
                srv.close()

            th = threading.Thread(target=serve, daemon=True)
            th.start()
            fake, argv_log = _fake_hyprctl(tmp, ws_id=3)
            out = os.path.join(tmp, "hypr.log")
            log = hypr_events.HyprEventLogger(path=spath, out=out, hyprctl=fake)
            n = log.run(max_seconds=2.0)
            th.join(timeout=2.0)
            self.assertEqual(n, 2)
            self.assertEqual(log.start_workspace, 3)
            self.assertEqual(log.workspace_id, 4)
            self.assertEqual(log.previous_workspace_id, 2)
            with open(argv_log, encoding="utf-8") as fh:
                self.assertEqual(fh.read().splitlines(), ["activeworkspace -j"])
            with open(out, encoding="utf-8") as fh:
                first = fh.readline().strip()
            self.assertEqual(first, "# start_workspace 3")
            ev = analyse_live.load_hypr_events(out)
            self.assertEqual(analyse_live.hypr_start_workspace(out), 3)
            tr = analyse_live.workspace_transitions(ev, 3)
            self.assertEqual([(x["frm"], x["to"]) for x in tr], [(3, 2), (2, 4)])
            self.assertEqual(hypr_events.active_workspace(fake), 3)

    def test_source_is_read_only(self):
        src_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "tools", "hypr_events.py")
        with open(src_path, encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src)
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        for bad in ("send", "sendall", "sendto", "sendmsg"):
            self.assertNotIn(bad, attrs)
        for bad in ("dispatch", "xdotool", "ydotool"):
            self.assertNotIn(bad, names)
            self.assertNotIn(bad, attrs)
        self.assertNotIn("setcursor", src)
        self.assertNotIn("keyword", src)
        self.assertIn("activeworkspace", src)
        self.assertEqual(src.count("subprocess.run"), 1)


if __name__ == "__main__":
    unittest.main()
