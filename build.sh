#!/bin/sh
# Build from a clean directory using JDK 17 and Android Build Tools 35.
# Arguments are absolute paths to android.jar, build-tools and a new output folder.
set -eu
umask 077
cd "$(dirname "$0")"
if [ "$#" -ne 3 ]; then
  echo "Usage: ./build.sh /path/android.jar /path/build-tools/35.0.0 /path/new-output" >&2
  exit 2
fi
A="$1"
BT="$2"
O="${3%/}"
case "$O" in /*) ;; *) echo "Use an absolute output path" >&2; exit 2;; esac
if [ -e "$O" ] || [ ! -f "$A" ] || [ ! -x "$BT/aapt2" ]; then
  echo "Check SDK paths. Output directory must not exist yet." >&2
  exit 2
fi
export PATH="$JAVA_HOME/bin:$BT:$PATH"
mkdir -p "$O"
mkdir "$O/classes" "$O/gen" "$O/dex" "$O/unit"
P=src/io/github/fancyyan/banmu
javac --release 8 -encoding UTF-8 -d "$O/unit" "$P/Clock.java" "$P/Track.java" "$P/Remote.java" tests/*.java
for name in ClockTest TrackTest RemoteTest IntegrationTest; do
  java -ea -cp "$O/unit" "io.github.fancyyan.banmu.$name"
done
aapt2 compile --dir res -o "$O/res.zip"
aapt2 link -o "$O/resources.apk" -I "$A" --manifest AndroidManifest.xml --java "$O/gen" -A assets "$O/res.zip"
javac --release 8 -encoding UTF-8 -classpath "$A" -d "$O/classes" "$P"/*.java "$O/gen/io/github/fancyyan/banmu/R.java"
jar cf "$O/classes.jar" -C "$O/classes" .
d8 --min-api 23 --lib "$A" --output "$O/dex" "$O/classes.jar"
cp "$O/resources.apk" "$O/pkg.apk"
(cd "$O/dex" && zip -q "$O/pkg.apk" classes.dex)
zipalign -f 4 "$O/pkg.apk" "$O/aligned.apk"
if [ -n "${BANMU_KEYSTORE:-}" ]; then
  : "${BANMU_STORE_PASS:?Set BANMU_STORE_PASS for your signing key}"
  KEY="$BANMU_KEYSTORE"
  ALIAS="${BANMU_ALIAS:-banmu}"
else
  # An installable local build. Never use this debug key for public releases.
  KEY="${HOME}/.android/banmu-debug.p12"
  ALIAS=debug
  export BANMU_STORE_PASS=android
  mkdir -p "$(dirname "$KEY")"
  if [ ! -e "$KEY" ]; then
    keytool -genkeypair -keystore "$KEY" -storetype PKCS12 -storepass:env BANMU_STORE_PASS \
      -alias "$ALIAS" -keyalg RSA -keysize 2048 -validity 3650 -dname "CN=Banmu local debug" -noprompt
  fi
fi
apksigner sign --ks "$KEY" --ks-pass env:BANMU_STORE_PASS --ks-key-alias "$ALIAS" --out "$O/Banmu.apk" "$O/aligned.apk"
apksigner verify --verbose --print-certs "$O/Banmu.apk"
aapt2 dump badging "$O/Banmu.apk" | head -1
printf 'APK  %s\n' "$O/Banmu.apk"
