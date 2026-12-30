# EngineX Stems GUI for macOS — Apple Silicon

<p align="center"><img src="payload/worker/icons/enginex-stems.svg" width="150" alt="EngineX Stems logo"></p>

An independent, unofficial Qt desktop GUI for managing Engine DJ Stems on Apple Silicon Macs. This project reuses the EngineX Stems interface and calls the official EngineX-OS local-drive worker; it does not replace or reimplement the upstream audio-processing code.

> **Community preview:** This is an independently developed, unofficial community project. It is not an official EngineX product and is not affiliated with, endorsed by, or maintained by Cd1s or the EngineX-OS project. Initial application launch has now been confirmed on an M1 Mac. Reports and broader testing from Apple Silicon users are especially welcome. Please open issues in this repository for problems with this GUI or its macOS packaging; issues with the upstream worker itself belong in [Cd1s/EngineX-OS](https://github.com/Cd1s/EngineX-OS).

> **⬇ [Download EngineX Stems for macOS — latest release (v0.2.0)](https://github.com/jacekruf/EngineX-Stems-GUI-macOS/releases/latest)**
>
> Apple Silicon Macs (M1 and newer) · DMG installer · Free and open source.


## Current scope

- **Supported architecture:** Apple Silicon / arm64 (M1 and newer).
- **Minimum macOS:** 13.0 (Ventura) as the initial build target.
- **Intel Macs:** not included in this first version.
- **Workflow:** local mounted Engine DJ drives under `/Volumes`; network/deck daemon mode is not exposed by this GUI.

The UI provides Stems generation, playlist analysis, copying existing Stems between libraries, processing partitions, quality selection, cancellation, worker messages and progress reporting. The **Show detailed progress** window reports the current processing stage, selected model/device (including Apple MLX and Metal), track name, per-track progress, elapsed time and a live activity log. A separate GUI telemetry shim observes the official worker's public operations; it does not alter the upstream audio separation or encoding code. The MLX processing option is shown on native Apple Silicon. `Auto` lets the upstream launcher select MLX where available and fall back to PyTorch as supported by the worker.

## Screenshot

The main application window brings the Stems job settings, library selection, processing options, messages, and rendering progress together in a native macOS interface.

![EngineX Stems for macOS — main application window](screenshots/01-main-window.png)

## Download and install

**Latest stable community release: [v0.2.0](https://github.com/jacekruf/EngineX-Stems-GUI-macOS/releases/latest)**

1. Open the [latest macOS release page](https://github.com/jacekruf/EngineX-Stems-GUI-macOS/releases/latest).
2. Under **Assets**, download `EngineX-Stems-macOS-Apple-Silicon.dmg` and `EngineX-Stems-macOS-Apple-Silicon.dmg.sha256`.
3. Keep both files in the same folder and verify the download in Terminal:
   ```bash
   shasum -a 256 -c EngineX-Stems-macOS-Apple-Silicon.dmg.sha256
   ```
   The result should say `OK`.
4. Open the DMG and drag **EngineX Stems.app** to **Applications**.
5. Try opening the application. Because this community build is not notarised by Apple, macOS may block it on first launch. Follow the [Gatekeeper instructions below](#signing-and-notarisation) only if you trust the download.

The release page always points to the newest published version. For temporary development builds rather than the recommended public release, open the repository's **Actions** tab, select **Build macOS Apple Silicon**, and download the `EngineX-Stems-macOS-Apple-Silicon` artifact from a successful run. Actions artifacts expire after their retention period; use the Releases page for normal downloads.

Pushing a version tag such as `v0.3.0` automatically builds the macOS app and publishes the DMG and its SHA-256 checksum as a GitHub Release.

### Signing and notarisation

The application bundle receives an **ad-hoc code signature** after its metadata is updated. This verifies the bundle's internal signature consistency, but it is not an Apple Developer ID signature and the application is not notarised.

Gatekeeper may therefore block the downloaded application. On macOS 15 Sequoia and later, Control-click → Open is no longer the supported override method.

First attempt to open the application, dismiss the warning, then go to **System Settings → Privacy & Security → Security → Open Anyway**. Confirm the follow-up warning and authenticate if requested. Apple makes this option available for about an hour after the initial attempt.

Do not disable Gatekeeper globally. See [Apple's instructions for safely opening apps](https://support.apple.com/en-gb/102445).

Developer ID signing and notarisation can be added when the project has the required Apple Developer credentials.

## Requirements

- Apple Silicon Mac running macOS 13 or newer.
- Python 3.11 or newer available as `python3` for the upstream worker's environment setup. The GUI itself is packaged with its Qt/Python runtime in the `.app` bundle.
- Internet access on first processing run for worker dependencies and the selected model weights.
- A mounted Engine DJ library drive. Mount removable drives in Finder before choosing them in the GUI.

If Python is not installed, install a current Python 3 from [python.org](https://www.python.org/downloads/macos/) or install it using Homebrew (`brew install python@3.13`). Finder-launched apps may not inherit Homebrew's shell path; the GUI adds common Apple Silicon Homebrew locations before starting the worker.

macOS may ask for permission to access removable volumes. Grant access to the EngineX Stems application when prompted.

## Processing engines

| Selection | Behaviour |
|---|---|
| Auto | Lets the upstream macOS worker prefer MLX on Apple Silicon and use its supported fallback when MLX cannot be prepared. |
| MLX (Apple Silicon) | Explicitly requests the MLX implementation. |
| PyTorch | Uses the PyTorch implementation, including Apple MPS where supported by the installed PyTorch build; otherwise CPU. |

The first run can take longer because the upstream worker prepares its isolated environment and downloads model files. High quality uses a larger model and needs additional storage and memory. MLX availability and performance depend on the macOS version and compatible package versions; please include relevant logs when reporting problems.

## Run from source (community testers / developers)

1. Clone or download this repository.
2. Confirm you are on a native Apple Silicon Mac and have Python 3.11+ installed.
3. Open Terminal in the project folder and run:

   ```bash
   chmod +x run-macos.sh
   ./run-macos.sh
   ```

The source launcher creates a separate PySide6 environment under `~/Library/Application Support/EngineX Stems GUI/venv`; it does not install PySide6 into the system Python. The worker maintains its own environment under `~/.enginex-stems/`.

To refresh the bundled worker snapshot manually:

```bash
python3 scripts/fetch_upstream_worker.py --output payload/worker
```

This downloads the latest stable official macOS arm64 release package, verifies its exact SHA-256 entry from that release's `SHA256SUMS.txt`, and copies the worker files. If the release ZIP does not contain the worker source files, it retrieves the same release tag's source through GitHub's Contents API and verifies each Git blob ID.

## Build locally on an Apple Silicon Mac

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-build.txt
python scripts/fetch_upstream_worker.py --output payload/worker
scripts/build-macos-app.sh
```

The build creates `dist/EngineX Stems.app` and `dist/EngineX-Stems-macOS-Apple-Silicon.dmg`. The same build runs automatically on GitHub's macOS arm64 runner.

## Testing status and community feedback

**EngineX-OS v5.4.0.6 successfully tested on a physical Apple Silicon Mac.** A clean installation from the DMG built from the merged main branch was completed successfully. Testing confirmed application launch, playlist analysis, and real Stems rendering.

Validation covered:
- Standard and High quality.
- Auto, MLX (Apple Silicon), and PyTorch processing engines.
- Playlist selection and processing partitions.
- Detailed progress window and activity logging.
- Successful Stems rendering.

The merged main branch also passed the native Apple Silicon GitHub Actions build, including source checks, application packaging, signature verification, and the Qt startup smoke test.

Further testing across different Apple Silicon models and macOS versions is welcome.

When reporting a problem, please include:

- Mac model/chip (for example, M1, M2 Pro, M3 Max).
- macOS version.
- EngineX Stems app version or GitHub Actions run.
- `python3 --version` from Terminal.
- The action being attempted and the relevant application log.

Please remove personal file paths, drive labels, music-library names and other private information before posting logs. Use the macOS bug report or feature request forms in the repository's Issues tab.

## Uninstall

Quit EngineX Stems and drag **EngineX Stems.app** from Applications to the Trash. The upstream worker's environment and downloaded models in `~/.enginex-stems/` are deliberately left in place because they may be useful to other EngineX-OS tools. Remove that folder separately only if you intentionally want to delete those worker packages and downloaded model files.

## Licence and notices

The GUI source, build scripts, workflow, installer helpers and documentation in this repository are licensed under **GNU GPL-3.0-or-later**. See [LICENSE](LICENSE). The files copied from EngineX-OS remain subject to their upstream licence and notices; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Upstream project

This macOS GUI uses the official [Cd1s/EngineX-OS](https://github.com/Cd1s/EngineX-OS) worker for local-drive Stems processing.
