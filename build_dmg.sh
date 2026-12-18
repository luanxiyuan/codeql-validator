#!/bin/sh
# Build "CodeQL Validator.app" and an installable disk image:  ./build_dmg.sh
# Result: dist/CodeQL-Validator-<version>.dmg   (drag the app onto Applications)
# The CodeQL CLI is NOT bundled (its license does not allow redistribution); the app uses an installed
# CodeQL or downloads the official bundle from GitHub on first use (CodeQL dialog).
set -e
cd "$(dirname "$0")"
NAME="CodeQL Validator"
VERSION=$(cat VERSION)
CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt pyinstaller
mkdir -p build dist

# --- icon (optional: needs Chrome to render the SVG) ---
ICON_ARG=""
if [ -x "$CHROME" ]; then
  cat > build/icon.html <<'HTML'
<html><body style="margin:0;background:transparent"><svg width="1024" height="1024" viewBox="0 0 1024 1024">
<rect x="48" y="48" width="928" height="928" rx="210" fill="#2f62d9"/>
<g transform="translate(512 520) scale(26)" fill="none" stroke="#fff" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
<path transform="translate(-12 -12)" d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
<polyline transform="translate(-12 -12)" points="9 12 11 14 15 10"/></g></svg></body></html>
HTML
  "$CHROME" --headless=new --disable-gpu --default-background-color=00000000 --hide-scrollbars \
    --window-size=1024,1024 --screenshot="$PWD/build/icon.png" "file://$PWD/build/icon.html" >/dev/null 2>&1 || true
  if [ -s build/icon.png ]; then
    rm -rf build/icon.iconset; mkdir build/icon.iconset
    for s in 16 32 128 256 512; do
      sips -z $s $s build/icon.png --out build/icon.iconset/icon_${s}x${s}.png >/dev/null
      sips -z $((s*2)) $((s*2)) build/icon.png --out build/icon.iconset/icon_${s}x${s}@2x.png >/dev/null
    done
    iconutil -c icns build/icon.iconset -o build/icon.icns && ICON_ARG="--icon $PWD/build/icon.icns"
  fi
fi

# --- app bundle ---
rm -rf "dist/$NAME.app" build/pyi
# shellcheck disable=SC2086
.venv/bin/pyinstaller --noconfirm --clean --windowed --name "$NAME" $ICON_ARG \
  --osx-bundle-identifier com.local.codeql-validator \
  --add-data "$PWD/static:static" \
  --distpath dist --workpath build/pyi --specpath build "$PWD/app.py" >build/pyinstaller.log 2>&1 || { tail -n 30 build/pyinstaller.log; exit 1; }
/usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string $VERSION" "dist/$NAME.app/Contents/Info.plist" 2>/dev/null || \
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "dist/$NAME.app/Contents/Info.plist"
codesign --force --deep --sign - "dist/$NAME.app"      # ad-hoc signature (not notarized)

# --- disk image ---
rm -rf build/dmg; mkdir -p build/dmg
cp -R "dist/$NAME.app" build/dmg/
ln -s /Applications build/dmg/Applications
DMG="dist/CodeQL-Validator-$VERSION.dmg"
rm -f "$DMG"
hdiutil create -volname "$NAME" -srcfolder build/dmg -ov -format UDZO "$DMG" >/dev/null
echo "Built $DMG ($(du -h "$DMG" | cut -f1))"
