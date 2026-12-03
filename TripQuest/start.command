#!/bin/bash
set -e
cd "$(dirname "$0")"
if [ ! -x backend/.venv/bin/python ]; then
  if command -v python3.14 >/dev/null 2>&1; then
    python3.14 -m venv backend/.venv
  else
    python3 -m venv backend/.venv
  fi
  backend/.venv/bin/python -m pip install -r backend/requirements.txt
fi
if [ ! -d frontend/node_modules ]; then
  (cd frontend && npm ci)
fi
exec backend/.venv/bin/python run.py
