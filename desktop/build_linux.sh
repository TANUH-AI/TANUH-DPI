#!/bin/bash
# Builds one desktop app as an AppImage. Run on Ubuntu 22.04 (or its container), so that it also starts on newer systems.
#   desktop/build_linux.sh balsuraksha|karyoai
# No model files are needed or packed. Needs python3.12 with venv ($PYTHON), and the page already built (npm run build in <service>/ui).
set -euo pipefail
app=$1
here=$(cd "$(dirname "$0")" && pwd); repo=$(dirname "$here")
case $app in balsuraksha) name=Balsuraksha; service=malnutrition;; karyoai) name=KaryoAI; service=karyotype;; *) exit 2;; esac
build=${BUILD_DIR:-$here/.build/linux}; dist=${DIST_DIR:-$here/dist}
mkdir -p "$build" "$dist"
[ -f "$repo/$service/ui/dist/index.html" ] || { echo "build the page first: cd $service/ui && npm ci && npm run build"; exit 1; }

venv=$build/venv
[ -x "$venv/bin/python" ] || "${PYTHON:-python3.12}" -m venv "$venv"
"$venv/bin/python" -m pip install -q --disable-pip-version-check --timeout 90 --retries 10 -r "$here/requirements.txt"
cd "$repo"
"$venv/bin/python" -m PyInstaller desktop/app.spec --noconfirm --clean --log-level WARN --distpath "$build/out" \
    --workpath "$build/work-$app" -- "$app"

appdir=$build/$name.AppDir
rm -rf "$appdir"; mkdir -p "$appdir/usr"
mv "$build/out/$name" "$appdir/usr/app"
cp "$repo/$service/ui/public/tanuh_logo.png" "$appdir/$app.png"
printf '[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nIcon=%s\nCategories=Science;MedicalSoftware;\nTerminal=false\n' \
    "$name" "$name" "$app" > "$appdir/$app.desktop"
printf '#!/bin/sh\nexec "$(dirname "$(readlink -f "$0")")/usr/app/%s" "$@"\n' "$name" > "$appdir/AppRun"
chmod +x "$appdir/AppRun"

QT_QPA_PLATFORM=offscreen "$appdir/AppRun" --selftest "$build/selftest-$app.json"
tool=$build/appimagetool
[ -x "$tool" ] || { curl -fsSL -o "$tool" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage; chmod +x "$tool"; }
image=$name-x86_64.AppImage
(cd "$build" && ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$tool" --no-appstream "$appdir" "$image" >/dev/null 2>&1) || { echo "appimagetool failed"; exit 1; }
(cd "$build" && rm -f "$dist/$name-linux-x86_64.zip" && "$venv/bin/python" -c "
import sys, zipfile
with zipfile.ZipFile(sys.argv[1], 'w', zipfile.ZIP_STORED) as z:
    z.write(sys.argv[2])" "$dist/$name-linux-x86_64.zip" "$image")
sha256sum "$dist/$name-linux-x86_64.zip"
