#!/usr/bin/env python3
"""GUI telemetry shim for the official EngineX drive Stems worker.

This module imports the adjacent, unmodified drive_stems.py and adds structured
progress events around its public operations. It does not replace or reimplement
the EngineX separation or encoding implementation.
"""
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

PREFIX = "ENGINEX_GUI_ACTIVITY "
_STATE = {
    "song_meta": {},
    "resolved_paths": {},
    "total": 0,
    "index": 0,
    "active": None,
}


def emit(event: str, stage: str, message: str, **extra) -> None:
    payload = {
        "event": event,
        "stage": stage,
        "message": message,
        "time": time.strftime("%H:%M:%S"),
    }
    payload.update(extra)
    try:
        print(PREFIX + json.dumps(payload, ensure_ascii=False, separators=(",", ":")), flush=True)
    except Exception:
        # Diagnostics must never interrupt a real render.
        pass


def _normal(path: str) -> str:
    return os.path.normcase(os.path.abspath(os.path.normpath(path)))


def device_description(worker) -> tuple[str, str]:
    """Describe the selected inference backend, including Apple's MLX device."""
    device = str(getattr(worker.load_demucs, "device", "unknown") or "unknown")
    model = str(getattr(worker.load_demucs, "model", "htdemucs") or "htdemucs")
    if device.startswith("cuda"):
        try:
            import torch
            gpu = torch.cuda.get_device_name(0)
            label = f"NVIDIA GPU ({gpu}, {device})"
        except Exception:
            label = f"NVIDIA CUDA ({device})"
    elif device == "cpu":
        label = "CPU (PyTorch did not select a supported GPU)"
    elif device == "mps":
        label = "Apple Metal GPU"
    elif device == "mlx" or device.startswith("mlx:"):
        label = "Apple MLX GPU"
    else:
        label = device
    return model, label


