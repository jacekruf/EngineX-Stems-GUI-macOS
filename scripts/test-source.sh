#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python scripts/prepare_gui_worker.py
python -m py_compile payload/enginex_stems_qt.py payload/worker/enginex_stems_progress_worker.py scripts/fetch_upstream_worker.py scripts/finalize_app.py scripts/prepare_gui_worker.py
bash -n run-macos.sh scripts/make_icns.sh scripts/build-macos-app.sh
python - <<'PY'
from pathlib import Path
import ast
root = Path('.')
gui = (root / 'payload/enginex_stems_qt.py').read_text(encoding='utf-8')
required = (
    'IS_APPLE_SILICON', 'MLX (Apple Silicon)', 'terminate_macos_process_tree',
    'ProgressDialog', 'Show detailed progress', 'ENGINEX_GUI_ACTIVITY ',
    'self.process.start("/bin/bash"', 'getattr(sys, "_MEIPASS"', '--self-test',
)
missing = [item for item in required if item not in gui]
for forbidden in ('Windows', 'Linux', 'PowerShell', 'setsid', 'taskkill', 'Qt/KDE', 'QIcon.fromTheme'):
    if forbidden in gui:
        raise SystemExit(f'macOS GUI still contains cross-platform UI code or wording: {forbidden}')
if r'\s+\(-HighQuality on [^)]+\)' not in gui:
    raise SystemExit('macOS GUI no longer filters platform-specific upstream worker hints.')
if missing:
    raise SystemExit('GUI source is missing macOS support markers: ' + ', '.join(missing))
for name in ('drive_stems.py', 'worker.py', 'run-home-worker.sh', 'run-home-worker-gui.sh', 'enginex_stems_progress_worker.py', 'engine_aac.py', 'official.py'):
    if not (root / 'payload/worker' / name).is_file():
        raise SystemExit(f'Missing bundled upstream worker file: {name}')
# Make sure the three Python entry files parse, without needing a Qt runtime on Linux.
for name in ('payload/enginex_stems_qt.py', 'payload/worker/enginex_stems_progress_worker.py', 'scripts/fetch_upstream_worker.py', 'scripts/finalize_app.py', 'scripts/prepare_gui_worker.py'):
    ast.parse((root / name).read_text(encoding='utf-8'), filename=name)
print('Source checks passed: macOS/Apple Silicon hooks, worker payload, Python syntax and shell syntax.')
PY
python -m unittest discover -s tests -v
