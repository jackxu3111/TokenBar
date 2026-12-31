#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
app="$(mktemp -d "$PWD/build/mac.XXXXXX")/TokenBar.app"
mkdir -p "$app/Contents/"{MacOS,Resources}
./Assets/make-icons.sh --mac-only
sdk="${SDKROOT:-$(xcrun --sdk macosx --show-sdk-path)}"
if [[ -z "${SDKROOT:-}" && -d /Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk ]]; then sdk=/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk; fi
swiftc -sdk "$sdk" -target "$(uname -m)-apple-macos15.0" -swift-version 6 -O -parse-as-library Sources/*.swift -o "$app/Contents/MacOS/TokenBar"
mkdir "$app/Contents/Resources/Icons"
cp Icons/{LICENSE,*.svg,*.png} "$app/Contents/Resources/Icons/"
cp build/TokenBar.icns "$app/Contents/Resources/"
cp build/TokenBar.iconset/icon_32x32@2x.png "$app/Contents/Resources/TokenBar.png"
cp collect.py projects.py remote.py remote_agent.py agent_catalog.py builtin_prices.json "$app/Contents/Resources/"
cat > "$app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>TokenBar</string>
<key>CFBundleIdentifier</key><string>org.tokenbar.TokenBar</string>
<key>CFBundleName</key><string>TokenBar</string>
<key>CFBundleIconFile</key><string>TokenBar.icns</string>
<key>CFBundleShortVersionString</key><string>1.2.0</string>
<key>CFBundleVersion</key><string>6</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSUIElement</key><true/>
</dict></plist>
PLIST
codesign --force --sign - "$app"
codesign --verify --strict "$app"
if [[ -e build/TokenBar.app ]]; then
    mv build/TokenBar.app "$(dirname "$app")/previous.app"
fi
mv "$app" build/TokenBar.app
if [[ "${1:-}" == "--zip" ]]; then
    /usr/bin/python3 -IB package_release.py build/TokenBar.app
fi
