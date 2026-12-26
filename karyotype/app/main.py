"""KaryoAI API for TANUH DPI (FastAPI + Celery + Redis).

All routes live under /api/v1 (the load balancer sends https://<platform>/karyotype/... here; a leading /karyotype
is accepted and removed, so it works whether or not the load balancer strips it):

  POST   /api/v1/jobs                   multipart "file" -> 202 {job_id}; 413 over the size or pixel limit, 429 while
                                        KARYOTYPE_MAX_QUEUED jobs are queued or processing
  GET    /api/v1/jobs/{id}              status: queued | processing | complete | error
  GET    /api/v1/jobs/{id}/results      result (?view=full|summary&include_images=true)
  POST   /api/v1/jobs/{id}/corrections  manual corrections -> recomputed result
  GET    /api/v1/jobs/{id}/links/{name} short-lived signed Cloud Storage URL of a download (the private bucket is never
                                        public; KARYOTYPE_SIGNED_URLS=off (default)|auto|only; 404 when off)
  GET    /api/v1/jobs/{id}/files/{name} the same download through the API (with "only": a redirect to the signed URL)
                                        names: result.json | report.docx | draft.docx | report.pdf | karyogram.png
  DELETE /api/v1/jobs/{id}              remove a job and its files now
  GET    /api/v1/health  /status  /stats  /docs    and /metrics

No state is kept in the process: job records are in Redis and files in Cloud Storage (or a shared folder), so any
API replica on any VM can serve any request.  Prototype, not a diagnostic device.
"""
import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Literal, Optional

from common.secrets import load_secrets

load_secrets()

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.openapi.docs import get_swagger_ui_html  # noqa: E402
from fastapi.responses import JSONResponse, Response  # noqa: E402
from pydantic import BaseModel, ConfigDict  # noqa: E402

from common.metrics import instrument_fastapi  # noqa: E402
from common.rate_limit import RateLimitMiddleware, RequestIDMiddleware, register_standard_error_handlers  # noqa: E402
from karyotype import weights  # noqa: E402

from . import config, jobs, state  # noqa: E402
from .auth import require_bearer  # noqa: E402
from .storage import JOB_ID, SigningUnavailable, get_storage  # noqa: E402
from .util import clean, image_pixels, pack, safe_name, summarize, to_json, unpack  # noqa: E402

log = logging.getLogger("karyotype.api")
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
FILES = ("result.json", "report.docx", "draft.docx", "report.pdf", "karyogram.png")
SIGNED_URL_PREFIX = "https://storage.googleapis.com/"      # V4 signed URLs of Cloud Storage; the only redirect target
EXPIRED = "Job not found or expired. Results are kept for a limited time; upload the image again."


def sweep() -> int:
    """Delete the files of jobs whose Redis record has expired or been removed."""
    store, removed = get_storage(), 0
    for job_id, age in store.list_jobs().items():
        if age > config.SWEEP_GRACE_SECONDS and not jobs.exists(job_id):
            store.delete_job(job_id)
            removed += 1
    return removed


def _sweeper():
    while True:
        time.sleep(config.SWEEP_INTERVAL_SECONDS)
        try:
            n = sweep()
            if n:
                log.info("removed the files of %d expired job(s)", n)
        except Exception as exc:
            log.warning("sweep failed (%s)", type(exc).__name__)


@asynccontextmanager
async def lifespan(_app):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
    threading.Thread(target=_sweeper, name="job-sweeper", daemon=True).start()
    yield


app = FastAPI(
    title="KaryoAI API", version=config.API_VERSION, lifespan=lifespan, docs_url=None, redoc_url=None,
    openapi_url=f"{config.API_PREFIX}/openapi.json",
    servers=[{"url": "../.."}],                         # relative to .../api/v1/openapi.json: works directly and under /karyotype/
    description=("AI-assisted chromosome karyotyping of one metaphase image: detection, 24-class classification, "
                 "centromere estimates, putative homologue pairs, a karyogram and **candidate** abnormalities.\n\n"
                 "**AI generated. Not an approved tool. Should not be used for clinical "
                 "judgement.**\n\nSubmit with `POST /api/v1/jobs`, poll `GET /api/v1/jobs/{job_id}`, then read "
                 "`GET /api/v1/jobs/{job_id}/results`. When sign-in is switched on, send a bearer token as "
                 "`Authorization: Bearer <token>`. Upload only de-identified images."))

