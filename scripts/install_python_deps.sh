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

# Install Python dependencies without silently ignoring failures
if "$PY_BIN" -m pip install --no-cache-dir --break-system-packages -r requirements.txt 2>/dev/null; then
  ACTIVE_PY="$PY_BIN"
elif "$PY_BIN" -m pip install --no-cache-dir --user -r requirements.txt 2>/dev/null; then
  ACTIVE_PY="$PY_BIN"
else
  echo "System/user pip failed; creating local .venv..."
  "$PY_BIN" -m venv .venv
  ACTIVE_PY=".venv/bin/python"
  "$ACTIVE_PY" -m pip install --no-cache-dir -r requirements.txt
fi

# Build-time verification using the exact active Python interpreter and persist its path for Node.js
"$ACTIVE_PY" -c "import sys, fitz, pymupdf, pathlib; pathlib.Path('.cadastral_python_path').write_text(sys.executable); print('PyMuPDF ready:', fitz.__version__, 'at', sys.executable)"
