#!/bin/bash
# Local emulator verification. This uses only a temporary QA key, never the release key.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
case "${ANDROID_SERIAL:-}" in emulator-[0-9]*) ;; *) echo "Set ANDROID_SERIAL to a dedicated test emulator"; exit 1;; esac
export PATH="$JAVA_HOME/bin:$ANDROID_HOME/build-tools/35.0.0:$ANDROID_HOME/platform-tools:$PATH"
function qa_adb() { adb -P "${ANDROID_ADB_SERVER_PORT:-5037}" -s "$ANDROID_SERIAL" "$@"; }
[[ "$(qa_adb shell getprop ro.kernel.qemu | tr -d '\r')" == 1 ]]
[[ "$(qa_adb shell getprop sys.boot_completed | tr -d '\r')" == 1 ]]
target="$ANDROID_HOME/platforms/android-35/android.jar"
lib="$(find "${GRADLE_USER_HOME:-$HOME/.gradle}/caches/modules-2/files-2.1/com.chaquo.python.runtime/chaquopy_java/17.2.0" -name '*.jar' | head -1)"
apk="../build/outputs/apk/release/BanmuDirect-release-unsigned.apk"
test -f "$apk"
out="$(mktemp -d)"
key="${BANMU_QA_KEY:-$out/test.p12}"
if [[ ! -e "$key" ]]; then
    keytool -genkeypair -keystore "$key" -storepass android -alias qa -storetype PKCS12 -keyalg RSA -validity 14 -dname 'CN=Banmu temporary QA' -noprompt
fi
mkdir -p "$out/classes" "$out/dex"
javac --release 8 -encoding UTF-8 -classpath "$target:$lib" -d "$out/classes" Smoke.java DirectSmoke.java
jar cf "$out/qa.jar" -C "$out/classes" .
d8 --min-api 26 --lib "$target" --classpath "$lib" --output "$out/dex" "$out/qa.jar"
aapt2 link -I "$target" -o "$out/test.apk" --manifest AndroidManifest.xml
(cd "$out/dex" && zip -q "$out/test.apk" classes.dex)
zipalign -f 4 "$out/test.apk" "$out/aligned.apk"
apksigner sign --ks "$key" --ks-pass pass:android --out "$out/qa.apk" "$out/aligned.apk"
apksigner sign --ks "$key" --ks-pass pass:android --out "$out/direct.apk" "$apk"
qa_adb install --no-incremental -r "$out/direct.apk"
qa_adb install --no-incremental -r "$out/qa.apk"
qa_adb shell appops set io.github.fancyyan.banmu.direct SYSTEM_ALERT_WINDOW allow
qa_adb shell am instrument -w -r io.github.fancyyan.banmu.qa/io.github.fancyyan.banmu.qa.Smoke | tee "$out/result"
grep -q 'PASS pyatv' "$out/result"
if [[ "${BANMU_QA_IMPORT:-0}" == 1 ]]; then
    "${BANMU_QA_PYTHON:-python3}" -B transport.py "$out/direct.apk"
else
    qa_adb shell am instrument -w -r io.github.fancyyan.banmu.qa/io.github.fancyyan.banmu.qa.DirectSmoke | tee "$out/direct-result"
    grep -q 'PASS direct' "$out/direct-result"
fi
