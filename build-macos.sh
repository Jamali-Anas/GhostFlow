#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python portable.py --self-test
.venv/bin/python build.py
echo "GhostFlow.app: dist/GhostFlow.app"
