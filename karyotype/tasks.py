"""One uploaded metaphase image = one task: analyse, save the review session and the result, delete the upload.

Logs carry the job id only. File names can identify a patient and are never logged or sent to the session logger.
"""
import logging
from time import perf_counter

import httpx

from common.metrics import (DOCUMENTS_FAILED_TOTAL, DOCUMENTS_PROCESSED_TOTAL, TASK_DURATION_SECONDS,
                            TASKS_COMPLETED_TOTAL, TASKS_FAILED_TOTAL, TASKS_STARTED_TOTAL, record_exception)
from karyotype import weights
from karyotype.app import config, jobs, state
from karyotype.app.storage import get_storage
from karyotype.app.util import pack
from karyotype.celery_app import celery_app

logger = logging.getLogger("karyotype.tasks")
FAILED = "The image could not be processed. Please try again; the details were written to the server log."


def _log_session():
    """Count one processed image on the platform dashboard. No file name, no patient data. Never raises.
    Skipped when SESSION_LOGGER_URL is empty: on the dedicated VM the web page sends the count."""
    if not config.SESSION_LOGGER_URL:
        return
    try:
        httpx.post(f"{config.SESSION_LOGGER_URL}/log", json={"service": config.SERVICE, "ip_address": "unknown"},
                   timeout=5.0)
    except Exception as exc:
        logger.warning("session logger unreachable (%s)", type(exc).__name__)


def run_job(job_id: str) -> str:
    store = get_storage()
    job = jobs.read(job_id)
    if job is None:                                     # expired or deleted while queued
        store.delete_job(job_id)
        return "gone"
    TASKS_STARTED_TOTAL.labels(service=config.SERVICE).inc()
    started = perf_counter()
    try:
        jobs.write(job_id, status="processing", progress=0.1, message="Analysing")
        weights.ensure()
        from karyotype.PIPELINE import run as pipeline
        raw = store.get(job_id, "input")
        if raw is None:
            raise RuntimeError("uploaded image is no longer in storage")
        session = pipeline.analyze(raw, job.get("filename") or "upload")
        del raw
        result = session.result
        for stage in ("detection", "classification"):    # never publish labels that no trained model produced
            if result["stages"][stage]["mode"] != "trained":
                raise RuntimeError(f"{stage} did not run with trained weights")
        store.put(job_id, "state.npz", state.dump(session))
        store.put(job_id, "result.json.gz", pack(result))
        if jobs.read(job_id) is None:                    # deleted by the user while it was running
            store.delete_job(job_id)
            return "gone"
        jobs.write(job_id, status="complete", progress=1.0, message="Done")
        DOCUMENTS_PROCESSED_TOTAL.labels(service=config.SERVICE).inc()
        TASKS_COMPLETED_TOTAL.labels(service=config.SERVICE).inc()
        TASK_DURATION_SECONDS.labels(service=config.SERVICE).observe(perf_counter() - started)
        logger.info("job %s done in %.1f s", job_id, perf_counter() - started)
        _log_session()
        return "complete"
    except Exception as exc:
        from karyotype.PIPELINE.models import PipelineError
        if isinstance(exc, PipelineError):               # message written for the user (bad image, nothing found)
            code, message = int(getattr(exc, "status", 500) or 500), str(exc)
            logger.warning("job %s rejected (%s)", job_id, code)
        elif isinstance(exc, weights.WeightsError):
            code, message = 503, "The analysis models are not available on this server."
            logger.error("job %s: %s", job_id, exc)
        else:
            code, message = 500, FAILED
            logger.exception("job %s failed", job_id)
        TASKS_FAILED_TOTAL.labels(service=config.SERVICE).inc()
        DOCUMENTS_FAILED_TOTAL.labels(service=config.SERVICE).inc()
        record_exception(config.SERVICE, exc)
        if jobs.read(job_id) is not None:
            jobs.write(job_id, status="error", message=message, http_status=code)
        return "error"
    finally:
        try:
            store.delete(job_id, "input")                # the upload is never kept after analysis
        except Exception:
            logger.exception("job %s: could not delete the upload (the sweeper will)", job_id)


@celery_app.task(name="karyotype.tasks.process_karyotype_job", max_retries=0, acks_late=True)
def process_karyotype_job(job_id: str):
    return {"job_id": job_id, "status": run_job(job_id)}
