#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
mkdir -p build/UniPaste.app/Contents/{MacOS,Resources} build/UniPaste.iconset
swift - build/logo.png < mac/icon.swift.source
sips -z 180 180 build/logo.png --out client/apple-touch-icon.png >/dev/null
for n in 16 32 128 256 512; do
  sips -z "$n" "$n" build/logo.png --out "build/UniPaste.iconset/icon_${n}x${n}.png" >/dev/null
  sips -z "$((2*n))" "$((2*n))" build/logo.png --out "build/UniPaste.iconset/icon_${n}x${n}@2x.png" >/dev/null
done
iconutil -c icns build/UniPaste.iconset -o build/UniPaste.app/Contents/Resources/AppIcon.icns
/usr/bin/python3 -B - <<'PY'
import plistlib
from pathlib import Path
Path("build/UniPaste.app/Contents/Info.plist").write_bytes(plistlib.dumps({
    "CFBundleIdentifier":"local.unipaste.client","CFBundleName":"UniPaste",
    "CFBundleDisplayName":"UniPaste","CFBundleExecutable":"UniPaste","CFBundleIconFile":"AppIcon",
    "CFBundlePackageType":"APPL","CFBundleVersion":"1","CFBundleShortVersionString":"0.1.0",
    "LSMinimumSystemVersion":"14.0","LSUIElement":True,"NSHighResolutionCapable":True,
    "NSPasteboardUsageDescription":"将你新复制的文字和图片同步到你配对的设备。可在菜单栏随时暂停。",
    "NSAppTransportSecurity":{"NSAllowsLocalNetworking":True}
}))
PY
swiftc -O -target "$(uname -m)-apple-macosx14.0" -swift-version 5 mac/*.swift -o build/UniPaste.app/Contents/MacOS/UniPaste
codesign --force --sign - --identifier local.unipaste.client build/UniPaste.app
codesign --verify --strict build/UniPaste.app
