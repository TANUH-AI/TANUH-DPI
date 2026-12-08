# KaryoAI service (chromosome karyotyping)

AI-assisted karyotyping of one metaphase image: chromosome detection, instance masks, 24-class classification,
centromere and length estimates, putative homologue pairs, karyogram, **candidate** abnormalities, manual review and a
Word / PDF report.

**Research prototype. AI generated. Not an approved tool. It must not be used for clinical judgement.**

## Pieces

| Path | What it is |
|---|---|
| `app/` | FastAPI service (port 8080, routes under `/api/v1`): jobs, auth, storage, review corrections, downloads |
| `tasks.py`, `celery_app.py` | Celery worker on queue `karyotype` |
| `PIPELINE/` | the analysis pipeline (CPU PyTorch) |
| `weights.py`, `models.sha256` | model files: list, hashes, download |
| `docker-compose.karyotype.yml`, `.env.example` | the service on its own VM: API, worker, Redis |
| `ui/` | React web app, built into the frontend image under `/karyoai/` and shown in the KaryoAI tab |
| `tests/` | service tests (drawn synthetic images only) |

```
browser (platform page, /karyoai/) -> load balancer /karyotype/ -> Karyotype VM :8080 -> API -> Redis job record
                                                                        -> queue "karyotype" -> worker -> pipeline
API and worker -> private bucket: <bucket>/<GCS_PREFIX>/<job_id>/ ; downloads leave it only as short-lived signed URLs
```

The service runs on its **own VM**, not on the platform VMs, and is **not** part of the platform's
`docker-compose.yml` / `docker-compose.prod.yml`. The API keeps nothing in memory. A finished job is saved as
`state.npz` (arrays and JSON, no pickle) plus `result.json.gz`; corrections reload it and recompute pairing, karyogram
and findings without running the networks again.

## API

Base path behind the platform: `/karyotype/api/v1` (a leading `/karyotype` is accepted and removed by the service, so
it works whether or not the load balancer strips it). Interactive reference: `/karyotype/api/v1/docs`.

| Method | Path | |
|---|---|---|
| POST | `/api/v1/jobs` | multipart field `file`; 202 with `job_id` |
| GET | `/api/v1/jobs/{id}` | `queued`, `processing`, `complete`, `error` |
| GET | `/api/v1/jobs/{id}/results?view=full\|summary&include_images=` | result |
| POST | `/api/v1/jobs/{id}/corrections` | `relabel`, `pair`, `unpair`, `delete`, `restore`, `verify`, `unverify` |
| GET | `/api/v1/jobs/{id}/links/{name}` | `{url, expires_in, filename}`: signed URL to the private bucket (503 if this server cannot sign) |
| GET | `/api/v1/jobs/{id}/files/{name}` | the same file through the API; with `KARYOTYPE_SIGNED_URLS=only` a 307 to the signed URL |
| DELETE | `/api/v1/jobs/{id}` | remove now |
| GET | `/api/v1/health`, `/api/v1/status`, `/api/v1/stats`, `/api/v1/docs` | open |
| GET | `/metrics` | for monitoring on the VM; 404 for requests that come through the load balancer |

`{name}`: `result.json`, `report.docx`, `report.pdf`, `karyogram.png`. Signed URLs carry a neutral file name (job id
only), never the uploaded file name. With sign-in on (`KARYOTYPE_AUTH_ENABLED=true`) every job route needs a bearer
token and a job can only be read by the user who created it. Sign-in stays off until the platform's authentication
model is agreed; use synthetic test images only until then.

## Configuration (`.env`, non-secret values; secrets by Secret Manager name)

| Variable | Default | |
|---|---|---|
| `KARYOTYPE_MODELS_URI` | | `gs://bucket/prefix` of the model files |
| `STORAGE_BACKEND` | `gcs` | `local` for one machine without a bucket (volume `karyotype_data`) |
| `GCS_BUCKET`, `GCS_PREFIX` | (required), `karyotype` | Karyotype's own private bucket and prefix, never a platform bucket |
| `KARYOTYPE_SIGNED_URLS` | `auto` | `auto`, `only` or `off` |
| `KARYOTYPE_SIGNED_URL_SECONDS` | `600` | 60 to 3600 |
| `KARYOTYPE_AUTH_ENABLED` | `true` | `.env.example` sets `false` until sign-in is designed |
| `KARYOTYPE_SECRET_KEY` (`..._SECRET=<secret name>`) | | HS256 key, only with sign-in on |
| `JOB_TTL_SECONDS` | `3600` | how long a job stays after its last change |
| `KARYOTYPE_MAX_UPLOAD_MB` | `25` | |
| `KARYOTYPE_WORKER_CONCURRENCY` | `2` | worker processes, about 2 GB RAM and 4 vCPUs each |
| `KARYOTYPE_BIND`, `KARYOTYPE_PORT` | `0.0.0.0`, `8080` | where the API is published on the VM |
| `KARYOTYPE_LOG_DRIVER` | `json-file` | `gcplogs` once the VM account has Logs Writer |
| `SESSION_LOGGER_URL` | empty | the web page sends the usage count; set only where the logger is reachable |

## Deploy on the VM

Needs a VM account with object access on the bucket and, for signed URLs, Service Account Token Creator **on
itself** (signing goes through the IAM signBlob API; no key files).

```
cd karyotype && cp .env.example .env        # fill in
docker compose -f docker-compose.karyotype.yml up -d --build
curl -s localhost:8080/api/v1/health        # 200 once Redis is up and the model files are verified
```

1. **Model files** (about 480 MB, not in git): upload the files of `models.sha256`, keeping their relative paths, to
   a bucket prefix **without a deleting lifecycle rule**. The worker downloads and verifies them into the
   `karyotype_models` volume; until then `/api/v1/health` answers 503.
2. **Job files:** a lifecycle rule on the job prefix only (for example delete after 1 day), never on the whole bucket,
   which would also delete the models.
3. **Load balancer:** health path `/api/v1/health`, port 8080.

## Tests

```
docker build -f karyotype/Dockerfile -t karyotype-dpi:local .
docker run --rm -v "$PWD:/src:ro" -w /src -e PYTHONPATH=/src karyotype-dpi:local python -m unittest karyotype.tests.test_service
```

No Redis, bucket or model files are needed.

## Data handling

The uploaded file is deleted as soon as it has been analysed. The grayscale image, masks, result and corrections stay
in transient storage until about an hour after the last change. File names are kept only in the job record (to name the
report) and are not logged. Metaphase images can carry burned-in patient identifiers.

## Limitations

Trained on public G-banded metaphase data; performance on other laboratories, stains, scanners and populations has not
been measured. Masks come from a model trained on AI-generated pseudo-masks. Centromere positions, pairs and structural
findings are unvalidated estimates. Automatic findings are capped at confidence `medium`. No diagnosis is produced.

## Licences

The pipeline uses [Ultralytics](https://github.com/ultralytics/ultralytics) (AGPL-3.0) for detection and masks, and
the detector and mask weights were trained with it. This differs from the repository's Apache-2.0 licence and has to be
resolved (AGPL compliance or an Ultralytics licence) before the service is offered publicly.
