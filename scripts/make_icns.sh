#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD="$ROOT/build/macos-icon"
mkdir -p "$BUILD/EngineX.iconset"
python - "$ROOT/payload/worker/icons/enginex-stems.svg" "$BUILD/icon-1024.png" <<'PY'
import cairosvg, sys
cairosvg.svg2png(url=sys.argv[1], write_to=sys.argv[2], output_width=1024, output_height=1024)
PY
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$BUILD/icon-1024.png" --out "$BUILD/EngineX.iconset/icon_${size}x${size}.png" >/dev/null
  double=$((size * 2))
  sips -z "$double" "$double" "$BUILD/icon-1024.png" --out "$BUILD/EngineX.iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$BUILD/EngineX.iconset" -o "$BUILD/enginex-stems.icns"
echo "$BUILD/enginex-stems.icns"
