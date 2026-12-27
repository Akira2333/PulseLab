#!/bin/bash
# Build natively on each architecture. No developer certificate is required for local testing.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)" = Darwin ]] || { echo "Run on macOS" >&2; exit 2; }
export MACOSX_DEPLOYMENT_TARGET=13.0
python="${PULSELAB_PYTHON:-python3.12}"
version=$(tr -d '\r\n' < VERSION)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || exit 2
arch=$(uname -m)
"$python" -c 'import sys, platform; assert sys.version_info[:2]==(3,12) and platform.machine()==sys.argv[1]' "$arch"
mkdir -p build dist
work=$(mktemp -d "$PWD/build/mac.XXXXXX")
name="PulseLab-$version-macos-$arch"
stage="$work/$name"
app="$stage/PulseLab.app"
bin="$app/Contents/MacOS"
res="$app/Contents/Resources"
mkdir -p "$bin" "$res/tools" "$stage/tools" "$work/PulseLab.iconset"
# Package a CLI/service with all static assets. Keep third-party iOS dependencies separate.
"$python" -m PyInstaller --noconfirm --clean --log-level WARN --onefile --console \
    --name PulseLab-CLI --distpath "$bin" --specpath "$work" --workpath "$work/pyi" \
    --add-data "$PWD/web:web" --add-data "$PWD/VERSION:." --add-data "$PWD/tools/ios_worker.py:tools" --add-data "$PWD/tools/ios_metrics.py:tools" "$PWD/cli.py"
xcrun swiftc -swift-version 5 -O macos/PulseLab.swift -o "$bin/PulseLab"
xcrun swiftc -swift-version 5 -O macos/OCR.swift -o "$bin/PulseLab-OCR"
xcrun swift macos/Icon.swift "$work/PulseLab.iconset"
iconutil -c icns "$work/PulseLab.iconset" -o "$res/PulseLab.icns"
cp tools/ios_worker.py tools/ios_metrics.py "$res/tools/"
cp tools/ios_worker.py tools/ios_metrics.py tools/ios_setup.sh "$stage/tools/"
cp LICENSE THIRD_PARTY_NOTICES.md "$stage/"
cp -R licenses "$stage/"
cp -R docs "$stage/"
mkdir -p "$stage/examples"
cp -R examples/apple-presentations "$stage/examples/"
cp VERSION "$stage/"
printf 'https://github.com/Akira2333/PulseLab/tree/v%s\n' "$version" > "$stage/SOURCE.txt"
cp docs/macOS.md "$stage/README.md"
cat > "$stage/PulseLab-CLI" <<'LAUNCH'
#!/bin/bash
exec "$(dirname "$0")/PulseLab.app/Contents/MacOS/PulseLab-CLI" "$@"
LAUNCH
chmod +x "$stage/PulseLab-CLI" "$stage/tools/ios_setup.sh"
cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>io.pulselab.desktop</string>
<key>CFBundleName</key><string>PulseLab</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleIconFile</key><string>PulseLab.icns</string>
<key>CFBundleExecutable</key><string>PulseLab</string>
<key>CFBundleVersion</key><string>$version</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSLocalNetworkUsageDescription</key><string>通过局域网连接你选择的已配对测试设备。</string>
<key>NSBonjourServices</key><array><string>_apple-mobdev2._tcp</string><string>_adb-tls-connect._tcp</string></array>
</dict></plist>
PLIST
plutil -lint "$app/Contents/Info.plist"
for path in "$bin/PulseLab-OCR" "$bin/PulseLab-CLI" "$app"; do
    codesign --force --sign - "$path"
done
codesign --verify --deep --strict --verbose=2 "$app"
# Verify the actual bundle including offline UI, process lifecycle, CLI and records.
"$python" -B tools/check_desktop.py "$bin/PulseLab-CLI"
"$python" -B tools/check_cli.py "$bin/PulseLab-CLI"
"$python" -B -c 'import subprocess,sys; subprocess.run([sys.argv[1],"--smoke-test"], timeout=90, check=True)' "$bin/PulseLab"
"$stage/PulseLab-CLI" --version
ditto -c -k --keepParent "$stage" "dist/$name.zip"
"$python" -m zipfile -t "dist/$name.zip"
shasum -a 256 "dist/$name.zip"
