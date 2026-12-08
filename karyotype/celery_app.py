"""Celery application of the KaryoAI service, on its own 'karyotype' queue.

    celery -A karyotype.celery_app worker --loglevel=info --concurrency=1 -Q karyotype -n karyotype-worker@%h

Keep concurrency at 1: every worker process loads all models (about 2 GB of RAM).
"""
import logging
import os
import threading
import time

from celery import Celery
from celery.signals import worker_init, worker_ready

from common.secrets import load_secrets
from common.worker_watchdog import start_worker_watchdog

load_secrets()
logger = logging.getLogger("karyotype.worker")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

celery_app = Celery("karyotype_tasks", broker=REDIS_URL, backend=REDIS_URL, include=["karyotype.tasks"])
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_time_limit=600,
    task_soft_time_limit=540,
    result_expires=3600,
    task_routes={"karyotype.tasks.process_karyotype_job": {"queue": "karyotype"}},
    task_default_queue="karyotype",
)


def _start_worker_metrics_server() -> None:
    """Prometheus metrics of the worker processes, same pattern as the other DPI workers."""
    port, multiproc = os.getenv("WORKER_METRICS_PORT"), os.getenv("PROMETHEUS_MULTIPROC_DIR")
    if not port or not multiproc:
        return
    os.makedirs(multiproc, exist_ok=True)
    from wsgiref.simple_server import make_server

    from prometheus_client import CollectorRegistry, multiprocess
    from prometheus_client.exposition import make_wsgi_app

    def serve():
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        make_server("0.0.0.0", int(port), make_wsgi_app(registry)).serve_forever()

    threading.Thread(target=serve, daemon=True).start()
    logger.info("worker metrics on :%s/metrics", port)


def _models_ready() -> bool:
    from karyotype import weights
    try:
        weights.ensure()
    except weights.WeightsError as exc:
        logger.error("model files not ready: %s", exc)
        return False
    logger.info("model files verified")
    return True


def _retry_models(delay: int = 60) -> None:
    """The API refuses uploads while files are missing, so no job would ever retry a failed download."""
    while not _models_ready():
        time.sleep(delay)


@worker_init.connect
def on_worker_init(**_kwargs):
    """Fetch and verify the model files before taking jobs."""
    _models_ready()


@worker_ready.connect
def on_worker_ready(sender=None, **_kwargs):
    _start_worker_metrics_server()
    start_worker_watchdog(celery_app, sender)
    from karyotype import weights
    if not weights.present():
        threading.Thread(target=_retry_models, name="model-fetch", daemon=True).start()