app.add_middleware(RequestIDMiddleware)
register_standard_error_handlers(app)
app.add_middleware(RateLimitMiddleware, service_name=config.SERVICE, limit=150)
if config.CORS_ORIGINS:
    app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["*"], expose_headers=["Content-Disposition"])
instrument_fastapi(app, service=config.SERVICE)
api = APIRouter(prefix=config.API_PREFIX)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if request.url.path == "/metrics" and request.headers.get("x-forwarded-for"):
        return JSONResponse({"detail": "Not Found"}, status_code=404)   # monitoring scrapes the VM directly
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def jok(obj, status=200):
    return Response(to_json(obj), status_code=status, media_type="application/json")


def _redis_ok() -> bool:
    try:
        return bool(jobs.client().ping())
    except Exception:
        return False


@api.get("/docs", include_in_schema=False)
def docs():
    return get_swagger_ui_html(openapi_url="openapi.json", title="KaryoAI API")


@api.get("/health", tags=["service"])
def health():
    redis_ok, models_ok = _redis_ok(), weights.present()
    body = {"ok": redis_ok and models_ok, "time": jobs.now_iso(), "redis": redis_ok, "models_present": models_ok,
            "version": config.API_VERSION}
    return JSONResponse(body, status_code=200 if body["ok"] else 503)


@api.get("/status", tags=["service"], summary="Pipeline stages and models")
def status():
    out: Dict[str, Any] = {"version": config.API_VERSION, "stages": {}, "limits": {
        "max_upload_mb": config.MAX_UPLOAD_MB, "max_megapixels": config.MAX_MEGAPIXELS,
        "max_queued_jobs": config.MAX_QUEUED, "result_ttl_min": config.JOB_TTL_SECONDS // 60},
        "signed_links": config.SIGNED_URLS != "off"}
    available, error = weights.present(), None
    try:
        from karyotype.PIPELINE import run as pipeline
        out["stages"] = pipeline.status().get("stages", {})
    except Exception:
        log.exception("status() failed")
        available, error = False, "The pipeline could not be loaded (see the server log)."
    if not weights.present():
        error = "Model files are missing on this server."
    out["pipeline"] = {"module": "karyotype.PIPELINE.run", "fake": False, "available": available, "error": error}
    return jok(out)


def _active_jobs() -> int:
    """Jobs that are queued or processing, across all API replicas (records are in Redis)."""
    active = 0
    for k in jobs.client().scan_iter("karyotype:job:*"):
        job = jobs.read(k.rsplit(":", 1)[-1])
        active += bool(job and job.get("status") in ("queued", "processing"))
    return active


@api.get("/stats", tags=["service"])
def stats():
    return {"active_jobs": _active_jobs()}


@api.post("/token", tags=["auth"])
def create_token():
    raise HTTPException(403, "Token generation on this service is disabled.")


def _owner(claims: Dict[str, Any]) -> str:
    return str(claims.get("sub") or "anonymous")


def _job(job_id: str, claims: Dict[str, Any]) -> Dict[str, Any]:
    job = jobs.read(job_id) if JOB_ID.match(job_id) else None
    if not job or job.get("owner") != _owner(claims):   # another user's job looks exactly like a missing one
        raise HTTPException(404, EXPIRED)
    return job


def _complete(job_id: str, claims: Dict[str, Any]) -> Dict[str, Any]:
    job = _job(job_id, claims)
    if job.get("status") == "error":
        raise HTTPException(int(job.get("http_status") or 500), job.get("message") or "The analysis failed.")
    if job.get("status") != "complete":
        raise HTTPException(404, "Results not ready")
    return job


def _stored(job_id: str, name: str) -> bytes:
    blob = get_storage().get(job_id, name)
    if blob is None:
        raise HTTPException(404, EXPIRED)
    return blob


def _payload(job_id: str, result: Dict[str, Any], view: str, include_images: bool):
    if view == "summary":
        return summarize(result, job_id)
    out = dict(result, job_id=job_id, session_id=job_id)
    if not include_images:
        out.pop("images", None)
    return out


def _public(job: Dict[str, Any]) -> Dict[str, Any]:
    return {k: job.get(k) for k in ("job_id", "status", "progress", "message", "http_status", "created_at",
                                    "updated_at")}


@api.post("/jobs", status_code=202, tags=["analysis"], summary="Submit one metaphase image")
def create_job(file: UploadFile = File(...), claims: Dict[str, Any] = Depends(require_bearer)):
    raw = file.file.read(config.MAX_UPLOAD_BYTES + 1)
    if not raw:
        raise HTTPException(400, "The file is empty.")
    if len(raw) > config.MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"File is larger than the {config.MAX_UPLOAD_MB} MB limit.")
    pixels = image_pixels(raw)                      # header only; unreadable files fail later in the worker (415/422)
    if pixels is not None and pixels > config.MAX_PIXELS:
        raise HTTPException(413, f"The image has more than {config.MAX_MEGAPIXELS} megapixels. Upload a smaller image.")
    if not weights.present():
        raise HTTPException(503, "The analysis models are not available on this server.")
    if _active_jobs() >= config.MAX_QUEUED:
        raise HTTPException(429, "The analysis queue is full. Try again in a few minutes.")
    job_id, store = uuid.uuid4().hex, get_storage()
    store.put(job_id, "input", raw)
    try:
        jobs.write(job_id, status="queued", progress=0.0, message="Waiting for a worker", owner=_owner(claims),
                   filename=(file.filename or "upload")[:120], size=len(raw))
        from karyotype.tasks import process_karyotype_job
        process_karyotype_job.apply_async(args=[job_id], task_id=job_id, queue="karyotype")
    except Exception as exc:
        log.exception("could not queue job %s", job_id)
        store.delete_job(job_id)
        raise HTTPException(503, "The processing queue is not available. Try again shortly.") from exc
    return {"job_id": job_id, "status": "queued", "message": "Job accepted"}


