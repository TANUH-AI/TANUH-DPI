"""
downloads.py — Serve desktop executables from local disk.

Executables are copied from GCS to /opt/downloads/ once at VM boot
(see deploy/bootstrap-vm.sh). The container mounts this as /app/downloads/.
Files are served directly from disk — no GCS egress, no signed URLs, instant.

The KaryoAI and Balsuraksha apps (BUCKET_APPS) may be missing there, because VMs that already have files do not copy new
ones. The server then fetches the app from the private bucket once, with the VM's own account, keeps the copy in its
temporary folder and serves it like the other files.
"""
import logging
import os
import tempfile
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

LOCAL_DIR = Path(os.getenv("DOWNLOADS_LOCAL_DIR", "/app/downloads"))

# Private bucket folder of BUCKET_APPS; an empty DESKTOP_APPS_BUCKET switches it off.
APPS_BUCKET = os.getenv("DESKTOP_APPS_BUCKET", "dpi-transient-processing").strip()
APPS_PREFIX = os.getenv("DESKTOP_APPS_PREFIX", "downloads").strip("/")
CACHE_DIR = Path(tempfile.gettempdir()) / "desktop-apps"
CACHE_SECONDS = 300             # how long the bucket listing, or a failure, is remembered

BUCKET_APPS = {
    "KaryoAI-windows-x86_64.zip",
    "KaryoAI-linux-x86_64.zip",
    "KaryoAI-macos-arm64.zip",
    "Balsuraksha-windows-x86_64.zip",
    "Balsuraksha-linux-x86_64.zip",
    "Balsuraksha-macos-arm64.zip",
}

ALLOWED_FILES = BUCKET_APPS | {
    # Clinical (ABDM) + Insurance (NHCX)
    "nhcx-extract-linux-x86_64.zip",
    "nhcx-extract-linux-aarch64.zip",
    "nhcx-extract-windows-x86_64.zip",
    "nhcx-extract-macos.zip",
    # Forgensic
    "ForgensicApp-ubuntu-latest.zip",
    "ForgensicApp-ubuntu-24.04-arm.zip",
    "ForgensicApp-windows-latest.zip",
    "ForgensicApp-macos-latest.zip",
    # Privacy Filter
    "pf-redact-linux-x86_64.zip",
    "pf-redact-linux-aarch64.zip",
    "pf-redact-windows-x86_64.zip",
    "pf-redact-macos.zip",
}


_list_lock, _fetch_lock = threading.Lock(), threading.Lock()
_client = None
_apps, _apps_until = {}, 0.0


def _bucket():
    global _client
    if _client is None:
        from google.cloud import storage
        _client = storage.Client()
    return _client.bucket(APPS_BUCKET)


def _apps_in_bucket() -> dict:
    """{file name: blob} of the apps in the bucket; empty when it cannot be read."""
    global _apps, _apps_until
    if not APPS_BUCKET:
        return {}
    with _list_lock:
        if time.monotonic() >= _apps_until:
            try:
                found = {b.name.rsplit("/", 1)[-1]: b for b in _bucket().list_blobs(prefix=f"{APPS_PREFIX}/", timeout=10)}
                _apps = {name: blob for name, blob in found.items() if name in BUCKET_APPS}
            except Exception as exc:
                logger.warning("desktop apps: cannot list the bucket (%s)", type(exc).__name__)
                _apps = {}
            _apps_until = time.monotonic() + CACHE_SECONDS
        return dict(_apps)


def _fetch_app(name: str) -> Path | None:
    """The app's copy in CACHE_DIR, fetched from the bucket if this version is not there yet."""
    blob = _apps_in_bucket().get(name)
    if blob is None:
        return None
    path = CACHE_DIR / f"{blob.generation}-{name}"
    with _fetch_lock:
        if path.is_file():
            return path
        tmp = None
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            handle, tmp_name = tempfile.mkstemp(dir=CACHE_DIR, suffix=".part")      # the server runs several processes
            os.close(handle)
            tmp = Path(tmp_name)
            blob.download_to_filename(str(tmp))
            os.replace(tmp, path)
            for old in CACHE_DIR.glob(f"*-{name}"):
                if old != path:
                    old.unlink(missing_ok=True)
            return path
        except Exception as exc:
            logger.warning("desktop apps: cannot fetch %s (%s)", name, type(exc).__name__)
            return path if path.is_file() else None
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)


def get_local_path(filename: str) -> Path | None:
    """Return the path of a known file on this server, else None."""
    name = next((known for known in ALLOWED_FILES if known == filename), None)      # never build a path from user input
    if name is None:
        return None
    path = LOCAL_DIR / name
    if path.is_file():
        return path
    return _fetch_app(name) if name in BUCKET_APPS else None


def list_available_downloads() -> list[dict]:
    """List the executables this server can hand out."""
    sizes = {name: blob.size for name, blob in _apps_in_bucket().items()}
    for name in ALLOWED_FILES:
        path = LOCAL_DIR / name
        if path.is_file():
            sizes[name] = path.stat().st_size
    return [{"filename": name, "size_mb": round(size / (1024 * 1024), 1), "url": f"/downloads/{name}"}
            for name, size in sorted(sizes.items())]
