#!/bin/sh
# Builds the demo app for the iPhone simulator, with no Xcode project. Usage: examples/ios/build.sh <output folder>
set -eu
here=$(cd "$(dirname "$0")" && pwd)
app="$1/Harbour.app"
rm -rf "$app"
mkdir -p "$app"
cp -R "$here"/Info.plist "$here"/*.lproj "$app"
xcrun --sdk iphonesimulator swiftc -swift-version 5 -parse-as-library -target "$(uname -m)-apple-ios16.0-simulator" \
  "$here/Shop.swift" -o "$app/Harbour"
codesign --force --sign - "$app" 2>/dev/null
echo "$app"
