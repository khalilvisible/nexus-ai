#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/services/api/.venv-build"

if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
fi

"$VENV/bin/python" -m pip install --upgrade pip
"$VENV/bin/python" -m pip install \
  -e "$ROOT/services/api[dev]" \
  "pyinstaller>=6.10" \
  "pyinstaller-hooks-contrib>=2024.8"

if [ ! -f "$ROOT/apps/desktop/build/icon.ico" ]; then
  "$VENV/bin/python" "$ROOT/scripts/make-icon.py"
fi

cd "$ROOT/services/api"
"$VENV/bin/python" -m PyInstaller --noconfirm --clean nexus-api.spec
