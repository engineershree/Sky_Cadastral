#!/usr/bin/env bash
set -euo pipefail

# Locate Python interpreter
PY_BIN="${CADASTRAL_PYTHON_BIN:-}"
if [ -z "$PY_BIN" ]; then
  if command -v python3 >/dev/null 2>&1; then
    PY_BIN="python3"
  elif command -v python >/dev/null 2>&1; then
    PY_BIN="python"
  else
    echo "ERROR: Neither python3 nor python is available in PATH." >&2
    exit 1
  fi
fi

echo "Using Python interpreter: $($PY_BIN -c 'import sys; print(sys.executable)')"

# Prefer a project-local .venv so dependencies persist in Render's uploaded build artifact
if "$PY_BIN" -m venv .venv 2>/dev/null; then
  ACTIVE_PY=".venv/bin/python"
  "$ACTIVE_PY" -m pip install --no-cache-dir --upgrade pip
  "$ACTIVE_PY" -m pip install --no-cache-dir -r requirements.txt
elif "$PY_BIN" -m pip install --no-cache-dir --break-system-packages -r requirements.txt 2>/dev/null; then
  ACTIVE_PY="$PY_BIN"
else
  ACTIVE_PY="$PY_BIN"
  "$ACTIVE_PY" -m pip install --no-cache-dir --user -r requirements.txt
fi

# Build-time verification using the exact active Python interpreter and persist its path for Node.js
"$ACTIVE_PY" -c "import sys, fitz, pymupdf, pathlib; pathlib.Path('.cadastral_python_path').write_text(sys.executable); print('PyMuPDF ready:', fitz.__version__, 'at', sys.executable)"
