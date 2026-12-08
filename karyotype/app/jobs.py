"""Job records in Redis (key karyotype:job:{id}), so any API replica can answer for any worker."""
import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import redis as redis_lib

from . import config

_CLIENT = None


def client():
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = redis_lib.from_url(config.REDIS_URL, decode_responses=True, socket_connect_timeout=3,
                                     socket_timeout=10)
    return _CLIENT


def key(job_id: str) -> str:
    return f"karyotype:job:{job_id}"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def read(job_id: str) -> Optional[Dict[str, Any]]:
    raw = client().get(key(job_id))
    return json.loads(raw) if raw else None


def write(job_id: str, **fields) -> Dict[str, Any]:
    """Merge fields into the record and restart its time-to-live."""
    state = read(job_id) or {"job_id": job_id, "created_at": now_iso()}
    state.update(fields, updated_at=now_iso())
    client().set(key(job_id), json.dumps(state), ex=config.JOB_TTL_SECONDS)
    return state


def delete(job_id: str) -> None:
    client().delete(key(job_id))


def exists(job_id: str) -> bool:
    return bool(client().exists(key(job_id)))


def lock(job_id: str):
    """One correction at a time per job, across API processes and VMs."""
    return client().lock(f"karyotype:lock:{job_id}", timeout=120, blocking_timeout=30)
