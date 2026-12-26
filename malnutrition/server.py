"""Child Malnutrition screening API (prototype, CPU only).

Run locally:   cd malnutrition && python server.py 8000
In a container:                      uvicorn server:app --host 0.0.0.0 --port 8080 --no-access-log

Endpoints (/api/v1):
  GET  health | status
  POST analyze                     multipart: front/right/left/back (any subset), clinical (optional JSON, 13 inputs)
  GET  sessions/{id}/links         short-lived signed download URLs (MAL_SIGNED_URLS=auto|only)
  GET  sessions/{id}/result.json | report.docx      (404 when MAL_SIGNED_URLS=only)
  DELETE sessions/{id}

Data handling: photos are decoded in memory and never written to disk or to a bucket (multipart uploads are kept in
memory too). Results live in process memory for MAL_SESSION_TTL_MIN minutes. Downloads contain neither photos nor the
clinical values. No file name, photo, clinical value or session id is logged.
"""
import base64
import hashlib
import hmac
import io
import json
import logging
import math
import os
import sys
import threading
import time
import uuid
import warnings
from collections import OrderedDict

warnings.filterwarnings("ignore", category=UserWarning)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from PIL import Image, ImageOps
from starlette.formparsers import MultiPartParser

import config
import storage as storage_mod
import v2_model as v2m
import weights

log = logging.getLogger("mal")
MODEL_ID = "v2"
VIEWS = ["Front", "Right", "Left", "Back"]
ALLOWED_FORMATS = {"JPEG", "PNG", "BMP", "WEBP"}
MAX_BYTES = config.MAX_UPLOAD_MB * 1048576
MAX_BODY = 4 * MAX_BYTES + (1 << 20)                  # four photos plus form fields
Image.MAX_IMAGE_PIXELS = config.MAX_MEGAPIXELS * 2_000_000   # PIL's own bomb guard; ours is the header check below

# Keep multipart uploads in memory: Starlette would otherwise spool anything above 1 MB to a temp file on disk.
MultiPartParser.spool_max_size = MAX_BYTES + (1 << 20)
MultiPartParser.max_part_size = MAX_BYTES + (1 << 20)

_run_slots = threading.BoundedSemaphore(config.MAX_CONCURRENT)
_inflight = 0
_inflight_lock = threading.Lock()
_sessions: "OrderedDict[str, dict]" = OrderedDict()
_sessions_lock = threading.Lock()
_models: dict = {}
_load_error = ""
_storage = None


def _sid_tag(sid: str) -> str:
    """A short non-reversible tag for logs, so a log line cannot be used to fetch a result."""
    return hashlib.sha256(sid.encode()).hexdigest()[:8]


# ------------------------------------------------------------------ models and storage
def load_models():
    global _load_error, _storage
    try:
        _models["v2"] = v2m.load_model()
        _models["v2_stats"] = v2m.clinical_stats()
        _models["sha"] = {"v2": weights.digest(weights.MODELS / v2m.WEIGHTS_NAME)}
        if config.STORAGE_BACKEND == "gcs":
            if not config.GCS_BUCKET:
                raise RuntimeError("MAL_GCS_BUCKET is not set")
            _storage = storage_mod.GCSStorage(config.GCS_BUCKET, config.GCS_PREFIX)
    except Exception as e:                                # reported by /status as a code only; analyses answer 503
        _load_error = type(e).__name__
        log.error("start-up failed: %s", type(e).__name__)


def _sweeper():
    while True:
        time.sleep(60)
        try:
            _expire()
            if _storage is not None:
                for sid, age in _storage.list_sessions().items():
                    if age > config.SESSION_TTL_S:
                        _storage.delete_session(sid)
        except Exception as e:
            log.warning("sweep failed: %s", type(e).__name__)


def _expire():
    now = time.time()
    with _sessions_lock:
        dead = [k for k, v in _sessions.items() if now - v["t"] > config.SESSION_TTL_S]
        while len(_sessions) - len(dead) > config.MAX_SESSIONS:
            for k in _sessions:
                if k not in dead:
                    dead.append(k)
                    break
        for k in dead:
            _sessions.pop(k, None)
    if _storage is not None:
        for k in dead:
            try:
                _storage.delete_session(k)
            except Exception as e:
                log.warning("could not delete stored copies: %s", type(e).__name__)


