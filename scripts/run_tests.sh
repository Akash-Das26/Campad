#!/bin/sh
# Run the full offline test suite and the compile guard from the repo root.
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-$ROOT/.venv/bin/python}"
if [ ! -x "$PY" ]; then
    PY=python3
fi
"$PY" -W error::ResourceWarning -m unittest discover -s tests -t .
git ls-files --cached '*.py' | xargs "$PY" -m py_compile
echo "COMPILE_OK"
