"""Tests for the read-only Hyprland event logger (fake Unix socket, no compositor)."""
import ast
import os
import socket
import tempfile
import threading
import time
import unittest

import hypr_events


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
                lines = [ln.rstrip("\n") for ln in fh if ln.strip()]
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

    def test_source_is_read_only(self):
        src_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hypr_events.py")
        with open(src_path, encoding="utf-8") as fh:
            src = fh.read()
        tree = ast.parse(src)
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        for bad in ("send", "sendall", "sendto", "sendmsg"):
            self.assertNotIn(bad, attrs)
        for bad in ("dispatch", "subprocess", "xdotool", "ydotool"):
            self.assertNotIn(bad, names)
            self.assertNotIn(bad, attrs)


if __name__ == "__main__":
    unittest.main()
