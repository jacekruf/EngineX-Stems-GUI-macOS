#!/usr/bin/env python3
"""Set conservative macOS bundle metadata after PyInstaller builds the .app."""
from __future__ import annotations
import os
import plistlib
import sys
from pathlib import Path

app = Path(sys.argv[1]).resolve()
plist_path = app / "Contents" / "Info.plist"
with plist_path.open("rb") as handle:
    info = plistlib.load(handle)
info.update({
    "CFBundleDisplayName": "EngineX Stems",
    "CFBundleName": "EngineX Stems",
    "CFBundleIdentifier": "com.jacekruf.enginexstems",
    "CFBundleShortVersionString": os.environ.get("ENGINEX_GUI_VERSION", "0.1.0"),
    "CFBundleVersion": os.environ.get("GITHUB_RUN_NUMBER", "1"),
    "LSMinimumSystemVersion": "13.0",
    "NSHighResolutionCapable": True,
    "NSSupportsAutomaticGraphicsSwitching": True,
    "NSHumanReadableCopyright": "Unofficial community project; see included licence and notices.",
})
with plist_path.open("wb") as handle:
    plistlib.dump(info, handle, sort_keys=True)
print(f"Updated {plist_path}")
