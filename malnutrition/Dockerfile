# Balasuraksha child malnutrition screening API, CPU only.
# Build context is the repository root (docker-compose.malnutrition.yml: context: ..).
# Model files are NOT in the image: they are downloaded from MAL_MODELS_URI (a private bucket) into the /models volume
# at start and hash-checked against models.sha256.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OMP_NUM_THREADS=4 MAL_MODELS_DIR=/models

WORKDIR /srv/malnutrition
COPY malnutrition/requirements.txt .
RUN pip install --upgrade "setuptools>=84.1.0" && pip install -r requirements.txt

COPY malnutrition/server.py malnutrition/config.py malnutrition/storage.py malnutrition/weights.py \
     malnutrition/v2_model.py malnutrition/models.sha256 malnutrition/clinical_stats.json ./

# non-root; the models folder must be writable by this user for the first download
RUN useradd --create-home --uid 10001 mal && mkdir -p /models && chown mal /models
USER mal
VOLUME ["/models"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/api/v1/health', timeout=4).status==200 else 1)"
# One process: the model (about 300 MB of RAM) is loaded once and analyses run one at a time. Results live in this
# process's memory, so run a single instance.
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log", "--no-server-header", "--workers", "1"]
