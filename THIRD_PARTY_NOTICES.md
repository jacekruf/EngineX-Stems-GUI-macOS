# Third-party notices

## EngineX-OS Stems worker

The files in `payload/worker/` named `drive_stems.py`, `worker.py`, `run-home-worker.sh`, `engine_aac.py` and `official.py` are obtained from the official [Cd1s/EngineX-OS](https://github.com/Cd1s/EngineX-OS) project. The build workflow refreshes them from the latest published stable Apple Silicon release, verifies the published `SHA256SUMS.txt` entry for the macOS arm64 release package, and verifies Git blob IDs when it must retrieve individual same-tag source files instead.

Those upstream files remain subject to the EngineX-OS project's own licence and notices. They are not relicensed by this GUI repository. See the upstream repository for the authoritative source and licence information.

## PySide6 / Qt

The GUI is built with PySide6 / Qt for Python. The PySide6 and Qt components retain their own copyright and licence notices. The built application includes the Qt libraries required by the PySide6 deployment hooks.
