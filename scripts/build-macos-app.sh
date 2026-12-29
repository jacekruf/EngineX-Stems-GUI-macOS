#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "This build must run natively on an Apple Silicon Mac (arm64)." >&2
  exit 1
fi

for file in drive_stems.py worker.py run-home-worker.sh engine_aac.py official.py; do
  [[ -f "payload/worker/$file" ]] || { echo "Missing payload/worker/$file. Run scripts/fetch_upstream_worker.py first." >&2; exit 1; }
done

python scripts/prepare_gui_worker.py

ICON="$(scripts/make_icns.sh)"
rm -rf build/pyinstaller dist
pyinstaller \
  --noconfirm --clean --windowed --onedir \
  --name "EngineX Stems" \
  --icon "$ICON" \
  --osx-bundle-identifier "com.jacekruf.enginexstems" \
  --target-arch arm64 \
  --add-data "payload/worker:worker" \
  payload/enginex_stems_qt.py

APP="dist/EngineX Stems.app"
[[ -d "$APP" ]] || { echo "PyInstaller did not produce $APP" >&2; exit 1; }
python scripts/finalize_app.py "$APP"
# Re-sign the completed application bundle after modifying Info.plist.
# Use an ad-hoc signature for the unsigned community preview.
codesign --force --deep --sign - "$APP"

# Verify the signature, including nested Qt frameworks and libraries.
codesign --verify --deep --strict --verbose=2 "$APP"

EXECUTABLE="$APP/Contents/MacOS/EngineX Stems"
ARCHS="$(lipo -archs "$EXECUTABLE")"
[[ "$ARCHS" == *arm64* ]] || { echo "The packaged app is not Apple Silicon: $ARCHS" >&2; exit 1; }

# Verify the GUI can import Qt, build its main window and locate every bundled
# upstream worker file. This is a headless smoke test, not a real Mac hardware test.
QT_QPA_PLATFORM=offscreen "$EXECUTABLE" --self-test

mkdir -p dist/dmg-root
cp -R "$APP" dist/dmg-root/
ln -s /Applications dist/dmg-root/Applications
cp README.md dist/dmg-root/README-macOS.txt
hdiutil create \
  -volname "EngineX Stems" \
  -srcfolder dist/dmg-root \
  -ov -format UDZO \
  "dist/EngineX-Stems-macOS-Apple-Silicon.dmg"
shasum -a 256 "dist/EngineX-Stems-macOS-Apple-Silicon.dmg" > "dist/EngineX-Stems-macOS-Apple-Silicon.dmg.sha256"
echo "Created dist/EngineX-Stems-macOS-Apple-Silicon.dmg"
