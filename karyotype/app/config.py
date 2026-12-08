"""Runtime settings, all from environment variables."""
import os
from pathlib import Path


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


SERVICE = "karyotype"
API_VERSION = "1.0.0"
MAX_UPLOAD_MB = _int("KARYOTYPE_MAX_UPLOAD_MB", 25)
MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
# How long a job (grayscale image, masks, result, corrections) is kept for review and downloads. The uploaded file
# itself is deleted as soon as it has been analysed.
JOB_TTL_SECONDS = _int("JOB_TTL_SECONDS", 3600)
SWEEP_INTERVAL_SECONDS = _int("KARYOTYPE_SWEEP_SECONDS", 60)
SWEEP_GRACE_SECONDS = _int("KARYOTYPE_SWEEP_GRACE_SECONDS", 300)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
# Usage counts are sent by the web page (it runs on the platform's origin). Set this only where the session logger is
# reachable from the server; the dedicated Karyotype VM leaves it empty.
SESSION_LOGGER_URL = os.getenv("SESSION_LOGGER_URL", "").rstrip("/")
API_PREFIX = "/api/v1"
PUBLIC_PREFIX = os.getenv("KARYOTYPE_PUBLIC_PREFIX", "/karyotype")
# Downloads as signed Cloud Storage URLs: "auto" (offered by /links; /files streams), "only" (/files redirects to the
# signed URL), "off". Signing needs Service Account Token Creator of the VM's account on itself.
SIGNED_URLS = os.getenv("KARYOTYPE_SIGNED_URLS", "auto").lower()
SIGNED_URL_SECONDS = max(60, min(_int("KARYOTYPE_SIGNED_URL_SECONDS", 600), 3600))

# "gcs" (default, as on the multi-VM deployment) or "local" (one machine, shared volume).
STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "gcs").lower()
DATA_DIR = Path(os.getenv("KARYOTYPE_DATA_DIR", "/tmp/karyotype_data"))
GCS_BUCKET = os.getenv("GCS_BUCKET", "").strip()          # Karyotype's own bucket; required with "gcs"
GCS_PREFIX = os.getenv("GCS_PREFIX", "karyotype").strip("/")
