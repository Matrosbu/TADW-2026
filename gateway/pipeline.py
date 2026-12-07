import asyncio
import logging
import time

from fastapi import APIRouter, Request
from pymongo.errors import ConnectionFailure

router = APIRouter(prefix="/api")
logger = logging.getLogger("gateway")
last_known_phase = None
STATUS_CACHE_TTL_SECONDS = 0.02
_cached_phase = None
_cached_phase_at = 0.0
_status_lock = asyncio.Lock()


def _remember_phase(phase: str) -> None:
    global _cached_phase, _cached_phase_at
    _cached_phase = phase
    _cached_phase_at = time.monotonic()


def _has_fresh_phase() -> bool:
    return (
        _cached_phase is not None
        and time.monotonic() - _cached_phase_at < STATUS_CACHE_TTL_SECONDS
    )


async def get_status(db):
    global last_known_phase
    document = await db.system_state.find_one({"_id": "pipeline"})
    cleaning = document.get("cleaning") if isinstance(document, dict) else None
    recsys = document.get("recsys") if isinstance(document, dict) else None

    cleaning = cleaning if isinstance(cleaning, dict) else {}
    recsys = recsys if isinstance(recsys, dict) else {}

    cleaning_status = cleaning.get("status")
    if cleaning_status not in ("pending", "running", "done", "failed"):
        cleaning_status = "pending"

    recsys_status = recsys.get("status")
    if recsys_status not in ("pending", "building", "ready", "failed"):
        recsys_status = "pending"

    step = cleaning.get("step")
    if not isinstance(step, str):
        step = None

    progress_value = cleaning.get("progress")
    if isinstance(progress_value, dict):
        done = progress_value.get("done")
        total = progress_value.get("total")
        progress = {
            "done": done if isinstance(done, int) and not isinstance(done, bool) else None,
            "total": total if isinstance(total, int) and not isinstance(total, bool) else None,
        }
    else:
        progress = None

    if cleaning_status == "failed":
        phase = "error"
    elif cleaning_status != "done":
        phase = "curating"
    elif recsys_status == "failed":
        phase = "error"
    elif recsys_status != "ready":
        phase = "indexing"
    else:
        phase = "ready"

    error_source = cleaning if cleaning_status == "failed" else recsys
    error = error_source.get("error") if isinstance(error_source.get("error"), str) else None
    warnings = cleaning.get("warnings") if isinstance(cleaning.get("warnings"), list) else []

    last_known_phase = phase
    _remember_phase(phase)
    return {
        "phase": phase,
        "cleaning": {
            "status": cleaning_status,
            "step": step,
            "progress": progress,
            "error": error,
            "warnings": warnings,
        },
        "recsys": {"status": recsys_status, "error": recsys.get("error")},
    }


async def votes_allowed(db):
    global last_known_phase
    if _has_fresh_phase():
        return _cached_phase == "ready"

    try:
        async with _status_lock:
            if _has_fresh_phase():
                return _cached_phase == "ready"
            status = await get_status(db)
            last_known_phase = status["phase"]
            return last_known_phase == "ready"
    except ConnectionFailure:
        logger.warning("Mongo no disponible al consultar el estado de votación")
        return last_known_phase == "ready"


@router.get("/status")
async def status(request: Request):
    return await get_status(request.app.state.mongo.db)