@api.get("/jobs/{job_id}", tags=["analysis"], summary="Job status")
def job_status(job_id: str, claims: Dict[str, Any] = Depends(require_bearer)):
    return _public(_job(job_id, claims))


@api.get("/jobs/{job_id}/results", tags=["analysis"], summary="Result of a finished job")
def job_results(job_id: str, view: Literal["full", "summary"] = Query("full"), include_images: bool = Query(False),
                claims: Dict[str, Any] = Depends(require_bearer)):
    _complete(job_id, claims)
    return jok(_payload(job_id, unpack(_stored(job_id, "result.json.gz")), view, include_images))


class Correction(BaseModel):
    model_config = ConfigDict(extra="allow")
    op: Literal["relabel", "pair", "unpair", "delete", "restore", "verify", "unverify"]
    id: Optional[int] = None
    ids: Optional[List[int]] = None
    value: Optional[str] = None


class Corrections(BaseModel):
    corrections: List[Correction]


@api.post("/jobs/{job_id}/corrections", tags=["review"], summary="Apply manual corrections",
          description=("Ops: `relabel` {id, value}, `pair` {ids:[a,b]} (same class), `unpair` {id}, `delete` {id} "
                       "(exclude debris), `restore` {id}, `verify` {id}, `unverify` {id}. Corrections are cumulative; "
                       "pairing, karyogram and candidates are recomputed."))
def corrections(job_id: str, body: Corrections, view: Literal["full", "summary"] = Query("full"),
                include_images: bool = Query(False), claims: Dict[str, Any] = Depends(require_bearer)):
    _complete(job_id, claims)
    if not body.corrections or len(body.corrections) > 200:
        raise HTTPException(400, 'Send {"corrections": [ ... ]} with 1 to 200 corrections.')
    ops = [c.model_dump(exclude_none=True) for c in body.corrections]
    lock = jobs.lock(job_id)
    if not lock.acquire():
        raise HTTPException(409, "Another correction of this job is still running. Try again.")
    try:
        _complete(job_id, claims)
        session = state.load(_stored(job_id, "state.npz"))
        try:
            result = session.apply(ops)
        except ValueError as exc:
            raise HTTPException(400, f"Invalid correction: {exc}") from exc
        store = get_storage()
        store.put(job_id, "state.npz", state.dump(session))
        store.put(job_id, "result.json.gz", pack(result))
        jobs.write(job_id, n_corrections=len(session.corrections))
    finally:
        try:
            lock.release()
        except Exception:                               # the lock timed out; nothing left to release
            pass
    return jok(_payload(job_id, result, view, include_images))


