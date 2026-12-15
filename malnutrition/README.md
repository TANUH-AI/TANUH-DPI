# Balasuraksha service (child malnutrition screening)

AI-assisted screening of a child's nutritional status from one to four photos (front, right, left, back) and, optionally,
13 clinical measurements. The model predicts one of four classes: Healthy, Underweight, Stunted, Stunted and Underweight,
with class probabilities, a per-view consistency check, flags and a Word report.

**Research prototype. AI generated. Not an approved tool. It must not be used for clinical judgement.** Every result is a
screening flag that needs review by a qualified clinician.

## Pieces

| Path | What it is |
|---|---|
| `server.py` | FastAPI service (port 8080, routes under `/api/v1`): analysis, sessions, downloads, health |
| `v2_model.py`, `clinical_stats.json` | the model: EfficientNet-B2 image encoder (1 to 4 views, mean pooled), 13-input clinical MLP, fusion head. The 26 numbers in `clinical_stats.json` are the training mean and standard deviation of the clinical inputs |
| `weights.py`, `models.sha256` | model file: name, size and SHA-256; download and verification |
| `storage.py` | private-bucket copies of the result and report, and V4 signed URLs |
| `config.py` | every setting, from environment variables (`MAL_*`) |
| `Dockerfile`, `docker-compose.malnutrition.yml`, `.env.example` | the service on its own VM: one API container |
| `ui/` | React web app, built into the frontend image under `/balasuraksha/` and shown in the Balasuraksha tab |
| `tests/` | service tests (tiny synthetic images only, no photos of children) |

```
browser (platform page, /balasuraksha/) -> load balancer /malnutrition/ -> Balasuraksha VM :8080 -> API -> model (CPU)
API -> private bucket: <bucket>/<MAL_GCS_PREFIX>/<session>/result.json, report.docx ; downloads: signed URL or the API
```

The service runs on its **own VM**, not on the platform VMs, and is **not** part of the platform's `docker-compose.yml` /
`docker-compose.prod.yml`. It is one process: the model is loaded once, analyses run one at a time, and results live in
that process's memory. **Run a single instance** (a second instance would not find the first one's sessions).

## What is kept, and where

- The photos and the clinical values are held in process memory only. They are never written to disk or to the bucket:
  uploads are not spooled to disk, and file names are not stored.
- A finished analysis (result and report, **without** the photos or the clinical values) stays in memory for
  `MAL_SESSION_TTL_MIN` minutes (default 60) or until `DELETE`. With `MAL_STORAGE_BACKEND=gcs` the same two files are
  copied to a private bucket so that they can be downloaded by signed URL; they are deleted with the session, and the
  bucket's own lifecycle rule (delete `JOBS/` after 1 day) is the safety net.
- Logs carry a short hashed tag only: no file names, no session ids, no values. The access log is off.

## API

Base path behind the platform: `/malnutrition/api/v1` (a leading `/malnutrition` is accepted and removed by the service,
so it works whether or not the load balancer strips it).

| Method | Path | |
|---|---|---|
| POST | `/api/v1/analyze` | multipart fields `front`, `right`, `left`, `back` (at least one) and optional `clinical` (JSON, 13 numbers). 200 with the result and a `session_id`; 400 no image or bad values; 413 over the size or pixel limit; 415 unsupported type; 422 not a readable image; 429 busy; 503 models unavailable |
| GET | `/api/v1/sessions/{id}/result.json`, `/report.docx` | the downloads, streamed by the API (404 with `MAL_SIGNED_URLS=only`) |
| GET | `/api/v1/sessions/{id}/links` | `{result_json, report_docx, expires_in}`: V4 signed URLs to the private bucket; 404 while `MAL_SIGNED_URLS=off` (the default), 503 if this server cannot sign |
| DELETE | `/api/v1/sessions/{id}` | remove now, with the bucket copies |
| GET | `/api/v1/health`, `/api/v1/status` | open |

Signed URLs carry a neutral file name and expire after `MAL_SIGNED_URL_SECONDS` (default 600). The documents never contain
the photos or the clinical values.

