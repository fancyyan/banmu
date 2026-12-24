#!/bin/bash
# Build without exposing release signing credentials to Gradle or pip.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
unset BANMU_STORE_PASS BANMU_KEYSTORE BANMU_ALIAS
if [[ -z "${BANMU_PYTHON:-}" ]]; then
    if [[ ! -x .venv-build/bin/python ]]; then
        python3.11 -m venv .venv-build
        .venv-build/bin/python -m pip install --disable-pip-version-check wheel
    fi
    export BANMU_PYTHON="$PWD/.venv-build/bin/python"
fi
"$BANMU_PYTHON" -B prepare.py
"${BANMU_GRADLE:-./gradlew}" --no-watch-fs --no-daemon --console plain assembleRelease
apk="$PWD/build/outputs/apk/release/BanmuDirect-release-unsigned.apk"
"$BANMU_PYTHON" -B verify_apk.py "$apk"
printf 'Unsigned APK  %s\n' "$apk"