def install_telemetry(drive_stems) -> None:
    """Wrap selected drive_stems operations with best-effort progress events."""
    required = ("songs_of", "on_drive", "wanted", "run", "Maker", "place")
    missing = [name for name in required if not hasattr(drive_stems, name)]
    maker = getattr(drive_stems, "Maker", None)
    if maker is not None:
        missing.extend(
            f"Maker.{name}"
            for name in ("__init__", "make")
            if not hasattr(maker, name)
        )
    if missing:
        raise AttributeError(
            "upstream EngineX worker hooks changed; missing: " + ", ".join(missing)
        )

    original_songs_of = drive_stems.songs_of

    def songs_of_with_metadata(lib):
        emit("stage", "library", "Reading the Engine DJ database and collecting track information.")
        songs, uuid = original_songs_of(lib)
        for song in songs:
            if song.path:
                _STATE["song_meta"][str(song.path)] = {
                    "title": str(song.title),
                    "duration": float(getattr(song, "seconds", 0) or 0),
                }
        emit("stage", "library", f"Read {len(songs):,} library tracks.", library_tracks=len(songs))
        return songs, uuid

    drive_stems.songs_of = songs_of_with_metadata

    original_on_drive = drive_stems.on_drive

    def on_drive_with_metadata(lib, path):
        resolved = original_on_drive(lib, path)
        meta = _STATE["song_meta"].get(str(path))
        if resolved and meta:
            _STATE["resolved_paths"][_normal(resolved)] = meta
        return resolved

    drive_stems.on_drive = on_drive_with_metadata

    original_wanted = drive_stems.wanted

    def wanted_with_count(*args, **kwargs):
        emit("stage", "planning", "Checking existing Stems and selecting tracks for this job.")
        result = original_wanted(*args, **kwargs)
        try:
            _STATE["total"] = len(result[0]) + len(result[1])
            emit(
                "stage", "planning",
                f"Processing plan ready: {_STATE['total']:,} track(s) need Stems.",
                total=_STATE["total"],
            )
        except Exception:
            pass
        return result

    drive_stems.wanted = wanted_with_count

    original_run = drive_stems.run

    def run_with_activity(*args, **kwargs):
        emit("stage", "library", "Scanning the selected Engine DJ library and preparing the Stems job.")
        return original_run(*args, **kwargs)

    drive_stems.run = run_with_activity

    original_init = drive_stems.Maker.__init__

    def maker_init_with_activity(self, high):
        model = "htdemucs_ft" if high else "htdemucs"
        emit(
            "model_start", "model",
            f"Loading {model} model and preparing the selected processing device. The first load can take a while.",
            model=model,
        )
        started = time.monotonic()
        try:
            original_init(self, high)
        except BaseException as exc:
            detail = str(exc).splitlines()[0] if str(exc).splitlines() else type(exc).__name__
            emit("error", "model", f"Could not prepare the {model} model: {detail}", model=model)
            raise
        actual_model, device = device_description(self.worker)
        elapsed = time.monotonic() - started
        _STATE["device"] = device
        _STATE["model"] = actual_model
        if device.startswith("CPU"):
            message = (
                f"Model ready: {actual_model} on {device}. High CPU use is expected during neural inference; "
                "the CPU is actively separating the audio, not stuck."
            )
        else:
            message = f"Model ready: {actual_model} on {device}. CPU is also used for audio decoding and file output."
        emit("model_ready", "model", message, model=actual_model, device=device, elapsed_seconds=round(elapsed, 1))

    drive_stems.Maker.__init__ = maker_init_with_activity

    original_make = drive_stems.Maker.make

    def maker_make_with_activity(self, path, out, tell=lambda seconds: None, limit=None):
        _STATE["index"] += 1
        index = _STATE["index"]
        meta = _STATE["resolved_paths"].get(_normal(path), {})
        title = meta.get("title") or Path(path).name
        duration = float(meta.get("duration") or 0)
        _STATE["active"] = {"index": index, "title": title, "duration": duration}
        emit(
            "track_start", "decode",
            f"Track {index} of {_STATE['total'] or '?'}: opening and decoding {title}.",
            index=index, total=_STATE["total"], title=title, duration_seconds=duration,
            model=_STATE.get("model", getattr(self, "model", "HTDemucs")),
            device=_STATE.get("device", "device reported by EngineX"),
        )
        last_report_wall = 0.0
        last_report_audio = 0.0

        def progress(processed_seconds):
            nonlocal last_report_wall, last_report_audio
            now = time.monotonic()
            processed_seconds = float(processed_seconds or 0)
            # Report every few seconds of wall time or processed audio, whichever comes first.
            if now - last_report_wall >= 2.5 or processed_seconds - last_report_audio >= 5.0:
                percent = None
                if duration > 0:
                    percent = max(0, min(99, int(processed_seconds * 100 / duration)))
                message = f"HTDemucs separation running: {processed_seconds:.0f} seconds of audio processed"
                if duration > 0:
                    message += f" of approximately {duration:.0f} seconds ({percent}%)."
                else:
                    message += "."
                emit(
                    "track_progress", "separation", message,
                    index=index, total=_STATE["total"], title=title,
                    processed_seconds=round(processed_seconds, 1),
                    duration_seconds=duration, percent=percent,
                )
                last_report_wall = now
                last_report_audio = processed_seconds
            if tell:
                tell(processed_seconds)

        try:
            result = original_make(self, path, out, progress, limit)
        except BaseException as exc:
            detail = str(exc).splitlines()[0] if str(exc).splitlines() else type(exc).__name__
            emit(
                "track_error", "error",
                f"Track processing failed for {title}: {detail}",
                index=index, total=_STATE["total"], title=title,
            )
            raise
        emit(
            "track_rendered", "finalising",
            f"Audio separation and stem encoding finished for {title}; finalising the output file.",
            index=index, total=_STATE["total"], title=title,
        )
        return result

    drive_stems.Maker.make = maker_make_with_activity

    original_place = drive_stems.place

    def place_with_activity(lib, name, part, line, made="made.tsv"):
        active = _STATE.get("active") or {}
        title = active.get("title") or name
        emit(
            "saving", "saving",
            f"Writing {name} into Engine Library/.enginex/stems and updating the Stems index.",
            index=active.get("index"), total=_STATE["total"], title=title,
        )
        result = original_place(lib, name, part, line, made)
        emit(
            "track_finished", "complete",
            f"Finished and saved: {title}.",
            index=active.get("index"), total=_STATE["total"], title=title,
        )
        _STATE["active"] = None
        return result

    drive_stems.place = place_with_activity


def main() -> int:
    try:
        import drive_stems
    except Exception as exc:
        print(f"Could not import the EngineX drive worker: {exc}", file=sys.stderr, flush=True)
        return 1
    # Telemetry is optional. If an upstream release changes its hooks, the stock
    # worker still runs and the main GUI continues to show ordinary worker output.
    try:
        install_telemetry(drive_stems)
    except Exception as exc:
        detail = str(exc).splitlines()[0] if str(exc).splitlines() else type(exc).__name__
        print(
            "EngineX GUI: detailed progress telemetry is unavailable "
            f"({detail}). Continuing with normal EngineX Stems processing.",
            file=sys.stderr,
            flush=True,
        )
    else:
        emit("stage", "startup", "Detailed activity reporting is enabled.")
    return int(drive_stems.main())


if __name__ == "__main__":
    raise SystemExit(main())