Sign-in is **not** set up yet: the API is open to anyone who can reach it, so it is limited. At most one analysis runs at
a time and `MAL_MAX_QUEUED` more may wait (default 4; further requests get 429). Photos up to `MAL_MAX_UPLOAD_MB` (25)
and `MAL_MAX_MEGAPIXELS` (50) megapixels, checked from the file header before any pixel is decoded (larger ones get 413).
Only JPEG, PNG, BMP and WebP are read. The web app asks for synthetic or de-identified images only. With
`MAL_API_KEYS` set, every call needs the `X-API-Key` header; leave it empty until the platform's authentication model is
agreed. The service issues no tokens.

## Configuration (`.env`, non-secret values)

| Variable | Default | |
|---|---|---|
| `MAL_MODELS_URI` | | `gs://bucket/prefix` of the model file; downloaded and hash-checked at start |
| `MAL_MODELS_DIR` | `/models` in the image | where the model file is kept (a volume) |
| `MAL_STORAGE_BACKEND` | `local` | `gcs` for result copies in a private bucket; `local` keeps nothing outside memory |
| `MAL_GCS_BUCKET`, `MAL_GCS_PREFIX` | (required with `gcs`), `JOBS` | this service's own private bucket, never a platform bucket |
| `MAL_SIGNED_URLS` | `off` | `off`, `auto` or `only`; anything but `off` needs `gcs` and Token Creator (below) |
| `MAL_SIGNED_URL_SECONDS` | `600` | 60 to 3600 |
| `MAL_SESSION_TTL_MIN`, `MAL_MAX_SESSIONS` | `60`, `20` | how long and how many results are kept |
| `MAL_MAX_UPLOAD_MB`, `MAL_MAX_MEGAPIXELS` | `25`, `50` | per photo |
| `MAL_MAX_QUEUED`, `MAL_QUEUE_WAIT_S`, `MAL_MAX_CONCURRENT` | `4`, `60`, `1` | analyses waiting behind the running one, how long a request waits, and how many run at once |
| `MAL_API_KEYS` | empty | comma separated keys for `X-API-Key`; empty = open API |
| `MAL_CORS_ORIGINS` | empty | same origin only |
| `MAL_ENABLE_DOCS` | `false` | interactive docs (`/api/v1/docs`) |
| `MAL_ROOT_PATH` | empty | path prefix to remove, `/malnutrition` behind the platform |
| `MAL_PORT`, `MAL_BIND`, `MAL_LOG_DRIVER`, `MAL_MEM` | `8080`, `0.0.0.0`, `json-file`, `4g` | compose settings |

## Model file

The model file is not in git and not in the image. `models.sha256` lists its name, size and SHA-256. At start the service
downloads it from `MAL_MODELS_URI` if it is missing or wrong, checks the hash, and refuses a file that does not match
(`/api/v1/health` then shows `models_present: false` and analyses return 503). The file is read with
`torch.load(weights_only=True)`.

## Deploy on the VM

```bash
cd malnutrition
cp .env.example .env            # fill in the bucket names; no secrets
docker compose -f docker-compose.malnutrition.yml up -d --build
curl -s localhost:8080/api/v1/health
```

Prerequisites (the platform team): a private bucket with the model file under `MODELS/` and a lifecycle rule that deletes
`JOBS/` after one day; the VM's service account with `roles/storage.objectAdmin` on that bucket only. For signed URLs,
`roles/iam.serviceAccountTokenCreator` for the account on itself; then set `MAL_SIGNED_URLS=only` (or `auto`) and
check that `GET /api/v1/sessions/<id>/links` answers 200.

## Tests

```bash
pip install -r malnutrition/requirements-dev.txt
python -m pytest malnutrition/tests -q
```

The tests run the real model on tiny synthetic images and use a fake bucket: no cloud access and no real images. They
cover the analysis flow, downloads without photos or clinical values, upload and pixel limits, bad files, the API key,
the path prefix, signed URLs, expiry, log content, and the model file check.

## Third-party licences

Read from the built image (`importlib.metadata`). The repository is Apache-2.0.

- No AGPL or GPL package is installed.
- PyTorch, torchvision, NumPy: BSD-3-Clause. timm, google-cloud-storage and the other Google client libraries,
  huggingface_hub, requests, python-multipart: Apache-2.0.
- FastAPI, Starlette, uvicorn, pydantic, python-docx, lxml and most of the rest: MIT or BSD.
- certifi and tqdm: MPL-2.0 (tqdm is MPL-2.0 AND MIT). Pillow: MIT-CMU (HPND).
- The model file is the project's own trained weights; it is not distributed with this repository.
