#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "This source launcher is for macOS only." >&2
  exit 1
fi
if [[ "$(uname -m)" != "arm64" ]]; then
  echo "This first macOS project version supports native Apple Silicon (arm64) only." >&2
  exit 1
fi

for path in /opt/homebrew/bin /usr/local/bin /opt/local/bin; do
  case ":$PATH:" in *":$path:"*) ;; *) PATH="$path:$PATH" ;; esac
done
export PATH
PYTHON="$(command -v python3 || true)"
if [[ -z "$PYTHON" ]] || ! "$PYTHON" -c 'import sys; raise SystemExit(sys.version_info < (3, 11))'; then
  echo "Python 3.11 or newer is required for the EngineX worker." >&2
  echo "Install it from https://www.python.org/downloads/macos/ or with Homebrew (brew install python@3.13)." >&2
  exit 1
fi

"$PYTHON" "$ROOT/scripts/prepare_gui_worker.py"

SUPPORT="$HOME/Library/Application Support/EngineX Stems GUI"
VENV="$SUPPORT/venv"
mkdir -p "$SUPPORT"
if [[ ! -x "$VENV/bin/python" ]] || ! "$VENV/bin/python" -c 'import PySide6.QtWidgets' >/dev/null 2>&1; then
  "$PYTHON" -m venv "$VENV"
  "$VENV/bin/python" -m pip install --upgrade pip
  "$VENV/bin/python" -m pip install 'PySide6>=6.8,<7'
fi
exec "$VENV/bin/python" "$ROOT/payload/enginex_stems_qt.py" "$@"