def _render(job_id: str, name: str):
    """(bytes, mime type, file-name suffix, disposition) of one download, built from the stored job."""
    if name == "result.json":
        result = unpack(_stored(job_id, "result.json.gz"))
        result.pop("images", None)
        result["job_id"] = job_id
        return to_json(clean(result), indent=2), "application/json; charset=utf-8", "_karyotype_result.json", "attachment"
    session = state.load(_stored(job_id, "state.npz"))
    if name == "report.docx":
        return session.docx(), DOCX_MIME, "_karyotype_report.docx", "attachment"
    if name == "draft.docx":
        return session.draft_docx(), DOCX_MIME, "_karyotype_draft_report.docx", "attachment"
    if name == "report.pdf":
        return session.pdf(), "application/pdf", "_karyotype_report.pdf", "attachment"
    return session.karyogram_png(), "image/png", "_karyogram.png", "inline"


def _signed(job_id: str, name: str) -> Dict[str, Any]:
    """Store the current version of a download in the private bucket and return a short-lived signed GET URL.

    The URL carries a neutral file name (job id only): the uploaded file name can identify a patient and must not end
    up in URLs, proxy logs or browser history."""
    if config.SIGNED_URLS == "off":
        raise HTTPException(404, "Signed download links are switched off on this server.")
    data, mime, suffix, _how = _render(job_id, name)
    store = get_storage()
    filename = f"karyotype_{job_id[:8]}{suffix}"
    store.put(job_id, name, data)
    try:
        url = store.sign(job_id, name, filename=filename, mime=mime.split(";")[0],
                         seconds=config.SIGNED_URL_SECONDS)
    except SigningUnavailable as exc:
        store.delete(job_id, name)
        raise HTTPException(503, "Signed download links are not available on this server.") from exc
    return {"url": url, "expires_in": config.SIGNED_URL_SECONDS, "filename": filename}


@api.get("/jobs/{job_id}/links/{name}", tags=["downloads"], summary="Signed, short-lived download URL",
         description="Returns `{url, expires_in, filename}`. The URL points to the private bucket and stops working "
                     "after `expires_in` seconds. Names: result.json, report.docx, draft.docx, report.pdf, karyogram.png.")
def job_link(job_id: str, name: str, claims: Dict[str, Any] = Depends(require_bearer)):
    _complete(job_id, claims)
    if name not in FILES:
        raise HTTPException(404, "File not found")
    return jok(_signed(job_id, name))


@api.get("/jobs/{job_id}/files/{name}", tags=["downloads"], summary="result.json, report.docx, draft.docx, report.pdf, karyogram.png")
def job_file(job_id: str, name: str, claims: Dict[str, Any] = Depends(require_bearer)):
    job = _complete(job_id, claims)
    if name not in FILES:
        raise HTTPException(404, "File not found")
    if config.SIGNED_URLS == "only":
        url = _signed(job_id, name)["url"]
        if not url.startswith(SIGNED_URL_PREFIX):          # only ever to the private bucket, never anywhere else
            raise HTTPException(503, "Signed download links are not available on this server.")
        return Response(status_code=307, headers={"Location": url})      # url checked above: private bucket only
    data, mime, suffix, how = _render(job_id, name)
    return Response(data, media_type=mime,
                    headers={"Content-Disposition": f'{how}; filename="{safe_name(job.get("filename"), suffix)}"'})


@api.delete("/jobs/{job_id}", tags=["analysis"], summary="Delete a job and its files now")
def delete_job(job_id: str, claims: Dict[str, Any] = Depends(require_bearer)):
    _job(job_id, claims)
    jobs.delete(job_id)
    get_storage().delete_job(job_id)
    return {"deleted": True}


app.include_router(api)
api_app = app


class StripPrefix:
    """Accept the public path prefix too (https://<platform>/karyotype/api/v1/... -> /api/v1/...), so the service works
    whether or not the load balancer removes it."""

    def __init__(self, inner, prefix: str):
        self.inner, self.prefix = inner, prefix.rstrip("/")

    async def __call__(self, scope, receive, send):
        if self.prefix and scope["type"] in ("http", "websocket"):
            path = scope.get("path", "")
            if path == self.prefix or path.startswith(self.prefix + "/"):
                scope = dict(scope, path=path[len(self.prefix):] or "/")
                raw = scope.get("raw_path")
                if isinstance(raw, bytes) and raw.startswith(self.prefix.encode()):
                    scope["raw_path"] = raw[len(self.prefix):] or b"/"
        await self.inner(scope, receive, send)


app = StripPrefix(api_app, config.PUBLIC_PREFIX)
