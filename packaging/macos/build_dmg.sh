#!/usr/bin/env bash
# Build "Keel.app" and wrap it in a drag-to-Applications DMG.
#   packaging/macos/build_dmg.sh            (run on a Mac, from the repo root, inside the venv)
# Optional signing/notarization (set these to produce an app that opens without warnings):
#   MACOS_SIGN_IDENTITY="Developer ID Application: Your Org (TEAMID)"
#   APPLE_ID, APPLE_TEAM_ID, APPLE_APP_PASSWORD   (app-specific password for notarytool)
# A product built on Keel sets KEEL_BUILD_* (see keel.spec) and optionally DMG_NAME.
set -euo pipefail
cd "$(dirname "$0")/../.."

APP="${KEEL_BUILD_APP_NAME:-Keel}"
VERSION="${KEEL_BUILD_VERSION:-$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)}"
ARCH=$(uname -m)
DMG="dist/${DMG_NAME:-keel}-${VERSION}-macos-${ARCH}.dmg"

[[ "$(uname)" == "Darwin" ]] || { echo "The DMG can only be built on macOS."; exit 1; }

python -m PyInstaller --noconfirm --clean --distpath dist --workpath build/pyinstaller packaging/macos/keel.spec

if [[ -n "${MACOS_SIGN_IDENTITY:-}" ]]; then
  echo "Signing with $MACOS_SIGN_IDENTITY"
  codesign --force --deep --options runtime --timestamp \
    --entitlements packaging/macos/entitlements.plist \
    --sign "$MACOS_SIGN_IDENTITY" "dist/$APP.app"
  codesign --verify --deep --strict "dist/$APP.app"
fi

# Smoke test: the bundled executable must answer an MCP initialize request.
REPLY=$(printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"0"}}}' \
  | KEEL_HOME="$(mktemp -d)" "dist/$APP.app/Contents/MacOS/$APP" mcp 2>/dev/null | head -1 || true)
if [[ "$REPLY" == *'"serverInfo"'* ]]; then echo "✓ MCP smoke test passed"; else echo "✗ MCP smoke test failed"; exit 1; fi

STAGE=$(mktemp -d)
cp -R "dist/$APP.app" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"
hdiutil create -volname "$APP" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
rm -rf "$STAGE"

if [[ -n "${MACOS_SIGN_IDENTITY:-}" ]]; then
  codesign --force --sign "$MACOS_SIGN_IDENTITY" "$DMG"
  if [[ -n "${APPLE_ID:-}" && -n "${APPLE_TEAM_ID:-}" && -n "${APPLE_APP_PASSWORD:-}" ]]; then
    xcrun notarytool submit "$DMG" --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" --password "$APPLE_APP_PASSWORD" --wait
    xcrun stapler staple "$DMG"
  fi
fi
echo "Built $DMG"