# ------------------------------------------------------------------ app and middleware
app = FastAPI(title="Child Malnutrition screening API", version="1.0.0",
              docs_url="/docs" if config.ENABLE_DOCS else None, redoc_url=None,
              openapi_url="/openapi.json" if config.ENABLE_DOCS else None)


@app.on_event("startup")
def _startup():
    load_models()
    threading.Thread(target=_sweeper, daemon=True, name="sweeper").start()


class Guard:
    """Pure ASGI wrapper: strips an optional path prefix, refuses oversize request bodies before they are parsed, and
    admits an analysis (or answers 429 when the server is busy) BEFORE any of the upload is read, so many parallel large
    uploads cannot fill the memory limit."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        path = scope.get("path", "")
        rp = config.ROOT_PATH
        if rp and (path == rp or path.startswith(rp + "/")):
            scope = dict(scope, path=path[len(rp):] or "/")
        declared = dict(scope.get("headers", [])).get(b"content-length")
        if declared is not None:
            try:
                too_big = int(declared) > MAX_BODY
            except ValueError:
                too_big = True
            if too_big:
                return await _reject(send, 413, "The upload is too large.")
        admitted = False
        if scope.get("method") == "POST" and scope.get("path") == "/api/v1/analyze" and _key_present(scope):
            if not _admit():
                return await _reject(send, 429, "The server is busy. Please try again in a minute.")
            admitted = True
        try:
            await self._guarded(scope, receive, send)
        finally:
            if admitted:
                _leave()

    async def _guarded(self, scope, receive, send):
        seen = 0
        refused = False
        started = False

        async def counted():
            nonlocal seen, refused
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > MAX_BODY:
                    refused = True
                    return {"type": "http.disconnect"}          # stop reading; the response below says why
            return msg

        async def guarded_send(msg):
            nonlocal started
            if refused:
                if msg["type"] == "http.response.start" and not started:
                    started = True
                    await _reject(send, 413, "The upload is too large.")
                return
            started = started or msg["type"] == "http.response.start"
            await send(msg)

        try:
            await self.inner(scope, counted, guarded_send)
        except Exception:
            if not (refused and not started):
                raise
        if refused and not started:
            await _reject(send, 413, "The upload is too large.")


def _key_present(scope) -> bool:
    """With API keys configured, a request without a valid key is not admitted: the app answers 401 without reading it."""
    if not config.API_KEYS:
        return True
    key = dict(scope.get("headers", [])).get(b"x-api-key", b"")
    return any(hmac.compare_digest(key, k.encode()) for k in config.API_KEYS)


async def _reject(send, status, message):
    body = json.dumps({"error": message}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            (b"cache-control", b"no-store"), (b"connection", b"close")]})
    await send({"type": "http.response.body", "body": body})


if config.CORS_ORIGINS:
    app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
                       allow_headers=["X-API-Key", "Content-Type"], expose_headers=["Content-Disposition"], max_age=600)


@app.middleware("http")
async def security(request: Request, call_next):
    path = request.url.path
    if config.API_KEYS and path.startswith("/api/v1") and path != "/api/v1/health" and request.method != "OPTIONS":
        key = request.headers.get("x-api-key", "")
        if not any(hmac.compare_digest(key.encode(), k.encode()) for k in config.API_KEYS):
            return JSONResponse({"error": "Missing or invalid API key. Send it in the X-API-Key header."}, 401,
                                headers={"Cache-Control": "no-store"})
    resp = await call_next(request)
    h = resp.headers
    h.setdefault("Cache-Control", "no-store")
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "no-referrer"
    h["X-Frame-Options"] = "DENY"
    h["Cross-Origin-Resource-Policy"] = "same-site"
    if not config.ENABLE_DOCS:
        h["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    if "server" in h:
        del h["server"]
    return resp


def err(status, msg, headers=None):
    return JSONResponse({"error": msg}, status_code=status, headers=headers)


@app.exception_handler(HTTPException)
async def _http_exc(_: Request, e: HTTPException):
    return err(e.status_code, str(e.detail), getattr(e, "headers", None))


@app.exception_handler(RequestValidationError)
async def _validation(_: Request, e: RequestValidationError):
    return err(422, "The request is not valid.")            # never echo submitted values back


@app.exception_handler(Exception)
async def _unexpected(_: Request, e: Exception):
    log.error("unexpected error: %s", type(e).__name__)
    return err(500, "Something went wrong on the server.")


# ------------------------------------------------------------------ status
MODEL_INFO = {
    "v2": {"id": "v2", "name": "4-class model: images + clinical", "kind": "4-class", "classes": v2m.CLASS_NAMES,
           "arch": "EfficientNet-B2 (256-d per view, mean pooled) + clinical MLP (13 inputs) + fusion head"},
}


def _stages():
    ok = "ready" if MODEL_ID in _models else "error"
    return {"v2": {"mode": "trained", "state": ok, "model": MODEL_INFO["v2"]["arch"],
                   "weights_sha256": _models.get("sha", {}).get("v2"),
                   "note": "Uses clinical inputs when supplied; with zeros the output is image-only and weak."}}


@app.get("/api/v1/health")
def health():
    return {"ok": True, "models_present": MODEL_ID in _models}


@app.get("/api/v1/status")
def status():
    stats = _models.get("v2_stats")
    return {"pipeline": {"available": not _load_error and MODEL_ID in _models, "fake": False, "error": _load_error},
            "stages": _stages(), "models": list(MODEL_INFO.values()), "clinical_columns": v2m.CLINICAL_COLS,
            "clinical_means": {k: round(float(v), 2) for k, v in stats[0].items()} if stats else {},
            "downloads": {"mode": config.SIGNED_URLS, "link_seconds": config.SIGNED_URL_SECONDS},
            "limits": {"max_upload_mb": config.MAX_UPLOAD_MB, "max_megapixels": config.MAX_MEGAPIXELS, "views": VIEWS,
                       "session_ttl_min": config.SESSION_TTL_S // 60, "auth_required": bool(config.API_KEYS)}}


# ------------------------------------------------------------------ analysis
def _decode(raw: bytes) -> Image.Image:
    """Whitelisted formats only; the size is read from the header and checked before any pixel is decoded."""
    try:
        im = Image.open(io.BytesIO(raw))
        if im.format not in ALLOWED_FORMATS:
            raise HTTPException(415, "Only JPG, PNG, BMP and WebP photos are accepted.")
        w, h = im.size
        if w * h > config.MAX_MEGAPIXELS * 1_000_000:
            raise HTTPException(413, f"A photo is larger than {config.MAX_MEGAPIXELS} megapixels.")
        if min(w, h) < 16:
            raise HTTPException(422, "A photo is too small to analyse.")
        im.load()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "One of the files is not a readable image.")
    return ImageOps.exif_transpose(im).convert("RGB")


def _data_url(im: Image.Image, side=560) -> str:
    t = im.copy()
    t.thumbnail((side, side))
    b = io.BytesIO()
    t.save(b, "JPEG", quality=82)                         # re-encoded: no EXIF / GPS survives
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def _parse_clinical(text):
    if not text:
        return None
    try:
        d = json.loads(text)
        if not isinstance(d, dict) or not d or set(d) - set(v2m.CLINICAL_COLS):
            raise ValueError
        vals = {c: float(d[c]) for c in v2m.CLINICAL_COLS if c in d}
    except Exception:
        raise HTTPException(400, f"clinical must be JSON with numeric values for some of: {', '.join(v2m.CLINICAL_COLS)}.")
    if any(not math.isfinite(v) or abs(v) > 1e6 for v in vals.values()):
        raise HTTPException(400, "clinical values must be finite numbers of reasonable size.")
    return vals


def _fill_clinical(given):
    """Complete a partial set of clinical values: BMI from height and weight, everything else the training average."""
    if not given:
        return None, None
    mean = _models["v2_stats"][0]
    vals, src = {}, {}
    for c in v2m.CLINICAL_COLS:
        if c in given:
            vals[c], src[c] = given[c], "entered"
        elif c == "BMI" and given.get("Height", 0) > 0 and given.get("Weight", 0) > 0:
            vals[c], src[c] = round(given["Weight"] / (given["Height"] / 100) ** 2, 2), "calculated"
        else:
            vals[c], src[c] = round(float(mean[c]), 2), "average"
    return vals, src


def _run_v2(images, clin):
    m = _models["v2"]
    t = v2m.normalise(clin, _models["v2_stats"]) if clin else None
    probs = v2m.predict(m, images, t)
    per_view = [v2m.predict(m, [im], t) for im in images]
    return probs, per_view


def _analyze(named, clin, src=None):
    names = [n for n, _ in named]
    images = [im for _, im in named]
    t0 = time.time()
    if not _run_slots.acquire(timeout=config.QUEUE_WAIT_S):
        raise HTTPException(503, "The server is busy. Please try again in a minute.", )
    try:
        probs, per_view = _run_v2(images, clin)
    finally:
        _run_slots.release()
    info = MODEL_INFO[MODEL_ID]
    classes = info["classes"]
    top = int(probs.argmax())
    pv = []
    for n, p in zip(names, per_view):
        k = int(p.argmax())
        pv.append({"view": n, "label": classes[k], "class_index": k, "confidence": float(p[k]),
                   "probabilities": [float(x) for x in p]})
    flags, lim = [], []
    if len(images) < 4:
        flags.append(f"Only {len(images)} of 4 views supplied; image features are averaged over those views only.")
    if len({v["class_index"] for v in pv}) > 1 and len(pv) > 1:
        flags.append("The views disagree: " + ", ".join(f"{v['view']} = {v['label']}" for v in pv) + ".")
    if not clin:
        flags.append("Clinical inputs were not provided (zeros = the training average). The model leans heavily on its clinical "
                     "inputs, so this image-only output is weak.")
    else:
        avg = [c for c, v in src.items() if v == "average"]
        if avg:
            flags.append(f"{len(avg)} of {len(src)} clinical inputs were not given and were set to the training average: {', '.join(avg)}.")
        if any(src.get(c) == "entered" for c in ("wasting_underweight", "stunting", "target_bmi", "target_bmizscore")):
            flags.append("The flag inputs are derived from the same measurements that define the labels; "
                         "with them filled in the result largely restates them rather than reading the photos.")
    lim += ["Screening aid only: a flag means refer for assessment by a qualified clinician, never a diagnosis.",
            "Trained on AnthroVision; not validated on other populations, cameras or poses.",
            "Class order and the 'Stunted and Underweight' label follow the training CSV; no clinician has verified model outputs."]
    return {
        "schema": "malnutrition-result/1.0",
        "model": info,
        "inputs": {"views": names, "n_views": len(names), "clinical": "provided" if clin else "zeros",
                   "clinical_values": clin, "clinical_sources": src},
        "prediction": {"label": classes[top], "class_index": top, "confidence": float(probs[top]), "flagged": top != 0,
                       "probabilities": [{"label": c, "p": float(p)} for c, p in zip(classes, probs)]},
        "per_view": pv,
        "flags": flags,
        "limitations": lim,
        "qc": {"views_used": len(names), "views_agree": len({v["class_index"] for v in pv}) == 1,
               "mean_view_confidence": float(sum(v["confidence"] for v in pv) / len(pv)), "seconds": round(time.time() - t0, 2)},
        "stages": _stages(),
        "images": {n: _data_url(im) for n, im in named},
    }


def _admit():
    global _inflight
    with _inflight_lock:
        if _inflight >= config.MAX_CONCURRENT + config.MAX_QUEUED:
            return False
        _inflight += 1
        return True


def _leave():
    global _inflight
    with _inflight_lock:
        _inflight -= 1


@app.post("/api/v1/analyze")
async def analyze(clinical: str = Form("", max_length=4000), front: UploadFile = File(None),
                  right: UploadFile = File(None), left: UploadFile = File(None), back: UploadFile = File(None)):
    if _load_error or MODEL_ID not in _models:
        raise HTTPException(503, "The model is not available on this server.")
    named = []
    for name, up in zip(VIEWS, (front, right, left, back)):
        if up is None or not up.filename:
            continue
        raw = await up.read(MAX_BYTES + 1)
        if not raw:
            raise HTTPException(400, f"The {name} file is empty.")
        if len(raw) > MAX_BYTES:
            raise HTTPException(413, f"The {name} file is larger than the {config.MAX_UPLOAD_MB} MB limit.")
        named.append((name, _decode(raw)))
        del raw
    if not named:
        raise HTTPException(400, "Upload at least one image (front, right, left or back).")
    clin, src = _fill_clinical(_parse_clinical(clinical))
    try:
        result = await run_in_threadpool(_analyze, named, clin, src)
    finally:
        named.clear()
    sid = uuid.uuid4().hex
    result["session_id"] = sid
    result["created_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if _storage is not None:
        try:
            await run_in_threadpool(_store_copies, sid, result)
        except Exception as e:
            log.error("could not store result copies: %s", type(e).__name__)
            if config.SIGNED_URLS == "only":
                raise HTTPException(503, "The result could not be stored for download. Please try again.")
    with _sessions_lock:
        _sessions[sid] = {"t": time.time(), "result": _kept(result)}
    _expire()
    log.info("analysis done tag=%s views=%d seconds=%s", _sid_tag(sid), len(result["inputs"]["views"]), result["qc"]["seconds"])
    return result


# ------------------------------------------------------------------ downloads
def _session(sid):
    with _sessions_lock:
        s = _sessions.get(sid) if storage_mod.SESSION_ID.match(sid or "") else None
    if not s or time.time() - s["t"] > config.SESSION_TTL_S:
        raise HTTPException(404, "This session has expired or does not exist. Run the analysis again.")
    return s["result"]


def _kept(r) -> dict:
    """What stays in memory after the first response: the result without the photo thumbnails and the clinical values.
    Nothing serves them again, and the downloads never contain them."""
    out = {k: v for k, v in r.items() if k != "images"}
    out["inputs"] = {k: v for k, v in r["inputs"].items() if k != "clinical_values"}
    return out


def _result_json_bytes(r) -> bytes:
    """The downloadable result: no photos and no clinical values."""
    return json.dumps(_kept(r), indent=2).encode()


def _report_docx_bytes(r) -> bytes:
    from docx import Document
    p = r["prediction"]
    d = Document()
    d.add_heading("Child malnutrition screening report", 1)
    d.add_paragraph("Prototype. Not a diagnostic device. A flag means 'refer for assessment by a qualified clinician'.")
    d.add_heading("Result", 2)
    t = d.add_table(rows=0, cols=2)
    t.style = "Light Grid Accent 1"
    for k, v in [("Model", r["model"]["name"]), ("Result", p["label"]), ("Confidence", f"{p['confidence']:.1%}"),
                 ("Views used", ", ".join(r["inputs"]["views"])), ("Clinical inputs", r["inputs"]["clinical"]),
                 ("Created", r["created_at"])]:
        c = t.add_row().cells
        c[0].text, c[1].text = k, str(v)
    d.add_heading("Class probabilities", 2)
    for x in p["probabilities"]:
        d.add_paragraph(f"{x['label']}: {x['p']:.1%}", style="List Bullet")
    d.add_heading("Per view", 2)
    t = d.add_table(rows=1, cols=3)
    t.style = "Light Grid Accent 1"
    for i, h in enumerate(["View", "Label", "Confidence"]):
        t.rows[0].cells[i].text = h
    for v in r["per_view"]:
        c = t.add_row().cells
        c[0].text, c[1].text, c[2].text = v["view"], v["label"], f"{v['confidence']:.1%}"
    d.add_heading("Flags", 2)
    for f in r["flags"]:
        d.add_paragraph(f, style="List Bullet")
    d.add_heading("Limitations", 2)
    for f in r["limitations"]:
        d.add_paragraph(f, style="List Bullet")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _draft_docx_bytes(r) -> bytes:
    """Editable draft for the clinician: blank child and measurement fields, the AI result, sign-off lines."""
    from docx import Document
    from docx.shared import RGBColor
    orange, blank = RGBColor(0xC2, 0x41, 0x0C), "[to be completed]"
    p = r["prediction"]
    d = Document()

    def form(rows):
        t = d.add_table(rows=0, cols=2)
        t.style = "Table Grid"
        for k, v in rows:
            c = t.add_row().cells
            c[0].text = k
            if v is None:
                c[1].paragraphs[0].add_run(blank).font.color.rgb = orange
            else:
                c[1].text = str(v)

    def to_fill(label):
        para = d.add_paragraph()
        para.add_run(label).bold = True
        para.add_run(blank).font.color.rgb = orange

    d.add_heading("Child nutrition screening report (DRAFT)", 1)
    d.add_paragraph().add_run(
        "DRAFT. Prepared automatically from an AI screening as a starting point. It must be reviewed, completed and "
        f"signed by a qualified clinician before use. Fields marked {blank} are for the clinician.").font.color.rgb = orange
    d.add_heading("1. Child details", 2)
    form([("Name", None), ("Child ID", None), ("Date of birth / age", None), ("Sex", None), ("Centre / place", None),
          ("Date of assessment", None)])
    d.add_heading("2. Measurements", 2)
    form([("Height / length (cm)", None), ("Weight (kg)", None), ("MUAC (cm)", None), ("Head circumference (cm)", None),
          ("Weight-for-age z-score", None), ("Height-for-age z-score", None)])
    src = r["inputs"].get("clinical_sources") or {}
    given = ", ".join(k for k, v in src.items() if v == "entered") or "none"
    d.add_heading("3. AI screening result", 2)
    form([("Screening result", f"{p['label']} (screening flag, not a diagnosis)"), ("Confidence", f"{p['confidence']:.1%}"),
          ("Photos used", ", ".join(r["inputs"]["views"])), ("Measurements given to the AI", given)])
    d.add_paragraph("Class probabilities: " + ", ".join(f"{x['label']} {x['p']:.1%}" for x in p["probabilities"]) + ".")
    d.add_heading("4. Clinical assessment", 2)
    to_fill("Clinician's classification: ")
    to_fill("Notes: ")
    d.add_heading("5. Recommendation", 2)
    if p["flagged"]:
        d.add_paragraph("Suggested: refer for a full anthropometric assessment (weight, height or length, MUAC) by a "
                        "qualified clinician.")
    else:
        d.add_paragraph("Suggested: no referral indicated by the screening; continue routine growth monitoring. A "
                        "result that is not flagged does not rule out malnutrition.")
    to_fill("Recommendation: ")
    d.add_heading("Sign-off", 2)
    form([("Assessed by (name, signature, date)", None), ("Reviewed by (name, signature, date)", None)])
    d.add_heading("Notes from the screening tool", 2)
    for f in r["flags"] + r["limitations"]:
        d.add_paragraph(f, style="List Bullet")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _store_copies(sid, r):
    _storage.put(sid, "result.json", _result_json_bytes(r))
    _storage.put(sid, "report.docx", _report_docx_bytes(r))


def _file_response(data: bytes, name: str):
    return Response(data, media_type=storage_mod.MIME[name],
                    headers={"Content-Disposition": f'attachment; filename="{storage_mod.DOWNLOAD_NAME[name]}"'})


def _stream(sid, name):
    if config.SIGNED_URLS == "only":
        raise HTTPException(404, "Not found.")              # downloads are by signed link only
    r = _session(sid)
    build = {"result.json": _result_json_bytes, "report.docx": _report_docx_bytes, "draft.docx": _draft_docx_bytes}[name]
    return _file_response(build(r), name)


@app.get("/api/v1/sessions/{sid}/links")
def links(sid: str):
    if config.SIGNED_URLS == "off" or _storage is None:
        raise HTTPException(404, "Not found.")
    _session(sid)
    try:
        urls = {n.replace(".", "_"): _storage.sign(sid, n, config.SIGNED_URL_SECONDS) for n in storage_mod.NAMES}
    except storage_mod.SigningUnavailable:
        raise HTTPException(503, "Download links are not available right now.")
    return {**urls, "expires_in": config.SIGNED_URL_SECONDS}


@app.get("/api/v1/sessions/{sid}/result.json")
def result_json(sid: str):
    return _stream(sid, "result.json")


@app.get("/api/v1/sessions/{sid}/report.docx")
def report_docx(sid: str):
    return _stream(sid, "report.docx")


@app.get("/api/v1/sessions/{sid}/draft.docx")
def draft_docx(sid: str):
    return _stream(sid, "draft.docx")


@app.delete("/api/v1/sessions/{sid}")
def delete_session(sid: str):
    if storage_mod.SESSION_ID.match(sid or ""):
        with _sessions_lock:
            _sessions.pop(sid, None)
        if _storage is not None:
            try:
                _storage.delete_session(sid)
            except Exception as e:
                log.warning("could not delete stored copies: %s", type(e).__name__)
    return {"deleted": True}


# The wrapper goes outermost so the body limit applies before anything reads the request.
app = Guard(app)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    host = os.environ.get("MAL_HOST", "127.0.0.1")
    uvicorn.run(app, host=host, port=int(sys.argv[1]) if len(sys.argv) > 1 else 8000,
                log_level="info", access_log=False, server_header=False)
