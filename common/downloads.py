"""
downloads.py — Serve desktop executables from local disk.

Executables are copied from GCS to /opt/downloads/ once at VM boot
(see deploy/bootstrap-vm.sh). The container mounts this as /app/downloads/.
Files are served directly from disk — no GCS egress, no signed URLs, instant.

The KaryoAI and Balsuraksha apps (SIGNED_FILES) stay in the private bucket and are handed out as short-lived V4 signed
URLs, so a new build needs no copy to the VMs. If the bucket cannot be read or the VM's account may not sign (it needs
Service Account Token Creator on itself), a copy on the local disk is used, as for the other files.
"""
import logging
import os
import threading
import time
from datetime import timedelta
from pathlib import Path

logger = logging.getLogger(__name__)

LOCAL_DIR = Path(os.getenv("DOWNLOADS_LOCAL_DIR", "/app/downloads"))

# Private bucket folder of SIGNED_FILES; an empty DESKTOP_APPS_BUCKET switches signed URLs off.
APPS_BUCKET = os.getenv("DESKTOP_APPS_BUCKET", "dpi-transient-processing").strip()
APPS_PREFIX = os.getenv("DESKTOP_APPS_PREFIX", "downloads").strip("/")
SIGNED_URL_SECONDS = 600
CACHE_SECONDS = 300             # how long the bucket listing, or a failure, is remembered

SIGNED_FILES = {
    "KaryoAI-windows-x86_64.zip",
    "KaryoAI-linux-x86_64.zip",
    "KaryoAI-macos-arm64.zip",
    "Balsuraksha-windows-x86_64.zip",
    "Balsuraksha-linux-x86_64.zip",
    "Balsuraksha-macos-arm64.zip",
}

ALLOWED_FILES = SIGNED_FILES | {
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


_lock = threading.Lock()
_client = _credentials = None
_sizes, _sizes_until = {}, 0.0
_no_signing_until = 0.0


def _bucket():
    global _client
    if _client is None:
        from google.cloud import storage
        _client = storage.Client()
    return _client.bucket(APPS_BUCKET)


def _apps_in_bucket() -> dict[str, int]:
    """{file name: size} of the apps in the bucket; empty when it cannot be read."""
    global _sizes, _sizes_until
    if not APPS_BUCKET:
        return {}
    with _lock:
        if time.monotonic() >= _sizes_until:
            try:
                found = {b.name.rsplit("/", 1)[-1]: b.size for b in _bucket().list_blobs(prefix=f"{APPS_PREFIX}/", timeout=10)}
                _sizes = {name: size for name, size in found.items() if name in SIGNED_FILES}
            except Exception as exc:
                logger.warning("desktop apps: cannot list the bucket (%s)", type(exc).__name__)
                _sizes = {}
            _sizes_until = time.monotonic() + CACHE_SECONDS
        return dict(_sizes)


def _signing_args() -> dict:
    """On a VM the attached service account signs through the IAM signBlob API (no key file)."""
    global _credentials
    import google.auth
    from google.auth import credentials as ga_credentials
    from google.auth.transport.requests import Request
    if _credentials is None:
        _credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    if isinstance(_credentials, ga_credentials.Signing):
        return {}
    if not _credentials.valid:
        _credentials.refresh(Request())
    return {"service_account_email": _credentials.service_account_email, "access_token": _credentials.token}


def get_signed_url(filename: str) -> str | None:
    """Short-lived URL of a desktop app in the private bucket, or None (not there, or this server cannot sign)."""
    global _no_signing_until
    if filename not in SIGNED_FILES or time.monotonic() < _no_signing_until or filename not in _apps_in_bucket():
        return None
    try:
        return _bucket().blob(f"{APPS_PREFIX}/{filename}").generate_signed_url(
            version="v4", method="GET", expiration=timedelta(seconds=SIGNED_URL_SECONDS),
            response_disposition=f'attachment; filename="{filename}"', response_type="application/zip", **_signing_args())
    except Exception as exc:
        logger.warning("desktop apps: cannot sign a download URL (%s)", type(exc).__name__)
        _no_signing_until = time.monotonic() + CACHE_SECONDS
        return None


def get_local_path(filename: str) -> Path | None:
    """Return the local path if the file exists on disk, else None."""
    if filename not in ALLOWED_FILES:
        return None
    path = LOCAL_DIR / filename
    if path.is_file():
        return path
    return None


def list_available_downloads() -> list[dict]:
    """List the executables this server can hand out."""
    sizes = {}
    for filename in ALLOWED_FILES:
        path = LOCAL_DIR / filename
        if path.is_file():
            sizes[filename] = path.stat().st_size
    for filename, size in _apps_in_bucket().items():
        if get_signed_url(filename):
            sizes[filename] = size
    return [{"filename": name, "size_mb": round(size / (1024 * 1024), 1), "url": f"/downloads/{name}"}
            for name, size in sorted(sizes.items())]
