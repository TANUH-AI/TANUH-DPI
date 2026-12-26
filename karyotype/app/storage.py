"""Transient job files: Cloud Storage (multi-VM deployment) or a local folder (one machine).

Layout:  <root>/<job_id>/<name>     root = gs://$GCS_BUCKET/$GCS_PREFIX or $KARYOTYPE_DATA_DIR
Nothing here is permanent: the API sweeps jobs whose Redis record has expired, and the bucket lifecycle rule (on this
prefix only) is the safety net. The bucket is private; downloads leave it only through short-lived V4 signed URLs.
"""
import logging
import os
import re
import shutil
import time
from datetime import timedelta
from pathlib import Path
from typing import Dict, Optional

from . import config

log = logging.getLogger("karyotype.storage")
JOB_ID = re.compile(r"^[0-9a-f]{32}\Z")                 # \Z, not $: "$" would also accept a trailing newline
NAMES = ("input", "state.npz", "result.json.gz",
         "result.json", "report.docx", "draft.docx", "report.pdf", "karyogram.png")      # the last five: copies behind signed URLs
CLOUD_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


class SigningUnavailable(RuntimeError):
    """This server cannot issue signed URLs (local storage, or the account may not sign)."""


def _check(job_id: str, name: Optional[str] = None) -> None:
    if not JOB_ID.match(job_id or ""):
        raise ValueError("invalid job id")
    if name is not None and name not in NAMES:
        raise ValueError(f"unknown object name {name!r}")


class LocalStorage:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _path(self, job_id: str, name: Optional[str] = None, tmp: bool = False) -> str:
        """The one place a path is built: validated id and name, and the result must stay inside the root."""
        _check(job_id, name)
        root = os.path.abspath(self.root)
        leaf = (f".{name}.{os.getpid()}.tmp" if tmp else name) or ""
        path = os.path.normpath(os.path.join(root, job_id, leaf))
        if not path.startswith(root + os.sep):
            raise ValueError("path outside the storage root")
        return path

    def put(self, job_id: str, name: str, data: bytes) -> None:
        os.makedirs(self._path(job_id), exist_ok=True)
        tmp = self._path(job_id, name, tmp=True)
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, self._path(job_id, name))      # readers never see a half-written file

    def get(self, job_id: str, name: str) -> Optional[bytes]:
        try:
            with open(self._path(job_id, name), "rb") as fh:
                return fh.read()
        except FileNotFoundError:
            return None

    def delete(self, job_id: str, name: str) -> None:
        try:
            os.unlink(self._path(job_id, name))
        except FileNotFoundError:
            pass

    def delete_job(self, job_id: str) -> None:
        shutil.rmtree(self._path(job_id), ignore_errors=True)

    def list_jobs(self) -> Dict[str, float]:
        """job_id -> age in seconds of its newest change."""
        if not self.root.is_dir():
            return {}
        now = time.time()
        return {d.name: now - d.stat().st_mtime for d in self.root.iterdir() if d.is_dir() and JOB_ID.match(d.name)}

    def sign(self, job_id: str, name: str, **_kw) -> str:
        raise SigningUnavailable("local storage has no signed URLs")


class GCSStorage:
    def __init__(self, bucket: str, prefix: str, client=None):
        if client is None:
            from google.cloud import storage as gcs
            creds = os.getenv("GCS_CREDENTIALS_JSON", "")
            client = gcs.Client.from_service_account_json(creds) if creds and os.path.isfile(creds) else gcs.Client()
        self.bucket = client.bucket(bucket)
        self.prefix = prefix
        self._creds = None
        self._refused_until = 0.0

    def _signing_args(self) -> dict:
        """Keyword arguments for Blob.generate_signed_url. On a VM the attached service account signs through the IAM
        signBlob API (no key file); it needs Service Account Token Creator on itself."""
        import google.auth
        from google.auth import credentials as ga_credentials
        from google.auth.transport.requests import Request
        if self._creds is None:
            self._creds, _ = google.auth.default(scopes=[CLOUD_SCOPE])
        creds = self._creds
        if isinstance(creds, ga_credentials.Signing):
            return {}
        if not creds.valid:
            creds.refresh(Request())                    # on a VM this also fills in the account's e-mail
        email = getattr(creds, "service_account_email", None)
        if not email or email == "default" or not creds.token:
            raise SigningUnavailable("the credentials are not a service account")
        return {"service_account_email": email, "access_token": creds.token}

    def sign(self, job_id: str, name: str, *, filename: str, mime: str, seconds: int = 600) -> str:
        if time.monotonic() < self._refused_until:      # don't ask IAM again on every click after a refusal
            raise SigningUnavailable("signing was refused a moment ago")
        try:
            return self._blob(job_id, name).generate_signed_url(
                version="v4", method="GET", expiration=timedelta(seconds=seconds),
                response_disposition=f'attachment; filename="{filename}"', response_type=mime,
                **self._signing_args())
        except SigningUnavailable:
            self._refused_until = time.monotonic() + 60
            raise
        except Exception as exc:
            self._refused_until = time.monotonic() + 60
            log.warning("could not sign a download URL (%s)", type(exc).__name__)
            raise SigningUnavailable(type(exc).__name__) from exc

    def _blob(self, job_id: str, name: str):
        _check(job_id, name)
        return self.bucket.blob(f"{self.prefix}/{job_id}/{name}")

    def put(self, job_id: str, name: str, data: bytes) -> None:
        self._blob(job_id, name).upload_from_string(data, content_type="application/octet-stream")

    def get(self, job_id: str, name: str) -> Optional[bytes]:
        from google.api_core.exceptions import NotFound
        try:
            return self._blob(job_id, name).download_as_bytes()
        except NotFound:
            return None

    def delete(self, job_id: str, name: str) -> None:
        from google.api_core.exceptions import NotFound
        try:
            self._blob(job_id, name).delete()
        except NotFound:
            pass

    def delete_job(self, job_id: str) -> None:
        for name in NAMES:
            self.delete(job_id, name)

    def list_jobs(self) -> Dict[str, float]:
        now, out = time.time(), {}
        for b in self.bucket.list_blobs(prefix=f"{self.prefix}/"):
            parts = b.name[len(self.prefix) + 1:].split("/")
            if len(parts) == 2 and JOB_ID.match(parts[0]) and parts[1] in NAMES:
                age = now - b.updated.timestamp() if b.updated else float("inf")
                out[parts[0]] = min(age, out.get(parts[0], float("inf")))
        return out


_STORE = None


def get_storage():
    global _STORE
    if _STORE is None:
        if config.STORAGE_BACKEND == "local":
            _STORE = LocalStorage(config.DATA_DIR)
        elif not config.GCS_BUCKET:
            raise RuntimeError("GCS_BUCKET is not set (STORAGE_BACKEND=gcs needs the service's own bucket)")
        else:
            _STORE = GCSStorage(config.GCS_BUCKET, config.GCS_PREFIX)
    return _STORE
