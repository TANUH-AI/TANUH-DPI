#!/bin/bash
# Builds one desktop app on an Apple Silicon Mac. Needs python3.12, Node.js and the Xcode command line tools.
#   desktop/build_macos.sh balsuraksha|karyoai
set -euo pipefail
app=$1
here=$(cd "$(dirname "$0")" && pwd); repo=$(dirname "$here")
case $app in balsuraksha) name=Balsuraksha; service=malnutrition;; karyoai) name=KaryoAI; service=karyotype;; *) exit 2;; esac
[ "$(uname -m)" = arm64 ] || { echo "build on an Apple Silicon Mac"; exit 1; }
build=$here/.build; dist=$here/dist; venv=$build/venv
mkdir -p "$build" "$dist"
(cd "$repo/$service/ui" && { [ -d node_modules ] || npm ci; } && npm run build)
[ -x "$venv/bin/python" ] || "${PYTHON:-python3.12}" -m venv "$venv"
"$venv/bin/python" -m pip install -q --disable-pip-version-check --timeout 90 --retries 10 -r "$here/requirements.txt"
cd "$repo"
"$venv/bin/python" -m PyInstaller desktop/app.spec --noconfirm --clean --log-level WARN --distpath "$dist" \
    --workpath "$build/work-$app" -- "$app"
"$dist/$name.app/Contents/MacOS/$name" --selftest "$build/selftest-$app.json"
rm -f "$dist/$name-macos-arm64.zip"
ditto -c -k --keepParent "$dist/$name.app" "$dist/$name-macos-arm64.zip"     # keeps links and the ad-hoc signature
shasum -a 256 "$dist/$name-macos-arm64.zip"
