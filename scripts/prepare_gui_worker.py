#!/usr/bin/env python3
"""Generate a GUI-only copy of the upstream launcher with a telemetry entry point.

The official run-home-worker.sh is never modified. Only the single command that
starts drive_stems.py is redirected to the telemetry shim.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKER_DIR = ROOT / "payload" / "worker"
SOURCE = WORKER_DIR / "run-home-worker.sh"
OUTPUT = WORKER_DIR / "run-home-worker-gui.sh"
NEEDLE = 'set -- "$py" "$here/drive_stems.py" --drive "$drive"'
REPLACEMENT = 'set -- "$py" "$here/${ENGINEX_GUI_DRIVE_SCRIPT_NAME:-drive_stems.py}" --drive "$drive"'


def prepare_wrapper(source_path: Path, output_path: Path) -> None:
    source = source_path.read_text(encoding="utf-8")
    count = source.count(NEEDLE)
    if count != 1:
        raise RuntimeError(
            "Could not safely prepare the GUI worker launcher: expected exactly "
            f"one drive_stems.py launch line, found {count}. The upstream launcher "
            "may have changed; leave it untouched and review this helper."
        )
    output_path.write_text(source.replace(NEEDLE, REPLACEMENT), encoding="utf-8")
    output_path.chmod(0o755)


def main() -> int:
    if not SOURCE.is_file():
        raise SystemExit(f"Missing official worker launcher: {SOURCE}")
    prepare_wrapper(SOURCE, OUTPUT)
    print(f"Prepared GUI telemetry launcher: {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
