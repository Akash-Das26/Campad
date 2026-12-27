"""Tests package: put the repo root and tools/ on sys.path."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _path in (os.path.join(ROOT, "tools"), ROOT):
    if _path not in sys.path:
        sys.path.insert(0, _path)
