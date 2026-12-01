import logging
from datetime import datetime, timezone
from uuid import uuid4

logger = logging.getLogger("cleaner")

PIPELINE_ID = "pipeline"
STEP_ORDER = [
    "dedupe_movies",
    "normalize_movies",
    "clean_reviews",
    "dedupe_votes",
    "impute_ratings",
    "finalize",
]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value):
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def empty_stats() -> dict:
    return {
        "movies_read": 0,
        "movies_deduped": 0,
        "movies_normalized": 0,
        "titles_normalized": 0,
        "years_normalized": 0,
        "runtimes_normalized": 0,
        "genres_normalized": 0,
        "imdb_ratings_normalized": 0,
        "imdb_votes_normalized": 0,
        "reviews_read": 0,
        "reviews_deleted": 0,
        "reviews_moved": 0,
        "junk_reviews_deleted": 0,
        "anonymous_reviews_deleted": 0,
        "orphan_reviews_deleted": 0,
        "duplicate_votes_removed": 0,
        "comments_normalized": 0,
        "dates_normalized": 0,
        "dates_heuristic": 0,
        "dates_clamped": 0,
        "ratings_cast": 0,
        "ratings_llm_imputed": 0,
        "ratings_llm_failed": 0,
        "duration_seconds": 0.0,
    }


def empty_llm() -> dict:
    return {"calls": 0, "cache_hits": 0, "failed": 0, "duration_ms": 0}


def empty_steps() -> dict:
    return {step: {"status": "pending", "started_at": None, "finished_at": None} for step in STEP_ORDER}


def _initial_cleaning() -> dict:
    now = utcnow()
    return {
        "status": "pending",
        "version": None,
        "run_id": None,
        "step": None,
        "progress": {"done": 0, "total": 0},
        "steps": empty_steps(),
        "stats": empty_stats(),
        "llm": empty_llm(),
        "warnings": [],
        "started_at": None,
        "finished_at": None,
        "updated_at": now,
        "error": None,
    }


async def ensure_state(db) -> None:
    await db.system_state.update_one(
        {"_id": PIPELINE_ID},
        {
            "$setOnInsert": {
                "cleaning": _initial_cleaning(),
                "recsys": {
                    "status": "pending",
                    "updated_at": utcnow(),
                },
            }
        },
        upsert=True,
    )


