#!/bin/bash
# Sign OpenJarvis.app with a stable local certificate, so macOS keeps the
# permissions it granted (microphone, files) across rebuilds. An ad-hoc
# signature changes with every build and macOS then treats the app as new.
#
# The certificate is created once, in a keychain of its own
# (~/Library/Keychains/jarvis-signing.keychain-db). It only signs this app on
# this Mac; it is not trusted for anything else.
#
# Run it yourself in Terminal, from the project folder, after a build:
#   bash scripts/jarvis-sign-app.sh
# then copy the app to /Applications. The first time, allow the microphone
# once more; later builds keep the permission.
set -euo pipefail

APP="${1:-frontend/src-tauri/target/release/bundle/macos/OpenJarvis.app}"
ENTITLEMENTS="${2:-frontend/src-tauri/Entitlements.plist}"
NAME="JARVIS Local Signing"
KEYCHAIN="$HOME/Library/Keychains/jarvis-signing.keychain-db"
PASS="jarvis-local-signing"  # protects only this signing keychain

if [ ! -f "$KEYCHAIN" ]; then
  tmp=$(mktemp -d)
  /usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$NAME" \
    -addext "keyUsage=critical,digitalSignature" \
    -addext "extendedKeyUsage=critical,codeSigning" \
    -addext "basicConstraints=critical,CA:false" \
    -keyout "$tmp/key.pem" -out "$tmp/cert.pem" 2>/dev/null
  /usr/bin/openssl pkcs12 -export -inkey "$tmp/key.pem" -in "$tmp/cert.pem" \
    -name "$NAME" -out "$tmp/id.p12" -passout "pass:$PASS"
  security create-keychain -p "$PASS" "$KEYCHAIN"
  security set-keychain-settings "$KEYCHAIN"
  security unlock-keychain -p "$PASS" "$KEYCHAIN"
  security import "$tmp/id.p12" -k "$KEYCHAIN" -P "$PASS" -T /usr/bin/codesign
  security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$PASS" "$KEYCHAIN" >/dev/null
  rm -rf "$tmp"
  echo "Certificado de assinatura criado: $NAME"
fi

security unlock-keychain -p "$PASS" "$KEYCHAIN"
# codesign only finds identities in keychains on the user's search list.
if ! security list-keychains -d user | grep -q "jarvis-signing"; then
  existing=$(security list-keychains -d user | tr -d '"' | xargs)
  # shellcheck disable=SC2086
  security list-keychains -d user -s $existing "$KEYCHAIN"
fi
HASH=$(security find-certificate -c "$NAME" -Z "$KEYCHAIN" | awk '/SHA-1/{print $NF}')
codesign --force --deep --sign "$HASH" --keychain "$KEYCHAIN" --entitlements "$ENTITLEMENTS" "$APP"
codesign --verify --deep "$APP" && echo "App assinado com $NAME"
codesign -d -r- "$APP" 2>&1 | grep designated || true
