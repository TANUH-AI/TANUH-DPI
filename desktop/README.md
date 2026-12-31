# Desktop apps: KaryoAI and Balsuraksha

Small apps for Windows, Linux (also Arch) and macOS. They hold the services' React pages and a launcher; **every analysis
runs on the TANUH server** (`https://dpi.tanuh.ai/<service>/api/v1`). There are no model files, AI libraries or secrets in
the app, so an internet connection is needed. **Prototype, not a diagnostic device.**

```
window (pywebview) -> React page, served on 127.0.0.1 by the app -> launcher passes API calls on -> dpi.tanuh.ai
```

| File | What |
|---|---|
| `launcher.py` | shared: local page server, access key, API pass-through, window, Save dialog, self-test |
| `balsuraksha.py`, `karyoai.py` | name, path and self-test analysis of each app |
| `app.spec` | PyInstaller build of either app; stops if a model file would be packed |
| `build_windows.ps1`, `build_linux.sh`, `build_macos.sh` | build, self-test and zip into `desktop/dist/` |
| `tests/` | `python -m unittest desktop.tests.test_desktop -v` |

## Build

```
powershell -ExecutionPolicy Bypass -File desktop\build_windows.ps1 karyoai
bash desktop/build_linux.sh karyoai        # on Ubuntu 22.04 or its container; build the page first (npm run build)
bash desktop/build_macos.sh karyoai        # on an Apple Silicon Mac
```

Or run the workflow "Build KaryoAI and Balsuraksha desktop apps" and download its artifacts.

## Publish

1. Copy the zips to `gs://dpi-transient-processing/downloads/` (names as in `common/downloads.py`).
2. `GET /downloads/<name>` (pdf2abdm) serves the copy in `/opt/downloads` on the VM. If it is not there, the server fetches
   the file from that private bucket once and keeps it in its temporary folder (`common/downloads.py`). The VM's account
   needs read access to the bucket, which it has. `DESKTOP_APPS_BUCKET` / `DESKTOP_APPS_PREFIX` select another place.
3. A new build in the bucket is picked up within 5 minutes, unless `/opt/downloads` holds a copy: replace that one too.
4. The Run Locally page shows "Not available yet" for every file the server cannot hand out. It looks again every 5 minutes.

## How it behaves

- Command line: `--browser` (no window), `--selftest out.json [--image x.png]` (an image is analysed on the server), `--version`.
- `TANUH_API_URL` selects another server for tests; https only, except on this computer.
- The app passes on calls to its own service's `/api/v1/` and to the usage counter, nothing else. The local page needs a
  random key made at every start.
- **Sign-in:** the two APIs need none today. When the platform switches it on, the apps need a sign-in step: never put a
  shared key into the app, because anyone can read it there.
- Log without file names or patient data: `%LOCALAPPDATA%\TANUH\<app>\app.log`, `~/.local/state/TANUH/<app>/app.log`,
  `~/Library/Logs/TANUH/<app>/app.log`.
- Not signed: Windows and macOS warn at the first start.
