#!/bin/bash
# Build the same app from either Apple Silicon or Intel without an Apple developer account.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
out="${1:-$root/dist}"
version="${JARVIS_VERSION:-$(sed -nE 's/^version = "([0-9.]+)"/\1/p' "$root/pyproject.toml")}"
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Invalid release version" >&2; exit 1; }
mkdir -p "$out"
out="$(cd "$out" && pwd)"
zip="$out/Jarvis-$version-macos-universal.zip"
if [[ -e "$zip" || -L "$zip" ]]; then
  echo "ZIP already exists. Choose a fresh build destination." >&2
  exit 1
fi
# Cloud folders can append Finder metadata while codesign is running.
stage="$(mktemp -d "${TMPDIR:-/tmp}/jarvis-build.XXXXXXXX")"
trap 'rm -rf "$stage"' EXIT
cd "$root/macos"
app="$stage/Jarvis.app"
mkdir -p "$app/Contents/Helpers" "$app/Contents/MacOS" "$app/Contents/Resources" "$stage/Jarvis.iconset"
sed "s/@VERSION@/$version/g" Info.plist > "$app/Contents/Info.plist"
plutil -lint "$app/Contents/Info.plist"
cp -X install.py update.py "$app/Contents/Resources/"
cp -X "$root/LICENSE" "$app/Contents/Resources/LICENSE.txt"
cp -X "$root/docs/desktop.md" "$app/Contents/Resources/README.md"
xcrun swift Icon.swift "$stage/Jarvis.iconset"
iconutil -c icns "$stage/Jarvis.iconset" -o "$app/Contents/Resources/Jarvis.icns"
for arch in arm64 x86_64; do
    xcrun swiftc -O -target "$arch-apple-macosx13.0" "$root/jarvis/Recognize.swift" -o "$stage/ocr-$arch"
    xcrun swiftc -O -target "$arch-apple-macosx13.0" main.swift Service.swift UpdateFeed.swift UpdatePanel.swift Dictation.swift MacActions.swift MacRun.swift ScreenReader.swift Reminders.swift WorkspaceBridge.swift -o "$stage/$arch"
done
xcrun lipo -create "$stage/arm64" "$stage/x86_64" -output "$app/Contents/MacOS/Jarvis"
xcrun lipo -create "$stage/ocr-arm64" "$stage/ocr-x86_64" -output "$app/Contents/Helpers/Recognize"
codesign --force --sign - --timestamp=none "$app/Contents/Helpers/Recognize"
codesign --force --sign - --timestamp=none "$app"
codesign --verify --strict "$app"
ditto -c -k --norsrc --noextattr --noqtn --keepParent "$app" "$stage/app.zip"
ditto -x -k "$stage/app.zip" "$stage/check"
codesign --verify --strict "$stage/check/Jarvis.app"
mv "$stage/app.zip" "$zip"
printf 'Built %s\n' "$zip"
