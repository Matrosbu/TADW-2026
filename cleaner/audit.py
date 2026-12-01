import logging
from datetime import datetime, timezone

from pymongo import ReplaceOne

logger = logging.getLogger("cleaner")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AuditWriter:
    def __init__(self, db, run_id: str, version: int):
        self.db = db
        self.run_id = run_id
        self.version = version
        self.buffer: list[ReplaceOne] = []

    @staticmethod
    def _event_id(
        run_id: str,
        event_type: str,
        collection: str,
        record_id,
        field: str | None,
    ) -> str:
        return ":".join([run_id, event_type, collection, str(record_id), field or ""])

    async def start(self, started_at: datetime) -> None:
        await self.db.audit_runs.replace_one(
            {"_id": self.run_id},
            {
                "_id": self.run_id,
                "run_id": self.run_id,
                "version": self.version,
                "status": "running",
                "started_at": started_at,
                "finished_at": None,
                "stats": {},
                "llm": {},
                "warnings": [],
                "error": None,
            },
            upsert=True,
        )

    async def event(
        self,
        event_type: str,
        collection: str,
        record_id,
        *,
        field: str | None = None,
        before=None,
        after=None,
        reason: str | None = None,
        method: str = "rule",
        metadata: dict | None = None,
    ) -> None:
        event_id = self._event_id(
            self.run_id,
            event_type,
            collection,
            record_id,
            field,
        )
        document = {
            "_id": event_id,
            "run_id": self.run_id,
            "version": self.version,
            "type": event_type,
            "collection": collection,
            "record_id": str(record_id),
            "field": field,
            "before": before,
            "after": after,
            "reason": reason,
            "method": method,
            "metadata": metadata or {},
            "created_at": utcnow(),
        }
        self.buffer.append(ReplaceOne({"_id": event_id}, document, upsert=True))

    async def flush(self) -> None:
        if not self.buffer:
            return
        batch = self.buffer
        self.buffer = []
        try:
            await self.db.audit_events.bulk_write(batch, ordered=False)
        except Exception:
            self.buffer = batch + self.buffer
            raise

    async def sync(
        self,
        *,
        stats: dict,
        llm: dict,
        warnings: list,
        status: str = "running",
        error: str | None = None,
        finished_at: datetime | None = None,
    ) -> None:
        await self.flush()
        await self.db.audit_runs.update_one(
            {"_id": self.run_id},
            {
                "$set": {
                    "status": status,
                    "stats": stats,
                    "llm": llm,
                    "warnings": warnings,
                    "error": error,
                    "finished_at": finished_at,
                }
            },
        )
