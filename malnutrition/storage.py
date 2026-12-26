"""Optional private-bucket copies of a result, so downloads can leave only as short-lived signed URLs.

Layout:  gs://$MAL_GCS_BUCKET/$MAL_GCS_PREFIX/<session id>/<name>      names: result.json, report.docx
Only these two derived files are ever stored. Photos, thumbnails and clinical values never reach the bucket: they stay
in process memory until the session expires. Objects are deleted when the session is deleted or expires, and the
bucket's lifecycle rule on this prefix is the safety net. The bucket must be private (public access prevention on).
"""
import logging
import re
import time
from datetime import timedelta
from typing import Dict, Optional

log = logging.getLogger("mal.storage")
SESSION_ID = re.compile(r"^[0-9a-f]{32}$")
NAMES = ("result.json", "report.docx")
CLOUD_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
MIME = {"result.json": "application/json",
        "report.docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "draft.docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
DOWNLOAD_NAME = {"result.json": "malnutrition_result.json", "report.docx": "malnutrition_report.docx",
                 "draft.docx": "malnutrition_draft_report.docx"}


class SigningUnavailable(RuntimeError):
    """This server cannot issue signed URLs (or the account was refused a moment ago)."""


def check(sid: str, name: Optional[str] = None) -> None:
    if not SESSION_ID.match(sid or ""):
        raise ValueError("invalid session id")
    if name is not None and name not in NAMES:
        raise ValueError("unknown object name")


class GCSStorage:
    def __init__(self, bucket: str, prefix: str, client=None):
        if client is None:
            from google.cloud import storage as gcs
            client = gcs.Client()                       # the VM's service account; never a key file in the image
        self.bucket = client.bucket(bucket)
        self.prefix = prefix
        self._creds = None
        self._refused_until = 0.0

    def _blob(self, sid: str, name: str):
        check(sid, name)
        return self.bucket.blob(f"{self.prefix}/{sid}/{name}")

    def _signing_args(self) -> dict:
        """On a VM the attached service account signs through the IAM signBlob API (no key file); it needs the
        Service Account Token Creator role on itself."""
        import google.auth
        from google.auth import credentials as ga_credentials
        from google.auth.transport.requests import Request
        if self._creds is None:
            self._creds, _ = google.auth.default(scopes=[CLOUD_SCOPE])
        creds = self._creds
        if isinstance(creds, ga_credentials.Signing):
            return {}
        if not creds.valid:
            creds.refresh(Request())
        email = getattr(creds, "service_account_email", None)
        if not email or email == "default" or not creds.token:
            raise SigningUnavailable("the credentials are not a service account")
        return {"service_account_email": email, "access_token": creds.token}

    def sign(self, sid: str, name: str, seconds: int = 600) -> str:
        if time.monotonic() < self._refused_until:
            raise SigningUnavailable("signing was refused a moment ago")
        try:
            return self._blob(sid, name).generate_signed_url(
                version="v4", method="GET", expiration=timedelta(seconds=seconds),
                response_disposition=f'attachment; filename="{DOWNLOAD_NAME[name]}"', response_type=MIME[name],
                **self._signing_args())
        except SigningUnavailable:
            self._refused_until = time.monotonic() + 60
            raise
        except Exception as exc:
            self._refused_until = time.monotonic() + 60
            log.warning("could not sign a download URL (%s)", type(exc).__name__)
            raise SigningUnavailable(type(exc).__name__) from exc

    def put(self, sid: str, name: str, data: bytes) -> None:
        self._blob(sid, name).upload_from_string(data, content_type=MIME[name])

    def delete_session(self, sid: str) -> None:
        from google.api_core.exceptions import NotFound
        for name in NAMES:
            try:
                self._blob(sid, name).delete()
            except NotFound:
                pass

    def list_sessions(self) -> Dict[str, float]:
        """session id -> age in seconds of its newest object."""
        now, out = time.time(), {}
        for b in self.bucket.list_blobs(prefix=f"{self.prefix}/"):
            parts = b.name[len(self.prefix) + 1:].split("/")
            if len(parts) == 2 and SESSION_ID.match(parts[0]) and parts[1] in NAMES:
                age = now - b.updated.timestamp() if b.updated else float("inf")
                out[parts[0]] = min(age, out.get(parts[0], float("inf")))
        return out