class PipelineState:
    def __init__(self, db, version: int):
        self.db = db
        self.version = version
        self.document = None
        self.run_id = None
        self.steps = {}
        self.stats = empty_stats()
        self.llm = empty_llm()
        self.warnings = []
        self.started_at = None
        self.progress = {"done": 0, "total": 0}
        self.resumed = False

    async def load(self) -> None:
        await ensure_state(self.db)
        self.document = await self.db.system_state.find_one({"_id": PIPELINE_ID})

    def is_warm(self) -> bool:
        cleaning = (self.document or {}).get("cleaning")
        if not isinstance(cleaning, dict):
            return False
        return cleaning.get("status") == "done" and cleaning.get("version") == self.version

    def is_step_done(self, step: str) -> bool:
        current = self.steps.get(step)
        return isinstance(current, dict) and current.get("status") == "done"

    async def begin(self) -> None:
        cleaning = (self.document or {}).get("cleaning")
        cleaning = cleaning if isinstance(cleaning, dict) else {}

        resumable = (
            cleaning.get("status") == "running"
            and cleaning.get("version") == self.version
            and isinstance(cleaning.get("run_id"), str)
        )

        if resumable:
            self.run_id = cleaning["run_id"]
            self.steps = cleaning.get("steps") if isinstance(cleaning.get("steps"), dict) else empty_steps()
            for step in STEP_ORDER:
                self.steps.setdefault(step, {"status": "pending", "started_at": None, "finished_at": None})
                if self.steps[step].get("status") == "running":
                    self.steps[step] = {
                        "status": "pending",
                        "started_at": None,
                        "finished_at": None,
                    }
            self.stats = {**empty_stats(), **(cleaning.get("stats") if isinstance(cleaning.get("stats"), dict) else {})}
            self.llm = {**empty_llm(), **(cleaning.get("llm") if isinstance(cleaning.get("llm"), dict) else {})}
            self.warnings = list(cleaning.get("warnings") or [])
            self.started_at = _as_utc(cleaning.get("started_at")) or utcnow()
            self.progress = cleaning.get("progress") if isinstance(cleaning.get("progress"), dict) else {"done": 0, "total": 0}
            self.resumed = True
            logger.info("reanudando run_id=%s", self.run_id)
        else:
            self.run_id = str(uuid4())
            self.steps = empty_steps()
            self.stats = empty_stats()
            self.llm = empty_llm()
            self.warnings = []
            self.started_at = utcnow()
            self.progress = {"done": 0, "total": 0}
            self.resumed = False

        cleaning_doc = {
            "status": "running",
            "version": self.version,
            "run_id": self.run_id,
            "step": None,
            "progress": self.progress,
            "steps": self.steps,
            "stats": self.stats,
            "llm": self.llm,
            "warnings": self.warnings,
            "started_at": self.started_at,
            "finished_at": None,
            "updated_at": utcnow(),
            "error": None,
        }
        await self.db.system_state.update_one(
            {"_id": PIPELINE_ID},
            {"$set": {"cleaning": cleaning_doc}},
            upsert=True,
        )
        self.document = {"cleaning": cleaning_doc}

    def _filter(self) -> dict:
        return {"_id": PIPELINE_ID, "cleaning.run_id": self.run_id}

    async def set_current_step(self, step: str | None) -> None:
        await self.db.system_state.update_one(
            self._filter(),
            {"$set": {"cleaning.step": step, "cleaning.updated_at": utcnow()}},
        )

    async def set_step(self, step: str, status: str) -> None:
        now = utcnow()
        if step in self.steps:
            current = self.steps[step]
            if status == "running":
                current["started_at"] = now
                current["finished_at"] = None
            elif status in ("done", "failed"):
                current["finished_at"] = now
            current["status"] = status

        updates = {
            "cleaning.step": step,
            f"cleaning.steps.{step}.status": status,
            "cleaning.updated_at": now,
        }
        if status == "running":
            updates[f"cleaning.steps.{step}.started_at"] = now
            updates[f"cleaning.steps.{step}.finished_at"] = None
        elif status in ("done", "failed"):
            updates[f"cleaning.steps.{step}.finished_at"] = now

        await self.db.system_state.update_one(self._filter(), {"$set": updates})

    async def set_progress(self, done: int, total: int) -> None:
        self.progress = {"done": done, "total": total}
        await self.db.system_state.update_one(
            self._filter(),
            {"$set": {"cleaning.progress": self.progress, "cleaning.updated_at": utcnow()}},
        )

    async def sync(self) -> None:
        await self.db.system_state.update_one(
            self._filter(),
            {
                "$set": {
                    "cleaning.stats": self.stats,
                    "cleaning.llm": self.llm,
                    "cleaning.warnings": self.warnings,
                    "cleaning.updated_at": utcnow(),
                }
            },
        )

    def add_warning(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    async def finish(self, status: str, error: str | None = None) -> None:
        now = utcnow()
        duration = max(0.0, (now - self.started_at).total_seconds()) if self.started_at else 0.0
        self.stats["duration_seconds"] = round(duration, 3)
        await self.db.system_state.update_one(
            self._filter(),
            {
                "$set": {
                    "cleaning.status": status,
                    "cleaning.step": None,
                    "cleaning.progress": self.progress,
                    "cleaning.stats": self.stats,
                    "cleaning.llm": self.llm,
                    "cleaning.warnings": self.warnings,
                    "cleaning.finished_at": now,
                    "cleaning.updated_at": now,
                    "cleaning.error": error,
                }
            },
        )
