"""All settings come from environment variables (MAL_*), with safe defaults. No secret is ever read from a file in git."""
import os


def _int(name, default, lo=None, hi=None):
    try:
        v = int(os.environ.get(name, default))
    except ValueError:
        v = default
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def _list(name, default=""):
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


MAX_UPLOAD_MB = _int("MAL_MAX_UPLOAD_MB", 25, 1, 100)              # per photo
MAX_MEGAPIXELS = _int("MAL_MAX_MEGAPIXELS", 50, 1, 200)             # read from the image header before decoding
MAX_SESSIONS = _int("MAL_MAX_SESSIONS", 20, 1, 1000)               # results kept in memory
SESSION_TTL_S = _int("MAL_SESSION_TTL_MIN", 60, 1, 24 * 60) * 60    # and for how long
MAX_QUEUED = _int("MAL_MAX_QUEUED", 4, 0, 100)                      # analyses waiting behind the running one
QUEUE_WAIT_S = _int("MAL_QUEUE_WAIT_S", 60, 1, 600)
MAX_CONCURRENT = _int("MAL_MAX_CONCURRENT", 1, 1, 8)

# Access: empty = open (local development only). Several keys allowed (comma separated); X-API-Key header.
API_KEYS = set(_list("MAL_API_KEYS"))
# Cross-origin callers (a website calling the API from a browser). Empty = same origin only.
CORS_ORIGINS = _list("MAL_CORS_ORIGINS")
ENABLE_DOCS = os.environ.get("MAL_ENABLE_DOCS", "false").lower() in ("1", "true", "yes")
ROOT_PATH = os.environ.get("MAL_ROOT_PATH", "").rstrip("/")         # e.g. /malnutrition when served under a path

# Model files: the MAL_MODELS_DIR volume (/models in the image). Missing files are downloaded from gs://bucket/prefix and hash-checked.
MODELS_URI = os.environ.get("MAL_MODELS_URI", "").strip()
MODELS_DIR = os.environ.get("MAL_MODELS_DIR", "").strip()

# Result copies (result.json, report.docx) for download. local = nothing is stored outside process memory.
# gcs = a private bucket (<GCS_PREFIX>/<session>/<name>), swept after the TTL; bucket lifecycle is the safety net.
STORAGE_BACKEND = os.environ.get("MAL_STORAGE_BACKEND", "local").lower()
GCS_BUCKET = os.environ.get("MAL_GCS_BUCKET", "").strip()
GCS_PREFIX = os.environ.get("MAL_GCS_PREFIX", "JOBS").strip("/")
# Downloads as short-lived V4 signed URLs: off | auto | only.
#   off  : the API streams the files itself.   auto : signed URLs when the bucket can sign, else the API streams.
#   only : signed URLs only; the API never streams a file (needs gcs and Token Creator on the service's own account).
SIGNED_URLS = os.environ.get("MAL_SIGNED_URLS", "off").lower()
SIGNED_URL_SECONDS = _int("MAL_SIGNED_URL_SECONDS", 600, 60, 3600)

if SIGNED_URLS not in ("off", "auto", "only"):
    raise SystemExit("MAL_SIGNED_URLS must be off, auto or only")
if STORAGE_BACKEND not in ("local", "gcs"):
    raise SystemExit("MAL_STORAGE_BACKEND must be local or gcs")
if SIGNED_URLS != "off" and STORAGE_BACKEND != "gcs":
    raise SystemExit("MAL_SIGNED_URLS needs MAL_STORAGE_BACKEND=gcs")
