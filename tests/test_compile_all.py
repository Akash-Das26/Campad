"""Guard: every tracked .py file must compile and import in a subprocess."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHECK = r"""
import importlib, os, py_compile, sys, tempfile
path = sys.argv[1]
root = sys.argv[2]
fd, cfile = tempfile.mkstemp(suffix=".pyc")
os.close(fd)
try:
    py_compile.compile(path, cfile=cfile, doraise=True)
finally:
    os.unlink(cfile)
sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
sys.path.insert(0, os.path.join(root, "tools"))
sys.path.insert(0, root)
name = os.path.splitext(os.path.basename(path))[0]
if name == "__init__":
    name = os.path.basename(os.path.dirname(os.path.abspath(path)))
importlib.import_module(name)
"""


class TestCompileAll(unittest.TestCase):
    def test_every_tracked_py_compiles_and_imports(self):
        out = subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT,
                             capture_output=True, text=True, check=True)
        files = [line.strip() for line in out.stdout.splitlines() if line.strip()]
        self.assertTrue(files, "no tracked .py files found")
        for rel in files:
            path = os.path.join(ROOT, rel)
            with self.subTest(file=rel):
                try:
                    res = subprocess.run(
                        [sys.executable, "-c", CHECK, path, ROOT],
                        cwd=ROOT, capture_output=True, text=True, timeout=30)
                except subprocess.TimeoutExpired as exc:
                    self.fail(f"{rel}: timeout after {exc.timeout}s")
                self.assertEqual(
                    res.returncode, 0,
                    f"{rel}: rc={res.returncode}\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}")


if __name__ == "__main__":
    unittest.main()
