#!/bin/sh
# Builds the demo app with the Android SDK only, no Gradle. Usage: examples/android/build.sh <output folder>
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=$(mkdir -p "${1:?Give an output folder}" && cd "$1" && pwd)
sdk=${ANDROID_HOME:-$HOME/Library/Android/sdk}
tools=$(ls -d "$sdk"/build-tools/* | sort -V | tail -1)
platform=$(ls -d "$sdk"/platforms/android-3[4-6] | sort -V | tail -1)/android.jar
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$tools/aapt2" compile --dir "$here/res" -o "$work/res.zip"
"$tools/aapt2" link -o "$work/base.apk" -I "$platform" --manifest "$here/AndroidManifest.xml" --java "$work/gen" "$work/res.zip"
mkdir "$work/classes"
javac -nowarn --release 11 -classpath "$platform" -d "$work/classes" "$work/gen/demo/harbour/R.java" "$here/src/demo/harbour/Shop.java"
"$tools/d8" --min-api 26 --lib "$platform" --output "$work" $(find "$work/classes" -name '*.class')
(cd "$work" && zip -q base.apk classes.dex)
"$tools/zipalign" -f 4 "$work/base.apk" "$out/harbour-tea.apk"
keytool -genkeypair -keystore "$work/key" -storepass android -keypass android -alias demo -keyalg RSA -dname CN=demo 2>/dev/null
"$tools/apksigner" sign --ks "$work/key" --ks-pass pass:android "$out/harbour-tea.apk"
echo "$out/harbour-tea.apk"
