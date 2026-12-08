FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Build context is the repo root (docker-compose: context: .)
COPY karyotype/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

COPY common/ ./common/
COPY karyotype/__init__.py karyotype/celery_app.py karyotype/tasks.py karyotype/weights.py karyotype/models.sha256 ./karyotype/
COPY karyotype/app ./karyotype/app
COPY karyotype/PIPELINE ./karyotype/PIPELINE

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app \
    YOLO_AUTOINSTALL=false YOLO_OFFLINE=true MPLBACKEND=Agg MPLCONFIGDIR=/tmp/mpl YOLO_CONFIG_DIR=/tmp/ultralytics \
    OMP_NUM_THREADS=4

# Model files are not baked into the image: they are mounted at /app/karyotype/MODELS or downloaded there from
# KARYOTYPE_MODELS_URI. The folder must be writable by uid 10001 when downloading.
RUN useradd --create-home --uid 10001 karyo \
    && mkdir -p /app/karyotype/MODELS /tmp/karyotype_data \
    && chown -R karyo /app/karyotype/MODELS /tmp/karyotype_data
USER karyo

EXPOSE 8080

# The Celery worker service overrides this CMD in docker-compose:
#   celery -A karyotype.celery_app worker --loglevel=info --concurrency=1 -Q karyotype
CMD ["uvicorn", "karyotype.app.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "2"]
